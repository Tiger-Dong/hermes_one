#!/usr/bin/env python3
"""
T4 测试: 性能基准测试

对稳定可识别的指令运行多轮测量，收集性能 Metrics，建立基线。
"""

import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../.."))

import pytest

from src.test_framework.audio_generator import TEST_COMMANDS
from src.test_framework.pipeline_runner import PipelineRunner
from src.test_framework.metrics_collector import MetricsCollector


class TestPerformanceBaseline:
    """性能基准测试"""

    # 选择 Whisper 能稳定识别的指令作为基准测试集
    BASELINE_COMMANDS = [
        "舵机左转三十度",
        "舵机右转四十五度",
        "舵机转到九十度",
        "全部归零",
        "查询所有状态",
    ]
    WARMUP_ROUNDS = 1
    MEASURE_ROUNDS = 3

    def _get_cmds(self):
        texts = set(self.BASELINE_COMMANDS)
        return [c for c in TEST_COMMANDS if c.text in texts]

    def test_baseline_metrics_structure(self, test_controller, audio_gen):
        """验证 metrics 结构完整性"""
        metrics = MetricsCollector()
        runner = PipelineRunner(test_controller, metrics=metrics, suppress_tts=True)

        executed = 0
        for cmd in self._get_cmds():
            path = audio_gen._cached_path(cmd.text)
            if not path.exists():
                continue
            result = runner.run(str(path))
            if result.success:
                executed += 1

        if executed == 0:
            pytest.skip("没有可用的音频进行基准测试")

        summary = metrics.summary()
        assert "whisper_time_ms" in summary
        assert "parse_time_ms" in summary
        assert "serial_rtt_ms" in summary
        assert "e2e_latency_ms" in summary
        assert "tts_time_ms" in summary
        assert "total_time_ms" in summary

        # 验证统计字段完整
        for metric_name in ["whisper_time_ms", "parse_time_ms", "e2e_latency_ms"]:
            m = summary[metric_name]
            assert "count" in m
            assert "mean" in m
            assert "min" in m
            assert "max" in m
            assert "median" in m
            assert "stdev" in m
            assert m["count"] == executed

    def test_baseline_json_export(self, test_controller, audio_gen):
        """验证基线 JSON 导出"""
        metrics = MetricsCollector()
        runner = PipelineRunner(test_controller, metrics=metrics, suppress_tts=True)

        for cmd in self._get_cmds()[:2]:
            path = audio_gen._cached_path(cmd.text)
            if path.exists():
                runner.run(str(path))

        baseline = metrics.get_baseline()
        assert "baseline_id" in baseline
        assert "environment" in baseline
        assert "metrics" in baseline
        assert "platform" in baseline["environment"]
        assert "python" in baseline["environment"]

        # 验证 JSON 序列化
        json_str = json.dumps(baseline)
        restored = json.loads(json_str)
        assert restored["baseline_id"] == baseline["baseline_id"]

    def test_multi_round_stability(self, test_controller, audio_gen):
        """多轮运行稳定性: 同一指令多次执行耗时应该相近"""
        cmd = self._get_cmds()[0]  # 舵机左转三十度
        path = audio_gen._cached_path(cmd.text)
        if not path.exists():
            pytest.skip("音频未生成")

        metrics = MetricsCollector()
        runner = PipelineRunner(test_controller, metrics=metrics, suppress_tts=True)

        for _ in range(self.WARMUP_ROUNDS + self.MEASURE_ROUNDS):
            result = runner.run(str(path))
            if not result.success:
                pytest.skip("Whisper 识别失败，无法进行多轮测试")

        # 只统计测量轮次
        measure_results = metrics.results[self.WARMUP_ROUNDS:]
        whisper_times = [r.whisper_time_ms for r in measure_results]

        # 验证稳定性: 最大值不应超过最小值的 3 倍
        if len(whisper_times) >= 2:
            ratio = max(whisper_times) / max(min(whisper_times), 0.1)
            assert ratio < 3.0, f"Whisper 耗时波动太大: {whisper_times}"

    def test_report_file_generation(self, test_controller, audio_gen):
        """验证报告文件可以正确导出并保存"""
        import platform

        metrics = MetricsCollector()
        runner = PipelineRunner(test_controller, metrics=metrics, suppress_tts=True)

        for cmd in self._get_cmds()[:2]:
            path = audio_gen._cached_path(cmd.text)
            if path.exists():
                runner.run(str(path))

        baseline = metrics.get_baseline()

        with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
            json.dump(baseline, f, indent=2, ensure_ascii=False)
            tmp_path = f.name

        try:
            assert os.path.exists(tmp_path)
            with open(tmp_path) as f:
                loaded = json.load(f)
            assert loaded["baseline_id"] == baseline["baseline_id"]
            assert "metrics" in loaded
        finally:
            os.unlink(tmp_path)
