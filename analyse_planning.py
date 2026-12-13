import argparse
import json
import time
from pathlib import Path
from tempfile import mkdtemp

from pydantic import ValidationError

from src.planning_agent import PlanningAgent
from src.config import PLANNING_OUTPUT_DIR
from src.planning_config import PLANNER_PATH, PLANNING_INSTRUCTIONS, SOW_PATH
from src.planning_extractors import PlanningExtractor
from src.planning_models import TopicLessonPlan
from src.booklet_planning import review_plan, write_reviews


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Extract planning context and allocate Physics lessons"
    )
    parser.add_argument("--planner", type=Path, default=PLANNER_PATH)
    parser.add_argument("--sow", type=Path, default=SOW_PATH)
    parser.add_argument("--class", dest="class_name", default="10-O")
    parser.add_argument("--topic", default="Heat")
    parser.add_argument(
        "--booklet-analysis",
        action="append",
        type=Path,
        default=[],
        help="Path to analysis.json; repeat for multiple booklets",
    )
    parser.add_argument("--specification-analysis", type=Path)
    parser.add_argument(
        "--planning-instruction",
        action="append",
        default=None,
        help="Teacher planning constraint or preference; repeat as needed",
    )
    parser.add_argument("--output-dir", type=Path, default=PLANNING_OUTPUT_DIR)
    parser.add_argument("--review-plan", type=Path, help="Validate and report on a saved plan without an API call")
    parser.add_argument(
        "--extract-only",
        action="store_true",
        help="Save planning_context.json without making an API call",
    )
    args = parser.parse_args()
    if args.review_plan and args.extract_only:
        parser.error("--review-plan and --extract-only cannot be combined")
    planning_instructions = (
        args.planning_instruction
        if args.planning_instruction is not None
        else PLANNING_INSTRUCTIONS
    )

    extractor = PlanningExtractor(args.planner, args.sow)
    agent = PlanningAgent(extractor)
    started_at = time.perf_counter()
    context = agent.build_context(
        args.class_name,
        args.topic,
        args.booklet_analysis,
        args.specification_analysis,
        planning_instructions,
    )
    metadata = {
        "planner": str(Path(args.planner).resolve()),
        "scheme_of_work": str(Path(args.sow).resolve()),
        "class_name": args.class_name,
        "topic": args.topic,
        "booklet_analyses": [str(path.resolve()) for path in args.booklet_analysis],
        "teacher_planning_instructions": planning_instructions,
        "extraction_seconds": round(time.perf_counter() - started_at, 2),
        "warnings": context.warnings,
        "source_hashes": {
            "planner": agent.file_hash(Path(args.planner).resolve()),
            "scheme_of_work": agent.file_hash(Path(args.sow).resolve()),
            "booklet_analyses": {
                str(path.resolve()): agent.file_hash(path.resolve())
                for path in args.booklet_analysis
            },
        },
    }
    if args.extract_only:
        agent.save_context(context, args.output_dir, metadata)
        print(f"Saved planning context to {args.output_dir / 'planning_context.json'}")
        print("Extraction only: no API call made.")
        return

    if args.review_plan:
        draft_path = args.review_plan
        plan = TopicLessonPlan.model_validate_json(draft_path.read_text(encoding="utf-8"))
    else:
        response = agent.create_plan(context)
        drafts = args.output_dir / "drafts"
        drafts.mkdir(parents=True, exist_ok=True)
        draft_dir = Path(mkdtemp(prefix="planning-", dir=drafts))
        raw = response.output_text or ""
        (draft_dir / "response.txt").write_text(raw, encoding="utf-8")
        metadata.update({
            "model": response.model, "response_id": response.id, "status": response.status,
            "usage": response.usage.model_dump(mode="json") if response.usage else None,
            "planning_seconds": round(time.perf_counter() - started_at, 2),
        })
        agent.save_context(context, draft_dir, metadata)
        if response.status != "completed":
            parser.exit(1, f"Planning response incomplete ({response.incomplete_details}); saved to {draft_dir}.\n")
        try:
            plan = TopicLessonPlan.model_validate_json(raw)
        except ValidationError as exc:
            parser.exit(1, f"Invalid planning response; raw text and metadata saved to {draft_dir}.\n{exc}\n")
        draft_path = draft_dir / "lesson_plan.json"
        draft_path.write_text(plan.model_dump_json(indent=2), encoding="utf-8")

    review = review_plan(plan, context)
    warnings = review["warnings"]
    if review["errors"]:
        args.output_dir.mkdir(parents=True, exist_ok=True)
        failure = args.output_dir / "planning_failure.json"
        failure.write_text(
            json.dumps({"draft": str(draft_path), "errors": review["errors"], "warnings": warnings},
                       ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        for error in review["errors"]:
            print(f"  - {error}")
        parser.exit(1, f"Planning validation failed; no plan or context was replaced. See {failure}.\n")
    metadata["planning_warnings"] = warnings
    agent.save_context(context, args.output_dir, metadata)
    write_reviews(plan, context, args.output_dir, report=review)
    (args.output_dir / "lesson_plan.json").write_text(plan.model_dump_json(indent=2), encoding="utf-8")
    print(f"Saved lesson plan to {args.output_dir / 'lesson_plan.json'}")
    if warnings:
        print(f"Validation warnings: {len(warnings)}")


if __name__ == "__main__":
    main()
