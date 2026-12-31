# /// script
# requires-python = ">=3.9"
# dependencies = []
# ///
"""Tests for skills/writing/consulting-deck/scripts/verify.py. They open no web page.

Run from the repository root:

    make test

or, without Make:

    uv run tests/consulting-deck/test_verify.py
"""

from __future__ import annotations

import runpy
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

from sample_deck import SCRIPTS

verify = runpy.run_path(str(SCRIPTS / "verify.py"), run_name="verify")
find, page_text = verify["find"], verify["page_text"]


class TextTests(unittest.TestCase):
    """An excerpt is on a page only when the page has the same numbers in the same places."""

    def test_part_of_a_number(self) -> None:
        self.assert_found(
            ("The share of the firms was 12", "The share of the firms was 120 in 2019.", False),
            ("234 firms took part", "In total 1,234 firms took part.", False),
            ("The share grew by 12%", "The share grew by 12.5% in 2019.", False),
            ("5% of the firms", "Only .5% of the firms", False),
            ("Sales were $2023 million", "Sales were $2023.5 million", False),
            ("Output reached 2023 MW", "Output reached 2023.5 MW.", False),
            ("The share of the firms was 12", "The share of the firms was 12, then it fell.", True),
            ("The share grew by 12.5%", "The  share grew\nby 12.5 % in 2019.", True),
        )

    def test_unit_of_a_number(self) -> None:
        self.assert_found(
            ("Annual sales reached $1.2 million", "Annual sales reached $1.2 billion in 2025.", False),
            ("Annual sales reached $1.2M", "Annual sales reached $1.2B in 2025.", False),
            ("The plan costs $29 a month for one user", "The plan costs \u20ac29 a month for one user.", False),
            ("The plan costs 29 a month for one user", "The plan costs \u20b929 a month for one user.", False),
            ("The margin was -12% in the last year", "The margin was 12% in the last year.", False),
            ("Margin in the last year: 12%", "Margin in the last year:-12%", False),
            ("The share of the firms fell by 12%", "The share of the firms fell by 12 percentage points.", False),
            (
                "The share of the firms fell by 12 percent",
                "The share of the firms fell by 12 percentage points.",
                False,
            ),
            ("The margin was -12% in the last year", "The margin was \u221212 % in the last year.", True),
            ("The share grew from 10-12% in all areas", "The share grew from 10\u201312% in all the areas.", True),
            ("Sales reached $1.2 million", "Sales reached $ 1.2\nmillion3 in 2025.", True),
        )

    def test_loss_in_parentheses(self) -> None:
        """Accounts write a loss of 97 as (97), so an excerpt with no parentheses has another number."""
        page = "The operating income was ($97 million) in the last year."
        self.assert_found(
            ("The operating income was $97 million in the last year", page, False),
            ("The operating income was ($97 million) in the last year", page, True),
            ("The operating income was -$97 million in the last year", page, True),
            ("Operating income (97) 12 (45) in $ million", "Operating income ( 97 ) 12 ( 45 ) in $ million", True),
            ("Operating income (97) 12 45 in $ million", "Operating income ( 97 ) 12 ( 45 ) in $ million", False),
            ("Sales rose by 12% (4% with no new stores)", "Sales rose by 12% ( 4% with no new stores).", True),
            ("Costs (in $ million): (-97)", "Costs (in $ million): ( -97 )", True),
            ("In the survey of 2025, sales rose by 12%", "In the survey of (2025), sales rose by 12%.", True),
            ("Sales rose by 12% (2025)", "Sales rose by 12% in 2025.", True),
            ("The operating income was $2025", "The operating income was ($2025).", False),
            ("The operating income was 2,025", "The operating income was (2,025).", False),
        )

    def test_number_word(self) -> None:
        self.assert_found(
            ("The pilot has three runs of 2,000 cases each", "The pilot has four runs of 2,000 cases each.", False),
            ("three runs of 2,000 cases each", "The pilot has twenty-three runs of 2,000 cases each.", False),
            ("It sold 2,000 units to three million homes", "It sold 2,000 units to three billion homes.", False),
            ("It has three stores with 2,000 workers", "It has three hundred stores with 2,000 workers.", False),
            ("The pilot has three runs of 2,000 cases each", "The pilot  has three runs, of 2,000 cases each.", True),
            ("It runs three plants in Ohio and two in Texas", "It runs three plants in Ohio, and two in Texas.", True),
            ("It has twenty-five stores in 2025", "It has twenty five stores in 2025.", True),
            ("It has twenty-five stores in 2025", "It has twenty-\nfive stores in 2025.", True),
            ("It has twenty-five stores in 2025", "It has twenty-six stores in 2025.", False),
            ("It has twenty-five of them in 2025", "It has twenty, five of them in 2025.", False),
        )

    def test_number_from_another_place(self) -> None:
        share = "In the United States, the share of small firms that use at least one AI tool every week"
        self.assert_found(
            (
                "Model 5.5 is the best choice for small firms with few orders at $2 a month",
                "Model 5.6 is the best choice for small firms with few orders at $2 a month. Model 5.5 costs $3 a month.",
                False,
            ),
            (f"{share} was 12%", f"{share} was 48%, up from 12% in 2019.", False),
            ("12% of the small and 48% of the large firms", "48% of the small and 12% of the large firms", False),
            ("Sales rose from 12% to 48%", "Sales rose from 12% to 12%, then to 48%.", False),
            ("Sales were $1,234 million in 2025.", "Sales were $ 1,234 million in 2025, up 4% from 2024.", True),
        )

    def test_footnote_number(self) -> None:
        for page in (
            "Churn (1.14%)10 fell in all areas in 2025.3 Costs rose.",
            "Churn (1.14%) fell in all areas.7 In 2024",
        ):
            with self.subTest(page):
                self.assertTrue(find("Churn (1.14%) fell in all areas", page))
        self.assert_found(
            ("Churn fell in all areas in 2025.3 Costs rose", "Churn fell in all areas in 2025.3 Costs rose.", True),
            ("Churn fell in all areas in 2025", "Churn fell in all areas in 2025.3 Costs rose.", True),
            ("Churn fell in all areas in 2025. Costs rose.", "Churn fell in all areas in 2025.3 Costs rose.", True),
            ("Churn fell in all areas to 12.", "Churn fell in all areas to 12.3 Costs rose.", False),
            ("The laptop costs $1999", "The laptop costs $1999.99 in all areas.", False),
            ("The laptop costs $ 1999", "The laptop costs $ 1999.99 in all areas.", False),
            ("Firms sold 2025", "Firms sold 2025.3 million units.", False),
            ("Firms sold 2025", "Firms Sold 2025.3 Million Units.", False),
            ("Sales of 2023 units in 2025", "Sales of 2023.5 units in 2025.", False),
            ("The firms have 1234 stores", "The firms have 12[3]34 stores.", False),
            ("Churn of small firms fell to 12%", "Churn of small firms3 fell to 12% in 2025.", True),
            ("Churn of small firms fell to 12%", "Churn of small firms [3] fell to 12% in 2025.", True),
            ('"Churn fell." Costs rose by 12%', "\u201cChurn fell.\u201d3 Costs rose by 12% in 2025.", True),
            ("Churn of small firms 12%", "Churn of small firms3 5% 12%", False),
        )

    def test_footnote_number_on_a_web_page(self) -> None:
        for excerpt, body, expected in (
            ("The 96 million users pay $9 a month", b"The 96 million users<sup>3</sup> pay $9 a month.", True),
            (
                "The 96 million users pay $9",
                b'The <b>96 million users</b><sup><a href="#n">[3]</a></sup> pay $9.',
                True,
            ),
            ("Sales rose by 12%. Costs fell in 2025.", b"Sales rose by 12%.<sup>(3)</sup> Costs fell in 2025.", True),
            ("Sales rose in 2025. Costs fell by 12%.", b"Sales rose in 2025.<sup>3</sup> Costs fell by 12%.", True),
            ("The 96 million users 3 pay $9 a month", b"The 96 million users<sup>3</sup> pay $9 a month.", True),
            ("The plan costs $9 a month", b"The plan costs <b>$9</b><sup>99</sup> a month.", False),
            ("The plan costs $9. a month", b"The plan costs $9.<sup>99</sup> a month.", False),
            ("The laptop costs $1999 in all areas", b"The laptop costs $1999<sup>99</sup> in all areas.", False),
            ("The laptop costs $1999. in all areas", b"The laptop costs $1999.<sup>99</sup> in all areas.", False),
            ("A sample has 10 cells", b"A sample has 10<sup>6</sup> cells.", False),
        ):
            with self.subTest(body):
                page = page_text(b"<p>" + body + b"</p>", "text/html", "https://example.org/report")
                self.assertEqual(find(excerpt, page), expected)

    def test_ellipsis(self) -> None:
        page = "The share of small firms with AI grew quickly from 2019 on, to 48%."
        self.assert_found(
            ("The share of small firms ... grew quickly from 2019 ... to 48%", page, True),
            ("The share of small firms ... grew quickly from 2019 ... to 12%", page, False),
            ("grew quickly from 2019 ... The share of small firms", page, False),
            ("The share of small firms with AI grew quickly from 2019 on ... down to 48%", page, False),
            ("The share of small firms [...] to 12%", page + " x" * 200 + " Prices rose to 12%.", False),
            (
                "The share of small firms [...] A survey of 900 firms",
                page + " x" * 2000 + " A survey of 900 firms.",
                True,
            ),
        )

    def assert_found(self, *cases: tuple[str, str, bool]) -> None:
        for excerpt, page, expected in cases:
            with self.subTest(excerpt, page=page[:80]):
                self.assertEqual(find(excerpt, page), expected)


class TableTests(unittest.TestCase):
    """The value of a table excerpt is in the row and in the column of the excerpt."""

    def test_cell(self) -> None:
        now, plan = "Does this firm use AI now?", "Does this firm plan to use AI?"
        sheet = [
            ["Survey of firms"],
            ["State", "Question", "Answer", "Q3 2025", "Q4 2025"],
            ["AL", now, "Yes", "17%", "18%"],
            ["AL", now, "Yes, but rarely", "5%", "6%"],
            ["AL", plan, "Yes", "25%", "26%"],
            ["IN", now, "Yes", "31%", "32%"],
            ["IN", "Total cost", "", "$40", "$50"],
            ["IN", "Total", "", "$60", "$70"],
            ["IN", "Firms with at least 500 workers", "100 answers", "7%", "8%"],
            ["IN", "Firms with at least 1,000 workers", "", "9%", "10%"],
            ["IN", "Firms with at least 1000 workers in Ohio", "", "11%", "12%"],
            ["IN", "Growth of \u22125% to 0%", "", "13%", "14%"],
            ["IN", "Growth of 0% to 5%", "", "15%", "16%"],
            ["IN", "Interest rate of 0.5%", "", "19%", "20%"],
            ["IN", "Interest rate of 5.0%", "", "21%", "22%"],
            ["IN", "Firms with 10 -19 workers", "", "23%", "24%"],
            ["IN", "Firms with 10% -19% growth", "", "27%", "28%"],
            ["IN", "Change from Q2 2024 to Q2 2025", "", "29%", "30%"],
            ["500", "-3% to 0% of growth", "", "25%", "26%"],
            ["IN", "Income below -$5 million", "", "31%", "32%"],
            ["IN", "Scope 1 and 2 emissions", "", "33%", "34%"],
            ["IN", "Workers aged 16 to 24 (3)", "", "35%", "36%"],
            ["IN", "Workers aged 25 to 54 years2", "", "37%", "38%"],
            ["IN", "Phase 4 and phase5 costs", "", "39%", "40%"],
            ["IN", "Stores", "", "1350", "2400.0"],
        ]
        row = f'State "AL", "{now}", answer "Yes"'
        cases = [
            (f'{row}; column Q3 2025 = "17%"', True),
            (f'{row}; column "Q3 2025" = "17%"', True),
            (f'{row}; column \u201cQ3 2025\u201d = "17%"', True),
            (f'{row} = "18%"', True),
            ('"AL", "Does this firm now use AI tools?", "Yes"; column Q3 2025 = "17%"', True),
            ('"AL", "Does this firm now use AI tools?", "Yes"; column Q3 2025 = "5%"', False),
            (f'{row}; column Q4 2025 = "17%"', False),
            (f'{row}. Column Q4 2025 = "17%"', False),
            (f'{row}; column Q1 2026 = "17%"', False),
            (f'{row}; column Q3 2025 = "25%"', False),
            (f'{row}; column Q3 2025 = "31%"', False),
            (f'State "IN", "{now}", answer "Yes"; column Q3 2025 = "31%"', True),
            (f'State "IN", "{now}", answer "Yes"; column Q3 2025 = "17%"', False),
            ('"IN", "Total"; column Q3 2025 = "$60"', True),
            ('"IN", "Total"; column Q3 2025 = "$40"', False),
            ('"IN", "Firms that have at least 500 workers"; column Q3 2025 = "7%"', True),
            ('"IN", "Firms with at least 100 workers"; column Q3 2025 = "7%"', False),
            ('"IN", "Firms with at least 200 workers"; column Q3 2025 = "7%"', False),
            ('"IN", "Firms with at least 500 workers, 100 answers"; column Q3 2025 = "7%"', True),
            ('"IN", "Firms that have at least 1000 workers"; column Q3 2025 = "9%"', True),
            ('"IN", "Firms with at least 1000 workers"; column Q3 2025 = "9%"', True),
            ('"IN", "Firms with at least 1000 workers"; column Q3 2025 = "11%"', False),
            ('"IN", "Growth from 0% to 5%"; column Q3 2025 = "13%"', False),
            ('"IN", "Growth from 0% to 5%"; column Q3 2025 = "15%"', True),
            ('"IN", "Growth from -5% to 0%"; column Q3 2025 = "13%"', True),
            ('"IN", "Interest rate at 5.0%"; column Q3 2025 = "19%"', False),
            ('"IN", "Interest rate at 5.0%"; column Q3 2025 = "21%"', True),
            ('"IN", "Interest rate at .5%"; column Q3 2025 = "19%"', True),
            ('"IN", "Interest rate at .5%"; column Q3 2025 = "21%"', False),
            ('"IN", "All firms with 10-19 workers"; column Q3 2025 = "23%"', True),
            ('"IN", "All firms with 10%-19% growth"; column Q3 2025 = "27%"', True),
            ('"IN", "The change from Q2 2024 to Q2 2025"; column Q3 2025 = "29%"', True),
            ('"IN", "The change from Q3 2024 to Q3 2025"; column Q3 2025 = "29%"', False),
            ('"500", "-3% to 0% growth"; column Q3 2025 = "25%"', True),
            ('"IN", "The income below -$5 million"; column Q3 2025 = "31%"', True),
            ('"IN", "The income below $5 million"; column Q3 2025 = "31%"', False),
            ('"IN", "All scope 1 and 2 emissions"; column Q3 2025 = "33%"', True),
            ('"IN", "Scope 1 emissions"; column Q3 2025 = "33%"', False),
            ('"IN", "All workers aged 16 to 24"; column Q3 2025 = "35%"', True),
            ('"IN", "All workers aged 16"; column Q3 2025 = "35%"', False),
            ('"IN", "Workers aged 25 to 54 years"; column Q3 2025 = "37%"', True),
            ('"IN", "Phase 4 costs"; column Q3 2025 = "39%"', False),
            ('"IN", "Stores"; column Q3 2025 = "1,350"', True),
            ('"IN", "Stores"; column Q4 2025 = "2,400"', True),
        ]
        for excerpt, expected in cases:
            with self.subTest(excerpt):
                self.assertEqual(find(excerpt, [[["Notes"]], sheet]), expected)


class PageTests(unittest.TestCase):
    def test_table_with_the_content_type_of_excel(self) -> None:
        """Some sites send a CSV file with this content type. An Excel file starts with "PK" too, and then with two more bytes."""
        for name in ("Area", "PK"):
            with self.subTest(name):
                body = f"{name},2025\nNorth,1350\n".encode()
                sheets = page_text(body, "application/vnd.ms-excel", "https://example.org/sales.csv?id=3")
                self.assertEqual(sheets, [[[name, "2025"], ["North", "1350"]]])

    def test_excel_file_with_the_content_type_of_a_table(self) -> None:
        """The first bytes of the file say that it is not a text. These tests run without the package that reads it."""
        sheet = mock.Mock(**{"iter_rows.return_value": [("North", 1350, None)]})
        package = mock.Mock(**{"load_workbook.return_value.worksheets": [sheet]})
        with mock.patch.dict("sys.modules", openpyxl=package):
            sheets = page_text(b"PK\x03\x04", "text/csv", "https://example.org/sales.csv")
        self.assertEqual(sheets, [[["North", "1350", ""]]])


if __name__ == "__main__":
    unittest.main()
