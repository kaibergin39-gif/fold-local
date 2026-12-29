# Agent mode

Open **Agent mode** in Fold’s sidebar to connect local actions on a canvas. Each run follows the connections you draw. A decision chooses one path based on the previous result. You can inspect each step and stop the run at any time.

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
| Input | Typed text or one TXT, Markdown, CSV, DOCX or text-based PDF file. A tool with its own inputs can start with empty text. |
| AI writer | The local model’s reply to your instructions, using the previous output as reference material. Choose up to three skills per writing step. |
| Ask project | An answer based on matching passages from one unlocked project, with optional personal memory and skills. Check the passages under **Run history**. All project nodes share the same project and memory setting for the run. |
| Local tool | One of the [13 local MCP tools](connectors.md). Normally the result is appended to the incoming text. **Find passages** and **Profile a CSV** can read the previous output directly and replace it with their result. |
| Specialist | The checked result from a [Meeting, Brief or Edit workflow](workflows.md). If verification fails after revision, the run stops. |
| Decision | The unchanged input follows **Yes** or **No**. Choose an evidence-based AI question, a case-insensitive phrase match or a numeric threshold. Ambiguity in an AI or numeric decision pauses the run for you. |
| Human review | The text you approve, including your edits. |
| Output | Ends the run. Copy the result or download an unencrypted text file. Eligible results can also open in a new local chat draft. |

## Other examples

- **Supplier review** compares sheets by a unique key and an amount column. The example uses a strict increase above 500 in the selected column’s units. An increase of 540 triggers a comparison of the two agreements. Exactly 500 skips it. Prepare both sets of files before running. Only tools on the chosen path request approval. Check the draft at the human review step.
- **Project update** retrieves progress and commitments from your chosen project. Verify the source passages before the writer drafts the update. Try attaching the [weekly update skill](weekly-update.skill.md) to the writer.
- **Number above** accepts a single decimal number without units, or takes the net change from **Compare sheets** or the count from **Count weekdays** immediately before it. Other text requires a human choice.

## Saving and permissions

**Save → Save in vault** encrypts the workflow name, layout, connections, instructions, decision rules, tool choices, input bindings and library skill references. The vault can hold 50 workflows of up to 64 KiB each. Open **Library** to reuse or delete them. To rename a saved workflow, open it and change its name when saving. **Save a copy** needs a different name.

The input, tool arguments, files, tab-only skills, project selection, approvals and run history are excluded from templates. Reattach them when reopening. Keep confidential working material in the input, since node names and instructions are part of the template. Closing the editor or locking the vault clears the current run. Unsaved changes can also be lost if the project changes in another tab.

Each run stays in the open browser tab and follows one path through at most 20 nodes. The 10-minute limit includes approval time. Every tool call needs a fresh review of its exact inputs, even if chat has a previous grant. The workflow cannot browse the web, access an inbox, send messages, update memory or run on a schedule. Microsoft 365 and Softeria are outside Agent mode.
