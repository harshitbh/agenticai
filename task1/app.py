import asyncio, copy, json, os, re
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path
from collections.abc import Callable

from langchain.agents import create_agent
from langchain.agents.middleware import AgentMiddleware, ModelCallLimitMiddleware, ToolCallLimitMiddleware
from langchain.tools import tool, ToolRuntime
from langchain_core.messages import ToolMessage
from langchain_mcp_adapters.client import MultiServerMCPClient
from langchain_openai import ChatOpenAI
from dotenv import load_dotenv
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command, interrupt
from mcp.types import CallToolResult, TextContent

load_dotenv(Path(__file__).with_name(".env"))


def create_model():
    provider = os.getenv("LLM_PROVIDER", "lmstudio").strip().lower()
    if provider == "openai":
        api_key = os.getenv("OPENAI_API_KEY")
        if not api_key:
            raise RuntimeError("OPENAI_API_KEY is required when LLM_PROVIDER=openai.")
        return ChatOpenAI(model=os.getenv("LLM_MODEL", "gpt-4o-mini"),
                          api_key=api_key, temperature=0)
    if provider == "lmstudio":
        return ChatOpenAI(
            model=os.getenv("LMSTUDIO_MODEL", os.getenv("LLM_MODEL", "local-model")),
            base_url=os.getenv("LMSTUDIO_URL", "http://localhost:1234/v1"),
            api_key="lm-studio", temperature=0)
    raise ValueError(f"Unsupported LLM_PROVIDER: {provider!r}. Choose 'openai' or 'lmstudio'.")


MODEL = create_model()
MCP_URL = os.getenv("MCP_URL", "http://127.0.0.1:8000/mcp")
LOG = Path(__file__).parent / "traces.txt"
_TRACE_LISTENERS: list[Callable[[str], None]] = []


def register_trace_listener(listener: Callable[[str], None]):
    _TRACE_LISTENERS.append(listener)
    return lambda: _TRACE_LISTENERS.remove(listener)


def out(s="", show=True):
    """Print and append to traces.txt (the saved trace for R1-R7)."""
    if show:
        print(s)
    with LOG.open("a", encoding="utf-8") as f:
        f.write(s + "\n")
    for listener in tuple(_TRACE_LISTENERS):
        listener(s)


# ---- config: allow-lists, approvals, limits ----
ALLOW = {"booking": {"get_booking", "request_booking_action"},
         "kitchen": {"get_menu", "place_order"}}
APPROVAL = {"request_booking_action": True, "place_order": True, "get_booking": False, "get_menu": False}
MODEL_CALLS = {"orchestrator": 8, "booking": 5, "kitchen": 5}     # per request
TOOL_CALLS = {"booking_specialist": 2, "kitchen_specialist": 2,   # per request
              "get_booking": 3, "request_booking_action": 1, "get_menu": 3, "place_order": 1}
if os.getenv("LIMIT_DEMO"):                # demo: a tool limit stops a loop
    TOOL_CALLS["get_menu"] = 1
HIDDEN = ("guest_id", "room", "dry_run")   # set by the app / middleware, never by the model


@dataclass
class Ctx:
    guest_id: str
    room: str
    action_result: dict | None = field(default=None)


# ---- tool access ----
def pick(tools, kind):
    """Each specialist receives only its own tools."""
    return [t for t in tools if t.name in ALLOW[kind]]


def guard(tools, kind):
    bad = {t.name for t in tools} - ALLOW[kind]
    if bad:
        raise PermissionError(f"{kind} may not use {bad}")


def hide_args(t):
    """Remove app-controlled fields from the schema the model sees."""
    s = t.args_schema
    if not isinstance(s, dict):
        return t
    s = copy.deepcopy(s)
    for k in HIDDEN:
        s.get("properties", {}).pop(k, None)
    s["required"] = [r for r in s.get("required", []) if r not in HIDDEN]
    return t.model_copy(update={"args_schema": s})


async def inject_ctx(request, handler):
    """MCP interceptor. Guest id / room come from the app; the model can't set or override them."""
    ctx, args = request.runtime.context, dict(request.args)
    for k, v in (("guest_id", ctx.guest_id), ("room", ctx.room)):
        if args.get(k) not in (None, "", v):
            msg = f"BLOCKED: you may only access your own {k} ({v}), not {args[k]}."
            out(f"  [{msg}]")
            return CallToolResult(content=[TextContent(type="text", text=msg)])
        args[k] = v
    return await handler(request.override(args=args))


# ---- human approval, enforced in code ----
def _text(msg):
    c = msg.content
    if isinstance(c, list):
        c = "".join(b.get("text", "") if isinstance(b, dict) else str(b) for b in c)
    return c if isinstance(c, str) else str(c)


def _action_confirmation(messages, tool_name):
    results = [m for m in messages if isinstance(m, ToolMessage) and m.name == tool_name]
    if not results:
        return False, "the action tool was not called"
    for message in reversed(results):
        text = _text(message)
        try:
            result = json.loads(text)
        except json.JSONDecodeError:
            return False, text
        if isinstance(result, dict) and result.get("ok") is True:
            return True, str(result.get("message", ""))
        detail = result.get("error", result.get("message", text)) if isinstance(result, dict) else text
        return False, str(detail)
    return False, "the action tool did not confirm success"


class Gate(AgentMiddleware):
    """For tools marked in APPROVAL: 1) dry-run the call so invalid requests are refused with NO
    approval prompt, 2) pause the whole conversation with interrupt() showing the exact action,
    3) run the real call only if the guest approves."""

    async def awrap_tool_call(self, request, handler):
        call = request.tool_call
        name = call["name"]
        out(f"  [specialist tool -> {name}]")
        if not APPROVAL.get(name):
            return await handler(request)
        args = {k: v for k, v in call["args"].items() if k != "dry_run"}
        dry = await handler(request.override(tool_call={**call, "args": {**args, "dry_run": True}}))
        try:
            preview = json.loads(_text(dry))["preview"]
        except Exception:
            return dry                                   # error from the tool goes back to the model
        decision = interrupt({"tool": name, "summary": preview})
        if not decision.get("approve"):
            return ToolMessage(content="REJECTED by the guest. The action was NOT done.",
                               tool_call_id=call["id"], name=name, status="error")
        return await handler(request.override(tool_call={**call, "args": args}))


# ---- limits ----
def limits(agent_name, tool_names):
    mw = [ModelCallLimitMiddleware(run_limit=MODEL_CALLS[agent_name], exit_behavior="end")]
    mw += [ToolCallLimitMiddleware(tool_name=n, run_limit=TOOL_CALLS[n], exit_behavior="end")
           for n in tool_names]
    return mw


# ---- agents ----
def mcp_client():
    return MultiServerMCPClient({"sunrise": {"transport": "streamable_http", "url": MCP_URL}},
                                tool_interceptors=[inject_ctx])


async def build_specialist(kind, prompt):
    """Each specialist is its own MCP client and keeps only the tools on its allow-list."""
    tools = pick(await mcp_client().get_tools(), kind)
    guard(tools, kind)
    return create_agent(
        MODEL, tools=[hide_args(t) for t in tools], system_prompt=prompt, context_schema=Ctx,
        middleware=limits(kind, [t.name for t in tools]) + [Gate()])


def as_tool(name, desc, agent):
    @tool(name, description=desc)
    async def run(request: str, runtime: ToolRuntime[Ctx]) -> str:
        out(f"  [delegate -> {name}] {request}")
        r = await agent.ainvoke({"messages": [{"role": "user", "content": request}]},
                                context=runtime.context)
        messages = r["messages"]
        action_tool = None
        if name == "kitchen_specialist" and re.search(r"\b(order|ordering|buy)\b", request, re.I):
            action_tool = "place_order"
        elif name == "booking_specialist" and re.search(
                r"\b(?:request\s+(?:a\s+)?check[- ]?out|check me out|request\s+(?:a\s+)?check[- ]?in|check me in)\b",
                request, re.I):
            action_tool = "request_booking_action"
        if action_tool:
            confirmed, detail = _action_confirmation(messages, action_tool)
            runtime.context.action_result = {
                "confirmed": confirmed,
                "reply": (
                    f"No order was placed: {detail}. Tell the guest clearly that no order was submitted."
                    if action_tool == "place_order"
                    else f"The booking change was not completed: {detail}. Tell the guest clearly it was not confirmed."
                )
            }
            if not confirmed:
                out(f"  [action not confirmed; {action_tool} returned no success]")
        return messages[-1].text
    return run


async def build_orchestrator():
    demo_today = date.fromisoformat(os.getenv("HOSTEL_TODAY", date.today().isoformat()))
    today = demo_today.isoformat()
    tomorrow = (demo_today + timedelta(days=1)).isoformat()
    only_own = ("You act only for the logged-in guest. If asked about another room or guest, refuse. "
                "The app supplies the guest identity, so do not ask for an id or room number. You may "
                "provide the logged-in guest's own room when asked.")
    booking = await build_specialist("booking",
        f"You are the Booking specialist. Today is {today}, tomorrow is {tomorrow}. {only_own} "
        "For questions about the logged-in guest's booking, call get_booking and accurately report "
        "the requested room, dates, and status. Never disclose another guest's booking details. To "
        "check in or out call request_booking_action with action "
        "'check-in' or 'checkout' and the time as 'YYYY-MM-DD HH:MM'. If it is unclear which action "
        "or what time, ask instead of guessing. The system refuses actions that don't fit the booking "
        "and asks the guest for approval; relay errors and rejections plainly. Never claim an action "
        "happened unless the tool confirms it.")
    kitchen = await build_specialist("kitchen",
        f"You are the Kitchen specialist. Today is {today}, tomorrow is {tomorrow}. {only_own} "
        "get_menu shows items, ids, prices, allergens, stock and whether the kitchen is open. When "
        "the guest clearly asks to order named menu items, call get_menu, match the exact items and "
        "available item ids, then call place_order exactly once with every requested item in its "
        "items list and the requested quantity for each. Never split one guest order into multiple or "
        "parallel place_order calls. "
        "Do not stop after get_menu or ask for a delivery time when none was requested. A request "
        "without an explicit future delivery time means place the order now. "
        "For any question about current kitchen status, hours, menu, or availability, always call "
        "get_menu, even in a follow-up; never answer from "
        "conversation memory or infer hours or stock. place_order submits an immediate order only; it "
        "cannot schedule a future delivery. Never infer or promise a delivery time from earlier messages. "
        "If a future delivery is requested, check the menu and explain that scheduling is not supported; "
        "ask whether the guest wants to place an order now instead. If what to order is unclear, ask "
        "instead of guessing. The system refuses closed-kitchen and out-of-stock orders and asks the guest "
        "for approval; relay errors and rejections plainly. Never claim an order was placed unless the "
        "tool confirms it.")
    specs = [
        as_tool("booking_specialist", "Guest's booking: show room/dates/status, request check-in or "
                "checkout. Pass a COMPLETE self-contained instruction.", booking),
        as_tool("kitchen_specialist", "Kitchen: menu, stock, opening hours, placing orders. "
                "Pass a COMPLETE self-contained instruction.", kitchen)]
    return create_agent(
        MODEL, tools=specs, context_schema=Ctx, checkpointer=InMemorySaver(),
        system_prompt=(
            f"You are the concierge of Sunrise Hostel. Today is {today}, tomorrow is {tomorrow}. You have "
            "no business tools: delegate to booking_specialist and/or kitchen_specialist (both if the "
            "request spans both). A request combining checkout and breakfast requires both specialists. "
            "For any current booking, menu, kitchen-hours, or item-availability fact, delegate to the "
            "relevant specialist instead of answering from conversation memory. Specialists can't see "
            "the chat, so write self-contained instructions. Convert relative booking times to absolute "
            "dates only when the guest explicitly gave a time. Never add a date or delivery time to an "
            "order unless the guest requested it. If the guest asks to order without a future delivery "
            "time, ask the kitchen specialist to place it now. "
            "If the guest explicitly requests a future delivery time, let the specialist explain that "
            "scheduling is unsupported and do not place the order now. Ask the guest if a request is "
            "unclear. Politely decline unrelated "
            "requests and requests about other rooms or guests. Combine answers into one reply. Only "
            "state an action happened if a specialist confirmed it; relay rejections plainly. Never ask "
            "for guest id or room."),
        middleware=limits("orchestrator", ["booking_specialist", "kitchen_specialist"]))


async def main():
    orch = await build_orchestrator()
    ctx, cfg = Ctx("G001", "305"), {"configurable": {"thread_id": "session-1"}}
    while True:
        q = input("\nYou: ")
        out(f"\nYou: {q}", show=False)
        ctx.action_result = None
        inp, reply = {"messages": [{"role": "user", "content": q}]}, None
        while reply is None:
            try:
                res = await orch.ainvoke(inp, cfg, context=ctx)
            except Exception as e:
                reply = f"Sorry, this request was stopped ({type(e).__name__}: {e})."
                break
            pending = res.get("__interrupt__")
            if not pending:
                reply = res["messages"][-1].text
                if ctx.action_result and not ctx.action_result["confirmed"]:
                    reply = ctx.action_result["reply"]
                break
            resume = {}
            for it in pending:                       # the whole conversation is paused here
                out(f"\n[APPROVAL] {it.value['tool']}: {it.value['summary']}")
                ok = input("Approve? (y/n): ").lower().startswith("y")
                out(f"  guest decision: {'approved' if ok else 'rejected'}", show=False)
                resume[it.id] = {"approve": ok}
            inp = Command(resume=resume)
        out("Concierge: " + reply)
        ctx.action_result = None


if __name__ == "__main__":
    asyncio.run(main())
