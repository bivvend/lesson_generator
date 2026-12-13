import hashlib
import json
import time
from pathlib import Path
from typing import Any

from openai import OpenAI
from openai.lib._parsing import type_to_response_format_param
from pydantic import ValidationError

from .booklet_display import format_booklet_group
from .config import MODEL, PROJECT_ROOT, RESPONSE_POLL_INTERVAL_SECONDS
from .powerpoint_generation_models import LessonContext, LessonSlidePlan


class SlideGenerationAgent:
    def __init__(self, prompt_path: Path, teaching_style_path: Path | None = None):
        self.prompt_path = Path(prompt_path).resolve()
        self.teaching_style_path = teaching_style_path or PROJECT_ROOT / "prompts" / "teaching_style.txt"
        self.client = OpenAI()

    def generate(
        self,
        context: LessonContext,
    ) -> tuple[LessonSlidePlan, dict[str, Any]]:
        instructions = self.prompt_path.read_text(encoding="utf-8") + "\n\n"
        instructions += self.teaching_style_path.read_text(encoding="utf-8")
        payload = context.model_dump(mode="json", exclude={"available_booklet_references", "source_paths"})
        for candidate in payload["relevant_visual_resources"]:
            candidate.pop("image_failures", None)
            for image in candidate["images"]:
                image.pop("path", None)
        relevant_ids = set(context.booklet_references)
        for entry in context.relevant_booklet_content:
            booklet_id = entry["booklet_id"]
            relevant_ids.add(f"{booklet_id}:{entry['element']['id']}")
            relevant_ids.update(f"{booklet_id}:{question['id']}" for question in entry["questions"])
        payload["resolved_booklet_references"] = {
            key: value for key, value in context.resolved_booklet_references.items() if key in relevant_ids
        }
        payload["booklet_reference_groups"] = []
        for activity in context.activities:
            for field in ("question_ids", "element_ids"):
                ids = []
                for reference in activity.get(field, []):
                    if ":" not in reference and activity.get("booklet_id"):
                        reference = f"{activity['booklet_id']}:{reference}"
                    if reference in context.resolved_booklet_references:
                        ids.append(reference)
                if ids:
                    payload["booklet_reference_groups"].append({
                        "activity_id": activity["activity_id"], "ids": ids,
                        "display_reference": format_booklet_group(ids, context.resolved_booklet_references),
                    })
        response_format = type_to_response_format_param(LessonSlidePlan)["json_schema"]
        started_at = time.perf_counter()
        response = self.client.responses.create(
            model=MODEL,
            instructions=instructions,
            input=[
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "input_text",
                            "text": json.dumps(payload, ensure_ascii=False),
                        }
                    ],
                }
            ],
            text={
                "format": {
                    "type": "json_schema",
                    "strict": True,
                    "name": response_format["name"],
                    "schema": response_format["schema"],
                }
            },
            max_output_tokens=18000,
            background=True,
            store=True,
            timeout=60,
        )
        last_status = response.status
        while response.status in {"queued", "in_progress"}:
            elapsed = time.perf_counter() - started_at
            print(
                f"Polling slide generation {context.lesson_slot_id}: "
                f"status={response.status}, elapsed={elapsed:.0f}s"
            )
            time.sleep(RESPONSE_POLL_INTERVAL_SECONDS)
            response = self.client.responses.retrieve(response.id, timeout=60)
            if response.status != last_status:
                print(f"Slide generation status changed: {last_status} -> {response.status}")
                last_status = response.status
        if response.status != "completed":
            raise RuntimeError(
                f"Slide generation incomplete: {response.incomplete_details}"
            )
        try:
            plan = LessonSlidePlan.model_validate_json(response.output_text)
        except ValidationError as exc:
            raise RuntimeError(
                "The slide generation model returned invalid structured output."
            ) from exc
        metadata = {
            "model": response.model,
            "response_id": response.id,
            "prompt_path": str(self.prompt_path),
            "prompt_hash": hashlib.sha256(
                instructions.encode("utf-8")
            ).hexdigest(),
            "elapsed_seconds": round(time.perf_counter() - started_at, 2),
            "usage": (
                response.usage.model_dump(mode="json")
                if response.usage else None
            ),
        }
        return plan, metadata
