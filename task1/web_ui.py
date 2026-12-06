import logging
import os
from collections import deque
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field
from langgraph.types import Command

from app import Ctx, build_orchestrator, out, register_trace_listener

logger = logging.getLogger("sunrise.web")
TRACE_EVENTS = deque(maxlen=200)
_next_event_id = 0


def _capture_trace(text: str):
    global _next_event_id
    _next_event_id += 1
    TRACE_EVENTS.append({"id": _next_event_id, "text": text})


register_trace_listener(_capture_trace)


@asynccontextmanager
async def lifespan(web_app: FastAPI):
    web_app.state.orchestrator = await build_orchestrator()
    web_app.state.context = Ctx("G001", "305")
    web_app.state.config = {"configurable": {"thread_id": "web-demo-session"}}
    web_app.state.pending = None
    yield


app = FastAPI(title="Sunrise Hostel Concierge", lifespan=lifespan)


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=2000)


class ApprovalRequest(BaseModel):
    decisions: dict[str, bool]


PAGE = r"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Sunrise Hostel Concierge</title>
  <style>
    :root { color-scheme: light; font-family: Inter, ui-sans-serif, system-ui, sans-serif; color: #17231f; background: #f3f6f1; }
    * { box-sizing: border-box; }
    body { margin: 0; min-height: 100vh; display: grid; place-items: center; padding: 24px; }
    .shell { width: min(1200px, 100%); height: min(850px, calc(100vh - 48px)); min-height: 560px; display: flex; flex-direction: column; overflow: hidden; background: #fff; border: 1px solid #dfe7df; border-radius: 22px; box-shadow: 0 24px 70px #1c392015; }
    header { display: flex; align-items: center; justify-content: space-between; gap: 16px; padding: 22px 26px; border-bottom: 1px solid #e8eee8; }
    .brand { display: flex; align-items: center; gap: 13px; }
    .sun { display: grid; place-items: center; width: 42px; height: 42px; border-radius: 14px; background: #e8f4e9; color: #287346; font-size: 23px; }
    h1 { margin: 0; font-size: 18px; letter-spacing: -.02em; }
    .sub { margin-top: 3px; color: #738078; font-size: 13px; }
    .guest { padding: 9px 13px; border: 1px solid #dce8dd; border-radius: 999px; background: #f7fbf6; color: #386447; font-size: 13px; white-space: nowrap; }
    .workspace { flex: 1; min-height: 0; display: grid; grid-template-columns: minmax(0, 1fr) 310px; }
    .chat-panel { display: flex; flex-direction: column; min-width: 0; min-height: 0; }
    #messages { flex: 1; overflow-y: auto; padding: 26px; display: flex; flex-direction: column; gap: 16px; }
    .welcome { margin: auto; max-width: 430px; text-align: center; color: #738078; line-height: 1.6; }
    .welcome strong { display: block; margin-bottom: 8px; color: #24352b; font-size: 22px; }
    .row { display: flex; }
    .row.user { justify-content: flex-end; }
    .bubble { max-width: min(680px, 88%); padding: 13px 16px; border-radius: 17px; background: #f0f4f0; line-height: 1.55; white-space: pre-wrap; overflow-wrap: anywhere; }
    .user .bubble { color: white; background: #287346; border-bottom-right-radius: 5px; }
    .assistant .bubble { border-bottom-left-radius: 5px; }
    .approval { width: min(680px, 90%); padding: 17px; border: 1px solid #f0d7a7; border-radius: 16px; background: #fffaf0; }
    .approval h3 { margin: 0 0 6px; font-size: 14px; color: #79500f; }
    .approval p { margin: 0; line-height: 1.5; white-space: pre-wrap; }
    .approval-actions { display: flex; gap: 9px; margin-top: 14px; }
    button { border: 0; border-radius: 11px; padding: 11px 15px; font: inherit; font-weight: 650; cursor: pointer; }
    button:disabled { opacity: .5; cursor: not-allowed; }
    .approve { background: #287346; color: white; }
    .reject { border: 1px solid #e8c6c2; background: white; color: #9c3931; }
    .composer { padding: 17px 22px 20px; border-top: 1px solid #e8eee8; background: #fcfdfb; }
    form { display: flex; align-items: flex-end; gap: 10px; }
    textarea { flex: 1; resize: none; max-height: 130px; min-height: 48px; padding: 13px 15px; border: 1px solid #dce5dc; border-radius: 14px; font: inherit; outline: none; }
    textarea:focus { border-color: #6ea780; box-shadow: 0 0 0 3px #28734618; }
    #send { min-width: 86px; height: 48px; background: #287346; color: white; }
    .hint { margin: 9px 4px 0; color: #89938c; font-size: 12px; }
    .error { color: #9c3931; }
    .sidebar { min-height: 0; overflow-y: auto; padding: 20px 17px; border-left: 1px solid #e8eee8; background: #fbfcfa; }
    .side-heading { display: flex; align-items: center; justify-content: space-between; gap: 8px; margin-bottom: 4px; }
    .side-heading h2 { margin: 0; font-size: 14px; }
    .side-note { margin: 5px 0 12px; color: #87918a; font-size: 11px; line-height: 1.4; }
    .activity-feed { display: flex; flex-direction: column; gap: 9px; max-height: 440px; overflow-y: auto; }
    .event { padding: 10px; border-left: 3px solid #8eaa94; border-radius: 0 9px 9px 0; background: white; }
    .event.approval-event { border-left-color: #d29a39; background: #fffaf0; }
    .event-label { margin-bottom: 5px; color: #53665a; font-size: 11px; font-weight: 700; text-transform: uppercase; letter-spacing: .04em; }
    .event-text { color: #405047; font-size: 12px; line-height: 1.45; white-space: pre-wrap; overflow-wrap: anywhere; }
    .activity-empty { color: #87918a; font-size: 12px; line-height: 1.5; }
    @media (max-width: 820px) { body { padding: 0; } .shell { width: 100%; height: auto; min-height: 100vh; border: 0; border-radius: 0; } .workspace { grid-template-columns: 1fr; } .sidebar { border-left: 0; border-top: 1px solid #e8eee8; } .activity-feed { max-height: 260px; } }
    @media (max-width: 600px) { header { padding: 17px; } #messages { padding: 18px; min-height: 340px; } .composer { padding: 13px; } .guest { font-size: 11px; padding: 8px 10px; } }
  </style>
</head>
<body>
  <main class="shell">
    <header>
      <div class="brand"><div class="sun">☀</div><div><h1>Sunrise Concierge</h1><div class="sub">Your hostel stay, made easier</div></div></div>
      <div class="guest">Logged in · Room 305</div>
    </header>
    <div class="workspace">
      <section class="chat-panel">
        <section id="messages" aria-live="polite">
          <div class="welcome"><strong>Good day, Alex.</strong>Ask about your booking or the kitchen. I can help with both, and I’ll ask before placing an order or requesting a booking change.</div>
        </section>
        <div class="composer">
          <form id="form"><textarea id="message" rows="1" placeholder="Message the concierge…" aria-label="Message"></textarea><button id="send" type="submit">Send</button></form>
          <div class="hint">Your guest identity is provided by the app and cannot be changed in chat.</div>
        </div>
      </section>
      <aside class="sidebar">
        <section>
          <div class="side-heading"><h2>Agent activity</h2><span class="sub">Live</span></div>
          <p class="side-note">Delegation, specialist tools, approvals, and replies.</p>
          <div id="activity" class="activity-feed" aria-live="polite"><div class="activity-empty">Agent calls will appear here as you chat.</div></div>
        </section>
      </aside>
    </div>
  </main>
  <script>
    const messages = document.getElementById("messages");
    const activity = document.getElementById("activity");
    const form = document.getElementById("form");
    const input = document.getElementById("message");
    const send = document.getElementById("send");
    let waitingForDecision = false;
    let lastEventId = 0;

    function bubble(text, role, error = false) {
      const row = document.createElement("div");
      row.className = "row " + role;
      const box = document.createElement("div");
      box.className = "bubble" + (error ? " error" : "");
      box.textContent = text;
      row.appendChild(box);
      messages.appendChild(row);
      messages.scrollTop = messages.scrollHeight;
      return row;
    }

    function setBusy(busy) {
      send.disabled = busy || waitingForDecision;
      input.disabled = busy || waitingForDecision;
    }

    async function post(url, body) {
      const response = await fetch(url, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body)
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || "Request failed.");
      return data;
    }

    function activityLabel(text) {
      if (text.includes("[delegate -> booking_specialist]")) return "Delegation · Booking";
      if (text.includes("[delegate -> kitchen_specialist]")) return "Delegation · Kitchen";
      const tool = text.match(/\[specialist tool -> ([^\]]+)\]/);
      if (tool) return "Specialist MCP tool · " + tool[1];
      if (text.includes("[APPROVAL]")) return "Approval requested";
      if (text.includes("guest decision:")) return "Guest decision";
      if (text.startsWith("You:")) return "Guest message";
      if (text.startsWith("Concierge:")) return "Concierge reply";
      if (text.includes("BLOCKED:")) return "Context safety check";
      return "Agent trace";
    }

    async function loadActivity() {
      try {
        const response = await fetch("/api/events?after=" + lastEventId);
        const data = await response.json();
        for (const event of data.events) {
          lastEventId = Math.max(lastEventId, event.id);
          const item = document.createElement("article");
          item.className = "event" + (event.text.includes("[APPROVAL]") ? " approval-event" : "");
          const label = document.createElement("div");
          label.className = "event-label";
          label.textContent = activityLabel(event.text);
          const content = document.createElement("div");
          content.className = "event-text";
          content.textContent = event.text.trim();
          item.append(label, content);
          activity.appendChild(item);
        }
        const empty = activity.querySelector(".activity-empty");
        if (data.events.length && empty) empty.remove();
        activity.scrollTop = activity.scrollHeight;
      } catch (_) {
        // The chat remains usable if the optional trace panel cannot refresh.
      }
    }

    function showApprovals(approvals) {
      waitingForDecision = true;
      setBusy(false);
      bubble("Please review each proposed action. The action will only run after you approve it.", "assistant");
      const decisions = {};
      const cards = [];
      for (const item of approvals) {
        const card = document.createElement("article");
        card.className = "approval";
        const title = document.createElement("h3");
        title.textContent = item.tool.replaceAll("_", " ");
        const summary = document.createElement("p");
        summary.textContent = item.summary;
        const actions = document.createElement("div");
        actions.className = "approval-actions";
        for (const [label, value, style] of [["Approve", true, "approve"], ["Reject", false, "reject"]]) {
          const button = document.createElement("button");
          button.type = "button";
          button.className = style;
          button.textContent = label;
          button.addEventListener("click", () => {
            if (item.id in decisions) return;
            decisions[item.id] = value;
            button.textContent = value ? "Approved" : "Rejected";
            actions.querySelectorAll("button").forEach((control) => { control.disabled = true; });
            if (Object.keys(decisions).length === approvals.length) finishApproval(decisions, cards);
          });
          actions.appendChild(button);
        }
        card.append(title, summary, actions);
        messages.appendChild(card);
        cards.push(card);
      }
      messages.scrollTop = messages.scrollHeight;
    }

    async function finishApproval(decisions, cards) {
      for (const card of cards) card.querySelectorAll("button").forEach((button) => { button.disabled = true; });
      setBusy(true);
      try {
        const result = await post("/api/approval", { decisions });
        cards.forEach((card) => card.remove());
        waitingForDecision = false;
        if (result.status === "approval_required") showApprovals(result.approvals);
        else bubble(result.reply, "assistant");
      } catch (error) {
        waitingForDecision = false;
        cards.forEach((card) => card.remove());
        bubble(error.message, "assistant", true);
      } finally {
        setBusy(false);
      }
    }

    form.addEventListener("submit", async (event) => {
      event.preventDefault();
      const text = input.value.trim();
      if (!text || waitingForDecision) return;
      bubble(text, "user");
      input.value = "";
      setBusy(true);
      try {
        const result = await post("/api/chat", { message: text });
        if (result.status === "approval_required") showApprovals(result.approvals);
        else bubble(result.reply, "assistant");
      } catch (error) {
        bubble(error.message, "assistant", true);
      } finally {
        setBusy(false);
      }
    });

    input.addEventListener("keydown", (event) => {
      if (event.key === "Enter" && !event.shiftKey) {
        event.preventDefault();
        form.requestSubmit();
      }
    });
    loadActivity();
    window.setInterval(loadActivity, 900);
  </script>
</body>
</html>"""


def _result(web_app: FastAPI, result):
    interrupts = result.get("__interrupt__", [])
    if interrupts:
        approvals = [
            {"id": item.id, "tool": item.value["tool"], "summary": item.value["summary"]}
            for item in interrupts
        ]
        web_app.state.pending = approvals
        for item in approvals:
            out(f"\n[APPROVAL] {item['tool']}: {item['summary']}", show=False)
        return {"status": "approval_required", "approvals": approvals}

    web_app.state.pending = None
    reply = result["messages"][-1].text
    action_result = web_app.state.context.action_result
    if action_result and not action_result["confirmed"]:
        reply = action_result["reply"]
    web_app.state.context.action_result = None
    out("Concierge: " + reply, show=False)
    return {"status": "complete", "reply": reply}


@app.get("/", response_class=HTMLResponse)
async def home():
    return PAGE


@app.get("/api/events")
async def events(after: int = 0):
    return {"events": [event for event in TRACE_EVENTS if event["id"] > after]}


@app.post("/api/chat")
async def chat(request: ChatRequest):
    if app.state.pending:
        raise HTTPException(status_code=409, detail="Resolve the pending approval before sending another message.")
    out(f"\nYou: {request.message}", show=False)
    app.state.context.action_result = None
    try:
        result = await app.state.orchestrator.ainvoke(
            {"messages": [{"role": "user", "content": request.message}]},
            app.state.config,
            context=app.state.context,
        )
    except Exception as exc:
        logger.exception("Concierge request failed")
        raise HTTPException(status_code=500, detail=f"Concierge request failed: {exc}") from exc
    return _result(app, result)


@app.post("/api/approval")
async def approval(request: ApprovalRequest):
    pending = app.state.pending
    if not pending:
        raise HTTPException(status_code=409, detail="There is no pending approval.")
    expected = {item["id"] for item in pending}
    if set(request.decisions) != expected:
        raise HTTPException(status_code=400, detail="Submit one decision for every pending action.")
    for item in pending:
        decision = "approved" if request.decisions[item["id"]] else "rejected"
        out(f"  guest decision: {decision}", show=False)
    resume = {key: {"approve": value} for key, value in request.decisions.items()}
    try:
        result = await app.state.orchestrator.ainvoke(
            Command(resume=resume),
            app.state.config,
            context=app.state.context,
        )
    except Exception as exc:
        app.state.pending = None
        logger.exception("Approval continuation failed")
        raise HTTPException(status_code=500, detail=f"Approval continuation failed: {exc}") from exc
    return _result(app, result)


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=int(os.getenv("WEB_PORT", "7860")))
