from pathlib import Path

from .booklet_display import INTERNAL, placeholder_ids, reference_warnings

from .powerpoint_generation_models import GenerationValidation, LessonContext, LessonSlidePlan
from .powerpoint_models import ResourceCatalogue


class SlidePlanValidator:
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
        known_spec_refs = set(context.specification_references)
        visual_ids = {
            resource.resource_id
            for resource in catalogue.visual_resources + catalogue.whole_slide_resources
        }
        text_ids = {resource.resource_id for resource in catalogue.text_resources}
        asset_by_id = {asset.asset_id: asset for asset in catalogue.assets}
        slide_ids = {slide.slide_id for slide in plan.slides}
        if len(slide_ids) != len(plan.slides):
            errors.append("Slide IDs are not unique.")
        if plan.lesson_slot_id != context.lesson_slot_id:
            errors.append("Lesson slide plan references the wrong lesson slot.")

        represented_activities = {
            slide.planned_activity_id
            for slide in plan.slides
            if slide.planned_activity_id
        }
        for activity_id in sorted(activity_ids - represented_activities):
            errors.append(f"Planned activity is not represented: {activity_id}")
        if context.booklet_first:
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
                required = set(activity["question_ids"])
                if (activity.get("booklet_allocation") or {}).get("pupils_complete"):
                    required.update(activity["element_ids"])
                if required - cited:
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
                expected = set(task["element_ids"] + task["question_ids"])
                if len(homework) != 1 or set(placeholder_ids(homework[0].content_markdown)) != expected:
                    errors.append("The homework slide must include exactly the planned homework references.")
                elif task["description"] not in homework[0].content_markdown:
                    errors.append("The homework slide changes or omits the planned homework instruction.")
        for slide in plan.slides:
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
            for reference in slide.specification_references:
                if known_spec_refs and reference not in known_spec_refs:
                    errors.append(f"Unknown specification reference: {reference}")
            for resource_id in slide.visual_resource_ids:
                if resource_id not in visual_ids:
                    errors.append(f"Unknown visual resource: {resource_id}")
            for resource_id in slide.text_resource_ids:
                if resource_id not in text_ids:
                    errors.append(f"Unknown text resource: {resource_id}")
            if slide.associated_answer_slide_id:
                if slide.associated_answer_slide_id not in slide_ids:
                    errors.append(
                        f"Unknown answer slide: {slide.associated_answer_slide_id}"
                    )
                else:
                    answer = next(
                        item for item in plan.slides
                        if item.slide_id == slide.associated_answer_slide_id
                    )
                    if answer.slide_type != "answers":
                        errors.append(
                            f"Associated answer is not an answers slide: {answer.slide_id}"
                        )
            if slide.slide_type == "answers" and not slide.associated_answer_slide_id:
                warnings.append(
                    f"Answers slide has no question link: {slide.slide_id}"
                )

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
