import argparse
import json
from pathlib import Path

from src.booklet_analyser import BookletAnalyser
from src.booklet_visuals import extract_visual_assets
from src.config import BOOKLET_VISUAL_DPI, BOOKLET_VISUAL_PADDING
from src.models import BookletAnalysis


def main():

    parser = argparse.ArgumentParser(
        description="Physics teaching booklet analyser"
    )

    parser.add_argument(
        "booklet",
        help="Path to the booklet PDF"
    )
    parser.add_argument(
        "--extract-visuals", action="store_true",
        help="Extract visuals from an existing analysis without an API call"
    )
    parser.add_argument(
        "--analysis-json", type=Path,
        help="Existing analysis.json used with --extract-visuals"
    )

    args = parser.parse_args()

    analyser = BookletAnalyser()

    if args.extract_visuals:
        if not args.analysis_json:
            parser.error("--analysis-json is required with --extract-visuals")
        analysis_path = args.analysis_json.resolve()
        analysis = BookletAnalysis.model_validate_json(
            analysis_path.read_text(encoding="utf-8")
        )
        metadata = extract_visual_assets(
            Path(args.booklet).resolve(),
            analysis,
            analysis_path.parent,
            dpi=BOOKLET_VISUAL_DPI,
            padding=BOOKLET_VISUAL_PADDING,
        )
        analysis_path.write_text(analysis.model_dump_json(indent=2), encoding="utf-8")
        metadata_path = analysis_path.parent / "metadata.json"
        existing = json.loads(metadata_path.read_text(encoding="utf-8")) if metadata_path.is_file() else {}
        existing["visual_extraction"] = metadata
        metadata_path.write_text(json.dumps(existing, indent=2), encoding="utf-8")
        print(json.dumps(metadata, indent=2))
        return

    analysis = analyser.analyse(args.booklet)

    print("\nBOOKLET ANALYSIS SUMMARY")
    print("=" * 50)

    print(f"Title: {analysis.title}")
    print(f"Topic: {analysis.topic}")
    print(f"Sections: {len(analysis.sections)}")

    total_elements = sum(
        len(section.elements)
        for section in analysis.sections
    )

    print(f"Educational elements: {total_elements}")

    print("\nSections:")

    for section in analysis.sections:

        print(
            f"{section.id}: {section.title} "
            f"({len(section.elements)} elements)"
        )

    if analysis.analysis_warnings:

        print("\nWARNINGS:")

        for warning in analysis.analysis_warnings:
            print(f" - {warning}")


if __name__ == "__main__":
    main()
