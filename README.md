# Fold

Fold is a browser-based assistant for Apple silicon Macs. It uses Pydantic AI and Fermion Neutrino-2 to write, analyze documents, run local tools and answer questions about your projects. BGE Small finds relevant passages on your Mac. Whisper and FLUX.3 Image Klein are optional for speech and images.

[Install Fold](#installation-and-development) · [Use a project in chat](docs/projects.md#use-a-project-in-chat) · [Privacy](#privacy-and-trust-boundaries)

![Fold answering a question using an encrypted project and a saved contact](docs/previews/project-chat.png)

[Home](docs/previews/home.png) · [Action items](docs/previews/actions.png) · [Image composer](docs/previews/compose.png) · [Image result](docs/previews/rendered.png) · [Dark appearance](docs/previews/dark.png) · [Narrow layout](docs/previews/mobile.png)

## Features

[Open Fold on this Mac](http://127.0.0.1:8765/) · [Workspace preview](docs/previews/workspace.png)

| Phase | Feature | Where to start |
| --- | --- | --- |
| 1 | On-device Pydantic AI chat and the browser interface | New chat |
| 2 | Validated action lists, local functions and execution progress | [Action items and tools](#local-tools-and-structured-results) |
| 3 | Local semantic and keyword search with citations | [Projects → Ask project](docs/projects.md#local-retrieval) |
| 4 | Encrypted projects, personal memory in chat and saved snapshots | [Projects → Library](docs/projects.md) |
| 5 | Two local MCP servers with tool approval and revocation | [Connectors](docs/connectors.md) |
| 6 | Multi-step agent workflows for meetings, briefs and editing | [Workflows](docs/workflows.md) |
| 7 | Local reminders, recurring project questions and background workflows | [Schedules](docs/projects.md#schedule-an-offline-task) |
| 8 | Dictation, meeting transcription and timestamped export | [Voice](docs/voice.md) |
| 9 | Specialized agents, runtime checks and repeatable evaluations | [Workflows → Tests](docs/workflows.md#run-the-installed-model-tests) |

A useful first run is **Voice → Open audio → Insert in chat**, then **Workflows → Meeting** to draft a follow-up. [See the transcript](docs/previews/meeting-transcript.png) and [the follow-up draft](docs/previews/meeting-result.png) from the local test. For a private document library, open **Project** in the chat composer, create a vault, add a file or memory, then choose **Use project in chat**. A new chat starts without project access. Web access requires a separate lookup or an approved research budget.

## Everyday use

1. Double-click **Start Fold.command**. It opens [Fold on this Mac](http://127.0.0.1:8765/). Keep the Terminal window open if you launched it from Finder. A green dot means the model is ready.
2. Try **Attach** with [Office move.txt](docs/Office%20move.txt) and choose **Action items**. Press Return. Then ask “Draft a two-sentence reminder for Jacob.” Shift-Return inserts a new line. **Think** allows extra reasoning time.
3. Use **Source** to check an excerpt against the meeting notes. Use the pencil to correct or remove a suggestion, check off completed tasks, or choose **Export CSV**. Bookmarks last for the current tab. Download replies as Markdown and images as PNG to keep them.
4. Double-click **Stop Fold.command** to release model memory. Closing a tab clears its session but leaves the local server running. In a foreground Terminal, Control-C also stops the app.

**Refreshing or closing a tab clears ordinary chats, images, bookmarks and unsent drafts.** Save a chat snapshot in Projects or download a copy first. Projects and schedules persist. To clear everything in the current tab without restarting, choose **Settings → Clear session**. A copy on the clipboard, a downloaded file or an open tab is independent of the model server.

## Choose how much detail you want

[Before-and-after checks and examples](docs/chat-quality.md) · [Answer depth settings](docs/previews/chat-depth.png)

Select **Neutrino-2** at the top or open **Settings**. **Balanced** is the default. It asks for explanations and examples on open-ended questions. **Brief** focuses on essentials. **Detailed** asks for more context, alternatives and limitations. Explicit requests like “in one sentence” take priority. **Think** sets a separate reasoning budget. Preferences apply only in this tab.

**Go deeper** asks for a more detailed follow-up without changing the preset or replacing an unsent draft. On a page answer it uses the local copy. To ask your own follow-up about a page, choose **Ask this page**. For several sources, use **Research**.

## Local tools and structured results

- Choose **Action items** on the home screen or in **Prompt library** for a checklist. Paste notes after the prompt or attach them. Pydantic AI validates up to 20 items. Fold verifies that each displayed quote is present in the notes and that any suggested owner or deadline appears in the quote. Missing evidence leaves those fields blank. Check that tasks and assignments make sense before you use them. Edits and completion status carry into follow-up messages.
- Try “What is 17.5% of 248?” for the decimal calculator. With a document attached, ask “How many words are there?” or “Find every mention of movers.” Tools count whitespace-separated words and search for literal, case-insensitive matches in the most recent attachment. Search returns the count and up to four excerpts to the agent.
- Tool selection in regular chat is model-driven. Expand the activity above a response to check which tools actually ran. Each chat turn is limited to four model requests and four tool calls. Structured output allows one correction if validation fails.

## Research a topic

[Approve a budget](docs/previews/research-approval.png) · [Watch the research](docs/previews/researching.png) · [Read a report](docs/previews/research-report.png)

Two example Markdown exports show how evidence quality varies. [PDF accessibility](docs/research-accessibility.md) uses passages from four pages. [MLX and Core ML](docs/research-example.md) relies on search excerpts. Both are unedited local model responses. Check the original sources before relying on claims, especially standards or compliance advice.

1. Choose **Research** in the sidebar for a blank topic. The **Research** button below the message field brings your current draft into the review dialog. Edit it down to a public question, such as “How do MLX and Core ML compare for on-device machine learning on Apple silicon?” Keep confidential details out of the topic.
2. Set the maximum number of searches and page reads. Use the plus and minus buttons to customize either number. Zero page reads uses search excerpts alone.

   | Budget | Searches | Page reads |
   | --- | ---: | ---: |
   | Quick | 1 | 2 |
   | Standard (default) | 2 | 4 |
   | Deep | 4 | 8 |
   | Custom | 1–4 | 0–8 |

3. Choose **Approve & start**. Neutrino plans queries locally from the approved topic alone. Mwmbl receives those queries. Fold can automatically visit public HTTPS results, and each service sees your IP address. Expand the activity above the answer to see the queries, selected sites and any failures. **Stop** cancels the run. Requests already sent cannot be recalled.
4. Review the findings, source comparison and open question. Select **Sources** to see numbered passages and whether each came from a page or a search excerpt. Select a citation to open the website in your browser. **Download report** saves Markdown with the topic, budget usage and numbered references. Reports otherwise live in the current tab. Follow-ups are local. **Review budget** opens the approval dialog for another run.

A budget counts attempted operations, including failures, timeouts and blocked pages. Each lookup can follow up to four validated redirects. The agent can finish early. Searches use the same Mwmbl provider and terms described below. Each search supplies up to five results. Fold selects up to eight sources, prioritizing different searches and sites, and uses short passages from them. It can miss relevant facts or misinterpret a source. Check important claims against the originals.

Fold checks citation numbers, figures and overlapping words against the passages. These checks cannot establish whether a claim follows from a source. If only one source is available Fold skips comparison. If a draft still fails checks after a correction attempt, Fold shows an **Evidence digest** of excerpts. If there are no usable results, it reports the failure and waits for a new approval.

## Search the web or read a public page

[Web field and private instructions](docs/previews/web-compose.png) · [Cited answers](docs/previews/web-reply.png)

1. Select **Web** in chat. Put keywords in the blue field to search, or paste a single public `https://` URL to read it. For example, try “Apple silicon MLX” with “Explain it to a colleague in one sentence” in the local instructions below. Attachments and those instructions stay on the Mac.
2. Check the blue field before you send. The search provider receives the search terms. For a page read, the website receives the requested path and query parameters. Both types of request expose your IP address. Keep names, private links, access tokens and other confidential material out of this field. You can close it without sending.
3. Press Return or click Send. The activity above the answer shows which tool ran. Expand **Sources** to see numbered excerpts. A numbered citation or source title opens the site in your browser, which uses its own settings and cookies. **Read in Fold** puts the URL in the web field and keeps your search instructions in the local composer if it's empty. Send it to read the page. Copying or downloading a web answer includes its source URLs.
4. Web turns off after sending. You can also ask to search from ordinary chat. Try “Summarize https://en.wikipedia.org/wiki/Apollo_11”. Fold recognizes a single article request and offers **Review web request**. Check the URL and local instructions, then send it. A suggestion by itself never contacts a website. Tapping the previous query above an answer lets you reuse it.
5. After a successful page read, **Ask this page** uses the text already in the tab for one follow-up. For example, ask who said “Contact light!” and what happened next. Fold selects new passages with your question without another network request. Remove the local copy from the composer to return to regular chat. Closing or refreshing the tab releases the session. A downloaded answer includes references, leaving the full page out of the export.
6. To extend a search, **Research further** opens an editable question and a new budget for approval. Ordinary search still uses just the reviewed query.

Fold uses [Mwmbl’s anonymous search API](https://developer.mwmbl.org/) without an account or paid plan. The provider currently allows 1 request per second and 1,000 per month per IP. Its [terms](https://developer.mwmbl.org/terms/) specify CC BY-NC-SA 4.0 for returned search content. Check those terms before reusing excerpts, especially commercially. See also its [privacy policy](https://developer.mwmbl.org/privacy/).

In **Web** mode, search uses up to five short excerpts from Mwmbl's index. Results can be sparse or outdated. A single Web search leaves the listed sites unopened. For a closer look, request a page directly. If Wikipedia returns a missing article error, **Search by title** lets you review and edit the article title before submitting a separate search.

The reader accepts public HTTPS pages on port 443 and follows up to four validated redirects. The download limit is 2 MB, with up to 6 MB for uncompressed Wikipedia HTML. Decoded HTML is limited to 6 MB. Login screens, PDFs, JavaScript-only pages and sites that block automated requests may not work.

The reader extracts up to 120,000 characters, skipping navigation and reference clutter. Fold selects an overview and relevant passages locally. The selection can omit details elsewhere in the article. Expand **Sources → View selected passages** to check the model's evidence. Source-based answers can take longer than regular chat because Fold waits for the draft, checks citation IDs and numerical details, and can request one local correction. These checks do not prove an interpretation, attribution or conclusion. Verify important claims against the original.

## Create or edit an image

[AI-generated blue vase](docs/previews/flux-sample.png) · [AI-edited green vase](docs/previews/flux-edit.png) · [Image settings](docs/previews/mobile-compose.png)

1. Select **Create image** in the sidebar for a new conversation or **Image** in the composer to stay in this one. You can also ask Neutrino to “Create an image of a cobalt blue origami bird in flight.” When it offers **Review image prompt**, open and adjust its suggestion. Rendering starts only when you submit the image prompt.
2. Try **Product photo**, **Slide illustration** or **Landscape**, or describe the subject, background, composition and lighting yourself. Choose a shape. Click the dimensions for resolution and seed. Small starts at 512 × 512 for a square. Leave the seed empty to vary the image.
3. Watch the 16 sampling steps. The first 512 × 512 test on this 16 GB M4 took about 88 seconds. Editing the vase using that result as a reference took 158 seconds and peaked at 6.12 GB of MLX allocations. Expand the activity for timing and peak MLX memory. Total system memory use will be higher. Larger sizes, references and other open apps can increase the time. **Stop** cancels the render. Chat resumes once Neutrino reloads.
4. Open the full-size preview or choose **Download PNG**, **Edit image** or **Reuse prompt**. For an edit, describe what to change and what to preserve. You can also drop in one still JPEG, PNG or WebP up to 5 MiB and 20 megapixels. References are scaled to fit 768 × 768. Outputs can differ from the original in areas you wanted to keep.

The [flux3-mlx project](https://github.com/felix-ab/flux3-mlx) recommends the [6-bit Klein conversion](https://huggingface.co/VisualInference/FLUX-3-Image-Klein-MLX-6bit) for 16 GB Macs. Fold runs it in a separate MLX process, unloads Neutrino first and releases the prompt encoder before loading the transformer. Neutrino can propose prompts, so Fold skips the optional upsampler download.

Review generated images for unlawful or infringing content before sharing or displaying them. Follow the [FLUX Kommunity License](https://huggingface.co/black-forest-labs/flux-3-image-klein/blob/main/LICENSE.md), including commercial eligibility and applicable disclosure requirements. Fold relies on user review. The preview labels generated images and the PNG includes the generator and seed in metadata. Some other apps strip metadata.

## What this build does

- Drafts, rewrites, summarizes, extracts tasks and answers follow-up questions. The prompt library includes meeting agendas, comparisons and translation. Review generated content before using it.
- Reads a single file per message, up to 5 MiB and 24,000 extracted characters. Supports TXT, Markdown and CSV in UTF-8 or BOM-marked UTF-16, DOCX main body text and unlocked PDFs with selectable text. Scans, diagrams, formatting and some complex PDFs are outside this reader's scope.
- Uses conversation history and attachments from the same chat and project setting. With a project selected, the model also receives up to five relevant local passages. Switch off **Personal memory** to use files and saved chats only. The app caps the conversation at 64,000 characters and 51 requests. The 32K token context may fill earlier. Start a new chat for unrelated work.
- Handles one generation at a time. Chat allows up to 3,072 output tokens, or 4,096 with Detailed or Think, including reasoning. The model occupied about 5.5 GB on the tested 16 GB M4 Mac.

## Privacy and trust boundaries

- Normal launches use installed weights and browser assets. Local chat, action extraction and image generation work offline. Setup uses the network for dependencies and weights. Model inference has no cloud fallback.
- The web app listens only at `127.0.0.1:8765`. It validates Host and Origin, checks a custom request header on writes, prevents framing and limits browser connections to its own origin. Model-generated Markdown images and links are inert. Only links from the web worker’s source list become clickable.
- The research endpoint accepts just the topic, two limits and explicit approval. It has no chat history or file input. The local planner creates the possible searches before the first network call. After results arrive the agent can choose only numbered queries and results. The server enforces the limits, uses the same restricted web worker for each operation and takes away all browsing capabilities during synthesis. Pages and search snippets are untrusted and may still bias the report.
- For an explicit Web request, Fold runs the approved lookup once before asking the Pydantic AI agent to write. A short-lived worker receives only the search or URL in a pipe, with no inherited API keys or browser session. The worker checks public addresses at each hop, pins the connection to the checked IP, verifies TLS and accepts a limited set of text formats. The parent stops the worker on cancellation or after 18 seconds. Retrieved text can contain misleading instructions. Synthesis and local page follow-ups have no tools enabled.
- Fold starts a separate Fermion server on a temporary loopback port with a fresh API key passed over a pipe. The OpenAI client is used for the protocol and targets this local endpoint. The app ignores proxy settings and disables redirects, version checks, Hub network access, model request logs and Fermion disk prefix snapshots. Python socket guards restrict ordinary networking in the app and model entry points. These guards do not sandbox native code or the whole computer.
- This is a single-user app. Other processes on this Mac can call the Fold API. Fermion exposes local diagnostic metadata including paths through its own health endpoint. Do not forward the ports or use an untrusted browser profile. Browser extensions, operating system memory management, clipboard sync and cloud-synced download folders are outside Fold's control.
- Project chat requires an unlocked vault and only searches one selected project. Local arithmetic and attachment tools remain available. Web, page follow-ups, Research, images and action extraction skip automatic project context. Private turns stay out of their request history. Review anything you paste, attach, export or enter in a public field.
- Ordinary chat history stays in the tab. The [encrypted project archive](docs/projects.md) stores reviewed snapshots, project answers, documents, notes, scheduled tasks and results. File bytes are handled in memory and only the extracted text is included with prompts. Active model context can remain in RAM after clearing a tab. Stop Fold to end that process. The model cannot open arbitrary files, execute commands, send messages or edit documents.
- FLUX receives the image prompt, settings and optional reference over a pipe. It cannot see the chat or attachments unless you include their content in the prompt. Subsequent text turns include the image description and basic generation details. Neutrino cannot inspect pixels. Normal renders stay in memory until you download a copy. Fold does not add your prompt or original EXIF data to the PNG.

## Installation and development

Use an Apple silicon Mac with macOS 26, Python 3 with pip, Git, and Node.js 24 with npm. Fold was tested on a 16 GB M4. Stop a running Fold instance before rebuilding.

```sh
git clone https://github.com/kaibergin39-gif/fold-local.git
cd fold-local
./Setup.command
./"Start Fold.command"
```

Setup needs internet access. It installs project-local uv, syncs Python 3.12 dependencies from the lock file and builds the web client. It downloads and verifies the BGE Small encoder and tokenizer (about 35 MB under `.tools/embeddings/`), checks Fermion and runs an initial generation. Neutrino-2 and its draft head use about 5 GB under `~/.fermion/models/`, shared with other Fermion tools. For an existing installation, stop Fold, run **Setup.command** again and restart. Existing projects gain semantic search on first use.

The repository contains source code, dependency locks, installers, synthetic examples and previews. Model weights, local environments, project archives and user chats are excluded. Each model and third-party package has its own terms.

- **Install Voice.command** adds offline Whisper speech recognition. The separate installer downloads about 200 MB. See the [voice guide](docs/voice.md).
- **Install Images.command** prompts for the FLUX license, downloads about 9 GB (8.4 GiB) into the Hugging Face cache and verifies all three weight files against pinned SHA-256 digests. Normal launches use the local snapshot. Run the installer again to restore missing files.

The installed Python tools live in `.venv/bin/`. Run commands from the project directory.

```sh
# Check the runtime and run the offline suite
.venv/bin/fermion doctor
.venv/bin/python -m unittest discover -s tests -v

# After a frontend change, rebuild and refresh the browser
(cd web && npm run build)

# Start in the foreground without opening a browser
./"Start Fold.command" --no-browser

# In another terminal, with the server running and Google Chrome installed
(cd web && npm test)

# Test local speech with synthetic audio and the installed weights
FOLD_TEST_VOICE=1 .venv/bin/python -B -m unittest discover -s tests -p test_voice.py -v
(cd web && FOLD_TEST_VOICE=1 npm test -- voice.spec.ts)

# Transcribe synthetic speech, produce a checked follow-up and verify its export
(cd web && FOLD_TEST_MEETING=1 npm test -- meeting-live.spec.ts)

# Also submit the public test search and read example.com
(cd web && FOLD_TEST_WEB=1 npm test -- web.spec.ts)

# Read one Wikipedia article and ask a follow-up from the local copy
(cd web && FOLD_TEST_ARTICLES=1 npm test -- articles-live.spec.ts)

# Run a public comparison with at most two searches and three page reads
(cd web && FOLD_TEST_RESEARCH=1 npm test -- research-live.spec.ts)

# Also render the product photo and test the transition back to chat
(cd web && FOLD_TEST_IMAGE=1 npm test)
```

The browser tests use Neutrino and fictional notes. One interface test simulates the image worker. The optional live image test renders the 512 × 512 product photo, saves a copy in `.tools/` and checks a real chat reply afterward. Timing and wording vary. After server code changes, stop and start Fold. If the dot stays red, run the doctor command and check that port 8765 is free. Re-run setup if the local files are missing. If Terminal asks for folder access, it needs to read this project in Documents.

## Extension points

| Component | Location |
| --- | --- |
| Local model lifecycle, offline flags and credentials | [runtime.py](assistant/runtime.py) |
| Agent instructions, model adapter and typed chat history | [agent.py](assistant/agent.py) |
| Local toolsets, action schema and quotation checks | [office.py](assistant/office.py) |
| Local BGE encoding, hybrid ranking and encrypted vector cache | [embeddings.py](assistant/embeddings.py) · [retrieval.py](assistant/retrieval.py) · [vector_cache.py](assistant/vector_cache.py) |
| Encrypted project storage, retrieval and schedules | [vault.py](assistant/vault.py) · [projects.py](assistant/projects.py) · [library.py](assistant/library.py) · [schedules.py](assistant/schedules.py) |
| MCP permissions and bundled tools | [connectors.py](assistant/connectors.py) · [mcp_office.py](assistant/mcp_office.py) |
| Workflow agents and quality tests | [workflows.py](assistant/workflows.py) |
| Speech recognition | [voice.py](assistant/voice.py) · [voice_worker.py](assistant/voice_worker.py) |
| Web permissions, reviewed input and Pydantic AI tools | [web_lookup.py](assistant/web_lookup.py) · [web_tools.py](assistant/web_tools.py) |
| Research planner, budget and report validation | [research.py](assistant/research.py) · [research_sources.py](assistant/research_sources.py) · [research_report.py](assistant/research_report.py) |
| Disposable web worker, public HTTPS transport and page extraction | [web_worker.py](assistant/web_worker.py) · [web_fetch.py](assistant/web_fetch.py) · [web_text.py](assistant/web_text.py) |
| Local passage selection for chat and research | [passages.py](assistant/passages.py) |
| Image validation, worker lifecycle and MLX generation | [images.py](assistant/images.py) · [image_worker.py](assistant/image_worker.py) |
| Pinned image files and verification | [image_weights.py](assistant/image_weights.py) |
| Browser API, request validation and streaming | [api.py](assistant/api.py) |
| Attachment readers | [documents.py](assistant/documents.py) |
| React client, prompt library and session state | [web/src](web/src) |
| Original artwork and generation prompts | [mark.md](docs/mark.md) |

The model setup follows [Fermion's quickstart](https://www.fermionresearch.com/docs/quickstart/). The agent uses [Fermion's chat completions endpoint](https://www.fermionresearch.com/docs/serve/) through [Pydantic AI's compatible API provider](https://pydantic.dev/docs/ai/models/compatible-apis/).
