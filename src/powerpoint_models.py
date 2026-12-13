from typing import Any, Literal

from pydantic import BaseModel, Field


class PresentationMetadata(BaseModel):
    presentation_id: str
    original_filename: str
    source_path: str
    source_hash: str
    slide_count: int
    extracted_at: str
    extraction_warnings: list[str] = Field(default_factory=list)


class ShapeMetadata(BaseModel):
    shape_id: str
    shape_type: str
    name: str | None
    left: float
    top: float
    width: float
    height: float
    group_id: str | None
    text_resource_ids: list[str] = Field(default_factory=list)
    asset_ids: list[str] = Field(default_factory=list)
    hyperlinks: list[str] = Field(default_factory=list)
    has_animation: bool | None = None


class SlideMetadata(BaseModel):
    slide_id: str
    presentation_id: str
    slide_number: int
    title: str | None
    text_resource_ids: list[str] = Field(default_factory=list)
    speaker_notes: str | None
    hyperlinks: list[str] = Field(default_factory=list)
    shape_ids: list[str] = Field(default_factory=list)
    asset_ids: list[str] = Field(default_factory=list)
    rendered_preview_path: str | None = None
    transition_detected: bool | None = None
    extraction_warnings: list[str] = Field(default_factory=list)


class ExtractedAsset(BaseModel):
    asset_id: str
    presentation_id: str
    slide_id: str
    shape_id: str | None
    asset_type: Literal["image", "chart", "table", "equation", "composite", "other"]
    path: str | None
    original_filename: str | None
    file_hash: str | None
    width_px: int | None
    height_px: int | None
    crop: dict[str, float] | None = None
    is_duplicate: bool = False
    duplicate_of: str | None = None
    source_shape_ids: list[str] = Field(default_factory=list)


class TextResource(BaseModel):
    resource_id: str
    resource_type: Literal["text"] = "text"
    presentation_id: str
    slide_id: str
    shape_id: str | None
    original_text: str
    normalised_markdown: str
    hyperlinks: list[str] = Field(default_factory=list)


class VisualResource(BaseModel):
    resource_id: str
    resource_type: Literal["visual"] = "visual"
    presentation_id: str
    slide_id: str
    asset_ids: list[str]
    shape_ids: list[str]
    visual_kind: Literal["image", "composite_diagram", "chart", "table", "equation", "other"]
    title: str
    key_concepts: list[str]
    educational_purpose: str
    reuse_suitability: Literal["direct_reuse", "preserve_whole_slide", "requires_editing", "uncertain"]
    quality_notes: list[str] = Field(default_factory=list)
    uncertainties: list[str] = Field(default_factory=list)
    specification_references: list[str] = Field(default_factory=list)
    booklet_references: list[str] = Field(default_factory=list)


class WholeSlideResource(BaseModel):
    resource_id: str
    resource_type: Literal["whole_slide"] = "whole_slide"
    presentation_id: str
    slide_id: str
    title: str
    educational_purpose: str
    reuse_suitability: Literal["direct_reuse", "preserve_whole_slide", "requires_editing", "uncertain"]
    key_concepts: list[str]
    specification_references: list[str] = Field(default_factory=list)
    booklet_references: list[str] = Field(default_factory=list)
    quality_notes: list[str] = Field(default_factory=list)
    uncertainties: list[str] = Field(default_factory=list)


class PresentationExtraction(BaseModel):
    metadata: PresentationMetadata
    slides: list[SlideMetadata]
    shapes: list[ShapeMetadata]
    assets: list[ExtractedAsset]
    text_resources: list[TextResource]


class ResourceCatalogue(BaseModel):
    topic: str
    presentations: list[PresentationMetadata]
    slides: list[SlideMetadata]
    shapes: list[ShapeMetadata]
    assets: list[ExtractedAsset]
    text_resources: list[TextResource]
    visual_resources: list[VisualResource]
    whole_slide_resources: list[WholeSlideResource]
    warnings: list[str] = Field(default_factory=list)


class ResourceBatchAnalysis(BaseModel):
    text_resources: list[TextResource] = Field(default_factory=list)
    visual_resources: list[VisualResource] = Field(default_factory=list)
    whole_slide_resources: list[WholeSlideResource] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
