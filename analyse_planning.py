import argparse
import json
import time
from pathlib import Path

from src.planning_agent import PlanningAgent
from src.config import PLANNING_OUTPUT_DIR
from src.planning_config import PLANNER_PATH, PLANNING_INSTRUCTIONS, SOW_PATH
from src.planning_extractors import PlanningExtractor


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
    parser.add_argument(
        "--extract-only",
        action="store_true",
        help="Save planning_context.json without making an API call",
    )
    args = parser.parse_args()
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
    agent.save_context(context, args.output_dir, metadata)
    print(f"Saved planning context to {args.output_dir / 'planning_context.json'}")

    if args.extract_only:
        print("Extraction only: no API call made.")
        return

    plan, warnings, response = agent.create_plan(context)
    (args.output_dir / "lesson_plan.json").write_text(
        plan.model_dump_json(indent=2),
        encoding="utf-8",
    )
    metadata.update(
        {
            "model": response.model,
            "response_id": response.id,
            "planning_warnings": warnings,
            "usage": (
                response.usage.model_dump(mode="json")
                if response.usage else None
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
