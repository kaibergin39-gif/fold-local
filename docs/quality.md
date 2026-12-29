# How Fold checks its work

In the message box, choose **+ → Try a meeting → Send → Review & save tasks**. Check the names and dates against the source, then save the rows you want. In **Projects → Actions**, mark one complete and choose **Draft follow-up**. The resulting email should mention only the open work. You can edit or copy it locally.

## What to check before trusting an answer

| Situation | What Fold does | Your check |
| --- | --- | --- |
| A question about a project | Selects matching passages in the active project. Checks cited text before showing the answer. | Open the numbered passage. Confirm the right person, time period and source version. |
| A request for an ID | Preserves leading zeroes, matches common separators and checks for absent or ambiguous records. | Use the full prefix and number. Confirm both IDs appear when comparing records. |
| A long conversation | Estimates the space needed for the answer and tools before sending. You can inspect excerpts, send only the latest message or cancel. | Keep the full file in the latest message for counts and exhaustive summaries. Excerpts can omit details. |
| A web comparison | Starts with an empty public topic. Uses only approved search and page allowances. Flags gaps it detects in the comparison. For single pages, Fold can show labeled quotations if the answer fails verification. | Check dates, source independence and whether each side uses the same units. The coverage check uses words and proximity. A mention alone may be insufficient. |
| Meeting notes | Matches quotations, owners and dates. Saves only selected actions and the available supporting quotes. | Review negations, changes of plan, quoted proposals and unassigned work. A verbatim line may be out of date. |
| A generated email | Opens the message in a separate draft. The workflow source appendix stays out. | Check the message itself for sensitive facts. Nothing is sent automatically. |

Fold checks for common changes to quantities, direction, actors, currencies, frequency, status and negation. These are local rules, primarily for English. They can reject correct wording or miss misleading claims. Citations show which text to inspect. They cannot establish whether the underlying source is accurate.

In **Research**, select a citation to see the claim alongside the saved passage. This preview stays on your Mac. Opening the original website is a separate action. The report shows how many pages and search snippets it actually cites. The source list also includes other results considered during the run. The downloaded Markdown retains the numbered links.

The original conversation remains visible in its open browser tab after locking a project. Locking stops reuse of its private history. Clear the session before sharing the screen.

## Release checks

- The [claim cases](../tests/test_claims.py) include originals, valid paraphrases and deliberately altered statements. Each must give the expected result in the web, project, report and workflow validators. [Project chat tests](../tests/test_semantic.py) also check that rejected text never appears as a streamed fragment.
- Browser tests use temporary vaults for [project and memory boundaries](../web/tests/semantic.spec.ts), [actions and retries](../web/tests/commitments.spec.ts), [oversized chats](../web/tests/context.spec.ts), [workflow drafts](../web/tests/workflows.spec.ts) and [research approvals](../web/tests/research.spec.ts). Only the project tests create vaults.
- On the fictional 41-search review set, hybrid retrieval ranked the correct source first for 12 of 12 answerable questions. Keyword fallback ranked 9 of 12 first. All eight missing lookups returned no candidate. No search retrieved a different project's document. With the writing preference explicitly marked, all three draft requests included it, none included the unrelated family note and disabling memory excluded all notes. These checks measure passage selection on a small known set.
- A separate [museum and fishery test](../tests/test_retrieval_holdout.py) passed 13 of 14 checks on its first run. A catering request retrieved an unrelated boiler quote. Ordinary facts in drafts now require stronger topic overlap, an exact ID or an explicit request for a named note. All 14 checks passed after the change. The examples now serve as regression tests.
- In the [50-question model comparison](../scripts/benchmark/README.md), Quick scored 44, Think scored 49 and the 4-bit MLX challenger scored 37. Think took 2.7 times as long per batch. Quick remains the default. These were multiple-choice decisions with fixed evidence. Privacy decisions were simulated. Enforce consent and access boundaries in code regardless of model performance.

### Repeat the tests

After setup, start Fold and leave it idle. From the repository root run the following in a second terminal. The browser suite uses Google Chrome.

```sh
.venv/bin/python -B -m unittest discover -s tests
(cd web && npm test)
```

Set `FOLD_TEST_VOICE=1` for the installed Whisper tests. The browser suite has additional opt-ins. `FOLD_TEST_MEETING=1` transcribes synthetic speech and runs the meeting workflow. `FOLD_TEST_IMAGE=1` exercises the installed FLUX model. `FOLD_TEST_ARTICLES=1`, `FOLD_TEST_WEB=1` and `FOLD_TEST_RESEARCH=1` contact public websites with the fixed test topics. Run these on an idle Mac. They can take several minutes.

## Checking live research

To check the browser integrations on an idle Mac, run `(cd web && FOLD_TEST_BROWSER=1 npm test -- browser-live.spec.ts)`. This opens public pages on Quotes to Scrape and Python’s documentation site through Fold and checks the local model’s citations. The regular Python suite also exercises a fictional supplier site with real Chromium and Agent Browser and an in-memory network reader.

### Browser examples

These are individual development checks from 29 December 2026 on a 16 GB M4. The sites and search results can change. Try these with [the page reader](agent-mode.md#browser-controls).

| Starting page or topic | Task | Observed result |
| --- | --- | --- |
| [Quotes to Scrape](https://quotes.toscrape.com/js/) | Render a JavaScript collection. | The text reader returned 23 characters. Playwright returned 1,499 characters including the first author’s name. |
| [Python documentation](https://docs.python.org/3/) | Run **Explore a site** from the workflow library. | Agent Browser selected the [tutorial](https://docs.python.org/3/tutorial/index.html) and [library reference](https://docs.python.org/3/library/index.html). Fold paused for review with both links and finished after approval. |
| [Books to Scrape](https://books.toscrape.com/) | Follow links for “travel and mystery”. Ask for the counts and an example price in each category. | Fold cited the two catalogue pages separately. The counts (11 and 32) and prices (£45.17 and £47.82) matched the demo pages. |
| [GOV.UK](https://www.gov.uk/browse/working) | Find holidays and working hours. | The reader found the contract and working hours page and the UK bank holidays page. |
| Python lists and tuples | Deep Research with one search and three reads. | The report finished in 117 seconds. All three pages came from the same site, so Fold flagged limited evidence. |
| Apollo 11 landing and return | Deep Research with two searches and four reads. | The first comparison used two BBC pages. With the same four excerpts, the revised writer finished in 148 seconds, cited all four pages in roughly 810 words, and compared [NPR’s account of the tracking problem](https://www.npr.org/2019/07/19/743076259/how-a-10-year-old-boy-helped-apollo-11-return-to-earth) with [the BBC’s mission timeline](https://www.bbc.co.uk/newsround/48789792). |

These checks cover navigation and selected facts. Review the cited passages for other claims. Multiple pages can share a publisher or describe the same underlying source.

### Research benchmarks

Fold can plan simple queries and rank direct matches without a model call. It can read two different sites at once. Attempts still count against the approved budget, including failed pages. Only selected evidence goes to the local writer. Fold checks each claim against its cited passages and can omit a failed secondary finding while keeping the supported report. A rejected draft or a stalled writer can still produce labeled research notes.

For **Short report**, the local writing step starts with a 135-second deadline. If the first draft needs correction, **Revising report** appears and Fold makes one more local attempt with the same evidence. It can extend the writing deadline by up to 40 seconds for that correction. Planning and browsing take additional time. You can stop the run at any point.

The [research benchmark](../scripts/research_benchmark.py) exercises the installed model, search worker and public websites. With Fold running and idle, use the following command for three public topics. Each has a maximum of two searches and four page reads.

```sh
.venv/bin/python -B scripts/research_benchmark.py --approve-web
```

Use `--case mlx --pages 3` for the original comparison, or `--topic "How do solar panels work?"` for your own public question. Keep personal information out of topics. The benchmark saves reports, excerpts and phase timings under `.tools/research-benchmark/`. These files stay outside Git. Results depend on the search index, website availability and local load.

The benchmark checks for a cited answer, distinct findings, comparison, limitations, working citation numbers, multiple hosts and at least one cited page. A digest or incomplete run fails. Review the saved passages to check factual support, particularly numbers, scope and exceptions. Two different websites can rely on the same underlying source.

In one consecutive run on a 16 GB M4 with Neutrino-2, all three topics produced reports within the initial writing deadline. These elapsed times include browsing, with up to two searches and four page reads per topic.

| Topic | Elapsed | Cited findings | Pages cited |
| --- | ---: | ---: | ---: |
| SQLite vs PostgreSQL for a small web app | 64 s | 4 | 3 |
| MLX vs Core ML on Apple silicon | 119 s | 5 | 3 |
| How heat pumps work in cold climates | 137 s | 3 | 3 |

## Deep Research

Open **+ → Research** in the message box or **Library → Research** in the sidebar. Choose **Deep Research**, enter a public topic and review the limits before **Approve & start**. The default allows up to four searches and eight page attempts. Choose a smaller budget or adjust either limit independently. Failed reads count. Your files, project memory and chat history stay out of public searches.

Fold first collects evidence and assigns each source a number. The local model then writes an executive summary and outlines the report. Each section gets its own selection of passages, with a preference for new details. The final pass compares sources and identifies an open question. The writing passes cannot browse. Allow several minutes and keep the tab open.

<img src="previews/deep-research.png" alt="Fold showing a cited executive summary while it writes the first of four sections" width="720">

You can read each checked section as it arrives, inspect a numbered citation without leaving Fold and use **Jump to…** to navigate the report. **Stop** keeps completed sections in the tab. Use **Download partial report** to keep an interrupted result. A new run requires a new approval.

Fold gives each writing pass up to 150 seconds and allows up to two local repairs across the entire report. It checks source IDs, numbers and wording against the passages used for that section. It can discard unsupported paragraphs, flag missing sections or return research notes if the evidence is thin. These checks can miss errors. Inspect the cited text before relying on a finding.

To repeat the live tests on an idle Mac, start Fold and run either command from the project folder. Both use public websites. The first runs the three benchmark questions above. The second runs the MLX comparison in a browser and checks progressive display, citation previews, navigation and Markdown export.

```sh
.venv/bin/python -B scripts/research_benchmark.py --deep --approve-web
(cd web && FOLD_TEST_DEEP_RESEARCH=1 npm test -- research-live.spec.ts -g 'Deep Research')
```

The deep benchmark requires at least 500 words of distinct cited prose, three body sections of at least 60 words each, a summary, source comparison and limitations. It checks for two cited pages on different hosts and rejects partial reports. These are test criteria for the sample topics. Fold should produce a shorter answer when the evidence is limited.

These are individual live runs during development on a 16 GB M4 with Neutrino-2. The database and heat pump tests used the local API. The MLX test used the browser. Times include browsing. Word counts cover the cited summary, body and source comparison.

| Topic | First text | Finished | Words | Pages cited |
| --- | ---: | ---: | ---: | ---: |
| SQLite vs PostgreSQL for a small web app | 27 s | 3 min 12 s | 1,065 | 4 |
| How heat pumps work in cold climates | 26 s | 3 min 16 s | 1,154 | 6 |
| MLX vs Core ML on Apple silicon | 28 s | 3 min 1 s | 941 | 4 |

## Five-person usability pilot

**Pending human testing.** The automated reopen test verifies persistence. It cannot tell us whether people discover the controls without guidance.

Use a separate macOS test account with a disposable vault and fictional projects. Include installation from the README and first use. Time each person’s usual process on a comparable set of fictional notes for a baseline. Give each participant the same [meeting notes](Office%20move.txt) and a different empty project. Ask them to turn the notes into actions, correct one deadline, keep the commitments, close the tab, reopen the saved work the next day and prepare a follow-up that excludes completed items. Avoid naming buttons. Stop before sending anything. Keep the passphrase available to the participant.

Record whether each person independently reopened the same approved rows, whether the deadline and source survived, and whether the draft omitted closed work. Count any facilitator hint as assisted. Log the first point of confusion, the number of corrections, voluntary return visits and elapsed time from notes to both a usable draft and saved tasks without collecting prompts, recordings or names. A suggested success threshold is **at least four of five unassisted reopens**, a faster median than the usual workflow and zero cross-project disclosures. Revisit navigation and labels for recurring points of confusion. Repeat with new participants after changes.
