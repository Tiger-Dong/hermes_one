#!/usr/bin/env python3
"""
日志分析工具

离线分析 voice_controller 生成的 JSON Lines 日志文件，
生成统计报表、对比分析和可视化图表。

用法:
    python analyze_log.py logs/voice_controller_20260607_123456.jsonl
    python analyze_log.py logs/voice_controller_20260607_123456.jsonl --export report.json
    python analyze_log.py logs/voice_controller_20260607_123456.jsonl --export report.csv
    python analyze_log.py logs/voice_controller_20260607_123456.jsonl --plot
"""

import argparse
import json
import csv
import sys
from pathlib import Path
from collections import Counter
from typing import Optional


def load_log_entries(log_path: str) -> list[dict]:
    """加载 JSON Lines 日志文件"""
    entries = []
    path = Path(log_path)
    if not path.exists():
        print(f"❌ 日志文件不存在: {log_path}")
        sys.exit(1)

    with open(path, 'r', encoding='utf-8') as f:
        for i, line in enumerate(f, 1):
            line = line.strip()
            if not line:
                continue
            try:
                entries.append(json.loads(line))
            except json.JSONDecodeError as e:
                print(f"⚠️ 第 {i} 行 JSON 解析失败: {e}")

    print(f"✅ 加载 {len(entries)} 条日志记录")
    return entries


def analyze_entries(entries: list[dict]) -> dict:
    """分析日志条目，生成统计报告"""
    total = len(entries)
    if total == 0:
        return {"error": "日志为空"}

    # 按解析器分类
    llm_entries = [e for e in entries if e.get("parser_type") == "llm"]
    regex_entries = [e for e in entries if e.get("parser_type") == "regex"]
    none_entries = [e for e in entries if e.get("parser_type") is None]

    # LLM 统计
    llm_total = len(llm_entries)
    llm_success = sum(1 for e in llm_entries if e.get("parse_success"))
    llm_failed = llm_total - llm_success
    llm_error_rate = llm_failed / llm_total if llm_total > 0 else 0
    llm_times = [e.get("parse_duration_ms", 0) for e in llm_entries if e.get("parse_duration_ms") is not None]
    llm_avg_time = sum(llm_times) / len(llm_times) if llm_times else 0
    llm_min_time = min(llm_times) if llm_times else 0
    llm_max_time = max(llm_times) if llm_times else 0

    # RegEx 统计
    regex_total = len(regex_entries)
    regex_success = sum(1 for e in regex_entries if e.get("parse_success"))
    regex_failed = regex_total - regex_success
    regex_error_rate = regex_failed / regex_total if regex_total > 0 else 0
    regex_times = [e.get("parse_duration_ms", 0) for e in regex_entries if e.get("parse_duration_ms") is not None]
    regex_avg_time = sum(regex_times) / len(regex_times) if regex_times else 0
    regex_min_time = min(regex_times) if regex_times else 0
    regex_max_time = max(regex_times) if regex_times else 0

    # 总体统计
    total_success = sum(1 for e in entries if e.get("parse_success"))
    total_failed = total - total_success
    overall_error_rate = total_failed / total if total > 0 else 0

    # Arduino 统计
    arduino_entries = [e for e in entries if e.get("arduino_sent") is not None]
    arduino_success = sum(1 for e in arduino_entries if e.get("arduino_success"))
    arduino_failed = len(arduino_entries) - arduino_success
    arduino_success_rate = arduino_success / len(arduino_entries) if arduino_entries else 0

    # 错误分类统计
    parse_errors = Counter()
    arduino_errors = Counter()
    for e in entries:
        if not e.get("parse_success") and e.get("parse_error"):
            err = e["parse_error"]
            if "LLM" in err:
                parse_errors["LLM 解析失败"] += 1
            elif "RegEx" in err or "正则" in err:
                parse_errors["RegEx 解析失败"] += 1
            elif "无法理解" in err:
                parse_errors["无法理解"] += 1
            else:
                parse_errors["其他解析错误"] += 1

        if e.get("arduino_sent") and not e.get("arduino_success") and e.get("arduino_error"):
            err = e["arduino_error"]
            if "ERR,01" in err or "格式错误" in err:
                arduino_errors["格式错误(ERR,01)"] += 1
            elif "ERR,02" in err or "缺少参数" in err:
                arduino_errors["缺少参数(ERR,02)"] += 1
            elif "ERR,03" in err or "设备越界" in err:
                arduino_errors["设备越界(ERR,03)"] += 1
            elif "ERR,04" in err or "未知动作" in err:
                arduino_errors["未知动作(ERR,04)"] += 1
            else:
                arduino_errors[f"其他: {err}"] += 1

    # 设备类型统计
    device_types = Counter(e.get("device_type") for e in entries if e.get("device_type"))

    # 时间范围
    timestamps = [e.get("timestamp", "") for e in entries if e.get("timestamp")]

    return {
        "summary": {
            "total_commands": total,
            "total_parsed": total_success,
            "total_failed": total_failed,
            "overall_parse_error_rate": round(overall_error_rate, 4),
            "overall_parse_success_rate": round(1 - overall_error_rate, 4),
        },
        "llm": {
            "count": llm_total,
            "success": llm_success,
            "failed": llm_failed,
            "error_rate": round(llm_error_rate, 4),
            "success_rate": round(1 - llm_error_rate, 4),
            "avg_parse_time_ms": round(llm_avg_time, 2),
            "min_parse_time_ms": round(llm_min_time, 2),
            "max_parse_time_ms": round(llm_max_time, 2),
        },
        "regex": {
            "count": regex_total,
            "success": regex_success,
            "failed": regex_failed,
            "error_rate": round(regex_error_rate, 4),
            "success_rate": round(1 - regex_error_rate, 4),
            "avg_parse_time_ms": round(regex_avg_time, 2),
            "min_parse_time_ms": round(regex_min_time, 2),
            "max_parse_time_ms": round(regex_max_time, 2),
        },
        "arduino": {
            "total_sent": len(arduino_entries),
            "success": arduino_success,
            "failed": arduino_failed,
            "success_rate": round(arduino_success_rate, 4),
        },
        "parse_errors": dict(parse_errors),
        "arduino_errors": dict(arduino_errors),
        "device_types": dict(device_types),
        "time_range": {
            "first": timestamps[0] if timestamps else None,
            "last": timestamps[-1] if timestamps else None,
        },
    }


def print_report(report: dict):
    """打印终端报表"""
    if "error" in report:
        print(f"❌ {report['error']}")
        return

    s = report["summary"]
    llm = report["llm"]
    regex = report["regex"]
    arduino = report["arduino"]

    print("\n" + "=" * 60)
    print("📊 日志分析报告")
    print("=" * 60)

    print("\n📋 总体概况")
    print(f"{'─' * 40}")
    print(f"  总命令数:            {s['total_commands']}")
    print(f"  解析成功:            {s['total_parsed']}")
    print(f"  解析失败:            {s['total_failed']}")
    print(f"  总体解析错误率:      {s['overall_parse_error_rate']*100:.1f}%")
    print(f"  总体解析成功率:      {s['overall_parse_success_rate']*100:.1f}%")

    print("\n🤖 LLM 解析统计")
    print(f"{'─' * 40}")
    if llm["count"] > 0:
        print(f"  使用次数:            {llm['count']}")
        print(f"  成功:                {llm['success']}")
        print(f"  失败:                {llm['failed']}")
        print(f"  错误率:              {llm['error_rate']*100:.1f}%")
        print(f"  平均耗时:            {llm['avg_parse_time_ms']:.1f} ms")
        print(f"  耗时范围:            {llm['min_parse_time_ms']:.1f} ~ {llm['max_parse_time_ms']:.1f} ms")
    else:
        print("  (未使用)")

    print("\n🔧 RegEx 解析统计")
    print(f"{'─' * 40}")
    if regex["count"] > 0:
        print(f"  使用次数:            {regex['count']}")
        print(f"  成功:                {regex['success']}")
        print(f"  失败:                {regex['failed']}")
        print(f"  错误率:              {regex['error_rate']*100:.1f}%")
        print(f"  平均耗时:            {regex['avg_parse_time_ms']:.1f} ms")
        print(f"  耗时范围:            {regex['min_parse_time_ms']:.1f} ~ {regex['max_parse_time_ms']:.1f} ms")
    else:
        print("  (未使用)")

    print("\n🔌 Arduino 执行统计")
    print(f"{'─' * 40}")
    print(f"  发送命令:            {arduino['total_sent']}")
    print(f"  成功:                {arduino['success']}")
    print(f"  失败:                {arduino['failed']}")
    print(f"  成功率:              {arduino['success_rate']*100:.1f}%")

    if report["parse_errors"]:
        print("\n⚠️ 解析错误分类")
        print(f"{'─' * 40}")
        for err_type, count in report["parse_errors"].items():
            print(f"  {err_type}: {count}")

    if report["arduino_errors"]:
        print("\n❌ Arduino 错误分类")
        print(f"{'─' * 40}")
        for err_type, count in report["arduino_errors"].items():
            print(f"  {err_type}: {count}")

    if report["device_types"]:
        print("\n📟 设备类型分布")
        print(f"{'─' * 40}")
        for dtype, count in report["device_types"].items():
            print(f"  {dtype}: {count}")

    print("\n" + "=" * 60)


def export_json(report: dict, output_path: str):
    """导出 JSON 报告"""
    with open(output_path, 'w', encoding='utf-8') as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    print(f"📄 JSON 报告已保存: {output_path}")


def export_csv(entries: list[dict], output_path: str):
    """导出 CSV 明细"""
    if not entries:
        print("⚠️ 无数据可导出")
        return

    # 确定所有字段
    all_keys = set()
    for e in entries:
        all_keys.update(e.keys())

    # 固定字段顺序
    fieldnames = [
        "seq", "timestamp", "raw_command", "parser_type",
        "parse_duration_ms", "parsed_command", "parsed_desc",
        "device_id", "device_type", "parse_success", "parse_error",
        "arduino_sent", "arduino_response", "arduino_success", "arduino_error",
    ]
    # 添加其他字段
    for k in sorted(all_keys):
        if k not in fieldnames:
            fieldnames.append(k)

    with open(output_path, 'w', encoding='utf-8', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for e in entries:
            row = {}
            for k in fieldnames:
                v = e.get(k)
                if isinstance(v, list):
                    row[k] = "|".join(str(x) for x in v)
                else:
                    row[k] = v
            writer.writerow(row)

    print(f"📄 CSV 明细已保存: {output_path}")


def generate_plots(report: dict, entries: list[dict], output_dir: Path):
    """生成可视化图表（需要 matplotlib）"""
    try:
        import matplotlib.pyplot as plt
        import matplotlib
        matplotlib.use('Agg')  # 非交互式后端
    except ImportError:
        print("⚠️ 未安装 matplotlib，跳过图表生成")
        print("   安装: pip install matplotlib")
        return

    output_dir.mkdir(exist_ok=True)

    # 1. 解析耗时分布直方图
    llm_times = [e.get("parse_duration_ms", 0) for e in entries if e.get("parser_type") == "llm" and e.get("parse_duration_ms") is not None]
    regex_times = [e.get("parse_duration_ms", 0) for e in entries if e.get("parser_type") == "regex" and e.get("parse_duration_ms") is not None]

    if llm_times or regex_times:
        fig, ax = plt.subplots(figsize=(10, 6))
        if llm_times:
            ax.hist(llm_times, bins=20, alpha=0.7, label=f"LLM (n={len(llm_times)})", color="skyblue")
        if regex_times:
            ax.hist(regex_times, bins=20, alpha=0.7, label=f"RegEx (n={len(regex_times)})", color="salmon")
        ax.set_xlabel("Parse Time (ms)")
        ax.set_ylabel("Count")
        ax.set_title("Parse Time Distribution")
        ax.legend()
        ax.grid(True, alpha=0.3)
        plot_path = output_dir / "parse_time_distribution.png"
        plt.savefig(plot_path, dpi=150, bbox_inches="tight")
        plt.close()
        print(f"📊 图表已保存: {plot_path}")

    # 2. 错误率对比柱状图
    categories = []
    success_rates = []
    colors = []

    if report["llm"]["count"] > 0:
        categories.append("LLM")
        success_rates.append(report["llm"]["success_rate"] * 100)
        colors.append("skyblue")
    if report["regex"]["count"] > 0:
        categories.append("RegEx")
        success_rates.append(report["regex"]["success_rate"] * 100)
        colors.append("salmon")
    categories.append("Overall")
    success_rates.append(report["summary"]["overall_parse_success_rate"] * 100)
    colors.append("lightgreen")

    fig, ax = plt.subplots(figsize=(8, 6))
    bars = ax.bar(categories, success_rates, color=colors, edgecolor="black")
    ax.set_ylabel("Success Rate (%)")
    ax.set_title("Parse Success Rate Comparison")
    ax.set_ylim(0, 105)
    for bar, rate in zip(bars, success_rates):
        ax.text(bar.get_x() + bar.get_width()/2, bar.get_height() + 1,
                f"{rate:.1f}%", ha="center", va="bottom", fontweight="bold")
    ax.grid(True, alpha=0.3, axis="y")
    plot_path = output_dir / "success_rate_comparison.png"
    plt.savefig(plot_path, dpi=150, bbox_inches="tight")
    plt.close()
    print(f"📊 图表已保存: {plot_path}")

    # 3. 设备类型分布饼图
    if report["device_types"]:
        fig, ax = plt.subplots(figsize=(8, 8))
        labels = list(report["device_types"].keys())
        sizes = list(report["device_types"].values())
        colors_pie = plt.cm.Set3(range(len(labels)))
        ax.pie(sizes, labels=labels, autopct="%1.1f%%", startangle=90, colors=colors_pie)
        ax.set_title("Device Type Distribution")
        plot_path = output_dir / "device_type_distribution.png"
        plt.savefig(plot_path, dpi=150, bbox_inches="tight")
        plt.close()
        print(f"📊 图表已保存: {plot_path}")


def main():
    parser = argparse.ArgumentParser(description="日志分析工具")
    parser.add_argument("log_file", help="JSON Lines 日志文件路径")
    parser.add_argument("--export", type=str, help="导出报告到指定文件 (.json 或 .csv)")
    parser.add_argument("--plot", action="store_true", help="生成可视化图表")
    args = parser.parse_args()

    # 加载日志
    entries = load_log_entries(args.log_file)

    # 分析
    report = analyze_entries(entries)

    # 打印报表
    print_report(report)

    # 导出
    if args.export:
        export_path = Path(args.export)
        if export_path.suffix.lower() == ".json":
            export_json(report, str(export_path))
        elif export_path.suffix.lower() == ".csv":
            export_csv(entries, str(export_path))
        else:
            # 默认 JSON
            export_json(report, str(export_path) + ".json")

    # 图表
    if args.plot:
        log_path = Path(args.log_file)
        plot_dir = log_path.parent / f"plots_{log_path.stem}"
        generate_plots(report, entries, plot_dir)


if __name__ == "__main__":
    main()
