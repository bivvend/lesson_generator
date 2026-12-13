import argparse
import json
import time
from pathlib import Path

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
        plan = TopicLessonPlan.model_validate_json(args.review_plan.read_text(encoding="utf-8"))
        warnings, responses = [], []
    else:
        plan, warnings, responses = agent.create_plan(context)
    review = review_plan(plan, context)
    response = responses[-1] if responses else None
    if review["errors"]:
        args.output_dir.mkdir(parents=True, exist_ok=True)
        failure = args.output_dir / "planning_failure.json"
        failure.write_text(
            json.dumps(
                {"errors": review["errors"], "warnings": review["warnings"],
                 "attempts": [item.id for item in responses]},
                indent=2, ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        for error in review["errors"]:
            print(f"  - {error}")
        parser.exit(1, f"Planning validation failed; no plan or context was replaced. See {failure}.\n")
    agent.save_context(context, args.output_dir, metadata)
    print(f"Saved planning context to {args.output_dir / 'planning_context.json'}")
    write_reviews(plan, context, args.output_dir)
    (args.output_dir / "lesson_plan.json").write_text(
        plan.model_dump_json(indent=2),
        encoding="utf-8",
    )
    metadata.update(
        {
            "model": response.model if response else None,
            "response_id": response.id if response else None,
            "planning_attempts": len(responses),
            "attempt_usage": [
                {"response_id": item.id, "usage": item.usage.model_dump(mode="json") if item.usage else None}
                for item in responses
            ],
            "planning_warnings": warnings,
            "usage": (
                response.usage.model_dump(mode="json")
                if response and response.usage else None
            ),
            "planning_seconds": round(time.perf_counter() - started_at, 2),
        }
    )
    (args.output_dir / "metadata.json").write_text(
        json.dumps(metadata, indent=2, default=str),
        encoding="utf-8",
    )
    print(f"Saved lesson plan to {args.output_dir / 'lesson_plan.json'}")
    if warnings:
        print(f"Validation warnings: {len(warnings)}")


if __name__ == "__main__":
    main()
