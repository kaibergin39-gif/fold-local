# Fold

Fold is a private AI assistant for Apple silicon Macs. It runs in your browser and uses local models to draft emails, answer questions about your files, transcribe meetings and create images. After setup, all of these work offline.

[Install Fold](#install) · [Models](#models-and-framework) · [Try it](#try-it) · [Agent mode](#agent-mode) · [Skills](#skills) · [MCP connectors](#mcp-connectors) · [Microsoft 365](#microsoft-365-and-softeria) · [Privacy](#privacy)

<img src="docs/previews/workspace.png" alt="Fold Workspace with a sample Studio launch project, Brainstorming active and three saved chats" width="840">

## What you can do

| Feature | How it works |
| --- | --- |
| Chat and writing | Draft, rewrite, translate or summarize. Open **Neutrino-2** for **Brief**, **Balanced** or **Detailed** answers, or turn on **Think** for more reasoning time. |
| Documents and tools | Attach TXT, Markdown, CSV, DOCX or text-based PDF files. Search passages, count words and run calculations. |
| [Skills](docs/skills.md) | Choose from 15 [Superpowers](docs/superpowers/README.md) skills or import your own. Save defaults across local chats and override them in individual conversations. |
| [Action items](docs/previews/actions.png) | Turn meeting notes into an editable checklist with owners, deadlines and source quotes. Export CSV, save selected tasks in an encrypted project, set reminders and draft follow-ups. |
| [Projects and memory](docs/projects.md) | Search one encrypted project’s files, saved chats and personal notes by meaning or keyword. Choose writing preferences and open [citations](docs/previews/project-chat.png) to check the original text. |
| [Web and research](docs/previews/research-report.png) | Search, render JavaScript with Playwright or follow relevant links with Agent Browser. Open **+ → Research** to approve a budget for a [short report](docs/research-example.md) or [Deep Research](docs/quality.md#deep-research), inspect citations and export Markdown. |
| [Agent mode](docs/agent-mode.md) | Connect local models, MCP tools, projects and skills with web browsing, Deep Research, decisions and human review. |
| [Agent Inbox](docs/agent-mode.md#schedule-a-workflow) | Schedule a workflow, review pending requests and search results from background runs. |
| [Activity log](docs/agent-mode.md#activity-log) | Search by action, tool, date or outcome. Keep activity in this tab or enable encrypted history. |
| [Workflows](docs/workflows.md) | Run specialist agents to draft a meeting follow-up, write a brief or edit a document. Inspect progress, source checks and built-in quality tests. |
| [MCP connectors](#mcp-connectors) | Run 13 read-only tools in chat. Compare Excel sheets and documents, read scans, plan meetings and export Word or PowerPoint files. |
| [Schedules](docs/projects.md#schedule-an-offline-task) | Run reminders, project questions or workflows once, daily or weekly while your Mac is awake, Fold is running and the vault is unlocked. |
| [Voice](docs/voice.md) | Dictate a message or transcribe a recording with timestamps. Turn selected passages into meeting notes. |
| [Images](docs/previews/rendered.png) | Choose **Library → Create image** to generate from a prompt or edit a reference image. Chat pauses during rendering to free memory. |

## Models and framework

Fold uses **Pydantic AI** for agents, function calls and structured outputs. A local FastAPI server connects the React interface to the models.

| Model | Role | Download |
| --- | --- | --- |
| [Fermion Neutrino-2](https://www.fermionresearch.com/docs/quickstart/) | Chat, tool calling, research and workflows with a 32K context window | ~5 GB |
| [BGE Small English v1.5](https://huggingface.co/Xenova/bge-small-en-v1.5) | 384-dimensional embeddings via quantized ONNX, paired with SQLite keyword search | ~35 MB |
| [Whisper Small Q5_1](https://huggingface.co/ggerganov/whisper.cpp) and [Silero VAD](https://huggingface.co/ggml-org/whisper-vad) | Transcription and speech detection | ~200 MB, optional |
| [FLUX.3 Image Klein 6-bit](https://huggingface.co/VisualInference/FLUX-3-Image-Klein-MLX-6bit) | Image generation and editing via [flux3-mlx](https://github.com/felix-ab/flux3-mlx) | ~9 GB, optional |

## Install

You’ll need an Apple silicon Mac running macOS 26, Git, Python 3 with pip, and Node.js 24 with npm. Fold was tested on a 16 GB M4. Setup needs internet access to download dependencies and models. For local OCR and native Mac imports, install Xcode Command Line Tools with the macOS 26 SDK.

Run these commands in Terminal.

```sh
git clone https://github.com/kaibergin39-gif/fold-local.git
cd fold-local
./Setup.command
./"Start Fold.command"
```

Fold opens at [127.0.0.1:8765](http://127.0.0.1:8765/). Keep Terminal open and wait for the green dot. After updating an existing install, stop Fold, run **Setup.command** to install the browser tools and restart Fold.

For voice or images, double-click **Install Voice.command** or **Install Images.command** in the project folder. The image installer asks you to review the [FLUX Kommunity License](https://huggingface.co/black-forest-labs/flux-3-image-klein/blob/main/LICENSE.md) before downloading.

Double-click **Stop Fold.command** to shut down Fold. Next time, double-click **Start Fold.command**.

## Try it

[**My workspace**](docs/previews/home.png) brings **Chats**, **Files** and **Workflows** together. Click the heading to choose a project. **Back to workspace** keeps that project selected. **New chat** starts without one. Use **Chats** in the sidebar for conversations across this tab or press **⌘K** to search.

1. In the message box, open **+** (Add files and tools), choose **Try a meeting** and press **Return**. For your own notes, choose **+ → Action items** and paste or attach them.
2. Check the source quotes and choose **Review & save tasks**. Reopen them under **Projects → Actions** and choose **Draft follow-up**.
3. Open **Projects** to create or unlock your encrypted vault. Add a file or memory, then choose **Use project in chat**. Click the project name to switch **Personal memory** off independently.
4. Choose **Web** to see [Page reader](docs/previews/browser-reader.png) below the search field. Leave **Text only** selected for keyword searches or simple pages. For a public HTTPS link, choose **Render · Playwright** to run JavaScript or **Follow links · Agent Browser** to explore up to two additional pages on the same site. [Browser controls and limits](docs/agent-mode.md#browser-controls)

## Agent mode

Open **Agent mode** in the sidebar and choose **Run workflow → Approve and run** on the sample meeting notes. Fold checks for unresolved questions, drafts a follow-up or recap, and highlights the path it took.

[![Fold’s node editor showing meeting notes branching into a follow-up email or a recap](docs/previews/agent-mode.png)](docs/previews/agent-mode.png)

In the editor’s **Library**, choose **Explore a site** to try Agent Browser on Python documentation, **Web briefing** to summarize one page, or **Deep Research report** to compare sources. Approve each public request when prompted. Files and earlier steps stay on your Mac.

**Save** encrypts a reusable template without run inputs or approvals. **Schedule** saves a separate encrypted copy with the inputs. Keep Fold running on an awake Mac with the vault unlocked. Open **Agent Inbox** for decisions, approvals and results. See the [node editor guide](docs/agent-mode.md).

Open **Library → Activity log** in the sidebar to search actions, tools, dates, labels and outcomes. History stays in the tab by default. Choose **Encrypted** to keep future activity, including background runs, or **Paused** to stop logging. **Include task titles** is a separate opt-in that can save private text. See [what gets recorded](docs/agent-mode.md#activity-log).

## Skills

Open **Library → Skills**, pick up to three skills and choose **Save defaults**. They stay active across replies and new local chats. Try **Brainstorming** with “Help me design a team dashboard” to start with a clarifying question.

The message box shows active skills by name. Click **Skills** or the active skill’s name to customize this chat. Click **×** beside a skill to turn it off here, or **Use defaults** to restore your usual selection.

To try your own instructions, choose **Import skill** for a Markdown or text file, or drop `SKILL.md` onto the message box. Review the instructions, choose **Select skill**, then **Attach skills** in chat or **Save defaults** in **Library → Skills**. The [weekly update example](docs/weekly-update.skill.md) turns rough notes into **Done**, **Blocked** and **Next**.

Fold remembers built-in defaults in this browser. Imported skills stay in the tab unless you unlock **Projects** and choose **Save encrypted**. Encrypted defaults pause when you lock the vault and return on unlock. Skills can’t run scripts or grant tool permissions.

## MCP connectors

Fold includes three local Model Context Protocol (MCP) servers. Try **“Compare two Excel quotes”** in chat, or open **+ → Local tools**. Select both workbooks, match rows by item ID and pick the amount column. Choose **Review inputs → Allow once**, then ask which items explain the difference.

| Local tools | What you can do |
| --- | --- |
| Spreadsheets | Profile CSV and XLSX data, group and total amounts, or compare sheets with cell references. |
| Documents | Find passages in one or several files, compare revisions by line, check Apple Vision OCR from a photo or PDF page, or read a saved `.eml` without inbox access. |
| Planning | Move deadlines, count weekdays, compare time zones and find gaps in an exported `.ics` calendar. |

Open **Library → Connectors → Workflows** to review a supplier change, prepare a project reply or plan a call. Approve each step separately. Insert the result into an editable chat draft or download an unencrypted Word or PowerPoint file.

**Library → Connectors → Permissions** lets you revoke a tool’s access. Optional tab grants expire after 30 minutes of inactivity or on refresh. Changing a selected file, sheet or corrected scan requires fresh approval.

**Library → Connectors → Apps** offers local Calendar and Reminders reads with separate macOS permission, selected Notes exports and local Zotero search or CSL JSON import. Online lookups show the outgoing requests before you approve them. Crossref receives selected DOIs, and GitHub receives public repository searches for merged pull requests and open issues. See the [connector guide](docs/connectors.md) for limits and examples.

### Microsoft 365 and Softeria

**Disabled in Fold.** [Softeria](https://github.com/Softeria/ms-365-mcp-server) is a third-party MCP server that can access Outlook and Teams through Microsoft Graph. Fold doesn’t install or start it. **Library → Connectors → Apps → Microsoft 365 · Softeria** opens a notice only. It never signs you in or requests access.

**Ask IT before connecting if you use a corporate network, managed Mac or work account.** Even read-only access can expose mailbox contents (`Mail.Read`) and Teams chats (`Chat.Read`). [Microsoft’s recommended policy](https://learn.microsoft.com/en-us/entra/identity/enterprise-apps/manage-app-consent-policies#microsoft-recommended-user-consent-policy) blocks users from granting those permissions themselves. Your organisation sets the actual policy. Reading Teams channel posts on your behalf requires separate administrator consent for [`ChannelMessage.Read.All`](https://learn.microsoft.com/en-us/graph/permissions-reference#channelmessagereadall).

## Privacy

**Save important chats to a project before refreshing or closing the tab.** Unsaved chats disappear. Keep your vault passphrase safe. Fold has no password recovery.

Model inference stays on your Mac. Approved **Web** or **Research** requests can send queries to Mwmbl and fetch public pages. Keep private details out of URLs, goals and research topics. Browser modes use temporary profiles and can load same-origin scripts, styles and data. Scheduled workflows support text-only web requests and can repeat them with your explicit approval.

Optional [Crossref and GitHub lookups](docs/connectors.md#optional-apps) also use the internet. Those services see your IP address and the identifiers or search terms you approve.

See [quality checks and model comparison](docs/quality.md) for what Fold verifies and where it can still make mistakes.
