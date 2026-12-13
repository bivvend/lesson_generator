import re
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from .planning_config import (
    DOUBLE_LESSON_MINUTES,
    RETRIEVAL_WORKSHEET,
    SINGLE_LESSON_MINUTES,
    SOW_YEAR_CONFIG,
)
from .planning_models import (
    BookletReference,
    DepartmentWeek,
    LessonSlot,
    PlanningContext,
    RetrievalSuggestion,
)


class PlanningExtractor:
    def __init__(self, planner_path: Path, sow_path: Path):
        try:
            import openpyxl
        except ImportError as exc:
            raise RuntimeError(
                "Planning extraction requires openpyxl. "
                "Install dependencies with: pip install -r requirements.txt"
            ) from exc

        self.openpyxl = openpyxl
        self.planner_path = Path(planner_path).resolve()
        self.sow_path = Path(sow_path).resolve()

    @staticmethod
    def clean(value: Any) -> str | None:
        if value is None:
            return None
        text = str(value).strip()
        return text or None

    @staticmethod
    def as_date(value: Any) -> date | None:
        if isinstance(value, datetime):
            return value.date()
        if isinstance(value, date):
            return value
        return None

    @staticmethod
    def year_group(class_name: str) -> str | None:
        match = re.match(r"(\d+)", class_name)
        return f"Year {match.group(1)}" if match else None

    @staticmethod
    def periods(value: Any) -> list[str]:
        if value is None:
            return []
        return [part.strip() for part in str(value).split(",") if part.strip()]

    @staticmethod
    def unavailable_reason(values: list[str | None]) -> str | None:
        text = " ".join(value or "" for value in values).lower()
        markers = (
            "closed", "half term", "h/t", "inset", "school closes",
            "mocks", "holiday"
        )
        for marker in markers:
            if marker in text:
                return marker
        return None

    def extract_personal_planner(
        self,
        class_name: str,
        topic: str | None = None,
    ) -> list[LessonSlot]:
        if not self.planner_path.is_file():
            raise FileNotFoundError(self.planner_path)

        workbook = self.openpyxl.load_workbook(
            self.planner_path,
            data_only=True,
            read_only=False,
        )
        if class_name not in workbook.sheetnames:
            raise ValueError(
                f"Class worksheet {class_name!r} not found. "
                f"Available: {', '.join(workbook.sheetnames)}"
            )

        worksheet = workbook[class_name]
        headers = {
            str(cell.value).strip(): cell.column
            for cell in worksheet[1]
            if cell.value is not None
        }

        def value(row: int, header: str) -> Any:
            column = headers.get(header)
            return worksheet.cell(row=row, column=column).value if column else None

        current_week: date | None = None
        slots: list[LessonSlot] = []
        day_offsets = {"M": 0, "T": 1, "W": 2, "Th": 3, "Fr": 4}

        for row in range(2, worksheet.max_row + 1):
            week_value = self.as_date(value(row, "Week"))
            if week_value:
                current_week = week_value

            day = self.clean(value(row, "Day"))
            periods = self.periods(value(row, "Period"))
            row_topic = self.clean(value(row, "Topic"))
            notes = self.clean(value(row, "Notes"))
            unavailable = self.unavailable_reason([notes, self.clean(value(row, "Contents"))])

            if topic and row_topic and row_topic.casefold() != topic.casefold():
                continue

            lesson_date = (
                current_week + timedelta(days=day_offsets[day])
                if current_week and day in day_offsets
                else None
            )
            is_double_value = self.clean(value(row, "Double /Single"))
            inferred_double = len(periods) >= 2
            is_double = is_double_value.casefold() in {"d", "double"} if is_double_value else inferred_double
            duration = (
                DOUBLE_LESSON_MINUTES if is_double
                else SINGLE_LESSON_MINUTES
            ) if periods else 0

            available = bool(lesson_date and periods and not unavailable)
            if not day and not periods and not row_topic and not notes:
                continue

            slots.append(
                LessonSlot(
                    slot_id=f"{class_name}-R{row}",
                    class_name=class_name,
                    year_group=self.year_group(class_name),
                    week_commencing=current_week,
                    week_number=self.clean(value(row, "Week Number")),
                    lesson_date=lesson_date,
                    day=day,
                    periods=periods,
                    lesson_number=self.clean(value(row, "Lesson Number")),
                    topic=row_topic,
                    is_double=is_double,
                    duration_minutes=duration,
                    contents=self.clean(value(row, "Contents")),
                    experiment=self.clean(value(row, "Experiment")),
                    notes=notes,
                    homework_to_set=self.clean(value(row, "Homework to set")),
                    homework_to_collect=self.clean(value(row, "Homework to Collect")),
                    data_to_collect=self.clean(value(row, "Data to Collect")),
                    data_for_progress_grades=self.clean(value(row, "Data for Progress Grades")),
                    available=available,
                    unavailable_reason=unavailable,
                    source_worksheet=class_name,
                    source_row=row,
                )
            )

        return slots

    def merged_value(self, worksheet: Any, row: int, column: int) -> Any:
        value = worksheet.cell(row=row, column=column).value
        if value is not None:
            return value
        coordinate = worksheet.cell(row=row, column=column).coordinate
        for merged_range in worksheet.merged_cells.ranges:
            if coordinate in merged_range:
                return worksheet.cell(
                    row=merged_range.min_row,
                    column=merged_range.min_col,
                ).value
        return None

    def extract_sow(self, year_group: str) -> list[DepartmentWeek]:
        if not self.sow_path.is_file():
            raise FileNotFoundError(self.sow_path)
        config = SOW_YEAR_CONFIG.get(year_group)
        if not config:
            return []

        workbook = self.openpyxl.load_workbook(
            self.sow_path,
            data_only=True,
            read_only=False,
        )
        worksheet = workbook[config["worksheet"]]
        columns = config["columns"]
        column_numbers = {
            key: self.openpyxl.utils.column_index_from_string(column)
            for key, column in columns.items()
        }
        weeks: list[DepartmentWeek] = []
        current_week: date | None = None

        for row in range(2, worksheet.max_row + 1):
            week_value = self.as_date(self.merged_value(worksheet, row, 1))
            if week_value:
                current_week = week_value

            def cell(key: str) -> str | None:
                column = column_numbers.get(key)
                return self.clean(self.merged_value(worksheet, row, column)) if column else None

            topic = cell("topic")
            subtopic = cell("subtopic")
            content = cell("content")
            notes = cell("notes")
            assessment = cell("assessment")
            if not any((topic, subtopic, content, notes, assessment)):
                continue

            combined_text = " ".join(
                value for value in (content, notes, assessment) if value
            )
            specification_references = sorted(
                set(re.findall(r"\b\d+\.\d+[A-Za-z]?\b", combined_text))
            )

            weeks.append(
                DepartmentWeek(
                    week_commencing=current_week,
                    departmental_week_number=self.clean(
                        self.merged_value(worksheet, row, 2)
                    ),
                    year_group=year_group,
                    topic=topic,
                    subtopic=subtopic,
                    expected_curriculum_content=content,
                    specification_references=specification_references,
                    assessment_requirements=assessment,
                    departmental_deadlines=None,
                    practical_requirements=None,
                    class_specific_instructions=None,
                    additional_notes=notes,
                    source_worksheet=config["worksheet"],
                    source_row=row,
                )
            )

        return weeks

    def extract_retrieval_suggestions(self, year_group: str | None) -> list[RetrievalSuggestion]:
        workbook = self.openpyxl.load_workbook(
            self.sow_path,
            data_only=True,
            read_only=False,
        )
        if RETRIEVAL_WORKSHEET not in workbook.sheetnames:
            return []
        worksheet = workbook[RETRIEVAL_WORKSHEET]
        suggestions: list[RetrievalSuggestion] = []
        for row in range(2, worksheet.max_row + 1):
            values = [self.clean(cell.value) for cell in worksheet[row]]
            nonempty = [value for value in values if value]
            if not nonempty:
                continue
            suggestions.append(
                RetrievalSuggestion(
                    year_group=year_group,
                    current_topic=values[0] if values else None,
                    previous_topic=values[1] if len(values) > 1 else None,
                    suggestion=" | ".join(nonempty),
                    source_worksheet=RETRIEVAL_WORKSHEET,
                    source_row=row,
                )
            )
        return suggestions

    @staticmethod
    def booklet_references(
        booklet_id: str,
        source_file: str,
        analysis: dict[str, Any],
    ) -> list[BookletReference]:
        references: list[BookletReference] = []
        for section in analysis.get("sections", []):
            section_id = section.get("id")
            for element in section.get("elements", []):
                element_id = element.get("id")
                pages = element.get("pdf_page_numbers", [])
                references.append(
                    BookletReference(
                        booklet_id=booklet_id,
                        source_file=source_file,
                        title=analysis.get("title"),
                        section_id=section_id,
                        element_id=element_id,
                        question_id=None,
                        pdf_page_numbers=pages,
                        qualified_id=f"{booklet_id}:{element_id}",
                    )
                )
                for question in element.get("questions", []):
                    question_id = question.get("id")
                    references.append(
                        BookletReference(
                            booklet_id=booklet_id,
                            source_file=source_file,
                            title=analysis.get("title"),
                            section_id=section_id,
                            element_id=element_id,
                            question_id=question_id,
                            pdf_page_numbers=question.get("pdf_page_numbers", pages),
                            qualified_id=f"{booklet_id}:{question_id}",
                        )
                    )
        return references

