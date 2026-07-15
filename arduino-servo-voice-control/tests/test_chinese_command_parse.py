#!/usr/bin/env python3
"""Chinese and pinyin-based command parsing tests for the stdin-first controller."""

from voice_controller import ServoVoiceController


def _ctrl():
    return ServoVoiceController(test_mode=True, no_feedback=True)


def test_chinese_batch_commands():
    c = _ctrl()
    assert c._parse_command("全部归零") == ("D,0", "全部归零", -1, "batch", None)
    assert c._parse_command("汇报状态") == ("E", "查询状态", -1, "batch", None)
    assert c._parse_command("所有停止") == ("F", "全部停止", -1, "batch", None)
    c.cleanup()


def test_chinese_rotate_and_stop_commands():
    c = _ctrl()
    assert c._parse_command("转到90度") == ("T,0,90,8", "电机1转到90度", 0, "stepper", 8)
    assert c._parse_command("电机一旋转三度") == (
        "U,0,3,8", "电机1顺时针3度", 0, "stepper", 8
    )
    assert c._parse_command("一号电机旋转三度") == (
        "U,0,3,8", "电机1顺时针3度", 0, "stepper", 8
    )
    assert c._parse_command("第一电机旋转三度") == (
        "U,0,3,8", "电机1顺时针3度", 0, "stepper", 8
    )
    assert c._parse_command("电机二逆时针三度") == (
        "V,1,3,8", "电机2逆时针3度", 1, "stepper", 8
    )
    assert c._parse_command("第二电机逆时针三度") == (
        "V,1,3,8", "电机2逆时针3度", 1, "stepper", 8
    )
    assert c._parse_command("电机三顺时针旋转三度") == (
        "U,2,3,8", "电机3顺时针3度", 2, "stepper", 8
    )
    assert c._parse_command("电机四逆时针旋转三度") == (
        "V,3,3,8", "电机4逆时针3度", 3, "stepper", 8
    )
    assert c._parse_command("电机五旋转三度") == (
        "U,4,3,8", "电机5顺时针3度", 4, "stepper", 8
    )
    assert c._parse_command("五号电机顺时针旋转十度") == (
        "U,4,10,8", "电机5顺时针10度", 4, "stepper", 8
    )
    assert c._parse_command("六号电机逆时针旋转十度") == (
        "V,5,10,8", "电机6逆时针10度", 5, "stepper", 8
    )
    assert c._parse_command("张飞顺时针旋转三十度") == (
        "U,0,30,8", "电机1顺时针30度", 0, "stepper", 8
    )
    assert c._parse_command("赵云逆时针旋转二十度快速") == (
        "V,1,20,16", "电机2逆时针20度", 1, "stepper", 16
    )
    assert c._parse_command("真实。右号电机逆时针旋转二十度。") is None
    assert c._parse_command("右照云停止") == ("Z,5,0", "电机6已停止", 5, "stepper", None)
    assert c._parse_command("舵机三，逆时针旋转三度。") is None
    assert c._parse_command("天气五，逆时针行驶一百五十度。") is None
    c.cleanup()


def test_chinese_speed_memory_and_default_nudge():
    c = _ctrl()
    assert c._parse_command("快速") == ("C,0,16", "电机1设为快速", 0, "stepper", None)
    assert c._parse_command("一号顺时针") == ("U,0,10,16", "电机1顺时针10度", 0, "stepper", 16)
    assert c._parse_command("细调逆时针") == ("V,1,10,8", "电机2逆时针10度", 1, "stepper", 8)
    c.cleanup()


def test_pinyin_normalization_covers_common_asr_variants():
    c = _ctrl()
    assert c._parse_command("不禁归零") == ("W,0,0", "电机1归零", 0, "stepper", None)
    assert c._parse_command("顺序针20度") == ("U,0,20,8", "电机1顺时针20度", 0, "stepper", 8)
    assert c._parse_command("报进停止") == ("Z,0,0", "电机1已停止", 0, "stepper", None)
    c.cleanup()