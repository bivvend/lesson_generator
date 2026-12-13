from datetime import date
from types import SimpleNamespace
import unittest

from src.booklet_planning import lesson_budget, review_plan
from src.planner_requirements import workbook_entries
from src.planning_models import PlannedActivity, PlannedLesson, TopicLessonPlan


class BookletPlanningTests(unittest.TestCase):
    def test_review_distinguishes_modelling_from_pupil_completion(self):
        ref = "heat:S001-E001-Q001"
        activity = PlannedActivity(
            activity_id="A1", title="Model question", activity_type="worked_example",
            estimated_duration_minutes=8, element_ids=[], question_ids=[ref],
            description="Model the method.", pupils_complete=False,
        )
        lesson = PlannedLesson(
            lesson_slot_id="L1", lesson_title="Heat", learning_objectives=[],
            specification_references=[], activities=[activity], required_equipment=[],
            assessment=None, teacher_notes=None,
        )
        plan = TopicLessonPlan(
            class_name="10-O", year_group="Year 10", topic="Heat", planned_lessons=[lesson],
            missing_resources=[], departures_from_sow=[], warnings=[],
        )
        slot = SimpleNamespace(
            slot_id="L1", available=True, lesson_date=date(2027, 1, 26),
            duration_minutes=75, notes="Revision first.\n35-minute test.",
        )
        context = SimpleNamespace(
            class_name=plan.class_name, topic=plan.topic, booklet_references=[],
            booklet_analyses=[{"booklet_id": "heat", "analysis": {
                "title": "Heat", "sections": [{"title": "Specific heat capacity", "elements": [{
                    "id": "S001-E001", "element_type": "practice_question",
                    "questions": [{"id": "S001-E001-Q001", "question_number": "1", "pdf_page_numbers": [8]}],
                }]}],
            }}],
            lesson_slots=[slot], specification_coverage_requirements=[],
        )
        self.assertEqual(workbook_entries(slot)["Notes"], slot.notes)
        self.assertEqual([row["id"] for row in review_plan(plan, context)["unallocated"]], [ref])
        activity.pupils_complete = True
        self.assertEqual(review_plan(plan, context)["summary"]["planned_required_items"], 1)
        activity.estimated_duration_minutes = lesson_budget(slot) + 1
        self.assertTrue(any("exceed" in error for error in review_plan(plan, context)["errors"]))

