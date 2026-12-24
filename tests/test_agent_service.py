from __future__ import annotations

import json
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Dict, List

from medfollow.config import Settings
from medfollow.database import Database
from medfollow.extractor import extract_record
from medfollow.llm import LLMReply, LLMToolCall, LLMUnavailableError
from medfollow.samples import get_sample
from medfollow.schemas import RecordExtraction
from medfollow.service import AgentService
from medfollow.tools import (
    default_priority,
    default_reminder_note,
    default_reminder_title,
    expected_due_date,
)

TODAY = date(2026, 12, 24)


class FakeLLM:
    """可编程假 LLM：验证 Function Calling 流程、工具顺序与参数纠错重试。"""

    model = "fake-model"

    def __init__(self, extraction: RecordExtraction, today: date, bad_reminder_once: bool = False):
        self.extraction = extraction
        self.today = today
        self.bad_reminder_once = bad_reminder_once
        self._bad_sent = False
        self.requested: List[str] = []
        self.final_messages: List[Dict[str, Any]] = []

    def extract_record(self, text: str, today: date) -> RecordExtraction:
        return self.extraction

    @staticmethod
    def _last_tool_result(messages: List[Dict[str, Any]], required_key: str) -> Dict[str, Any]:
        for message in reversed(messages):
            if message.get("role") == "tool":
                data = json.loads(message.get("content") or "{}")
                if required_key in data:
                    return data
        raise AssertionError(f"missing tool result with {required_key}")

    def request_tool(
        self,
        messages: List[Dict[str, Any]],
        tools: List[Dict[str, Any]],
        tool_name: str,
    ) -> LLMReply:
        self.requested.append(tool_name)
        assert tools[0]["function"]["name"] == tool_name
        ex = self.extraction
        if tool_name == "upsert_patient":
            args: Dict[str, Any] = {
                "patient_name": ex.patient_name,
                "gender": ex.gender,
                "age": ex.age,
                "phone": ex.phone,
            }
        elif tool_name == "save_record":
            patient = self._last_tool_result(messages, "patient")["patient"]
            args = {
                "patient_id": patient["id"],
                "visit_date": ex.visit_date.isoformat() if ex.visit_date else None,
                "department": ex.department,
                "diagnosis": ex.diagnosis,
                "medications": [m.model_dump(mode="json") for m in ex.medications],
                "follow_up_days": ex.follow_up_days,
                "follow_up_instructions": ex.follow_up_instructions,
                "red_flags": ex.red_flags,
            }
        elif tool_name == "create_followup_reminder":
            saved = self._last_tool_result(messages, "record_id")
            due = expected_due_date(ex, self.today)
            assert due is not None
            if self.bad_reminder_once and not self._bad_sent:
                self._bad_sent = True
                due = due + timedelta(days=1)  # 故意算错一天，触发服务端校验与重试
            args = {
                "patient_id": saved["patient_id"],
                "record_id": saved["record_id"],
                "title": default_reminder_title(ex),
                "due_date": due.isoformat(),
                "note": default_reminder_note(ex),
                "priority": default_priority(ex),
            }
        else:
            raise AssertionError(tool_name)
        return LLMReply(
            tool_calls=[
                LLMToolCall(
                    id=f"call_{len(self.requested)}",
                    name=tool_name,
                    arguments=json.dumps(args, ensure_ascii=False),
                )
            ]
        )

    def final_answer(self, messages: List[Dict[str, Any]]) -> str:
        self.final_messages = list(messages)
        return "假 LLM 最终结论：病历已保存，随访提醒已创建。"


class AgentServiceTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self._tmp.name)
        self.db_path = self.tmp_path / "medfollow_test.db"
        self.db = Database(self.db_path)
        self.settings = Settings(db_path=self.db_path)
        self.service = AgentService(self.db, self.settings)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def fetchall(self, sql: str, params: tuple = ()) -> List[Dict[str, Any]]:
        conn = self.db.connect()
        try:
            return [dict(row) for row in conn.execute(sql, params).fetchall()]
        finally:
            conn.close()

    def test_rule_run_persists_patient_record_reminder_and_trace(self) -> None:
        sample = get_sample("diabetes")
        result = self.service.run(sample["text"], mode="rule", today=TODAY)

        self.assertEqual(result.mode, "rule")
        self.assertEqual(result.engine, "rule")
        self.assertFalse(result.deduplicated)
        self.assertEqual(result.patient.name, "张伟")
        self.assertEqual(result.patient.id, 1)
        self.assertEqual(result.record_id, 1)
        self.assertIsNotNone(result.reminder)
        assert result.reminder is not None
        self.assertEqual(result.reminder.id, 1)
        self.assertEqual(result.reminder.due_date, date(2027, 1, 3))
        self.assertEqual(result.reminder.priority, "high")
        self.assertEqual(result.reminder.status, "pending")
        self.assertIn("提醒 #1", result.final_message)
        self.assertIn("立即就医", result.final_message)

        self.assertEqual(
            [step.tool_name for step in result.trace],
            ["extract_fields", "upsert_patient", "save_record", "create_followup_reminder"],
        )
        self.assertEqual([step.status for step in result.trace], ["success"] * 4)
        self.assertEqual([step.step for step in result.trace], [1, 2, 3, 4])
        self.assertEqual(result.trace[0].kind, "extract")
        self.assertEqual(result.trace[1].kind, "tool")
        self.assertEqual(result.trace[1].result["patient"]["id"], 1)
        self.assertEqual(result.trace[2].result["record_id"], 1)
        self.assertEqual(result.trace[3].result["due_date"], "2027-01-03")

        counts = {
            table: self.fetchall(f"SELECT COUNT(*) AS c FROM {table}")[0]["c"]
            for table in ("patients", "records", "reminders", "agent_runs", "tool_calls")
        }
        self.assertEqual(counts, {"patients": 1, "records": 1, "reminders": 1, "agent_runs": 1, "tool_calls": 4})

        record = self.fetchall("SELECT * FROM records WHERE id = 1")[0]
        self.assertEqual(record["patient_id"], 1)
        self.assertEqual(record["visit_date"], "2026-12-20")
        self.assertEqual(record["diagnosis"], "2型糖尿病")
        self.assertEqual(record["follow_up_days"], 14)
        self.assertEqual(len(json.loads(record["medications_json"])), 2)
        self.assertEqual(json.loads(record["red_flags_json"]), ["持续恶心呕吐", "意识模糊", "严重低血糖症状"])
        self.assertEqual(record["source_text"], sample["text"])

        run_row = self.fetchall("SELECT * FROM agent_runs WHERE id = 1")[0]
        self.assertEqual(run_row["mode"], "rule")
        self.assertEqual(run_row["patient_id"], 1)
        self.assertEqual(run_row["record_id"], 1)
        self.assertEqual(run_row["reminder_id"], 1)
        self.assertIn("结构化", run_row["final_message"])
        self.assertNotEqual(run_row["result_json"], "{}")

        calls = self.fetchall("SELECT * FROM tool_calls ORDER BY step_no")
        self.assertEqual([c["tool_name"] for c in calls], ["extract_fields", "upsert_patient", "save_record", "create_followup_reminder"])
        self.assertEqual(calls[0]["arguments_json"].count("engine"), 1)

    def test_incomplete_record_is_saved_but_reminder_skipped(self) -> None:
        result = self.service.run(get_sample("incomplete")["text"], today=TODAY)
        self.assertIsNone(result.reminder)
        self.assertEqual(result.record_id, 1)
        self.assertIn("未给出明确随访时间", result.final_message)
        self.assertIn("未自动创建提醒", result.final_message)
        self.assertEqual(
            [step.tool_name for step in result.trace],
            ["extract_fields", "upsert_patient", "save_record"],
        )
        self.assertEqual(self.fetchall("SELECT COUNT(*) AS c FROM reminders")[0]["c"], 0)
        self.assertEqual(self.fetchall("SELECT COUNT(*) AS c FROM records")[0]["c"], 1)

        dashboard = self.service.dashboard(TODAY)
        self.assertEqual(dashboard.stats.unscheduled, 1)
        self.assertEqual(dashboard.reminders, [])
        self.assertEqual(dashboard.unscheduled[0].patient_name, "赵敏")
        self.assertIn("未给出明确随访时间", dashboard.unscheduled[0].reason)

    def test_idempotent_run_returns_existing_result(self) -> None:
        text = get_sample("diabetes")["text"]
        first = self.service.run(text, today=TODAY)
        second = self.service.run(text, today=TODAY)
        self.assertFalse(first.deduplicated)
        self.assertTrue(second.deduplicated)
        self.assertEqual(first.run_id, second.run_id)
        self.assertEqual(first.reminder.id, second.reminder.id)
        self.assertEqual(self.fetchall("SELECT COUNT(*) AS c FROM patients")[0]["c"], 1)
        self.assertEqual(self.fetchall("SELECT COUNT(*) AS c FROM records")[0]["c"], 1)
        self.assertEqual(self.fetchall("SELECT COUNT(*) AS c FROM reminders")[0]["c"], 1)
        self.assertEqual(self.fetchall("SELECT COUNT(*) AS c FROM tool_calls")[0]["c"], 4)

        # 换行/首尾空白的细微变化仍视为同一份病历
        third = self.service.run("  \n" + text + "\n\n", today=TODAY)
        self.assertTrue(third.deduplicated)
        self.assertEqual(third.run_id, first.run_id)

    def test_same_patient_new_visit_reuses_patient_but_creates_new_record(self) -> None:
        self.service.run(get_sample("diabetes")["text"], today=TODAY)
        text2 = "患者张伟，男，52岁，手机13800001234。2026-12-28就诊于内分泌科，诊断：2型糖尿病。2周后复查空腹血糖。"
        result2 = self.service.run(text2, today=TODAY)
        self.assertFalse(result2.deduplicated)
        self.assertEqual(result2.patient.id, 1)
        self.assertEqual(result2.record_id, 2)
        self.assertEqual(result2.reminder.due_date, date(2027, 1, 11))
        self.assertEqual(self.fetchall("SELECT COUNT(*) AS c FROM patients")[0]["c"], 1)
        self.assertEqual(self.fetchall("SELECT COUNT(*) AS c FROM records")[0]["c"], 2)
        self.assertEqual(self.fetchall("SELECT COUNT(*) AS c FROM reminders")[0]["c"], 2)

    def test_reminder_completion_overdue_and_reopen(self) -> None:
        result = self.service.run(get_sample("postop")["text"], today=TODAY)
        assert result.reminder is not None
        reminder_id = result.reminder.id

        before = self.service.dashboard(TODAY)
        self.assertEqual(before.stats.pending, 1)
        self.assertEqual(before.stats.completed, 0)
        self.assertEqual(before.stats.overdue, 0)
        self.assertFalse(before.reminders[0].is_overdue)
        self.assertEqual(before.reminders[0].days_until_due, 5)

        done = self.service.set_reminder_done(reminder_id, True)
        self.assertEqual(done.status, "done")
        self.assertIsNotNone(done.completed_at)
        after = self.service.dashboard(TODAY)
        self.assertEqual(after.stats.pending, 0)
        self.assertEqual(after.stats.completed, 1)
        self.assertFalse(after.reminders[0].is_overdue)

        reopened = self.service.set_reminder_done(reminder_id, False)
        self.assertEqual(reopened.status, "pending")
        self.assertIsNone(reopened.completed_at)

        later = self.service.dashboard(date(2027, 1, 1))
        self.assertEqual(later.stats.overdue, 1)
        self.assertTrue(later.reminders[0].is_overdue)
        self.assertEqual(later.reminders[0].days_until_due, -3)

        with self.assertRaises(Exception):
            self.service.set_reminder_done(999, True)

    def test_seed_demo_is_idempotent(self) -> None:
        first = self.service.seed_demo(TODAY)
        self.assertEqual(first.created, 4)
        self.assertEqual(first.skipped, 0)
        self.assertEqual(first.dashboard.stats.patients, 4)
        self.assertEqual(first.dashboard.stats.pending, 3)
        self.assertEqual(first.dashboard.stats.completed, 0)
        self.assertEqual(first.dashboard.stats.unscheduled, 1)
        self.assertEqual(len(first.dashboard.reminders), 3)

        second = self.service.seed_demo(TODAY)
        self.assertEqual(second.created, 0)
        self.assertEqual(second.skipped, 4)
        self.assertEqual(second.dashboard.stats.patients, 4)
        self.assertEqual(self.fetchall("SELECT COUNT(*) AS c FROM records")[0]["c"], 4)
        self.assertEqual(self.fetchall("SELECT COUNT(*) AS c FROM reminders")[0]["c"], 3)

    def test_input_validation(self) -> None:
        with self.assertRaises(ValueError):
            self.service.run("太短", today=TODAY)
        with self.assertRaises(ValueError):
            self.service.run("患者" + "很长的文本" * 2000, today=TODAY)
        with self.assertRaises(ValueError):
            self.service.run(get_sample("diabetes")["text"], mode="other", today=TODAY)
        self.assertEqual(self.fetchall("SELECT COUNT(*) AS c FROM agent_runs")[0]["c"], 0)

    def test_llm_mode_unavailable_rolls_back(self) -> None:
        with self.assertRaises(LLMUnavailableError):
            self.service.run(get_sample("diabetes")["text"], mode="llm", today=TODAY)
        self.assertEqual(self.fetchall("SELECT COUNT(*) AS c FROM agent_runs")[0]["c"], 0)
        self.assertEqual(self.fetchall("SELECT COUNT(*) AS c FROM patients")[0]["c"], 0)

    def test_llm_function_calling_flow_with_retry(self) -> None:
        sample = get_sample("diabetes")
        extraction = extract_record(sample["text"], TODAY)
        fake = FakeLLM(extraction, TODAY, bad_reminder_once=True)
        service = AgentService(self.db, self.settings, llm_backend=fake)
        result = service.run(sample["text"], mode="llm", today=TODAY)

        self.assertEqual(result.mode, "llm")
        self.assertEqual(result.engine, "llm:fake-model")
        self.assertEqual(result.patient.name, "张伟")
        self.assertIsNotNone(result.reminder)
        assert result.reminder is not None
        self.assertEqual(result.reminder.due_date, date(2027, 1, 3))
        self.assertEqual(result.reminder.priority, "high")
        self.assertEqual(result.final_message, "假 LLM 最终结论：病历已保存，随访提醒已创建。")

        # 第 3 次提醒工具调用的 due_date 故意错 1 天，服务端拒绝；模型据此修正后第 4 次成功
        self.assertEqual(
            fake.requested,
            ["upsert_patient", "save_record", "create_followup_reminder", "create_followup_reminder"],
        )
        self.assertEqual(
            [step.tool_name for step in result.trace],
            ["extract_fields", "upsert_patient", "save_record", "create_followup_reminder", "create_followup_reminder"],
        )
        self.assertEqual(
            [step.status for step in result.trace],
            ["success", "success", "success", "error", "success"],
        )
        self.assertIn("due_date 计算错误", result.trace[3].result["error"])
        self.assertEqual(result.trace[4].result["due_date"], "2027-01-03")

        # 工具返回与错误修正提示都进入 LLM 上下文，最终一次工具返回成功结果
        self.assertEqual(fake.final_messages[-1]["role"], "tool")
        self.assertEqual(json.loads(fake.final_messages[-1]["content"])["due_date"], "2027-01-03")
        self.assertTrue(any("due_date 计算错误" in str(m.get("content", "")) for m in fake.final_messages))
        self.assertEqual(self.fetchall("SELECT COUNT(*) AS c FROM reminders")[0]["c"], 1)
        self.assertEqual(self.fetchall("SELECT COUNT(*) AS c FROM tool_calls")[0]["c"], 5)

    def test_llm_mode_skips_reminder_when_no_schedule(self) -> None:
        sample = get_sample("incomplete")
        extraction = extract_record(sample["text"], TODAY)
        fake = FakeLLM(extraction, TODAY)
        service = AgentService(self.db, self.settings, llm_backend=fake)
        result = service.run(sample["text"], mode="llm", today=TODAY)
        self.assertIsNone(result.reminder)
        self.assertEqual(fake.requested, ["upsert_patient", "save_record"])
        self.assertEqual(fake.final_messages[-1]["role"], "tool")
        self.assertIn("record_id", json.loads(fake.final_messages[-1]["content"]))


if __name__ == "__main__":
    unittest.main()
