# Local workflows and quality tests

Choose **Workflows → Guided workflows** on the home screen or **Library → Workflows** in the sidebar. The source box starts with your unsent chat draft or, if that is empty, the text of the current attachment. Check the contents before running. You can paste different text, append a document with **Add document**, or use **Try example** when the box is empty. The combined limit is 24,000 characters. For files choose TXT, MD, CSV, DOCX or PDF with selectable text, up to 5 MiB each.

| Workflow | What happens | What you get |
| --- | --- | --- |
| Meeting | A meeting analyst extracts explicit commitments. Fold matches each quote against the notes and checks the owner and deadline against that quote. A correspondence writer uses these verified inputs. | A follow-up email and an appendix of commitments in the original wording. If the notes have no identifiable commitments, try **Brief**. |
| Brief | An evidence analyst selects up to eight key passages. Fold retains matched quotations and gives them to a briefing writer. | An executive brief and the source passages used. |
| Edit | A copy reviewer selects phrases containing important facts. A line editor receives those phrases and the full original. | A revised draft. Use a short passage for detailed rewrites, since the model may reach its output limit on long files. |

Choose **Run workflow**. Fold shows the current role, step and elapsed time. The model handles one job at a time. If another task is running, yours will wait. **Stop** cancels the request and keeps your source available in the dialog. Closing the dialog ends that interactive run and discards its temporary results.

**Download** saves the full result as a plain-text file, including supporting material where available. **Copy email** copies just the message. **Use draft in chat** opens a fresh draft and leaves the original composer intact. For meetings, **Review tasks** opens the project review screen. Check names, assignments and dates before using a draft. **Back** returns to the source box. To repeat a workflow on a schedule, use the separate project scheduling controls.

## What Fold checks

The specialists share the local Neutrino-2 model. Each role starts with a fresh context. The first role returns structured data validated by Pydantic AI. The writing role receives only the data described above. No role can run general tools, visit websites, send email, execute commands or change files.

Fold checks for new figures, links, email addresses, English weekdays and certain relative dates. It also checks for shared source vocabulary. Meeting checks look for extracted owners and deadlines together and for repeated commitments. A single short fact should produce a short brief. Edit checks look for dropped figures or contact details and certain wordy introductions.

When a check fails, a revision editor receives the same source material and a list of failed checks. It gets one attempt to produce a corrected version. If that still fails, Fold withholds the draft and shows the failed checks. The analyst can also make one format correction. This limits a normal workflow to four model requests.

Expand the check count to see what ran. Review important statements against the source before sharing. Text matching can miss a paraphrase or accept a claim with the wrong meaning. Checks can also flag equivalent date and number formats. An excerpt list may omit relevant material. A passed check count cannot establish completeness or factual accuracy.

## Run the installed model tests

Choose **Library → Workflows → Tests → Run tests**. The suite sends an empty request to the local test endpoint, so it never includes your current draft. It runs one synthetic input per workflow through the same analysis, writing and check steps. It can take several minutes. Expand each result to see the test input, draft and score details.

- Meeting checks that the name, task and day survived and that the deadline appeared once.
- Brief checks that the reduction and percentage survived in 15 words or fewer.
- Edit checks that the wordy opening disappeared, the Atlas budget stayed intact and the draft became at least two words shorter.

The tests score the generated draft separately from the evidence appendix. **Save results** downloads the score and examples as a text file. The score is a small regression check for this model and these prompts. It does not predict accuracy across other documents or languages.

### A run on this Mac

The initial test caught a weakness in checking only for expected words. The model repeated the meeting action twice, extended a one-sentence finding into speculative recommendations and left the edit unchanged. All three still contained their expected facts. After tightening both the writing instructions and the checks, the installed Neutrino-2 passed all three revised examples.

| Test | Result from the revised run |
| --- | --- |
| Meeting | The draft gave the subject “Agenda update” and stated once that Lena would share the agenda on Tuesday. |
| Brief | The full answer was “The pilot reduced waste by 18%.” |
| Edit | The model shortened “Just wanted to say that the Atlas budget is $350.” to “Atlas budget is $350.” |

## Repeat the engineering checks

The Python tests use synthetic model responses. Run the browser tests while Fold is running. They use mocked workflow results to check review, export, draft insertion, failure handling and cancellation.

```sh
.venv/bin/python -B -m unittest discover -s tests -p test_workflows.py -v
(cd web && npm test -- workflows.spec.ts)
```
