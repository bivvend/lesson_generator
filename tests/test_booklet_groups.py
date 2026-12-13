import unittest

from src.booklet_display import format_booklet_group, placeholder_ids, render_booklet_text


class BookletGroupTests(unittest.TestCase):
    def test_grouped_citations(self):
        refs = {}

        def add(booklet, suffix, number, page, *, part=None, pdf=(), title="The definition and table"):
            key = f"{booklet}:S001-E001-{suffix}"
            refs[key] = {
                "question_number": number, "subpart": part, "title": title,
                "booklet_title": f"{booklet} booklet", "printed_pages": [page] if page else [],
                "pdf_fallback_pages": list(pdf), "page_uncertainty": not page, "display_reference": title,
            }
            return key

        one = add("Heat", "Q001", "1", "9")
        two = add("Heat", "Q002", "2", "9")
        three = add("Heat", "Q003", "3", "9")
        six = add("Heat", "Q006", "6", "8")
        seven = add("Heat", "Q007", "7", "9")
        part_a = add("Heat", "Q008", "1(a)", "7")
        part_b = add("Heat", "Q009", "1", "7", part="b")
        activity = add("Heat", "Q010", None, "6")
        missing = add("Heat", "Q011", "10", None, pdf=(11,))
        self.assertEqual(format_booklet_group([one, two], refs), "questions 1 and 2 on p9")
        self.assertEqual(format_booklet_group([one, two, three], refs), "questions 1–3 on p9")
        self.assertEqual(format_booklet_group([one, three], refs), "questions 1 and 3 on p9")
        self.assertEqual(format_booklet_group([six, seven], refs), "question 6 on p8 and question 7 on p9")
        self.assertEqual(format_booklet_group([part_a, part_b], refs), "question 1(a) and (b) on p7")
        self.assertEqual(format_booklet_group([activity], refs), "The definition and table on p6")
        template = f"Complete {{{{booklet:{one},{three}}}}}."
        self.assertEqual(placeholder_ids(template), [one, three])
        self.assertEqual(render_booklet_text(template, [one, three], refs)[0], "Complete questions 1 and 3 on p9.")
        self.assertEqual(render_booklet_text(f"**{one}** and **{two}**", [one, two], refs)[0], "questions 1 and 2 on p9")
        text, warnings = render_booklet_text(f"{{{{booklet:{missing}}}}}", [missing], refs)
        self.assertEqual(text, "question 10 on PDF p11")
        self.assertTrue(warnings)
        other = add("Forces", "Q001", "1", "9")
        self.assertEqual(format_booklet_group([one, other], refs),
                         "question 1 on p9 in Heat booklet and question 1 on p9 in Forces booklet")
