from typing import Literal

from pydantic import BaseModel, Field


class SpecificationLink(BaseModel):
    reference: str
    relationship: Literal[
        "primary",
        "supporting",
        "recap",
        "extension"
    ]


class SourceReference(BaseModel):
    pdf_page_number: int
    role: Literal[
        "content",
        "question",
        "answer",
        "mark_scheme",
        "visual"
    ]


class MarkScheme(BaseModel):
    total_marks: int | None
    marking_points: list[str]
    accepted_alternatives: list[str]
    examiner_guidance: list[str]
    pdf_page_numbers: list[int]


class VisualBoundingBox(BaseModel):
    """Normalised page coordinates with a top-left origin."""

    x0: float = Field(ge=0, le=1)
    y0: float = Field(ge=0, le=1)
    x1: float = Field(ge=0, le=1)
    y1: float = Field(ge=0, le=1)


class VisualAsset(BaseModel):
    id: str
    pdf_page_number: int
    figure_label: str | None
    visual_type: Literal[
        "diagram",
        "photograph",
        "graph",
        "chart",
        "table",
        "illustration",
        "other"
    ]
    description: str
    visible_labels: list[str]
    educational_purpose: str
    essential_to_question: bool
    suitable_for_slide: bool
    can_be_recreated: bool
    printed_page_number: str | None = None
    bounding_box: VisualBoundingBox | None = None
    asset_path: str | None = None
    extraction_method: Literal[
        "embedded_image",
        "page_region",
        "unavailable",
    ] | None = None
    extraction_warnings: list[str] = Field(default_factory=list)


class BookletQuestion(BaseModel):
    id: str
    question_number: str
    pdf_page_numbers: list[int]
    question_markdown: str
    answer_markdown: str | None
    marks: int | None
    difficulty: Literal[
        "foundation",
        "standard",
        "challenge",
        "unknown"
    ]
    cognitive_skills: list[str]
    answer_source: Literal[
        "provided_in_booklet",
        "ai_derived",
        "unknown"
    ]
    visual_ids: list[str]
    source_references: list[SourceReference]
    original_answer_markdown: str | None
    model_answer_markdown: str | None
    mark_scheme: MarkScheme | None


class SpecificationCoverage(BaseModel):
    reference: str
    specification_text: str
    coverage: Literal["full", "partial", "not_covered"]
    element_ids: list[str]
    notes: str | None


class BookletElement(BaseModel):
    id: str

    element_type: Literal[
        "explanation",
        "definition",
        "equation",
        "diagram",
        "image",
        "graph",
        "table",
        "gap_fill",
        "worked_example",
        "practice_question",
        "exam_question",
        "practical",
        "activity",
        "summary",
        "other"
    ]

    title: str
    pdf_page_numbers: list[int]

    description: str

    content_markdown: str = Field(
        description=(
            "Faithful representation of the original content "
            "using Markdown and LaTeX where appropriate."
        )
    )

    answer_markdown: str | None

    answer_source: Literal[
        "provided_in_booklet",
        "ai_derived",
        "not_applicable",
        "unknown"
    ]

    student_task: str | None

    key_concepts: list[str]
    key_vocabulary: list[str]

    specification_links: list[SpecificationLink]
    source_references: list[SourceReference]
    questions: list[BookletQuestion]
    visual_assets: list[VisualAsset]

    uncertainties: list[str]


class BookletSection(BaseModel):
    id: str
    title: str

    pdf_page_numbers: list[int]

    summary: str
    learning_objectives: list[str]
    prerequisite_knowledge: list[str]
    key_concepts: list[str]
    potential_misconceptions: list[str]

    elements: list[BookletElement]


class BookletPage(BaseModel):
    pdf_page_number: int
    printed_page_number: str | None
    summary: str
    element_ids: list[str]
    visual_asset_ids: list[str]
    uncertainties: list[str]


class BookletAnalysis(BaseModel):
    title: str
    subject: str
    topic: str

    booklet_year: str | None
    target_year_group: str | None
    qualification: str | None
    exam_board: str | None
    specification: str | None

    overview: str

    prerequisite_knowledge: list[str]
    learning_objectives: list[str]
    key_concepts: list[str]

    sections: list[BookletSection]
    pages: list[BookletPage]
    specification_coverage: list[SpecificationCoverage]

    analysis_warnings: list[str]


class SpecificationPoint(BaseModel):
    reference: str
    topic: str
    subtopic: str
    content: str
    physics_only: bool
    practical: bool
    related_equations: list[str]


class SpecificationAnalysis(BaseModel):
    title: str
    subject: str
    exam_board: str | None
    specification: str | None
    overview: str
    points: list[SpecificationPoint]
