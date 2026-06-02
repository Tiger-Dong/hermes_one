#!/usr/bin/env python3
"""
瓶颈分析器 — 自动分析性能数据，定位瓶颈并给出优化建议

使用:
    from src.test_framework.bottleneck_analyzer import BottleneckAnalyzer
    from src.test_framework.metrics_collector import MetricsCollector

    analyzer = BottleneckAnalyzer()
    issues = analyzer.analyze(metrics_collector)
    for issue in issues:
        print(issue.severity, issue.stage, issue.message, issue.suggestion)
"""

from dataclasses import dataclass
from typing import Dict, List, Optional

from src.test_framework.metrics_collector import MetricsCollector


@dataclass
class BottleneckIssue:
    """单个瓶颈问题"""
    severity: str       # critical / warning / info
    stage: str          # whisper / parse / serial / tts / e2e
    metric: str         # 具体 metric 名称
    message: str        # 问题描述
    suggestion: str     # 优化建议
    value: float        # 实际值
    threshold: float    # 阈值


class BottleneckAnalyzer:
    """瓶颈分析器"""

    # 阈值配置 (毫秒)
    THRESHOLDS = {
        "whisper_time_ms": {
            "critical": 2000,
            "warning": 1000,
            "message": "Whisper 推理耗时过长",
            "suggestion": "考虑换用 smaller model (tiny), 量化 INT8, 或更换 faster-whisper",
        },
        "parse_time_ms": {
            "critical": 500,
            "warning": 100,
            "message": "命令解析耗时过长",
            "suggestion": "检查 LLM 解析是否开启，降级到正则 fallback 或使用更快的本地模型",
        },
        "serial_rtt_ms": {
            "critical": 500,
            "warning": 100,
            "message": "串口通信延迟过大",
            "suggestion": "检查波特率配置，减少往返次数，或检查 Arduino 固件响应逻辑",
        },
        "tts_time_ms": {
            "critical": 1000,
            "warning": 500,
            "message": "TTS 反馈耗时过长",
            "suggestion": "异步 TTS 反馈，或使用更轻量的语音引擎（如 edge-tts 在线服务）",
        },
        "e2e_latency_ms": {
            "critical": 3000,
            "warning": 1500,
            "message": "端到端延迟过大",
            "suggestion": "优先优化占比最大的阶段（通常是 Whisper 或 LLM 解析）",
        },
    }

    def analyze(self, metrics: MetricsCollector) -> List[BottleneckIssue]:
        """
        分析 MetricsCollector 中的数据，返回所有发现的瓶颈问题

        Args:
            metrics: 包含完整 pipeline 运行记录的 MetricsCollector

        Returns:
            按严重性排序的 BottleneckIssue 列表
        """
        issues: List[BottleneckIssue] = []
        summary = metrics.summary()
        if not summary:
            return issues

        for metric_name, config in self.THRESHOLDS.items():
            if metric_name not in summary:
                continue
            data = summary[metric_name]
            mean_val = data.get("mean", 0)
            max_val = data.get("max", 0)
            p95_val = data.get("p95", mean_val)

            # 检查 mean 和 p95
            for value, label in [(mean_val, "平均"), (p95_val, "P95")]:
                if value >= config["critical"]:
                    issues.append(BottleneckIssue(
                        severity="critical",
                        stage=self._metric_to_stage(metric_name),
                        metric=metric_name,
                        message=f"{config['message']} ({label}={value:.1f}ms)",
                        suggestion=config["suggestion"],
                        value=value,
                        threshold=config["critical"],
                    ))
                elif value >= config["warning"]:
                    issues.append(BottleneckIssue(
                        severity="warning",
                        stage=self._metric_to_stage(metric_name),
                        metric=metric_name,
                        message=f"{config['message']} ({label}={value:.1f}ms)",
                        suggestion=config["suggestion"],
                        value=value,
                        threshold=config["warning"],
                    ))

        # 检查 Whisper 占 E2E 比例
        if "whisper_time_ms" in summary and "e2e_latency_ms" in summary:
            whisper_mean = summary["whisper_time_ms"]["mean"]
            e2e_mean = summary["e2e_latency_ms"]["mean"]
            if e2e_mean > 0:
                ratio = whisper_mean / e2e_mean
                if ratio > 0.8:
                    issues.append(BottleneckIssue(
                        severity="warning",
                        stage="whisper",
                        metric="whisper_ratio",
                        message=f"Whisper 占 E2E 延迟 {ratio*100:.1f}%，是主要瓶颈",
                        suggestion="考虑使用更小的 Whisper 模型或量化推理",
                        value=ratio * 100,
                        threshold=80.0,
                    ))

        # 检查成功率
        if "_meta" in summary:
            success_rate = summary["_meta"].get("success_rate", 1.0)
            if success_rate < 0.9:
                issues.append(BottleneckIssue(
                    severity="critical",
                    stage="e2e",
                    metric="success_rate",
                    message=f"成功率仅 {success_rate*100:.1f}%，大量 pipeline 执行失败",
                    suggestion="检查 Whisper 识别准确率、命令解析逻辑、串口通信稳定性",
                    value=success_rate * 100,
                    threshold=90.0,
                ))
            elif success_rate < 0.95:
                issues.append(BottleneckIssue(
                    severity="warning",
                    stage="e2e",
                    metric="success_rate",
                    message=f"成功率 {success_rate*100:.1f}%，部分 pipeline 执行失败",
                    suggestion="检查识别或解析失败的具体原因",
                    value=success_rate * 100,
                    threshold=95.0,
                ))

        # 按严重性排序: critical > warning > info
        severity_order = {"critical": 0, "warning": 1, "info": 2}
        issues.sort(key=lambda x: severity_order.get(x.severity, 99))
        return issues

    def _metric_to_stage(self, metric_name: str) -> str:
        """metric 名称映射到 stage 名称"""
        mapping = {
            "whisper_time_ms": "whisper",
            "parse_time_ms": "parse",
            "serial_rtt_ms": "serial",
            "tts_time_ms": "tts",
            "e2e_latency_ms": "e2e",
            "total_time_ms": "e2e",
        }
        return mapping.get(metric_name, "unknown")

    def summary_text(self, issues: List[BottleneckIssue]) -> str:
        """生成简洁的文本汇总"""
        if not issues:
            return "✅ 未发现明显瓶颈，性能状态良好"

        lines = [f"⚠️ 发现 {len(issues)} 个性能问题:"]
        for issue in issues:
            icon = "🚨" if issue.severity == "critical" else "⚠️"
            lines.append(
                f"  {icon} [{issue.severity.upper()}] {issue.stage}: {issue.message}\n"
                f"     建议: {issue.suggestion}"
            )
        return "\n".join(lines)
