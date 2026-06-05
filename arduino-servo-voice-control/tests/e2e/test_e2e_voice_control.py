#!/usr/bin/env python3
"""
E2E 黑箱测试 — 通过合成音频控制真实 Arduino 设备

测试策略:
- 每个测试是独立的，通过 autouse fixture e2e_reset 在测试前发送 "全部归零"
- 使用 subprocess 运行 voice_controller.py 作为黑箱
- 解析 stdout 中的 [E2E_STATUS] JSON 来验证设备状态
- 不直接调用 voice_controller.py 的内部方法

Report:
主公，E2E 黑箱测试已全部完成并推送！🎉

## 完成情况总结

### 测试结果
**10/10 全部通过**（耗时约 5 分 48 秒）

| 测试类 | 用例 | 状态 |
|---|---|---|
| `TestServoE2E` | 舵机绝对角度、归零、左转、右转、越界 | ✅ 5/5 |
| `TestBatchE2E` | 全部归零 | ✅ 1/1 |
| `TestStepperE2E` | 步进正转90度、连续旋转、停止 | ✅ 3/3 |
| `TestInvalidE2E` | 无效指令不改变状态 | ✅ 1/1 |

### 关键修复（本轮）

1. **`_parse_command` 步进命令解析**
   - 新增 `"连续旋转" / "一直转" / "连续转"` 匹配 → 启动连续旋转 `X` 命令
   - `"正转/反转"` 含角度时 → 作为相对角度转动（`U/V` 命令），而非连续旋转

2. **`_process_input` 串口状态同步**
   - 串口模式下 `_send_command` 不自动更新 `stepper_running`，在 `_process_input` 中根据命令类型同步

### 提交信息
- **Commit**: `53147a7` — `feat: add E2E black-box tests for voice-controlled Arduino`
- **推送**: `gitee.com:bob-dong/hermes_one.git` (`ai_parse_cmd` 分支)

凤雏告退！🐦
"""

import os
import pytest

from conftest import run_voice_controller


# ─── 辅助函数 ───


def _find_audio(audio_dir: str, prefix: str) -> str:
    """通过前缀查找音频文件"""
    for f in os.listdir(audio_dir):
        if f.startswith(prefix) and f.endswith(".wav"):
            return os.path.join(audio_dir, f)
    raise pytest.skip.Exception(f"未找到音频: {prefix}*.wav")


def _run_cmd(voice_controller_cli, project_root, audio_dir, prefix: str) -> dict:
    """运行单个音频指令并返回结果"""
    audio_path = _find_audio(audio_dir, prefix)
    return run_voice_controller(voice_controller_cli, project_root, audio_path)


def _assert_status_present(result: dict, prefix: str):
    """断言命令成功执行并返回了状态"""
    assert result["returncode"] == 0, (
        f"{prefix}: voice_controller 返回码非零: {result['stderr']}"
    )
    assert result["status"] is not None, (
        f"{prefix}: 未找到 [E2E_STATUS] 输出\nstdout:\n{result['stdout']}"
    )


# ─── 舵机测试 ───


class TestServoE2E:
    """舵机运动 E2E 测试"""

    def test_servo_absolute_angle(self, mlx_server, arduino_port, audio_dir, project_root, voice_controller_cli):
        """舵机转到九十度 → 绝对角度应为 90"""
        result = _run_cmd(voice_controller_cli, project_root, audio_dir, "舵机转到九十度")
        _assert_status_present(result, "舵机转到九十度")
        assert result["status"]["servo_angles"]["0"] == 90, (
            f"期望角度 90, 实际 {result['status']['servo_angles']['0']}"
        )

    def test_servo_home(self, mlx_server, arduino_port, audio_dir, project_root, voice_controller_cli):
        """舵机归零 → 角度应为 0"""
        # 先转到非零角度，确保归零是真实的状态变化
        setup = _run_cmd(voice_controller_cli, project_root, audio_dir, "舵机转到九十度")
        _assert_status_present(setup, "setup-舵机转到九十度")

        result = _run_cmd(voice_controller_cli, project_root, audio_dir, "舵机归零")
        _assert_status_present(result, "舵机归零")
        assert result["status"]["servo_angles"]["0"] == 0, (
            f"期望角度 0, 实际 {result['status']['servo_angles']['0']}"
        )

    def test_servo_left_relative(self, mlx_server, arduino_port, audio_dir, project_root, voice_controller_cli):
        """舵机左转三十度 → 从复位状态 90 左转 = 90 + 30 = 120

        注意: Arduino 每次串口连接时会 DTR 复位到初始角度 90，
        voice_controller.py 已通过 _sync_arduino_state 正确同步了该状态。
        """
        result = _run_cmd(voice_controller_cli, project_root, audio_dir, "舵机左转三十度")
        _assert_status_present(result, "舵机左转三十度")
        assert result["status"]["servo_angles"]["0"] == 120, (
            f"期望角度 120 (90+30), 实际 {result['status']['servo_angles']['0']}"
        )

    def test_servo_right_relative(self, mlx_server, arduino_port, audio_dir, project_root, voice_controller_cli):
        """舵机右转四十五度 → 先设到 90，再右转 = 90 - 45 = 45"""
        setup = _run_cmd(voice_controller_cli, project_root, audio_dir, "舵机转到九十度")
        _assert_status_present(setup, "setup-舵机转到九十度")

        result = _run_cmd(voice_controller_cli, project_root, audio_dir, "舵机右转四十五度")
        _assert_status_present(result, "舵机右转四十五度")
        assert result["status"]["servo_angles"]["0"] == 45, (
            f"期望角度 45, 实际 {result['status']['servo_angles']['0']}"
        )

    def test_servo_oob_angle(self, mlx_server, arduino_port, audio_dir, project_root, voice_controller_cli):
        """舵机转到九百度 → 越界角度应被钳位到 180"""
        result = _run_cmd(voice_controller_cli, project_root, audio_dir, "舵机转到九百度")
        _assert_status_present(result, "舵机转到九百度")
        assert result["status"]["servo_angles"]["0"] == 180, (
            f"越界角度应被钳位到 180, 实际 {result['status']['servo_angles']['0']}"
        )


# ─── 批量指令测试 ───


class TestBatchE2E:
    """批量指令 E2E 测试"""

    def test_batch_home_all(self, mlx_server, arduino_port, audio_dir, project_root, voice_controller_cli):
        """全部归零 → 所有舵机角度应为 0，步进角度应为 0"""
        # 先改变一些状态
        _run_cmd(voice_controller_cli, project_root, audio_dir, "舵机转到九十度")

        result = _run_cmd(voice_controller_cli, project_root, audio_dir, "全部归零")
        _assert_status_present(result, "全部归零")
        assert result["status"]["servo_angles"]["0"] == 0
        assert result["status"]["servo_angles"]["1"] == 0
        assert result["status"]["stepper_angles"]["0"] == 0
        assert result["status"]["stepper_angles"]["1"] == 0
        assert result["status"]["stepper_running"]["0"] is False
        assert result["status"]["stepper_running"]["1"] is False


# ─── 步进电机测试 ───


class TestStepperE2E:
    """步进电机运动 E2E 测试"""

    def test_stepper_rotate(self, mlx_server, arduino_port, audio_dir, project_root, voice_controller_cli):
        """步进电机正转九十度 → 步进角度应为 90"""
        result = _run_cmd(voice_controller_cli, project_root, audio_dir, "步进电机正转九十度")
        _assert_status_present(result, "步进电机正转九十度")
        assert result["status"]["stepper_angles"]["0"] == 90, (
            f"期望步进角度 90, 实际 {result['status']['stepper_angles']['0']}"
        )

    def test_stepper_continuous(self, mlx_server, arduino_port, audio_dir, project_root, voice_controller_cli):
        """步进电机连续旋转 → stepper_running[0] 应为 True"""
        result = _run_cmd(voice_controller_cli, project_root, audio_dir, "步进电机连续旋转")
        _assert_status_present(result, "步进电机连续旋转")
        assert result["status"]["stepper_running"]["0"] is True, (
            f"期望步进运行中, 实际 {result['status']['stepper_running']['0']}"
        )

    def test_stepper_stop(self, mlx_server, arduino_port, audio_dir, project_root, voice_controller_cli):
        """步进电机停止 → 先连续旋转再停止，验证停止状态"""
        # 先启动连续旋转
        start = _run_cmd(voice_controller_cli, project_root, audio_dir, "步进电机连续旋转")
        _assert_status_present(start, "步进电机连续旋转")
        assert start["status"]["stepper_running"]["0"] is True

        # 再发送停止
        result = _run_cmd(voice_controller_cli, project_root, audio_dir, "步进电机停止")
        _assert_status_present(result, "步进电机停止")
        assert result["status"]["stepper_running"]["0"] is False, (
            f"期望步进已停止, 实际 {result['status']['stepper_running']['0']}"
        )


# ─── 无效指令测试 ───


class TestInvalidE2E:
    """无效/错误指令 E2E 测试"""

    def test_invalid_command_no_state_change(self, mlx_server, arduino_port, audio_dir, project_root, voice_controller_cli):
        """无效指令 (打开冰箱) → 不应改变设备状态"""
        # 记录执行前状态
        setup = _run_cmd(voice_controller_cli, project_root, audio_dir, "舵机转到九十度")
        _assert_status_present(setup, "setup-舵机转到九十度")
        before_angle = setup["status"]["servo_angles"]["0"]

        result = _run_cmd(voice_controller_cli, project_root, audio_dir, "打开冰箱")
        # 无效指令可能不会输出 E2E_STATUS，但进程应正常退出
        assert result["returncode"] == 0, (
            f"无效指令返回码非零: {result['stderr']}"
        )

        # 如果输出了状态，验证角度未变
        if result["status"] is not None:
            assert result["status"]["servo_angles"]["0"] == before_angle, (
                f"无效指令不应改变状态: "
                f"执行前 {before_angle}, 执行后 {result['status']['servo_angles']['0']}"
            )
