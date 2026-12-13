import hashlib
import json
import time
from pathlib import Path

from openai import OpenAI

from .config import (
    ANALYSIS_DIR,
    EXAM_BOARD,
    MODEL,
    MAX_OUTPUT_TOKENS,
    SPECIFICATION,
    SPECIFICATION_ANALYSIS_DIR
)
from .models import SpecificationAnalysis
from .prompts import SPECIFICATION_ANALYSIS_PROMPT


class SpecificationAnalyser:
    """Create a reusable structured curriculum reference from a PDF."""

    def __init__(self):
        self.client = OpenAI()

    @staticmethod
    def get_file_hash(path: Path) -> str:
        return hashlib.sha256(path.read_bytes()).hexdigest()

    def find_uploaded_file(self, path: Path) -> str | None:
        matches = [
            uploaded
            for uploaded in self.client.files.list()
            if uploaded.purpose == "user_data"
            and uploaded.filename == path.name
            and uploaded.bytes == path.stat().st_size
        ]

        if matches:
            return matches[-1].id

        return None

    def upload_file(self, path: Path) -> str:
        existing_file_id = self.find_uploaded_file(path)
        if existing_file_id:
            print(f"Reusing existing API file: {existing_file_id}")
            return existing_file_id

        print(f"Uploading specification {path.name}...")
        with path.open("rb") as file:
            uploaded = self.client.files.create(
                file=file,
                purpose="user_data"
            )

        return uploaded.id

    def analyse(self, path: str | Path) -> SpecificationAnalysis:
        path = Path(path).resolve()

        if not path.is_file():
            raise FileNotFoundError(path)
        if path.suffix.lower() != ".pdf":
            raise ValueError("Expected a PDF specification")

        started_at = time.perf_counter()
        file_hash = self.get_file_hash(path)
        file_id = self.upload_file(path)

        print("Analysing specification into a reusable JSON reference...")
        response = self.client.responses.parse(
            model=MODEL,
            instructions=SPECIFICATION_ANALYSIS_PROMPT,
            input=[
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "input_file",
                            "file_id": file_id,
                            "detail": "high"
                        },
                        {
                            "type": "input_text",
                            "text": (
                                f"The exam board is {EXAM_BOARD or 'not specified'}. "
                                f"The specification name is "
                                f"{SPECIFICATION or 'not specified'}. "
                                "Extract the complete specification."
                            )
                        }
                    ]
                }
            ],
            text_format=SpecificationAnalysis,
            max_output_tokens=MAX_OUTPUT_TOKENS,
            store=False
        )

        if response.status != "completed":
            raise RuntimeError(
                f"Specification analysis incomplete: "
                f"{response.incomplete_details}"
            )

        analysis = response.output_parsed
        if analysis is None:
            raise RuntimeError("No structured specification returned.")

        output_dir = SPECIFICATION_ANALYSIS_DIR
        output_dir.mkdir(parents=True, exist_ok=True)
        (output_dir / "analysis.json").write_text(
            analysis.model_dump_json(indent=2),
            encoding="utf-8"
        )
        (output_dir / "metadata.json").write_text(
            json.dumps(
                {
                    "source_file": path.name,
                    "source_path": str(path),
                    "source_hash": file_hash,
                    "file_id": file_id,
                    "retained_for_agent": True,
                    "model": MODEL,
                    "response_id": response.id,
                    "elapsed_seconds": round(
                        time.perf_counter() - started_at,
                        2
                    ),
                    "usage": (
                        response.usage.model_dump(mode="json")
                        if response.usage else None
                    )
                },
                indent=2
            ),
            encoding="utf-8"
        )

        print(f"Specification analysis saved to: {output_dir}")
        return analysis
