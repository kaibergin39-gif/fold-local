"""Regression cases for short local writing prompts and long evidence views."""
import json
import unittest

from assistant.research_evidence import PROMPT_BYTES, focus, writer_cards


def card(i, text, *, read=True):
    return {"id": i, "site": f"report{i}.example", "title": f"Report {i}",
            "kind": "page excerpt" if read else "search snippet", "excerpt": text}


class ResearchEvidenceTests(unittest.TestCase):
    def test_budget_keeps_numbering_and_prefers_pages_without_erasing_the_local_copy(self):
        navigation = "Skip to main content and view all available reports. " * 120
        ferry = "A return ferry ticket costs £20 in the winter season."
        train = "The return train ticket costs £35 on this route."
        cards = {i: card(i, navigation + sentence) for i, sentence in ((4, ferry), (6, train))}
        cards[7] = card(7, "The train runs at night.", read=False)
        result = writer_cards("Compare train and ferry fares", cards, [("train", ""), ("ferry", "")])
        self.assertEqual(list(result), [4, 6])
        self.assertIn(ferry, result[4]["excerpt"])
        self.assertIn(train, result[6]["excerpt"])
        self.assertNotIn("Skip to main", result[4]["excerpt"])
        self.assertIn(navigation, cards[4]["excerpt"])
        self.assertEqual(result[6]["id"], 6)

    def test_missing_side_retains_a_tentative_snippet_and_multiple_full_pages(self):
        cards = {i: card(i, f"Ferry route {i} offers cheaper winter tickets. " * 128) for i in [1, 2]}
        cards[3] = card(3, "The train offers no winter discount.", read=False)
        results = writer_cards("Compare ferry and train fares", cards, [("train", ""), ("ferry", "")])
        self.assertEqual(list(results), [1, 2, 3])
        self.assertEqual(results[3], cards[3])

    def test_byte_budget_after_json_escaping_and_non_ascii(self):
        cards = {i: card(i, ('聞くと「駅」から"列車"に乗れるそうです。' * 40)) for i in range(1, 9)}
        result = writer_cards("列車", cards)
        serialized = json.dumps(list(result.values()), ensure_ascii=False, separators=(",", ":"))
        self.assertLessEqual(len(serialized.encode()), PROMPT_BYTES)
        self.assertTrue(result and all(c["excerpt"] for c in result.values()))

    def test_soft_breaks_and_missing_passages_cannot_create_new_facts(self):
        a = "The early ferry was suspended\nonly on Fridays."
        b = "The late ferry will operate every weekend."
        raw = a + " … " + b + " " + ("Another item in the footer. " * 80)
        selected = focus("Early and late ferry", raw, 170, ())
        self.assertEqual(selected, a.replace("\n", " ") + " … " + b)

    def test_prompt_passages_can_include_a_late_requested_field(self):
        text = ("The ferry operates each day of the week including weekends. " * 75 +
                "A new ferry ticket now includes one bicycle at no extra charge.")
        got = focus("Compare ferry ticket terms", text, 160, [("ferry", "bicycle")])
        self.assertIn("one bicycle", got)

    def test_how_question_keeps_steps_that_do_not_repeat_the_subject(self):
        intro = "A fountain pen works by moving ink from a reservoir."
        process = ("The feed draws the liquid through a narrow channel. "
                   "The nib then transfers it to the paper. "
                   "Air replaces the lost volume to keep the flow steady.")
        noise = "This store offers a fountain pen with a limited edition finish. " * 35
        selected = focus("How does a fountain pen work?", noise + intro + " " + process, 300, ())
        self.assertIn(process, selected)
