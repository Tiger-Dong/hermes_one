#!/usr/bin/env python3
"""
T2-Metrics 测试: MetricsCollector 单元测试
"""

import sys
import os
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../.."))

from src.test_framework.metrics_collector import MetricsCollector, PipelineResult


class TestMetricsCollector(unittest.TestCase):
    """MetricsCollector 核心功能测试"""

    def test_start_creates_result(self):
        """start() 创建 PipelineResult 并设置 t0"""
        m = MetricsCollector()
        result = m.start("test.wav")
        self.assertIsNotNone(result)
        self.assertEqual(result.audio_path, "test.wav")
        self.assertGreater(result.t0_audio_load, 0)

    def test_stage_context_manager(self):
        """stage 上下文管理器自动记录开始和结束"""
        m = MetricsCollector()
        m.start()
        with m.stage("whisper"):
            time.sleep(0.01)
        self.assertGreater(m._current.t2_whisper_end, m._current.t1_whisper_start)
        self.assertGreaterEqual(m._current.whisper_time_ms, 10)

    def test_manual_stage_record(self):
        """手动记录 stage 开始/结束"""
        m = MetricsCollector()
        m.start()
        m.record_stage_start("parse")
        time.sleep(0.005)
        m.record_stage_end("parse")
        self.assertGreater(m._current.t4_parse_end, m._current.t3_parse_start)

    def test_finish_completes_result(self):
        """finish() 完成记录并保存"""
        m = MetricsCollector()
        m.start("a.wav")
        with m.stage("whisper"):
            pass
        result = m.finish(
            recognized_text="hello",
            executed_commands=["R,0,30"],
            success=True,
        )
        self.assertEqual(result.recognized_text, "hello")
        self.assertTrue(result.success)
        self.assertEqual(len(m.results), 1)

    def test_multiple_runs(self):
        """多次运行汇总"""
        m = MetricsCollector()
        for i in range(3):
            m.start()
            with m.stage("whisper"):
                time.sleep(0.01)
            m.finish(success=True)
        self.assertEqual(len(m.results), 3)
        summary = m.summary()
        self.assertEqual(summary["whisper_time_ms"]["count"], 3)
        self.assertIn("mean", summary["whisper_time_ms"])

    def test_summary_statistics(self):
        """统计值正确性"""
        m = MetricsCollector()
        for _ in range(5):
            m.start()
            m._current.t1_whisper_start = 1.0
            m._current.t2_whisper_end = 1.1  # 100ms
            m.finish(success=True)
        summary = m.summary()
        self.assertEqual(summary["whisper_time_ms"]["mean"], 100.0)
        self.assertEqual(summary["whisper_time_ms"]["min"], 100.0)
        self.assertEqual(summary["whisper_time_ms"]["max"], 100.0)
        self.assertIn("p95", summary["whisper_time_ms"])
        self.assertEqual(summary["_meta"]["success_rate"], 1.0)

    def test_baseline_generation(self):
        """生成性能基线 JSON"""
        m = MetricsCollector()
        m.start()
        m._current.t1_whisper_start = 1.0
        m._current.t2_whisper_end = 1.05
        m.finish(success=True)
        baseline = m.get_baseline()
        self.assertIn("baseline_id", baseline)
        self.assertIn("environment", baseline)
        self.assertIn("metrics", baseline)
        self.assertIn("platform", baseline["environment"])

    def test_empty_summary(self):
        """空结果集返回空 dict"""
        m = MetricsCollector()
        self.assertEqual(m.summary(), {})

    def test_reset_clears_all(self):
        """reset() 清空所有记录"""
        m = MetricsCollector()
        m.start()
        m.finish(success=True)
        self.assertEqual(len(m.results), 1)
        m.reset()
        self.assertEqual(len(m.results), 0)
        self.assertIsNone(m._current)

    def test_result_to_dict(self):
        """PipelineResult 序列化为 dict"""
        r = PipelineResult(
            audio_path="a.wav",
            recognized_text="转三十度",
            executed_commands=["R,0,30"],
            success=True,
        )
        r.t0_audio_load = 0.0
        r.t1_whisper_start = 0.1
        r.t2_whisper_end = 0.2
        d = r.to_dict()
        self.assertEqual(d["recognized_text"], "转三十度")
        self.assertEqual(d["metrics_ms"]["whisper_time"], 100.0)
        self.assertIn("timestamps", d)

    def test_e2e_latency_calculation(self):
        """e2e_latency 计算正确"""
        r = PipelineResult()
        r.t0_audio_load = 0.0
        r.t1_whisper_start = 0.1
        r.t2_whisper_end = 0.3
        r.t5_serial_start = 0.4
        r.t6_serial_end = 0.45
        # e2e = 0.45 - 0.0 = 450ms
        self.assertEqual(r.e2e_latency_ms, 450.0)
        # total = t8 - t0, 但 t8 未设置，默认 0，所以这里不测试

    def test_finish_without_start_raises(self):
        """未调用 start() 时 finish() 报错"""
        m = MetricsCollector()
        with self.assertRaises(RuntimeError):
            m.finish()


if __name__ == "__main__":
    unittest.main()
