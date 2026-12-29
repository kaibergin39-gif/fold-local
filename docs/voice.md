# Voice and meeting transcripts

Open **Library → Voice** in the sidebar or choose the microphone in the composer. If Fold reports that the model is missing, run [Install Voice.command](../Install%20Voice.command) once after [Setup.command](../Setup.command), then reopen the panel. The installer uses the network for about 200 MB of models and software.

## Dictate a message

1. Choose a language or leave automatic detection on. Selecting the spoken language can help with short messages.
2. Select **Record**. Grant the browser access to the microphone when prompted. If access is blocked, check the browser's site settings for Fold and the browser's microphone permission in macOS System Settings.
3. Speak, then choose **Stop & transcribe**. The browser releases the microphone and the local model starts processing the audio. **Discard recording** stops capture without starting a transcription.
4. Review the text and choose **Insert in chat**. The composer keeps any existing draft. Review the result before pressing Send.

## Transcribe a meeting

Get everyone's permission before recording. Fold captures microphone audio. To work with audio from a call, choose **Open audio** and select an authorized recording from the meeting app. Support for formats depends on the browser. Try a WAV, MP3 or M4A file.

Keep the Voice panel open while recording or transcribing. Fold shows progress as the local model returns passages. If another task is using the model slot, Fold waits for it to finish. You can stop transcription and keep the text already received.

- **Edited text** downloads the current transcript. **Original with times** downloads the original speech recognition output with approximate start times, including passages you edited or removed. Check which version you are sharing.
- **Find actions** opens a fresh action-items draft with just the selected text or transcript. Send it locally, check the quotes, then choose **Review & save tasks**. The original composer stays separate.
- **Meeting notes** puts a request for decisions, open questions and commitments in the composer alongside the transcript. You can review it before sending.
- Select a passage in the transcript to use just that text with **Insert selection** or **Meeting notes**. For a meeting that exceeds the available chat space, download the full text first. Chat accepts up to 24,000 characters including your existing draft and the notes prompt.
- If transcription of a microphone recording fails or you stop it early, **Save recording** can preserve the captured audio for another attempt. Closing Voice releases its local copy. Fold does not keep a recording history.

## Limits and privacy

Recordings are limited to 90 minutes or 240 MB, whichever comes first. The browser decodes audio in the tab, so long recordings may need substantial memory. Shorter files can help on a busy Mac. The browser sends mono audio at 16 kHz to the loopback server in batches under five minutes. It omits filenames and media metadata. A short-lived worker runs [Whisper small Q5_1](https://huggingface.co/ggerganov/whisper.cpp) and [Silero voice detection](https://huggingface.co/ggml-org/whisper-vad) through [pywhispercpp](https://pypi.org/project/pywhispercpp/1.5.3/) using locally installed weights. Transcription has no cloud fallback.

The installer and worker check downloaded weights against pinned SHA-256 digests. Fold passes samples to the worker in memory. It does not write recordings or transcripts to a project automatically. Downloaded files are ordinary files outside the encrypted vault. Choose a private, unsynced folder for confidential material.

Speech recognition can miss or invent words and mishear names, dates, numbers and overlapping speech. It does not identify speakers. Review important details against the recording before acting on them.

## Test without a live microphone

From the project directory, with Fold running and Voice installed, these optional checks use macOS speech synthesis, a generated browser audio stream and synthetic files. The browser checks replace microphone access before opening Voice.

```sh
FOLD_TEST_VOICE=1 .venv/bin/python -B -m unittest discover -s tests -p test_voice.py -v
(cd web && FOLD_TEST_VOICE=1 npm test -- voice.spec.ts)
```
