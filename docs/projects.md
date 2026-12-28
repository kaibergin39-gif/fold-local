# Projects, memory and schedules

[Project library](previews/project-library.png) · [Answer with passages](previews/project-answer.png) · [Scheduled results](previews/project-schedules.png)

## First project

1. Open **Projects** and choose a passphrase of at least 12 characters. Use a unique long passphrase and keep it somewhere safe. There is no password recovery or cloud copy.
2. Name your first project. Use **Add files** to select one or several files. Try the included [Office move example](Office%20move.txt).
3. Choose **Add memory**. Give a personal note a title such as “Moving team” and write “Jacob is the contact for the moving company.” Only the project you selected will use this note.
4. Open **Ask project**. Ask “Who is responsible for booking movers and what is the deadline?” Click a citation to inspect the excerpt. **Find passages** searches immediately without running Neutrino or saving a question.
5. Choose **Attach with sources** to bring a copy of the answer and passages into the local composer. For example, ask Fold for a short reminder using only those notes. **Use in chat** places editable text in the composer. Neither sends a message.

Use the folder icon to create another project. The project selector switches the active library. **Rename project** keeps its existing contents. **Delete project** requires confirmation and removes all its entries, answers and schedules.

## Use a project in chat

1. Choose **Project** beside **Think**. If the vault is locked, unlock it, select a library and choose **Use project in chat**. The project name and memory setting appear above the composer. You can also start in the project library.
2. Try “When do we need to reserve the lift?” with the office move example. Then try “Draft a reminder for the person responsible.” Fold searches the selected project again for each turn. Click a numbered citation or expand **local passages** to inspect the exact text. A draft can reflect a writing preference without including a citation in the message itself.
3. Choose the project name to switch projects or turn **Personal memory** off. Memory starts enabled when you choose a project. With memory off, retrieval uses only that project's files and explicitly saved chats. A saved chat or file may itself contain information you copied from a memory.
4. Choose **Remove project** or **New chat** for ordinary chat. Choosing Web, a page, Research, image generation or action extraction skips automatic project context for that task. Returning to local chat restores the selection. Previous private replies only enter a prompt when both the project and memory setting match.

Memories are notes you save explicitly within a project. Fold never automatically saves a chat as a memory. Edit or remove a note in **Projects → Library**. Locking the vault clears project selections and source cards. Existing questions and answers stay visible in the tab until cleared. Reopening the vault does not reattach those turns.

[Choose a project and memory setting](previews/project-chooser.png) · [See a file and a personal memory used together](previews/project-chat.png)

## What stays on disk

Fold keeps your selected text in one encrypted archive at `~/Library/Application Support/Fold/projects.fold`. Copy the file to a safe place while Fold is stopped to make a backup. A backup still requires your passphrase. Restoring a backup replaces the complete collection, so keep the current file separately first.

- A separate `projects.fold.vectors/` directory beside the archive caches encrypted embeddings. It contains one opaque file per indexed item. File count, sizes and modification times are visible. Back up the archive alone. The cache can be deleted while Fold is stopped and will be regenerated when needed.
- Ordinary chats, bookmarks, drafts and image results stay in the tab. To keep a conversation, select **Save chat to a project** in the header or **Projects → Save chat**. Review and edit the snapshot. It includes prompts, text answers and source links. It can contain private text quoted from attachments. Original attachments, images and recordings are excluded.
- To update a memory, open it in **Library** and choose **Edit memory**. Removing or editing a source clears saved answers that included its passages. Separately saved snapshots, manually copied task inputs, exports and backups are independent copies.
- Project answers and task results are saved automatically. Each project keeps up to 30 answers. Each task keeps the latest five results. Limits are 50 projects, 200 library items and 20 schedules per project. The whole archive has a 32 MiB limit before encryption.
- Click **Lock** to lock all project sessions and stop scheduled work. The server expires each tab's project access after 30 minutes without project activity. Closing the tab forgets its access token. A separate unlocked tab may still have access. Text copied into chat, downloads and clipboard contents remain available independently. Clear the chat session or stop Fold when done.
- The archive uses the [cryptography library’s Argon2id implementation](https://cryptography.io/en/latest/hazmat/primitives/key-derivation-functions/) with 64 MiB, three iterations, four lanes and a random 16-byte salt. Fold uses [AES-256-GCM](https://cryptography.io/en/latest/hazmat/primitives/aead/) with a fresh 12-byte nonce per write. Encrypted updates replace the file atomically. Fold stores no passphrase on disk. While unlocked, the app holds plaintext and a working key in memory. The vault does not protect against a compromised Mac, browser extensions or copies outside Fold.

## Local retrieval

Projects accepts TXT, Markdown, CSV, DOCX and PDFs with selectable text, up to 5 MiB and 300,000 extracted characters each. Password-protected PDFs and scans need a readable text version. Fold stores extracted text. To pick up changes in the original file, add the new version and remove the old one.

Fold splits text into overlapping passages. SQLite FTS5 with BM25 finds literal matches in memory, including names and reference numbers. A local [BGE Small English v1.5](https://huggingface.co/BAAI/bge-small-en-v1.5) encoder uses the [quantized ONNX conversion](https://huggingface.co/Xenova/bge-small-en-v1.5) to create 384-dimensional vectors. Fold compares the question to passage vectors by cosine similarity, combines those results with keyword matches and selects passages across sources. It also looks for writing preferences in personal memory when drafting.

The first search can take longer while Fold encodes the project. Later searches reuse the encrypted cache. Fold checks the model version and passage text before reusing a vector. When a note changes, its old cache is discarded. If the model is missing or fails verification, keyword retrieval still works. Run `.venv/bin/python -m assistant.embedding_weights` with internet access to restore the files. Searches never download anything.

**Chat** uses up to five passages and can answer general questions. Its numbered citations open the selected evidence. **Ask project** and scheduled project questions use up to seven passages and require the model to supply exact quotes. Fold checks the quotes, source IDs, words and figures and permits one correction. These answers have no web, file or MCP tools. **Find passages** returns the search results directly.

The encoder is optimized for English. For other languages or unusual names, try specific words from the source. Search can miss a passage or find a similar but unrelated topic. A broad overview may omit documents. Check the original excerpts for important facts. Passage numbers count extracted text segments, independently of PDF page numbers.

## Schedule an offline task

Open **Schedules**, choose a project and select **New task**. Enter the local start time and choose once, daily or weekly. The options are:

| Task | Input and result |
| --- | --- |
| Reminder | Displays the supplied reminder in the task’s results. |
| Ask the project | Searches the current library and saves a cited answer at each run. |
| Meeting follow-up, Write a brief, Edit a draft | Runs the chosen [workflow](workflows.md) on the saved input text. It never sends the result. |

**Run now** tests a task without changing its next run. **Pause** also stops an active task. **Resume** permits one overdue run. Deleting a task removes its results. An error is recorded as a result so it can be inspected later.

Leave Fold running on an awake Mac. If you need tasks to keep running beyond the idle timeout, explicitly enable **Keep vault unlocked for background tasks**. The vault will stay unlocked in the local server across all projects, even if you close the browser. The browser still needs a passphrase after its own token expires. **Lock** or stopping Fold clears the override. If the Mac sleeps or Fold is stopped or locked, one overdue run per task catches up when available. Jobs use the Mac’s local time zone. No login item, wake timer, system notification, external message or remote service is configured.

## What was tested

A disposable vault contained two conflicting plans. In a live local run, Neutrino correctly retrieved the owner and deadline from one file and a contact from a separate memory. It cited both and ignored the other project's owner. A timed reminder fired while no browser was connected, and both results survived locking and reopening. The screenshots use fictional data. The chat preview replays the text and sources from a live Neutrino run in a disposable browser session. The browser test uses a deterministic model so it can repeat the same checks without touching your own vault.
