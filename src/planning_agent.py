import hashlib
import json
from datetime import date
from pathlib import Path
from typing import Any

from openai import OpenAI
from openai.lib._parsing import type_to_response_format_param
from pydantic import ValidationError

from .booklet_planning import inventory, review_plan
from .config import MODEL, PROJECT_ROOT
from .planning_config import ADMINISTRATION_MINUTES, DISMISSAL_MINUTES, MAX_HOMEWORK_MINUTES
from .planning_extractors import PlanningExtractor
from .planning_models import PlanningContext, TopicLessonPlan
from .planning_prompts import PLANNING_PROMPT
from .planner_requirements import requirements_for_slot


class PlanningAgent:
    def __init__(self, extractor: PlanningExtractor):
        self.extractor = extractor

    @staticmethod
    def load_json(path: Path) -> dict[str, Any]:
        return json.loads(path.read_text(encoding="utf-8"))

    @staticmethod
    def file_hash(path: Path) -> str:
        return hashlib.sha256(path.read_bytes()).hexdigest()

    def build_context(
        self,
        class_name: str,
        topic: str | None,
        booklet_analysis_paths: list[Path],
        specification_analysis_path: Path | None = None,
        planning_instructions: list[str] | None = None,
    ) -> PlanningContext:
        slots = self.extractor.extract_personal_planner(class_name, topic)
        year_group = PlanningExtractor.year_group(class_name)
        departmental_weeks = (
            self.extractor.extract_sow(year_group)
            if year_group else []
        )
        retrieval = self.extractor.extract_retrieval_suggestions(year_group)
        booklet_analyses: list[dict[str, Any]] = []
        booklet_references = []
        warnings: list[str] = []

        for analysis_path in booklet_analysis_paths:
            analysis_path = Path(analysis_path).resolve()
            analysis = self.load_json(analysis_path)
            booklet_id = analysis_path.parent.name
            source_file = analysis_path.name
            booklet_analyses.append(
                {
                    "booklet_id": booklet_id,
                    "source_file": source_file,
                    "analysis": analysis,
                }
            )
            booklet_references.extend(
                self.extractor.booklet_references(
                    booklet_id,
                    source_file,
                    analysis,
                )
            )

        specification_analysis = None
        specification_requirements: list[str] = []
        if specification_analysis_path:
            specification_analysis_path = Path(
                specification_analysis_path
            ).resolve()
            if specification_analysis_path.is_file():
                specification_analysis = self.load_json(
                    specification_analysis_path
                )
                specification_requirements = [
                    point.get("reference", "")
                    for point in specification_analysis.get("points", [])
                    if point.get("reference")
                ]
            else:
                warnings.append(f"Requested specification analysis file is missing: {specification_analysis_path}")

        if not departmental_weeks:
            warnings.append(
                f"No configured departmental SoW rows found for {year_group}."
            )
        if not booklet_analyses:
            warnings.append("No booklet analyses supplied.")
        if not any(slot.available for slot in slots):
            warnings.append("No available lesson slots matched the request.")

        slot_dates = [
            slot.lesson_date for slot in slots
            if slot.lesson_date
        ]
        if slot_dates and departmental_weeks:
            lower_bound = min(slot_dates).toordinal() - 7
            upper_bound = max(slot_dates).toordinal() + 7
            before_filter = len(departmental_weeks)
            departmental_weeks = [
                week for week in departmental_weeks
                if (
                    week.week_commencing is None
                    or lower_bound <= week.week_commencing.toordinal() <= upper_bound
                )
            ]
            if not departmental_weeks and before_filter:
                warnings.append(
                    "No departmental SoW weeks overlap the planner dates; "
                    "the sources may be out of sync."
                )

        available_dates = [
            slot.lesson_date for slot in slots
            if slot.available and slot.lesson_date
        ]
        return PlanningContext(
            class_name=class_name,
            year_group=year_group,
            topic=topic,
            start_date=min(available_dates) if available_dates else None,
            end_date=max(available_dates) if available_dates else None,
            lesson_slots=slots,
            departmental_weeks=departmental_weeks,
            retrieval_suggestions=retrieval,
            booklet_analyses=booklet_analyses,
            booklet_references=booklet_references,
            specification_analysis=specification_analysis,
            specification_coverage_requirements=specification_requirements,
            teacher_planning_instructions=planning_instructions or [],
            warnings=warnings,
        )

    @staticmethod
    def validate_plan(
        plan: TopicLessonPlan,
        context: PlanningContext,
    ) -> list[str]:
        warnings: list[str] = []
        slots = {slot.slot_id: slot for slot in context.lesson_slots}
        used_slots: set[str] = set()
        element_ids = {
            reference.qualified_id
            for reference in context.booklet_references
            if reference.element_id and not reference.question_id
        }
        question_ids = {
            reference.qualified_id
            for reference in context.booklet_references
            if reference.question_id
        }
        known_specification_references = set(
            context.specification_coverage_requirements
        )
        for week in context.departmental_weeks:
            known_specification_references.update(
                week.specification_references
            )

        for lesson in plan.planned_lessons:
            slot = slots.get(lesson.lesson_slot_id)
            if not slot:
                warnings.append(
                    f"Unknown lesson slot: {lesson.lesson_slot_id}"
                )
                continue
            if lesson.lesson_slot_id in used_slots:
                warnings.append(
                    f"Duplicate lesson slot: {lesson.lesson_slot_id}"
                )
            used_slots.add(lesson.lesson_slot_id)
            if not slot.available:
                warnings.append(
                    f"Unavailable lesson slot used: {lesson.lesson_slot_id}"
                )

            activity_minutes = sum(
                activity.estimated_duration_minutes
                for activity in lesson.activities
            )
            allowed = max(0, slot.duration_minutes - ADMINISTRATION_MINUTES)
            if activity_minutes > allowed:
                warnings.append(
                    f"Activities exceed {lesson.lesson_slot_id}: "
                    f"{activity_minutes} > {allowed} minutes"
                )

            for activity in lesson.activities:
                for element_id in activity.element_ids:
                    if ":" not in element_id:
                        warnings.append(
                            f"Unqualified element reference: {element_id}"
                        )
                    elif element_id not in element_ids:
                        warnings.append(
                            f"Unknown element reference: {element_id}"
                        )
                for question_id in activity.question_ids:
                    if ":" not in question_id:
                        warnings.append(
                            f"Unqualified question reference: {question_id}"
                        )
                    elif question_id not in question_ids:
                        warnings.append(
                            f"Unknown question reference: {question_id}"
                        )

            for reference in lesson.specification_references:
                if (
                    known_specification_references
                    and reference not in known_specification_references
                ):
                    warnings.append(
                        f"Unknown specification reference: {reference}"
                    )

        for reference in plan.uncovered_specification_references:
            if (
                known_specification_references
                and reference not in known_specification_references
            ):
                warnings.append(
                    f"Unknown uncovered specification reference: {reference}"
                )

        return warnings

    def save_context(
        self,
        context: PlanningContext,
        output_dir: Path,
        metadata: dict[str, Any],
    ) -> None:
        output_dir.mkdir(parents=True, exist_ok=True)
        (output_dir / "planning_context.json").write_text(
            context.model_dump_json(indent=2),
            encoding="utf-8",
        )
        (output_dir / "metadata.json").write_text(
            json.dumps(metadata, indent=2, default=str),
            encoding="utf-8",
        )

    def create_plan(
        self,
        context: PlanningContext,
    ) -> tuple[TopicLessonPlan, list[str], list[Any]]:
        response_format = type_to_response_format_param(
            TopicLessonPlan
        )["json_schema"]
        items, citations = inventory(context)
        payload = context.model_dump(mode="json", exclude={"booklet_analyses"})
        payload["planner_requirements_by_slot"] = {
            slot.slot_id: requirements_for_slot(slot) for slot in context.lesson_slots if slot.available
        }
        payload["booklet_inventory"] = [
            {"id": ref, **item, "citation": citations[ref]["display_reference"]}
            for ref, item in items.items()
        ]
        payload["timing"] = {
            "dismissal_minutes_each_lesson": DISMISSAL_MINUTES,
            "administration_minutes_each_lesson": ADMINISTRATION_MINUTES,
            "homework_minutes_limit": MAX_HOMEWORK_MINUTES,
            "available_lessons": sum(slot.available for slot in context.lesson_slots),
            "available_activity_minutes": sum(max(0, slot.duration_minutes - DISMISSAL_MINUTES - ADMINISTRATION_MINUTES)
                                              for slot in context.lesson_slots if slot.available),
        }
        style = (PROJECT_ROOT / "prompts" / "lesson_planning_style.txt").read_text(encoding="utf-8")
        messages = [{"role": "user", "content": json.dumps(payload, ensure_ascii=False)}]
        client = OpenAI()
        responses = []
        for attempt in range(2):
            response = client.responses.create(
                model=MODEL,
                instructions=PLANNING_PROMPT + "\n\n" + style,
                input=messages,
                text={"format": {"type": "json_schema", "strict": True,
                                 "name": response_format["name"], "schema": response_format["schema"]}},
                max_output_tokens=24000,
                store=False,
            )
            responses.append(response)
            if response.status != "completed":
                raise RuntimeError(f"Lesson planning incomplete: {response.incomplete_details}")
            try:
                plan = TopicLessonPlan.model_validate_json(response.output_text)
            except ValidationError as exc:
                raise RuntimeError("The lesson planner returned invalid structured output.") from exc

            plan.booklet_first = True
            plan.enforce_planner_requirements = True
            review = review_plan(plan, context)
            if not review["errors"] or attempt == 1:
                warnings = list(dict.fromkeys(self.validate_plan(plan, context) + review["warnings"]))
                plan.warnings = list(dict.fromkeys(plan.warnings + warnings))
                return plan, warnings, responses

            print(f"Draft has {len(review['errors'])} hard validation errors; requesting one targeted correction.", flush=True)
            messages.extend([
                {"role": "assistant", "content": response.output_text},
                {"role": "user", "content": (
                    "Return the complete corrected topic plan. Fix every hard validation error below. "
                    "Preserve valid allocations, workbook instructions, and timetable slots. Where an item "
                    "is both assigned and omitted, decide which is actually intended; do not claim both. "
                    "Do not change unrelated parts of the plan.\n"
                    + "\n".join(f"- {error}" for error in review["errors"])
                )},
            ])

