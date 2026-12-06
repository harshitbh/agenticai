# Demo video run-through

Aim for a 2–3 minute recording.

1. Show the two Google Sheets tabs and their header rows.
2. Open the workflow and briefly point out the manual input, redaction/enrichment Code node, AI Agent with its two Google Sheets tools, output checks/retry loop, decision validation, and final summary.
3. Run a payment example: 250 customers, 20 minutes, checkout failing with “Something went wrong.” Show the Payments backend recommendation, contact/channel, and an incident-history citation if the agent finds INC-101.
4. Change only the report to search returning no products, set 80 customers and 10 minutes, then run again. Show the Catalog and search recommendation and the clear no-match statement.
5. Briefly show the redaction code or test input containing dummy email/phone/token values and verify the Code node output contains placeholders rather than those values.
6. Show the final human-readable output and mention that a failed validation gets at most two retries before manual routing.

Use synthetic contact information only in the video. Do not expose credentials, real customer messages, or secrets.

## Before submission

- Export the final workflow from n8n after credentials and spreadsheet selection are configured. Never include credential secrets in the JSON.
- Save the exported JSON and the short demo video with the assignment submission.
- If you changed the sheet rows, update the Output Checks allow-lists and re-run the examples.
