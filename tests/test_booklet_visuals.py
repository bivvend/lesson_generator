import pymupdf

from src.booklet_visuals import extract_visual_assets, merge_booklet_visuals
from src.models import (
    BookletAnalysis,
    BookletElement,
    BookletPage,
    BookletSection,
    VisualAsset,
    VisualBoundingBox,
)


def sample_analysis():
    visual = VisualAsset(
        id="V001", pdf_page_number=1, figure_label="Heating curve",
        visual_type="graph", description="A heating curve", visible_labels=["°C"],
        educational_purpose="Discuss changes of state", essential_to_question=False,
        suitable_for_slide=True, can_be_recreated=False,
        bounding_box=VisualBoundingBox(x0=0.1, y0=0.1, x1=0.9, y1=0.9),
    )
    element = BookletElement(
        id="S001-E001", element_type="graph", title="Heating curve",
        pdf_page_numbers=[1], description="curve", content_markdown="",
        answer_markdown=None, answer_source="not_applicable", student_task="Look",
        key_concepts=["energy"], key_vocabulary=[], specification_links=[],
        source_references=[], questions=[], visual_assets=[visual], uncertainties=[],
    )
    return BookletAnalysis(
        title="Test", subject="Physics", topic="Heat", booklet_year=None,
        target_year_group=None, qualification=None, exam_board=None, specification=None,
        overview="", prerequisite_knowledge=[], learning_objectives=[], key_concepts=[],
        sections=[BookletSection(
            id="S001", title="Heat", pdf_page_numbers=[1], summary="", learning_objectives=[],
            prerequisite_knowledge=[], key_concepts=[], potential_misconceptions=[], elements=[element]
        )], pages=[BookletPage(
            pdf_page_number=1, printed_page_number="3", summary="", element_ids=["S001-E001"],
            visual_asset_ids=["V001"], uncertainties=[]
        )], specification_coverage=[], analysis_warnings=[]
    )


def test_booklet_visual_crop_and_catalogue_merge(tmp_path):
    pdf = tmp_path / "booklet.pdf"
    document = pymupdf.open()
    page = document.new_page(width=400, height=300)
    page.insert_text((80, 100), "Heating curve")
    document.save(pdf)
    document.close()

    analysis = sample_analysis()
    metadata = extract_visual_assets(pdf, analysis, tmp_path / "analysis")

    assert metadata["extracted_count"] == 1
    assert (tmp_path / "analysis" / "assets" / "V001.png").is_file()
    assert (tmp_path / "analysis" / "visual_preview.html").is_file()
    assert analysis.sections[0].elements[0].visual_assets[0].asset_path == "assets/V001.png"

    merged = merge_booklet_visuals(
        {"topic": "Heat", "presentations": [], "slides": [], "shapes": [], "assets": [], "text_resources": [], "visual_resources": [], "whole_slide_resources": []},
        {"booklet": (analysis.model_dump(mode="json"), tmp_path / "analysis")},
    )
    assert merged["visual_resources"][0]["resource_id"] == "booklet:V001"
    assert merged["assets"][0]["path"].endswith("V001.png")
