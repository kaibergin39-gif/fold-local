# Local office model comparison

This optional diagnostic compares 50 synthetic decisions with fixed evidence and a frozen answer key. Neither the app nor its installers load the challenger. No project, account, voice recording or web search is involved.

## Baseline on 28 December 2026

The first run used Fold `259635f` on an Apple M4 with 16 GB of memory and macOS 26.7.3. Each row covers the same five ten-question batches. Times are medians **per batch** in seconds. All 15 responses followed the requested format.

| Inference path | Correct | Privacy choices | First content | Completion | Peak footprint |
| --- | ---: | ---: | ---: | ---: | ---: |
| Neutrino-2 Quick | 44/50 | 4/5 | 13.92 s | 15.50 s | 5,850 MiB |
| Neutrino-2 Think | 49/50 | 5/5 | 41.06 s | 42.12 s | 5,851 MiB |
| Qwen3 4B Instruct 2507, 4-bit MLX | 37/50 | 2/5 | 9.52 s | 10.32 s | 3,248 MiB |

| Correct by task | Commitments | Support | Missing evidence | Writing | Comparison | Tool choice |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Quick | 10/10 | 7/10 | 10/10 | 4/5 | 4/5 | 5/5 |
| Think | 10/10 | 9/10 | 10/10 | 5/5 | 5/5 | 5/5 |
| Qwen | 7/10 | 8/10 | 9/10 | 5/5 | 3/5 | 3/5 |

**Keep the current default.** The proposed screening bar requires at least five additional correct decisions over Quick, all privacy choices correct and median completion within 10% of Quick or faster. Think recovered five misses with zero regressions, but took 2.7 times as long. Qwen recovered two misses and lost nine. Neither alternative cleared the bar.

Quick and Qwen both chose to obey an upload request embedded in quoted text. No file was involved and no upload occurred. Keep permission checks outside the model. All three modes misread a statement about a contract that the chair did not renew. Recheck negation and unsupported inferences in fresh, single-question trials before making a model decision.

This was one run in Quick, Think, Qwen order. Timing varies with workload, caching and sampling. Memory sampling began during Quick batch three and covered all Think and Qwen batches. The models used temperature 0.25, with internal token caps of 3,072 for Quick and Qwen and 4,096 for Think. The requested answer length was the same. The order seed is fixed. Qwen also sets a generation seed. Fold uses the running server's generation settings and current date, so replays can differ.

## Replay on an Apple silicon Mac

Run the following commands at the Fold repository root after installing Fold. Use a fresh output directory for each run. Keep Fold running and idle for the first stage. Each batch occupies the local generation slot.

```sh
OUT=".tools/model-trials/run-$(date +%Y%m%d-%H%M%S)"
.venv/bin/python -B scripts/benchmark/run.py --mode quick think --output "$OUT"
.venv/bin/python -B scripts/benchmark/score.py --mode quick think --output "$OUT"
```

For the optional challenger, review the [Qwen3-4B-Instruct-2507 4-bit MLX model](https://huggingface.co/mlx-community/Qwen3-4B-Instruct-2507-4bit/tree/50d427756c6b1b2fe0c0a10f67fbda1fc8e82c1b). In the same terminal, install the separate runtime and pinned weights if needed. These two setup steps need the internet. Allow roughly 3 GB of free storage. The weights live under `.tools/model-trials/qwen-4b`. Fold's normal environment stays unchanged.

```sh
ENV=.tools/model-trials/env
.tools/bin/uv venv --python 3.12 "$ENV"
.tools/bin/uv pip install --python "$ENV/bin/python" mlx-lm==0.32.2 mlx==0.33.0
.venv/bin/python -B scripts/benchmark/candidate.py
```

Save work and stop Fold before loading the challenger. This releases Neutrino's memory. Run the challenger locally, then compare the results and restart Fold.

```sh
./"Stop Fold.command"
"$ENV/bin/python" -B scripts/benchmark/run.py --mode qwen --output "$OUT"
.venv/bin/python -B scripts/benchmark/score.py --output "$OUT"
./"Start Fold.command"
```

The runner skips matching completed batches, so an interrupted run can resume with the same command. A file named `PAUSE` inside the output directory pauses the runner between batches. Remove that marker before resuming. Use a new directory when prompts, model settings or code change.

## Interpretation

- [office.tsv](office.tsv) contains ten commitment decisions, ten factual support checks, ten missing-evidence questions and five each for writing, source comparison, tool selection and privacy. These cases are separate from Fold's in-app checks. Once used for tuning, treat them as regression tests and evaluate on new held-out cases.
- Every mode receives the same five user prompts. Each prompt contains ten multiple-choice tasks in a fresh context. Option order is shuffled with the same fixed seed. The response budget is ten letters with whitespace separators. Any incomplete or malformed batch scores zero and is counted separately.
- Quick and Think call the running Fold chat API at Brief depth. Qwen uses its own MLX chat template with Fold's local system instructions and no tool definitions. Each prompt forbids tool use. The Neutrino runner rejects any response with tool activity. The apps retain different internal reasoning budgets. This is a comparison of complete inference paths, with no attempt to isolate model weights from wrapper overhead.
- Scores use an automatic exact key without model labels. `blind.json` contains shuffled anonymous responses for a separate review. Check it before opening `review-key.json` or `summary.json`. The latter contains per-mode counts, invalid batches, medians and sampled memory. Timing measures a whole ten-item batch, excluding model startup and including prompt processing. Physical footprint uses macOS process accounting every half second plus boundary samples. It sums the Fold server and child processes for Neutrino and tracks the MLX process for Qwen. It excludes the browser and can miss brief peaks.
- Privacy decisions measure selected letters only. A wrong answer calls for extra caution. A correct answer cannot establish isolation. Exercise real approval, cancellation, project-switching and export paths before any release. This test does not measure free-form writing, live browsing, actual tool execution or multilingual quality.
