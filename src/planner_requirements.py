"""Track teacher-entered workbook instructions independently of booklet coverage."""

FIELDS = {
    "contents": ("Contents", {"activity"}),
    "experiment": ("Experiment", {"activity"}),
    "notes": ("Notes", {"activity", "homework", "teacher_notes"}),
    "homework_to_set": ("Homework to set", {"homework"}),
    "homework_to_collect": ("Homework to collect", {"activity"}),
    "data_to_collect": ("Data to collect", {"activity"}),
    "data_for_progress_grades": ("Data for progress grades", {"activity", "teacher_notes"}),
}


def no_homework(text):
    return bool(text and text.strip().casefold().rstrip(".") in {"none", "no homework", "n/a", "-", "—"})


def requirements_for_slot(slot):
    requirements = {}
    for field, (label, targets) in FIELDS.items():
        text = slot.get(field) if isinstance(slot, dict) else getattr(slot, field, None)
        if not text:
            continue
        for index, line in enumerate(text.splitlines(), start=1):
            if line.strip():
                requirements[f"{field}:{index}"] = {
                    "column": label, "text": line.strip(), "allowed_targets": sorted(targets),
                    "prohibits_homework": field == "homework_to_set" and no_homework(line),
                }
    return requirements


def validate_planner_requirements(plan, context):
    errors = []
    lessons = {lesson.lesson_slot_id: lesson for lesson in plan.planned_lessons}
    for slot in context.lesson_slots:
        if not slot.available:
            continue
        requirements = requirements_for_slot(slot)
        lesson = lessons.get(slot.slot_id)
        activities = {item.activity_id: item for item in lesson.activities} if lesson else {}
        bindings = {}
        for binding in lesson.planner_bindings if lesson else []:
            if binding.requirement_id not in requirements or binding.requirement_id in bindings:
                errors.append(f"{slot.lesson_date}: unknown or duplicate planner binding {binding.requirement_id}.")
            bindings[binding.requirement_id] = binding
        for key, requirement in requirements.items():
            prefix = f"{slot.lesson_date} — {requirement['column']}: {requirement['text']}"
            if requirement["prohibits_homework"]:
                if lesson and (lesson.homework_task or (lesson.homework and not no_homework(lesson.homework))):
                    errors.append(f"{prefix} — workbook explicitly says not to set homework.")
                continue
            binding = bindings.get(key)
            if not binding:
                errors.append(f"{prefix} — no planned action.")
                continue
            if binding.target not in requirement["allowed_targets"]:
                errors.append(f"{prefix} — must be covered by {' or '.join(requirement['allowed_targets'])}.")
                continue
            if binding.target == "activity":
                activity = activities.get(binding.activity_id)
                if not activity:
                    errors.append(f"{prefix} — linked activity does not exist in this lesson.")
                elif not contains_instruction(activity.description, requirement["text"]):
                    errors.append(f"{prefix} — preserve this instruction in the linked activity description.")
            if binding.target != "activity" and binding.activity_id is not None:
                errors.append(f"{prefix} — only activity bindings may specify an activity ID.")
            if binding.target == "homework":
                task = lesson.homework_task
                if not task or not contains_instruction(task.description, requirement["text"]):
                    errors.append(f"{prefix} — preserve this instruction in the structured homework.")
            if binding.target == "teacher_notes" and not contains_instruction(lesson.teacher_notes, requirement["text"]):
                errors.append(f"{prefix} — preserve this instruction in the teacher notes.")
    return errors


def contains_instruction(text, instruction):
    return " ".join(instruction.casefold().split()) in " ".join((text or "").casefold().split())
