from __future__ import annotations

import unittest
from datetime import date

from medfollow.extractor import extract_record
from medfollow.samples import SAMPLES, get_sample

TODAY = date(2026, 12, 24)


class ExtractorTests(unittest.TestCase):
    def test_diabetes_sample(self) -> None:
        r = extract_record(get_sample("diabetes")["text"], TODAY)
        self.assertEqual(r.patient_name, "张伟")
        self.assertEqual(r.gender, "男")
        self.assertEqual(r.age, 52)
        self.assertEqual(r.phone, "13800001234")
        self.assertEqual(r.visit_date, date(2026, 12, 20))
        self.assertEqual(r.department, "内分泌科")
        self.assertEqual(r.diagnosis, "2型糖尿病")
        self.assertEqual(
            [(m.name, m.dose, m.frequency, m.route) for m in r.medications],
            [("二甲双胍片", "0.5g", "每日两次", "口服"), ("阿托伐他汀钙片", "20mg", "每晚一次", None)],
        )
        self.assertEqual(r.follow_up_days, 14)
        self.assertEqual(r.follow_up_instructions, ["规律监测空腹血糖", "2周后复查糖化血红蛋白"])
        self.assertEqual(r.red_flags, ["持续恶心呕吐", "意识模糊", "严重低血糖症状"])
        self.assertEqual(r.missing_fields, [])

    def test_hypertension_sample(self) -> None:
        r = extract_record(get_sample("hypertension")["text"], TODAY)
        self.assertEqual(r.patient_name, "李娜")
        self.assertEqual(r.department, "心内科")
        self.assertEqual(r.diagnosis, "高血压3级（高危）")
        self.assertEqual(r.follow_up_days, 30)
        self.assertEqual(r.phone, None)
        self.assertEqual(r.missing_fields, ["phone"])
        self.assertEqual(
            [(m.name, m.dose, m.frequency) for m in r.medications],
            [("氨氯地平片", "5mg", "每日1次")],
        )
        self.assertEqual(r.follow_up_instructions, ["低盐饮食", "每日测血压并记录", "1个月后复诊"])
        self.assertEqual(r.red_flags, ["胸痛", "剧烈头痛", "一侧肢体无力"])

    def test_postop_sample(self) -> None:
        r = extract_record(get_sample("postop")["text"], TODAY)
        self.assertEqual(r.patient_name, "王芳")
        self.assertEqual(r.visit_date, date(2026, 12, 22))
        self.assertEqual(r.diagnosis, "腹腔镜胆囊切除术后")
        self.assertEqual(r.follow_up_days, 7)
        self.assertEqual(r.medications, [])
        self.assertEqual(r.missing_fields, ["medications"])
        self.assertEqual(r.follow_up_instructions, ["清淡低脂饮食2周", "切口保持干燥", "术后7天门诊拆线"])
        self.assertEqual(r.red_flags, ["发热超过38.5℃", "切口红肿渗液", "腹痛加重"])

    def test_incomplete_sample_does_not_invent_schedule(self) -> None:
        r = extract_record(get_sample("incomplete")["text"], TODAY)
        self.assertEqual(r.patient_name, "赵敏")
        self.assertEqual(r.visit_date, None)
        self.assertEqual(r.follow_up_days, None)
        self.assertEqual(r.missing_fields, ["phone", "visit_date", "follow_up_days"])
        self.assertEqual(r.follow_up_instructions, ["不适随诊"])
        self.assertEqual(r.red_flags, [])
        self.assertEqual(
            [(m.name, m.dose, m.frequency, m.route) for m in r.medications],
            [("布洛芬缓释胶囊", "0.3g", "必要时", "口服")],
        )

    def test_cardiac_sample(self) -> None:
        r = extract_record(get_sample("cardiac")["text"], TODAY)
        self.assertEqual(r.patient_name, "陈强")
        self.assertEqual(r.department, "心内科")
        self.assertEqual(r.diagnosis, "冠心病，不稳定型心绞痛")
        self.assertEqual(r.follow_up_days, 7)
        self.assertEqual(r.red_flags, ["持续胸痛不缓解"])
        self.assertEqual(r.follow_up_instructions, ["1周后心内科复诊"])
        self.assertEqual(
            [(m.name, m.dose, m.frequency) for m in r.medications],
            [("阿司匹林肠溶片", "100mg", "每日一次")],
        )

    def test_chinese_numeral_and_relative_date(self) -> None:
        text = "患者周杰，男，40岁。今日就诊于消化内科，诊断：慢性胃炎。予奥美拉唑肠溶胶囊20mg每日一次。两周后复查。"
        r = extract_record(text, TODAY)
        self.assertEqual(r.visit_date, TODAY)
        self.assertEqual(r.follow_up_days, 14)
        self.assertEqual(r.department, "消化内科")
        self.assertEqual(r.patient_name, "周杰")
        self.assertIn("两周后复查", r.follow_up_instructions)

    def test_no_follow_up_schedule_returns_none(self) -> None:
        text = "患者周杰，男，40岁。2026-12-20就诊，诊断：胃炎。建议不适随诊。"
        r = extract_record(text, TODAY)
        self.assertIsNone(r.follow_up_days)
        self.assertIn("follow_up_days", r.missing_fields)
        self.assertEqual(r.follow_up_instructions, ["不适随诊"])

    def test_all_samples_extract_without_exceptions(self) -> None:
        for sample in SAMPLES:
            result = extract_record(sample["text"], TODAY)
            self.assertTrue(result.patient_name, sample["id"])
            self.assertTrue(result.diagnosis, sample["id"])


if __name__ == "__main__":
    unittest.main()
