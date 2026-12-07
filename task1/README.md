# Sunrise Hostel Concierge (orchestrator + 2 specialists, MCP)

## Git Repository
https://github.com/harshitbh/agenticai.git

Orchestrator (memory, no business tools) -> `booking_specialist` / `kitchen_specialist` (used as tools)
-> MCP server `server.py` (4 tools over streamable HTTP, mock data in `data/`). Built with LangChain v1 `create_agent`,
LangGraph and `langchain-mcp-adapters`. All data is mock.

## Setup (Python 3.11+)
1. Copy `.env.example` to `.env` and choose a model provider:
   - **OpenAI API:** set `LLM_PROVIDER=openai`, `LLM_MODEL` to your model name, and `OPENAI_API_KEY`.
   - **LM Studio:** set `LLM_PROVIDER=lmstudio`, load a tool-calling instruct model, start its server, and set
     `LMSTUDIO_MODEL` to the loaded model id. The default server URL is `http://localhost:1234/v1`;
     override it with `LMSTUDIO_URL` if needed.
   The `.env` file is loaded automatically. Environment variables already set in PowerShell take precedence.
   API usage may incur provider charges; a remote API avoids local model inference but depends on your
   network and provider latency.
2. In PowerShell, install and test:
```
pip install -r requirements.txt
pytest -q
```
3. Terminal 1, the MCP server (persistent process; `KITCHEN_NOW` sets the mock kitchen clock):
```
$env:KITCHEN_NOW = "08:00"
python server.py                           # http://127.0.0.1:8000/mcp
```
4. Terminal 2, the app (logged in as G001 / room 305; output appends to `traces.txt`):
```
$env:HOSTEL_TODAY = "2026-11-29"
python app.py
```
`HOSTEL_TODAY` fixes the app's date for repeatable reference prompts; remove it to use the system date.
Breakfast is 07:00-10:00, so `KITCHEN_NOW=08:00` makes the kitchen open for the demo. Restart the server
without that variable to see the "kitchen closed" reply.

## Web demo
With your configured model provider and the MCP server running, open a third PowerShell terminal:
```
$env:HOSTEL_TODAY = "2026-11-29"
python web_ui.py
```
Open `http://127.0.0.1:7860`. The page uses the same orchestrator and approval gate as the CLI. It shows
proposed actions with separate Approve and Reject buttons, and keeps the demo guest fixed as G001 / room
305 (Alex Morgan). The page does not display other guests' information. Its side panel shows live
delegation, specialist tool, approval, and reply events. The menu includes continental options such as
pancakes, tomato pasta, garlic bread, and Margherita pizza. The server binds to localhost only.

## Reference prompts
Run R1-R7 in one session in order (R4 is two messages). The completed real runs in `traces.txt`
include the user messages, delegations, approval decisions, and replies. The order or booking action
runs only after approval.

## Where each requirement lives
| Requirement | Where |
|---|---|
| MCP server, 4 tools | `server.py` (streamable HTTP) |
| Specialists are MCP clients | `build_specialist()`: each opens its own `MultiServerMCPClient` and loads its tools |
| Specialists as tools | `as_tool()` / `build_orchestrator()` in `app.py` |
| Limits (model + per-tool, every agent) | `MODEL_CALLS`, `TOOL_CALLS`, `limits()` |
| Allow-lists in code + test | `ALLOW`, `pick()`, `guard()`; `test_app.py` |
| Approval in code | `APPROVAL` config -> `Gate` middleware (dry-run check, then `interrupt()`); resume loop in `main()` |
| Memory | `InMemorySaver` + `thread_id` on the orchestrator only |
| Context (extra credit) | `Ctx`, `inject_ctx()` MCP interceptor, `hide_args()` hides id/room from the model; R6 is blocked |
| Errors / ask when unclear / faithful reports | server error returns + specialist and orchestrator prompts |

## Limit demo (for the video)
```
$env:LIMIT_DEMO = "1"
python app.py                       # server still running with KITCHEN_NOW=08:00
You: Check the menu three separate times and tell me each time if the kitchen is open.
```
`get_menu` is capped at 1 call per request, and the Kitchen specialist is capped at 2 calls. The model may
reach either limit first; show and describe the actual limit message from the run. Other caps are in
`MODEL_CALLS` and `TOOL_CALLS` at the top of `app.py`.

## Notes
Orders reduce stock and booking requests are recorded as `pending_action` in the server's memory only;
restarting the MCP server resets the mock state. R6 is blocked because the model cannot see or set the
room; the context interceptor only supplies the logged-in room 305.
