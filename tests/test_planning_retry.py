import json
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from src.booklet_planning import review_plan
from src.planning_agent import PlanningAgent
from src.planning_models import PlanningContext


class PlanningRetryTests(unittest.TestCase):
    def test_fresh_draft_retries_with_powerpoint_preflight_errors(self):
        context = PlanningContext(
            class_name="10-O", year_group="Year 10", topic="Heat", start_date=None, end_date=None,
            lesson_slots=[], departmental_weeks=[], retrieval_suggestions=[],
            booklet_analyses=[], booklet_references=[], specification_analysis=None,
            specification_coverage_requirements=[], teacher_planning_instructions=[], warnings=[],
        )
        draft = {
            "class_name": "10-O", "year_group": "Year 10", "topic": "Heat",
            "planned_lessons": [], "covered_specification_references": [],
            "uncovered_specification_references": [], "unused_booklet_elements": [],
            "missing_resources": [], "departures_from_sow": [], "warnings": [],
        }
        invalid = dict(draft, booklet_omissions=[{"reference": "unknown", "reason": "Unverified"}])
        with patch("src.planning_agent.OpenAI") as sdk:
            create = sdk.return_value.responses.create
            create.side_effect = [
                SimpleNamespace(status="completed", output_text=json.dumps(item))
                for item in (invalid, draft)
            ]
            plan, _, attempts = PlanningAgent(None).create_plan(context)
            self.assertEqual(len(attempts), 2)
            self.assertEqual(review_plan(plan, context)["errors"], [])
            correction = create.call_args.kwargs["input"][-1]["content"]
            self.assertIn("Invalid or unexplained omission: unknown", correction)
