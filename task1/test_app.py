import asyncio, json
from types import SimpleNamespace as T

import pytest
from langchain_core.messages import ToolMessage

import app
import server
import web_ui
from app import ALLOW, APPROVAL, Ctx, Gate, guard, inject_ctx, pick

ALL = [T(name=n) for n in ["get_booking", "request_booking_action", "get_menu", "place_order"]]
G = dict(guest_id="G001", room="305")


# 0. model provider configuration
def test_create_model_uses_openai_settings(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "openai")
    monkeypatch.setenv("LLM_MODEL", "test-model")
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")

    assert app.create_model().model_name == "test-model"


def test_create_model_uses_lmstudio_settings(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "lmstudio")
    monkeypatch.setenv("LMSTUDIO_MODEL", "local-test-model")
    monkeypatch.setenv("LMSTUDIO_URL", "http://localhost:4321/v1")

    model = app.create_model()
    assert model.model_name == "local-test-model"
    assert model.openai_api_base == "http://localhost:4321/v1"


def test_create_model_requires_openai_key(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "openai")
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)

    with pytest.raises(RuntimeError, match="OPENAI_API_KEY is required"):
        app.create_model()


# 1. allow-lists
def test_kitchen_gets_no_booking_tool():
    assert {t.name for t in pick(ALL, "kitchen")} == {"get_menu", "place_order"}
    with pytest.raises(PermissionError):
        guard([T(name="get_booking")], "kitchen")


def test_booking_gets_no_kitchen_tool():
    assert {t.name for t in pick(ALL, "booking")} == {"get_booking", "request_booking_action"}
    with pytest.raises(PermissionError):
        guard([T(name="place_order")], "booking")


# 2. approval config + Gate behaviour (no LLM)
def test_config_gates_only_risky_tools():
    assert {n for n, v in APPROVAL.items() if v} == {"request_booking_action", "place_order"}
    assert set(APPROVAL) == set().union(*ALLOW.values())


def test_action_confirmation_requires_success_from_the_expected_tool():
    unrelated = ToolMessage(content=json.dumps({"ok": True}), tool_call_id="1", name="get_menu")
    rejected = ToolMessage(content="REJECTED by the guest.", tool_call_id="2", name="place_order")
    confirmed = ToolMessage(content=json.dumps({"ok": True, "message": "Order placed."}),
                            tool_call_id="3", name="place_order")

    assert app._action_confirmation([unrelated], "place_order") == (False, "the action tool was not called")
    assert app._action_confirmation([rejected], "place_order") == (False, "REJECTED by the guest.")
    assert app._action_confirmation([confirmed], "place_order") == (True, "Order placed.")


class Req:
    def __init__(self, call):
        self.tool_call = call

    def override(self, tool_call):
        return Req(tool_call)


def _run(call, handler):
    return asyncio.run(Gate().awrap_tool_call(Req(call), handler))


def _handler(log, dry_body=None):
    async def h(req):
        a = req.tool_call["args"]
        log.append(a)
        body = (dry_body or json.dumps({"preview": "P"})) if a.get("dry_run") else "done"
        return ToolMessage(content=body, tool_call_id="1", name="place_order")
    return h


CALL = {"name": "place_order", "id": "1", "args": {"items": []}}


def test_gate_approve_runs_real_call(monkeypatch):
    monkeypatch.setattr(app, "interrupt", lambda v: {"approve": True})
    log = []
    r = _run({**CALL, "args": {"items": [], "dry_run": True}}, _handler(log))   # model-supplied dry_run
    assert r.content == "done"
    assert log[0].get("dry_run") and "dry_run" not in log[1]


def test_gate_reject_does_not_run(monkeypatch):
    monkeypatch.setattr(app, "interrupt", lambda v: {"approve": False})
    log = []
    r = _run(CALL, _handler(log))
    assert "REJECTED" in r.content and len(log) == 1          # only the dry run happened


def test_gate_invalid_request_skips_approval(monkeypatch):
    def boom(v):
        raise AssertionError("approval must not be asked")
    monkeypatch.setattr(app, "interrupt", boom)
    r = _run(CALL, _handler([], dry_body=json.dumps({"error": "Kitchen is closed."})))
    assert "Kitchen is closed." in r.content


def test_gate_leaves_read_tools_alone(monkeypatch):
    def boom(v):
        raise AssertionError("no approval for read tools")
    monkeypatch.setattr(app, "interrupt", boom)
    log = []
    _run({"name": "get_menu", "id": "1", "args": {}}, _handler(log))
    assert log == [{}]


# 3. context: model cannot supply or override guest id / room
def _call(args):
    seen = {}

    async def handler(req):
        seen.update(req.args)
        return "called"

    req = T(args=args, runtime=T(context=Ctx("G001", "305")),
            override=lambda args: T(args=args, runtime=None))
    return asyncio.run(inject_ctx(req, handler)), seen


def test_context_blocks_other_room():
    res, seen = _call({"room": "204"})
    assert "BLOCKED" in res.content[0].text and not seen


def test_context_fills_own_ids():
    res, seen = _call({})
    assert res == "called" and seen == {"guest_id": "G001", "room": "305"}


# 4. MCP tool rules and error cases (no LLM)
def test_booking_not_found():
    assert server.get_booking("G999", "999")["error"] == "Booking not found."


def test_booking_rules():
    assert "checked-out" in server.request_booking_action("checkout", "x", "G003", "101")["error"]
    assert "booked" in server.request_booking_action("checkout", "x", "G002", "204")["error"]
    assert "preview" in server.request_booking_action(
        "checkout", "2026-11-30 07:00", dry_run=True, **G)
    assert "pending_action" not in server.get_booking(**G)         # dry run changed nothing
    assert server.request_booking_action("checkout", "2026-11-30 07:00", **G)["ok"]


def test_booking_action_rejects_invalid_or_out_of_range_times():
    malformed = server.request_booking_action("checkout", "x", dry_run=True, **G)
    outside_booking = server.request_booking_action(
        "checkout", "2026-12-01 07:00", dry_run=True, **G)
    early_check_in = server.request_booking_action(
        "check-in", "2026-12-01 07:00", "G002", "204", dry_run=True)

    assert malformed["error"] == "Time must use YYYY-MM-DD HH:MM."
    assert "between the booking's check-in and checkout dates" in outside_booking["error"]
    assert "within the booking dates" in early_check_in["error"]


def test_menu_has_mock_edge_cases_and_continental_options():
    menu = list(server.MENU.values())
    names = {item["name"] for item in menu}

    assert 6 <= len(menu) <= 8
    assert any("peanuts" in item["allergens"] for item in menu)
    assert any(item["stock"] == 0 for item in menu)
    assert {"Pancakes", "Classic Tomato Pasta", "Garlic Bread", "Margherita Pizza"} <= names


def test_trace_listener_receives_agent_events(tmp_path, monkeypatch):
    monkeypatch.setattr(app, "LOG", tmp_path / "trace.txt")
    events = []
    remove_listener = app.register_trace_listener(events.append)
    try:
        app.out("  [specialist tool -> get_menu]", show=False)
    finally:
        remove_listener()

    assert events == ["  [specialist tool -> get_menu]"]


def test_web_ui_does_not_expose_other_guest_information():
    assert "Guest list" not in web_ui.PAGE
    assert "/api/roster" not in web_ui.PAGE
    assert not any(route.path == "/api/roster" for route in web_ui.app.routes)


def test_kitchen_closed_and_out_of_stock(monkeypatch):
    monkeypatch.setenv("KITCHEN_NOW", "11:00")
    assert server.place_order([{"item_id": "M1", "qty": 1}], **G)["error"] == "Kitchen is closed."
    monkeypatch.setenv("KITCHEN_NOW", "08:00")
    assert "out of stock" in server.place_order([{"item_id": "M5", "qty": 1}], **G)["error"]


def test_order_preview_then_commit(monkeypatch):
    monkeypatch.setenv("KITCHEN_NOW", "08:00")
    before = server.MENU["M6"]["stock"]
    r = server.place_order([{"item_id": "M6", "qty": 2}], dry_run=True, **G)
    assert "Garlic Bread" in r["preview"] and server.MENU["M6"]["stock"] == before
    assert server.place_order([{"item_id": "M6", "qty": 2}], **G)["ok"]
    assert server.MENU["M6"]["stock"] == before - 2
