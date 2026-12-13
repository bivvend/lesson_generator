from datetime import date
from typing import Any, Literal

from pydantic import BaseModel


class LessonSlot(BaseModel):
    slot_id: str
    class_name: str
    year_group: str | None
    week_commencing: date | None
    week_number: str | None
    lesson_date: date | None
    day: str | None
    periods: list[str]
    lesson_number: str | None
    topic: str | None
    is_double: bool
    duration_minutes: int
    contents: str | None
    experiment: str | None
    notes: str | None
    homework_to_set: str | None
    homework_to_collect: str | None
    data_to_collect: str | None
    data_for_progress_grades: str | None
    available: bool
    unavailable_reason: str | None
    source_worksheet: str
    source_row: int


class DepartmentWeek(BaseModel):
    week_commencing: date | None
    departmental_week_number: str | None
    year_group: str
    topic: str | None
    subtopic: str | None
    expected_curriculum_content: str | None
    specification_references: list[str]
    assessment_requirements: str | None
    departmental_deadlines: str | None
    practical_requirements: str | None
    class_specific_instructions: str | None
    additional_notes: str | None
    source_worksheet: str
    source_row: int


class RetrievalSuggestion(BaseModel):
    year_group: str | None
    current_topic: str | None
    previous_topic: str | None
    suggestion: str
    source_worksheet: str
    source_row: int


class BookletReference(BaseModel):
    booklet_id: str
    source_file: str
    title: str | None
    section_id: str | None
    element_id: str | None
    question_id: str | None
    pdf_page_numbers: list[int]
    qualified_id: str


class PlanningContext(BaseModel):
    class_name: str
    year_group: str | None
    topic: str | None
    start_date: date | None
    end_date: date | None
    lesson_slots: list[LessonSlot]
    departmental_weeks: list[DepartmentWeek]
    retrieval_suggestions: list[RetrievalSuggestion]
    booklet_analyses: list[dict[str, Any]]
    booklet_references: list[BookletReference]
    specification_analysis: dict[str, Any] | None
    specification_coverage_requirements: list[str]
    teacher_planning_instructions: list[str]
    warnings: list[str]


class HomeworkTask(BaseModel):
    description: str
    element_ids: list[str]
    question_ids: list[str]
    estimated_minutes: int | None
    required_resources: list[str]
    due_slot_id: str | None
    due_date: date | None
    purpose: str
    requires_booklet: bool
    alternative_copy: str | None


class PlannedActivity(BaseModel):
    activity_id: str
    title: str
    activity_type: Literal[
        "retrieval",
        "explanation",
        "worked_example",
        "guided_practice",
        "independent_practice",
        "practical",
        "demonstration",
        "assessment",
        "review",
        "other"
    ]
    estimated_duration_minutes: int
    element_ids: list[str]
    question_ids: list[str]
    description: str
    pupils_complete: bool



class PlannedLesson(BaseModel):
    lesson_slot_id: str
    lesson_title: str
    learning_objectives: list[str]
    specification_references: list[str]
    activities: list[PlannedActivity]
    required_equipment: list[str]
    assessment: str | None
    teacher_notes: str | None
    homework_task: HomeworkTask | None = None
    collect_booklets: bool = False
    return_booklets: bool = False


class TopicLessonPlan(BaseModel):
    class_name: str
    year_group: str | None
    topic: str
    planned_lessons: list[PlannedLesson]
    missing_resources: list[str]
    departures_from_sow: list[str]
    warnings: list[str]
