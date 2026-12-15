#!/usr/bin/env python3
"""
测试命令文件生成器

根据 README.md 中的语音指令和 llm_parser.py 的 SYSTEM_PROMPT，
自动生成包含正确指令和错误指令的测试文件。

用法:
    python generate_test_commands.py                    # 默认生成 50 条命令
    python generate_test_commands.py --count 100        # 生成 100 条
    python generate_test_commands.py --error-rate 0.3   # 30% 错误指令
    python generate_test_commands.py --output my_test.txt
"""

import argparse
import random
import os


# 正确指令模板（从 README.md 语音指令表格提取）
VALID_SERVO_COMMANDS = [
    # 单舵机指令
    "转到90",
    "转到45度",
    "转到一百二十度",
    "顺时针45",
    "顺时针三十度",
    "逆时针45",
    "逆时针二十度",
    "向右30",
    "向右四十五度",
    "向左30",
    "向左六十度",
    "归零",
    "回零",
    "中间",
    "转到中间",
    # 多舵机指令
    "舵机一号转到90",
    "舵机二号顺时针45",
    "舵机一号逆时针30",
    "舵机二号归零",
    "一号舵机转到六十度",
    "二号舵机向右三十度",
]

VALID_STEPPER_COMMANDS = [
    # 单步进指令
    "步进转到90",
    "步进转到一百八十度",
    "步进顺时针30",
    "步进顺时针四十五度",
    "步进逆时针20",
    "步进逆时针九十度",
    "步进正转",
    "步进反转",
    "步进停止",
    "步进归零",
    "步进慢",
    "步进慢速",
    "步进中",
    "步进中速",
    "步进快",
    "步进快速",
    "步进顺时针三十度快",
    "步进正转快速",
    # 多步进指令
    "一号步进转到90度",
    "二号步进顺时针45度",
    "一号步进停止",
    "二号步进归零",
]

VALID_BATCH_COMMANDS = [
    "全部归零",
    "所有归零",
    "全部归位",
    "所有归位",
    "汇报状态",
    "所有状态",
    "所有停止",
]

# 错误指令模板（刻意构造的异常输入）
INVALID_COMMANDS = [
    # 语义模糊
    "转一下",
    "动一动",
    "转一点",
    "动一下",
    "转个圈",
    "稍微转一下",
    # 超出范围
    "舵机转到200度",
    "舵机转到三百度",
    "步进转到400度",
    "步进转到五百度",
    "逆时针300度",
    "顺时针500度",
    # 设备混淆
    "步进转到中间",
    "舵机连续旋转",
    "步进中间位置",
    "舵机正转",
    "舵机反转",
    "舵机停止",
    # 无意义文本
    "打开冰箱",
    "今天天气真好",
    "你好",
    "谢谢",
    "再见",
    "吃饭了没",
    "这是什么",
    # 拼写错误（模拟 Whisper 误识别）
    "堕机转到九十度",
    "不近顺序针",
    "国灵",
    "步近停止",
    "夺机向右三十度",
    "部近正转",
    "报进逆时针",
    "龟零",
    "庭止",
    "连需旋转",
    # 空/空白（会在生成时处理）
    # 混合语言
    "servo 转到 90 度",
    "stepper 顺时针 30 度",
    "motor 归零",
    "turn right 45 degrees",
    # 其他异常
    "舵机转到负十度",
    "步进转到负九十度",
    "舵机三号转到90度",  # 超出设备编号
    "三号步进顺时针30度",  # 超出设备编号
    "步进转到3.14度",  # 非整数角度
    "舵机转到九十点五度",  # 非整数角度
]


def generate_commands(count: int, error_rate: float) -> list[str]:
    """生成测试命令列表"""
    all_valid = VALID_SERVO_COMMANDS + VALID_STEPPER_COMMANDS + VALID_BATCH_COMMANDS

    commands = []
    invalid_count = int(count * error_rate)
    valid_count = count - invalid_count

    # 生成正确指令（允许重复，随机选择）
    for _ in range(valid_count):
        commands.append(("valid", random.choice(all_valid)))

    # 生成错误指令
    for _ in range(invalid_count):
        commands.append(("invalid", random.choice(INVALID_COMMANDS)))

    # 打乱顺序
    random.shuffle(commands)

    return commands


def write_commands_file(commands: list, output_path: str):
    """写入命令文件"""
    with open(output_path, 'w', encoding='utf-8') as f:
        f.write("# 自动生成的测试命令文件\n")
        f.write(f"# 正确指令: {sum(1 for t, _ in commands if t == 'valid')} 条\n")
        f.write(f"# 错误指令: {sum(1 for t, _ in commands if t == 'invalid')} 条\n")
        f.write(f"# 总计: {len(commands)} 条\n")
        f.write("#\n")
        f.write("# 正确指令示例:\n")
        for cmd in VALID_SERVO_COMMANDS[:3]:
            f.write(f"#   - {cmd}\n")
        f.write("#\n")
        f.write("# 错误指令示例:\n")
        for cmd in INVALID_COMMANDS[:3]:
            f.write(f"#   - {cmd}\n")
        f.write("#\n\n")

        for i, (tag, cmd) in enumerate(commands, 1):
            f.write(f"{cmd}\n")

    print(f"✅ 已生成测试命令文件: {output_path}")
    print(f"   正确指令: {sum(1 for t, _ in commands if t == 'valid')} 条")
    print(f"   错误指令: {sum(1 for t, _ in commands if t == 'invalid')} 条")
    print(f"   总计: {len(commands)} 条")


def main():
    parser = argparse.ArgumentParser(description="生成测试命令文件")
    parser.add_argument('--count', type=int, default=50, help='生成命令总数 (默认: 50)')
    parser.add_argument('--error-rate', type=float, default=0.2, help='错误指令比例 0.0~1.0 (默认: 0.2)')
    parser.add_argument('--output', type=str, default='test_commands.txt', help='输出文件路径 (默认: test_commands.txt)')
    parser.add_argument('--seed', type=int, default=None, help='随机种子，用于复现')
    args = parser.parse_args()

    if args.seed is not None:
        random.seed(args.seed)

    # 限制错误率在合理范围
    error_rate = max(0.0, min(1.0, args.error_rate))

    commands = generate_commands(args.count, error_rate)
    write_commands_file(commands, args.output)


if __name__ == "__main__":
    main()
