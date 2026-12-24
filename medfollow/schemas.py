"""Pydantic 数据契约：结构化抽取、工具调用轨迹、API 响应。"""
from __future__ import annotations

import re
from datetime import date
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

Gender = Literal["男", "女", "未知"]
Priority = Literal["normal", "high"]
ReminderStatus = Literal["pending", "done"]


def _clean_text(value: Any) -> Any:
    if isinstance(value, str):
        value = value.strip()
        return value or None
    return value


class Medication(BaseModel):
    """单条用药信息。"""

    model_config = ConfigDict(extra="ignore")

    name: str = Field(min_length=1, max_length=80, description="药品通用名/原文名称")
    dose: Optional[str] = Field(default=None, max_length=40, description="单次剂量，如 0.5g、20mg")
    frequency: Optional[str] = Field(default=None, max_length=40, description="频次，如 每日两次、每晚一次")
    duration: Optional[str] = Field(default=None, max_length=40, description="疗程，如 共7天")
    route: Optional[str] = Field(default=None, max_length=40, description="给药途径，如 口服、外用")

    @field_validator("name", mode="before")
    @classmethod
    def _clean_name(cls, value: Any) -> str:
        if value is None:
            return ""
        return str(value).strip()

    @field_validator("dose", "frequency", "duration", "route", mode="before")
    @classmethod
    def _clean_optional(cls, value: Any) -> Any:
        return _clean_text(value)


class RecordExtraction(BaseModel):
    """从病历原文中抽取出的结构化字段（不做诊断推断）。"""

    model_config = ConfigDict(extra="ignore")

    patient_name: Optional[str] = Field(default=None, max_length=50, description="患者姓名；原文没有则为 null")
    gender: Gender = Field(default="未知", description="男、女；无法判断时为 未知")
    age: Optional[int] = Field(default=None, ge=0, le=120, description="年龄（周岁整数）")
    phone: Optional[str] = Field(default=None, max_length=24, description="联系电话")
    visit_date: Optional[date] = Field(default=None, description="就诊日期，格式 YYYY-MM-DD")
    department: Optional[str] = Field(default=None, max_length=50, description="就诊科室")
    diagnosis: Optional[str] = Field(default=None, max_length=200, description="诊断原文，不改写")
    medications: List[Medication] = Field(default_factory=list, description="用药列表")
    follow_up_days: Optional[int] = Field(
        default=None,
        ge=1,
        le=365,
        description="明确写出的复诊/复查间隔（天）：1周=7，1个月=30；未写明或仅“不适随诊”则为 null",
    )
    follow_up_instructions: List[str] = Field(default_factory=list, description="医嘱/随访事项，拆成短句")
    red_flags: List[str] = Field(default_factory=list, description="需立即就医的警示症状，拆成短句")
    missing_fields: List[str] = Field(default_factory=list, description="由系统计算，模型无需填写")

    @field_validator("patient_name", "department", "diagnosis", mode="before")
    @classmethod
    def _clean_text_fields(cls, value: Any) -> Any:
        return _clean_text(value)

    @field_validator("gender", mode="before")
    @classmethod
    def _clean_gender(cls, value: Any) -> Any:
        if value in ("男", "女"):
            return value
        return "未知"

    @field_validator("phone", mode="before")
    @classmethod
    def _clean_phone(cls, value: Any) -> Any:
        if value is None:
            return None
        text = str(value).strip()
        digits = re.sub(r"\D", "", text)
        if not (7 <= len(digits) <= 20):
            return None
        cleaned = re.sub(r"[^\d+\-]", "", text).strip("-")
        return cleaned or digits

    @field_validator("follow_up_instructions", "red_flags", mode="before")
    @classmethod
    def _clean_string_list(cls, value: Any) -> List[str]:
        if value is None:
            return []
        if isinstance(value, str):
            value = [value]
        result: List[str] = []
        if not isinstance(value, (list, tuple)):
            return result
        for item in value:
            if item is None:
                continue
            text = str(item).strip(" \t\r\n。；;，,")
            if text and text not in result:
                result.append(text)
        return result

    @model_validator(mode="after")
    def _compute_missing(self) -> "RecordExtraction":
        missing: List[str] = []
        if not self.patient_name:
            missing.append("patient_name")
        if self.gender == "未知":
            missing.append("gender")
        if self.age is None:
            missing.append("age")
        if not self.phone:
            missing.append("phone")
        if self.visit_date is None:
            missing.append("visit_date")
        if not self.diagnosis:
            missing.append("diagnosis")
        if not self.medications:
            missing.append("medications")
        if self.follow_up_days is None:
            missing.append("follow_up_days")
        self.missing_fields = missing
        return self


class AgentRunRequest(BaseModel):
    text: str
    mode: Literal["rule", "llm"] = "rule"


class PatientOut(BaseModel):
    id: int
    name: str
    gender: str
    age: Optional[int] = None
    phone: Optional[str] = None
    created_at: str


class ReminderOut(BaseModel):
    id: int
    patient_id: int
    record_id: int
    title: str
    due_date: date
    status: ReminderStatus
    priority: Priority
    note: str
    created_at: str
    completed_at: Optional[str] = None


class ReminderView(ReminderOut):
    patient_name: str
    patient_age: Optional[int] = None
    patient_gender: str = "未知"
    patient_phone: Optional[str] = None
    diagnosis: Optional[str] = None
    is_overdue: bool = False
    days_until_due: int = 0


class TraceStep(BaseModel):
    step: int
    kind: Literal["extract", "tool"]
    tool_name: str
    arguments: Dict[str, Any]
    result: Dict[str, Any]
    status: Literal["success", "error"]
    duration_ms: int


class AgentResult(BaseModel):
    run_id: int
    mode: Literal["rule", "llm"]
    engine: str
    deduplicated: bool = False
    extraction: RecordExtraction
    patient: PatientOut
    record_id: int
    reminder: Optional[ReminderOut] = None
    final_message: str
    trace: List[TraceStep] = Field(default_factory=list)


class DashboardStats(BaseModel):
    patients: int = 0
    pending: int = 0
    overdue: int = 0
    completed: int = 0
    unscheduled: int = 0


class UnscheduledView(BaseModel):
    record_id: int
    patient_id: int
    patient_name: str
    patient_gender: str = "未知"
    patient_age: Optional[int] = None
    diagnosis: Optional[str] = None
    created_at: str
    reason: str = "病历未给出明确随访时间，未自动创建提醒"


class DashboardResponse(BaseModel):
    today: date
    stats: DashboardStats
    reminders: List[ReminderView] = Field(default_factory=list)
    unscheduled: List[UnscheduledView] = Field(default_factory=list)


class SeedResponse(BaseModel):
    created: int
    skipped: int
    dashboard: DashboardResponse


class HealthResponse(BaseModel):
    status: str = "ok"
    llm_configured: bool = False
    llm_model: Optional[str] = None
