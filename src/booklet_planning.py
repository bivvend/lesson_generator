import json
import re
from collections import Counter, defaultdict
from pathlib import Path

from .booklet_display import format_booklet_group, resolve_booklet_references
from .planner_requirements import no_homework, requirements_for_slot, validate_planner_requirements
from .planning_config import (
    ADMINISTRATION_MINUTES, DISMISSAL_MINUTES, MAX_HOMEWORK_MINUTES,
    MINUTES_PER_MARK, QUESTION_MINUTES,
)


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
                # A question container is not a second task; practical work and
                # separately identified tables/checklists are exceptions.
                separate = kind == "practical" and bool(re.search(r"\b(?:perform|carry out|plot|record)\b", task, re.I))
                separate |= "checklist" in task.lower()
                student_element = task and (not questions or separate) and not (
                    kind == "summary" and task.lower().startswith("use the page for notes")
                )
                for item in ([element] if student_element else []) + questions:
                    ref = f"{booklet}:{item['id']}"
                    question = item is not element
                    minutes = max(QUESTION_MINUTES, (item.get("marks") or 0) * MINUTES_PER_MARK) if question else 5
                    if question and kind == "exam_question" and item.get("marks"):
                        minutes = max(1, item["marks"] * MINUTES_PER_MARK)
                    label = item.get("question_number") if question else task
                    optional = bool(re.search(r"^\s*optional\b", label or "", re.I)) or bool(item.get("optional"))
                    optional |= not question and bool(re.match(r"optional\b", element.get("description") or "", re.I))
                    root = re.match(r"(?:Q(?:uestion)?\s*)?(\d+)(?:[.(]|[a-z])", label or "", re.I)
                    items[ref] = {
                        "section": section["title"], "element": f"{booklet}:{element['id']}",
                        "kind": kind, "question": question, "optional": optional, "label": label,
                        "minutes": minutes, "exam_set": root[1] if root and kind == "exam_question" else None,
                        "wording": item.get("question_markdown") if question else task,
                        "marks": item.get("marks"), "mark_scheme_available": bool(item.get("mark_scheme")),
                    }
    return items, citations


def review_plan(plan, context):
    items, citations = inventory(context)
    slots = {slot.slot_id: slot for slot in context.lesson_slots}
    errors, warnings = [], []
    if plan.enforce_planner_requirements:
        errors.extend(validate_planner_requirements(plan, context))
    placements = defaultdict(list)
    homework = []
    collection_date = None
    held = False
    weekly = Counter()
    outstanding_booklet_homework = []
    seen = set()
    covered_spec = set()
    previous_date = None

    def assign(refs, lesson, category, complete, activity_id=None):
        for ref in refs:
            if ref not in citations:
                errors.append(f"{lesson.lesson_slot_id}: unknown booklet reference {ref}.")
            elif ref in items:
                placements[ref].append({
                    "lesson_slot_id": lesson.lesson_slot_id, "category": category,
                    "pupils_complete": complete, "activity_id": activity_id,
                })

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
                warnings.append(f"{slot.lesson_date}: booklet return has no preceding collection.")
            if collection_date and slot.lesson_date and (slot.lesson_date - collection_date).days <= 1:
                errors.append(f"{slot.lesson_date}: books returned before marking time has elapsed.")
            held = False
        used = sum(activity.estimated_duration_minutes for activity in lesson.activities)
        reserved = ADMINISTRATION_MINUTES + (DISMISSAL_MINUTES if plan.booklet_first else 0)
        if used > slot.duration_minutes - reserved:
            errors.append(f"{slot.lesson_date}: {used} activity minutes exceed the {slot.duration_minutes - reserved}-minute budget.")
        independent = teacher_led = 0
        for activity in lesson.activities:
            refs = activity.element_ids + activity.question_ids
            if activity.lesson_slot_id != lesson.lesson_slot_id or activity.estimated_duration_minutes <= 0:
                errors.append(f"Invalid activity slot or duration: {activity.activity_id}.")
            allocation = activity.booklet_allocation
            if refs and plan.booklet_first and allocation is None:
                errors.append(f"Missing booklet allocation: {activity.activity_id}.")
            category = allocation.category if allocation else activity.activity_type
            complete = allocation.pupils_complete if allocation else activity.activity_type in {"guided_practice", "independent_practice", "practical"}
            if refs and category in {"homework", "omitted", "unallocated"}:
                errors.append(f"Invalid in-class allocation category: {activity.activity_id}.")
                complete = False
            if held and complete and refs:
                errors.append(f"{slot.lesson_date}: classwork needs booklets before their return.")
            assign(refs, lesson, category, complete, activity.activity_id)
            if category in {"independent", "independent_practice"}:
                independent += activity.estimated_duration_minutes
            if activity.activity_type in {"explanation", "worked_example", "demonstration"}:
                teacher_led += activity.estimated_duration_minutes
            minimum = sum(items[ref]["minutes"] for ref in set(activity.question_ids) if ref in items)
            if complete and minimum > activity.estimated_duration_minutes:
                warnings.append(f"{slot.lesson_date}: {activity.title} allows {activity.estimated_duration_minutes} min for an estimated {minimum} min of questions.")
        if teacher_led > used * 0.45:
            warnings.append(f"{slot.lesson_date}: teacher-led activity occupies a large share of lesson time.")
        if any(a.activity_type == "worked_example" for a in lesson.activities) and independent < used * 0.25:
            warnings.append(f"{slot.lesson_date}: protect more time for independent practice.")
        if lesson.collect_booklets:
            if held:
                errors.append(f"{slot.lesson_date}: books collected again before return.")
            held, collection_date = True, slot.lesson_date
            for due_date in outstanding_booklet_homework:
                if not due_date or not slot.lesson_date or due_date > slot.lesson_date:
                    errors.append(f"{slot.lesson_date}: collection interrupts outstanding booklet homework.")
        task = lesson.homework_task
        if plan.booklet_first and lesson.homework and not no_homework(lesson.homework) and not task:
            errors.append(f"{slot.lesson_date}: homework is not structured.")
        if not lesson.collect_booklets and any(re.search(
            r"\bcollect(?:ed|ion)?\s+(?:the\s+)?booklets\b|\bbooklets\s+(?:are\s+)?collected\b", text, re.I
        ) for text in (slot.notes or "", lesson.teacher_notes or "", *(a.description for a in lesson.activities))):
            warnings.append(f"{slot.lesson_date}: collection is mentioned in prose but not recorded as a booklet event.")
        if task:
            refs = task.element_ids + task.question_ids
            due = slots.get(task.due_slot_id) if task.due_slot_id else None
            due_date = task.due_date or (due.lesson_date if due else None)
            if task.set_slot_id != lesson.lesson_slot_id or task.estimated_minutes <= 0 or (
                task.due_slot_id and (not due or not due.available)
            ) or (due_date and slot.lesson_date and due_date <= slot.lesson_date):
                errors.append(f"{slot.lesson_date}: invalid homework date, slot or duration.")
            if (refs or task.requires_booklet) and held and not task.alternative_copy:
                errors.append(f"{slot.lesson_date}: homework needs a collected booklet.")
            if (refs or task.requires_booklet) and not task.alternative_copy:
                outstanding_booklet_homework.append(due_date)
            minimum = sum(items[ref]["minutes"] for ref in set(refs) if ref in items)
            if refs and not task.requires_booklet and not task.alternative_copy:
                errors.append(f"{slot.lesson_date}: booklet references require the booklet or a confirmed alternative copy.")
            if task.estimated_minutes > MAX_HOMEWORK_MINUTES or minimum > task.estimated_minutes:
                warnings.append(f"{slot.lesson_date}: review homework workload ({task.estimated_minutes} min; estimated questions {minimum} min).")
            for ref in task.question_ids:
                item = items.get(ref)
                if item and item["kind"] == "practice_question":
                    warnings.append(f"{slot.lesson_date}: routine practice assigned to homework.")
                    break
            for ref in task.question_ids:
                item = items.get(ref)
                if item and item["kind"] == "exam_question" and not any(
                    items[prior]["section"] == item["section"] and any(p["category"] != "homework" for p in values)
                    for prior, values in placements.items()
                ):
                    warnings.append(f"{slot.lesson_date}: exam homework has no preceding class allocation in its booklet section.")
                    break
            weekly[slot.week_commencing] += 1
            assign(refs, lesson, "homework", True)
            homework.append(task.model_dump(mode="json"))
    if held:
        warnings.append("Booklets are still held at the end of the sequence.")
    if any(count > 1 for count in weekly.values()):
        warnings.append("More than one homework is set in a teaching week; check the departmental policy.")
    if plan.booklet_first:
        for week in sorted({slot.week_commencing for slot in slots.values() if slot.available and slot.week_commencing}):
            if not weekly[week]:
                warnings.append(f"Week of {week}: no homework set; check the departmental policy.")

    omissions = {}
    for omission in plan.booklet_omissions:
        references = omission_references(omission.reference, items)
        if not references or not omission.reason.strip() or any(ref in omissions for ref in references):
            errors.append(f"Invalid or unexplained omission: {omission.reference}.")
            continue
        omissions.update(dict.fromkeys(references, omission.reason))
    rows = []
    sets = defaultdict(list)
    for ref, item in items.items():
        allocated = placements[ref]
        done = any(p["pupils_complete"] for p in allocated)
        reason = omissions.get(ref)
        if done and reason:
            errors.append(f"Item is both assigned for completion and omitted: {ref}.")
        status = "allocated" if done else "omitted" if reason else "unallocated"
        rows.append({
            **item, "id": ref, "booklet_title": citations[ref]["booklet_title"],
            "printed_pages": citations[ref]["printed_pages"], "allocations": allocated,
            "status": status, "omission_reason": reason,
        })
        if item["exam_set"]:
            sets[(item["element"], item["exam_set"])].append(rows[-1])
    for (_, set_number), members in sets.items():
        homework_sets = {p["lesson_slot_id"] for row in members for p in row["allocations"] if p["category"] == "homework"}
        if homework_sets and any(not any(p["category"] == "homework" and p["lesson_slot_id"] in homework_sets
                                        for p in row["allocations"]) for row in members):
            warnings.append(f"Review exam question {set_number} in {members[0]['section']}: homework splits its subparts.")
    required = [row for row in rows if not row["optional"]]
    questions = [row for row in rows if row["question"]]
    completed = sum(row["status"] == "allocated" for row in required)
    if completed < len(required):
        warnings.append(f"{len(required) - completed} required booklet items are not planned for pupil completion. Review the time budget or agree omissions.")
    missing_spec = set(context.specification_coverage_requirements) - covered_spec
    if missing_spec:
        warnings.append("Uncovered specification references: " + ", ".join(sorted(missing_spec)))
    elif not context.specification_coverage_requirements:
        warnings.append("No structured specification supplied; curriculum coverage has not been independently verified.")
    summary = {
        "required_items": len(required), "planned_required_items": completed,
        "planned_completion_percent": round(100 * completed / len(required), 1) if required else None,
        "total_questions": len(questions), "optional_items": sum(row["optional"] for row in rows),
        "unallocated_questions": sum(row["status"] == "unallocated" for row in questions),
        "omitted_questions": sum(row["status"] == "omitted" for row in questions),
        "estimated_minutes_for_unallocated_required_items": sum(
            row["minutes"] for row in required if row["status"] == "unallocated"
        ),
    }
    for label, categories in {
        "homework": {"homework"}, "extension_or_revision": {"extension", "revision"},
        "classwork": {"modelled", "guided", "independent", "practical", "feedback", "assessment",
                      "guided_practice", "independent_practice"},
    }.items():
        summary[f"questions_{label}"] = sum(
            any(p["pupils_complete"] and p["category"] in categories for p in row["allocations"]) for row in questions
        )
    return {"summary": summary, "items": rows, "homework": homework,
            "errors": list(dict.fromkeys(errors)), "warnings": list(dict.fromkeys(warnings))}


def omission_references(reference, items):
    """Expand explicit endpoints in booklet order; never cross booklets."""
    if reference in items:
        return [reference]
    endpoints = re.split(r"\s+to\s+", reference.strip(), flags=re.I)
    if len(endpoints) != 2 or any(endpoint not in items for endpoint in endpoints):
        return []
    first, last = endpoints
    booklet = first.split(":", 1)[0]
    if booklet != last.split(":", 1)[0] or items[first]["question"] != items[last]["question"]:
        return []
    ordered = [ref for ref in items if ref.startswith(booklet + ":")
               and items[ref]["question"] == items[first]["question"]]
    return ordered[ordered.index(first):ordered.index(last) + 1]


def write_reviews(plan, context, output: Path):
    report = review_plan(plan, context)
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
                 f"{slot.duration_minutes} scheduled minutes.", "", "**Objectives:** " + "; ".join(lesson.learning_objectives), ""]
        sections = {row["section"] for row in report["items"] if any(
            p["lesson_slot_id"] == lesson.lesson_slot_id for p in row["allocations"]
        )}
        lines.extend(["**Booklet sections:** " + ("; ".join(sorted(sections)) or "None"), ""])
        for a in lesson.activities:
            natural = format_booklet_group(a.question_ids or a.element_ids, citations)
            lines.append(f"- {a.estimated_duration_minutes} min — {a.title}: {a.description}" + (f" ({natural})" if natural else ""))
        task = lesson.homework_task
        lines.extend(["", "**Homework:** " + (task.description if task else lesson.homework or "None")])
        if task:
            natural = format_booklet_group(task.question_ids or task.element_ids, citations)
            due_slot = slots.get(task.due_slot_id)
            due = task.due_date or (due_slot.lesson_date if due_slot else None)
            lines.append(f"{task.estimated_minutes} min; due {due or 'to confirm'}. {natural}".rstrip())
        lines.extend(["", f"**Booklets:** {'collect at end. ' if lesson.collect_booklets else ''}{'return at start.' if lesson.return_booklets else ''}"
                      if lesson.collect_booklets or lesson.return_booklets else "**Booklets:** no collection or return.",
                      "", "**Equipment:** " + ("; ".join(
                          "Student booklet" if equipment in {ref.split(":", 1)[0] for ref in citations} else equipment
                          for equipment in lesson.required_equipment
                      ) or "None specified"), ""])
        if lesson.teacher_notes:
            lines.extend(["**Teacher notes:** " + lesson.teacher_notes, ""])
        requirements = requirements_for_slot(slot)
        if requirements:
            bindings = {item.requirement_id: item for item in lesson.planner_bindings}
            titles = {item.activity_id: item.title for item in lesson.activities}
            lines.extend(["**Teacher’s workbook entries:**", ""])
            for key, requirement in requirements.items():
                binding = bindings.get(key)
                destination = "not linked"
                if binding:
                    destination = (titles.get(binding.activity_id, "invalid activity")
                                   if binding.target == "activity" else binding.target.replace("_", " "))
                lines.append(f"- {requirement['column']}: {requirement['text']} → {destination}.")
            lines.append("")
        lines.extend(f"- {w}" for w in report["warnings"] if w.startswith(str(slot.lesson_date)))
        (output / f"lesson_{index:02d}.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
        topic.extend(["", *lines])
    topic.extend(["", "## Items still to plan", ""])
    for row in report["items"]:
        if row["status"] != "allocated":
            topic.append(f"- {format_booklet_group([row['id']], citations)} — {row['section']}"
                         + (f" ({row['omission_reason']})" if row["omission_reason"] else ""))
    topic.extend(["", "## Planning review", ""])
    topic.extend(f"- {message}" for message in plan.departures_from_sow + plan.warnings + report["errors"] + report["warnings"])
    (output / "topic_plan.md").write_text("\n".join(topic) + "\n", encoding="utf-8")
    return report
