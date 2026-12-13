from typing import Literal

from pydantic import BaseModel, Field


SlideType = Literal[
    "title",
    "learning_objectives",
    "retrieval_starter",
    "explanation",
    "worked_example",
    "booklet_activity",
    "gap_fill",
    "practical_instructions",
    "question",
    "answers",
    "plenary",
    "homework",
]

LayoutType = Literal[
    "title_only",
    "text_only",
    "text_and_image",
    "image_only",
    "two_columns",
    "equation_focused",
    "large_visual",
    "image_question",
    "visual_comparison",
    "diagram_instructions",
    "visual_gallery",
    "graph_focus",
]


class SlideSpec(BaseModel):
    slide_id: str
    planned_activity_id: str | None
    slide_type: SlideType
    layout_type: LayoutType
    title: str
    content_markdown: str
    visual_resource_ids: list[str] = Field(default_factory=list)
    visual_caption: str | None = None
    visual_purpose: str | None = None
    text_resource_ids: list[str] = Field(default_factory=list)
    booklet_references: list[str] = Field(default_factory=list)
    specification_references: list[str] = Field(default_factory=list)
    speaker_notes: str | None = None
    associated_answer_slide_id: str | None = None
    warnings: list[str] = Field(default_factory=list)


class LessonSlidePlan(BaseModel):
    class_name: str
    year_group: str | None
    topic: str
    lesson_slot_id: str
    lesson_title: str
    slides: list[SlideSpec]
    warnings: list[str] = Field(default_factory=list)


class LessonContext(BaseModel):
    class_name: str
    year_group: str | None
    topic: str
    lesson_slot_id: str
    lesson_title: str
    lesson_slot: dict
    learning_objectives: list[str]
    activities: list[dict]
    homework: str | None
    homework_task: dict | None = None
    booklet_first: bool = False
    planner_requirements: dict = Field(default_factory=dict)
    planner_bindings: list[dict] = Field(default_factory=list)
    assessment: str | None
    teacher_notes: str | None
    teacher_planning_instructions: list[str]
    departmental_context: list[dict]
    retrieval_requirements: list[dict]
    preceding_lesson: dict | None
    following_lesson: dict | None
    booklet_references: list[str]
    available_booklet_references: list[str]
    resolved_booklet_references: dict[str, dict] = Field(default_factory=dict)
    specification_references: list[str]
    relevant_booklet_content: list[dict]
    relevant_specification_points: list[dict]
    relevant_text_resources: list[dict]
    relevant_visual_resources: list[dict]
    visual_retrieval: dict = Field(default_factory=dict)
    relevant_whole_slide_resources: list[dict]
    source_paths: dict[str, str | None]


class GenerationValidation(BaseModel):
    visual_usage: dict = Field(default_factory=dict)
    warnings: list[str] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)
    slide_count: int = 0
    rendered_slide_count: int | None = None
    output_path: str | None = None

