"""Short-lived Whisper worker. Receive raw 16 kHz mono PCM, never paths or URLs."""

import json
from pathlib import Path
import sys

# Launched with -I using the isolated speech environment.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from assistant.local_only import restrict_network
from assistant.voice_weights import MODEL, VAD, WEIGHTS, verified


def main():
    restrict_network()
    import numpy as np
    from pywhispercpp.model import Model, pw

    samples = np.frombuffer(sys.stdin.buffer.read(), dtype="<i2").astype(np.float32)
    if not samples.size or np.max(np.abs(samples)) < 32:
        return
    if not all(verified(w.path, w) for w in WEIGHTS):
        raise SystemExit(2)
    samples /= 32768.0
    # Short utterances and recordings that stop immediately after the last
    # word benefit from padding. The API clamps times to the original clip.
    samples = np.pad(samples, (0, 8000))
    model = Model(str(MODEL.path), context_params={"use_gpu": True}, n_threads=4,
                  print_progress=False, print_realtime=False, suppress_nst=True,
                  vad=True, vad_model_path=str(VAD.path),
                  language=sys.argv[1], translate=False, no_context=True)

    def send(segment):
        text = segment.text.strip()
        if text:
            print(json.dumps({"start": segment.t0 * 10, "end": segment.t1 * 10, "text": text}), flush=True)

    try:
        model.transcribe(samples, new_segment_callback=send)
    finally:
        # The binding retains the callback and its context after decoding.
        # Release Metal buffers before the native library shuts down.
        pw.assign_new_segment_callback(model._params, None)
        del model


if __name__ == "__main__":
    main()
