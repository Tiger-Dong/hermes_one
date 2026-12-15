#!/usr/bin/env python3
"""
报告生成器 — 从 Metrics 数据生成人类可读的测试报告

支持:
- Markdown 表格 + 文本图表
- JSON 导出
- 历史基线对比

使用:
    from src.test_framework.report_generator import ReportGenerator
    from src.test_framework.metrics_collector import MetricsCollector

    metrics = MetricsCollector()
    # ... 运行 pipeline 并收集 metrics

    gen = ReportGenerator(output_dir="reports")
    report_path = gen.generate(metrics, label="集成测试")
    print(f"报告已生成: {report_path}")
"""

import json
import os
import time
from pathlib import Path
from typing import Dict, List, Optional, Any

from src.test_framework.metrics_collector import MetricsCollector
from src.test_framework.bottleneck_analyzer import BottleneckAnalyzer


class ReportGenerator:
    """测试报告生成器"""

    def __init__(self, output_dir: str = "reports"):
        self.output_dir = Path(output_dir)
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.analyzer = BottleneckAnalyzer()

    def generate(
        self,
        metrics: MetricsCollector,
        label: str = "测试报告",
        compare_baseline: Optional[Path] = None,
    ) -> Path:
        """
        生成完整测试报告

        Args:
            metrics: MetricsCollector 实例
            label: 报告标题
            compare_baseline: 可选的历史基线 JSON 文件路径

        Returns:
            生成的报告目录路径
        """
        timestamp = time.strftime("%Y%m%d_%H%M%S")
        report_dir = self.output_dir / timestamp
        report_dir.mkdir(parents=True, exist_ok=True)

        baseline = metrics.get_baseline()
        issues = self.analyzer.analyze(metrics)

        # 历史对比
        comparison = None
        if compare_baseline and compare_baseline.exists():
            with open(compare_baseline) as f:
                old_baseline = json.load(f)
            comparison = self._compare_baselines(old_baseline, baseline)

        # 写入 JSON
        json_path = report_dir / "baseline.json"
        with open(json_path, "w", encoding="utf-8") as f:
            json.dump(baseline, f, indent=2, ensure_ascii=False)

        # 写入 Markdown
        md_path = report_dir / "report.md"
        with open(md_path, "w", encoding="utf-8") as f:
            f.write(self._render_markdown(label, baseline, issues, comparison))

        return report_dir

    def _render_markdown(
        self,
        label: str,
        baseline: Dict[str, Any],
        issues: List[Any],
        comparison: Optional[Dict[str, Any]],
    ) -> str:
        """渲染 Markdown 报告"""
        lines = [
            f"# {label}",
            "",
            f"生成时间: {time.strftime('%Y-%m-%d %H:%M:%S')}",
            f"基线 ID: `{baseline.get('baseline_id', 'N/A')}`",
            "",
            "## 环境信息",
            "",
        ]

        env = baseline.get("environment", {})
        lines.append(f"- **平台**: {env.get('platform', 'N/A')}")
        lines.append(f"- **Python**: {env.get('python', 'N/A')}")
        lines.append(f"- **处理器**: {env.get('processor', 'N/A')}")
        lines.append("")

        # ─── Metrics 表格 ───
        lines.append("## 性能 Metrics")
        lines.append("")
        lines.append("| Metric | Count | Mean (ms) | Min | Max | Median | P95 | P99 |")
        lines.append("|--------|-------|-----------|-----|-----|--------|-----|-----|")

        metrics = baseline.get("metrics", {})
        metric_order = [
            "whisper_time_ms",
            "parse_time_ms",
            "serial_rtt_ms",
            "tts_time_ms",
            "e2e_latency_ms",
            "total_time_ms",
        ]

        for name in metric_order:
            if name not in metrics:
                continue
            m = metrics[name]
            lines.append(
                f"| {name} | {m.get('count', 0)} | "
                f"{m.get('mean', 0):.1f} | {m.get('min', 0):.1f} | "
                f"{m.get('max', 0):.1f} | {m.get('median', 0):.1f} | "
                f"{m.get('p95', 0):.1f} | {m.get('p99', 0):.1f} |"
            )

        if "_meta" in metrics:
            meta = metrics["_meta"]
            lines.append("")
            lines.append(f"- **总运行次数**: {meta.get('total_runs', 0)}")
            lines.append(f"- **成功率**: {meta.get('success_rate', 0)*100:.1f}%")

        lines.append("")

        # ─── 瓶颈诊断 ───
        lines.append("## 瓶颈诊断")
        lines.append("")
        if issues:
            for issue in issues:
                icon = "🚨" if issue.severity == "critical" else "⚠️"
                lines.append(f"### {icon} [{issue.severity.upper()}] {issue.stage}")
                lines.append("")
                lines.append(f"- **问题**: {issue.message}")
                lines.append(f"- **建议**: {issue.suggestion}")
                lines.append(f"- **实际值**: {issue.value:.1f} ms")
                lines.append(f"- **阈值**: {issue.threshold:.1f} ms")
                lines.append("")
        else:
            lines.append("✅ 未发现明显瓶颈，性能状态良好")
            lines.append("")

        # ─── 基线对比 ───
        if comparison:
            lines.append("## 基线对比")
            lines.append("")
            lines.append("| Metric | 旧基线 | 新基线 | 变化 | 状态 |")
            lines.append("|--------|--------|--------|------|------|")
            for item in comparison.get("changes", []):
                icon = "📈" if item["status"] == "improved" else ("📉" if item["status"] == "regressed" else "⏭️")
                lines.append(
                    f"| {item['metric']} | {item['old']:.1f} | {item['new']:.1f} | "
                    f"{item['delta_pct']:+.1f}% | {icon} {item['status']} |"
                )
            lines.append("")

        return "\n".join(lines)

    def _compare_baselines(
        self,
        old: Dict[str, Any],
        new: Dict[str, Any],
        threshold_pct: float = 20.0,
    ) -> Dict[str, Any]:
        """
        对比两个基线，返回变化列表"""
        old_metrics = old.get("metrics", {})
        new_metrics = new.get("metrics", {})
        changes = []

        for name in old_metrics:
            if name == "_meta" or name not in new_metrics:
                continue
            old_mean = old_metrics[name].get("mean", 0)
            new_mean = new_metrics[name].get("mean", 0)
            if old_mean == 0:
                continue
            delta_pct = (new_mean - old_mean) / old_mean * 100

            if abs(delta_pct) < threshold_pct:
                status = "stable"
            elif delta_pct < 0:
                status = "improved"
            else:
                status = "regressed"

            changes.append({
                "metric": name,
                "old": old_mean,
                "new": new_mean,
                "delta_pct": delta_pct,
                "status": status,
            })

        # 按回归程度排序
        changes.sort(key=lambda x: x["delta_pct"], reverse=True)

        return {
            "old_baseline_id": old.get("baseline_id", "unknown"),
            "new_baseline_id": new.get("baseline_id", "unknown"),
            "changes": changes,
        }

    def list_reports(self) -> List[Path]:
        """列出所有已生成的报告目录"""
        if not self.output_dir.exists():
            return []
        return sorted([d for d in self.output_dir.iterdir() if d.is_dir()])
