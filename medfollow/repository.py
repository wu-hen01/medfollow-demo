"""SQLite 数据访问层：所有读写集中在此，便于测试与审计。"""
from __future__ import annotations

import json
import sqlite3
from datetime import date, datetime
from typing import Any, Dict, List, Optional

from .database import Database
from .schemas import (
    AgentResult,
    DashboardResponse,
    DashboardStats,
    Medication,
    PatientOut,
    RecordExtraction,
    ReminderOut,
    ReminderView,
    UnscheduledView,
)


def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


# ---------------------------------------------------------------------------
# 行转换
# ---------------------------------------------------------------------------


def _row_to_patient(row: sqlite3.Row) -> PatientOut:
    return PatientOut(
        id=int(row["id"]),
        name=row["name"],
        gender=row["gender"] or "未知",
        age=row["age"],
        phone=row["phone"],
        created_at=row["created_at"],
    )


def _row_to_reminder(row: sqlite3.Row) -> ReminderOut:
    return ReminderOut(
        id=int(row["id"]),
        patient_id=int(row["patient_id"]),
        record_id=int(row["record_id"]),
        title=row["title"],
        due_date=date.fromisoformat(row["due_date"]),
        status=row["status"],
        priority=row["priority"],
        note=row["note"],
        created_at=row["created_at"],
        completed_at=row["completed_at"],
    )


# ---------------------------------------------------------------------------
# 患者 / 病历 / 提醒
# ---------------------------------------------------------------------------


def upsert_patient(
    conn: sqlite3.Connection,
    name: str,
    gender: str,
    age: Optional[int],
    phone: Optional[str],
) -> PatientOut:
    """按“姓名+手机号”优先匹配已有患者；无手机号时按“姓名+年龄”匹配。"""

    clean_name = (name or "").strip() or "未命名患者"
    clean_gender = gender if gender in ("男", "女") else "未知"
    clean_age = age if (age is not None and 0 <= age <= 120) else None
    clean_phone = (phone or "").strip() or None

    if clean_phone:
        row = conn.execute(
            "SELECT * FROM patients WHERE name = ? AND phone = ? ORDER BY id LIMIT 1",
            (clean_name, clean_phone),
        ).fetchone()
    elif clean_age is not None:
        row = conn.execute(
            "SELECT * FROM patients WHERE name = ? AND age = ? AND phone IS NULL ORDER BY id LIMIT 1",
            (clean_name, clean_age),
        ).fetchone()
    else:
        row = conn.execute(
            "SELECT * FROM patients WHERE name = ? AND phone IS NULL ORDER BY id LIMIT 1",
            (clean_name,),
        ).fetchone()

    now = now_iso()
    if row:
        merged_gender = row["gender"] if row["gender"] in ("男", "女") else clean_gender
        merged_age = row["age"] if row["age"] is not None else clean_age
        merged_phone = row["phone"] or clean_phone
        conn.execute(
            "UPDATE patients SET gender = ?, age = ?, phone = ?, updated_at = ? WHERE id = ?",
            (merged_gender, merged_age, merged_phone, now, row["id"]),
        )
        patient_id = int(row["id"])
    else:
        cursor = conn.execute(
            "INSERT INTO patients (name, gender, age, phone, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?)",
            (clean_name, clean_gender, clean_age, clean_phone, now, now),
        )
        patient_id = int(cursor.lastrowid)

    saved = conn.execute("SELECT * FROM patients WHERE id = ?", (patient_id,)).fetchone()
    return _row_to_patient(saved)


def get_patient(conn: sqlite3.Connection, patient_id: int) -> Optional[PatientOut]:
    row = conn.execute("SELECT * FROM patients WHERE id = ?", (patient_id,)).fetchone()
    return _row_to_patient(row) if row else None


def insert_record(
    conn: sqlite3.Connection,
    patient_id: int,
    visit_date: Optional[date],
    department: Optional[str],
    diagnosis: Optional[str],
    medications: List[Medication],
    follow_up_days: Optional[int],
    follow_up_instructions: List[str],
    red_flags: List[str],
    source_text: str,
    input_hash: str,
) -> int:
    now = now_iso()
    cursor = conn.execute(
        """
        INSERT INTO records (
            patient_id, visit_date, department, diagnosis, medications_json,
            follow_up_days, instructions_json, red_flags_json, source_text, input_hash, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            patient_id,
            visit_date.isoformat() if visit_date else None,
            department,
            diagnosis,
            json.dumps([m.model_dump(mode="json") for m in medications], ensure_ascii=False),
            follow_up_days,
            json.dumps(follow_up_instructions, ensure_ascii=False),
            json.dumps(red_flags, ensure_ascii=False),
            source_text,
            input_hash,
            now,
        ),
    )
    return int(cursor.lastrowid)


def get_record_row(conn: sqlite3.Connection, record_id: int) -> Optional[sqlite3.Row]:
    return conn.execute("SELECT * FROM records WHERE id = ?", (record_id,)).fetchone()


def create_reminder(
    conn: sqlite3.Connection,
    patient_id: int,
    record_id: int,
    title: str,
    due_date: date,
    priority: str,
    note: str,
) -> ReminderOut:
    now = now_iso()
    clean_priority = priority if priority in ("normal", "high") else "normal"
    cursor = conn.execute(
        """
        INSERT INTO reminders (
            patient_id, record_id, title, due_date, status, priority, note, created_at
        ) VALUES (?, ?, ?, ?, 'pending', ?, ?, ?)
        """,
        (patient_id, record_id, title.strip(), due_date.isoformat(), clean_priority, note.strip(), now),
    )
    row = conn.execute("SELECT * FROM reminders WHERE id = ?", (cursor.lastrowid,)).fetchone()
    return _row_to_reminder(row)


def get_reminder(conn: sqlite3.Connection, reminder_id: int) -> Optional[ReminderOut]:
    row = conn.execute("SELECT * FROM reminders WHERE id = ?", (reminder_id,)).fetchone()
    return _row_to_reminder(row) if row else None


def set_reminder_status(conn: sqlite3.Connection, reminder_id: int, status: str) -> Optional[ReminderOut]:
    row = conn.execute("SELECT id FROM reminders WHERE id = ?", (reminder_id,)).fetchone()
    if not row:
        return None
    completed_at = now_iso() if status == "done" else None
    conn.execute(
        "UPDATE reminders SET status = ?, completed_at = ? WHERE id = ?",
        (status, completed_at, reminder_id),
    )
    return get_reminder(conn, reminder_id)


# ---------------------------------------------------------------------------
# Agent 运行 / 工具轨迹
# ---------------------------------------------------------------------------


def create_run(conn: sqlite3.Connection, input_text: str, input_hash: str, mode: str) -> int:
    now = now_iso()
    cursor = conn.execute(
        """
        INSERT INTO agent_runs (input_text, input_hash, mode, created_at)
        VALUES (?, ?, ?, ?)
        """,
        (input_text, input_hash, mode, now),
    )
    return int(cursor.lastrowid)


def finish_run(
    conn: sqlite3.Connection,
    run_id: int,
    engine: str,
    extraction: RecordExtraction,
    final_message: str,
    result: AgentResult,
) -> None:
    conn.execute(
        """
        UPDATE agent_runs
        SET engine = ?, extraction_json = ?, final_message = ?, result_json = ?,
            patient_id = ?, record_id = ?, reminder_id = ?
        WHERE id = ?
        """,
        (
            engine,
            extraction.model_dump_json(),
            final_message,
            result.model_dump_json(),
            result.patient.id,
            result.record_id,
            result.reminder.id if result.reminder else None,
            run_id,
        ),
    )


def add_tool_call(
    conn: sqlite3.Connection,
    run_id: int,
    step_no: int,
    kind: str,
    tool_name: str,
    arguments: Dict[str, Any],
    result: Dict[str, Any],
    status: str,
    duration_ms: int,
) -> None:
    conn.execute(
        """
        INSERT INTO tool_calls (
            run_id, step_no, kind, tool_name, arguments_json, result_json, status, duration_ms, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            run_id,
            step_no,
            kind,
            tool_name,
            json.dumps(arguments, ensure_ascii=False, default=str),
            json.dumps(result, ensure_ascii=False, default=str),
            status,
            int(duration_ms),
            now_iso(),
        ),
    )


def get_run_result_by_hash(conn: sqlite3.Connection, input_hash: str) -> Optional[AgentResult]:
    row = conn.execute(
        "SELECT result_json FROM agent_runs WHERE input_hash = ?", (input_hash,)
    ).fetchone()
    if not row or not row["result_json"] or row["result_json"] == "{}":
        return None
    try:
        return AgentResult.model_validate_json(row["result_json"])
    except Exception:
        return None


def get_run_row(conn: sqlite3.Connection, run_id: int) -> Optional[sqlite3.Row]:
    return conn.execute("SELECT * FROM agent_runs WHERE id = ?", (run_id,)).fetchone()


def list_tool_calls(conn: sqlite3.Connection, run_id: int) -> List[sqlite3.Row]:
    return conn.execute(
        "SELECT * FROM tool_calls WHERE run_id = ? ORDER BY step_no ASC, id ASC", (run_id,)
    ).fetchall()


# ---------------------------------------------------------------------------
# 工作台视图
# ---------------------------------------------------------------------------


def list_reminder_views(conn: sqlite3.Connection, today: date) -> List[ReminderView]:
    rows = conn.execute(
        """
        SELECT r.*, p.name AS patient_name, p.age AS patient_age,
               p.gender AS patient_gender, p.phone AS patient_phone,
               rec.diagnosis AS diagnosis
        FROM reminders r
        JOIN patients p ON p.id = r.patient_id
        JOIN records rec ON rec.id = r.record_id
        ORDER BY CASE WHEN r.status = 'pending' THEN 0 ELSE 1 END,
                 r.due_date ASC, r.id DESC
        """
    ).fetchall()
    views: List[ReminderView] = []
    for row in rows:
        due = date.fromisoformat(row["due_date"])
        days = (due - today).days
        views.append(
            ReminderView(
                id=int(row["id"]),
                patient_id=int(row["patient_id"]),
                record_id=int(row["record_id"]),
                title=row["title"],
                due_date=due,
                status=row["status"],
                priority=row["priority"],
                note=row["note"],
                created_at=row["created_at"],
                completed_at=row["completed_at"],
                patient_name=row["patient_name"],
                patient_age=row["patient_age"],
                patient_gender=row["patient_gender"] or "未知",
                patient_phone=row["patient_phone"],
                diagnosis=row["diagnosis"],
                is_overdue=row["status"] == "pending" and days < 0,
                days_until_due=days,
            )
        )
    return views


def list_unscheduled(conn: sqlite3.Connection) -> List[UnscheduledView]:
    rows = conn.execute(
        """
        SELECT rec.id AS record_id, rec.patient_id, p.name AS patient_name,
               p.gender AS patient_gender, p.age AS patient_age,
               rec.diagnosis, rec.created_at
        FROM records rec
        JOIN patients p ON p.id = rec.patient_id
        LEFT JOIN reminders r ON r.record_id = rec.id
        WHERE r.id IS NULL
        ORDER BY rec.id DESC
        """
    ).fetchall()
    return [
        UnscheduledView(
            record_id=int(row["record_id"]),
            patient_id=int(row["patient_id"]),
            patient_name=row["patient_name"],
            patient_gender=row["patient_gender"] or "未知",
            patient_age=row["patient_age"],
            diagnosis=row["diagnosis"],
            created_at=row["created_at"],
        )
        for row in rows
    ]


def build_dashboard(db: Database, today: date) -> DashboardResponse:
    conn = db.connect()
    try:
        reminders = list_reminder_views(conn, today)
        unscheduled = list_unscheduled(conn)
        patient_count = int(conn.execute("SELECT COUNT(*) AS c FROM patients").fetchone()["c"])
    finally:
        conn.close()

    pending = sum(1 for r in reminders if r.status == "pending")
    overdue = sum(1 for r in reminders if r.is_overdue)
    completed = sum(1 for r in reminders if r.status == "done")
    stats = DashboardStats(
        patients=patient_count,
        pending=pending,
        overdue=overdue,
        completed=completed,
        unscheduled=len(unscheduled),
    )
    return DashboardResponse(today=today, stats=stats, reminders=reminders, unscheduled=unscheduled)
