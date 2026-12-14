"""Local extraction and catalogue integration for booklet visuals."""

from __future__ import annotations

import hashlib
import html
import json
from pathlib import Path
from typing import Any

import pymupdf

from .models import BookletAnalysis, VisualAsset, VisualBoundingBox


DEFAULT_DPI = 250
DEFAULT_PADDING = 0.015


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _safe_name(value: str) -> str:
    return "".join(char if char.isalnum() or char in "-_." else "_" for char in value)


def _visuals(analysis: BookletAnalysis):
    printed_pages = {page.pdf_page_number: page.printed_page_number for page in analysis.pages}
    seen: set[str] = set()
    for section in analysis.sections:
        for element in section.elements:
            for visual in element.visual_assets:
                if visual.id in seen:
                    continue
                seen.add(visual.id)
                yield visual, element.id, [question.id for question in element.questions if visual.id in question.visual_ids], printed_pages.get(visual.pdf_page_number)


def _valid_box(box: VisualBoundingBox | None) -> bool:
    return bool(box and box.x0 < box.x1 and box.y0 < box.y1)


def _page_rect(page, box: VisualBoundingBox, padding: float):
    rect = page.rect
    dx, dy = rect.width * padding, rect.height * padding
    return pymupdf.Rect(
        max(rect.x0, rect.x0 + box.x0 * rect.width - dx),
        max(rect.y0, rect.y0 + box.y0 * rect.height - dy),
        min(rect.x1, rect.x0 + box.x1 * rect.width + dx),
        min(rect.y1, rect.y0 + box.y1 * rect.height + dy),
    )


def _write_unique(output_dir: Path, visual_id: str, data: bytes, extension: str, hashes: dict[str, Path]) -> Path:
    digest = _sha256(data)
    if digest in hashes:
        return hashes[digest]
    path = output_dir / f"{_safe_name(visual_id)}.{extension}"
    if path.exists() and _sha256(path.read_bytes()) != digest:
        path = output_dir / f"{_safe_name(visual_id)}-{digest[:8]}.{extension}"
    path.write_bytes(data)
    hashes[digest] = path
    return path


def _embedded_image(page, document):
    """Return the largest embedded image on a page, when one exists."""
    candidates = []
    for info in page.get_image_info(xrefs=True):
        xref = info.get("xref")
        if not xref:
            continue
        try:
            extracted = document.extract_image(xref)
        except (RuntimeError, ValueError):
            continue
        if extracted and extracted.get("image"):
            candidates.append((len(extracted["image"]), extracted))
    return max(candidates, default=None, key=lambda item: item[0])


def extract_visual_assets(
    source_pdf: Path,
    analysis: BookletAnalysis,
    output_dir: Path,
    *,
    dpi: int = DEFAULT_DPI,
    padding: float = DEFAULT_PADDING,
) -> dict[str, Any]:
    """Extract useful visuals and return deterministic extraction metadata.

    A failed individual visual is recorded on the visual and does not abort the
    booklet analysis. Relative paths keep the analysis directory portable.
    """
    assets_dir = output_dir / "assets"
    assets_dir.mkdir(parents=True, exist_ok=True)
    hashes: dict[str, Path] = {}
    warnings: list[str] = []
    extracted_count = 0
    with pymupdf.open(source_pdf) as document:
        for visual, element_id, question_ids, printed_page in _visuals(analysis):
            visual.printed_page_number = printed_page
            visual.extraction_warnings = []
            try:
                if not 1 <= visual.pdf_page_number <= len(document):
                    raise ValueError(f"PDF page {visual.pdf_page_number} does not exist")
                page = document[visual.pdf_page_number - 1]
                path: Path | None = None
                if _valid_box(visual.bounding_box):
                    clip = _page_rect(page, visual.bounding_box, padding)
                    pixmap = page.get_pixmap(matrix=pymupdf.Matrix(dpi / 72, dpi / 72), clip=clip, alpha=False)
                    path = _write_unique(assets_dir, visual.id, pixmap.tobytes("png"), "png", hashes)
                    visual.extraction_method = "page_region"
                else:
                    embedded = _embedded_image(page, document)
                    if embedded:
                        _, image = embedded
                        path = _write_unique(assets_dir, visual.id, image["image"], image.get("ext", "png"), hashes)
                        visual.extraction_method = "embedded_image"
                    else:
                        raise ValueError("no bounding box or complete embedded image was available")
                visual.asset_path = str(path.relative_to(output_dir)).replace("\\", "/")
                extracted_count += 1
            except Exception as exc:  # one bad crop must not lose the booklet analysis
                message = f"{visual.id}: {exc}"
                visual.extraction_method = "unavailable"
                visual.asset_path = None
                visual.extraction_warnings.append(message)
                warnings.append(message)

    preview_path = output_dir / "visual_preview.html"
    write_visual_preview(analysis, preview_path)
    return {
        "visual_count": sum(1 for _ in _visuals(analysis)),
        "extracted_count": extracted_count,
        "unavailable_count": len(warnings),
        "warnings": warnings,
        "dpi": dpi,
        "padding": padding,
        "preview_path": str(preview_path),
    }


def write_visual_preview(analysis: BookletAnalysis, path: Path) -> None:
    rows = []
    for visual, element_id, question_ids, printed_page in _visuals(analysis):
        asset = visual.asset_path or ""
        image = f'<img src="{html.escape(asset)}" alt="{html.escape(visual.description)}">' if asset else "<p>Unavailable</p>"
        refs = ", ".join(question_ids) or element_id
        rows.append(
            f"<article>{image}<h3>{html.escape(visual.id)} — {html.escape(visual.description)}</h3>"
            f"<p>Printed page: {html.escape(str(printed_page or 'unknown'))}; source: {html.escape(refs)}</p>"
            f"<p>Type: {html.escape(visual.visual_type)}; method: {html.escape(visual.extraction_method or 'not extracted')}</p></article>"
        )
    path.write_text(
        "<!doctype html><meta charset='utf-8'><title>Booklet visual preview</title>"
        "<style>body{font-family:Arial;display:grid;grid-template-columns:repeat(auto-fit,minmax(280px,1fr));gap:16px}article{border:1px solid #ccc;padding:10px}img{max-width:100%;max-height:260px;object-fit:contain}</style>"
        + "".join(rows), encoding="utf-8"
    )


def booklet_catalogue_rows(analysis: dict[str, Any], booklet_id: str, analysis_dir: Path) -> tuple[list[dict], list[dict], list[dict], list[dict]]:
    """Convert nested booklet visuals into the existing catalogue shape."""
    assets, visuals, slides, presentations = [], [], [], []
    seen: set[str] = set()
    for section in analysis.get("sections", []):
        for element in section.get("elements", []):
            for visual in element.get("visual_assets", []):
                local_id = visual.get("id")
                if not local_id or local_id in seen:
                    continue
                seen.add(local_id)
                resource_id = f"{booklet_id}:{local_id}"
                slide_id = f"{booklet_id}:page-{visual.get('pdf_page_number', 0):03d}"
                relative = visual.get("asset_path")
                asset_path = (analysis_dir / relative).resolve() if relative else None
                asset_id = f"{resource_id}:asset"
                if asset_path and asset_path.is_file():
                    assets.append({
                        "asset_id": asset_id, "presentation_id": booklet_id, "slide_id": slide_id,
                        "shape_id": None, "asset_type": "image", "path": str(asset_path),
                        "original_filename": asset_path.name, "file_hash": _sha256(asset_path.read_bytes()),
                        "width_px": None, "height_px": None, "crop": None,
                        "is_duplicate": False, "duplicate_of": None, "source_shape_ids": [],
                    })
                refs = [f"{booklet_id}:{element.get('id')}" ] + [
                    f"{booklet_id}:{question.get('id')}" for question in element.get("questions", []) if local_id in question.get("visual_ids", [])
                ]
                visuals.append({
                    "resource_id": resource_id, "presentation_id": booklet_id, "slide_id": slide_id,
                    "asset_ids": [asset_id] if asset_path and asset_path.is_file() else [], "shape_ids": [],
                    "visual_kind": "table" if visual.get("visual_type") == "table" else "image",
                    "title": visual.get("figure_label") or visual.get("description", local_id),
                    "description": visual.get("description", ""), "visible_labels": visual.get("visible_labels", []),
                    "key_concepts": [], "educational_purpose": visual.get("educational_purpose", ""),
                    "reuse_suitability": "direct_reuse" if asset_path and asset_path.is_file() else "uncertain",
                    "quality_notes": visual.get("extraction_warnings", []), "uncertainties": [],
                    "specification_references": [], "booklet_references": list(dict.fromkeys(refs)),
                })
    for slide_id in {row["slide_id"] for row in visuals}:
        page = slide_id.rsplit("-", 1)[-1]
        slides.append({"slide_id": slide_id, "presentation_id": booklet_id, "slide_number": int(page), "title": None, "text_resource_ids": [], "speaker_notes": None, "hyperlinks": [], "shape_ids": [], "asset_ids": [], "rendered_preview_path": None, "transition_detected": None, "extraction_warnings": []})
    if visuals:
        presentations.append({"presentation_id": booklet_id, "original_filename": f"{booklet_id}.pdf", "source_path": "", "source_hash": "", "slide_count": len(slides), "extracted_at": "booklet-analysis", "extraction_warnings": []})
    return assets, visuals, slides, presentations


def merge_booklet_visuals(catalogue: dict[str, Any], analyses: dict[str, tuple[dict[str, Any], Path]]) -> dict[str, Any]:
    merged = json.loads(json.dumps(catalogue))
    for booklet_id, (analysis, directory) in analyses.items():
        assets, visuals, slides, presentations = booklet_catalogue_rows(analysis, booklet_id, directory)
        merged.setdefault("assets", []).extend(assets)
        merged.setdefault("visual_resources", []).extend(visuals)
        merged.setdefault("slides", []).extend(slides)
        merged.setdefault("presentations", []).extend(presentations)
    return merged
