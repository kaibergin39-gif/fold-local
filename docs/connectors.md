# Connectors

Fold bundles 13 read-only MCP tools on three local servers. Open **Library → Connectors** in the sidebar or **+ → Local tools** in the chat composer. No separate MCP installation is required.

## Try it in chat

1. Send **Count weekdays in March 2027** in local chat. Fold proposes the date range. No tool has run yet.
2. Check the dates, select **Review inputs**, then **Allow once**. The conversation shows 23 weekdays and 31 calendar days. Weekends are excluded and public holidays count as weekdays.
3. Ask a follow-up. The local model can use the displayed result as reference material. The tool does not give the model access to the underlying files.

Fold matches common short tasks locally when you submit them. If a suggestion misses your intent, use **Send as a normal chat instead**. For other tasks, open **+ → Local tools**, describe what you want, and select **Suggest tool**. Ambiguous requests can use the local Pydantic AI agent. The suggestion step only receives the task description. It cannot grant permissions or call a tool.

## Local tools

| Tool | Example |
| --- | --- |
| Move a deadline | Move 8 January 2027 forward by one weekday to Monday 11 January. Negative values move backward. |
| Count weekdays | Count both endpoints of a date range. |
| Compare time zones | Find the overlap between 09:00 and 17:00 working days in London and New York. |
| Find calendar gaps | Choose a day, time zone and exported .ics file. Only simple, nonrecurring events are supported. |
| Profile a CSV | Inspect distinct values, blanks and numeric totals. |
| Profile a sheet | Choose a visible XLSX sheet or CSV. Inspect numeric ranges and totals. |
| Group and total | Sum costs by department with source cell references. |
| Compare sheets | Match rows by an item ID and compare a numeric column across two sheets. |
| Find passages | Search for a literal phrase in one file. |
| Search selected files | Compare exact excerpts from two to six documents. |
| Compare documents | Show earlier and revised text with line numbers in each extracted document. |
| Read a scan | Extract a photo or one PDF page with Apple Vision. Check the text before confirming. |
| Read a saved email | Inspect a selected .eml file and possible requests without opening an inbox. |

**Spreadsheets.** Use a header row and up to 2,000 data rows, 32 columns and 24,000 characters per sheet. Comparisons require matching headers, unique row keys and plain decimal amounts. Fix blank amounts, inconsistent currency codes, duplicate keys and formulas before comparing. Fold never evaluates formulas. Review the units yourself, especially when a currency column is missing. Blank or non-tabular cover sheets can be skipped using the sheet selector.

**Documents.** Select TXT, Markdown, DOCX, CSV or a PDF with selectable text. Each file is limited to 5 MiB and 24,000 extracted characters. The combined limit for multi-file search is 48,000 characters. Comparisons operate on extracted text, so check the originals for formatting, images, tracked edits and information omitted during extraction. Use small UTF-8 exports for .eml and .ics. The entire export is part of the approval, even when only a few fields appear in the result.

**Scans.** Apple Vision and the optional native Mac helpers require Xcode Command Line Tools on macOS 26. Select a PNG, JPEG or unlocked PDF up to 5 MiB. Choose the page and press **Read page locally**. Inspect the original alongside the extracted text. Correct prices and any highlighted lines before confirming. When all reviewed rows have the same number of tab-separated cells, **Total reviewed rows** passes the table to the column picker for a separate approval. The first row supplies the headers.

## Combine results

Open **Library → Connectors → Workflows**. Each step has its own file selection and approval. The first result stays in the dialog while you check the second. Closing the dialog discards the working copy.

- **Review a supplier change** combines a price comparison with changed agreement text.
- **Prepare a project reply** combines a saved email with evidence from selected files.
- **Plan a call** compares working hours, then checks an exported calendar for gaps. Confirm all participants' availability before booking.

Download a Word or PowerPoint file, or insert the result and a proposed request into a local draft. Downloads are unencrypted. A draft can be edited before sending. Chat retains results in the current tab and can include them in a project snapshot you explicitly save.

## Optional apps

The **Apps** tab uses dedicated readers with fixed destinations. It does not install arbitrary external MCP servers. Opening this tab does not probe accounts, request system access or initiate external lookups.

| Reader | What you approve |
| --- | --- |
| Mac apps | One local calendar or reminders list by exact name and day. Apple requires [full access](https://developer.apple.com/documentation/eventkit/accessing-the-event-store) for live reads. Fold only returns busy intervals or up to 20 due reminder titles. Synced calendars and lists are excluded. Notes use one selected export. |
| Research library | Search an enabled [local Zotero API](https://www.zotero.org/support/dev/web_api/v3/local_api) on this Mac or select a CSL JSON export up to 1 MiB and 100 records. |
| Crossref | Review up to five exact DOI requests to api.crossref.org. The service sees your IP and the identifiers. Matching metadata cannot establish that a paper supports a claim. |
| GitHub | Review two public searches sent to api.github.com for one repository and a period of 1–31 UTC days. Results include up to ten merged pull requests and ten issues opened in the window that remain open. No account or token is used. |
| Microsoft 365 | Disabled. The Softeria notice has no connection, installation or sign-in action. On a corporate network or managed device, or with a work account, ask IT before connecting any third-party tool. [Microsoft's recommended policy](https://learn.microsoft.com/en-us/entra/identity/enterprise-apps/manage-app-consent-policies#microsoft-recommended-user-consent-policy) restricts user consent for mail and chat reads. |

## Permissions

**Review inputs** shows the data Fold will send to a local MCP server. The server receives the selected content over standard input. It cannot choose a path, server command or network destination. A single-use ticket expires after five minutes and binds the exact call to the current tab. The client checks the worker identity, tool inventory and read-only annotations on each launch.

**Allow this tool in this tab** can save a local permission. Changing a file, sheet, second input or corrected scan requires fresh permission. You still start each call yourself. A date tool can reuse permission for new dates and a passage search can reuse permission for a different phrase in the same selection. Use **Permissions** to revoke a grant or clear activity. Grants expire after 30 minutes of inactivity or become inaccessible after a refresh. The local permission log keeps up to 24 tool actions without document contents or results. Native and online reads have separate one-time approvals. Revoke system-level access in macOS System Settings.

## Verification

Run the Python tests in the project directory. With Fold running, use the browser checks in the web directory. The native account and online tests use fixtures. The scan tests use synthetic documents and the real Vision framework on supported Macs.

```sh
.venv/bin/python -B -m unittest discover -s tests
cd web
npm test -- connectors local-tools office-export mac-imports github-brief library-checks
```
