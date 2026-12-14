import re

from PIL import Image

from .config import VISUAL_CANDIDATE_LIMIT, VISUAL_COVERAGE_TARGET


def terms(text):
    return set(re.findall(r"[a-z]{4,}", text.casefold())) - {
        "with", "from", "this", "that", "what", "which", "lesson", "slide",
        "question", "students", "resource", "visual", "using", "example", "booklet",
    }


def visual_inventory(catalogue, regions=None):
    """Prefer reviewed crops; otherwise use intact embedded pictures, not entire slides."""
    assets = {asset["asset_id"]: asset for asset in catalogue["assets"]}
    slides = {slide["slide_id"]: slide for slide in catalogue["slides"]}
    inventory = {}
    for resource in catalogue["visual_resources"]:
        key = resource["resource_id"]
        paths = []
        region = (regions or {}).get(key)
        suitability = resource["reuse_suitability"]
        notes = " ".join(resource.get("quality_notes", []) + resource.get("uncertainties", []))
        needs_review = re.search(r"\b(?:redact|password|copyright|licen[cs]ing|attribution|inconsistent|replace)\b", notes, re.I)
        context_only = (
            suitability == "requires_editing"
            and resource["visual_kind"] == "image"
            and not needs_review
            and re.search(r"\b(?:should be paired with|needs accompanying|add context\b)\b", notes, re.I)
        )
        embedded_fallback = (
            suitability == "preserve_whole_slide"
            and resource["visual_kind"] == "composite_diagram"
            and not re.search(r"\bincomplete\b", resource["title"], re.I)
            and not needs_review
        )
        if region is not None:
            if len(region) != 4 or not (0 <= region[0] < region[2] <= 1 and 0 <= region[1] < region[3] <= 1):
                raise ValueError(f"Invalid reviewed visual region for {key}: {region}")
            preview = slides.get(resource["slide_id"], {}).get("rendered_preview_path")
            paths = [(preview, region)]
        elif (suitability == "direct_reuse" or embedded_fallback or context_only) and not re.search(
            r"\b(?:logo|decorative background|watermark)\b", resource["title"], re.I
        ):
            for asset_id in resource["asset_ids"]:
                asset = assets.get(asset_id, {})
                if asset.get("asset_type") == "image":
                    if (embedded_fallback or context_only) and (
                        asset.get("slide_id") != resource["slide_id"]
                        or any((asset.get("crop") or {}).values())
                    ):
                        continue
                    paths.append((asset.get("path"), None))
        pictures, failures = [], []
        for path, crop in paths:
            if not path:
                failures.append("Image or preview path missing")
                continue
            try:
                with Image.open(path) as image:
                    w, h = image.size
                    image.verify()
                if region is None and (embedded_fallback or context_only) and min(w, h) < 200:
                    continue
                if crop:
                    w, h = round(w * (crop[2] - crop[0])), round(h * (crop[3] - crop[1]))
                if w and h:
                    pictures.append({"path": path, "region": crop, "size": [w, h], "aspect_ratio": round(w / h, 3)})
            except (OSError, ValueError, SyntaxError):
                failures.append(f"Unreadable image: {path}")
        reason = None
        if not pictures:
            reason = ("No readable local image or reviewed preview region" if paths
                      else "Composite/uncertain visual requires review or export"
                      if resource["reuse_suitability"] != "direct_reuse"
                      else "No standalone image asset; shape-level export needed")
        inventory[key] = {
            "images": pictures, "available": bool(pictures), "unavailable_reason": reason,
            "image_failures": failures,
            "reuse_mode": ("reviewed_crop" if region is not None else
                           "embedded_components" if embedded_fallback else
                           "needs_teaching_context" if context_only else "direct_image") if pictures else None,
        }
    return inventory


def rank_visuals(catalogue, lesson, topic, booklet_refs, booklet_content, regions=None):
    inventory = visual_inventory(catalogue, regions)
    source_slides = {slide["slide_id"]: slide for slide in catalogue["slides"]}
    source_text = {}
    for resource in catalogue["text_resources"]:
        source_text.setdefault(resource["slide_id"], []).append(resource["original_text"])
    spec_refs = set(lesson["specification_references"])
    activities = lesson["activities"]
    lesson_terms = terms(" ".join([lesson["lesson_title"], *lesson["learning_objectives"]]))
    lesson_terms.update(terms(" ".join(entry["element"].get("title", "") for entry in booklet_content)))
    candidates = []
    for source in catalogue["visual_resources"]:
        resource = dict(source)
        key = resource["resource_id"]
        availability = inventory[key]
        slide_id = resource["slide_id"]
        source_title = source_slides.get(slide_id, {}).get("title") or ""
        source_excerpt = " ".join(source_text.get(slide_id, []))[:400]
        description = resource.get("description") or resource["educational_purpose"]
        primary_terms = terms(" ".join([resource["title"], description, resource["educational_purpose"],
                                        *resource["key_concepts"]]))
        resource_terms = primary_terms | terms(source_title + " " + source_excerpt)
        source_refs = {re.sub(r"(S\d+-E\d+)-\1(-Q\d+)$", r"\1\2", ref) for ref in resource["booklet_references"]}
        exact = booklet_refs & source_refs
        parent = {ref.rsplit("-Q", 1)[0] for ref in source_refs} & {ref.rsplit("-Q", 1)[0] for ref in booklet_refs}
        spec = spec_refs.intersection(resource["specification_references"])
        matches = lesson_terms & resource_terms
        activity_scores = {
            activity["activity_id"]: len(resource_terms & terms(activity["title"] + " " + activity["description"]))
            for activity in activities
        }
        explicit_mapping = exact or parent or spec
        title_matches = terms(lesson["lesson_title"]) & primary_terms
        if not explicit_mapping and (
            len(lesson_terms & primary_terms) < 2
            or (source_refs and len(title_matches) < 2)
        ):
            continue
        quality = max((min(image["size"]) for image in availability["images"]), default=0)
        score = (10 * len(exact) + 4 * sum("-Q" in ref for ref in exact) + 4 * len(parent)
                 + 5 * len(spec) + 2 * len(matches) + len(terms(topic) & resource_terms)
                 + max(activity_scores.values(), default=0) + min(quality / 250, 3))
        resource.update(availability, description=description,
                        visible_labels=resource.get("visible_labels", []),
                        original_slide_context={"title": source_title, "text": source_excerpt},
                        matching_terms=sorted(matches), activity_scores=activity_scores, relevance_score=score)
        if availability["reuse_mode"] == "embedded_components":
            resource["component_use_note"] = (
                "Only the embedded pictures will render, in source order. "
                "Provide any necessary labels separately; do not assume surrounding text or shapes are included."
            )
        candidates.append(resource)
    ranked = sorted(candidates, key=lambda item: (-item["relevance_score"], item["resource_id"]))
    usable = [item for item in ranked if item["available"]]
    supplied = usable[:VISUAL_CANDIDATE_LIMIT]
    return supplied, {
        "topic_visual_resources": len(inventory),
        "topic_reusable_resources": sum(item["available"] for item in inventory.values()),
        "relevant_resources": len(ranked), "relevant_reusable_resources": len(usable),
        "unavailable_relevant_resources": {item["resource_id"]: item["unavailable_reason"] for item in ranked if not item["available"]},
        "candidate_visual_resources": [item["resource_id"] for item in supplied],
        "relevant_reusable_ids": [item["resource_id"] for item in usable],
        "coverage_target_percent": list(VISUAL_COVERAGE_TARGET),
    }


def deduplicate_visuals(plan, context, catalogue):
    """Keep each visual once, on the slide with the strongest subject match."""
    candidates = {item["resource_id"]: item for item in context.relevant_visual_resources}
    asset_hashes = {asset.path: asset.file_hash for asset in catalogue.assets if asset.file_hash}
    activities = {item["activity_id"]: item for item in context.activities}
    selections = []
    for index, slide in enumerate(plan.slides):
        words = terms(slide.title + " " + slide.content_markdown)
        activity = activities.get(slide.planned_activity_id, {})
        activity_words = terms(activity.get("title", "") + " " + activity.get("description", ""))
        for key in dict.fromkeys(slide.visual_resource_ids):
            candidate = candidates.get(key, {})
            subject = terms(candidate.get("title", "") + " " + candidate.get("description", ""))
            identities = {("resource", key)}
            identities.update(
                ("image", asset_hashes.get(asset["path"], asset["path"]), tuple(asset.get("region") or ()))
                for asset in candidate.get("images", [])
            )
            selections.append((2 * len(subject & words) + len(subject & activity_words), index, key, identities))
    kept, seen = set(), set()
    for _, index, key, identities in sorted(selections, key=lambda item: (-item[0], item[1])):
        if seen.intersection(identities):
            continue
        seen.update(identities)
        kept.add((index, key))
    # Preserve a deliberate return to an opening visual in the plenary.
    for index, slide in enumerate(plan.slides):
        if slide.slide_type != "plenary" or not slide.visual_purpose:
            continue
        for key in slide.visual_resource_ids:
            for earlier, opening in enumerate(plan.slides[:index]):
                if opening.slide_type not in {"title", "retrieval_starter", "question"}:
                    continue
                if key in opening.visual_resource_ids:
                    kept = {(position, resource) for position, resource in kept if resource != key}
                    kept.add((earlier, key))
                    kept.add((index, key))
                    break
    slides, warnings = [], []
    for index, slide in enumerate(plan.slides):
        resources = [key for key in dict.fromkeys(slide.visual_resource_ids) if (index, key) in kept]
        if resources != slide.visual_resource_ids:
            warnings.append(f"{slide.slide_id}: removed a repeated or overlapping teaching visual.")
            slide = slide.model_copy(update={
                "visual_resource_ids": resources,
                "visual_caption": slide.visual_caption if resources else None,
            })
        slides.append(slide)
    return plan.model_copy(update={"slides": slides}), warnings


def visual_review(plan, context):
    candidates = {item["resource_id"]: item for item in context.relevant_visual_resources}
    used = set()
    selected = {key for slide in plan.slides for key in slide.visual_resource_ids}
    warnings = []
    for slide in plan.slides:
        for key in slide.visual_resource_ids:
            candidate = candidates.get(key)
            if candidate is None:
                warnings.append(f"{slide.slide_id}: visual {key} was not a ranked usable candidate; verify relevance and availability.")
            elif (slide.planned_activity_id and not candidate["activity_scores"].get(slide.planned_activity_id)
                  and not terms(slide.title).intersection(terms(candidate["title"] + " " + candidate["description"]))):
                warnings.append(f"{slide.slide_id}: check relevance of {candidate['title']} to this activity.")
            if key in used:
                warnings.append(f"{slide.slide_id}: repeated visual {key}; check that it has a distinct purpose.")
            used.add(key)
        if not slide.visual_resource_ids and slide.slide_type in {"explanation", "worked_example", "question", "practical_instructions"}:
            possible = [item["resource_id"] for item in candidates.values()
                        if item["activity_scores"].get(slide.planned_activity_id, 0) >= 3 and item["resource_id"] not in selected]
            if possible:
                warnings.append(f"{slide.slide_id}: review possible visuals: {', '.join(possible[:2])}.")
            if len(slide.content_markdown.split()) > 85:
                warnings.append(f"{slide.slide_id}: text-heavy teaching slide; consider moving detail to notes.")
    return warnings


def visual_opportunities(activities: list[dict]) -> list[dict]:
    """Offer teaching-specific prompts, not a quota or a validation rule."""
    opportunities = []
    for activity in activities:
        kind = activity["activity_type"]
        words = terms(activity["title"] + " " + activity["description"])
        if kind in {"practical", "demonstration"}:
            suggestion = "Show the setup or the measurement pupils need to make; label only what matters."
        elif words & {"graph", "curve", "gradient", "plot", "plotting"}:
            suggestion = "Use an available graph if it supports the task; ask pupils what to notice or predict."
        elif kind == "explanation" and words & {"model", "mechanism", "process", "forces", "field", "transfer"}:
            suggestion = "Make the mechanism visible with a schematic, arrows or a before-and-after comparison."
        elif kind == "worked_example":
            suggestion = "If the calculation depends on geometry, quantities or a setup, draw and label those givens."
        else:
            continue
        opportunities.append({"activity_id": activity["activity_id"], "suggestion": suggestion})
    return opportunities
