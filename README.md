# Fold

Fold is an AI assistant that runs on your Mac. Use it in your browser to draft emails, summarize documents and answer questions about your projects.

## Install

You’ll need an Apple silicon Mac running macOS 26, Git, Python 3 with pip, and Node.js 24 with npm. Setup requires internet access and downloads about 5 GB of models.

Run these commands in Terminal.

```sh
git clone https://github.com/kaibergin39-gif/fold-local.git
cd fold-local
./Setup.command
./"Start Fold.command"
```

Fold opens at [127.0.0.1:8765](http://127.0.0.1:8765/). Keep Terminal open and wait for the green dot.

## Use Fold

- Type a message and press **Return**, or choose **Attach** to ask about a document.
- Choose **Project** to create an encrypted vault, add files or personal memories, then select **Use project in chat**.
- Chat works offline. **Web** and **Research** send queries to public services when you approve a lookup or research run.

**Save important chats to a project before refreshing or closing the tab.** Unsaved chats disappear.

Double-click **Stop Fold.command** to shut down Fold. Next time, double-click **Start Fold.command**.

## Optional extras

- **Install Voice.command** adds offline transcription (200 MB).
- **Install Images.command** adds FLUX image generation (9 GB). Review the license when prompted.

[Projects and memory](docs/projects.md) · [Voice](docs/voice.md) · [Workflows](docs/workflows.md) · [Connectors](docs/connectors.md)
