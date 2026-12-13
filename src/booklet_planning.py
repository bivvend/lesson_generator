import json
import re
from collections import defaultdict
from pathlib import Path

from .booklet_display import format_booklet_group, resolve_booklet_references
from .planner_requirements import no_homework, workbook_entries
from .planning_config import (
    ADMINISTRATION_MINUTES, DISMISSAL_MINUTES, MAX_HOMEWORK_MINUTES,
    MINUTES_PER_MARK, QUESTION_MINUTES,
)


def is_student_element(element):
    """An element with questions only counts separately if it also specifies a task."""
    kind = element["element_type"]
    task = element.get("student_task") or ""
    separate = kind == "practical" and bool(re.search(r"\b(?:perform|carry out|plot|record)\b", task, re.I))
    separate |= "checklist" in task.lower()
    return bool(task and (not element.get("questions") or separate) and not (
        kind == "summary" and task.lower().startswith("use the page for notes")
    ))


def inventory(context):
    analyses = {item["booklet_id"]: item["analysis"] for item in context.booklet_analyses}
    citations = resolve_booklet_references(analyses, pdf_fallback=True)
    items = {}
    for booklet, analysis in analyses.items():
        for section in analysis.get("sections", []):
            for element in section.get("elements", []):
                kind = element["element_type"]
                task = element.get("student_task") or ""
                questions = element.get("questions") or []
                for item in ([element] if is_student_element(element) else []) + questions:
                    ref = f"{booklet}:{item['id']}"
                    question = item is not element
                    minutes = max(QUESTION_MINUTES, (item.get("marks") or 0) * MINUTES_PER_MARK) if question else 5
                    if question and kind == "exam_question" and item.get("marks"):
                        minutes = max(1, item["marks"] * MINUTES_PER_MARK)
                    label = item.get("question_number") if question else task
                    optional = bool(re.search(r"^\s*optional\b", label or "", re.I)) or bool(item.get("optional"))
                    optional |= not question and bool(re.match(r"optional\b", element.get("description") or "", re.I))
                    items[ref] = {
                        "section": section["title"], "element": f"{booklet}:{element['id']}",
                        "kind": kind, "question": question, "optional": optional, "label": label,
                        "minutes": minutes,
                        "wording": item.get("question_markdown") if question else task,
                        "marks": item.get("marks"), "mark_scheme_available": bool(item.get("mark_scheme")),
                    }
    return items, citations


def lesson_budget(slot):
    return max(0, slot.duration_minutes - ADMINISTRATION_MINUTES - DISMISSAL_MINUTES)


def review_plan(plan, context):
    """Check the plan shared by planning and PowerPoint generation."""
    items, citations = inventory(context)
    references = {ref.qualified_id: ref for ref in context.booklet_references}
    slots = {slot.slot_id: slot for slot in context.lesson_slots}
    errors, warnings, homework = [], [], []
    placements = defaultdict(list)
    seen, covered_spec = set(), set()
    previous_date = None
    held = False
    collection_date = None
    outstanding_homework = []

    def assign(lesson, task, category, complete, activity_id=None):
        for field, is_question in (("element_ids", False), ("question_ids", True)):
            for ref in dict.fromkeys(getattr(task, field)):
                source = references.get(ref)
                if ref not in citations or (source and bool(source.question_id) != is_question):
                    errors.append(f"{lesson.lesson_slot_id}: invalid booklet reference {ref} in {field}.")
                elif ref in items:
                    placements[ref].append({
                        "lesson_slot_id": lesson.lesson_slot_id, "category": category,
                        "pupils_complete": complete, "activity_id": activity_id,
                    })

    if not plan.planned_lessons:
        errors.append("The plan has no lessons.")
    if plan.class_name != context.class_name or (context.topic and plan.topic.casefold() != context.topic.casefold()):
        errors.append("The plan class or topic does not match its planning context.")

    for lesson in plan.planned_lessons:
        slot = slots.get(lesson.lesson_slot_id)
        if not slot or not slot.available or lesson.lesson_slot_id in seen:
            errors.append(f"Invalid, unavailable or repeated lesson slot: {lesson.lesson_slot_id}.")
            continue
        seen.add(lesson.lesson_slot_id)
        if previous_date and slot.lesson_date and slot.lesson_date < previous_date:
            errors.append(f"{slot.lesson_date}: lessons are not in timetable order.")
        previous_date = slot.lesson_date or previous_date
        covered_spec.update(lesson.specification_references)
        if lesson.return_booklets:
            if not held:
                warnings.append(f"{slot.lesson_date}: return has no preceding booklet collection.")
            if collection_date and slot.lesson_date and (slot.lesson_date - collection_date).days <= 1:
                errors.append(f"{slot.lesson_date}: books returned before marking time has elapsed.")
            held = False

        budget = lesson_budget(slot)
        used = sum(activity.estimated_duration_minutes for activity in lesson.activities)
        if used > budget:
            errors.append(f"{slot.lesson_date}: {used} activity minutes exceed the {budget}-minute budget.")
        activity_ids = set()
        for activity in lesson.activities:
            if activity.activity_id in activity_ids or activity.estimated_duration_minutes <= 0:
                errors.append(f"{slot.lesson_date}: duplicate activity ID or invalid duration: {activity.activity_id}.")
            activity_ids.add(activity.activity_id)
            if held and activity.pupils_complete and (activity.question_ids or activity.element_ids):
                errors.append(f"{slot.lesson_date}: classwork needs booklets before their return.")
            assign(lesson, activity, activity.activity_type, activity.pupils_complete, activity.activity_id)

        if lesson.collect_booklets:
            if held:
                errors.append(f"{slot.lesson_date}: books collected again before return.")
            if any(not due or not slot.lesson_date or due > slot.lesson_date for due in outstanding_homework):
                errors.append(f"{slot.lesson_date}: collection interrupts outstanding booklet homework.")
            held, collection_date = True, slot.lesson_date

        task = lesson.homework_task
        if not task:
            continue
        if no_homework(slot.homework_to_set):
            errors.append(f"{slot.lesson_date}: the workbook explicitly says not to set homework.")
        due_slot = slots.get(task.due_slot_id) if task.due_slot_id else None
        due_date = task.due_date or (due_slot.lesson_date if due_slot else None)
        if ((task.due_slot_id and (not due_slot or not due_slot.available))
            or (due_date and slot.lesson_date and due_date <= slot.lesson_date)
            or (task.estimated_minutes is not None and task.estimated_minutes <= 0)):
            errors.append(f"{slot.lesson_date}: invalid homework deadline or duration.")
        uses_booklet = task.requires_booklet or task.element_ids or task.question_ids
        if uses_booklet and not task.alternative_copy:
            if held:
                errors.append(f"{slot.lesson_date}: homework needs a collected booklet.")
            outstanding_homework.append(due_date)
        if task.estimated_minutes is None:
            warnings.append(f"{slot.lesson_date}: homework has no time estimate.")
        elif task.estimated_minutes > MAX_HOMEWORK_MINUTES:
            warnings.append(f"{slot.lesson_date}: homework exceeds the suggested time budget.")
        assign(lesson, task, "homework", True)
        homework.append({"lesson_slot_id": lesson.lesson_slot_id, **task.model_dump(mode="json")})

    if held:
        warnings.append("Booklets are still held at the end of the sequence.")
    if context.specification_coverage_requirements:
        missing_spec = set(context.specification_coverage_requirements) - covered_spec
        if missing_spec:
            warnings.append("Uncovered specification references: " + ", ".join(sorted(missing_spec)))
    else:
        warnings.append("No structured specification supplied; curriculum coverage has not been independently verified.")

    rows = [{
        **item, "id": ref, "booklet_title": citations[ref]["booklet_title"],
        "printed_pages": citations[ref]["printed_pages"], "allocations": placements[ref],
        "status": "allocated" if any(p["pupils_complete"] for p in placements[ref]) else "unallocated",
    } for ref, item in items.items()]
    required = [row for row in rows if not row["optional"]]
    unallocated = [row for row in rows if row["status"] == "unallocated"]
    unallocated_required = [row for row in unallocated if not row["optional"]]
    completed = len(required) - len(unallocated_required)
    if unallocated_required:
        warnings.append(f"{len(unallocated_required)} required booklet items are not planned for pupil completion.")
    questions = [row for row in rows if row["question"]]
    summary = {
        "required_items": len(required), "planned_required_items": completed,
        "planned_completion_percent": round(100 * completed / len(required), 1) if required else None,
        "total_questions": len(questions), "optional_items": len(rows) - len(required),
        "unallocated_questions": sum(row["question"] for row in unallocated),
        "questions_homework": sum(any(p["category"] == "homework" for p in row["allocations"]) for row in questions),
        "questions_classwork": sum(any(p["category"] != "homework" and p["pupils_complete"]
                                      for p in row["allocations"]) for row in questions),
    }
    return {"summary": summary, "items": rows, "unallocated": unallocated, "homework": homework,
            "errors": list(dict.fromkeys(errors)), "warnings": list(dict.fromkeys(warnings))}


def write_reviews(plan, context, output: Path, *, report):
    for name, data in {
        "booklet_coverage": report, "homework_summary": report["homework"],
        "planning_validation": {key: report[key] for key in ("errors", "warnings")},
    }.items():
        (output / f"{name}.json").write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    _, citations = inventory(context)
    slots = {slot.slot_id: slot for slot in context.lesson_slots}
    topic = [f"# {plan.topic} — {plan.class_name}", "", "Planned coverage, not recorded pupil completion.", ""]
    topic.extend(f"- {key.replace('_', ' ').capitalize()}: {value}" for key, value in report["summary"].items())
    for index, lesson in enumerate(plan.planned_lessons, start=1):
        slot = slots.get(lesson.lesson_slot_id)
        if not slot:
            continue
        lines = [f"## Lesson {index}: {lesson.lesson_title} ({slot.lesson_date})", "",
                 f"{slot.duration_minutes} scheduled minutes; {lesson_budget(slot)} available for activities.", "", "**Objectives:** " + "; ".join(lesson.learning_objectives), ""]
        sections = {row["section"] for row in report["items"] if any(
            p["lesson_slot_id"] == lesson.lesson_slot_id for p in row["allocations"]
        )}
        lines.extend(["**Booklet sections:** " + ("; ".join(sorted(sections)) or "None"), ""])
        for a in lesson.activities:
            natural = format_booklet_group(a.question_ids or a.element_ids, citations)
            lines.append(f"- {a.estimated_duration_minutes} min — {a.title}: {a.description}" + (f" ({natural})" if natural else ""))
        task = lesson.homework_task
        lines.extend(["", "**Homework:** " + (task.description if task else "None")])
        if task:
            natural = format_booklet_group(task.question_ids or task.element_ids, citations)
            due_slot = slots.get(task.due_slot_id)
            due = task.due_date or (due_slot.lesson_date if due_slot else None)
            timing = f"{task.estimated_minutes} min" if task.estimated_minutes is not None else "Time not estimated"
            lines.append(f"{timing}; due {due or 'to confirm'}. {natural}".rstrip())
        lines.extend(["", f"**Booklets:** {'collect at end. ' if lesson.collect_booklets else ''}{'return at start.' if lesson.return_booklets else ''}"
                      if lesson.collect_booklets or lesson.return_booklets else "**Booklets:** no collection or return.",
                      "", "**Equipment:** " + ("; ".join(
                          "Student booklet" if equipment in {ref.split(":", 1)[0] for ref in citations} else equipment
                          for equipment in lesson.required_equipment
                      ) or "None specified"), ""])
        if lesson.teacher_notes:
            lines.extend(["**Teacher notes:** " + lesson.teacher_notes, ""])
        entries = workbook_entries(slot)
        if entries:
            lines.extend(["**Teacher’s workbook entries:**", ""])
            lines.extend(f"- {label}: {text}" for label, text in entries.items())
            lines.append("")
        lines.extend(f"- {w}" for w in report["warnings"] if w.startswith(str(slot.lesson_date)))
        (output / f"lesson_{index:02d}.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
        topic.extend(["", *lines])
    topic.extend(["", "## Items still to plan", ""])
    for row in report["unallocated"]:
        topic.append(f"- {format_booklet_group([row['id']], citations)} — {row['section']}")
    topic.extend(["", "## Planning review", ""])
    topic.extend(f"- {message}" for message in plan.departures_from_sow + plan.warnings + report["errors"] + report["warnings"])
    (output / "topic_plan.md").write_text("\n".join(topic) + "\n", encoding="utf-8")
    return report
