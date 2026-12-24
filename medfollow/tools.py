"""Agent 工具定义与执行。

工具是真正的可调用函数：参数经 Pydantic 校验后写入 SQLite，并把参数、结果、
状态和耗时写入 tool_calls 轨迹表。LLM 只能通过这里改数据，不能直接拼 SQL。
"""
from __future__ import annotations

import json
import re
import sqlite3
import time
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any, Callable, Dict, List, Optional, Tuple

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from . import repository
from .schemas import Gender, Medication, Priority, RecordExtraction, TraceStep


class ToolInputError(ValueError):
    """工具业务校验失败：把中文原因返回给 LLM，让它修正后重试。"""


# ---------------------------------------------------------------------------
# 工具参数模型
# ---------------------------------------------------------------------------


class UpsertPatientArgs(BaseModel):
    model_config = ConfigDict(extra="ignore")

    patient_name: Optional[str] = Field(default=None, max_length=50)
    gender: Optional[Gender] = "未知"
    age: Optional[int] = Field(default=None, ge=0, le=120)
    phone: Optional[str] = Field(default=None, max_length=30)


class SaveRecordArgs(BaseModel):
    model_config = ConfigDict(extra="ignore")

    patient_id: int = Field(gt=0)
    visit_date: Optional[date] = None
    department: Optional[str] = Field(default=None, max_length=50)
    diagnosis: Optional[str] = Field(default=None, max_length=200)
    medications: List[Medication] = Field(default_factory=list)
    follow_up_days: Optional[int] = Field(default=None, ge=1, le=365)
    follow_up_instructions: List[str] = Field(default_factory=list)
    red_flags: List[str] = Field(default_factory=list)

    @field_validator("medications", "follow_up_instructions", "red_flags", mode="before")
    @classmethod
    def _none_to_empty(cls, value: Any) -> Any:
        return [] if value is None else value

    @field_validator("follow_up_instructions", "red_flags", mode="after")
    @classmethod
    def _clean_list(cls, value: List[str]) -> List[str]:
        result: List[str] = []
        for item in value:
            text = str(item).strip()
            if text and text not in result:
                result.append(text)
        return result


class CreateReminderArgs(BaseModel):
    model_config = ConfigDict(extra="ignore")

    patient_id: int = Field(gt=0)
    record_id: int = Field(gt=0)
    title: str = Field(min_length=1, max_length=100)
    due_date: date
    note: str = Field(min_length=1, max_length=1000)
    priority: Priority


# ---------------------------------------------------------------------------
# 结构化工具 Schema（OpenAI-compatible function calling）
# ---------------------------------------------------------------------------

_NULLABLE_STRING = {"anyOf": [{"type": "string"}, {"type": "null"}]}
_NULLABLE_INT = {"anyOf": [{"type": "integer"}, {"type": "null"}]}


def _function(name: str, description: str, properties: Dict[str, Any], required: List[str]) -> Dict[str, Any]:
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": {
                "type": "object",
                "properties": properties,
                "required": required,
                "additionalProperties": False,
            },
        },
    }


TOOL_SCHEMAS: Dict[str, Dict[str, Any]] = {
    "upsert_patient": _function(
        "upsert_patient",
        "查找或新建患者档案，返回 patient_id。姓名/性别/年龄/电话必须与已校验抽取结果一致；缺失时姓名传 null（由系统转为“未命名患者”）。",
        {
            "patient_name": {**_NULLABLE_STRING, "description": "患者姓名，缺失时为 null"},
            "gender": {"type": "string", "enum": ["男", "女", "未知"]},
            "age": {**_NULLABLE_INT, "description": "年龄，缺失时为 null"},
            "phone": {**_NULLABLE_STRING, "description": "联系电话，缺失时为 null"},
        },
        ["patient_name", "gender", "age", "phone"],
    ),
    "save_record": _function(
        "save_record",
        "保存结构化病历。所有临床/联系字段必须原样传自抽取结果，禁止改写或补充。patient_id 使用 upsert_patient 的返回值。",
        {
            "patient_id": {"type": "integer", "description": "upsert_patient 返回的患者 id"},
            "visit_date": {**_NULLABLE_STRING, "description": "YYYY-MM-DD，缺失时为 null"},
            "department": {**_NULLABLE_STRING, "description": "科室，缺失时为 null"},
            "diagnosis": {**_NULLABLE_STRING, "description": "诊断原文，缺失时为 null"},
            "medications": {
                "type": "array",
                "description": "用药列表，原样传入",
                "items": {
                    "type": "object",
                    "properties": {
                        "name": {"type": "string"},
                        "dose": {**_NULLABLE_STRING},
                        "frequency": {**_NULLABLE_STRING},
                        "duration": {**_NULLABLE_STRING},
                        "route": {**_NULLABLE_STRING},
                    },
                    "required": ["name"],
                },
            },
            "follow_up_days": {**_NULLABLE_INT, "description": "随访间隔天数，缺失时为 null"},
            "follow_up_instructions": {"type": "array", "items": {"type": "string"}},
            "red_flags": {"type": "array", "items": {"type": "string"}},
        },
        [
            "patient_id",
            "visit_date",
            "department",
            "diagnosis",
            "medications",
            "follow_up_days",
            "follow_up_instructions",
            "red_flags",
        ],
    ),
    "create_followup_reminder": _function(
        "create_followup_reminder",
        "为已保存病历创建模拟站内随访提醒。仅当 follow_up_days 不为 null 时调用。due_date 必须等于 (visit_date 或今天) + follow_up_days 天；red_flags 非空时 priority=high，否则 normal。",
        {
            "patient_id": {"type": "integer", "description": "upsert_patient 返回的患者 id"},
            "record_id": {"type": "integer", "description": "save_record 返回的病历 id"},
            "title": {"type": "string", "description": "提醒标题，如“2型糖尿病随访复诊”"},
            "due_date": {"type": "string", "description": "到期日 YYYY-MM-DD"},
            "note": {"type": "string", "description": "随访事项与警示症状摘要"},
            "priority": {"type": "string", "enum": ["normal", "high"]},
        },
        ["patient_id", "record_id", "title", "due_date", "note", "priority"],
    ),
}


# ---------------------------------------------------------------------------
# 提醒内容的确定性规则
# ---------------------------------------------------------------------------


def expected_due_date(extraction: RecordExtraction, today: date) -> Optional[date]:
    if extraction.follow_up_days is None:
        return None
    base = extraction.visit_date or today
    return base + timedelta(days=extraction.follow_up_days)


def default_priority(extraction: RecordExtraction) -> str:
    return "high" if extraction.red_flags else "normal"


def default_reminder_title(extraction: RecordExtraction) -> str:
    diagnosis = (extraction.diagnosis or "门诊").strip()
    return f"{diagnosis}随访复诊"


def default_reminder_note(extraction: RecordExtraction) -> str:
    parts: List[str] = []
    if extraction.follow_up_instructions:
        parts.append("随访事项：" + "；".join(extraction.follow_up_instructions) + "。")
    else:
        parts.append("随访事项：按医嘱复诊。")
    if extraction.red_flags:
        parts.append("警惕：" + "；".join(extraction.red_flags) + "；出现请立即就医。")
    return " ".join(parts)


# ---------------------------------------------------------------------------
# 运行上下文与轨迹
# ---------------------------------------------------------------------------


@dataclass
class ToolContext:
    conn: sqlite3.Connection
    run_id: int
    source_text: str
    extraction: RecordExtraction
    today: date
    input_hash: str
    step: int = 0
    trace: List[TraceStep] = field(default_factory=list)
    state: Dict[str, Any] = field(default_factory=dict)

    def next_step(self) -> int:
        self.step += 1
        return self.step


def _append_trace(
    ctx: ToolContext,
    kind: str,
    tool_name: str,
    arguments: Dict[str, Any],
    result: Dict[str, Any],
    status: str,
    duration_ms: int,
) -> None:
    step = ctx.next_step()
    entry = TraceStep(
        step=step,
        kind=kind,  # type: ignore[arg-type]
        tool_name=tool_name,
        arguments=arguments,
        result=result,
        status=status,  # type: ignore[arg-type]
        duration_ms=max(0, int(duration_ms)),
    )
    ctx.trace.append(entry)
    repository.add_tool_call(
        ctx.conn,
        ctx.run_id,
        step,
        kind,
        tool_name,
        arguments,
        result,
        status,
        max(0, int(duration_ms)),
    )


def record_extraction_trace(ctx: ToolContext, engine: str, duration_ms: int) -> None:
    _append_trace(
        ctx,
        "extract",
        "extract_fields",
        {"engine": engine, "today": ctx.today.isoformat()},
        {"extraction": ctx.extraction.model_dump(mode="json")},
        "success",
        duration_ms,
    )


# ---------------------------------------------------------------------------
# 工具实现
# ---------------------------------------------------------------------------


def _handler_upsert_patient(ctx: ToolContext, args: UpsertPatientArgs) -> Dict[str, Any]:
    ex = ctx.extraction
    expected_name = ex.patient_name or "未命名患者"
    given_name = (args.patient_name or "").strip() or "未命名患者"
    if given_name != expected_name:
        raise ToolInputError(f"patient_name 必须与抽取结果一致：应为 {expected_name!r}")
    given_gender = args.gender or "未知"
    if given_gender != ex.gender:
        raise ToolInputError(f"gender 必须与抽取结果一致：应为 {ex.gender!r}")
    if args.age != ex.age:
        raise ToolInputError(f"age 必须与抽取结果一致：应为 {ex.age!r}")
    if re.sub(r"\D", "", args.phone or "") != re.sub(r"\D", "", ex.phone or ""):
        raise ToolInputError("phone 必须与抽取结果一致；缺失时传 null")

    patient = repository.upsert_patient(ctx.conn, expected_name, ex.gender, ex.age, ex.phone)
    ctx.state["patient_id"] = patient.id
    ctx.state["patient"] = patient
    return {"patient": patient.model_dump(mode="json")}


def _handler_save_record(ctx: ToolContext, args: SaveRecordArgs) -> Dict[str, Any]:
    ex = ctx.extraction
    if args.patient_id != ctx.state.get("patient_id"):
        raise ToolInputError("patient_id 必须使用 upsert_patient 返回的 id")
    if repository.get_patient(ctx.conn, args.patient_id) is None:
        raise ToolInputError("患者档案不存在，请先调用 upsert_patient")

    mismatches: List[str] = []
    if args.visit_date != ex.visit_date:
        mismatches.append("visit_date")
    if (args.department or "").strip() != (ex.department or "").strip():
        mismatches.append("department")
    if (args.diagnosis or "").strip() != (ex.diagnosis or "").strip():
        mismatches.append("diagnosis")
    if args.medications != ex.medications:
        mismatches.append("medications")
    if args.follow_up_days != ex.follow_up_days:
        mismatches.append("follow_up_days")
    if args.follow_up_instructions != ex.follow_up_instructions:
        mismatches.append("follow_up_instructions")
    if args.red_flags != ex.red_flags:
        mismatches.append("red_flags")
    if mismatches:
        raise ToolInputError(
            "以下字段必须与已校验的结构化抽取结果完全一致，请原样传入：" + "、".join(mismatches)
        )

    record_id = repository.insert_record(
        ctx.conn,
        args.patient_id,
        ex.visit_date,
        ex.department,
        ex.diagnosis,
        ex.medications,
        ex.follow_up_days,
        ex.follow_up_instructions,
        ex.red_flags,
        ctx.source_text,
        ctx.input_hash,
    )
    ctx.state["record_id"] = record_id
    return {
        "record_id": record_id,
        "patient_id": args.patient_id,
        "message": "结构化病历已写入 SQLite",
    }


def _handler_create_reminder(ctx: ToolContext, args: CreateReminderArgs) -> Dict[str, Any]:
    ex = ctx.extraction
    if ex.follow_up_days is None:
        raise ToolInputError("抽取结果未给出明确随访天数，不应创建提醒；请直接给出结论并提示需人工确认随访时间")
    if args.patient_id != ctx.state.get("patient_id"):
        raise ToolInputError("patient_id 必须使用 upsert_patient 返回的 id")
    if args.record_id != ctx.state.get("record_id"):
        raise ToolInputError("record_id 必须使用 save_record 返回的 id")
    record_row = repository.get_record_row(ctx.conn, args.record_id)
    if not record_row or int(record_row["patient_id"]) != args.patient_id:
        raise ToolInputError("病历与患者不匹配，无法创建提醒")

    expected_due = expected_due_date(ex, ctx.today)
    if expected_due is None:
        raise ToolInputError("无法计算复诊日期")
    if args.due_date != expected_due:
        raise ToolInputError(
            f"due_date 计算错误：应为 {expected_due.isoformat()}（就诊日期或今天 + {ex.follow_up_days} 天）"
        )
    expected_priority = default_priority(ex)
    if args.priority != expected_priority:
        raise ToolInputError(
            f"priority 不符合规则：red_flags 非空时应为 high，否则为 normal；此处应为 {expected_priority}"
        )
    title = args.title.strip()
    note = args.note.strip()
    if not title or not note:
        raise ToolInputError("title 和 note 不能为空")

    reminder = repository.create_reminder(
        ctx.conn,
        args.patient_id,
        args.record_id,
        title,
        expected_due,
        expected_priority,
        note,
    )
    ctx.state["reminder_id"] = reminder.id
    ctx.state["reminder"] = reminder
    return {
        "reminder_id": reminder.id,
        "patient_id": reminder.patient_id,
        "record_id": reminder.record_id,
        "due_date": reminder.due_date.isoformat(),
        "priority": reminder.priority,
        "status": reminder.status,
        "delivery": "模拟站内提醒（未真实发送）",
    }


_ARG_MODELS: Dict[str, Any] = {
    "upsert_patient": UpsertPatientArgs,
    "save_record": SaveRecordArgs,
    "create_followup_reminder": CreateReminderArgs,
}

_HANDLERS: Dict[str, Callable[[ToolContext, Any], Dict[str, Any]]] = {
    "upsert_patient": _handler_upsert_patient,
    "save_record": _handler_save_record,
    "create_followup_reminder": _handler_create_reminder,
}


def _format_validation_error(exc: ValidationError) -> str:
    parts: List[str] = []
    for error in exc.errors():
        location = ".".join(str(item) for item in error.get("loc", ()))
        parts.append(f"{location}: {error.get('msg', 'invalid value')}")
    return "; ".join(parts) or "invalid arguments"


def execute_tool(ctx: ToolContext, name: str, raw_args: Any) -> Tuple[bool, Dict[str, Any]]:
    """执行工具并记录轨迹；预期内的参数/业务错误返回 (False, {'ok': False, 'error': ...})。"""

    started = time.perf_counter()

    def elapsed_ms() -> int:
        return int(round((time.perf_counter() - started) * 1000))

    parsed: Any = raw_args
    parse_error: Optional[str] = None
    if isinstance(raw_args, str):
        try:
            parsed = json.loads(raw_args or "{}")
        except json.JSONDecodeError as exc:
            parse_error = f"工具参数不是合法 JSON：{exc.msg}"
    if parse_error is None and not isinstance(parsed, dict):
        parse_error = "工具参数必须是一个 JSON 对象"

    if parse_error is not None:
        result = {"ok": False, "error": parse_error}
        safe_raw = raw_args if isinstance(raw_args, str) else repr(raw_args)
        _append_trace(
            ctx,
            "tool",
            name,
            {"raw": safe_raw[:800]},
            result,
            "error",
            elapsed_ms(),
        )
        return False, result

    if name not in _ARG_MODELS:
        result = {"ok": False, "error": f"未知工具：{name}"}
        _append_trace(ctx, "tool", name, parsed, result, "error", elapsed_ms())
        return False, result

    try:
        args = _ARG_MODELS[name].model_validate(parsed)
    except ValidationError as exc:
        error = "参数校验失败：" + _format_validation_error(exc)
        result = {"ok": False, "error": error}
        _append_trace(ctx, "tool", name, parsed, result, "error", elapsed_ms())
        return False, result

    safe_args = args.model_dump(mode="json")
    try:
        output = _HANDLERS[name](ctx, args)
    except ToolInputError as exc:
        result = {"ok": False, "error": str(exc)}
        _append_trace(ctx, "tool", name, safe_args, result, "error", elapsed_ms())
        return False, result

    result = dict(output)
    result.setdefault("ok", True)
    # 轨迹中记录工具返回值；某些模型期望的文本 JSON 会由调用方序列化后回填
    _append_trace(ctx, "tool", name, safe_args, result, "success", elapsed_ms())
    return True, result
