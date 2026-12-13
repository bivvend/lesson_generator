import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from PIL import Image
from pptx import Presentation

from src.booklet_display import reference_warnings, resolve_booklet_references
from src.equation_renderer import editable_math, equation_png
from src.powerpoint_generation_models import LessonSlidePlan, SlideSpec
from src.powerpoint_models import ResourceCatalogue
from src.powerpoint_renderer import PowerPointRenderer


class SlideRenderingTests(unittest.TestCase):
    def test_native_physics_notation(self):
        examples = {
            r"\Delta T": "ΔT", r"\Delta Q": "ΔQ", r"\times": "×",
            r"\theta": "θ", "m": "m", r"\mathrm{J}": "J", r"\div": "÷",
            r"80^{\circ}\mathrm{C}": "80°C", r"\boxed{336\,000\ \mathrm{J}}": "336 000 J",
        }
        for latex, expected in examples.items():
            with self.subTest(latex=latex):
                self.assertEqual("".join(run.text for run in editable_math(latex)), expected)
        self.assertGreater(editable_math("m^2")[1].baseline, 0)
        self.assertGreater(editable_math("10^{-3}")[1].baseline, 0)
        self.assertLess(editable_math(r"T_{\mathrm{final}}")[1].baseline, 0)

    def test_complex_physics_renders_at_physical_size(self):
        for latex in (r"c=\frac{\Delta Q}{m\Delta T}", r"v=\sqrt{\frac{2E}{m}}", r"\boxed{\frac{1}{2}mv^2}"):
            with self.subTest(latex=latex):
                png, width, height = equation_png(latex, dpi=300, size=22, font="stix")
                with Image.open(png) as image:
                    self.assertEqual((width, height), (image.width / 300, image.height / 300))
                    self.assertEqual(image.mode, "RGBA")
                    self.assertLess(image.getchannel("A").getextrema()[0], 255)
                self.assertLess(width, 3)

    def test_saved_deck_has_native_table_and_no_raw_ids_or_overlays(self):
        reference = "heat:S001-E001-Q001"
        refs = resolve_booklet_references({
            "heat": {
                "title": "Heat booklet",
                "pages": [{"pdf_page_number": 10, "printed_page_number": "7"}],
                "sections": [{"elements": [{"id": "S001-E001", "questions": [{
                    "id": "S001-E001-Q001", "question_number": "4(b)",
                    "source_references": [
                        {"role": "question", "pdf_page_number": 10},
                        {"role": "answer", "pdf_page_number": 11},
                    ],
                }]}]}],
            },
        }, pdf_fallback=True)
        self.assertEqual(refs[reference]["display_reference"], "Booklet p. 7, Question 4(b)")
        self.assertEqual(refs[reference]["pdf_pages"], [10])
        self.assertEqual(refs[reference]["subpart"], "(b)")
        self.assertEqual(reference_warnings("Page 7, Question 4(b)", [reference], refs), [])
        self.assertTrue(reference_warnings("Page 11, Question 1", [reference], refs))
        content = r"""# Equation and units

1. *Complete* **{{booklet:heat:S001-E001-Q001}}** and leave ____ blank.
- Use $m^2$ and \(\theta\).
$$
c=\frac{\Delta Q}{m\Delta T}
$$
| Quantity | Unit |
|----------|------|
| \(\Delta Q\) | J |
\[
v=\sqrt{\frac{2E}{m}}
\]
$$\unknowncommand{x}$$
"""
        plan = LessonSlidePlan(
            class_name="10-O", year_group="Year 10", topic="Heat",
            lesson_slot_id="R1", lesson_title="Heat",
            slides=[SlideSpec(
                slide_id="S1", planned_activity_id=None, slide_type="booklet_activity",
                layout_type="equation_focused", title="Equation and units",
                content_markdown=content, booklet_references=[reference],
            )],
        )
        catalogue = ResourceCatalogue(
            topic="Heat", presentations=[], slides=[], shapes=[], assets=[],
            text_resources=[], visual_resources=[], whole_slide_resources=[],
        )
        renderer = PowerPointRenderer(Path("prompts/visual_config.json"))
        with TemporaryDirectory() as directory:
            output = Path(directory) / "lesson.pptx"
            result = renderer.render(plan, catalogue, output, booklet_references=refs)
            self.assertEqual(renderer.validate_rendered(output, 1).warnings, [])
            self.assertTrue(any("S1" in warning and "unknowncommand" in warning for warning in result.warnings))
            slide = Presentation(output).slides[0]
            texts = [shape.text for shape in slide.shapes if shape.has_text_frame]
            self.assertEqual(texts.count("Equation and units"), 1)
            self.assertIn("question 4(b) on p7", "\n".join(texts))
            self.assertIn("____", "\n".join(texts))
            self.assertNotIn(reference, "\n".join(texts))
            self.assertNotIn(r"\unknowncommand", "\n".join(texts))
            self.assertIn(r"\unknowncommand", slide.notes_slide.notes_text_frame.text)
            self.assertEqual([s.table.cell(1, 0).text for s in slide.shapes if s.has_table], ["ΔQ"])
            pictures = [s for s in slide.shapes if s.shape_type == 13]
            self.assertEqual(len(pictures), 2)
            self.assertTrue(all(s.width < 3 * 914400 for s in pictures))
            self.assertLess(pictures[0].top + pictures[0].height, pictures[1].top)


if __name__ == "__main__":
    unittest.main()
