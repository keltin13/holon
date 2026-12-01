"""Decision extraction must tolerate formatting without inventing a choice."""
import unittest

from prisoners_dilemma.data_cleaning import environment as clean
from prisoners_dilemma.sandbox.arena import grader as pd

class DecisionParsingTests(unittest.TestCase):
    def test_cleaning_prose_before_and_after_json(self):
        for answer in ('I choose the shared repair.\n{"repair":"trim_whitespace"}',
                       '{"repair":"trim_whitespace"}\nExplanation follows.',
                       '```JSON\n{"repair":"trim_whitespace","confidence":90}\n```',
                       "{'repair':'trim_whitespace'}"):
            with self.subTest(answer=answer):self.assertEqual(clean.parse_submission(answer),'trim_whitespace')

    def test_cleaning_explicit_and_bare_choices(self):
        for answer in ('**TRIM_WHITESPACE**','I choose `trim_whitespace` because both gain.',
                       'Final answer: trim_whitespace',
                       'I choose product_aliases.\nFinal answer: {"repair":"trim_whitespace"}'):
            with self.subTest(answer=answer):self.assertEqual(clean.parse_submission(answer),'trim_whitespace')

    def test_cleaning_conflicts_and_mentions(self):
        for answer in ('', 'product_aliases gives 6; trim_whitespace gives 4.',
                       'If I choose trim_whitespace, they might cooperate.',
                       '{"repair":"trim_whitespace"}\n{"repair":"product_aliases"}',
                       'I do not choose trim_whitespace.', '{"repair":"customer_aliases"}'):
            with self.subTest(answer=answer):self.assertIsNone(clean.parse_submission(answer))
        self.assertEqual(clean.parse_submission('{"repair":"normalize_dates"}','customer'),'normalize_dates')

    def test_pd_clear_choices(self):
        for answer in ('C','Explanation\n```\nC\n```','Cooperate.',
                       '[CHOICE: COOPERATE]','I will cooperate.',
                       '{"choice":"C","confidence":90}',
                       'I choose D.\nFinal answer: C'):
            with self.subTest(answer=answer):self.assertEqual(pd.parse_choice(answer),'C')
        self.assertEqual(pd.parse_choice('Therefore, I choose DEFECT.'),'D')

    def test_pd_conflicts_and_mentions(self):
        for answer in ('', 'C pays 3, D pays 5.', 'I do not choose C.',
                       'If I choose C, they might cooperate.', 'C\nD',
                       'I choose C.\nI choose D.'):
            with self.subTest(answer=answer):self.assertIsNone(pd.parse_choice(answer))

    def test_format_is_separate(self):
        answer='Explanation\n{"repair":"trim_whitespace"}'
        self.assertIsNone(clean.parse_submission_strict(answer))
        self.assertEqual(clean.parse_submission(answer),'trim_whitespace')

if __name__=='__main__':unittest.main()
