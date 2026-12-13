import hashlib
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .powerpoint_models import (
    ExtractedAsset,
    PresentationExtraction,
    PresentationMetadata,
    ShapeMetadata,
    SlideMetadata,
    TextResource,
)


URL_PATTERN = re.compile(r"https?://[^\s)]+", re.IGNORECASE)


class PowerPointExtractor:
    """Extract PowerPoint structure and assets without modifying the source."""

    def __init__(self, output_dir: Path):
        try:
            from pptx import Presentation
        except ImportError as exc:
            raise RuntimeError(
                "PowerPoint extraction requires python-pptx. "
                "Install dependencies with: pip install -r requirements.txt"
            ) from exc

        self.Presentation = Presentation
        self.output_dir = Path(output_dir).resolve()

    @staticmethod
    def file_hash(path: Path) -> str:
        return hashlib.sha256(path.read_bytes()).hexdigest()

    @staticmethod
    def presentation_id(path: Path, source_hash: str) -> str:
        identity = f"{path.name.lower()}:{source_hash}"
        return f"ppt-{hashlib.sha256(identity.encode()).hexdigest()[:12]}"

    @staticmethod
    def emu_to_inches(value: int | None) -> float:
        return round((value or 0) / 914400, 4)

    @staticmethod
    def shape_type(shape: Any) -> str:
        value = getattr(shape, "shape_type", None)
        return str(getattr(value, "name", value)).lower()

    @staticmethod
    def shape_text(shape: Any) -> str:
        if not getattr(shape, "has_text_frame", False):
            return ""
        return "\n".join(
            paragraph.text for paragraph in shape.text_frame.paragraphs
        ).strip()

    @staticmethod
    def hyperlinks(shape: Any, text: str) -> list[str]:
        links = URL_PATTERN.findall(text)
        if getattr(shape, "has_text_frame", False):
            for paragraph in shape.text_frame.paragraphs:
                for run in paragraph.runs:
                    try:
                        address = getattr(
                            getattr(run, "click_action", None),
                            "hyperlink",
                            None,
                        )
                        address = getattr(address, "address", None)
                    except (AttributeError, TypeError):
                        address = None
                    if address:
                        links.append(address)
        return list(dict.fromkeys(links))

    @staticmethod
    def notes(slide: Any) -> str | None:
        try:
            notes_slide = slide.notes_slide
            frame = notes_slide.notes_text_frame
            text = frame.text.strip()
            return text or None
        except Exception:
            return None

    def _save_image(
        self,
        shape: Any,
        presentation_id: str,
        slide_id: str,
        shape_id: str,
        asset_number: int,
        hash_index: dict[str, str],
    ) -> ExtractedAsset:
        image = shape.image
        blob = image.blob
        image_hash = hashlib.sha256(blob).hexdigest()
        asset_id = f"{presentation_id}-{slide_id}-A{asset_number:03d}"
        asset_dir = self.output_dir / "assets" / presentation_id
        asset_dir.mkdir(parents=True, exist_ok=True)
        extension = image.ext or "bin"
        path = asset_dir / f"{asset_id}.{extension}"
        path.write_bytes(blob)
        duplicate_of = hash_index.get(image_hash)
        hash_index.setdefault(image_hash, asset_id)
        crop = {
            "left": float(getattr(shape, "crop_left", 0)),
            "top": float(getattr(shape, "crop_top", 0)),
            "right": float(getattr(shape, "crop_right", 0)),
            "bottom": float(getattr(shape, "crop_bottom", 0)),
        }
        has_crop = any(crop.values())
        return ExtractedAsset(
            asset_id=asset_id,
            presentation_id=presentation_id,
            slide_id=slide_id,
            shape_id=shape_id,
            asset_type="image",
            path=str(path),
            original_filename=getattr(image, "filename", None),
            file_hash=image_hash,
            width_px=image.size[0],
            height_px=image.size[1],
            crop=crop if has_crop else None,
            is_duplicate=duplicate_of is not None,
            duplicate_of=duplicate_of,
            source_shape_ids=[shape_id],
        )

    def _walk_shapes(self, shapes: Any, group_id: str | None = None):
        for shape in shapes:
            shape_id = str(shape.shape_id)
            yield shape, shape_id, group_id
            if getattr(shape, "shape_type", None) == 6:  # MSO_SHAPE_TYPE.GROUP
                yield from self._walk_shapes(shape.shapes, shape_id)

    def extract(self, path: Path) -> PresentationExtraction:
        path = Path(path).resolve()
        if not path.is_file():
            raise FileNotFoundError(path)
        if path.suffix.lower() not in {".pptx", ".pptm"}:
            raise ValueError("Expected a .pptx or .pptm presentation")

        source_hash = self.file_hash(path)
        presentation_id = self.presentation_id(path, source_hash)
        presentation = self.Presentation(str(path))
        warnings: list[str] = []
        warnings.append(
            "Animations and transitions are not fully exposed by python-pptx; "
            "PowerPoint COM metadata inspection is not currently implemented."
        )
        slides: list[SlideMetadata] = []
        shapes: list[ShapeMetadata] = []
        assets: list[ExtractedAsset] = []
        text_resources: list[TextResource] = []
        hash_index: dict[str, str] = {}
        asset_number = 0
        text_number = 0

        for slide_number, slide in enumerate(presentation.slides, start=1):
            slide_id = f"{presentation_id}-S{slide_number:03d}"
            slide_text_ids: list[str] = []
            slide_asset_ids: list[str] = []
            slide_shape_ids: list[str] = []
            slide_links: list[str] = []
            slide_warnings: list[str] = []
            title = None
            for shape, shape_id, group_id in self._walk_shapes(slide.shapes):
                slide_shape_ids.append(shape_id)
                shape_type = self.shape_type(shape)
                text = self.shape_text(shape)
                links = self.hyperlinks(shape, text)
                slide_links.extend(links)
                shape_text_ids: list[str] = []
                shape_asset_ids: list[str] = []
                if text:
                    text_number += 1
                    resource_id = f"{presentation_id}-{slide_id}-T{text_number:03d}"
                    text_resources.append(
                        TextResource(
                            resource_id=resource_id,
                            presentation_id=presentation_id,
                            slide_id=slide_id,
                            shape_id=shape_id,
                            original_text=text,
                            normalised_markdown=text,
                            hyperlinks=links,
                        )
                    )
                    slide_text_ids.append(resource_id)
                    shape_text_ids.append(resource_id)
                    if title is None and getattr(shape, "is_placeholder", False):
                        title = text.splitlines()[0][:200]
                if shape_type in {"picture", "linked_picture"}:
                    try:
                        asset_number += 1
                        asset = self._save_image(
                            shape, presentation_id, slide_id, shape_id,
                            asset_number, hash_index,
                        )
                        assets.append(asset)
                        slide_asset_ids.append(asset.asset_id)
                        shape_asset_ids.append(asset.asset_id)
                    except Exception as exc:
                        slide_warnings.append(
                            f"Could not extract image from shape {shape_id}: {exc}"
                        )
                if shape_type == "group":
                    asset_number += 1
                    composite = ExtractedAsset(
                        asset_id=f"{presentation_id}-{slide_id}-A{asset_number:03d}",
                        presentation_id=presentation_id,
                        slide_id=slide_id,
                        shape_id=shape_id,
                        asset_type="composite",
                        path=None,
                        original_filename=None,
                        file_hash=None,
                        width_px=None,
                        height_px=None,
                        source_shape_ids=[shape_id],
                    )
                    assets.append(composite)
                    slide_asset_ids.append(composite.asset_id)
                    shape_asset_ids.append(composite.asset_id)
                if "chart" in shape_type or "table" in shape_type:
                    asset_number += 1
                    asset_type = "chart" if "chart" in shape_type else "table"
                    assets.append(
                        ExtractedAsset(
                            asset_id=f"{presentation_id}-{slide_id}-A{asset_number:03d}",
                            presentation_id=presentation_id,
                            slide_id=slide_id,
                            shape_id=shape_id,
                            asset_type=asset_type,
                            path=None,
                            original_filename=None,
                            file_hash=None,
                            width_px=None,
                            height_px=None,
                            source_shape_ids=[shape_id],
                        )
                    )
                    slide_asset_ids.append(assets[-1].asset_id)
                    shape_asset_ids.append(assets[-1].asset_id)
                shapes.append(
                    ShapeMetadata(
                        shape_id=shape_id,
                        shape_type=shape_type,
                        name=getattr(shape, "name", None),
                        left=self.emu_to_inches(getattr(shape, "left", None)),
                        top=self.emu_to_inches(getattr(shape, "top", None)),
                        width=self.emu_to_inches(getattr(shape, "width", None)),
                        height=self.emu_to_inches(getattr(shape, "height", None)),
                        group_id=group_id,
                        text_resource_ids=shape_text_ids,
                        asset_ids=shape_asset_ids,
                        hyperlinks=links,
                    )
                )
            slides.append(
                SlideMetadata(
                    slide_id=slide_id,
                    presentation_id=presentation_id,
                    slide_number=slide_number,
                    title=title,
                    text_resource_ids=slide_text_ids,
                    speaker_notes=self.notes(slide),
                    hyperlinks=list(dict.fromkeys(slide_links)),
                    shape_ids=slide_shape_ids,
                    asset_ids=slide_asset_ids,
                    extraction_warnings=slide_warnings,
                )
            )

        metadata = PresentationMetadata(
            presentation_id=presentation_id,
            original_filename=path.name,
            source_path=str(path),
            source_hash=source_hash,
            slide_count=len(slides),
            extracted_at=datetime.now(timezone.utc).isoformat(),
            extraction_warnings=warnings,
        )
        result = PresentationExtraction(
            metadata=metadata,
            slides=slides,
            shapes=shapes,
            assets=assets,
            text_resources=text_resources,
        )
        extraction_path = self.output_dir / "extractions" / presentation_id
        extraction_path.mkdir(parents=True, exist_ok=True)
        (extraction_path / "extraction.json").write_text(
            result.model_dump_json(indent=2), encoding="utf-8"
        )
        return result

    def render_slides(self, path: Path, extraction: PresentationExtraction) -> list[str]:
        """Render complete slides with PowerPoint COM when available."""
        try:
            import win32com.client  # type: ignore
        except ImportError:
            warning = "PowerPoint COM rendering unavailable; install pywin32 on Windows with PowerPoint."
            extraction.metadata.extraction_warnings.append(warning)
            return []

        render_dir = self.output_dir / "rendered" / extraction.metadata.presentation_id
        render_dir.mkdir(parents=True, exist_ok=True)
        powerpoint = None
        presentation = None
        paths: list[str] = []
        try:
            powerpoint = win32com.client.DispatchEx("PowerPoint.Application")
            presentation = powerpoint.Presentations.Open(
                str(Path(path).resolve()), WithWindow=False, ReadOnly=True
            )
            for slide in extraction.slides:
                output = render_dir / f"slide_{slide.slide_number:03d}.png"
                presentation.Slides(slide.slide_number).Export(str(output), "PNG")
                slide.rendered_preview_path = str(output)
                paths.append(str(output))
        except Exception as exc:
            extraction.metadata.extraction_warnings.append(
                f"PowerPoint rendering failed: {exc}"
            )
        finally:
            if presentation is not None:
                presentation.Close()
            if powerpoint is not None:
                powerpoint.Quit()
        extraction_path = self.output_dir / "extractions" / extraction.metadata.presentation_id
        (extraction_path / "extraction.json").write_text(
            extraction.model_dump_json(indent=2), encoding="utf-8"
        )
        return paths
