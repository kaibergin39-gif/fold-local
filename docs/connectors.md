# Local MCP connectors

Open **Connectors** to run four read-only tools on two bundled Model Context Protocol (MCP) servers. Everything runs on the Mac. You can use the tools without asking the model for help.

| Server | Tool | Example |
| --- | --- | --- |
| Dates | Move a deadline | Select Friday, 8 January 2027 and enter 1. The next weekday is Monday, 11 January. Negative values move backward. |
| Dates | Count weekdays | Count from 8 to 11 January 2027. Both endpoints count, giving two weekdays and four calendar days. |
| Documents | Find passages | Select a document and type a phrase. See the total number of literal, case-insensitive matches and up to eight excerpts with line numbers. |
| Documents | Profile a CSV | Select a comma-separated table with a header row. Get the row count, distinct and missing values for each column, and sums for plain decimal columns. |

## Run a tool

1. Choose a tool or type “Count weekdays in March 2027” and choose **Suggest tool**. Only this request goes to the local model. It proposes editable values. Check the tool and dates before continuing.
2. Enter the values or select a file. Fold extracts the text of that one file locally. **Review inputs** lets you verify what the MCP server will receive. Expand **View … characters** to inspect the full extracted text.
3. Choose **Allow once**. To reuse permission, check **Allow this tool in this tab** before running. You still control each call. **Decline** returns to the form without starting the tool.
4. Results appear in the dialog. **Insert into chat** puts the result in an editable local draft. Review any copied document content and add your question before sending.

Date calculations use Monday through Friday. No holidays, time zones or personal calendars are consulted. The starting date stays unchanged for a zero-day shift. Shifts are limited to 3,650 weekdays in either direction.

The document picker supports TXT, MD, PDF with selectable text, DOCX and CSV up to 5 MiB and 24,000 extracted characters. The CSV tool supports up to 32 columns and sums plain numbers with up to 14 integer digits and eight fractional digits. It skips blanks and treats formulas, currency symbols and localized separators as text. It never evaluates formulas.

## Manage permissions

**Connectors → Permissions** lists the tools allowed in this tab. Choose **Revoke** on one or **Reset permissions and activity** for all of them. A Dates grant covers that tool with different dates. A Documents grant covers a single tool and only the reviewed filename and extracted content. Editing the file or choosing a different one requires fresh approval. Replacing a grant for one document ends the previous grant for that tool.

Grants are scoped to a random tab identifier held in memory. Refreshing or closing a tab loses the identifier. The server discards inactive entries on the next connector request after 30 minutes. Only the latest 24 activity entries are kept, with tool names, actions and times. The grant store uses fingerprints to match file contents. It does not retain the text, prompts, filenames or results. A result you insert into a chat is governed by that chat's retention settings.

## Implementation and verification

Fold uses the MCP Python SDK over standard input and output. Each authorized call launches a fixed server in isolated Python mode, checks its identity and read-only tool inventory, invokes the requested tool and shuts down the worker. A five-minute, single-use review ticket binds the tab, tool and arguments. A document worker receives extracted text and any search phrase. Neither server receives document paths, browser cookies or private model credentials. No tool accepts file writes or network requests. Their Python audit hook blocks networking as an additional safeguard. The workers still run under your macOS account, so only the bundled server code is allowed.

This release supports the two bundled servers. Arbitrary server commands, remote MCP endpoints and unattended connector calls are disabled. The model's optional suggestion step has no executable tools or access to the selected document.

Run the Python tests from the project directory. With Fold running, the browser checks exercise the local tools using synthetic data.

```sh
.venv/bin/python -B -m unittest discover -s tests -p test_connectors.py -v
(cd web && npm test -- connectors.spec.ts)
```
