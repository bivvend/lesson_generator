import hashlib
import json
import time
from pathlib import Path
from typing import Any

from openai import OpenAI
from openai.lib._parsing import type_to_response_format_param
from pydantic import ValidationError

from .config import MODEL, RESPONSE_POLL_INTERVAL_SECONDS
from .powerpoint_extractors import PowerPointExtractor
from .powerpoint_models import (
    PresentationExtraction,
    ResourceBatchAnalysis,
    ResourceCatalogue,
)
from .powerpoint_prompts import POWERPOINT_RESOURCE_PROMPT


class PowerPointAgent:
    def __init__(self, output_dir: Path):
        self.output_dir = Path(output_dir).resolve()
        self.extractor = PowerPointExtractor(self.output_dir)
        self.client: OpenAI | None = None

    def api_client(self) -> OpenAI:
        if self.client is None:
            self.client = OpenAI()
        return self.client

    @staticmethod
    def file_hash(path: Path) -> str:
        return hashlib.sha256(path.read_bytes()).hexdigest()

    @staticmethod
    def load_json(path: Path) -> dict[str, Any]:
        return json.loads(Path(path).read_text(encoding="utf-8"))

    def extract_presentations(self, input_dir: Path) -> list[PresentationExtraction]:
        input_dir = Path(input_dir).resolve()
        paths = sorted(
            path for path in input_dir.rglob("*")
            if path.is_file() and path.suffix.lower() in {".pptx", ".pptm"}
        )
        if not paths:
            raise FileNotFoundError(f"No PowerPoint files found in {input_dir}")

        extractions: list[PresentationExtraction] = []
        for path in paths:
            source_hash = self.file_hash(path)
            presentation_id = self.extractor.presentation_id(path, source_hash)
            cache_path = (
                self.output_dir / "extractions" / presentation_id / "extraction.json"
            )
            if cache_path.is_file():
                cached = PresentationExtraction.model_validate_json(
                    cache_path.read_text(encoding="utf-8")
                )
                if cached.metadata.source_hash == source_hash:
                    print(f"Reusing extraction: {path.name}")
                    extraction = cached
                    extractions.append(extraction)
                    if not all(
                        slide.rendered_preview_path
                        and Path(slide.rendered_preview_path).is_file()
                        for slide in extraction.slides
                    ):
                        self.extractor.render_slides(path, extraction)
                    continue
            print(f"Extracting: {path.name}")
            extraction = self.extractor.extract(path)
            rendered = self.extractor.render_slides(path, extraction)
            if rendered:
                print(f"Rendered {len(rendered)} slide previews.")
            else:
                print("Slide rendering unavailable; extraction retained.")
            extractions.append(extraction)
        return extractions

    @staticmethod
    def _booklet_references(paths: list[Path]) -> set[str]:
        references: set[str] = set()
        for path in paths:
            data = json.loads(Path(path).read_text(encoding="utf-8"))
            booklet_id = Path(path).parent.name
            for section in data.get("sections", []):
                for element in section.get("elements", []):
                    element_id = element.get("id")
                    if element_id:
                        references.add(f"{booklet_id}:{element_id}")
                    for question in element.get("questions", []):
                        question_id = question.get("id")
                        if element_id and question_id:
                            # Question IDs are already globally meaningful
                            # within the booklet (for example S002-E004-Q008).
                            references.add(f"{booklet_id}:{question_id}")
        return references

    @staticmethod
    def _specification_references(path: Path | None) -> set[str]:
        if not path or not Path(path).is_file():
            return set()
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        return {
            point.get("reference")
            for point in data.get("points", [])
            if point.get("reference")
        }

    @staticmethod
    def _booklet_context(paths: list[Path]) -> list[dict[str, Any]]:
        context: list[dict[str, Any]] = []
        for path in paths:
            data = json.loads(Path(path).read_text(encoding="utf-8"))
            context.append({
                "booklet_id": Path(path).parent.name,
                "title": data.get("title"),
                "topic": data.get("topic"),
                "key_concepts": data.get("key_concepts", []),
                "learning_objectives": data.get("learning_objectives", []),
                "sections": [
                    {
                        "id": section.get("id"),
                        "title": section.get("title"),
                        "summary": section.get("summary"),
                        "elements": [
                            {
                                "id": element.get("id"),
                                "title": element.get("title"),
                                "description": element.get("description"),
                                "key_concepts": element.get("key_concepts", []),
                                "questions": [
                                    {
                                        "id": question.get("id"),
                                        "question_number": question.get("question_number"),
                                        "question_markdown": question.get("question_markdown"),
                                    }
                                    for question in element.get("questions", [])
                                ],
                            }
                            for element in section.get("elements", [])
                        ],
                    }
                    for section in data.get("sections", [])
                ],
            })
        return context

    @staticmethod
    def _specification_context(path: Path | None) -> dict[str, Any] | None:
        if not path or not Path(path).is_file():
            return None
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        return {
            "title": data.get("title"),
            "exam_board": data.get("exam_board"),
            "specification": data.get("specification"),
            "overview": data.get("overview"),
            "points": data.get("points", []),
        }

    def build_catalogue(
        self,
        extractions: list[PresentationExtraction],
        batches: list[ResourceBatchAnalysis],
        topic: str,
        warnings: list[str],
    ) -> ResourceCatalogue:
        presentations = [extraction.metadata for extraction in extractions]
        slides = [slide for extraction in extractions for slide in extraction.slides]
        shapes = [shape for extraction in extractions for shape in extraction.shapes]
        assets = [asset for extraction in extractions for asset in extraction.assets]
        extracted_text_resources = [
            text for extraction in extractions for text in extraction.text_resources
        ]
        text_resources = extracted_text_resources + [
            text for batch in batches for text in batch.text_resources
        ]
        return ResourceCatalogue(
            topic=topic,
            presentations=presentations,
            slides=slides,
            shapes=shapes,
            assets=assets,
            text_resources=text_resources,
            visual_resources=[
                resource for batch in batches for resource in batch.visual_resources
            ],
            whole_slide_resources=[
                resource for batch in batches for resource in batch.whole_slide_resources
            ],
            warnings=warnings + [
                warning for batch in batches for warning in batch.warnings
            ],
        )

    @staticmethod
    def validate_catalogue(
        catalogue: ResourceCatalogue,
        booklet_refs: set[str],
        specification_refs: set[str],
    ) -> list[str]:
        warnings: list[str] = []
        presentation_ids = {item.presentation_id for item in catalogue.presentations}
        slide_ids = {item.slide_id for item in catalogue.slides}
        shape_ids = {shape.shape_id for shape in catalogue.shapes}
        asset_ids = {asset.asset_id for asset in catalogue.assets}
        slide_presentation = {
            slide.slide_id: slide.presentation_id for slide in catalogue.slides
        }
        for asset in catalogue.assets:
            if asset.path and not Path(asset.path).is_file():
                warnings.append(f"Missing asset file: {asset.path}")
        resource_ids: set[str] = set()
        for resource in catalogue.visual_resources + catalogue.whole_slide_resources:
            if resource.resource_id in resource_ids:
                warnings.append(f"Duplicate resource ID: {resource.resource_id}")
            resource_ids.add(resource.resource_id)
            if resource.presentation_id not in presentation_ids:
                warnings.append(
                    f"Unknown presentation reference: {resource.presentation_id}"
                )
            if resource.slide_id not in slide_ids:
                warnings.append(f"Unknown slide reference: {resource.slide_id}")
            elif slide_presentation[resource.slide_id] != resource.presentation_id:
                warnings.append(
                    f"Slide {resource.slide_id} belongs to a different presentation"
                )
            for asset_id in getattr(resource, "asset_ids", []):
                if asset_id not in asset_ids:
                    warnings.append(f"Unknown asset reference: {asset_id}")
            for shape_id in getattr(resource, "shape_ids", []):
                if shape_id not in shape_ids:
                    warnings.append(f"Unknown shape reference: {shape_id}")
            for reference in resource.booklet_references:
                if reference not in booklet_refs:
                    warnings.append(f"Unknown booklet reference: {reference}")
            for reference in resource.specification_references:
                if specification_refs and reference not in specification_refs:
                    warnings.append(f"Unknown specification reference: {reference}")
        return warnings

    def _upload_preview(self, path: Path) -> str | None:
        if not path.is_file():
            return None
        with path.open("rb") as file:
            uploaded = self.api_client().files.create(file=file, purpose="user_data")
        return uploaded.id

    def analyse_batches(
        self,
        extractions: list[PresentationExtraction],
        booklet_paths: list[Path],
        specification_path: Path | None,
        batch_size: int,
    ) -> tuple[list[ResourceBatchAnalysis], list[str], dict[str, Any]]:
        batches: list[ResourceBatchAnalysis] = []
        warnings: list[str] = []
        metadata: dict[str, Any] = {"batches": []}
        response_format = type_to_response_format_param(ResourceBatchAnalysis)["json_schema"]
        for extraction in extractions:
            slides = extraction.slides
            for batch_number, start in enumerate(range(0, len(slides), batch_size), start=1):
                batch_slides = slides[start:start + batch_size]
                batch_payload = {
                    "presentation": extraction.metadata.model_dump(),
                    "slides": [slide.model_dump() for slide in batch_slides],
                    "shapes": [
                        shape.model_dump()
                        for shape in extraction.shapes
                        if shape.shape_id in {
                            shape_id
                            for slide in batch_slides
                            for shape_id in slide.shape_ids
                        }
                    ],
                    "text_resources": [
                        text.model_dump()
                        for text in extraction.text_resources
                        if text.slide_id in {slide.slide_id for slide in batch_slides}
                    ],
                    "assets": [
                        asset.model_dump()
                        for asset in extraction.assets
                        if asset.slide_id in {slide.slide_id for slide in batch_slides}
                    ],
                    "booklet_reference_ids": sorted(
                        self._booklet_references(booklet_paths)
                    ),
                    "booklet_context": self._booklet_context(booklet_paths),
                    "specification_reference_ids": sorted(
                        self._specification_references(specification_path)
                    ),
                    "specification_context": self._specification_context(
                        specification_path
                    ),
                }
                batch_hash = hashlib.sha256(
                    json.dumps(batch_payload, sort_keys=True, default=str).encode()
                ).hexdigest()
                batch_dir = (
                    self.output_dir / "batches" /
                    extraction.metadata.presentation_id /
                    f"batch_{batch_number:03d}"
                )
                batch_dir.mkdir(parents=True, exist_ok=True)
                result_path = batch_dir / "analysis.json"
                batch_meta_path = batch_dir / "metadata.json"
                if result_path.is_file() and batch_meta_path.is_file():
                    old_meta = json.loads(batch_meta_path.read_text(encoding="utf-8"))
                    if old_meta.get("input_hash") == batch_hash:
                        print(f"Reusing AI batch: {extraction.metadata.presentation_id}/{batch_number}")
                        batches.append(ResourceBatchAnalysis.model_validate_json(
                            result_path.read_text(encoding="utf-8")
                        ))
                        metadata["batches"].append(old_meta)
                        continue
                content: list[dict[str, Any]] = [{
                    "type": "input_text",
                    "text": json.dumps(batch_payload, indent=2, default=str),
                }]
                for slide in batch_slides:
                    if slide.rendered_preview_path:
                        file_id = self._upload_preview(Path(slide.rendered_preview_path))
                        if file_id:
                            content.append({"type": "input_image", "file_id": file_id})
                started_at = time.perf_counter()
                try:
                    response = self.api_client().responses.create(
                        model=MODEL,
                        instructions=POWERPOINT_RESOURCE_PROMPT,
                        input=[{"role": "user", "content": content}],
                        text={
                            "format": {
                                "type": "json_schema",
                                "strict": True,
                                "name": response_format["name"],
                                "schema": response_format["schema"],
                            }
                        },
                        max_output_tokens=16000,
                        background=True,
                        store=True,
                        timeout=60,
                    )
                    last_status = response.status
                    while response.status in {"queued", "in_progress"}:
                        print(
                            f"Polling PowerPoint batch {extraction.metadata.presentation_id}/"
                            f"{batch_number}: status={response.status}"
                        )
                        time.sleep(RESPONSE_POLL_INTERVAL_SECONDS)
                        response = self.api_client().responses.retrieve(response.id, timeout=60)
                        if response.status != last_status:
                            print(f"Batch status changed: {last_status} -> {response.status}")
                            last_status = response.status
                    if response.status != "completed":
                        raise RuntimeError(str(response.incomplete_details))
                    batch = ResourceBatchAnalysis.model_validate_json(response.output_text)
                    result_path.write_text(batch.model_dump_json(indent=2), encoding="utf-8")
                    batch_meta = {
                        "input_hash": batch_hash,
                        "response_id": response.id,
                        "model": MODEL,
                        "elapsed_seconds": round(time.perf_counter() - started_at, 2),
                        "usage": response.usage.model_dump(mode="json") if response.usage else None,
                    }
                    batch_meta_path.write_text(json.dumps(batch_meta, indent=2), encoding="utf-8")
                    batches.append(batch)
                    metadata["batches"].append(batch_meta)
                except Exception as exc:
                    message = f"Failed PowerPoint batch {extraction.metadata.presentation_id}/{batch_number}: {exc}"
                    warnings.append(message)
                    (batch_dir / "failure.json").write_text(
                        json.dumps({"input_hash": batch_hash, "error": str(exc)}, indent=2),
                        encoding="utf-8",
                    )
        return batches, warnings, metadata
