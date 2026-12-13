import argparse

from src.booklet_analyser import BookletAnalyser


def main():

    parser = argparse.ArgumentParser(
        description="Physics teaching booklet analyser"
    )

    parser.add_argument(
        "booklet",
        help="Path to the booklet PDF"
    )

    args = parser.parse_args()

    analyser = BookletAnalyser()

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