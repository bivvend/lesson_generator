import hashlib
import json
import time
from pathlib import Path

import pymupdf
from openai import OpenAI
from openai.lib._parsing import type_to_response_format_param
from pydantic import ValidationError

from .models import BookletAnalysis
from .booklet_visuals import extract_visual_assets
from .prompts import BOOKLET_ANALYSIS_PROMPT
from .config import (
    MODEL,
    PDF_DETAIL,
    MAX_OUTPUT_TOKENS,
    ANALYSIS_DIR,
    BOOKLET_YEAR,
    EXAM_BOARD,
    SPECIFICATION,
    SPECIFICATION_ANALYSIS_DIR,
    SPECIFICATION_PATH,
    RESPONSE_POLL_INTERVAL_SECONDS,
    BOOKLET_VISUAL_DPI,
    BOOKLET_VISUAL_PADDING,
)


class BookletAnalyser:

    def __init__(self):
        self.client = OpenAI()

    @staticmethod
    def get_file_hash(path: Path) -> str:
        return hashlib.sha256(path.read_bytes()).hexdigest()

    @staticmethod
    def get_page_count(path: Path) -> int:
        with pymupdf.open(path) as document:
            return len(document)

    def find_uploaded_file(self, path: Path) -> str | None:

        print(f"Checking API files for {path.name}...")

        matches = [
            uploaded
            for uploaded in self.client.files.list()
            if uploaded.purpose == "user_data"
            and uploaded.filename == path.name
            and uploaded.bytes == path.stat().st_size
        ]

        if not matches:
            return None

        # The Files API does not expose a source hash, so filename and byte
        # size are the available remote identity checks.
        existing = matches[-1]
        print(f"Reusing existing API file: {existing.id}")
        return existing.id

    def upload_file(self, path: Path) -> str:

        existing_file_id = self.find_uploaded_file(path)
        if existing_file_id:
            return existing_file_id

        print(f"Uploading {path.name}...")

        with path.open("rb") as file:
            uploaded = self.client.files.create(
                file=file,
                purpose="user_data"
            )

        print(f"File ID: {uploaded.id}")

        return uploaded.id

    def analyse(
        self,
        path: str | Path
    ) -> BookletAnalysis:

        path = Path(path).resolve()

        if not path.is_file():
            raise FileNotFoundError(path)

        if path.suffix.lower() != ".pdf":
            raise ValueError("Expected a PDF booklet")

        start_time = time.perf_counter()

        file_hash = self.get_file_hash(path)
        page_count = self.get_page_count(path)

        print(f"Booklet: {path.name}")
        print(f"Pages: {page_count}")
        print(f"Model: {MODEL}")
        if EXAM_BOARD:
            print(f"Exam board: {EXAM_BOARD}")

        file_id = self.upload_file(path)
        specification_file_id = None

        try:
            input_content = [
                {
                    "type": "input_file",
                    "file_id": file_id,
                    "detail": PDF_DETAIL
                }
            ]

            specification_metadata = None

            specification_path = (
                Path(SPECIFICATION_PATH).resolve()
                if SPECIFICATION_PATH
                else None
            )

            structured_specification_path = (
                SPECIFICATION_ANALYSIS_DIR / "analysis.json"
            )
            structured_specification_metadata_path = (
                SPECIFICATION_ANALYSIS_DIR / "metadata.json"
            )
            use_structured_specification = False

            if (
                specification_path
                and structured_specification_path.is_file()
                and structured_specification_metadata_path.is_file()
            ):
                structured_metadata = json.loads(
                    structured_specification_metadata_path.read_text(
                        encoding="utf-8"
                    )
                )
                if (
                    structured_metadata.get("source_hash")
                    == self.get_file_hash(specification_path)
                ):
                    print(
                        "Using the cached structured specification "
                        "reference instead of the full PDF."
                    )
                    input_content.append(
                        {
                            "type": "input_text",
                            "text": (
                                "Reusable structured specification "
                                "reference:\n"
                                + structured_specification_path.read_text(
                                    encoding="utf-8"
                                )
                            )
                        }
                    )
                    specification_metadata = {
                        "source_file": specification_path.name,
                        "source_path": str(specification_path),
                        "source_hash": structured_metadata[
                            "source_hash"
                        ],
                        "structured_analysis_path": str(
                            structured_specification_path
                        ),
                        "file_id": structured_metadata.get("file_id"),
                        "retained_for_agent": True
                    }
                    use_structured_specification = True

            if specification_path and not use_structured_specification:
                if not specification_path.is_file():
                    raise FileNotFoundError(specification_path)

                print(
                    f"Uploading specification "
                    f"{specification_path.name}..."
                )
                specification_file_id = self.upload_file(
                    specification_path
                )
                specification_metadata = {
                    "source_file": specification_path.name,
                    "source_path": str(specification_path),
                    "source_hash": self.get_file_hash(
                        specification_path
                    ),
                    "file_id": specification_file_id,
                    "retained_for_agent": True
                }

                input_content.append(
                    {
                        "type": "input_file",
                        "file_id": specification_file_id,
                        "detail": PDF_DETAIL
                    }
                )

            exam_board_context = (
                f"The specified exam board is: {EXAM_BOARD}."
                if EXAM_BOARD
                else "No exam board was specified."
            )

            booklet_year_context = (
                f"The booklet is from: {BOOKLET_YEAR}."
                if BOOKLET_YEAR
                else "The booklet year was not specified."
            )

            specification_context = (
                f"The booklet uses this specification: {SPECIFICATION}."
                if SPECIFICATION
                else "No specification name was specified."
            )

            input_content.append(
                {
                    "type": "input_text",
                    "text": (
                        f"Analyse the attached booklet. "
                        f"It contains {page_count} PDF pages. "
                        f"Ensure every page is accounted for. "
                        f"{booklet_year_context} "
                        f"{exam_board_context} "
                        f"{specification_context} "
                        "If a second file is attached, it is the "
                        "authoritative subject specification or structured "
                        "specification reference. Use it "
                        "to confirm terminology, specification coverage "
                        "and exam-board context, but do not attribute "
                        "specification-only content to the booklet."
                    )
                }
            )

            print("Submitting booklet and context to the model...")
            analysis_started_at = time.perf_counter()
            response_format = type_to_response_format_param(
                BookletAnalysis
            )["json_schema"]

            response = self.client.responses.create(
                model=MODEL,
                instructions=BOOKLET_ANALYSIS_PROMPT,
                input=[
                    {
                        "role": "user",
                        "content": input_content
                    }
                ],
                text={
                    "format": {
                        "type": "json_schema",
                        "strict": True,
                        "name": response_format["name"],
                        "schema": response_format["schema"]
                    }
                },
                max_output_tokens=MAX_OUTPUT_TOKENS,
                background=True,
                store=True,
                timeout=60
            )

            print(
                f"Background response submitted: {response.id} "
                f"(status: {response.status})"
            )

            last_status = response.status
            while response.status in {"queued", "in_progress"}:
                elapsed = time.perf_counter() - analysis_started_at
                print(
                    f"Polling response {response.id}: "
                    f"status={response.status}, elapsed={elapsed:.0f}s"
                )
                time.sleep(RESPONSE_POLL_INTERVAL_SECONDS)
                response = self.client.responses.retrieve(
                    response.id,
                    timeout=60
                )
                if response.status != last_status:
                    print(
                        f"Response status changed: {last_status} "
                        f"-> {response.status}"
                    )
                    last_status = response.status

            print(
                f"Model response finished with status={response.status} "
                f"after {time.perf_counter() - analysis_started_at:.1f}s."
            )

            if response.status != "completed":
                raise RuntimeError(
                    "Analysis incomplete before a complete JSON response "
                    f"was returned: {response.incomplete_details}. "
                    "No partial analysis was saved; rerun after reducing "
                    "the booklet scope or increasing the output limit."
                )

            try:
                analysis = BookletAnalysis.model_validate_json(
                    response.output_text
                )
            except ValidationError as exc:
                raise RuntimeError(
                    "The model returned an invalid or truncated structured "
                    f"response ({len(response.output_text):,} characters). "
                    "No partial analysis was saved. The response reached "
                    "the API but could not be parsed as BookletAnalysis."
                ) from exc

            warnings = self.validate_analysis(
                analysis,
                page_count
            )

            print(
                f"Parsed {len(analysis.sections)} sections, "
                f"{sum(len(section.elements) for section in analysis.sections)} "
                f"educational elements and {len(analysis.pages)} page records."
            )

            analysis.analysis_warnings.extend(warnings)

            if warnings:
                print(f"Validation produced {len(warnings)} warning(s).")
            else:
                print("Structural validation passed with no warnings.")

            elapsed = time.perf_counter() - start_time

            metadata = {
                "source_file": path.name,
                "source_hash": file_hash,
                "page_count": page_count,
                "booklet_year": BOOKLET_YEAR,
                "exam_board": EXAM_BOARD,
                "specification_name": SPECIFICATION,
                "booklet_file_id": file_id,
                "specification": specification_metadata,
                "model": MODEL,
                "pdf_detail": PDF_DETAIL,
                "response_id": response.id,
                "elapsed_seconds": round(elapsed, 2),
                "usage": (
                    response.usage.model_dump(mode="json")
                    if response.usage else None
                )
            }

            self.save_analysis(
                path,
                analysis,
                metadata
            )

            print(f"Completed in {elapsed:.1f} seconds")

            if response.usage:
                print(
                    f"Input tokens: "
                    f"{response.usage.input_tokens:,}"
                )
                print(
                    f"Output tokens: "
                    f"{response.usage.output_tokens:,}"
                )

            return analysis

        finally:
            # Both source files remain available locally and in the API so
            # later analyses can reuse them without another upload.
            pass

    @staticmethod
    def validate_analysis(
        analysis: BookletAnalysis,
        page_count: int
    ) -> list[str]:

        warnings = []

        expected_pages = set(range(1, page_count + 1))

        reported_pages = [
            page.pdf_page_number
            for page in analysis.pages
        ]

        missing_pages = expected_pages - set(reported_pages)
        invalid_pages = set(reported_pages) - expected_pages

        if missing_pages:
            warnings.append(
                f"Missing pages: {sorted(missing_pages)}"
            )

        if invalid_pages:
            warnings.append(
                f"Invalid pages: {sorted(invalid_pages)}"
            )

        if len(reported_pages) != len(set(reported_pages)):
            warnings.append("Duplicate page inventory entries")

        element_ids = set()
        section_ids = set()
        question_ids = set()
        visual_asset_ids = set()

        for section in analysis.sections:

            if section.id in section_ids:
                warnings.append(
                    f"Duplicate section ID: {section.id}"
                )

            section_ids.add(section.id)

            for element in section.elements:

                if element.id in element_ids:
                    warnings.append(
                        f"Duplicate element ID: {element.id}"
                    )

                element_ids.add(element.id)

                for question in element.questions:
                    if question.id in question_ids:
                        warnings.append(
                            f"Duplicate question ID: {question.id}"
                        )
                    question_ids.add(question.id)

                    for reference in question.source_references:
                        if reference.pdf_page_number not in expected_pages:
                            warnings.append(
                                f"Invalid source page "
                                f"{reference.pdf_page_number} "
                                f"for question {question.id}"
                            )

                for visual in element.visual_assets:
                    if visual.id in visual_asset_ids:
                        warnings.append(
                            f"Duplicate visual asset ID: {visual.id}"
                        )
                    visual_asset_ids.add(visual.id)

                    if visual.pdf_page_number not in expected_pages:
                        warnings.append(
                            f"Invalid visual page "
                            f"{visual.pdf_page_number} "
                            f"for visual {visual.id}"
                        )
                    if visual.bounding_box and not (
                        visual.bounding_box.x0 < visual.bounding_box.x1
                        and visual.bounding_box.y0 < visual.bounding_box.y1
                    ):
                        warnings.append(
                            f"Invalid bounding box for visual {visual.id}; "
                            "the visual will be reported but not cropped."
                        )

                for reference in element.source_references:
                    if reference.pdf_page_number not in expected_pages:
                        warnings.append(
                            f"Invalid source page "
                            f"{reference.pdf_page_number} "
                            f"for element {element.id}"
                        )

                for page in element.pdf_page_numbers:
                    if page not in expected_pages:
                        warnings.append(
                            f"Invalid page {page} "
                            f"for element {element.id}"
                        )

        for page in analysis.pages:
            for element_id in page.element_ids:
                if element_id not in element_ids:
                    warnings.append(
                        f"Unknown element ID: {element_id} "
                        f"on page {page.pdf_page_number}"
                    )

            for visual_id in page.visual_asset_ids:
                if visual_id not in visual_asset_ids:
                    warnings.append(
                        f"Unknown visual asset ID: {visual_id} "
                        f"on page {page.pdf_page_number}"
                    )

        for coverage in analysis.specification_coverage:
            for element_id in coverage.element_ids:
                if element_id not in element_ids:
                    warnings.append(
                        f"Unknown element ID: {element_id} "
                        f"in specification coverage {coverage.reference}"
                    )

        return warnings

    @staticmethod
    def save_analysis(
        source: Path,
        analysis: BookletAnalysis,
        metadata: dict
    ):

        output_dir = ANALYSIS_DIR / source.stem
        output_dir.mkdir(parents=True, exist_ok=True)

        visual_metadata = extract_visual_assets(
            source,
            analysis,
            output_dir,
            dpi=BOOKLET_VISUAL_DPI,
            padding=BOOKLET_VISUAL_PADDING,
        )
        metadata["visual_extraction"] = visual_metadata

        analysis_path = output_dir / "analysis.json"
        metadata_path = output_dir / "metadata.json"

        analysis_path.write_text(
            analysis.model_dump_json(indent=2),
            encoding="utf-8"
        )

        metadata_path.write_text(
            json.dumps(metadata, indent=2),
            encoding="utf-8"
        )

        print(f"Analysis saved to: {analysis_path}")
        print(
            "Booklet visuals: "
            f"{visual_metadata['extracted_count']}/"
            f"{visual_metadata['visual_count']} extracted; "
            f"preview: {visual_metadata['preview_path']}"
        )
