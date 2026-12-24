"""本地可解释规则抽取器。

设计目标：无网络、无 API Key 也能稳定演示「病历原文 -> 结构化字段」。
复杂/自由文本可切换到 LLM 抽取（见 llm.py），本地规则仍作为离线兜底。
"""
from __future__ import annotations

import re
from datetime import date
from typing import List, Optional

from .schemas import Medication, RecordExtraction

_CN_NUM = {"零": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}


def _parse_number(token: str) -> Optional[int]:
    token = token.strip()
    if token.isdigit():
        return int(token)
    if not token:
        return None
    if token in _CN_NUM:
        return _CN_NUM[token]
    if "十" in token:
        left, _, right = token.partition("十")
        tens = _CN_NUM.get(left, 1) if left else 1
        ones = _CN_NUM.get(right, 0) if right else 0
        if left and left not in _CN_NUM:
            return None
        if right and right not in _CN_NUM:
            return None
        return tens * 10 + ones
    return None


def normalize_text(text: str) -> str:
    """统一换行与首尾空白，保留原文语义和标点。"""

    return text.replace("\r\n", "\n").replace("\r", "\n").strip()


# ---------------------------------------------------------------------------
# 基础字段
# ---------------------------------------------------------------------------

_NAME_PATTERNS = [
    re.compile(r"(?:患者|病人)\s*[:：]?\s*([\u4e00-\u9fa5·]{2,4}?)(?=[，,。；;\s]|男|女|\d|$)"),
    re.compile(r"姓名\s*[:：]\s*([\u4e00-\u9fa5·]{2,4}?)(?=[，,。；;\s]|男|女|\d|$)"),
]


def extract_name(text: str) -> Optional[str]:
    for pattern in _NAME_PATTERNS:
        match = pattern.search(text)
        if match:
            return match.group(1).strip()
    # 很多门诊病历省略“患者”二字，直接以“姓名，性别，年龄”开头
    head = text[:40]
    match = re.match(r"^\s*([\u4e00-\u9fa5·]{2,4}?)(?=[，,。；;\s]|男|女|\d|$)", head)
    if match and re.search(r"(?:^|[，,。；;\s])(?:性别\s*[:：]?\s*)?(?:男|女)", head):
        return match.group(1).strip()
    return None


def extract_gender(text: str) -> str:
    match = re.search(r"性别\s*[:：]?\s*(男|女)", text)
    if not match:
        head = text[:90]
        match = re.search(
            r"(?:^|[，,。；;\s])(男|女)(?:性)?(?=[，,。；;\s]|\d|岁|$)",
            head,
        )
    return match.group(1) if match else "未知"


def extract_age(text: str) -> Optional[int]:
    match = re.search(r"(?:年龄\s*[:：]?\s*)?(\d{1,3})\s*岁", text)
    if not match:
        return None
    age = int(match.group(1))
    return age if 0 <= age <= 120 else None


def extract_phone(text: str) -> Optional[str]:
    match = re.search(r"(?<!\d)(1[3-9]\d{9})(?!\d)", text)
    if match:
        return match.group(1)
    match = re.search(r"(?:联系电话|电话|手机)\s*[:：]?\s*([0-9+\-]{7,20})", text)
    return match.group(1) if match else None


def extract_visit_date(text: str, today: date) -> Optional[date]:
    match = re.search(r"(20\d{2})\s*[-/.年]\s*(\d{1,2})\s*[-/.月]\s*(\d{1,2})\s*日?", text)
    if match:
        try:
            parsed = date(int(match.group(1)), int(match.group(2)), int(match.group(3)))
            if 1990 <= parsed.year <= 2100:
                return parsed
        except ValueError:
            pass
    if re.search(r"(?:今日|今天|当日)(?:出院|就诊|门诊|复诊)?", text):
        return today
    return None


_DEPT_PATTERNS = [
    re.compile(r"就诊于\s*([\u4e00-\u9fa5]{2,8}?科)"),
    re.compile(r"(?:^|[，,。；;\s\d]|后|于|在)([\u4e00-\u9fa5]{2,7}?科)\s*(?:复诊|门诊|就诊|随诊)"),
    re.compile(r"(?:科室|就诊科室)\s*[:：]\s*([\u4e00-\u9fa5]{2,10})"),
]


def extract_department(text: str) -> Optional[str]:
    for pattern in _DEPT_PATTERNS:
        match = pattern.search(text)
        if match:
            department = match.group(1).strip()
            # 去掉“1周后”“2天后”之类被误带进来的时间前缀
            department = re.sub(
                r"^(?:[一二两三四五六七八九十\d]*(?:个)?(?:周|天|日|月|年)(?:以后|之后|后)?)+",
                "",
                department,
            ).strip()
            if len(department) >= 2:
                return department
    return None


_DIAGNOSIS_PATTERNS = [
    re.compile(r"(?:初步诊断|门诊诊断|出院诊断|诊断)\s*(?:为|是)?\s*[:：]?\s*([^。；;\n]+)"),
    re.compile(r"(?:行|实施了?|接受了?)\s*([^，,。；;\n]{2,30}?(?:切除术|手术|成形术|置换术|介入术|消融术|修补术|引流术))"),
]


def extract_diagnosis(text: str) -> Optional[str]:
    for index, pattern in enumerate(_DIAGNOSIS_PATTERNS):
        match = pattern.search(text)
        if not match:
            continue
        diagnosis = match.group(1).strip(" \t，,。；;")
        # 处理“诊断：2型糖尿病，予二甲双胍……”这类用逗号续写医嘱的写法
        diagnosis = re.split(
            r"[，,]\s*(?=(?:予|给予|嘱|建议|继续|口服|服用|加用))",
            diagnosis,
            maxsplit=1,
        )[0].strip(" \t，,。；;")
        if index == 1:
            diagnosis = diagnosis + ("后" if diagnosis.endswith("术") else "术后")
        if diagnosis:
            return diagnosis[:200]
    return None


# ---------------------------------------------------------------------------
# 用药
# ---------------------------------------------------------------------------

_DRUG_FORMS = [
    "肠溶片", "缓释片", "控释片", "分散片", "咀嚼片", "含片",
    "缓释胶囊", "肠溶胶囊", "软胶囊", "胶囊", "颗粒", "口服液", "口服溶液",
    "注射液", "混悬液", "滴眼液", "喷雾剂", "吸入剂", "乳膏", "软膏", "凝胶",
    "贴剂", "滴剂", "糖浆", "片", "丸", "散", "贴",
]
_DRUG_RE = re.compile(
    r"([\u4e00-\u9fa5A-Za-z][\u4e00-\u9fa5A-Za-z0-9\-]{0,24}?(?:"
    + "|".join(re.escape(form) for form in _DRUG_FORMS)
    + r"))(?:\s*(\d+(?:\.\d+)?\s*(?:mg|g|μg|ug|ml|mL|IU|万单位|单位)))?"
)
_DRUG_PREFIX_RE = re.compile(
    r"^(?:出院医嘱|门诊医嘱|医嘱|嘱托|嘱|给予|予|继续|长期|规律|定时|按需|"
    r"口服|服用|使用|加用|改用|维持|配合|今予|现予|自备|建议|请|应|开始|予以)+"
)
_FREQ_RE = re.compile(
    r"每日[一二两三四五六七八九十\d]+次|每天[一二两三四五六七八九十\d]+次|"
    r"每晚[一二两三四五六七八九十\d]*次?|每[一二两三四五六七八九十\d]+小时一次|"
    r"每[一二两三四五六七八九十\d]+小时[一二两三四五六七八九十\d]*次|"
    r"每周[一二两三四五六七八九十\d]+次|隔日一次|隔日[一二两三四五六七八九十\d]+次|"
    r"必要时|睡前|晨起|"
    r"一日[一二两三四五六七八九十\d]+次|每日一次|bid|tid|qd|qod|prn",
    re.IGNORECASE,
)
_DURATION_RE = re.compile(r"(?:共|连用|疗程|服用|口服|用)\s*(\d+\s*(?:天|日|周|个月|月))")
_ROUTE_RE = re.compile(r"(口服|外用|静脉滴注|静滴|静脉注射|肌内注射|肌注|皮下注射|雾化吸入|舌下含服|含服|鼻饲|涂患处)")


def _strip_drug_prefix(name: str) -> str:
    previous = None
    current = name
    while previous != current:
        previous = current
        current = _DRUG_PREFIX_RE.sub("", current, count=1)
    return current.strip()


def extract_medications(text: str) -> List[Medication]:
    matches = list(_DRUG_RE.finditer(text))
    medications: List[Medication] = []
    seen = set()
    for index, match in enumerate(matches):
        raw_name = match.group(1)
        name = _strip_drug_prefix(raw_name)
        if not name or len(name) < 2 or len(name) > 30:
            continue

        segment_end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        tail = text[match.end():segment_end]
        tail = re.split(r"[。；;\n]", tail, maxsplit=1)[0]

        dose = re.sub(r"\s+", "", match.group(2)) if match.group(2) else None
        frequency_match = _FREQ_RE.search(tail)
        frequency = frequency_match.group(0) if frequency_match else None
        duration_match = _DURATION_RE.search(tail)
        duration = re.sub(r"\s+", "", duration_match.group(1)) if duration_match else None
        route_match = _ROUTE_RE.search(tail)
        route = route_match.group(1) if route_match else None

        key = (name, dose, frequency, duration, route)
        if key in seen:
            continue
        seen.add(key)
        medications.append(
            Medication(name=name, dose=dose, frequency=frequency, duration=duration, route=route)
        )
    return medications


# ---------------------------------------------------------------------------
# 随访间隔
# ---------------------------------------------------------------------------

_FOLLOW_UP_RE = re.compile(
    r"(\d+|[一二两三四五六七八九十]+)\s*(个月|月|周|天|日)\s*(?:后)?\s*"
    r"[^，,。；;\n]{0,12}?(?:复诊|复查|随访|门诊|拆线|返院)"
)
_UNIT_DAYS = {"天": 1, "日": 1, "周": 7, "月": 30, "个月": 30}


def extract_follow_up_days(text: str) -> Optional[int]:
    for match in _FOLLOW_UP_RE.finditer(text):
        number = _parse_number(match.group(1))
        if number is None:
            continue
        days = number * _UNIT_DAYS[match.group(2)]
        if 1 <= days <= 365:
            return days
    return None


# ---------------------------------------------------------------------------
# 医嘱 / 警示症状
# ---------------------------------------------------------------------------

_INSTRUCTION_KEYWORDS = (
    "饮食", "监测", "测血压", "测血糖", "复查", "复诊", "随访", "随诊", "记录",
    "保持", "避免", "戒烟", "限酒", "休息", "运动", "拆线", "换药", "服药",
    "用药", "护理", "伤口", "切口", "低盐", "低脂", "健康教育", "观察", "携带", "预约",
)
_LIFESTYLE_KEYWORDS = (
    "饮食", "监测", "测血压", "测血糖", "复查", "复诊", "随访", "随诊", "记录",
    "保持", "避免", "戒烟", "限酒", "休息", "运动", "拆线", "换药", "护理", "伤口",
    "切口", "低盐", "低脂", "健康教育", "观察", "携带", "预约",
)
_WARNING_SENTENCE_RE = re.compile(
    r"立即\s*(?:就医|就诊|拨打|返院|来院|复诊)|马上\s*(?:就医|就诊)|迅速\s*(?:就医|就诊)|"
    r"及时\s*(?:就医|就诊|返院)|拨打\s*(?:120|急救电话)|呼叫\s*120|到急诊|急诊就诊|"
    r"(?:如|若|如果|一旦)\s*(?:出现|突发)"
)
_DIRECTIVE_PREFIX_RE = re.compile(
    r"^(?:(?:出院|门诊)?医嘱|嘱托|嘱|建议|注意|并|且|同时)\s*[:：]?\s*"
)


def _split_sentences(text: str) -> List[str]:
    return [part.strip() for part in re.split(r"[。；;！!\n]+", text) if part.strip()]


def extract_instructions(text: str) -> List[str]:
    instructions: List[str] = []
    for sentence in _split_sentences(text):
        if _WARNING_SENTENCE_RE.search(sentence):
            continue
        for raw_clause in re.split(r"[，,、]", sentence):
            clause = raw_clause.strip(" \t：:。；;")
            for _ in range(2):
                clause = _DIRECTIVE_PREFIX_RE.sub("", clause, count=1).strip(" \t：:。；;")
            if len(clause) < 2:
                continue
            if _WARNING_SENTENCE_RE.search(clause):
                continue
            if re.match(r"^\d{4}\s*[-/.年]", clause):
                continue
            if "复诊" in clause and not re.search(r"(?:后|按时|定期|择期|提前|及时|复诊时间|复诊日期)", clause):
                # 跳过“2026-12-18 心内科复诊”这类就诊经过描述
                continue
            if not any(keyword in clause for keyword in _INSTRUCTION_KEYWORDS):
                continue
            if _DRUG_RE.search(clause) and not any(keyword in clause for keyword in _LIFESTYLE_KEYWORDS):
                # 纯用药医嘱已进入 medications，不重复塞进随访事项
                continue
            if clause not in instructions:
                instructions.append(clause)
    return instructions


_FLAG_PREFIX_RE = re.compile(r"^(?:(?:出院|门诊)?医嘱\s*[:：]?\s*)?(?:如|若|如果|一旦)?\s*(?:出现|突发)?\s*")
_FLAG_SUFFIX_RE = re.compile(
    r"[，,；;\s]*(?:(?:请|应|需|要|并|或)\s*)*(?:立即|马上|迅速|及时)?\s*"
    r"(?:就医|就诊|拨打\s*120|拨打急救电话|呼叫\s*120|返院|来院|到急诊(?:就诊)?|急诊(?:治疗)?)"
    r"(?:\s*或\s*(?:拨打\s*120|立即就医|就诊|返院))?[。.!！]*$"
)


def extract_red_flags(text: str) -> List[str]:
    flags: List[str] = []
    for sentence in _split_sentences(text):
        if not _WARNING_SENTENCE_RE.search(sentence):
            continue
        body = _FLAG_PREFIX_RE.sub("", sentence, count=1).strip()
        body = _FLAG_SUFFIX_RE.sub("", body, count=1).strip(" \t，,。；;")
        if not body:
            body = sentence.strip()
        parts = re.split(r"[、，,；;]|\s*或\s*", body)
        found: List[str] = []
        for part in parts:
            item = part.strip(" \t。.!！，,；;：:")
            item = re.sub(r"^(?:或|及|和|或者)\s*", "", item)
            item = re.sub(r"^(?:出现|突发)\s*", "", item)
            if len(item) >= 2 and not re.fullmatch(
                r"(?:请|应|需|及时|立即|马上|尽快)?(?:就医|就诊|返院|拨打120|急诊|治疗|处理)", item
            ):
                if item not in found:
                    found.append(item)
        if not found:
            found = [sentence.strip()]
        for item in found:
            if item not in flags:
                flags.append(item)
    return flags


def extract_record(text: str, today: Optional[date] = None) -> RecordExtraction:
    """从中文病历原文中抽取结构化字段。规则明确、可解释、可离线运行。"""

    today = today or date.today()
    text = normalize_text(text)
    return RecordExtraction(
        patient_name=extract_name(text),
        gender=extract_gender(text),
        age=extract_age(text),
        phone=extract_phone(text),
        visit_date=extract_visit_date(text, today),
        department=extract_department(text),
        diagnosis=extract_diagnosis(text),
        medications=extract_medications(text),
        follow_up_days=extract_follow_up_days(text),
        follow_up_instructions=extract_instructions(text),
        red_flags=extract_red_flags(text),
    )
