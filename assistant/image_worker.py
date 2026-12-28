"""One private MLX render. Only the local parent process sees the pipe."""

import base64
import io
import json
import os
import sys
import threading
import time
import weakref

from .local_only import restrict_network


def send(**fields):
    print(json.dumps(fields), flush=True)


def progress(label, **fields):
    send(progress={"label": label, **fields})


def generate():
    restrict_network()
    started = time.monotonic()
    job = json.loads(sys.stdin.buffer.readline())
    # If the server exits unexpectedly, don't leave a full MLX process behind.
    def watch_parent():
        # A buffered read can hold Python's stdin lock during interpreter exit.
        os.read(0, 1)
        os._exit(1)

    threading.Thread(target=watch_parent, daemon=True).start()
    from .image_weights import snapshot
    from PIL import Image, ImageOps, PngImagePlugin
    from flux3_mlx import Flux3Klein, autoencoder
    from flux3_mlx.pipeline import Pipeline
    from flux3_mlx.api import check_format
    import mlx.core as mx

    root = snapshot()
    check_format(root)
    # This process runs one job. Leave room for macOS and the browser on
    # 16 GB Macs, including the temporary convolution buffers at larger sizes.
    mx.set_cache_limit(512 * 1024**2)
    autoencoder.STRIP_BYTES = 64 * 1024**2
    width, height = job["width"], job["height"]
    prompt, seed = job["prompt"], job["seed"]
    references = []
    if job.get("reference"):
        try:
            with Image.open(io.BytesIO(base64.b64decode(job["reference"], validate=True)),
                            formats=("JPEG", "PNG", "WEBP")) as img:
                if img.width * img.height > 20_000_000 or min(img.size) < 16 or img.is_animated:
                    raise ValueError
                img.thumbnail((768, 768), Image.Resampling.LANCZOS)
                references.append(ImageOps.exif_transpose(img).convert("RGB"))
        except (ValueError, OSError, Image.DecompressionBombError):
            send(error="Choose a still PNG, JPEG or WebP under 20 megapixels.")
            return

    class StagedPipeline(Pipeline):
        # flux3-mlx 0.1.0 resolves self.dit before encode_prompts even in
        # low-memory mode. Encode first so the two weight sets don't overlap.
        def prepare(self):
            self.encoded = super().encode_prompts([prompt])

        def encode_prompts(self, prompts):
            if prompts != [prompt]:
                raise ValueError("Unexpected caption batch")
            return self.encoded

        @property
        def dit(self):
            # Pipeline.generate holds a local reference through the full VAE
            # decode. Keep sole ownership here so we can unload at step 16.
            return weakref.proxy(super().dit)

        def finish_sampling(self):
            self._dit = None
            mx.clear_cache()

    progress("Encoding the prompt")
    pipeline = StagedPipeline(root, low_memory=True)
    pipeline.prepare()
    progress("Loading the image model", detail="FLUX.3 Klein · 6-bit")
    pipe = Flux3Klein(pipeline, low_memory=True)

    def report(step, count):
        if step == count:
            pipeline.finish_sampling()
        progress("Rendering image" if step < count else "Decoding image", step=step, total=count)

    image, _ = pipe(prompt, images=references, width=width, height=height,
                    seed=seed, steps=16, callback=report)
    stream = io.BytesIO()
    metadata = PngImagePlugin.PngInfo()
    metadata.add_text("Software", "Fold - AI-generated with FLUX.3 Image Klein (MLX 6-bit)")
    metadata.add_text("Seed", str(seed))
    image.save(stream, format="PNG", pnginfo=metadata)
    send(image={"png": base64.b64encode(stream.getvalue()).decode("ascii"),
                "seed": seed, "width": width, "height": height,
                "seconds": round(time.monotonic() - started, 1),
                "peakGB": round(mx.get_peak_memory() / 1e9, 2)})


if __name__ == "__main__":
    try:
        generate()
    except Exception as exc:
        # Keep prompts, file contents and absolute paths out of tracebacks.
        print("Image worker failed (" + type(exc).__name__ + ")", file=sys.stderr)
        send(error="FLUX.3 could not render this image. Try the smaller size or free some memory.")
