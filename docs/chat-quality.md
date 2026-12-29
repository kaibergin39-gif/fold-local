# Checking answer quality in Fold

These are spot checks from the installed Neutrino-2 on the Mac. Wording and generation times vary with the prompt, hardware load and web results. All questions below used public material or fictional office examples.

## What changed in chat

[Answer depth settings](previews/chat-depth.png) · [Reading a page](previews/reading-apollo.png) · [Cited summary](previews/apollo-summary.png) · [Local follow-up](previews/apollo-follow-up.png)

| Prompt or test | Observed behavior |
| --- | --- |
| How can I make recurring meetings more useful for my team? | The original 89-word reply offered tips and suggested asking for an agenda. The revised 243-word reply included a reusable agenda, a 20-minute example and questions for evaluating the meeting. Generation took about 18 seconds before and 50 seconds after. |
| In one sentence, what is a database index? | The new default returned one sentence. |
| Summarize the Ada Lovelace article and explain Note G | An ordinary pasted-link request previously produced an answer from memory without a lookup. It now offers the exact link for review. With an approved page read, Fold identified the algorithm for Bernoulli numbers and qualified its historical significance. [Check the source](https://en.wikipedia.org/wiki/Ada_Lovelace#First_published_computer_program). |
| Summarize the Apollo 11 article, then ask who said “Contact light!” | An intermediate summary confused two speakers. In the final browser test the summary had inline citations and the local follow-up identified Aldrin. The two answers took about 110 seconds total. [Check the source](https://en.wikipedia.org/wiki/Apollo_11). |
| Large Wikipedia pages | Earlier reads could fail at the size limit. Live reads of Artificial intelligence, United States and World War II succeeded with the updated reader. These tests checked retrieval only. |
| What helps screen readers interpret PDF documents? | With one search and two page reads, a long query found generic screen-reader material and Fold acknowledged it lacked PDF evidence. The revised planner searched for “PDF accessibility” and found five relevant results. Its report compared [Adobe’s document checks](https://helpx.adobe.com/acrobat/using/create-verify-pdf-accessibility.html) with [WebAIM’s form guidance](https://webaim.org/techniques/acrobat/forms). The points about document language and field tooltips matched those pages. The 394-word report took about 145 seconds. |

## How to reproduce the article check

1. Paste “Summarize https://en.wikipedia.org/wiki/Apollo_11” in ordinary chat and press Send. Select **Review web request**. Check the URL in the blue field and press Send again.
2. Expand **Sources** and select **View selected passages**. Compare the summary against the names, dates, roles and events in the evidence.
3. Select **Ask this page**. The composer should show **Local copy**. Ask “Who said ‘Contact light!’ and what happened immediately afterward? Answer in two sentences.” The app selects new passages in the copy already in the tab.
4. Open **Neutrino-2 → Answer depth** in the header. Try the recurring meetings prompt in a new chat at each setting. Look for an answer that explains decisions and gives a useful example. Length alone is a poor measure of quality.

## Limits

Fold can miss a passage, misread a statement or cite evidence that does not fully support a conclusion. It checks citation numbers and figures, then can make one correction from the same material. If part of the corrected answer cannot be matched, it may show only the supported paragraphs with a note. If no usable answer remains, it offers the evidence for review. A source number alone does not establish that the answer is right.

Search results are excerpts. A result can be outdated, and a linked page may be missing, blocked or require JavaScript. For a comparison across websites, choose **Research further** and review the budget.
