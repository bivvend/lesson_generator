import json
from pathlib import Path
from typing import Any

from .booklet_display import resolve_booklet_references
from .lesson_visuals import rank_visuals, terms
from .booklet_visuals import merge_booklet_visuals
from .planning_models import TopicLessonPlan
from .booklet_planning import is_student_element
from .config import BOOKLET_PDF_PAGE_FALLBACK

from .powerpoint_generation_models import LessonContext


class LessonContextBuilder:
    def __init__(
        self,
        planning_context_path: Path,
        lesson_plan_path: Path,
        catalogue_path: Path,
        booklet_paths: list[Path],
        specification_path: Path | None = None,
        visual_regions: dict | None = None,
    ):
        self.planning_context_path = Path(planning_context_path).resolve()
        self.lesson_plan_path = Path(lesson_plan_path).resolve()
        self.catalogue_path = Path(catalogue_path).resolve()
        self.booklet_paths = [Path(path).resolve() for path in booklet_paths]
        self.visual_regions = visual_regions
        self.specification_path = (
            Path(specification_path).resolve() if specification_path else None
        )

    @staticmethod
    def load(path: Path) -> dict[str, Any]:
        if not path.is_file():
            raise FileNotFoundError(path)
        return json.loads(path.read_text(encoding="utf-8"))

    @staticmethod
    def select_text_resources(catalogue, lesson, booklet_refs, specification_refs, visual_slide_ids):
        """Rank teaching snippets even when their source slide has no reusable picture."""
        titles = {row["slide_id"]: row.get("title") or "" for row in catalogue.get("slides", [])}
        mapped = {
            row["slide_id"]
            for group in ("visual_resources", "whole_slide_resources")
            for row in catalogue.get(group, [])
            if booklet_refs.intersection(row.get("booklet_references", []))
            or specification_refs.intersection(row.get("specification_references", []))
        }
        focus = terms(" ".join([lesson["lesson_title"], *lesson["learning_objectives"]]))
        activities = [terms(f"{a['title']} {a['description']}") for a in lesson["activities"]]
        ranked = []
        for row in catalogue.get("text_resources", []):
            slide_id = row["slide_id"]
            text = (row.get("normalised_markdown") or row.get("original_text") or "").strip()
            words = terms(text)
            if len(words) < 3 or {"password", "username"}.intersection(words):
                continue
            local = max((len(words & activity) for activity in activities), default=0)
            topical = len(words & focus)
            title_match = len(terms(titles.get(slide_id, "")) & focus)
            if slide_id not in mapped | visual_slide_ids and max(local, topical + title_match) < 3:
                continue
            score = 2 * topical + local + title_match + 3 * (slide_id in mapped)
            ranked.append((score, row["resource_id"], slide_id, text))
        snippets, seen, per_slide = [], set(), {}
        for _, resource_id, slide_id, text in sorted(ranked, key=lambda entry: (-entry[0], entry[1])):
            key = " ".join(text.casefold().split())
            if key in seen or per_slide.get(slide_id, 0) >= 2:
                continue
            seen.add(key)
            per_slide[slide_id] = per_slide.get(slide_id, 0) + 1
            snippets.append({"resource_id": resource_id, "slide_id": slide_id,
                             "source_title": titles.get(slide_id, ""), "text": text[:600]})
            if len(snippets) == 12:
                break
        return snippets

    @staticmethod
    def _compact_lesson(lesson: dict[str, Any]) -> dict[str, Any]:
        return {
            "lesson_slot_id": lesson.get("lesson_slot_id"),
            "lesson_title": lesson.get("lesson_title"),
            "learning_objectives": lesson.get("learning_objectives", []),
            "specification_references": lesson.get("specification_references", []),
        }

    def select_lesson(
        self,
        plan: dict[str, Any],
        lesson_identifier: str,
    ) -> tuple[int, dict[str, Any]]:
        lessons = plan.get("planned_lessons", [])
        if lesson_identifier.isdigit():
            number = int(lesson_identifier)
            if 1 <= number <= len(lessons):
                return number - 1, lessons[number - 1]
            for index, lesson in enumerate(lessons):
                if str(lesson.get("lesson_number")) == lesson_identifier:
                    return index, lesson
        for index, lesson in enumerate(lessons):
            if str(lesson.get("lesson_slot_id")) == lesson_identifier:
                return index, lesson
        raise ValueError(
            f"Lesson {lesson_identifier!r} was not found in {self.lesson_plan_path}"
        )

    def build_catalogue(self) -> dict[str, Any]:
        """Load the PowerPoint catalogue with booklet visuals added."""
        catalogue = self.load(self.catalogue_path)
        analyses: dict[str, tuple[dict[str, Any], Path]] = {}
        for path in self.booklet_paths:
            booklet_id = path.parent.name
            analyses[booklet_id] = (self.load(path), path.parent)
        return merge_booklet_visuals(catalogue, analyses)

    def build(self, lesson_identifier: str) -> LessonContext:
        planning = self.load(self.planning_context_path)
        plan = TopicLessonPlan.model_validate(self.load(self.lesson_plan_path)).model_dump(mode="json")
        catalogue = self.build_catalogue()
        index, lesson = self.select_lesson(plan, lesson_identifier)

        class_name = plan.get("class_name", planning.get("class_name", ""))
        year_group = plan.get("year_group", planning.get("year_group"))
        topic = plan.get("topic", planning.get("topic", ""))
        slots = {
            slot["slot_id"]: slot for slot in planning.get("lesson_slots", [])
        }
        slot = slots.get(lesson["lesson_slot_id"])
        if slot is None:
            raise ValueError(f"Lesson slot is missing: {lesson['lesson_slot_id']}")

        booklet_analyses = {
            item.get("booklet_id"): item.get("analysis", {})
            for item in planning.get("booklet_analyses", [])
        }
        for path in self.booklet_paths:
            booklet_id = path.parent.name
            booklet_analyses.setdefault(booklet_id, self.load(path))

        booklet_refs: set[str] = set()
        specification_refs = set(lesson.get("specification_references", []))
        for activity in lesson.get("activities", []):
            booklet_refs.update(activity["element_ids"] + activity["question_ids"])
        homework_task = lesson.get("homework_task")
        if homework_task:
            booklet_refs.update(homework_task["element_ids"] + homework_task["question_ids"])

        relevant_booklet_content: list[dict[str, Any]] = []
        resolved_booklet_references = resolve_booklet_references(
            booklet_analyses, pdf_fallback=BOOKLET_PDF_PAGE_FALLBACK
        )
        available_booklet_refs: set[str] = set()
        for booklet_id, analysis in booklet_analyses.items():
            for section in analysis.get("sections", []):
                for element in section.get("elements", []):
                    qualified_element = f"{booklet_id}:{element.get('id')}"
                    available_booklet_refs.add(qualified_element)
                    matching = qualified_element in booklet_refs
                    element_questions = element.get("questions", [])
                    has_assigned_questions = any(
                        f"{booklet_id}:{question['id']}" in booklet_refs for question in element_questions
                    )
                    questions = []
                    for question in element_questions:
                        # Question IDs from booklet analysis already include
                        # their section/element prefix, e.g. S002-E004-Q008.
                        # Keep the same canonical form as planning_extractors.
                        qualified_question = f"{booklet_id}:{question.get('id')}"
                        available_booklet_refs.add(qualified_question)
                        if qualified_question in booklet_refs:
                            matching = True
                            questions.append(question)
                        elif qualified_element in booklet_refs and not has_assigned_questions:
                            # Keep context for whole-element tasks, but don't
                            # expand an explicitly assigned subset.
                            questions.append(question)
                    if matching:
                        relevant_booklet_content.append({
                            "booklet_id": booklet_id,
                            "section_id": section.get("id"),
                            "standalone_activity": is_student_element(element),
                            "element": {
                                key: value for key, value in element.items()
                                if key in {
                                    "id", "title", "description", "content_markdown",
                                    "student_task", "key_concepts", "key_vocabulary",
                                    "pdf_page_numbers",
                                }
                            },
                            "questions": questions,
                        })

        spec_data = planning.get("specification_analysis")
        if spec_data is None and self.specification_path and self.specification_path.is_file():
            spec_data = self.load(self.specification_path)
        relevant_specification_points = [
            point for point in (spec_data or {}).get("points", [])
            if point.get("reference") in specification_refs
        ]

        selected_visuals, visual_retrieval = rank_visuals(
            catalogue, lesson, topic, booklet_refs, relevant_booklet_content, self.visual_regions
        )
        selected_whole_slides = []
        relevant_slide_ids = {resource["slide_id"] for resource in selected_visuals}
        for resource in catalogue.get("whole_slide_resources", []):
            if (
                booklet_refs.intersection(resource.get("booklet_references", []))
                or specification_refs.intersection(resource.get("specification_references", []))
            ):
                selected_whole_slides.append(resource)
                relevant_slide_ids.add(resource.get("slide_id"))

        relevant_text_resources = self.select_text_resources(
            catalogue, lesson, booklet_refs, specification_refs, relevant_slide_ids,
        )

        slot_date = slot.get("lesson_date")
        departmental = [
            week for week in planning.get("departmental_weeks", [])
            if (week.get("topic") or "").casefold() == topic.casefold()
            or not topic
        ]
        retrieval = [
            suggestion for suggestion in planning.get("retrieval_suggestions", [])
            if suggestion.get("year_group") in {None, year_group}
        ]
        lessons = plan.get("planned_lessons", [])
        return LessonContext(
            class_name=class_name,
            year_group=year_group,
            topic=topic,
            lesson_slot_id=lesson["lesson_slot_id"],
            lesson_title=lesson.get("lesson_title", ""),
            lesson_slot=slot,
            learning_objectives=lesson.get("learning_objectives", []),
            activities=lesson.get("activities", []),
            required_equipment=lesson["required_equipment"],
            collect_booklets=lesson["collect_booklets"],
            return_booklets=lesson["return_booklets"],
            homework_task=homework_task,
            assessment=lesson.get("assessment"),
            teacher_notes=lesson.get("teacher_notes"),
            teacher_planning_instructions=planning.get(
                "teacher_planning_instructions", []
            ),
            departmental_context=departmental,
            retrieval_requirements=retrieval,
            preceding_lesson=(
                self._compact_lesson(lessons[index - 1]) if index > 0 else None
            ),
            following_lesson=(
                self._compact_lesson(lessons[index + 1])
                if index + 1 < len(lessons) else None
            ),
            booklet_references=sorted(booklet_refs),
            available_booklet_references=sorted(available_booklet_refs),
            resolved_booklet_references=resolved_booklet_references,
            specification_references=sorted(specification_refs),
            relevant_booklet_content=relevant_booklet_content,
            relevant_specification_points=relevant_specification_points,
            relevant_text_resources=relevant_text_resources,
            relevant_visual_resources=selected_visuals,
            visual_retrieval=visual_retrieval,
            relevant_whole_slide_resources=selected_whole_slides,
            source_paths={
                "planning_context": str(self.planning_context_path),
                "lesson_plan": str(self.lesson_plan_path),
                "resource_catalogue": str(self.catalogue_path),
                "specification_analysis": (
                    str(self.specification_path) if self.specification_path else None
                ),
            },
        )
