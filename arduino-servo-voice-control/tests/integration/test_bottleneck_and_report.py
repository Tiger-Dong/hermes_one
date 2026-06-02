#!/usr/bin/env python3
"""
T5+T6 测试: 瓶颈分析器 + 报告生成器
"""

import sys
import os
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../.."))

from src.test_framework.metrics_collector import MetricsCollector
from src.test_framework.bottleneck_analyzer import BottleneckAnalyzer, BottleneckIssue
from src.test_framework.report_generator import ReportGenerator


class TestBottleneckAnalyzer(unittest.TestCase):
    """瓶颈分析器测试"""

    def test_no_issues_for_fast_metrics(self):
        """快速 metrics 不应触发问题"""
        m = MetricsCollector()
        for _ in range(3):
            m.start()
            base = 1000.0
            m._current.t1_whisper_start = base + 0.1
            m._current.t2_whisper_end = base + 0.15   # 50ms
            m._current.t3_parse_start = base + 0.15
            m._current.t4_parse_end = base + 0.16     # 10ms
            m._current.t5_serial_start = base + 0.16
            m._current.t6_serial_end = base + 0.17    # 10ms
            m.finish(success=True)

        analyzer = BottleneckAnalyzer()
        issues = analyzer.analyze(m)
        self.assertEqual(len(issues), 0)

    def test_detects_whisper_bottleneck(self):
        """检测 Whisper 瓶颈"""
        m = MetricsCollector()
        for _ in range(3):
            m.start()
            base = 1000.0
            m._current.t1_whisper_start = base + 0.1
            m._current.t2_whisper_end = base + 2.1  # 2000ms
            m.finish(success=True)

        analyzer = BottleneckAnalyzer()
        issues = analyzer.analyze(m)
        self.assertTrue(any(i.stage == "whisper" for i in issues))
        self.assertTrue(any(i.severity == "critical" for i in issues))

    def test_detects_high_whisper_ratio(self):
        """检测 Whisper 占 E2E 比例过高"""
        m = MetricsCollector()
        for _ in range(3):
            m.start()
            base = 1000.0
            m._current.t0_audio_load = base
            m._current.t1_whisper_start = base + 0.1
            m._current.t2_whisper_end = base + 0.9   # 800ms
            m._current.t3_parse_start = base + 0.9
            m._current.t4_parse_end = base + 0.91
            m._current.t5_serial_start = base + 0.91
            m._current.t6_serial_end = base + 0.92   # 10ms
            m._current.t7_tts_start = base + 0.92
            m._current.t8_tts_end = base + 0.93      # 10ms
            m.finish(success=True)

        analyzer = BottleneckAnalyzer()
        issues = analyzer.analyze(m)
        ratio_issues = [i for i in issues if i.metric == "whisper_ratio"]
        self.assertEqual(len(ratio_issues), 1)
        self.assertGreater(ratio_issues[0].value, 80.0)  # Whisper 占比 > 80%

    def test_detects_low_success_rate(self):
        """检测成功率过低"""
        m = MetricsCollector()
        for _ in range(10):
            m.start()
            base = 1000.0
            m._current.t1_whisper_start = base + 0.1
            m._current.t2_whisper_end = base + 0.2
            m.finish(success=(_ == 0))  # 只有 1 个成功

        analyzer = BottleneckAnalyzer()
        issues = analyzer.analyze(m)
        success_issues = [i for i in issues if i.metric == "success_rate"]
        self.assertEqual(len(success_issues), 1)
        self.assertEqual(success_issues[0].severity, "critical")

    def test_summary_text(self):
        """文本汇总"""
        analyzer = BottleneckAnalyzer()
        text = analyzer.summary_text([])
        self.assertIn("未发现", text)

        issues = [
            BottleneckIssue("warning", "whisper", "whisper_time_ms",
                           "slow", "fix it", 1500, 1000),
        ]
        text = analyzer.summary_text(issues)
        self.assertIn("slow", text)
        self.assertIn("fix it", text)


class TestReportGenerator(unittest.TestCase):
    """报告生成器测试"""

    def setUp(self):
        self.tmp_dir = tempfile.mkdtemp(prefix="report_test_")

    def tearDown(self):
        import shutil
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def test_generate_report(self):
        """生成报告目录"""
        m = MetricsCollector()
        for _ in range(3):
            m.start()
            base = 1000.0
            m._current.t1_whisper_start = base + 0.1
            m._current.t2_whisper_end = base + 0.2
            m.finish(success=True)

        gen = ReportGenerator(output_dir=self.tmp_dir)
        report_dir = gen.generate(m, label="测试报告")

        self.assertTrue(report_dir.exists())
        self.assertTrue((report_dir / "baseline.json").exists())
        self.assertTrue((report_dir / "report.md").exists())

    def test_markdown_content(self):
        """Markdown 内容验证"""
        m = MetricsCollector()
        m.start()
        base = 1000.0
        m._current.t1_whisper_start = base + 0.1
        m._current.t2_whisper_end = base + 0.2
        m.finish(success=True)

        gen = ReportGenerator(output_dir=self.tmp_dir)
        report_dir = gen.generate(m, label="测试")

        md_content = (report_dir / "report.md").read_text(encoding="utf-8")
        self.assertIn("# 测试", md_content)
        self.assertIn("性能 Metrics", md_content)
        self.assertIn("瓶颈诊断", md_content)

    def test_baseline_json_valid(self):
        """JSON 报告格式验证"""
        import json
        m = MetricsCollector()
        m.start()
        base = 1000.0
        m._current.t1_whisper_start = base + 0.1
        m._current.t2_whisper_end = base + 0.2
        m.finish(success=True)

        gen = ReportGenerator(output_dir=self.tmp_dir)
        report_dir = gen.generate(m)

        with open(report_dir / "baseline.json") as f:
            data = json.load(f)
        self.assertIn("baseline_id", data)
        self.assertIn("metrics", data)
        self.assertIn("whisper_time_ms", data["metrics"])

    def test_baseline_comparison(self):
        """基线对比"""
        old_baseline = {
            "baseline_id": "old_001",
            "environment": {"platform": "test"},
            "metrics": {
                "whisper_time_ms": {"mean": 100.0, "count": 5},
                "e2e_latency_ms": {"mean": 200.0, "count": 5},
            },
        }

        new_baseline = {
            "baseline_id": "new_001",
            "environment": {"platform": "test"},
            "metrics": {
                "whisper_time_ms": {"mean": 150.0, "count": 5},
                "e2e_latency_ms": {"mean": 150.0, "count": 5},  # -25% 超过 20% 阈值
            },
        }

        gen = ReportGenerator(output_dir=self.tmp_dir)
        comparison = gen._compare_baselines(old_baseline, new_baseline, threshold_pct=20.0)

        changes = {c["metric"]: c for c in comparison["changes"]}
        self.assertEqual(changes["whisper_time_ms"]["status"], "regressed")  # +50%
        self.assertEqual(changes["e2e_latency_ms"]["status"], "improved")    # -25%

    def test_list_reports(self):
        """列出报告"""
        gen = ReportGenerator(output_dir=self.tmp_dir)
        m = MetricsCollector()
        m.start()
        m.finish(success=True)

        gen.generate(m)
        reports = gen.list_reports()
        self.assertEqual(len(reports), 1)


if __name__ == "__main__":
    unittest.main()
