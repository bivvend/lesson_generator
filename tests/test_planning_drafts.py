import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import analyse_planning
from src.planning_agent import PlanningAgent
from src.planning_models import PlanningContext


class PlanningDraftTests(unittest.TestCase):
    def test_failed_draft_is_saved_without_replacing_published_plan(self):
        context = PlanningContext(
            class_name="10-O", year_group="Year 10", topic="Heat", start_date=None, end_date=None,
            lesson_slots=[], departmental_weeks=[], retrieval_suggestions=[],
            booklet_analyses=[], booklet_references=[], specification_analysis=None,
            specification_coverage_requirements=[], teacher_planning_instructions=[], warnings=[],
        )
        invalid_draft = json.dumps({
            "class_name": "10-O", "year_group": "Year 10", "topic": "Heat",
            "planned_lessons": [], "missing_resources": [], "departures_from_sow": [], "warnings": [],
        })
        for raw in (invalid_draft, "not JSON"):
            with self.subTest(raw=raw), TemporaryDirectory() as directory:
                output = Path(directory)
                for name in ("lesson_plan.json", "planning_context.json"):
                    (output / name).write_text("published", encoding="utf-8")
                response = SimpleNamespace(id="draft-test", model="test", status="completed", usage=None, output_text=raw)
                with (
                    patch("sys.argv", ["analyse_planning.py", "--output-dir", directory]),
                    patch("analyse_planning.PlanningExtractor"),
                    patch.object(PlanningAgent, "build_context", return_value=context),
                    patch.object(PlanningAgent, "file_hash", return_value="hash"),
                    patch("src.planning_agent.OpenAI") as sdk,
                ):
                    request = sdk.return_value.responses.create
                    request.return_value = response
                    with self.assertRaises(SystemExit) as failure:
                        analyse_planning.main()
                    self.assertEqual(failure.exception.code, 1)
                    request.assert_called_once()
                drafts = list((output / "drafts").iterdir())
                self.assertEqual(len(drafts), 1)
                self.assertEqual((drafts[0] / "response.txt").read_text(encoding="utf-8"), raw)
                self.assertEqual((drafts[0] / "lesson_plan.json").exists(), raw == invalid_draft)
                self.assertEqual(json.loads((drafts[0] / "metadata.json").read_text())["response_id"], "draft-test")
                for name in ("lesson_plan.json", "planning_context.json"):
                    self.assertEqual((output / name).read_text(encoding="utf-8"), "published")
