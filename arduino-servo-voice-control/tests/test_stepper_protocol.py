#!/usr/bin/env python3
"""
V3 步进协议模拟测试 — Arduino 固件步进部分的协议模拟器 + 测试

测试范围:
- 步进单机命令: T/U/V/W/X/C/Z
- 批量/全设备命令: D/E/F
- 响应格式: OKS,<id>,<angle> / ALL,...S0:x,S1:y
- 错误处理: 越界/格式错误/未知动作
"""

import unittest


class ArduinoStepperProtocol:
    """Arduino V3 固件模拟器 (步进 + 舵机)"""

    SERVO_COUNT = 2
    STEPPER_COUNT = 2
    SERVO_MIN = 0
    SERVO_MAX = 180
    STEPPER_MOD = 360

    def __init__(self):
        self.servo_angles = {0: 90, 1: 90}
        self.stepper_angles = {0: 0, 1: 0}
        self.stepper_speeds = {0: 5, 1: 5}
        self.stepper_running = {0: False, 1: False}

    def _clamp_servo(self, v):
        return max(self.SERVO_MIN, min(self.SERVO_MAX, v))

    def _clamp_stepper(self, v):
        v = v % self.STEPPER_MOD
        return v if v >= 0 else v + self.STEPPER_MOD

    def process_command(self, cmd: str) -> str:
        cmd = cmd.strip()
        if not cmd:
            return "ERR,01"

        action = cmd[0]
        parts = cmd.split(",")

        # ── 批量无参数命令 ──
        if action == "Q":
            return f"ALL,0:{self.servo_angles[0]},1:{self.servo_angles[1]}"
        if action == "E":
            return (
                f"ALL,0:{self.servo_angles[0]},1:{self.servo_angles[1]},"
                f"S0:{self.stepper_angles[0]},S1:{self.stepper_angles[1]}"
            )
        if action == "F":
            self.stepper_running = {0: False, 1: False}
            return f"OKS,0,{self.stepper_angles[0]}"

        # ── 需要参数的命令 ──
        if len(parts) < 2:
            return "ERR,02"

        # D,<angle> 批量归位
        if action == "D":
            try:
                angle = int(parts[1])
            except ValueError:
                return "ERR,02"
            for i in range(self.SERVO_COUNT):
                self.servo_angles[i] = self._clamp_servo(angle)
            for i in range(self.STEPPER_COUNT):
                self.stepper_angles[i] = 0
            return f"ALL,0:{self.servo_angles[0]},1:{self.servo_angles[1]}"

        # 步进/舵机单机命令 需要 ID
        if len(parts) < 2:
            return "ERR,02"
        try:
            dev_id = int(parts[1])
        except ValueError:
            return "ERR,02"

        # ── 舵机命令 (保持 V2 兼容) ──
        if action in ("R", "L", "A", "H", "S"):
            if dev_id < 0 or dev_id >= self.SERVO_COUNT:
                return "ERR,03"
            if action == "R":
                if len(parts) < 3:
                    return "ERR,02"
                val = int(parts[2])
                self.servo_angles[dev_id] = self._clamp_servo(self.servo_angles[dev_id] + val)
            elif action == "L":
                if len(parts) < 3:
                    return "ERR,02"
                val = int(parts[2])
                self.servo_angles[dev_id] = self._clamp_servo(self.servo_angles[dev_id] - val)
            elif action == "A":
                if len(parts) < 3:
                    return "ERR,02"
                val = int(parts[2])
                self.servo_angles[dev_id] = self._clamp_servo(val)
            elif action == "H":
                self.servo_angles[dev_id] = 90
            elif action == "S":
                pass  # 仅查询，不改变角度
            return f"OK,{dev_id},{self.servo_angles[dev_id]}"

        # ── 步进命令 ──
        if action in ("T", "U", "V", "W", "X", "C", "Z"):
            if dev_id < 0 or dev_id >= self.STEPPER_COUNT:
                return "ERR,03"

            if action == "T":
                if len(parts) < 4:
                    return "ERR,02"
                angle = int(parts[2])
                speed = int(parts[3])
                self.stepper_angles[dev_id] = self._clamp_stepper(angle)
                self.stepper_speeds[dev_id] = speed
                return f"OKS,{dev_id},{self.stepper_angles[dev_id]}"

            if action == "U":
                if len(parts) < 4:
                    return "ERR,02"
                angle = int(parts[2])
                speed = int(parts[3])
                self.stepper_angles[dev_id] = self._clamp_stepper(self.stepper_angles[dev_id] + angle)
                self.stepper_speeds[dev_id] = speed
                return f"OKS,{dev_id},{self.stepper_angles[dev_id]}"

            if action == "V":
                if len(parts) < 4:
                    return "ERR,02"
                angle = int(parts[2])
                speed = int(parts[3])
                self.stepper_angles[dev_id] = self._clamp_stepper(self.stepper_angles[dev_id] - angle)
                self.stepper_speeds[dev_id] = speed
                return f"OKS,{dev_id},{self.stepper_angles[dev_id]}"

            if action == "W":
                self.stepper_angles[dev_id] = 0
                return f"OKS,{dev_id},0"

            if action == "X":
                if len(parts) < 4:
                    return "ERR,02"
                direction = int(parts[2])
                speed = int(parts[3])
                self.stepper_running[dev_id] = (direction != 0)
                self.stepper_speeds[dev_id] = speed
                return f"OKS,{dev_id},{self.stepper_angles[dev_id]}"

            if action == "C":
                if len(parts) < 3:
                    return "ERR,02"
                speed = int(parts[2])
                self.stepper_speeds[dev_id] = speed
                return f"OKS,{dev_id},{self.stepper_angles[dev_id]}"

            if action == "Z":
                self.stepper_running[dev_id] = False
                return f"OKS,{dev_id},{self.stepper_angles[dev_id]}"

        return "ERR,04"


@unittest.skip("V3 步进协议待 Task 7 Arduino 固件实现 — 去掉本行即启用")
class TestStepperAbsolute(unittest.TestCase):
    """步进绝对角度 T,<id>,<angle>,<speed>"""

    def setUp(self):
        self.sim = ArduinoStepperProtocol()

    def test_basic(self):
        resp = self.sim.process_command("T,0,90,5")
        self.assertEqual(resp, "OKS,0,90")
        self.assertEqual(self.sim.stepper_angles[0], 90)
        self.assertEqual(self.sim.stepper_speeds[0], 5)

    def test_stepper_1(self):
        resp = self.sim.process_command("T,1,180,8")
        self.assertEqual(resp, "OKS,1,180")
        self.assertEqual(self.sim.stepper_angles[1], 180)
        self.assertEqual(self.sim.stepper_speeds[1], 8)

    def test_wrap_360(self):
        resp = self.sim.process_command("T,0,450,5")
        self.assertEqual(resp, "OKS,0,90")  # 450 % 360 = 90


@unittest.skip("V3 步进协议待 Task 7 实现")
class TestStepperRelative(unittest.TestCase):
    """步进相对旋转 U/V"""

    def setUp(self):
        self.sim = ArduinoStepperProtocol()

    def test_cw_from_zero(self):
        resp = self.sim.process_command("U,0,30,5")
        self.assertEqual(resp, "OKS,0,30")

    def test_cw_accumulate(self):
        self.sim.process_command("U,0,30,5")
        resp = self.sim.process_command("U,0,40,5")
        self.assertEqual(resp, "OKS,0,70")

    def test_ccw_from_zero(self):
        resp = self.sim.process_command("V,0,20,5")
        self.assertEqual(resp, "OKS,0,340")  # -20 mod 360 = 340

    def test_cw_wrap(self):
        self.sim.stepper_angles[0] = 350
        resp = self.sim.process_command("U,0,30,5")
        self.assertEqual(resp, "OKS,0,20")  # 350+30=380 mod 360=20


@unittest.skip("V3 步进协议待 Task 7 实现")
class TestStepperContinuous(unittest.TestCase):
    """步进连续旋转 X / 停止 Z / 归零 W / 设速 C"""

    def setUp(self):
        self.sim = ArduinoStepperProtocol()

    def test_continuous_cw(self):
        resp = self.sim.process_command("X,0,1,8")
        self.assertEqual(resp, "OKS,0,0")
        self.assertTrue(self.sim.stepper_running[0])
        self.assertEqual(self.sim.stepper_speeds[0], 8)

    def test_continuous_ccw(self):
        resp = self.sim.process_command("X,0,2,5")
        self.assertEqual(resp, "OKS,0,0")
        self.assertTrue(self.sim.stepper_running[0])

    def test_stop(self):
        self.sim.process_command("X,0,1,5")
        resp = self.sim.process_command("Z,0")
        self.assertEqual(resp, "OKS,0,0")
        self.assertFalse(self.sim.stepper_running[0])

    def test_home(self):
        self.sim.stepper_angles[0] = 90
        resp = self.sim.process_command("W,0,0")
        self.assertEqual(resp, "OKS,0,0")
        self.assertEqual(self.sim.stepper_angles[0], 0)

    def test_set_speed(self):
        resp = self.sim.process_command("C,0,2")
        self.assertEqual(resp, "OKS,0,0")
        self.assertEqual(self.sim.stepper_speeds[0], 2)


@unittest.skip("V3 步进协议待 Task 7 实现")
class TestBatchAndQuery(unittest.TestCase):
    """批量命令 D/E/F + 查询 Q"""

    def setUp(self):
        self.sim = ArduinoStepperProtocol()

    def test_query_all(self):
        resp = self.sim.process_command("E")
        self.assertEqual(resp, "ALL,0:90,1:90,S0:0,S1:0")

    def test_batch_home(self):
        self.sim.servo_angles = {0: 45, 1: 135}
        self.sim.stepper_angles = {0: 180, 1: 270}
        resp = self.sim.process_command("D,0")
        self.assertEqual(resp, "ALL,0:0,1:0")
        self.assertEqual(self.sim.servo_angles, {0: 0, 1: 0})
        self.assertEqual(self.sim.stepper_angles, {0: 0, 1: 0})

    def test_batch_to_angle(self):
        self.sim.stepper_angles = {0: 90, 1: 180}
        resp = self.sim.process_command("D,90")
        self.assertEqual(self.sim.servo_angles, {0: 90, 1: 90})
        self.assertEqual(self.sim.stepper_angles, {0: 0, 1: 0})

    def test_stop_all(self):
        self.sim.stepper_running = {0: True, 1: True}
        resp = self.sim.process_command("F")
        self.assertFalse(self.sim.stepper_running[0])
        self.assertFalse(self.sim.stepper_running[1])

    def test_query_servo_only(self):
        resp = self.sim.process_command("Q")
        self.assertEqual(resp, "ALL,0:90,1:90")


@unittest.skip("V3 步进协议待 Task 7 实现")
class TestStepperErrors(unittest.TestCase):
    """步进错误处理"""

    def setUp(self):
        self.sim = ArduinoStepperProtocol()

    def test_id_out_of_range(self):
        resp = self.sim.process_command("T,2,90,5")
        self.assertEqual(resp, "ERR,03")

    def test_negative_id(self):
        resp = self.sim.process_command("T,-1,90,5")
        self.assertEqual(resp, "ERR,03")

    def test_missing_params(self):
        resp = self.sim.process_command("T,0")
        self.assertEqual(resp, "ERR,02")
        resp = self.sim.process_command("U,0,30")
        self.assertEqual(resp, "ERR,02")

    def test_unknown_action(self):
        resp = self.sim.process_command("Y,0,90,5")
        self.assertEqual(resp, "ERR,04")

    def test_empty(self):
        resp = self.sim.process_command("")
        self.assertEqual(resp, "ERR,01")


@unittest.skip("V3 步进协议待 Task 7 实现")
class TestServoStillWorks(unittest.TestCase):
    """舵机命令不受影响"""

    def setUp(self):
        self.sim = ArduinoStepperProtocol()

    def test_servo_absolute(self):
        resp = self.sim.process_command("A,0,45")
        self.assertEqual(resp, "OK,0,45")

    def test_servo_relative(self):
        resp = self.sim.process_command("R,1,30")
        self.assertEqual(resp, "OK,1,120")

    def test_servo_home(self):
        resp = self.sim.process_command("H,0,0")
        self.assertEqual(resp, "OK,0,90")

    def test_servo_query(self):
        resp = self.sim.process_command("S,0,0")
        self.assertEqual(resp, "OK,0,90")


if __name__ == "__main__":
    unittest.main()
