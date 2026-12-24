"""演示用虚构病历。所有姓名、电话、日期均为合成数据。"""
from __future__ import annotations

from typing import Dict, List

SAMPLES: List[Dict[str, str]] = [
    {
        "id": "diabetes",
        "title": "内分泌科 · 2 型糖尿病",
        "hint": "2 周后复查",
        "text": (
            "患者张伟，男，52岁，手机13800001234。2026-12-20就诊于内分泌科，诊断：2型糖尿病。"
            "予二甲双胍片 0.5g 每日两次 口服，阿托伐他汀钙片 20mg 每晚一次。"
            "嘱规律监测空腹血糖，2周后复查糖化血红蛋白。"
            "如出现持续恶心呕吐、意识模糊或严重低血糖症状，请立即就医。"
        ),
    },
    {
        "id": "hypertension",
        "title": "心内科 · 高血压",
        "hint": "1 个月后复诊",
        "text": (
            "李娜，女，63岁。2026-12-18心内科复诊，血压 158/96 mmHg。诊断高血压3级（高危）。"
            "继续口服氨氯地平片5mg，每日1次。嘱低盐饮食、每日测血压并记录。1个月后复诊。"
            "如突发胸痛、剧烈头痛或一侧肢体无力，立即拨打120。"
        ),
    },
    {
        "id": "postop",
        "title": "外科 · 术后拆线",
        "hint": "术后 7 天",
        "text": (
            "王芳，女，45岁，2026-12-22行腹腔镜胆囊切除术，今日出院。"
            "出院医嘱：清淡低脂饮食2周，切口保持干燥，术后7天门诊拆线。"
            "若出现发热超过38.5℃、切口红肿渗液或腹痛加重，请及时返院。联系电话13912345678。"
        ),
    },
    {
        "id": "incomplete",
        "title": "信息不全 · 待人工排期",
        "hint": "未写复诊时间",
        "text": (
            "患者赵敏，女，38岁。反复头痛1周，门诊诊断：偏头痛。"
            "予布洛芬缓释胶囊0.3g必要时口服。建议不适随诊。"
        ),
    },
    {
        "id": "cardiac",
        "title": "心内科 · 不稳定型心绞痛",
        "hint": "含急诊警示",
        "text": (
            "陈强，男，58岁，2026-12-23就诊。诊断：冠心病，不稳定型心绞痛。"
            "嘱阿司匹林肠溶片100mg每日一次。突发持续胸痛不缓解，立即就医。1周后心内科复诊。"
        ),
    },
]

SEED_SAMPLE_IDS: List[str] = ["diabetes", "hypertension", "postop", "incomplete"]


def get_sample(sample_id: str) -> Dict[str, str]:
    for sample in SAMPLES:
        if sample["id"] == sample_id:
            return sample
    raise KeyError(sample_id)
