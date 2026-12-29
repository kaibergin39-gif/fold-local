# Fold

Fold is a private AI assistant for Apple silicon Macs. It runs in your browser and uses local models to draft emails, answer questions about your files, transcribe meetings and create images. After setup, all of these work offline.

[Install Fold](#install) · [Models](#models-and-framework) · [Try it](#try-it) · [Skills](#skills) · [Privacy](#privacy)

<img src="docs/previews/project-chat.png" alt="Fold answering a question with citations from a project file and a saved memory" width="720">

## What you can do

| Feature | How it works |
| --- | --- |
| Chat and writing | Draft, rewrite, translate or summarize. Choose **Brief**, **Balanced** or **Detailed**, or turn on **Think** for more reasoning time. |
| Documents and tools | Attach TXT, Markdown, CSV, DOCX or text-based PDF files. Search passages, count words and run calculations. |
| [Skills](docs/skills.md) | Guide a reply with one of 15 [Superpowers](docs/superpowers/README.md) workflows adapted for local chat, or import your own instructions. |
| [Action items](docs/previews/actions.png) | Turn meeting notes into an editable checklist with owners, deadlines and source quotes. Export CSV, save selected tasks in an encrypted project, set reminders and draft follow-ups. |
| [Projects and memory](docs/projects.md) | Search one encrypted project’s files, saved chats and personal notes by meaning or keyword. Choose writing preferences and open citations to check the original text. |
| [Web and research](docs/previews/research-report.png) | Search or read a public page. Choose a [short report](docs/research-example.md) or [Deep Research](docs/quality.md#deep-research), approve a browsing budget, inspect citations and export Markdown. |
| [Workflows](docs/workflows.md) | Run specialist agents to draft a meeting follow-up, write a brief or edit a document. Inspect progress, source checks and built-in quality tests. |
| [MCP connectors](docs/connectors.md) | Choose from 13 reviewed local tools in chat. Compare Excel sheets and documents, read scans, plan meetings and export Word or PowerPoint files. |
| [Schedules](docs/projects.md#schedule-an-offline-task) | Run reminders, project questions or workflows once, daily or weekly while your Mac is awake, Fold is running and the vault is unlocked. |
| [Voice](docs/voice.md) | Dictate a message or transcribe a recording with timestamps. Turn selected passages into meeting notes. |
| [Images](docs/previews/rendered.png) | Generate images from a prompt or edit a reference image. Chat pauses during rendering to free memory. |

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

Fold opens at [127.0.0.1:8765](http://127.0.0.1:8765/). Keep Terminal open and wait for the green dot.

For voice or images, double-click **Install Voice.command** or **Install Images.command** in the project folder. The image installer asks you to review the [FLUX Kommunity License](https://huggingface.co/black-forest-labs/flux-3-image-klein/blob/main/LICENSE.md) before downloading.

Double-click **Stop Fold.command** to shut down Fold. Next time, double-click **Start Fold.command**.

## Try it

1. Choose **Try a meeting** and press **Return**. For your own notes, choose **Action items** and paste or attach them.
2. Check the source quotes and choose **Review & save tasks**. Reopen them under **Projects → Actions** and choose **Draft follow-up**.
3. To reuse files and preferences across chats, choose **Project**, create an encrypted vault and add a file or memory. Select **Use project in chat**. You can switch **Personal memory** off independently.

## Skills

Open **Skills** beside **Attach** or in the sidebar. Select up to three skills and choose **Attach skills**. They apply to one local reply. Try **Brainstorming** with “Help me design a team dashboard” to start with a clarifying question.

To try your own instructions, choose **Import skill** for a Markdown or text file, or drop `SKILL.md` onto the message box. Review the instructions, then choose **Select skill → Attach skills**. The [weekly update example](docs/weekly-update.skill.md) turns rough notes into **Done**, **Blocked** and **Next**.

Imported skills stay in the tab unless you unlock **Projects** and choose **Save encrypted**. Skills can’t run scripts or grant permissions.

## Privacy

**Save important chats to a project before refreshing or closing the tab.** Unsaved chats disappear. Keep your vault passphrase safe. Fold has no password recovery.

Model inference stays on your Mac. When you approve **Web** or **Research**, Fold sends queries to Mwmbl or requests pages from public websites. Keep private details out of the web field and research topic. Fold excludes project context from these requests.

[Optional connectors](docs/connectors.md#optional-apps) can search a local Zotero library, read approved local calendars and reminders, or send reviewed requests to Crossref and GitHub. Microsoft 365 is disabled.

See [quality checks and model comparison](docs/quality.md) for what Fold verifies and where it can still make mistakes.
