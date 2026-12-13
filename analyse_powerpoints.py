import argparse
import json
import time
from pathlib import Path

from src.config import (
    DATA_TOPIC,
    POWERPOINT_INPUT_DIR,
    POWERPOINT_OUTPUT_DIR,
    SPECIFICATION_ANALYSIS_DIR,
)
from src.powerpoint_agent import PowerPointAgent


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Extract and analyse reusable resources from PowerPoint files"
    )
    parser.add_argument("--input-dir", type=Path, default=POWERPOINT_INPUT_DIR)
    parser.add_argument("--output-dir", type=Path, default=POWERPOINT_OUTPUT_DIR)
    parser.add_argument("--topic", default=DATA_TOPIC)
    parser.add_argument(
        "--booklet-analysis",
        action="append",
        type=Path,
        default=[],
        help="Path to a booklet analysis JSON; repeat for multiple booklets",
    )
    parser.add_argument(
        "--specification-analysis",
        type=Path,
        default=None,
        help="Path to structured specification analysis JSON",
    )
    parser.add_argument(
        "--batch-size",
        type=int,
        default=12,
        help="Slides per AI batch (default: 12)",
    )
    parser.add_argument(
        "--extract-only",
        action="store_true",
        help="Extract and render locally without making API calls",
    )
    args = parser.parse_args()
    if args.batch_size < 1:
        parser.error("--batch-size must be at least 1")

    specification_path = args.specification_analysis
    if specification_path is None:
        candidate = SPECIFICATION_ANALYSIS_DIR / "analysis.json"
        specification_path = candidate if candidate.is_file() else None

    started_at = time.perf_counter()
    agent = PowerPointAgent(args.output_dir)
    extractions = agent.extract_presentations(args.input_dir)
    extraction_warnings = [
        warning
        for extraction in extractions
        for warning in extraction.metadata.extraction_warnings
    ]
    (Path(args.output_dir) / "presentation_metadata.json").write_text(
        json.dumps(
            [extraction.metadata.model_dump() for extraction in extractions],
            indent=2,
            default=str,
        ),
        encoding="utf-8",
    )

    metadata = {
        "topic": args.topic,
        "input_dir": str(Path(args.input_dir).resolve()),
        "output_dir": str(Path(args.output_dir).resolve()),
        "booklet_analyses": [str(path.resolve()) for path in args.booklet_analysis],
        "specification_analysis": (
            str(specification_path.resolve()) if specification_path else None
        ),
        "presentations": [
            {
                "presentation_id": extraction.metadata.presentation_id,
                "source_file": extraction.metadata.original_filename,
                "source_hash": extraction.metadata.source_hash,
            }
            for extraction in extractions
        ],
        "extraction_warnings": extraction_warnings,
        "extraction_seconds": round(time.perf_counter() - started_at, 2),
    }

    if args.extract_only:
        (Path(args.output_dir) / "metadata.json").write_text(
            json.dumps(metadata, indent=2, default=str), encoding="utf-8"
        )
        print(f"Saved PowerPoint extraction to {Path(args.output_dir).resolve()}")
        print("Extraction only: no API call made.")
        return

    batches, batch_warnings, batch_metadata = agent.analyse_batches(
        extractions,
        args.booklet_analysis,
        specification_path,
        args.batch_size,
    )
    catalogue = agent.build_catalogue(
        extractions, batches, args.topic, extraction_warnings + batch_warnings
    )
    validation_warnings = agent.validate_catalogue(
        catalogue,
        agent._booklet_references(args.booklet_analysis),
        agent._specification_references(specification_path),
    )
    catalogue.warnings.extend(validation_warnings)
    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "resource_catalogue.json").write_text(
        catalogue.model_dump_json(indent=2), encoding="utf-8"
    )
    metadata.update(
        {
            "batch_analysis": batch_metadata,
            "validation_warnings": validation_warnings,
            "analysis_seconds": round(time.perf_counter() - started_at, 2),
        }
    )
    (output_dir / "metadata.json").write_text(
        json.dumps(metadata, indent=2, default=str), encoding="utf-8"
    )
    print(f"Saved resource catalogue to {output_dir / 'resource_catalogue.json'}")
    if catalogue.warnings:
        print(f"Warnings: {len(catalogue.warnings)}")


if __name__ == "__main__":
    main()
