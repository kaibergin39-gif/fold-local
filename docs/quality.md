# How Fold checks its work

The fastest way to try the full loop is **Try a meeting → Send → Review & save tasks**. Check the names and dates against the source, then save the rows you want. In **Projects → Actions**, mark one complete and choose **Draft follow-up**. The resulting email should mention only the open work. You can edit or copy it locally.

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

Research allows up to 135 seconds for the local writing step. Planning and browsing take additional time. If the draft fails verification or writing times out, Fold presents available evidence directly. For a comparison of two recognized subjects, look for a table that separates page excerpts from search snippets. Check the original pages before relying on a snippet.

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

## Five-person usability pilot

**Pending human testing.** The automated reopen test verifies persistence. It cannot tell us whether people discover the controls without guidance.

Use a separate macOS test account with a disposable vault and fictional projects. Include installation from the README and first use. Time each person’s usual process on a comparable set of fictional notes for a baseline. Give each participant the same [meeting notes](Office%20move.txt) and a different empty project. Ask them to turn the notes into actions, correct one deadline, keep the commitments, close the tab, reopen the saved work the next day and prepare a follow-up that excludes completed items. Avoid naming buttons. Stop before sending anything. Keep the passphrase available to the participant.

Record whether each person independently reopened the same approved rows, whether the deadline and source survived, and whether the draft omitted closed work. Count any facilitator hint as assisted. Log the first point of confusion, the number of corrections, voluntary return visits and elapsed time from notes to both a usable draft and saved tasks without collecting prompts, recordings or names. A suggested success threshold is **at least four of five unassisted reopens**, a faster median than the usual workflow and zero cross-project disclosures. Revisit navigation and labels for recurring points of confusion. Repeat with new participants after changes.
