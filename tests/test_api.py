from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from typing import Any, Dict

from fastapi.testclient import TestClient

from medfollow.api import create_app
from medfollow.config import Settings
from medfollow.samples import SAMPLES, get_sample


class ApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self._tmp.name)
        self.settings = Settings(db_path=self.tmp_path / "api_test.db")
        self.app = create_app(self.settings)
        self.client = TestClient(self.app)

    def tearDown(self) -> None:
        self.client.close()
        self._tmp.cleanup()

    def post_json(self, url: str, payload: Dict[str, Any] | None = None):
        return self.client.post(url, json=payload) if payload is not None else self.client.post(url)

    def test_health_and_samples(self) -> None:
        health = self.client.get("/api/health")
        self.assertEqual(health.status_code, 200)
        self.assertEqual(health.json()["status"], "ok")
        self.assertFalse(health.json()["llm_configured"])

        samples = self.client.get("/api/samples")
        self.assertEqual(samples.status_code, 200)
        payload = samples.json()
        self.assertEqual(len(payload["samples"]), len(SAMPLES))
        self.assertFalse(payload["llm_configured"])
        self.assertEqual({s["id"] for s in payload["samples"]}, {s["id"] for s in SAMPLES})

    def test_root_serves_workbench(self) -> None:
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertIn("随访小助手", response.text)
        self.assertIn("text/html", response.headers.get("content-type", ""))

    def test_run_dashboard_and_reminder_flow(self) -> None:
        sample = get_sample("diabetes")
        response = self.post_json("/api/agent/run", {"text": sample["text"], "mode": "rule"})
        self.assertEqual(response.status_code, 200, response.text)
        result = response.json()
        self.assertEqual(result["mode"], "rule")
        self.assertFalse(result["deduplicated"])
        self.assertEqual(result["extraction"]["patient_name"], "张伟")
        self.assertEqual(result["extraction"]["follow_up_days"], 14)
        self.assertEqual(result["extraction"]["diagnosis"], "2型糖尿病")
        self.assertEqual(result["extraction"]["medications"][0]["name"], "二甲双胍片")
        self.assertEqual(result["reminder"]["due_date"], "2027-01-03")
        self.assertEqual(result["reminder"]["status"], "pending")
        self.assertEqual(result["patient"]["name"], "张伟")
        self.assertEqual(result["record_id"], 1)
        self.assertEqual(len(result["trace"]), 4)

        # 同一份原文重复提交：幂等返回，不重复建档/排期
        again = self.post_json("/api/agent/run", {"text": sample["text"], "mode": "rule"})
        self.assertEqual(again.status_code, 200)
        self.assertTrue(again.json()["deduplicated"])
        self.assertEqual(again.json()["run_id"], result["run_id"])

        dashboard = self.client.get("/api/dashboard")
        self.assertEqual(dashboard.status_code, 200)
        data = dashboard.json()
        self.assertEqual(data["stats"]["patients"], 1)
        self.assertEqual(data["stats"]["pending"], 1)
        self.assertEqual(data["stats"]["completed"], 0)
        self.assertEqual(len(data["reminders"]), 1)
        reminder = data["reminders"][0]
        self.assertEqual(reminder["patient_name"], "张伟")
        self.assertEqual(reminder["diagnosis"], "2型糖尿病")
        self.assertEqual(reminder["due_date"], "2027-01-03")
        self.assertEqual(reminder["status"], "pending")
        self.assertEqual(reminder["priority"], "high")

        reminder_id = reminder["id"]
        done = self.post_json(f"/api/reminders/{reminder_id}/complete")
        self.assertEqual(done.status_code, 200)
        self.assertEqual(done.json()["status"], "done")
        self.assertIsNotNone(done.json()["completed_at"])
        after_done = self.client.get("/api/dashboard").json()
        self.assertEqual(after_done["stats"]["pending"], 0)
        self.assertEqual(after_done["stats"]["completed"], 1)

        reopened = self.post_json(f"/api/reminders/{reminder_id}/reopen")
        self.assertEqual(reopened.status_code, 200)
        self.assertEqual(reopened.json()["status"], "pending")
        self.assertIsNone(reopened.json()["completed_at"])
        after_reopen = self.client.get("/api/dashboard").json()
        self.assertEqual(after_reopen["stats"]["pending"], 1)
        self.assertEqual(after_reopen["stats"]["completed"], 0)

    def test_incomplete_input_creates_unscheduled_item(self) -> None:
        sample = get_sample("incomplete")
        response = self.post_json("/api/agent/run", {"text": sample["text"], "mode": "rule"})
        self.assertEqual(response.status_code, 200, response.text)
        result = response.json()
        self.assertIsNone(result["reminder"])
        self.assertIn("未自动创建提醒", result["final_message"])
        self.assertEqual(len(result["trace"]), 3)

        data = self.client.get("/api/dashboard").json()
        self.assertEqual(data["stats"]["patients"], 1)
        self.assertEqual(data["stats"]["pending"], 0)
        self.assertEqual(data["stats"]["unscheduled"], 1)
        self.assertEqual(data["reminders"], [])
        self.assertEqual(data["unscheduled"][0]["patient_name"], "赵敏")

    def test_seed_demo(self) -> None:
        first = self.post_json("/api/demo/seed")
        self.assertEqual(first.status_code, 200, first.text)
        payload = first.json()
        self.assertEqual(payload["created"], 4)
        self.assertEqual(payload["skipped"], 0)
        self.assertEqual(payload["dashboard"]["stats"]["patients"], 4)
        self.assertEqual(payload["dashboard"]["stats"]["pending"], 3)
        self.assertEqual(payload["dashboard"]["stats"]["unscheduled"], 1)

        second = self.post_json("/api/demo/seed")
        self.assertEqual(second.status_code, 200)
        self.assertEqual(second.json()["created"], 0)
        self.assertEqual(second.json()["skipped"], 4)
        self.assertEqual(second.json()["dashboard"]["stats"]["patients"], 4)

    def test_validation_and_error_responses(self) -> None:
        short = self.post_json("/api/agent/run", {"text": "太短", "mode": "rule"})
        self.assertEqual(short.status_code, 422)
        self.assertIsInstance(short.json()["detail"], str)
        self.assertIn("过短", short.json()["detail"])

        bad_mode = self.post_json("/api/agent/run", {"text": get_sample("diabetes")["text"], "mode": "magic"})
        self.assertEqual(bad_mode.status_code, 422)
        self.assertIsInstance(bad_mode.json()["detail"], str)

        llm_unavailable = self.post_json(
            "/api/agent/run", {"text": get_sample("diabetes")["text"], "mode": "llm"}
        )
        self.assertEqual(llm_unavailable.status_code, 503)
        self.assertIn("未配置 LLM", llm_unavailable.json()["detail"])

        missing = self.post_json("/api/reminders/999/complete")
        self.assertEqual(missing.status_code, 404)
        self.assertIn("不存在", missing.json()["detail"])


if __name__ == "__main__":
    unittest.main()
