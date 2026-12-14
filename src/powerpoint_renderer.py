import json
from io import BytesIO
from pathlib import Path

from .booklet_display import INTERNAL, PAGE_CITATION, PLACEHOLDER, SHORT_QUESTION, render_booklet_text
from .lesson_visuals import visual_inventory
from .powerpoint_generation_models import GenerationValidation, LessonSlidePlan, SlideSpec
from .powerpoint_models import ResourceCatalogue
from .slide_markdown import parse_markdown


class PowerPointRenderer:
    def __init__(self, visual_config_path: Path):
        self.visual_config = json.loads(Path(visual_config_path).read_text(encoding="utf-8"))
        try:
            from pptx import Presentation
        except ImportError as exc:
            raise RuntimeError("PowerPoint rendering requires python-pptx.") from exc
        self.Presentation = Presentation

    @staticmethod
    def _booklet_footer(spec: SlideSpec, references: dict) -> str:
        if spec.slide_type not in {"booklet_activity", "gap_fill", "question", "homework", "practical_instructions"}:
            return ""
        content = spec.title + "\n" + spec.content_markdown
        if any(pattern.search(content) for pattern in (PAGE_CITATION, PLACEHOLDER, INTERNAL, SHORT_QUESTION)):
            return ""
        labels = {references[ref]["display_reference"] for ref in spec.booklet_references if ref in references}
        return labels.pop() if len(labels) == 1 else ""

    @staticmethod
    def _add_image(slide, asset: dict, left: float, top: float, width: float, height: float) -> tuple[float, float]:
        from PIL import Image
        from pptx.util import Inches
        picture = asset["path"]
        with Image.open(picture) as image:
            if region := asset["region"]:
                crop = image.crop(tuple(round(value * dimension) for value, dimension in zip(region, image.size * 2)))
                picture = BytesIO()
                crop.save(picture, format="PNG")
                picture.seek(0)
                image = crop
            scale = min(width / image.width, height / image.height)
            w, h = image.width * scale, image.height * scale
        slide.shapes.add_picture(
            picture, Inches(left + (width - w) / 2), Inches(top + (height - h) / 2),
            width=Inches(w), height=Inches(h),
        )
        return w, h

    def render(
        self, plan: LessonSlidePlan, catalogue: ResourceCatalogue, output_path: Path,
        *, booklet_references: dict | None = None, visual_regions: dict | None = None,
    ) -> GenerationValidation:
        from pptx.dml.color import RGBColor
        from pptx.util import Inches
        from .slide_body_renderer import Row, Run, SlideBodyRenderer

        config = self.visual_config
        presentation = self.Presentation()
        slide_width, slide_height = config["slide_width_inches"], config["slide_height_inches"]
        presentation.slide_width, presentation.slide_height = Inches(slide_width), Inches(slide_height)
        output_path = Path(output_path).resolve()
        output_path.parent.mkdir(parents=True, exist_ok=True)
        validation = GenerationValidation(slide_count=len(plan.slides), output_path=str(output_path))
        references = booklet_references or {}
        margin, gap = config["margin_inches"], config["gap_inches"]
        body_width = slide_width - 2 * margin
        inventory = visual_inventory(catalogue.model_dump(), visual_regions)
        rendered = {}
        failed = []
        for spec in plan.slides:
            slide = presentation.slides.add_slide(presentation.slide_layouts[6])
            slide.background.fill.solid()
            slide.background.fill.fore_color.rgb = RGBColor.from_string(config["background_colour"])
            content, issues = render_booklet_text(spec.content_markdown, spec.booklet_references, references)
            title, title_issues = render_booklet_text(spec.title, spec.booklet_references, references)
            validation.warnings.extend(f"{spec.slide_id}: {issue}" for issue in issues + title_issues)
            body = SlideBodyRenderer(config, spec.slide_id, validation.warnings)
            title_box = slide.shapes.add_textbox(Inches(margin), Inches(0.18), Inches(body_width), Inches(0.87))
            title_box.text_frame.word_wrap = True
            paragraph = title_box.text_frame.paragraphs[0]
            body._paragraph(paragraph, [Run(title, bold=True)], config["title_size_pt"])
            paragraph.runs[0].font.color.rgb = RGBColor.from_string(config["title_colour"])
            body_top = 1.12
            footer = self._booklet_footer(spec, references)
            body_height = slide_height - body_top - (0.65 if footer else margin)
            blocks, maths = parse_markdown(content, title)
            images = []
            for resource_id in spec.visual_resource_ids:
                visual = inventory.get(resource_id, {})
                if visual.get("images"):
                    images.extend((resource_id, asset) for asset in visual["images"])
                    for reason in visual["image_failures"]:
                        failed.append({"slide_id": spec.slide_id, "resource_id": resource_id, "reason": reason})
                        validation.warnings.append(f"{spec.slide_id}: {resource_id}: {reason}")
                else:
                    reason = visual.get("unavailable_reason", "Not found in the visual catalogue")
                    failed.append({"slide_id": spec.slide_id, "resource_id": resource_id, "reason": reason})
                    validation.warnings.append(f"{spec.slide_id}: {resource_id}: {reason}")

            text_width = body_width
            text_height = body_height
            if images:
                image_left, image_top, image_width, image_height = margin, body_top, body_width, body_height
                image_led = spec.layout_type in {
                    "large_visual", "image_question", "visual_comparison", "visual_gallery", "graph_focus",
                }
                if blocks and image_led:
                    text_height = min(2.35, max(0.7, 0.35 * len(blocks)))
                    image_top += text_height + gap
                    image_height -= text_height + gap
                elif blocks:
                    text_width = (body_width - gap) * 0.58
                    if spec.layout_type == "diagram_instructions":
                        text_width = (body_width - gap) * 0.40
                    image_left = margin + text_width + gap
                    image_width = body_width - text_width - gap
                if spec.visual_caption:
                    caption_height = 0.64
                    image_height -= caption_height
                    caption_style = {**config, "body_size_pt": 13, "minimum_body_size_pt": 12}
                    caption_renderer = SlideBodyRenderer(caption_style, spec.slide_id, validation.warnings)
                    caption_overflow = caption_renderer.draw(
                        slide, [Row("text", [Run(spec.visual_caption)])], image_left,
                        image_top + image_height, image_width, caption_height,
                    ) is not None
                else:
                    caption_overflow = False
                columns = min(len(images), 3) if image_led or not blocks else (2 if len(images) > 2 else 1)
                rows_count = (len(images) + columns - 1) // columns
                cell_w = (image_width - gap * (columns - 1)) / columns
                cell_h = (image_height - gap * (rows_count - 1)) / rows_count
                for index, (resource_id, asset) in enumerate(images):
                    try:
                        if min(cell_w, cell_h) <= 0:
                            raise ValueError("Too many images for the available layout")
                        w, h = self._add_image(slide, asset,
                            image_left + (index % columns) * (cell_w + gap),
                            image_top + (index // columns) * (cell_h + gap), cell_w, cell_h)
                        rendered.setdefault(spec.slide_id, set()).add(resource_id)
                        if min(w, h) < 1.2 or min(asset["size"]) < 200:
                            validation.warnings.append(f"{spec.slide_id}: {resource_id} may be too small or low-resolution for projection.")
                    except (OSError, ValueError) as exc:
                        failed.append({"slide_id": spec.slide_id, "resource_id": resource_id, "reason": str(exc)})
                        validation.warnings.append(f"{spec.slide_id}: cannot embed {resource_id}: {exc}")
            areas = [(blocks, margin, text_width)]
            if spec.layout_type == "two_columns" and not images and len(blocks) > 1:
                midpoint = (len(blocks) + 1) // 2
                column = (body_width - gap) / 2
                areas = [(blocks[:midpoint], margin, column),
                         (blocks[midpoint:], margin + column + gap, column)]
            overflow = False
            for column_blocks, left, width in areas:
                rows = body.prepare(column_blocks, maths)
                overflow |= body.draw(slide, rows, left, body_top, width, text_height) is not None
            if footer:
                box = slide.shapes.add_textbox(Inches(margin), Inches(slide_height - 0.53), Inches(body_width), Inches(0.49))
                box.text_frame.word_wrap = True
                paragraph = box.text_frame.paragraphs[0]
                body._paragraph(paragraph, [Run(footer)], config["small_size_pt"])
                paragraph.runs[0].font.color.rgb = RGBColor.from_string(config["footer_colour"])
                for reference in spec.booklet_references:
                    if references.get(reference, {}).get("page_uncertainty"):
                        validation.warnings.append(f"{spec.slide_id}: printed page not confirmed for {reference}")

            notes = spec.speaker_notes or ""
            if images and caption_overflow:
                notes += "\n\nVisual caption: " + spec.visual_caption
            if overflow:
                notes += "\n\nFull slide content (did not all fit):\n" + content
            if body.failed_equations:
                notes += "\n\nOriginal equations needing review:\n" + "\n".join(body.failed_equations)
            if notes:
                frame = slide.notes_slide.notes_text_frame
                if frame is not None:
                    frame.text = notes
                else:
                    validation.warnings.append(f"{spec.slide_id}: no speaker notes placeholder.")
        presentation.save(output_path)
        validation.visual_usage = {
            "slides_with_teaching_visuals": len(rendered),
            "coverage_percent": round(100 * len(rendered) / max(len(plan.slides), 1), 1),
            "rendered_resources": sorted(set().union(*rendered.values())),
            "rendered_by_slide": {slide: sorted(resources) for slide, resources in rendered.items()},
            "failed_resources": failed,
        }
        return validation

    def validate_rendered(self, output_path: Path, expected_slides: int) -> GenerationValidation:
        result = GenerationValidation(slide_count=expected_slides, output_path=str(output_path))
        try:
            presentation = self.Presentation(str(output_path))
        except Exception as exc:
            result.errors.append(f"Rendered PowerPoint could not be reopened: {exc}")
            return result
        result.rendered_slide_count = len(presentation.slides)
        if result.rendered_slide_count != expected_slides:
            result.errors.append(f"Expected {expected_slides} slides but found {result.rendered_slide_count}")
        for number, slide in enumerate(presentation.slides, start=1):
            for shape in slide.shapes:
                if (shape.left < 0 or shape.top < 0
                    or shape.left + shape.width > presentation.slide_width + 10
                    or shape.top + shape.height > presentation.slide_height + 10):
                    result.warnings.append(f"Out-of-bounds shape on slide {number}")
        return result
