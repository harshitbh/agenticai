# ShopNow incident router (n8n)

## Git Repository
https://github.com/harshitbh/agenticai.git

This project is an n8n workflow for a non-technical front-desk agent. It turns a plain-language report into one team recommendation, the on-call contact, and a safe first action. The workflow export is in [`workflow/shopnow_incident_router.json`](workflow/shopnow_incident_router.json); the sample Google Sheets data is in [`data/`](data/).

## What to do for the assignment

1. Import the workflow JSON into n8n.
2. Create the Google Sheet using the two CSV files and their exact tab names.
3. Connect Google Sheets and an OpenAI-compatible chat model credential to the imported nodes.
4. Run the workflow against at least two contrasting examples and record a short walkthrough showing tool calls, output checks, and synthetic-data redaction.
5. Submit the exported workflow JSON and demo video.

## Setup

1. Create a spreadsheet named **ShopNow Support Data**.
2. Add tabs named **Team Directory** and **Incident History**. Paste the corresponding CSV contents from `data/` into each tab, with the first row as headers.
3. In n8n, import `workflow/shopnow_incident_router.json`.
4. Open both **Team Directory Tool** and **Incident History Tool**. Select your Google Sheets credential, replace `REPLACE_WITH_GOOGLE_SHEET_ID` with the spreadsheet ID, and select the matching tab. Keep the existing tool descriptions.
5. Open **OpenAI Chat Model**, select your chat-model credential and a tool-calling model. The exported model is `gpt-4o-mini`; change it if your provider uses a different model name. A compatible hosted or self-hosted chat model can be used.
6. Open **Collect Front Desk Input** and edit its sample values for each run. Execute the workflow manually.

The spreadsheet ID is the value between `/d/` and `/edit` in the Google Sheets URL. Credentials are intentionally not included in the export. If the Google Sheets tool node in your installed n8n version presents a different selector UI, choose the same spreadsheet and tab there.

## Workflow and guardrails

`Manual Trigger → Collect Front Desk Input → Redact + Enrich → Incident Routing Agent → Output Checks → Decision Validation → Final Summary`

- **Input** is plain language plus approximate customer count and minutes since first report.
- **Redact + Enrich** masks email addresses, phone-like numbers, and long number/token strings in the two free-text fields before those fields reach the model. Severity is `high` for 1,000+ affected customers, or 100+ when payment/checkout/refund symptoms are reported; `medium` for 50+ customers or recognizable commerce/search symptoms; otherwise `low`. Urgency is `new` at 0–15 minutes, `ongoing` at 16–60, and `prolonged` after 60 minutes.
- The **Incident Routing Agent** can read only the Team Directory and Incident History tabs through two separate Google Sheets tools. It must use history when symptoms plausibly match, cite a real incident ID and resolving team, and state “None” when no match is found. It must not invent a contact or team.
- **Output Checks** verifies exact team names, on-call contact/channel values, incident IDs, and that high severity is not told to merely monitor. A failed check is sent back to the agent for at most two retries (three attempts total); a continued failure routes to manual handling.
- **Decision Validation** checks that high severity includes immediate escalation and that prolonged incidents have an empathetic, update-oriented customer message. A failed decision is routed to a person rather than silently presented as approved.
- **Final Summary** produces readable guidance instead of raw JSON.

The code-node validation allow-lists mirror the supplied sheet rows. If you add teams or incident IDs to the sheet, update the matching constants in **Output Checks** as well; this makes validation fail closed rather than trusting an unverified model answer.

## Suggested test runs

| Test | Example input | Expected outcome |
|---|---|---|
| Payment incident | “Checkout is failing at payment; customers see Something went wrong.” / 250 / 20 | Payments backend; use history and cite INC-101 if the match is confirmed; immediate on-call escalation |
| Search incident | “Search returns no products after the latest update.” / 80 / 10 | Catalog and search; no past incident match; contact from the directory |
| Prolonged widespread incident | “Customers cannot complete orders.” / 2,000 / 95 | High / prolonged; do not monitor only; urgent escalation and apologetic customer update |
| Redaction | Include a test email, phone number, and long numeric/token string in the report | The model receives masked values, not the originals |

Expected recommendations can vary with model output, but team/contact must match the directory, and any cited incident must exist in the history tab.

## Project files

- `workflow/shopnow_incident_router.json` — importable n8n workflow export.
- `data/team_directory.csv` — sample directory rows.
- `data/incident_history.csv` — sample past incident rows.
