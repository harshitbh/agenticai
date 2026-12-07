"""Sunrise MCP server: 4 tools over streamable HTTP. State lives in this process (mock DB)."""
import json, os
from datetime import date, datetime
from pathlib import Path
from mcp.server.fastmcp import FastMCP

D = Path(__file__).parent / "data"
load = lambda n: json.loads((D / n).read_text())
GUESTS, HOURS = load("guests.json"), load("hours.json")
MENU = {m["id"]: m for m in load("menu.json")}
mcp = FastMCP("sunrise", host=os.getenv("MCP_HOST", "127.0.0.1"), port=int(os.getenv("MCP_PORT", "8000")))


def _guest(gid, room):
    return next((g for g in GUESTS if g["id"] == gid and g["room"] == room), None)


def _open_meal():
    now = os.getenv("KITCHEN_NOW") or datetime.now().strftime("%H:%M")  # KITCHEN_NOW=08:00 for demos
    return next((m for m, (a, b) in HOURS.items() if a <= now < b), None)


# ---- Booking tools -------------------------------------------------------------------------
@mcp.tool()
def get_booking(guest_id: str = "", room: str = "") -> dict:
    """Show the guest's own booking (room, dates, status). guest_id and room are set by the app."""
    g = _guest(guest_id, room)
    return dict(g) if g else {"error": "Booking not found."}


@mcp.tool()
def request_booking_action(action: str, when: str, guest_id: str = "", room: str = "",
                           dry_run: bool = False) -> dict:
    """Request 'check-in' or 'checkout' at an absolute date/time, e.g. 2026-11-30 07:00.
    guest_id, room and dry_run are set by the app."""
    g = _guest(guest_id, room)
    if not g:
        return {"error": "Booking not found."}
    if action not in ("checkout", "check-in"):
        return {"error": "Action must be 'check-in' or 'checkout'."}
    if action == "checkout" and g["status"] != "checked-in":
        return {"error": f"Cannot check out: status is {g['status']}."}
    if action == "check-in" and g["status"] != "booked":
        return {"error": f"Cannot check in: status is {g['status']}."}
    try:
        action_at = datetime.strptime(when, "%Y-%m-%d %H:%M")
    except ValueError:
        return {"error": "Time must use YYYY-MM-DD HH:MM."}
    if action_at.strftime("%Y-%m-%d %H:%M") != when:
        return {"error": "Time must use YYYY-MM-DD HH:MM."}
    check_in = date.fromisoformat(g["check_in"])
    checkout = date.fromisoformat(g["checkout"])
    if action == "checkout" and not check_in <= action_at.date() <= checkout:
        return {"error": "Checkout time must fall between the booking's check-in and checkout dates."}
    if action == "check-in" and not check_in <= action_at.date() < checkout:
        return {"error": "Check-in time must fall within the booking dates."}
    if dry_run:
        return {"preview": f"{action} for room {room} at {when}"}
    g["pending_action"] = {"action": action, "when": when}
    return {"ok": True, "message": f"{action} for room {room} confirmed for {when}."}


# ---- Kitchen tools -------------------------------------------------------------------------
@mcp.tool()
def get_menu(guest_id: str = "", room: str = "") -> dict:
    """Menu with price, allergens, stock, plus whether the kitchen is open now."""
    meal = _open_meal()
    return {"kitchen_open": meal is not None, "meal": meal, "hours": HOURS, "menu": list(MENU.values())}


@mcp.tool()
def place_order(items: list[dict], guest_id: str = "", room: str = "", dry_run: bool = False) -> dict:
    """Submit one order for the guest's room, with every requested item in this single call.
    Example: items = [{"item_id":"M1","qty":1},{"item_id":"M2","qty":1}].
    guest_id, room and dry_run are set by the app."""
    if not _guest(guest_id, room):
        return {"error": "Booking not found."}
    if not _open_meal():
        return {"error": "Kitchen is closed."}
    want = {}
    for i in items:
        m = MENU.get(i.get("item_id"))
        if not m:
            return {"error": f"Unknown item {i.get('item_id')}."}
        q = int(i.get("qty", 1))
        if q < 1:
            return {"error": "Quantity must be at least 1."}
        want[m["id"]] = want.get(m["id"], 0) + q
    if not want:
        return {"error": "No items in the order."}
    for mid, q in want.items():
        m = MENU[mid]
        if m["stock"] == 0:
            return {"error": f"{m['name']} is out of stock."}
        if m["stock"] < q:
            return {"error": f"Only {m['stock']} {m['name']} left, you asked for {q}."}
    total = sum(MENU[mid]["price"] * q for mid, q in want.items())
    lines = ", ".join(f"{q} x {MENU[mid]['name']}" for mid, q in want.items())
    allergens = sorted({a for mid in want for a in MENU[mid]["allergens"]})
    if dry_run:
        note = f" Allergens: {', '.join(allergens)}." if allergens else ""
        return {"preview": f"Order to room {room}: {lines}. Total Rs {total}.{note}"}
    for mid, q in want.items():
        MENU[mid]["stock"] -= q
    return {"ok": True, "message": f"Order placed for room {room}: {lines}. Total Rs {total}."}


if __name__ == "__main__":
    mcp.run(transport="streamable-http")      # serves http://127.0.0.1:8000/mcp
