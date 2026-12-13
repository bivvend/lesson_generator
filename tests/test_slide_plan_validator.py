import unittest
from types import SimpleNamespace

from src.booklet_display import placeholder_ids
from src.powerpoint_generation_models import LessonSlidePlan, SlideSpec
from src.slide_plan_validator import SlidePlanValidator


class SlideReferenceTests(unittest.TestCase):
    def test_practical_graph_citation_is_added_without_changing_questions(self):
        practical = "shc_booklet:S003-E004"
        questions = [f"{practical}-Q00{i}" for i in (3, 4, 5)]
        context = SimpleNamespace(
            activities=[{"activity_id": "L3-A4", "question_ids": questions,
                         "element_ids": [practical], "pupils_complete": True}],
            relevant_booklet_content=[], homework_task=None,
        )
        content = "Plot the graph and answer {{booklet:" + ",".join(questions) + "}}."
        plan = LessonSlidePlan(
            class_name="10-O", year_group=None, topic="Heat", lesson_slot_id="10-O-R11",
            lesson_title="Changes of state", slides=[
                SlideSpec(slide_id="S1", planned_activity_id="L3-A4", slide_type="question",
                          layout_type="text_only", title="Graph interpretation",
                          content_markdown=content, booklet_references=questions),
            ],
        )
        updated = SlidePlanValidator.attach_assigned_booklet_refs(plan, context)
        self.assertTrue(updated.slides[0].content_markdown.startswith(content))
        self.assertEqual(placeholder_ids(updated.slides[0].content_markdown), [*questions, practical])
        self.assertEqual(updated, SlidePlanValidator.attach_assigned_booklet_refs(updated, context))

    def test_mixed_placeholders_are_qualified_within_their_own_task(self):
        first = "shc_booklet:S002-E004-Q004"
        second = "shc_booklet:S002-E004-Q005"
        homework = "shc_booklet:S002-E009-Q005"
        plan = LessonSlidePlan(
            class_name="10-O", year_group=None, topic="Heat", lesson_slot_id="L1",
            lesson_title="Heat", slides=[
                SlideSpec(slide_id="S1", planned_activity_id="A1", slide_type="question",
                          layout_type="text_only", title="Practice",
                          content_markdown="Complete {{booklet:" + first + ",Q005,Q999}}.",
                          booklet_references=[first]),
                SlideSpec(slide_id="S2", planned_activity_id=None, slide_type="homework",
                          layout_type="text_only", title="Homework",
                          content_markdown="Complete {{booklet:Q005}}."),
            ],
        )
        context = SimpleNamespace(
            activities=[{"activity_id": "A1", "question_ids": [first, second], "element_ids": []}],
            homework_task={"question_ids": [homework], "element_ids": []},
        )
        updated = SlidePlanValidator.qualify_booklet_placeholders(plan, context)
        self.assertEqual(placeholder_ids(updated.slides[0].content_markdown), [first, second, "Q999"])
        self.assertEqual(updated.slides[0].booklet_references, [first, second])
        self.assertEqual(updated.slides[1].booklet_references, [homework])
        context.activities[0]["question_ids"].append(homework)
        ambiguous = SlidePlanValidator.qualify_booklet_placeholders(plan, context)
        self.assertIn("Q005", placeholder_ids(ambiguous.slides[0].content_markdown))

    def test_questions_do_not_require_a_duplicate_parent_citation(self):
        parent = "shc_booklet:S002-E004"
        table = "shc_booklet:S002-E002"
        questions = [f"{parent}-Q001", f"{parent}-Q002"]
        task = {"element_ids": [parent, table], "question_ids": questions}
        content = [{
            "booklet_id": "shc_booklet", "element": {"id": "S002-E004"},
            "standalone_activity": False,
            "questions": [{"id": "S002-E004-Q001"}, {"id": "S002-E004-Q002"}],
        }]
        required = SlidePlanValidator.required_booklet_refs(task, content, complete=True)
        self.assertEqual(required, {*questions, table})
        self.assertEqual(required - {table, questions[0]}, {questions[1]})
        self.assertEqual(
            SlidePlanValidator.required_booklet_refs(
                {"element_ids": [parent], "question_ids": []}, content, complete=True,
            ),
            set(),
        )
        content[0]["standalone_activity"] = True
        self.assertEqual(
            SlidePlanValidator.required_booklet_refs(task, content, complete=True),
            {*questions, table, parent},
        )
