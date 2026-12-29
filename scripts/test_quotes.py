"""How a message's own words are told apart from what it quotes, and whether a quote is the question they were asked."""
from __future__ import annotations

import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "clients")]

from app import quotes  # noqa: E402

ASKED = "Here's what I'd do.\n**Create the Delta tag in DataSift?**\nSay yes to create it."
OLD = "Here's what I'd do.\nCreate the Alpha tag in DataSift?\nSay yes to create it."


class Quotes(unittest.TestCase):
    def test_own_words_leave_out_every_kind_of_quote(self):
        for text, own in (
            ("yes", "yes"), ("a\n> b\nc", "a\nc"), ("&gt; b\nc", "c"), (" > b\nc", "c"), ("a\n>>> b\nc", "a"),
            ("a ```b``` c", "a   c"), ("a\n```\nb\n```\nc", "a\nc"), ("a\n```\nb", "a"), ("> ```\nb", ""),
            ("say `b`", "say `b`"), ("5 > 3", "5 > 3"), ("a\0b", "a b"), ("", ""), (None, ""),
        ):
            with self.subTest(text):
                self.assertEqual(quotes.own_words(text), own)

    def test_pieces_never_join_across_a_quote(self):
        for text, pieces in (
            ("a\nb", ["a\nb"]), ("a\n> x\nb", ["a", "b"]), ("a\n&gt; x\nb", ["a", "b"]), ("a ```x``` b", ["a", "b"]),
            ("a\n```\nx\n```\nb", ["a", "b"]), ("> x", []), ("a\n>>> x\nb", ["a"]), ("a\n> x\n> y\nb\nc", ["a", "b\nc"]),
            ("a\0b", ["a b"]), (None, []),
        ):
            with self.subTest(text):
                self.assertEqual(quotes.pieces(text), pieces)

    def test_a_quote_of_the_question_matches(self):
        for quote in (
            "> Create the Delta tag in DataSift?", "&gt; Create the Delta tag in DataSift?", "> create the delta tag",
            "> **Create the Delta tag in DataSift?**", "> *Create the Delta tag in DataSift?*", "> Quinn: Create the Delta tag?",
            "> Here\u2019s what I\u2019d do.\n>\n> Create the Delta tag in DataSift?", "```\nCreate the Delta tag in DataSift?\n```",
            "> Here's what I'd do.\n> Create the Delta tag in DataSift?\n> Say yes to create it.", "", "> ---",
        ):
            with self.subTest(quote):
                self.assertFalse(quotes.mismatch(quote + "\nYea do that.", ASKED, [OLD]))

    def test_a_quote_of_anything_else_does_not(self):
        for quote in (
            "> Create the Alpha tag in DataSift?", "&gt; Create the Alpha tag in DataSift?", "> Alpha",
            "```\nCreate the Alpha tag in DataSift?\n```", "> Create the Delta tag in DataSift?\n> Create the Alpha tag in DataSift?",
            "> Create the Delta tag\n> and delete the rest", "> Create the Delta", "> Say yes to create it.", "> Create the Del",
        ):
            with self.subTest(quote):
                wrong = quotes.mismatch(quote + "\nYea do that.", ASKED, [OLD])
                self.assertEqual(wrong, quote != "> Create the Delta")

    def test_a_quote_that_only_says_this_one_matches(self):
        for quote, wrong in (("> The plan", False), ("> the plan\n> Create the Alpha tag", True), ("> that", True)):
            with self.subTest(quote):
                self.assertEqual(quotes.mismatch(quote + "\nyes", ASKED, [OLD], lambda line: line == "the plan"), wrong)
        self.assertTrue(quotes.mismatch("> The plan\nyes", ASKED, ["Okay with you? The plan."], lambda line: line == "the plan"))

    def test_a_no_is_theirs_unless_we_wrote_it(self):
        posted = ["Nothing saved. Create the Delta tag?"]
        for text, left in (
            ("yes\n> no", "yes"), ("yes\n```\nno\n```", "yes\n```\nno\n```"), ("```\nCreate the Delta tag?\n```\nyes", "```\n```\nyes"),
            ("```Create the Delta tag?```\nyes", "yes"), ("Create the Delta tag?\nyes", "Create the Delta tag?\nyes"),
            ("yes\n>>> x\nCreate the Delta tag?\nno", "yes\nno"), ("```\nCreate the Alpha tag?\n```\nyes", "```\nCreate the Alpha tag?\n```\nyes"),
        ):
            with self.subTest(text):
                self.assertEqual(quotes.doubts(text, posted), left)

    def test_numbers_and_symbols_are_whole(self):
        for line, said, same in (
            ("Run 5", "Run 5?", True), ("Run 5", "Run 5,000?", False), ("Run 5", "Run 25?", False), ("Run 5", "Run 5.5?", False),
            ("the C tag", "the C++ tag", False), ("the C++ tag", "the C# tag", False), ("the C++ tag", "the C++ tag.", True),
            ("tag C", "tag C++", False), ("Delta", "Delta-2", False), ("$30", "30", False), ("A &amp; B", "A & B", True),
            ("", "anything", False), ("?", "anything?", False),
        ):
            with self.subTest(line=line, said=said):
                self.assertEqual(quotes.says(line, said), same)

    def test_a_request_in_quotation_marks_is_an_example(self):
        run = re.compile(r"\bunderwrit\w*")

        def name(before, inside, after):
            return not run.search(inside.casefold()) or run.fullmatch(inside) is not None

        for text, asks in (
            ('He wrote "Underwrite 12 Oak St"', False), ("It says “underwrite 12 Oak St”", False), ("Try `underwrite 12 Oak St`", False),
            ('Underwrite "12 Oak St"', True), ('Run "underwrite" on 12 Oak St', True), ("Underwrite 12 Oak St", True),
            ("He wrote 'Underwrite 12 Oak St'", False), ("It says ‘underwrite 12 Oak St’", False), ("It says 'don't underwrite 12 Oak St'", False),
            ("It says «underwrite 12 Oak St»", False), ('It says “underwrite 12 Oak St', False), ('It says "Quick note.\nUnderwrite 12 Oak St"', False),
            ("It's the sellers' house, underwrite 12 O'Brien St. That's all", True), ('Lot is 12" off. Underwrite 12 Oak St, 6" pipe', True),
            ("A '90s house. Underwrite 12 Oak St", True), ("Underwrite '12 Oak St'", True),
        ):
            with self.subTest(text):
                self.assertEqual(bool(run.search(quotes.without_examples(text, name).casefold())), asks)

    def test_what_is_in_quotation_marks(self):
        self.assertEqual(quotes.marked("""Say "yes", 'don't post' or ‘Bob’s’ and `x`. The sellers' dog isn't here"""), ["yes", "don't post", "Bob’s", "x"])
        self.assertEqual(quotes.without_examples("Run it. Notes say 'post it'."), "Run it. Notes say  .")


if __name__ == "__main__":
    unittest.main()
