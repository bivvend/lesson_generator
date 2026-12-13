from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from pptx import Presentation
from src.config import SLIDE_MAX_OUTPUT_TOKENS

from src.lesson_context_builder import LessonContextBuilder
from src.powerpoint_generation_models import LessonSlidePlan, SlideSpec
from src.powerpoint_models import ResourceCatalogue
from src.powerpoint_renderer import PowerPointRenderer
from src.slide_generation_agent import SlideGenerationAgent
from src.slide_plan_validator import SlidePlanValidator


class TeachingVisualTests(unittest.TestCase):
    def test_truncated_slide_response_is_reported_without_retry(self):
        context = SimpleNamespace(
            model_dump=lambda **kwargs: {"relevant_visual_resources": []},
            activities=[], relevant_visual_resources=[], booklet_references=[],
            relevant_booklet_content=[], resolved_booklet_references={}, lesson_slot_id="R1",
        )
        usage = SimpleNamespace(model_dump=lambda **kwargs: {"output_tokens": SLIDE_MAX_OUTPUT_TOKENS})
        response = SimpleNamespace(
            status="incomplete", incomplete_details=SimpleNamespace(reason="max_output_tokens"),
            output_text='{"slides":[', id="truncated", usage=usage,
        )
        with TemporaryDirectory() as directory, patch("src.slide_generation_agent.OpenAI") as sdk:
            request = sdk.return_value.responses.create
            request.return_value = response
            diagnostic = Path(directory) / "failure.json"
            with self.assertRaisesRegex(RuntimeError, "max_output_tokens"):
                SlideGenerationAgent(Path("prompts/slide_generation.txt")).generate(
                    context, diagnostic_path=diagnostic,
                )
            request.assert_called_once()
            self.assertEqual(request.call_args.kwargs["max_output_tokens"], SLIDE_MAX_OUTPUT_TOKENS)
            self.assertIn(response.id, diagnostic.read_text(encoding="utf-8"))

    def test_response_only_allows_ids_for_renderable_candidates(self):
        candidates = [
            {"resource_id": "picture", "available": True},
            {"resource_id": "whole-slide-reference", "available": False},
        ]
        definition = SlideGenerationAgent.response_format(candidates)["schema"]["$defs"]["SlideSpec"]
        self.assertEqual(definition["properties"]["visual_resource_ids"]["items"]["enum"], ["picture"])
        self.assertNotIn("booklet_references", definition["properties"])
        empty = SlideGenerationAgent.response_format([])["schema"]["$defs"]["SlideSpec"]
        self.assertNotIn("visual_resource_ids", empty["properties"])
        self.assertNotIn("visual_resource_ids", empty["required"])
        self.assertEqual(
            SlideGenerationAgent.response_format([{"resource_id": "other", "available": True}])
            ["schema"]["$defs"]["SlideSpec"]["properties"]["visual_resource_ids"]["items"]["enum"],
            ["other"],
        )

    def test_unknown_visual_warns_but_preserves_the_slide(self):
        missing = "density-eureka-can-method"
        deck = LessonSlidePlan(
            class_name="10-O", year_group=None, topic="Heat", lesson_slot_id="L1", lesson_title="Density",
            slides=[SlideSpec(
                slide_id="S1", planned_activity_id="A1", slide_type="explanation",
                layout_type="text_and_image", title="Measuring volume",
                content_markdown="Collect and measure the displaced water.", visual_resource_ids=[missing],
            )],
        )
        context = SimpleNamespace(
            lesson_slot_id="L1", activities=[{"activity_id": "A1", "element_ids": [],
                                             "question_ids": [], "pupils_complete": False}],
            booklet_references=[], available_booklet_references=[], relevant_booklet_content=[],
            resolved_booklet_references={}, homework_task=None,
        )
        catalogue = ResourceCatalogue(topic="Heat", presentations=[], slides=[], shapes=[], assets=[],
                                      text_resources=[], visual_resources=[], whole_slide_resources=[])
        validation = SlidePlanValidator.validate(deck, context, catalogue)
        self.assertFalse(validation.errors)
        self.assertTrue(any(missing in warning for warning in validation.warnings))
        with TemporaryDirectory() as directory:
            output = Path(directory) / "lesson.pptx"
            result = PowerPointRenderer(Path("prompts/visual_config.json")).render(deck, catalogue, output)
            self.assertEqual(result.visual_usage["failed_resources"][0]["resource_id"], missing)
            texts = [shape.text for shape in Presentation(output).slides[0].shapes if shape.has_text_frame]
            self.assertIn("Collect and measure the displaced water.", texts)

    def test_text_retrieval_does_not_need_selected_visuals(self):
        catalogue = {
            "slides": [{"slide_id": "S1", "title": "Heating curve"}],
            "text_resources": [
                {"resource_id": "T1", "slide_id": "S1",
                 "original_text": "Why does the temperature stay constant on the heating curve?"},
                {"resource_id": "T2", "slide_id": "S2",
                 "original_text": "A lens refracts the beam of light."},
            ],
        }
        lesson = {"lesson_title": "Heating curve", "learning_objectives": ["Explain the temperature plateau"],
                  "activities": [{"title": "Temperature plateau", "description": "Read the heating curve."}]}
        found = LessonContextBuilder.select_text_resources(catalogue, lesson, set(), set(), set())
        self.assertEqual([row["resource_id"] for row in found], ["T1"])
