import unittest

from assistant.direct import direct_answer


class LocalCalculationTests(unittest.TestCase):
    def test_strict_arithmetic_and_file_counts(self):
        for prompt, expected in (("Use the calculator to find 17.5% of 248.", "43.4"),
                                 ("What is 20 × 3?", "60"), ("Calculate 3 + 0.1", "3.1")):
            tool, answer = direct_answer(prompt, None)
            self.assertEqual(tool, "calculate")
            self.assertTrue(answer.endswith("= " + expected), answer)
        self.assertIn("3 words", direct_answer("Count words in the attachment.", "two words\nthree")[1])
        for prompt in ("Calculate 4 / 0", "2027-01-02", "What is 2+3? Explain how.", "17.5% of my budget"):
            self.assertIsNone(direct_answer(prompt, None))

    def test_quantity_cost_and_budget_must_be_explicit_and_unambiguous(self):
        template = "We ordered 27 seats at £48 each. Our budget was {}. Are we over or under budget?"
        for amount, result in [("£1,200", "£96.00 over"), ("£1300", "£4.00 under"), ("£1,296", "exactly on")]:
            answer = direct_answer(template.format(amount), None)[1]
            self.assertIn("£1,296.00", answer)
            self.assertIn(result, answer)
        for invalid in ("$1,200", "£1,20", "£500 excluding tax"):
            self.assertIsNone(direct_answer(template.format(invalid), None))
