# Design note

## Why use an orchestrator and two specialists?

The guest needs one place to talk, but booking and kitchen requests have different rules and tools. The
orchestrator is that single point of contact. It keeps the conversation history, decides which specialist
should handle a request, sends that specialist a complete instruction, and combines the result for the guest.
The specialists do not depend on seeing the conversation.

In `app.py`, `as_tool()` wraps each specialist as a tool and `build_orchestrator()` gives those tools to the
orchestrator. A booking question goes to the Booking specialist; a food request goes to Kitchen. A request
that spans both areas can be delegated to both. One agent with all four business tools might have been
simpler, but it would have no code-enforced boundary between booking and kitchen access.

## How are tool access and approval enforced?

The MCP server exposes the business tools. Each specialist loads the server tools as an MCP client, then
`pick()` restricts its tools to the names in its `ALLOW` entry. `guard()` raises an error if an unexpected
tool is present. The allow-list tests check both directions: Kitchen must not receive Booking tools, and
Booking must not receive Kitchen tools.

The `APPROVAL` configuration marks checkout/check-in requests and orders as approval-required. `Gate`
first runs the tool in dry-run mode so invalid requests can be rejected without asking the guest to approve
them. For a valid proposal, it interrupts the conversation with a summary and runs the real tool only after
approval. The app resumes the interrupted conversation with the guest's decision. A system prompt alone
cannot enforce this: it guides the model, but code must control whether a side-effecting tool actually runs.

The app also supplies the guest context (`G001`, room `305`). The MCP interceptor injects that context into
tool calls and blocks conflicting guest or room values. The model does not get these fields in its tool
schema. For the demo, the web page shows a live side panel of delegations, specialist tool calls, approvals,
and replies, but does not expose other guests' information. It uses the same orchestrator and approval gate
as the CLI.

## How did I test the hard cases?

I ran `pytest -q`; the tests cover specialist allow-lists, approval and rejection behavior, context injection
and blocking, booking status and date/time validation, kitchen-closed and out-of-stock errors, and order
preview versus commit. They also check the menu edge cases and the trace-event feed. The agent model is not
needed for those focused tests. The reference prompts are run
separately through the app so their delegation, approval prompts, follow-up behavior, and final replies can
be inspected in `traces.txt`. For the loop-limit demonstration, `LIMIT_DEMO=1` lowers the menu tool limit so
repeated calls can be shown stopping with a limit message.
