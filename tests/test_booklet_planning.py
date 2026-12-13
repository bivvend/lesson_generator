from datetime import date
from types import SimpleNamespace
import unittest

from src.booklet_planning import omission_references, review_plan
from src.planner_requirements import requirements_for_slot, validate_planner_requirements
from src.planning_models import PlannerBinding
from src.planning_models import BookletAllocation, HomeworkTask, PlannedActivity, PlannedLesson, TopicLessonPlan


class BookletPlanningTests(unittest.TestCase):
    def test_explicit_no_homework_and_omission_range(self):
        slot = SimpleNamespace(slot_id="L1", available=True, lesson_date=date(2027, 3, 1),
                               homework_to_set="None.")
        lesson = SimpleNamespace(lesson_slot_id="L1", activities=[], planner_bindings=[],
                                 homework_task=None, homework=None)
        plan = SimpleNamespace(planned_lessons=[lesson])
        context = SimpleNamespace(lesson_slots=[slot])
        self.assertEqual(validate_planner_requirements(plan, context), [])
        lesson.homework_task = SimpleNamespace(description="A quiz")
        self.assertIn("explicitly says not to set homework", validate_planner_requirements(plan, context)[0])
        refs = ["a:S001-E001-Q001", "a:S001-E002-Q001", "b:S001-E001-Q001"]
        items = dict.fromkeys(refs, {"question": True})
        self.assertEqual(omission_references(f"{refs[0]} to {refs[1]}", items), refs[:2])
        self.assertEqual(omission_references(f"{refs[0]} to {refs[2]}", items), [])

    def test_planner_requires_each_entry_in_its_own_lesson(self):
        slot = SimpleNamespace(slot_id="L1", available=True, lesson_date=date(2027, 3, 1),
                               notes="Revise first.\n35-minute test.", homework_to_set="Complete the revision mat.")
        self.assertEqual(list(requirements_for_slot(slot)), ["notes:1", "notes:2", "homework_to_set:1"])
        lesson = SimpleNamespace(
            lesson_slot_id="L1", activities=[SimpleNamespace(activity_id="A1", description="Revise first.")],
            planner_bindings=[
                PlannerBinding(requirement_id="notes:1", target="activity", activity_id="A1"),
                PlannerBinding(requirement_id="homework_to_set:1", target="homework", activity_id=None),
            ],
            homework_task=SimpleNamespace(description="An unrelated quiz."), teacher_notes=None,
        )
        plan = SimpleNamespace(planned_lessons=[lesson])
        context = SimpleNamespace(lesson_slots=[slot])
        errors = validate_planner_requirements(plan, context)
        self.assertEqual(len(errors), 2)
        self.assertTrue(any("35-minute test" in error for error in errors))
        self.assertTrue(any("Complete the revision mat" in error for error in errors))
        lesson.activities[0].description += " 35-minute test."
        lesson.planner_bindings.append(PlannerBinding(requirement_id="notes:2", target="activity", activity_id="A1"))
        lesson.homework_task.description = "Complete the revision mat."
        self.assertEqual(validate_planner_requirements(plan, context), [])

    def test_modelling_and_homework_access(self):
        ref = "heat:S001-E001-Q001"
        activity = PlannedActivity(
            activity_id="A1", title="Model question", activity_type="worked_example",
            estimated_duration_minutes=8, booklet_id="heat", element_ids=[],
            question_ids=[ref], description="Model the method.", lesson_slot_id="L1",
            booklet_allocation=BookletAllocation(category="modelled", pupils_complete=False),
        )
        lesson = PlannedLesson(
            lesson_slot_id="L1", lesson_title="Heat", learning_objectives=[],
            specification_references=[], booklet_id="heat", booklet_page_numbers=[8],
            activities=[activity], required_equipment=[], homework=None,
            assessment=None, teacher_notes=None,
        )
        plan = TopicLessonPlan(
            class_name="10-O", year_group="Year 10", topic="Heat", planned_lessons=[lesson],
            covered_specification_references=[], uncovered_specification_references=[],
            unused_booklet_elements=[], missing_resources=[], departures_from_sow=[],
            warnings=[], booklet_first=True,
        )
        context = SimpleNamespace(
            booklet_analyses=[{"booklet_id": "heat", "analysis": {
                "title": "Heat", "sections": [{"title": "Specific heat capacity", "elements": [{
                    "id": "S001-E001", "element_type": "practice_question",
                    "questions": [{"id": "S001-E001-Q001", "question_number": "1", "pdf_page_numbers": [8]}],
                }]}],
            }}],
            lesson_slots=[SimpleNamespace(
                slot_id="L1", available=True, lesson_date=date(2027, 1, 26),
                week_commencing=date(2027, 1, 25), duration_minutes=75, notes=None,
            )],
            specification_coverage_requirements=[],
        )
        review = review_plan(plan, context)
        self.assertEqual(review["summary"]["planned_required_items"], 0)
        self.assertEqual(review["summary"]["unallocated_questions"], 1)
        activity.booklet_allocation.pupils_complete = True
        self.assertEqual(review_plan(plan, context)["summary"]["planned_required_items"], 1)
        lesson.collect_booklets = True
        lesson.homework_task = HomeworkTask(
            description="Complete the question.", element_ids=[], question_ids=[ref],
            estimated_minutes=5, required_resources=["Student booklet"], set_slot_id="L1",
            due_slot_id=None, due_date=None, purpose="Practice", requires_booklet=True,
            alternative_copy=None,
        )
        self.assertTrue(any("collected booklet" in error for error in review_plan(plan, context)["errors"]))
