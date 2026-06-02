#!/usr/bin/env python3
"""
Metrics 收集器 — 记录 pipeline 各阶段的时间戳和性能指标

使用:
    from src.test_framework.metrics_collector import MetricsCollector, PipelineResult
    metrics = MetricsCollector()
    with metrics.stage("whisper"):
        text = whisper_model.transcribe(audio_path)
    with metrics.stage("parse"):
        commands = parse(text)
    result = metrics.finish(commands=commands, feedback="已执行")
    print(result.whisper_time_ms, result.e2e_latency_ms)
"""

import statistics
import time
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Any


@dataclass
class PipelineResult:
    """单次 pipeline 执行的完整结果与 Metrics"""
    # 输入输出
    audio_path: Optional[str] = None
    recognized_text: Optional[str] = None
    executed_commands: List[str] = field(default_factory=list)
    feedback_spoken: Optional[str] = None
    success: bool = False
    error: Optional[str] = None

    # 时间戳 (秒, 绝对时间)
    t0_audio_load: float = 0.0
    t1_whisper_start: float = 0.0
    t2_whisper_end: float = 0.0
    t3_parse_start: float = 0.0
    t4_parse_end: float = 0.0
    t5_serial_start: float = 0.0
    t6_serial_end: float = 0.0
    t7_tts_start: float = 0.0
    t8_tts_end: float = 0.0

    # 计算字段 (毫秒)
    @property
    def whisper_time_ms(self) -> float:
        return round((self.t2_whisper_end - self.t1_whisper_start) * 1000, 2)

    @property
    def parse_time_ms(self) -> float:
        return round((self.t4_parse_end - self.t3_parse_start) * 1000, 2)

    @property
    def serial_rtt_ms(self) -> float:
        return round((self.t6_serial_end - self.t5_serial_start) * 1000, 2)

    @property
    def tts_time_ms(self) -> float:
        return round((self.t8_tts_end - self.t7_tts_start) * 1000, 2)

    @property
    def e2e_latency_ms(self) -> float:
        """端到端延迟: 音频加载 → 串口响应 (不含 TTS 反馈)"""
        return round((self.t6_serial_end - self.t0_audio_load) * 1000, 2)

    @property
    def total_time_ms(self) -> float:
        """总耗时: 音频加载 → TTS 结束"""
        return round((self.t8_tts_end - self.t0_audio_load) * 1000, 2)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "audio_path": self.audio_path,
            "recognized_text": self.recognized_text,
            "executed_commands": self.executed_commands,
            "feedback_spoken": self.feedback_spoken,
            "success": self.success,
            "error": self.error,
            "timestamps": {
                "t0_audio_load": self.t0_audio_load,
                "t1_whisper_start": self.t1_whisper_start,
                "t2_whisper_end": self.t2_whisper_end,
                "t3_parse_start": self.t3_parse_start,
                "t4_parse_end": self.t4_parse_end,
                "t5_serial_start": self.t5_serial_start,
                "t6_serial_end": self.t6_serial_end,
                "t7_tts_start": self.t7_tts_start,
                "t8_tts_end": self.t8_tts_end,
            },
            "metrics_ms": {
                "whisper_time": self.whisper_time_ms,
                "parse_time": self.parse_time_ms,
                "serial_rtt": self.serial_rtt_ms,
                "tts_time": self.tts_time_ms,
                "e2e_latency": self.e2e_latency_ms,
                "total_time": self.total_time_ms,
            },
        }


class MetricsCollector:
    """Metrics 收集器: 记录时间戳 + 汇总统计"""

    def __init__(self):
        self.results: List[PipelineResult] = []
        self._current: Optional[PipelineResult] = None
        self._stage_stack: List[str] = []

    def start(self, audio_path: Optional[str] = None) -> PipelineResult:
        """开始一轮 pipeline 记录"""
        self._current = PipelineResult(audio_path=audio_path)
        self._current.t0_audio_load = time.perf_counter()
        return self._current

    def stage(self, name: str):
        """上下文管理器: 自动记录阶段开始/结束

        支持的 stage 名称:
            whisper, parse, serial, tts
        """
        return _StageContext(self, name)

    def record_stage_start(self, name: str):
        """手动记录阶段开始"""
        if self._current is None:
            raise RuntimeError("未调用 start()")
        ts = time.perf_counter()
        mapping = {
            "whisper": "t1_whisper_start",
            "parse": "t3_parse_start",
            "serial": "t5_serial_start",
            "tts": "t7_tts_start",
        }
        if name in mapping:
            setattr(self._current, mapping[name], ts)
        self._stage_stack.append(name)

    def record_stage_end(self, name: str):
        """手动记录阶段结束"""
        if self._current is None:
            raise RuntimeError("未调用 start()")
        ts = time.perf_counter()
        mapping = {
            "whisper": "t2_whisper_end",
            "parse": "t4_parse_end",
            "serial": "t6_serial_end",
            "tts": "t8_tts_end",
        }
        if name in mapping:
            setattr(self._current, mapping[name], ts)
        if self._stage_stack and self._stage_stack[-1] == name:
            self._stage_stack.pop()

    def finish(
        self,
        recognized_text: Optional[str] = None,
        executed_commands: Optional[List[str]] = None,
        feedback_spoken: Optional[str] = None,
        success: bool = False,
        error: Optional[str] = None,
    ) -> PipelineResult:
        """结束一轮记录，保存结果"""
        if self._current is None:
            raise RuntimeError("未调用 start()")
        self._current.recognized_text = recognized_text
        self._current.executed_commands = executed_commands or []
        self._current.feedback_spoken = feedback_spoken
        self._current.success = success
        self._current.error = error
        # 补全未设置的时间戳，避免计算异常
        now = time.perf_counter()
        for attr in [
            "t0_audio_load", "t1_whisper_start", "t2_whisper_end",
            "t3_parse_start", "t4_parse_end",
            "t5_serial_start", "t6_serial_end",
            "t7_tts_start", "t8_tts_end",
        ]:
            if getattr(self._current, attr) == 0.0:
                setattr(self._current, attr, now)
        self.results.append(self._current)
        result = self._current
        self._current = None
        return result

    # ─── 统计汇总 ───

    def summary(self) -> Dict[str, Dict[str, float]]:
        """汇总所有记录的 metrics 统计"""
        if not self.results:
            return {}
        metrics_names = ["whisper_time_ms", "parse_time_ms", "serial_rtt_ms", "tts_time_ms", "e2e_latency_ms", "total_time_ms"]
        summary: Dict[str, Dict[str, float]] = {}
        for name in metrics_names:
            values = [getattr(r, name) for r in self.results]
            summary[name] = {
                "count": len(values),
                "mean": round(statistics.mean(values), 2),
                "min": round(min(values), 2),
                "max": round(max(values), 2),
            }
            if len(values) >= 2:
                summary[name]["median"] = round(statistics.median(values), 2)
                summary[name]["stdev"] = round(statistics.stdev(values), 2)
            if len(values) >= 5:
                sorted_vals = sorted(values)
                p95_idx = int(len(sorted_vals) * 0.95)
                p99_idx = int(len(sorted_vals) * 0.99)
                summary[name]["p95"] = round(sorted_vals[min(p95_idx, len(sorted_vals)-1)], 2)
                summary[name]["p99"] = round(sorted_vals[min(p99_idx, len(sorted_vals)-1)], 2)
        # 添加成功率
        success_rate = sum(1 for r in self.results if r.success) / len(self.results)
        summary["_meta"] = {
            "total_runs": len(self.results),
            "success_rate": round(success_rate, 4),
        }
        return summary

    def get_baseline(self) -> Dict[str, Any]:
        """生成性能基线 JSON"""
        import platform
        import sys
        return {
            "baseline_id": f"{int(time.time())}",
            "environment": {
                "platform": platform.platform(),
                "python": sys.version.split()[0],
                "processor": platform.processor() or "unknown",
            },
            "metrics": self.summary(),
        }

    def reset(self):
        """清空所有记录"""
        self.results.clear()
        self._current = None
        self._stage_stack.clear()


class _StageContext:
    """stage 上下文管理器"""

    def __init__(self, collector: MetricsCollector, name: str):
        self.collector = collector
        self.name = name

    def __enter__(self):
        self.collector.record_stage_start(self.name)
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.collector.record_stage_end(self.name)
        return False
