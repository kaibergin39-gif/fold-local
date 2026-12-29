# Agent mode

Open **Agent mode** in Fold’s sidebar or **Workflows → Agent editor** on the home screen. The editor’s **Library** holds sample workflows and saved templates. Connect local actions and optional public lookups on the canvas. A decision chooses one path based on the previous result. Run it in the editor or schedule it and review the result in **Agent Inbox**.

![Meeting follow-up in the Fold node editor](previews/agent-mode.png)

## First run

1. Open **Meeting follow-up**. The input already contains fictional notes.
2. Select **Open questions?** to see the question that controls the two paths.
3. Choose **Run workflow**, review the scope and select **Approve and run**.
4. Green connections show which path ran. Expand the decision under **Run history** to see the evidence. The model must quote the input for an automatic decision. A matching quotation can still be misinterpreted.
5. Choose **Back to editor**. Replace the last two sentences in the input with “The loading entrance is East. All decisions are final and no questions remain open.” Run again to try the recap path.

For a quick test without the model, open **Library → Working days**. Select **Count weekdays**, enter 1–31 March 2027, review the run and choose **Allow once**. The result is 23 weekdays, including both endpoints and ignoring holidays.

## Build a workflow

Choose **Library → Blank workflow**. Select the input and click an action to insert it on the existing connection. Selecting a decision first lets you choose which path to extend. You can also drag a node from the palette to place it without a connection.

Drag from a bottom dot to the top dot of the next node. Alternatively, select a node and choose **Next node**, **If yes** or **If no**. Connecting an occupied output replaces its link. Select a line and choose **Disconnect link** to remove it. Select **Arrange nodes** beside the zoom controls to tidy up the canvas. On small screens, use **+** to open the palette.

Each workflow starts with one input. Every branch needs a destination and every path must end in an output. Branches may meet again at the same node. Fold checks for disconnected nodes and prevents loops. Undo and redo cover graph edits. Removing a tool discards its file selections.

| Node | What goes to the next step |
| --- | --- |
| Input | Typed text or one TXT, Markdown, CSV, DOCX or text-based PDF file. Optional before an online node or a tool with its own inputs. |
| AI writer | The local model’s reply to your instructions, using the previous output as reference material. Choose up to three skills per writing step. |
| Ask project | An answer based on matching passages from one unlocked project, with optional personal memory and skills. Check the passages under **Run history**. All project nodes share the same project and memory setting for the run. |
| Local tool | One of the [13 local MCP tools](connectors.md). Normally the result is appended to the incoming text. **Find passages** and **Profile a CSV** can read the previous output directly and replace it with their result. |
| Web browsing | One Mwmbl search or a public HTTPS starting page. Optionally render JavaScript or follow up to two relevant links. Appends a cited answer and source links to the incoming text. |
| Deep Research | A multi-pass report with citations and source links, appended to the incoming text. Choose 1–4 searches and 0–8 page reads. |
| Specialist | The checked result from a [Meeting, Brief or Edit workflow](workflows.md). If verification fails after revision, the run stops. |
| Decision | The unchanged input follows **Yes** or **No**. Choose an evidence-based AI question, a case-insensitive phrase match or a numeric threshold. Ambiguity in an AI or numeric decision pauses the run for you. |
| Human review | The text you approve, including your edits. |
| Output | Ends the run. Copy the result or download an unencrypted text file. Eligible results can also open in a new local chat draft. |

## Try a public lookup

- **Library → Web briefing** starts with a Wikipedia page about Apollo 11. Select **Public lookup** to change the URL or switch to **Search the web**. Choose **Run workflow → Approve and run**, check the public field and choose **Allow once**.
- **Library → Deep Research report** compares MLX and Core ML. Select **Compare sources** to change the topic or the default budget of two searches and four page reads. Zero page reads uses search excerpts only. Failed attempts count toward the budget. At **Human review**, expand the sources, check for missing evidence and edit the report before continuing.

Only the fixed public fields guide online requests. Fold never fills them from earlier nodes, files, skills, projects or memory. Keep private details out of these fields, including URL parameters. Mwmbl receives search terms and public sites receive page requests. Each lookup can follow up to four redirects. If a draft fails citation checks, Fold can show labeled excerpts from the same lookup. It stops if it cannot find suitable evidence.

If a later writer changes or drops citations, check the original online step under **Run history**. For long reports, connect Deep Research directly to review or output. A writer, specialist or project node accepts up to 24,000 incoming characters and an AI decision accepts 20,000.

## Browser controls

Choose **Library → Explore a site**. The sample starts at the Python documentation home page. Review the URL and goal, then choose **Allow once**. Compare the tutorial and library citations at the review step. Edit the URL and goal to reuse the workflow on another public site.

In chat, click **Web** to show **Page reader** below the search field. You can choose a reader before pasting a public HTTPS link. Choose **Text only** to switch back to keyword search. **Research** and **Deep Research** offer the browser options when you allow at least two page reads.

| Reader | Web | Research |
| --- | --- | --- |
| Text only | Read a page without running its scripts. | Read ranked results within the approved budget. |
| [Playwright](https://github.com/microsoft/playwright-python) | Render a single public page in temporary Chromium. | Retry unreadable text or a JavaScript placeholder when another page read is available. |
| [Agent Browser](https://github.com/vercel-labs/agent-browser) | Render the starting page. Inspect accessible link names and destinations and follow up to two matches. | Use the public topic to select links from ranked results. Each attempted page, including linked pages, spends one read. |

**Follow links** ranks labels and URL paths locally against your public goal. Use specific words such as “warranty” and “returns”. Fold stops early if it finds no matching links. It can follow ordinary links but cannot operate buttons, fill forms or log in. A single site may supply several pages. Check source independence before relying on a comparison.

Each rendered page uses a fresh profile. Fold connects Agent Browser only to the temporary local tab. Chromium runs offline while Fold’s HTTPS worker fetches the page and up to 24 extra same-origin scripts, styles or data requests. These requests are separate from the page count. The worker checks public addresses and the original HTTPS host on every hop, including up to four redirects per request. It sends GET requests without browser cookies or credentials. Sites see your IP and requested URLs. Pages that depend on third-party domains or login can be incomplete.

Browser sessions run one at a time. A failed research session consumes its reserved page allowance. A successful one returns unused reads. Choose **Stop** to interrupt a run. Templates remember reader settings and the public goal. Approval lasts for one run only. Choose **Text only** on every online node to schedule a workflow. Search **Activity log** for “Playwright” or “Agent Browser” to find runs with that reader selected.

## Other examples

- **Supplier review** compares sheets by a unique key and an amount column. The example uses a strict increase above 500 in the selected column’s units. An increase of 540 triggers a comparison of the two agreements. Exactly 500 skips it. Prepare both sets of files before running. Only tools on the chosen path request approval. Check the draft at the human review step.
- **Project update** retrieves progress and commitments from your chosen project. Verify the source passages before the writer drafts the update. Try attaching the [weekly update skill](weekly-update.skill.md) to the writer.
- **Number above** accepts a single decimal number without units, or takes the net change from **Compare sheets** or the count from **Count weekdays** immediately before it. Other text requires a human choice.

## Saving and permissions

**Save → Save in vault** encrypts the workflow name, layout, connections, instructions, public requests and budgets, decision rules, tool choices, input bindings and library skill references. The vault can hold 50 workflows of up to 64 KiB each. Open **Library** to reuse or delete them. To rename a saved workflow, open it and change its name when saving. **Save a copy** needs a different name.

The input, tool arguments, files, tab-only skills, project selection, approvals and run history are excluded from templates. Reattach them when reopening. Keep confidential working material in the input, since node names and instructions are part of the template. Closing the editor or locking the vault clears the current run. Unsaved changes can also be lost if the project changes in another tab.

Each workflow can have up to 20 nodes. Interactive runs require an open editor and have a 10-minute limit, or 30 minutes with Deep Research, including approval time. Review each public request and each local MCP call separately. Chat permissions do not carry over. Agent mode cannot send messages, update memory or access Microsoft 365. Softeria stays disabled.

## Schedule a workflow

1. Unlock the vault, configure your workflow and choose **Schedule**. Choose **Now in background**, **Once later**, **Daily** or **Weekly**. Review the encrypted snapshot before approving it. It includes the graph, input text, tool arguments and supplied file data, project ID, memory setting and skill references. Use built-in or vault skills. Editing a template later leaves the schedule unchanged. Project searches use the current project.
2. Leave automatic online access off to review each lookup in **Agent Inbox**. If you grant it, the listed public requests and budgets apply on every run. Local MCP calls always wait for approval. Human reviews and uncertain decisions also wait in the Inbox.
3. Keep Fold running on an awake Mac with the vault unlocked. To continue past the idle timeout, open **Agent Inbox → Schedules** and enable **Keep vault unlocked for background tasks**. This keeps the entire vault unlocked on the local server even after closing the tab. Locking the vault or stopping Fold clears the override and interrupts active work.
4. Open **Agent Inbox** to search and filter runs, answer pending requests, inspect results or stop a run. A pending decision blocks the next run of that schedule. Use **Schedules** in the Inbox to run again, pause or remove a schedule. Pausing discards an unfinished run. Removing the schedule also deletes its snapshot. Finished results stay in the Inbox until deleted or aged out. An interrupted lookup is never automatically replayed for the same occurrence.

![A Deep Research run waiting for approval of its topic and browsing limits in Agent Inbox](previews/agent-inbox.png)

The vault accepts 30 agent schedules. Keep tool inputs under 192 KiB total per schedule. Fold retains up to 100 finished Inbox items within an 8 MiB limit, including archived items. Keep a separate copy of important results.

## Activity log

Open **Library → Activity log** in the sidebar. Try searching for “Deep Research” or a tool name, then filter by date, action or status. Entries describe how Fold was used, including elapsed time, workflow steps, approvals and outcomes where available. By default, entries exclude prompts, responses, file contents, filenames, URLs and project names. Search **Agent Inbox** for report text.

- **This tab** keeps the latest 500 entries in memory until reload, tab close or vault lock.
- **Encrypted** stores the latest 500 entries in your unlocked vault, including future background activity. Existing tab entries stay in the tab. Add a searchable label to an encrypted entry to find it by topic later.
- **Paused** stops new entries. Use **Clear log** while unlocked to erase both tab and encrypted history. Clearing activity leaves Inbox results and schedules intact.

**Include task titles** is optional and off by default. When encrypted recording is on, this can save up to 80 characters from the first line of a typed chat message, a public research topic or a workflow name as a searchable label. Fold skips common URL and credential patterns, but ordinary words can still reveal private information. Turning it off leaves saved labels in place. Edit a label or use **Clear log** to remove it.

The activity log covers actions in Fold’s browser interface and background runner. It does not record every API request. It is editable and designed for personal recall.
