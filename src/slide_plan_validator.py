import re
from pathlib import Path

from .booklet_display import INTERNAL, PLACEHOLDER, SHORT_QUESTION, placeholder_ids, reference_warnings

from .powerpoint_generation_models import GenerationValidation, LessonContext, LessonSlidePlan
from .powerpoint_models import ResourceCatalogue

BOOKLET_TOKEN = re.compile(PLACEHOLDER.pattern + "|(" + INTERNAL.pattern + ")")


class SlidePlanValidator:
    @staticmethod
    def order_activity_slides(plan: LessonSlidePlan, context: LessonContext) -> LessonSlidePlan:
        """Apply the planner's order while retaining unlinked slide positions."""
        order = {activity["activity_id"]: index for index, activity in enumerate(context.activities)}
        indices = [
            index for index, slide in enumerate(plan.slides)
            if slide.slide_type != "homework" and slide.planned_activity_id in order
        ]
        ordered = sorted(
            (plan.slides[index] for index in indices),
            key=lambda slide: order[slide.planned_activity_id],
        )
        slides = list(plan.slides)
        for index, slide in zip(indices, ordered):
            slides[index] = slide
        return plan.model_copy(update={"slides": slides})

    @staticmethod
    def qualify_booklet_placeholders(plan: LessonSlidePlan, context: LessonContext) -> LessonSlidePlan:
        """Compile model citation markers using the lesson plan, not model-selected IDs."""
        activities = {activity["activity_id"]: activity for activity in context.activities}
        slides = []
        for slide in plan.slides:
            task = context.homework_task if slide.slide_type == "homework" else activities.get(slide.planned_activity_id)
            assigned = task["element_ids"] + task["question_ids"] if task else []
            allowed = set(assigned)
            required = SlidePlanValidator.required_booklet_refs(
                task, context.relevant_booklet_content,
                complete=slide.slide_type == "homework" or task.get("pupils_complete", False),
            ) if task else set()
            ordered = list(dict.fromkeys(ref for ref in assigned if ref in required))
            marker = "{{booklet:" + ",".join(ordered) + "}}" if ordered else "your booklet"
            adjusted = False

            def qualify(reference: str) -> str:
                if ":" not in reference:
                    suffix = "-" if SHORT_QUESTION.fullmatch(reference) else ":"
                    matches = [ref for ref in allowed if ref.endswith(suffix + reference)]
                    if len(matches) == 1:
                        return matches[0]
                return reference

            def rewrite(text: str) -> str:
                def replace_reference(match):
                    nonlocal adjusted
                    refs = [qualify(ref.strip()) for ref in (match[1] or match[2]).split(",")]
                    if not set(refs) <= allowed:
                        adjusted = True
                        return marker
                    return "{{booklet:" + ",".join(dict.fromkeys(refs)) + "}}"

                text = BOOKLET_TOKEN.sub(replace_reference, text)
                return text.replace("{{assigned_booklet}}", marker)

            title, content = rewrite(slide.title), rewrite(slide.content_markdown)
            citations = placeholder_ids(title) + placeholder_ids(content)
            refs = list(dict.fromkeys(ref for ref in citations if ref in allowed))
            slides.append(slide.model_copy(update={
                "title": title, "content_markdown": content, "booklet_references": refs,
                "warnings": slide.warnings + (
                    ["Replaced an unassigned booklet citation with the planned task reference."] if adjusted else []
                ),
            }))
        return plan.model_copy(update={"slides": slides})

    @staticmethod
    def attach_assigned_booklet_refs(plan: LessonSlidePlan, context: LessonContext) -> LessonSlidePlan:
        """Use planned assignments for citations the model did not explicitly emit."""
        slides = list(plan.slides)

        def attach(indices: list[int], task: dict, *, complete: bool) -> None:
            if not indices:
                return
            cited = {
                ref for index in indices for ref in placeholder_ids(slides[index].content_markdown)
            }
            required = SlidePlanValidator.required_booklet_refs(
                task, context.relevant_booklet_content, complete=complete,
            )
            missing = list(dict.fromkeys(
                ref for ref in task["element_ids"] + task["question_ids"] if ref in required - cited
            ))
            if not missing:
                return
            target = next(
                (index for index in indices if slides[index].slide_type in {
                    "booklet_activity", "gap_fill", "practical_instructions", "homework",
                }),
                indices[-1],
            )
            slide = slides[target]
            citation = "{{booklet:" + ",".join(missing) + "}}"
            slides[target] = slide.model_copy(update={
                "content_markdown": slide.content_markdown.rstrip() + "\n\n**Booklet:** " + citation,
                "booklet_references": list(dict.fromkeys(slide.booklet_references + missing)),
            })

        for activity in context.activities:
            indices = [
                index for index, slide in enumerate(slides)
                if slide.planned_activity_id == activity["activity_id"] and slide.slide_type != "homework"
            ]
            attach(indices, activity, complete=activity["pupils_complete"])
        if context.homework_task:
            indices = [index for index, slide in enumerate(slides) if slide.slide_type == "homework"]
            if len(indices) == 1:
                attach(indices, context.homework_task, complete=True)
        return plan.model_copy(update={"slides": slides})

    @staticmethod
    def required_booklet_refs(task: dict, content: list[dict], *, complete: bool) -> set[str]:
        questions = set(task["question_ids"])
        if not complete:
            return questions
        containers = {
            f"{entry['booklet_id']}:{entry['element']['id']}"
            for entry in content
            if not entry.get("standalone_activity", True) and entry["questions"]
        }
        return questions | (set(task["element_ids"]) - containers)

    @staticmethod
    def validate(
        plan: LessonSlidePlan,
        context: LessonContext,
        catalogue: ResourceCatalogue,
    ) -> GenerationValidation:
        errors: list[str] = []
        warnings: list[str] = []
        activity_ids = {activity.get("activity_id") for activity in context.activities}
        known_booklet_refs = (
            set(context.booklet_references)
            | set(context.available_booklet_references)
        )
        visual_ids = {
            resource.resource_id
            for resource in catalogue.visual_resources + catalogue.whole_slide_resources
        }
        asset_by_id = {asset.asset_id: asset for asset in catalogue.assets}
        slide_ids = {slide.slide_id for slide in plan.slides}
        if len(slide_ids) != len(plan.slides):
            errors.append("Slide IDs are not unique.")
        if plan.lesson_slot_id != context.lesson_slot_id:
            errors.append("Lesson slide plan references the wrong lesson slot.")

        represented_activities = {
            slide.planned_activity_id
            for slide in plan.slides
            if slide.planned_activity_id and slide.slide_type != "homework"
        }
        for activity in context.activities:
            activity_id = activity["activity_id"]
            if activity_id in represented_activities:
                continue
            substantial = (
                activity["activity_type"] != "other"
                or activity["pupils_complete"] or activity["question_ids"]
            )
            if substantial:
                warnings.append(f"No linked slide for {activity_id}: {activity['title']}. Check that delivery is covered.")
        activity_order = {activity["activity_id"]: index for index, activity in enumerate(context.activities)}
        sequence = [activity_order[slide.planned_activity_id] for slide in plan.slides
                    if slide.planned_activity_id in activity_order and slide.slide_type != "homework"]
        if sequence != sorted(sequence):
            errors.append("Slide order changes the planned activity sequence.")
        for activity in context.activities:
            activity_id = activity["activity_id"]
            allowed = set(activity["question_ids"] + activity["element_ids"])
            slides = [slide for slide in plan.slides
                      if slide.planned_activity_id == activity_id and slide.slide_type != "homework"]
            cited = {ref for slide in slides for ref in placeholder_ids(slide.content_markdown)}
            required = SlidePlanValidator.required_booklet_refs(
                activity, context.relevant_booklet_content, complete=activity["pupils_complete"],
            )
            if slides and required - cited:
                errors.append(f"{activity_id}: projected task omits assigned booklet references: {', '.join(sorted(required - cited))}.")
            if cited - allowed:
                errors.append(f"{activity_id}: projected task assigns unplanned booklet references.")
            if any(set(slide.booklet_references) - allowed for slide in slides):
                errors.append(f"{activity_id}: slide links include booklet references outside this activity.")
        homework = [slide for slide in plan.slides if slide.slide_type == "homework"]
        task = context.homework_task
        if not task and homework:
            errors.append("Homework slide added where the lesson sets no homework.")
        if task:
            allowed = set(task["element_ids"] + task["question_ids"])
            required = SlidePlanValidator.required_booklet_refs(
                task, context.relevant_booklet_content, complete=True,
            )
            if len(homework) != 1:
                errors.append("The lesson must have exactly one homework slide.")
            else:
                cited = set(placeholder_ids(homework[0].content_markdown))
                if not required <= cited <= allowed or set(homework[0].booklet_references) - allowed:
                    errors.append("The homework slide must cite the assigned questions and standalone tasks, without adding others.")
        for slide in plan.slides:
            warnings.extend(f"{slide.slide_id}: {warning}" for warning in slide.warnings)
            if slide.planned_activity_id and slide.planned_activity_id not in activity_ids:
                errors.append(
                    f"Unknown planned activity reference: {slide.planned_activity_id}"
                )
            for reference in slide.booklet_references:
                if reference not in known_booklet_refs or (
                    context.resolved_booklet_references and reference not in context.resolved_booklet_references
                ):
                    errors.append(f"Unknown booklet reference: {reference}")
            for content in (slide.title, slide.content_markdown):
                embedded = [*INTERNAL.findall(content), *placeholder_ids(content)]
                for reference in dict.fromkeys(embedded):
                    if reference not in slide.booklet_references:
                        errors.append(f"{slide.slide_id}: booklet reference {reference} is not listed on the slide.")
                warnings.extend(
                    f"{slide.slide_id}: {message}"
                    for message in reference_warnings(
                        content, slide.booklet_references, context.resolved_booklet_references
                    )
                )
            for resource_id in slide.visual_resource_ids:
                if resource_id not in visual_ids:
                    warnings.append(f"{slide.slide_id}: unknown visual resource {resource_id}; the slide can render without it.")

        for resource_id in plan.slides:
            for visual_id in resource_id.visual_resource_ids:
                resource = next(
                    (
                        item for item in catalogue.visual_resources
                        if item.resource_id == visual_id
                    ),
                    None,
                )
                if resource:
                    for asset_id in resource.asset_ids:
                        asset = asset_by_id.get(asset_id)
                        if asset and asset.path and not Path(asset.path).is_file():
                            warnings.append(f"Missing local visual asset: {asset.path}")
        return GenerationValidation(
            warnings=warnings,
            errors=errors,
            slide_count=len(plan.slides),
        )

    @staticmethod
    def require_valid(result: GenerationValidation) -> None:
        if result.errors:
            raise ValueError("Slide plan validation failed: " + "; ".join(result.errors))
