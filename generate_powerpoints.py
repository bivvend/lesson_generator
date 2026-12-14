import argparse
import hashlib
import json
import re
import time
from pathlib import Path

from src.config import (
    ANALYSIS_DIR,
    DATA_TOPIC,
    MODEL,
    PROJECT_ROOT,
    GENERATED_POWERPOINT_OUTPUT_DIR,
    PLANNING_OUTPUT_DIR,
    POWERPOINT_OUTPUT_DIR,
    SLIDE_GENERATION_PROMPT_PATH,
    SLIDE_VISUAL_CONFIG_PATH,
    SPECIFICATION_ANALYSIS_DIR,
)
from src.lesson_context_builder import LessonContextBuilder
from src.lesson_visuals import deduplicate_visuals, visual_review
from src.booklet_planning import review_plan
from src.planning_models import PlanningContext, TopicLessonPlan
from src.powerpoint_generation_models import LessonSlidePlan
from src.powerpoint_models import ResourceCatalogue
from src.powerpoint_renderer import PowerPointRenderer
from src.slide_generation_agent import SlideGenerationAgent
from src.slide_plan_validator import SlidePlanValidator


def file_hash(path: Path) -> str | None:
    if not path.is_file():
        return None
    return hashlib.sha256(path.read_bytes()).hexdigest()


def safe_name(value: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", value)


def discover_booklets() -> list[Path]:
    return sorted(ANALYSIS_DIR.glob("*/analysis.json"))


def cache_key(payload: dict) -> str:
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode("utf-8")).hexdigest()


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Generate editable lesson PowerPoint presentations"
    )
    selection = parser.add_mutually_exclusive_group(required=True)
    selection.add_argument("--lesson", help="Lesson sequence number or lesson slot ID")
    selection.add_argument("--all-lessons", action="store_true")
    parser.add_argument("--topic", default=DATA_TOPIC)
    parser.add_argument("--class", dest="class_name")
    parser.add_argument(
        "--planning-context", type=Path,
        default=PLANNING_OUTPUT_DIR / "planning_context.json",
    )
    parser.add_argument(
        "--lesson-plan", type=Path,
        default=PLANNING_OUTPUT_DIR / "lesson_plan.json",
    )
    parser.add_argument(
        "--resource-catalogue", type=Path,
        default=POWERPOINT_OUTPUT_DIR / "resource_catalogue.json",
    )
    parser.add_argument(
        "--booklet-analysis", action="append", type=Path, default=None,
        help="Booklet analysis JSON; repeat for multiple booklets",
    )
    parser.add_argument(
        "--specification-analysis", type=Path,
        default=None,
    )
    parser.add_argument(
        "--output-dir", type=Path, default=GENERATED_POWERPOINT_OUTPUT_DIR,
    )
    parser.add_argument(
        "--plan-only", action="store_true",
        help="Generate and validate slide_plan.json without rendering",
    )
    parser.add_argument(
        "--render-only", action="store_true",
        help="Render existing slide_plan.json without an API call",
    )
    parser.add_argument("--visual-regions", type=Path, help="Reviewed preview crops keyed by resource ID")
    parser.add_argument(
        "--force", action="store_true",
        help="Regenerate existing slide plans and presentations",
    )
    args = parser.parse_args()
    if args.plan_only and args.render_only:
        parser.error("--plan-only and --render-only cannot be combined")
    if args.booklet_analysis is None:
        args.booklet_analysis = discover_booklets()
    if args.specification_analysis is None:
        candidate = SPECIFICATION_ANALYSIS_DIR / "analysis.json"
        args.specification_analysis = candidate if candidate.is_file() else None

    plan_data = json.loads(args.lesson_plan.read_text(encoding="utf-8"))
    review = review_plan(
        TopicLessonPlan.model_validate(plan_data),
        PlanningContext.model_validate_json(args.planning_context.read_text(encoding="utf-8")),
    )
    if review["errors"]:
        raise ValueError("Fix hard topic planning errors before generating slides: " + "; ".join(review["errors"]))
    if args.class_name and plan_data.get("class_name") != args.class_name:
        raise ValueError(
            f"Lesson plan class is {plan_data.get('class_name')!r}, "
            f"not {args.class_name!r}"
        )
    regions_path = args.visual_regions or args.resource_catalogue.with_name("visual_regions.json")
    regions = json.loads(regions_path.read_text(encoding="utf-8")) if regions_path.is_file() or args.visual_regions else {}
    builder = LessonContextBuilder(
        args.planning_context,
        args.lesson_plan,
        args.resource_catalogue,
        args.booklet_analysis,
        args.specification_analysis,
        regions,
    )
    catalogue = ResourceCatalogue.model_validate(builder.build_catalogue())
    lessons = plan_data.get("planned_lessons", [])
    if args.all_lessons:
        lesson_identifiers = [str(index + 1) for index in range(len(lessons))]
    else:
        lesson_identifiers = [args.lesson]

    renderer = None if args.plan_only else PowerPointRenderer(SLIDE_VISUAL_CONFIG_PATH)
    agent = None
    for identifier in lesson_identifiers:
        context = builder.build(identifier)
        lesson_index, lesson = builder.select_lesson(plan_data, identifier)
        class_name = plan_data.get("class_name", "class")
        lesson_dir = (
            Path(args.output_dir).resolve()
            / safe_name(class_name)
            / f"lesson_{lesson_index + 1:03d}_{safe_name(lesson['lesson_slot_id'])}"
        )
        lesson_dir.mkdir(parents=True, exist_ok=True)
        slide_plan_path = lesson_dir / "slide_plan.json"
        context_path = lesson_dir / "lesson_context.json"
        pptx_path = lesson_dir / "lesson.pptx"
        validation_path = lesson_dir / "validation.json"
        metadata_path = lesson_dir / "metadata.json"
        previous = json.loads(metadata_path.read_text(encoding="utf-8")) if metadata_path.is_file() else {}
        plan_key = cache_key({
            "lesson": context.model_dump(mode="json", exclude={"source_paths"}),
            "model": MODEL,
            "prompt": file_hash(SLIDE_GENERATION_PROMPT_PATH),
            "style": file_hash(PROJECT_ROOT / "prompts" / "teaching_style.txt"),
        })
        cached = (
            not args.force
            and slide_plan_path.is_file()
            and previous.get("slide_plan_key") == plan_key
            and previous.get("slide_plan_hash") == file_hash(slide_plan_path)
        )

        if args.render_only or cached:
            if not slide_plan_path.is_file():
                raise FileNotFoundError(slide_plan_path)
            if args.render_only and context_path.is_file():
                saved_context = json.loads(context_path.read_text(encoding="utf-8"))
                current_context = context.model_dump(mode="json")
                teaching_fields = ("lesson_slot_id", "activities", "homework_task", "assessment")
                if any(saved_context.get(key) != current_context[key] for key in teaching_fields):
                    raise ValueError(
                        "The saved slides were generated for a different lesson plan. "
                        "Run again without --render-only to generate slides for the current activities."
                    )
            slide_plan = LessonSlidePlan.model_validate_json(
                slide_plan_path.read_text(encoding="utf-8")
            )
            generation_metadata = previous.get("generation", {})
        else:
            if slide_plan_path.is_file() and not args.force:
                print(f"Cached slides for lesson {identifier} do not match the current inputs.")
            print(f"Generating slide plan for lesson {identifier}...")
            if agent is None:
                agent = SlideGenerationAgent(SLIDE_GENERATION_PROMPT_PATH)
            slide_plan, generation_metadata = agent.generate(
                context, diagnostic_path=lesson_dir / "slide_generation_failure.json",
            )

        slide_plan = SlidePlanValidator.order_activity_slides(slide_plan, context)
        slide_plan = SlidePlanValidator.qualify_booklet_placeholders(slide_plan, context)
        slide_plan = SlidePlanValidator.attach_assigned_booklet_refs(slide_plan, context)
        slide_plan, visual_warnings = deduplicate_visuals(slide_plan, context, catalogue)
        validation = SlidePlanValidator.validate(slide_plan, context, catalogue)
        validation.warnings.extend(visual_warnings)
        validation.warnings.extend(visual_review(slide_plan, context))
        validation.visual_usage = {
            **context.visual_retrieval,
            "total_slides": len(slide_plan.slides),
            "slides_with_no_visual_requested": sum(
                not slide.visual_resource_ids for slide in slide_plan.slides
            ),
            "selected_resources": sorted({key for slide in slide_plan.slides for key in slide.visual_resource_ids}),
        }
        if validation.errors:
            validation_path.write_text(
                validation.model_dump_json(indent=2), encoding="utf-8"
            )
            raise ValueError("; ".join(validation.errors))
        if not args.render_only and not cached:
            slide_plan_path.write_text(slide_plan.model_dump_json(indent=2), encoding="utf-8")
        slide_plan_hash = file_hash(slide_plan_path)
        rendered_key = cache_key({
            "slide_plan": slide_plan_hash, "lesson": plan_key,
            "visual_config": file_hash(SLIDE_VISUAL_CONFIG_PATH),
            "catalogue": file_hash(args.resource_catalogue),
            "visual_regions": file_hash(regions_path),
        })
        cache_metadata = {
            "slide_plan_key": plan_key if not args.render_only or cached else None,
            "slide_plan_hash": slide_plan_hash,
            "rendered_key": previous.get("rendered_key"),
        }
        context_path.write_text(
            context.model_dump_json(indent=2), encoding="utf-8"
        )
        if args.plan_only:
            validation_path.write_text(
                validation.model_dump_json(indent=2), encoding="utf-8"
            )
            metadata_path.write_text(
                json.dumps(
                    {
                        "topic": args.topic,
                        "class_name": class_name,
                        "lesson_identifier": identifier,
                        "lesson_index": lesson_index + 1,
                        "lesson_slot_id": context.lesson_slot_id,
                        "plan_only": True,
                        **cache_metadata,
                        "input_hashes": {
                            "planning_context": file_hash(args.planning_context),
                            "lesson_plan": file_hash(args.lesson_plan),
                            "resource_catalogue": file_hash(args.resource_catalogue),
                        },
                        "generation": generation_metadata,
                        "validation": validation.model_dump(),
                    },
                    indent=2,
                    default=str,
                ),
                encoding="utf-8",
            )
            print(f"Saved slide plan to {slide_plan_path}")
            continue
        if pptx_path.is_file() and cached and previous.get("rendered_key") == rendered_key and not args.render_only:
            print(f"Skipping existing presentation: {pptx_path}")
            continue
        render_validation = renderer.render(
            slide_plan, catalogue, pptx_path,
            booklet_references=context.resolved_booklet_references,
            visual_regions=regions,
        )
        validation.visual_usage.update(render_validation.visual_usage)
        selected = set(validation.visual_usage["selected_resources"])
        validation.visual_usage["relevant_but_unused_resources"] = [
            key for key in validation.visual_usage["relevant_reusable_ids"] if key not in selected
        ]
        if (validation.visual_usage["relevant_but_unused_resources"]
            and validation.visual_usage["coverage_percent"] < context.visual_retrieval["coverage_target_percent"][0]):
            validation.warnings.append("Visual coverage is below the soft target; review unused candidates for teaching value.")
        reopened_validation = renderer.validate_rendered(
            pptx_path, len(slide_plan.slides)
        )
        validation.warnings.extend(render_validation.warnings)
        validation.warnings.extend(reopened_validation.warnings)
        validation.errors.extend(render_validation.errors)
        validation.errors.extend(reopened_validation.errors)
        validation.rendered_slide_count = reopened_validation.rendered_slide_count
        validation.output_path = str(pptx_path)
        validation_path.write_text(
            validation.model_dump_json(indent=2), encoding="utf-8"
        )
        metadata = {
            **cache_metadata,
            "rendered_key": rendered_key if not validation.errors else None,
            "topic": args.topic,
            "class_name": class_name,
            "lesson_identifier": identifier,
            "lesson_index": lesson_index + 1,
            "lesson_slot_id": context.lesson_slot_id,
            "generated_at": time.time(),
            "input_hashes": {
                "planning_context": file_hash(args.planning_context),
                "lesson_plan": file_hash(args.lesson_plan),
                "resource_catalogue": file_hash(args.resource_catalogue),
                "visual_regions": file_hash(regions_path),
                "specification_analysis": file_hash(args.specification_analysis)
                if args.specification_analysis else None,
            },
            "generation": generation_metadata,
            "validation": validation.model_dump(),
        }
        metadata_path.write_text(
            json.dumps(metadata, indent=2, default=str), encoding="utf-8"
        )
        print(f"Saved presentation to {pptx_path}")
        if failed_visuals := validation.visual_usage.get("failed_resources"):
            print(f"Skipped {len(failed_visuals)} unavailable visual(s). See {validation_path}.")


if __name__ == "__main__":
    main()
