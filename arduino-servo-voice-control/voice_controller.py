#!/usr/bin/env python3
"""
Text-first stepper motor controller.

Design goals:
- No Whisper / microphone path.
- No Arduino button press path.
- Read commands from stdin (interactive) or --file (batch).
- Stable "Step N" mapping across restarts via persisted board-slot binding.
- English command grammar (case-insensitive):
  Step 1 rotate clockwise 20 degrees quickly
  step two move backward 100 steps slowly
  step 3 stop
"""

import argparse
import json
import os
import re
import signal
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Optional

import serial
import serial.tools.list_ports

try:
    from src.pinyin_utils import StepperCommandMatcher
except Exception:
    StepperCommandMatcher = None


class StepperVoiceController:
    BAUDRATE = 115200
    BOARD_STEPPER_COUNT = 2
    MAX_BOARD_COUNT = 3
    BOARD_COUNT = MAX_BOARD_COUNT
    MAX_STEPPERS = MAX_BOARD_COUNT * BOARD_STEPPER_COUNT
    STEPPER_COUNT = MAX_STEPPERS

    SERIAL_READ_SLICE = 0.2
    SERIAL_RESPONSE_MARGIN = 4.0
    SERIAL_RESPONSE_MIN_TIMEOUT = 2.0
    STEPS_PER_REV = 4096

    PORT_INCLUDE_KEYWORDS = (
        "arduino",
        "usbmodem",
        "usbserial",
        "wchusbserial",
        "ch340",
        "wch",
        "cp210",
        "ftdi",
        "usb serial",
        "usb-serial",
        "slab_usbtouart",
        "acm",
    )
    PORT_EXCLUDE_KEYWORDS = (
        "boot",
        "bluetooth",
        "incoming-port",
        "incoming port",
        "debug-console",
        "debug console",
    )

    SLOW_SPEED = 3
    NORMAL_SPEED = 8
    FAST_SPEED = 16
    DEFAULT_SPEED = NORMAL_SPEED

    SPEED_WORDS = {
        "quickly": FAST_SPEED,
        "slowly": SLOW_SPEED,
        "slow": SLOW_SPEED,
        "slower": SLOW_SPEED,
        "normal": NORMAL_SPEED,
        "fast": FAST_SPEED,
        "faster": FAST_SPEED,
    }

    NUMBER_WORDS = {
        "one": 1,
        "two": 2,
        "three": 3,
        "four": 4,
        "five": 5,
        "six": 6,
    }

    VALUE_NUMBER_WORDS = {
        "zero": 0,
        "one": 1,
        "two": 2,
        "three": 3,
        "four": 4,
        "five": 5,
        "six": 6,
        "seven": 7,
        "eight": 8,
        "nine": 9,
        "ten": 10,
        "eleven": 11,
        "twelve": 12,
        "thirteen": 13,
        "fourteen": 14,
        "fifteen": 15,
        "sixteen": 16,
        "seventeen": 17,
        "eighteen": 18,
        "nineteen": 19,
        "twenty": 20,
        "thirty": 30,
        "forty": 40,
        "fifty": 50,
        "sixty": 60,
        "seventy": 70,
        "eighty": 80,
        "ninety": 90,
    }

    FORWARD_DIRECTION_PATTERN = re.compile(
        r"\b(?:forward|forwards|clockwise|cw)\b",
        flags=re.IGNORECASE,
    )
    REVERSE_DIRECTION_PATTERN = re.compile(
        r"\b(?:back|backward|backwards|counter\s*-?\s*clockwise|counterclockwise|ccw)\b",
        flags=re.IGNORECASE,
    )
    CONTINUOUS_MOVE_PATTERN = re.compile(
        r"\b(?:continuous|continuously|continues)\b",
        flags=re.IGNORECASE,
    )
    PARSE_FAILURE_MESSAGE = "Unable to understand your command. Please try again."
    PARSE_FAILURE_MESSAGE_ZH = "无法理解你的指令，请重试。"

    STEPPER_NAMES = {
        0: "张飞",
        1: "赵云",
        2: "前张飞",
        3: "前赵云",
        4: "右张飞",
        5: "右赵云",
    }

    STEPPER_ALIASES = {
        0: ["粗调"],
        1: ["细调", "照云"],
        2: ["前粗调", "前一号"],
        3: ["前细调", "前二号", "前照云"],
        4: ["右粗调", "右一号"],
        5: ["右细调", "右二号", "右照云"],
    }

    def __init__(
        self,
        test_mode: bool = False,
        status_json: bool = False,
        no_feedback: bool = False,
        one_shot: bool = False,
        file_path: Optional[str] = None,
        board_count: Optional[int] = None,
    ):
        self.test_mode = test_mode
        self.file_path = file_path
        self.status_json = status_json
        self.no_feedback = no_feedback
        self.one_shot = one_shot
        self.requested_board_count = self._resolve_board_count(board_count)

        self.running = True
        self.serial_conns: dict[int, serial.Serial] = {}
        self.port_to_slot: dict[str, int] = {}
        self.connected_slots: set[int] = set()

        # Runtime state by logical step id (0-based)
        self.stepper_count = self.requested_board_count * self.BOARD_STEPPER_COUNT
        self.stepper_angles = {i: 0 for i in range(self.MAX_STEPPERS)}
        self.stepper_speeds = {i: self.DEFAULT_SPEED for i in range(self.MAX_STEPPERS)}
        self.stepper_running = {i: False for i in range(self.MAX_STEPPERS)}
        self.chinese_matcher = self._build_chinese_matcher()

        self.mapping_file = Path("config") / "stepper_mapping.json"
        self.mapping_data = self._load_mapping_file()

        self.log_file: Optional[Path] = None
        self.command_seq = 0
        self.session_start_time = time.time()
        self._init_logging()

        signal.signal(signal.SIGINT, self._signal_handler)
        signal.signal(signal.SIGTERM, self._signal_handler)

    def _resolve_board_count(self, board_count: Optional[int]) -> int:
        if board_count is not None:
            return max(1, min(board_count, self.MAX_BOARD_COUNT))
        env_board_count = os.getenv("ARDUINO_BOARD_COUNT")
        if env_board_count:
            try:
                return max(1, min(int(env_board_count), self.MAX_BOARD_COUNT))
            except ValueError:
                pass
        return self.MAX_BOARD_COUNT

    def _signal_handler(self, signum, frame):
        del signum, frame
        self.running = False

    def _build_chinese_matcher(self) -> Optional[StepperCommandMatcher]:
        if StepperCommandMatcher is None:
            return None
        try:
            return StepperCommandMatcher(dict(self.STEPPER_NAMES), dict(self.STEPPER_ALIASES))
        except Exception:
            return None

    # ---- mapping persistence ----

    def _default_mapping_data(self) -> dict:
        return {
            "version": 1,
            "slots": {str(i): None for i in range(self.MAX_BOARD_COUNT)},
            "port_assignments": {},
            "updated_at": datetime.now().isoformat(),
        }

    def _load_mapping_file(self) -> dict:
        self.mapping_file.parent.mkdir(exist_ok=True)
        if not self.mapping_file.exists():
            data = self._default_mapping_data()
            self._save_mapping_file(data)
            return data
        try:
            data = json.loads(self.mapping_file.read_text(encoding="utf-8"))
            if "slots" not in data or "port_assignments" not in data:
                raise ValueError("invalid mapping file structure")
            return data
        except Exception:
            data = self._default_mapping_data()
            self._save_mapping_file(data)
            return data

    def _save_mapping_file(self, data: dict):
        data["updated_at"] = datetime.now().isoformat()
        self.mapping_file.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    def _make_port_fingerprint(self, port) -> str:
        vid = getattr(port, "vid", None)
        pid = getattr(port, "pid", None)
        serial_number = getattr(port, "serial_number", None)
        location = getattr(port, "location", None)
        if serial_number:
            return f"sn:{serial_number}"
        if vid is not None and pid is not None and location:
            return f"vidpidloc:{vid:04x}:{pid:04x}:{location}"
        if vid is not None and pid is not None:
            return f"vidpiddev:{vid:04x}:{pid:04x}:{getattr(port, 'device', '')}"
        return f"dev:{getattr(port, 'device', '')}"

    def _assign_slot_for_port(self, device: str, fingerprint: str) -> int:
        slots = self.mapping_data["slots"]
        assignments = self.mapping_data["port_assignments"]

        known = assignments.get(fingerprint)
        if known is not None:
            slot = int(known)
            slots[str(slot)] = {
                "fingerprint": fingerprint,
                "last_device": device,
            }
            return slot

        used_slots = {int(v) for v in assignments.values() if isinstance(v, int) or str(v).isdigit()}
        for slot in range(self.MAX_BOARD_COUNT):
            if slot not in used_slots:
                assignments[fingerprint] = slot
                slots[str(slot)] = {
                    "fingerprint": fingerprint,
                    "last_device": device,
                }
                return slot

        # No free slot: keep deterministic but explicit.
        slot = 0
        assignments[fingerprint] = slot
        slots[str(slot)] = {
            "fingerprint": fingerprint,
            "last_device": device,
        }
        print("⚠️ 映射槽位已满，已复用 slot 0，请检查 config/stepper_mapping.json")
        return slot

    # ---- logging ----

    def _init_logging(self):
        logs_dir = Path("logs")
        logs_dir.mkdir(exist_ok=True)
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        self.log_file = logs_dir / f"voice_controller_{ts}.jsonl"
        print(f"📝 日志文件: {self.log_file}")

    def _new_log_entry(self, raw_command: str) -> dict:
        self.command_seq += 1
        return {
            "timestamp": datetime.now().isoformat(),
            "seq": self.command_seq,
            "raw_command": raw_command,
            "parser_type": "regex",
            "parse_start_time": None,
            "parse_end_time": None,
            "parse_duration_ms": None,
            "parsed_command": None,
            "parsed_desc": None,
            "device_id": None,
            "device_type": None,
            "parse_success": False,
            "parse_error": None,
            "arduino_sent": None,
            "arduino_response": None,
            "arduino_success": None,
            "arduino_error": None,
            "tts_messages": [],
        }

    def _write_log(self, entry: dict):
        try:
            with self.log_file.open("a", encoding="utf-8") as f:
                f.write(json.dumps(entry, ensure_ascii=False) + "\n")
        except Exception as e:
            print(f"⚠️ 日志写入失败: {e}")

    def _speak(self, text: str):
        print(f"🔊 {text}")
        if sys.platform == "darwin":
            try:
                result = subprocess.run(
                    self._say_command_for_text(text),
                    check=False,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                if result.returncode == 0:
                    return
                subprocess.run(
                    ["say", text],
                    check=False,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                return
            except Exception:
                pass

    def _contains_cjk(self, text: str) -> bool:
        return bool(re.search(r"[\u4e00-\u9fff]", text))

    def _say_command_for_text(self, text: str) -> list[str]:
        command = ["say"]
        if self._contains_cjk(text):
            voice = os.getenv("MACOS_TTS_VOICE_ZH", "Tingting").strip()
        else:
            voice = os.getenv("MACOS_TTS_VOICE_EN", "").strip()

        if voice:
            command.extend(["-v", voice])

        command.append(text)
        return command

    def _speak_and_log(self, entry: dict, text: str):
        entry["tts_messages"].append(text)
        if not self.no_feedback:
            self._speak(text)

    # ---- serial ----

    def _port_metadata(self, port) -> str:
        parts = [
            getattr(port, "device", ""),
            getattr(port, "description", ""),
            getattr(port, "manufacturer", ""),
            getattr(port, "product", ""),
            getattr(port, "interface", ""),
            getattr(port, "hwid", ""),
        ]
        return " ".join(str(x).lower() for x in parts if x)

    def _score_arduino_port(self, port) -> int:
        text = self._port_metadata(port)
        if any(k in text for k in self.PORT_EXCLUDE_KEYWORDS):
            return -1
        score = 0
        if "arduino" in text:
            score += 5
        if any(k in text for k in ("usbmodem", "usbserial", "wchusbserial", "acm")):
            score += 4
        if any(k in text for k in ("ch340", "wch", "cp210", "ftdi", "usb serial", "usb-serial", "slab_usbtouart")):
            score += 3
        if getattr(port, "vid", None) is not None or getattr(port, "pid", None) is not None:
            score += 1
        return score if score > 0 else -1

    def _find_candidate_ports(self) -> list:
        env_ports = os.getenv("ARDUINO_PORTS")
        if env_ports:
            device_set = {x.strip() for x in env_ports.split(",") if x.strip()}
            out = []
            for p in serial.tools.list_ports.comports():
                if p.device in device_set:
                    out.append(p)
            return out

        ranked = []
        for port in serial.tools.list_ports.comports():
            score = self._score_arduino_port(port)
            if score >= 0:
                ranked.append((score, port))
        ranked.sort(key=lambda x: (-x[0], x[1].device))
        return [x[1] for x in ranked]

    def _probe_serial_connection(self, port_device: str) -> tuple[Optional[serial.Serial], Optional[str]]:
        try:
            conn = serial.Serial(port=port_device, baudrate=self.BAUDRATE, timeout=2, write_timeout=2)
        except Exception as exc:
            return None, f"{port_device}: {exc}"

        try:
            time.sleep(2.5)
            startup = conn.readline().decode(errors="ignore").strip()
            if startup == "READY":
                return conn, None
            conn.write(b"E\n")
            resp = self._read_command_response(conn, -1, self.SERIAL_RESPONSE_MIN_TIMEOUT + 1.0)
            if resp.startswith("ALL,"):
                return conn, None
            conn.close()
            return None, f"{port_device}: 握手失败 ({startup or resp or '无响应'})"
        except Exception as exc:
            try:
                conn.close()
            except Exception:
                pass
            return None, f"{port_device}: {exc}"

    def _apply_board_ok_response(self, resp: str, board_slot: int) -> Optional[tuple[int, int]]:
        parts = resp.split(",")
        if len(parts) < 3 or not parts[1].isdigit() or not parts[2].lstrip("-").isdigit():
            return None
        local_id = int(parts[1])
        angle = int(parts[2])
        global_id = self._global_device_id(board_slot, local_id)
        if 0 <= global_id < self.MAX_STEPPERS:
            self.stepper_angles[global_id] = angle
        return local_id, angle

    def _drain_pending_responses(self, conn: serial.Serial, board_slot: int):
        old_timeout = conn.timeout
        conn.timeout = 0.05
        try:
            while True:
                resp = conn.readline().decode(errors="ignore").strip()
                if not resp:
                    break
                if resp.startswith("ALL,"):
                    self._parse_all_response(resp, board_slot)
                elif resp.startswith(("OKS,", "OK,")):
                    self._apply_board_ok_response(resp, board_slot)
        finally:
            conn.timeout = old_timeout

    def _read_command_response(
        self,
        conn: serial.Serial,
        board_slot: int,
        timeout_seconds: float,
        expected_local_id: Optional[int] = None,
    ) -> str:
        deadline = time.time() + timeout_seconds
        old_timeout = conn.timeout
        conn.timeout = min(self.SERIAL_READ_SLICE, timeout_seconds)
        try:
            while time.time() < deadline:
                resp = conn.readline().decode(errors="ignore").strip()
                if not resp:
                    continue
                if resp.startswith("ALL,"):
                    return resp
                if resp.startswith("ERR,"):
                    return resp
                if resp.startswith(("OKS,", "OK,")):
                    ok_result = self._apply_board_ok_response(resp, board_slot)
                    if expected_local_id is None:
                        return resp
                    if ok_result is not None and ok_result[0] == expected_local_id:
                        return resp
                    continue
                if resp.startswith(("OKS,", "OK,", "ERR,", "ALL,")):
                    return resp
                print(f"   [Arduino slot {board_slot}] {resp}")
        finally:
            conn.timeout = old_timeout
        return ""

    def _connect_serial(self) -> bool:
        if self.test_mode:
            print("🧪 测试模式")
            self.connected_slots = set(range(self.requested_board_count))
            return True

        ports = self._find_candidate_ports()
        if not ports:
            print("❌ 未检测到 Arduino")
            return False

        errors = []
        self.serial_conns = {}
        self.port_to_slot = {}
        self.connected_slots = set()

        for port in ports:
            fp = self._make_port_fingerprint(port)
            slot = self._assign_slot_for_port(port.device, fp)
            if slot >= self.requested_board_count:
                continue
            if slot in self.serial_conns:
                continue

            conn, err = self._probe_serial_connection(port.device)
            if conn is None:
                errors.append(err or f"{port.device}: unknown")
                continue

            self.serial_conns[slot] = conn
            self.port_to_slot[port.device] = slot
            self.connected_slots.add(slot)
            print(f"✅ 已连接: {port.device} -> slot {slot} (Step {slot * 2 + 1}/Step {slot * 2 + 2})")

        self._save_mapping_file(self.mapping_data)

        if not self.serial_conns:
            for e in errors:
                print(f"❌ {e}")
            return False

        for e in errors:
            print(f"⚠️ 已跳过串口: {e}")

        self.stepper_count = self._available_device_count()
        self._sync_arduino_state()
        return True

    def _sync_arduino_state(self):
        if self.test_mode:
            return
        for slot, conn in self.serial_conns.items():
            try:
                conn.write(b"E\n")
                resp = self._read_command_response(conn, slot, self.SERIAL_RESPONSE_MIN_TIMEOUT + 1.0)
                if resp.startswith("ALL,"):
                    self._parse_all_response(resp, slot)
            except Exception as e:
                print(f"⚠️ 状态同步失败 slot {slot}: {e}")

    def _board_index_for_device(self, device_id: int) -> int:
        return device_id // self.BOARD_STEPPER_COUNT

    def _local_device_id(self, device_id: int) -> int:
        return device_id % self.BOARD_STEPPER_COUNT

    def _global_device_id(self, board_slot: int, local_device_id: int) -> int:
        return board_slot * self.BOARD_STEPPER_COUNT + local_device_id

    def _available_device_ids(self) -> list[int]:
        if self.test_mode:
            return list(range(self.stepper_count))
        if not self.connected_slots:
            return []
        device_ids = []
        for slot in sorted(self.connected_slots):
            for local_id in range(self.BOARD_STEPPER_COUNT):
                device_ids.append(self._global_device_id(slot, local_id))
        return device_ids

    def _is_device_available(self, device_id: int) -> bool:
        if device_id < 0 or device_id >= self.MAX_STEPPERS:
            return False
        if self.test_mode:
            return device_id < self.stepper_count
        return self._board_index_for_device(device_id) in self.connected_slots

    def _available_device_count(self) -> int:
        return len(self._available_device_ids())

    def _rewrite_command_for_board(self, cmd: str, device_id: int) -> str:
        parts = cmd.split(",")
        if len(parts) >= 2:
            parts[1] = str(self._local_device_id(device_id))
        return ",".join(parts)

    def _estimate_serial_timeout(self, cmd: str, device_id: int) -> float:
        parts = cmd.split(",")
        action = parts[0] if parts else ""
        speed = int(parts[3]) if len(parts) >= 4 and parts[3].isdigit() else self.DEFAULT_SPEED
        speed = max(1, min(16, speed))

        if action not in {"T", "U", "V", "W", "Y"}:
            return self.SERIAL_RESPONSE_MIN_TIMEOUT

        delay_ms = 20 + (speed - 1) * (2 - 20) / 15.0
        if action == "Y" and len(parts) >= 3 and parts[2].isdigit():
            steps = abs(int(parts[2]))
            move_seconds = steps * delay_ms / 1000.0
            return max(self.SERIAL_RESPONSE_MIN_TIMEOUT, move_seconds + self.SERIAL_RESPONSE_MARGIN)

        current_angle = self.stepper_angles.get(device_id, 0)
        if action == "T" and len(parts) >= 3 and parts[2].lstrip("-").isdigit():
            target_angle = int(parts[2]) % 360
            diff = target_angle - current_angle
            if diff > 180:
                diff -= 360
            if diff < -180:
                diff += 360
            angle_delta = abs(diff)
        elif action == "W":
            angle_delta = min(abs(current_angle), abs(360 - current_angle))
        else:
            angle_delta = abs(int(parts[2])) if len(parts) >= 3 and parts[2].lstrip("-").isdigit() else 0

        steps = angle_delta * self.STEPS_PER_REV / 360.0
        move_seconds = steps * delay_ms / 1000.0
        return max(self.SERIAL_RESPONSE_MIN_TIMEOUT, move_seconds + self.SERIAL_RESPONSE_MARGIN)

    def _parse_all_response(self, resp: str, board_slot: int):
        data = resp[4:]
        for pair in data.split(","):
            if ":" not in pair:
                continue
            key, angle = pair.split(":", 1)
            idx_text = key[1:] if key.startswith("S") else key
            if idx_text.isdigit() and angle.lstrip("-").isdigit():
                local_id = int(idx_text)
                global_id = self._global_device_id(board_slot, local_id)
                if 0 <= global_id < self.MAX_STEPPERS:
                    self.stepper_angles[global_id] = int(angle)

    def _parse_response(self, resp: str, device_id: int = 0, board_slot: Optional[int] = None) -> Optional[int]:
        if resp.startswith("ALL,"):
            self._parse_all_response(resp, board_slot if board_slot is not None else self._board_index_for_device(device_id))
            return self.stepper_angles.get(device_id, 0)

        if resp.startswith("OKS,"):
            parts = resp.split(",")
            if len(parts) >= 3 and parts[2].lstrip("-").isdigit():
                return int(parts[2])
            return self.stepper_angles.get(device_id, 0)

        if resp.startswith("OK,"):
            parts = resp.split(",")
            if len(parts) >= 3 and parts[2].lstrip("-").isdigit():
                return int(parts[2])
            return self.stepper_angles.get(device_id, 0)

        if resp.startswith("ERR,") or resp == "":
            return None

        return None

    def _angle_distance(self, actual: int, expected: int) -> int:
        diff = (actual - expected + 540) % 360 - 180
        return abs(diff)

    def _expected_angle_after_command(self, cmd: str, device_id: int, starting_angle: int) -> Optional[int]:
        parts = cmd.split(",")
        action = parts[0] if parts else ""
        value = int(parts[2]) if len(parts) >= 3 and parts[2].lstrip("-").isdigit() else 0

        if action == "T":
            return value % 360
        if action == "U":
            return (starting_angle + value) % 360
        if action == "V":
            return (starting_angle - value) % 360
        if action == "W":
            return 0
        if action == "Y":
            return (starting_angle + (value * 360 // self.STEPS_PER_REV)) % 360
        return None

    def _resync_device_angle(self, conn: serial.Serial, board_slot: int, device_id: int) -> Optional[int]:
        try:
            conn.write(b"E\n")
            resp = self._read_command_response(conn, board_slot, self.SERIAL_RESPONSE_MIN_TIMEOUT + 1.0)
            if not resp.startswith("ALL,"):
                return None
            self._parse_all_response(resp, board_slot)
            return self.stepper_angles.get(device_id)
        except Exception:
            return None

    def _validate_motion_result(
        self,
        conn: serial.Serial,
        board_slot: int,
        cmd: str,
        device_id: int,
        starting_angle: int,
        returned_angle: Optional[int],
    ) -> Optional[int]:
        if returned_angle is None:
            return None

        expected_angle = self._expected_angle_after_command(cmd, device_id, starting_angle)
        if expected_angle is None:
            return returned_angle

        if self._angle_distance(returned_angle, expected_angle) <= 5:
            return returned_angle

        synced_angle = self._resync_device_angle(conn, board_slot, device_id)
        if synced_angle is not None and self._angle_distance(synced_angle, expected_angle) <= 5:
            return synced_angle

        print(
            f"⚠️ 设备 {device_id} 回包角度异常: 预期约 {expected_angle}°, "
            f"收到 {returned_angle}°, 同步后 {synced_angle if synced_angle is not None else '无响应'}"
        )
        return None

    def _send_command(self, cmd: str, device_id: int = 0) -> Optional[int]:
        if not self._is_device_available(device_id):
            print(f"⚠️ 设备 {device_id} 当前不可用，可用步进: {self._available_device_ids()}")
            return None

        parts = cmd.split(",")
        action = parts[0]

        if self.test_mode:
            value = int(parts[2]) if len(parts) >= 3 and parts[2].lstrip("-").isdigit() else 0
            speed = int(parts[3]) if len(parts) >= 4 and parts[3].lstrip("-").isdigit() else self.DEFAULT_SPEED
            speed = max(1, min(16, speed))

            if action == "T":
                self.stepper_angles[device_id] = value % 360
            elif action == "U":
                self.stepper_angles[device_id] = (self.stepper_angles[device_id] + value) % 360
            elif action == "V":
                self.stepper_angles[device_id] = (self.stepper_angles[device_id] - value) % 360
            elif action == "W":
                self.stepper_angles[device_id] = 0
            elif action == "X":
                if value in (1, 2):
                    self.stepper_running[device_id] = True
                elif value == 0:
                    self.stepper_running[device_id] = False
                self.stepper_speeds[device_id] = speed
            elif action == "Y":
                self.stepper_angles[device_id] = (self.stepper_angles[device_id] + value * 360 // self.STEPS_PER_REV) % 360
                self.stepper_speeds[device_id] = speed
            elif action == "C":
                self.stepper_speeds[device_id] = value
            elif action == "Z":
                self.stepper_running[device_id] = False

            return self.stepper_angles[device_id]

        board_slot = self._board_index_for_device(device_id)
        conn = self.serial_conns.get(board_slot)
        if not conn or not conn.is_open:
            if not self._connect_serial():
                return None
            conn = self.serial_conns.get(board_slot)
            if not conn or not conn.is_open:
                return None

        try:
            starting_angle = self.stepper_angles.get(device_id, 0)
            self._drain_pending_responses(conn, board_slot)
            board_cmd = self._rewrite_command_for_board(cmd, device_id)
            conn.write((board_cmd + "\n").encode())
            resp = self._read_command_response(
                conn,
                board_slot,
                self._estimate_serial_timeout(cmd, device_id),
                expected_local_id=self._local_device_id(device_id),
            )
            returned_angle = self._parse_response(resp, device_id, board_slot)
            return self._validate_motion_result(conn, board_slot, cmd, device_id, starting_angle, returned_angle)
        except Exception as e:
            print(f"❌ 通信失败: {e}")
            self.serial_conns.pop(board_slot, None)
            return None

    def _send_batch_command(self, cmd: str) -> Optional[dict]:
        action = cmd.split(",")[0]

        if self.test_mode:
            if action == "D":
                value = int(cmd.split(",")[1]) if "," in cmd else 0
                for i in self._available_device_ids():
                    self.stepper_angles[i] = value % 360
                    self.stepper_running[i] = False
            elif action == "E":
                pass
            elif action == "F":
                for i in self._available_device_ids():
                    self.stepper_running[i] = False
            return {str(i): self.stepper_angles[i] for i in self._available_device_ids()}

        if not self.serial_conns and not self._connect_serial():
            return None

        try:
            for slot, conn in self.serial_conns.items():
                if not conn.is_open:
                    continue
                conn.write((cmd + "\n").encode())
                timeout = self.SERIAL_RESPONSE_MIN_TIMEOUT + (6.0 if action == "D" else 1.0)
                resp = self._read_command_response(conn, slot, timeout)
                if resp.startswith("ALL,"):
                    self._parse_all_response(resp, slot)
                if action == "F":
                    for local_id in range(self.BOARD_STEPPER_COUNT):
                        self.stepper_running[self._global_device_id(slot, local_id)] = False
            if action == "D":
                for i in self._available_device_ids():
                    self.stepper_running[i] = False
            return {str(i): self.stepper_angles[i] for i in self._available_device_ids()}
        except Exception as e:
            print(f"❌ 批量命令失败: {e}")
            return None

    # ---- command parser ----

    def _normalize_text(self, text: str) -> str:
        t = text.strip().lower()
        t = t.replace(",", "")
        t = re.sub(r"[.:;!?]+", " ", t)
        t = re.sub(r"\s+", " ", t)
        return t.strip()

    def _parse_stepper_id(self, text: str) -> Optional[int]:
        m = re.search(
            r"\bstep(?:per)?\s*([0-9]+|one|two|three|four|five|six)\b",
            text,
            flags=re.IGNORECASE,
        )
        if not m:
            return None
        token = m.group(1).lower()
        if token.isdigit():
            num = int(token)
        else:
            num = self.NUMBER_WORDS.get(token)
        if not num or num < 1 or num > self.MAX_STEPPERS:
            return None
        return num - 1

    def _strip_stepper_prefix(self, text: str) -> str:
        return re.sub(
            r"^\s*step(?:per)?\s*(?:[0-9]+|one|two|three|four|five|six)\s*:?\s*",
            "",
            text,
            flags=re.IGNORECASE,
        )

    def _parse_speed(self, text: str) -> int:
        for word, speed in self.SPEED_WORDS.items():
            if re.search(rf"\b{word}\b", text):
                return speed
        return self.DEFAULT_SPEED

    def _extract_speed_word(self, text: str) -> Optional[int]:
        for word, speed in self.SPEED_WORDS.items():
            if re.fullmatch(rf"(?:(?:set\s+to|move|go)\s+)?{word}", text):
                return speed
        return None

    def _extract_int(self, text: str) -> Optional[int]:
        m = re.search(r"\b([0-9]+)\b", text)
        if not m:
            return None
        return int(m.group(1))

    def _parse_spoken_number(self, text: str) -> Optional[int]:
        tokens = [t for t in re.split(r"[\s-]+", text.strip().lower()) if t]
        if not tokens:
            return None

        total = 0
        current = 0
        matched = False

        for token in tokens:
            if token == "and":
                continue
            if token == "hundred":
                current = max(1, current) * 100
                matched = True
                continue
            if token == "thousand":
                total += max(1, current) * 1000
                current = 0
                matched = True
                continue

            value = self.VALUE_NUMBER_WORDS.get(token)
            if value is None:
                return None
            current += value
            matched = True

        if not matched:
            return None
        return total + current

    def _extract_quantity_before_unit(self, text: str, unit_tokens: set[str]) -> Optional[int]:
        tokens = re.findall(r"[a-z]+|[0-9]+", text.lower())
        if not tokens:
            return None

        number_word_tokens = set(self.VALUE_NUMBER_WORDS) | {"and", "hundred", "thousand"}
        for idx, token in enumerate(tokens):
            if token not in unit_tokens:
                continue

            if idx > 0 and tokens[idx - 1].isdigit():
                return int(tokens[idx - 1])

            parts = []
            j = idx - 1
            while j >= 0 and tokens[j] in number_word_tokens:
                parts.append(tokens[j])
                j -= 1

            if parts:
                parts.reverse()
                value = self._parse_spoken_number(" ".join(parts))
                if value is not None:
                    return value

        return None

    def _parse_direction(self, text: str, default: str = "forward") -> str:
        if self.REVERSE_DIRECTION_PATTERN.search(text):
            return "backward"
        if self.FORWARD_DIRECTION_PATTERN.search(text):
            return "forward"
        return default

    def _parse_chinese_command(self, text: str) -> Optional[tuple]:
        if self.chinese_matcher is None:
            return None
        if not re.search(r"[\u4e00-\u9fff]", text):
            return None
        if re.search(r"舵机|servo", text, flags=re.IGNORECASE):
            return None
        return self.chinese_matcher.match(text)

    def _parse_command(self, text: str) -> Optional[tuple]:
        """Return (cmd, desc, device_id, device_type, speed)."""
        raw = text.strip()
        normalized = self._normalize_text(raw)

        if not normalized:
            return None

        # Batch commands (keep compatibility)
        if normalized in {"all home", "home all", "all reset", "reset all"}:
            return ("D,0", "all steps homed", -1, "batch", None)
        if normalized in {"all center", "all to 90"}:
            return ("D,90", "all steps set to 90 degrees", -1, "batch", None)
        if normalized in {"status", "report status", "all status"}:
            return ("E", "query all status", -1, "batch", None)
        if normalized in {"stop all", "all stop"}:
            return ("F", "stop all steppers", -1, "batch", None)

        device_id = self._parse_stepper_id(normalized)
        if device_id is None:
            return self._parse_chinese_command(raw)

        body = self._strip_stepper_prefix(normalized)
        speed = self._parse_speed(body)

        speed_word = self._extract_speed_word(body)
        if speed_word is not None:
            return (
                f"C,{device_id},{speed_word}",
                f"Step {device_id + 1} set to speed {speed_word}",
                device_id,
                "stepper",
                None,
            )

        # stop
        if re.search(r"\bstop\b", body):
            return (f"Z,{device_id},0", f"Step {device_id + 1} stopped", device_id, "stepper", None)

        is_rotate = bool(re.search(r"\brotate\b", body))
        is_turn = bool(re.search(r"\bturn\b", body))

        # rotate/turn [clockwise|counterclockwise] [N] degrees
        if is_rotate or is_turn:
            direction = self._parse_direction(body, default="forward")

            degrees = self._extract_quantity_before_unit(body, {"degree", "degrees"})
            if degrees is None and is_rotate:
                return None
            if degrees is not None:
                if direction == "forward":
                    return (
                        f"U,{device_id},{degrees},{speed}",
                        f"Step {device_id + 1} rotate clockwise {degrees} degrees",
                        device_id,
                        "stepper",
                        speed,
                    )
                return (
                    f"V,{device_id},{degrees},{speed}",
                    f"Step {device_id + 1} rotate counterclockwise {degrees} degrees",
                    device_id,
                    "stepper",
                    speed,
                )

        # move/turn [forward|backward|clockwise|counterclockwise] [N steps|N degrees]
        if re.search(r"\b(?:move|turn)\b", body):
            direction = self._parse_direction(body, default="forward")

            degrees = self._extract_quantity_before_unit(body, {"degree", "degrees"})
            if degrees is not None:
                action = "U" if direction == "forward" else "V"
                direction_desc = "forward" if direction == "forward" else "backward"
                return (
                    f"{action},{device_id},{degrees},{speed}",
                    f"Step {device_id + 1} move {direction_desc} {degrees} degrees",
                    device_id,
                    "stepper",
                    speed,
                )

            num = self._extract_quantity_before_unit(body, {"step", "steps"})

            if num is not None:
                signed_steps = num if direction == "forward" else -num
                return (
                    f"Y,{device_id},{signed_steps},{speed}",
                    f"Step {device_id + 1} move {direction} {num} steps",
                    device_id,
                    "stepper",
                    speed,
                )

            if not self.CONTINUOUS_MOVE_PATTERN.search(body):
                return None

            # explicit continuous move
            direction_code = 1 if direction == "forward" else 2
            return (
                f"X,{device_id},{direction_code},{speed}",
                f"Step {device_id + 1} move {direction} continuously",
                device_id,
                "stepper",
                speed,
            )

        return self._parse_chinese_command(raw)

    # ---- execution ----

    def _record_parsed_command(self, entry: dict, cmd: tuple):
        entry["parsed_command"] = cmd[0]
        entry["parsed_desc"] = cmd[1]
        entry["device_id"] = cmd[2]
        entry["device_type"] = cmd[3]

    def _mark_arduino_failure(self, entry: dict, error: str):
        entry["arduino_success"] = False
        entry["arduino_error"] = error
        self._speak_and_log(entry, "execution failed")

    def _update_running_state(self, device_id: int, cmd_str: str):
        action = cmd_str.split(",")[0]
        if action == "X":
            value = int(cmd_str.split(",")[2])
            self.stepper_running[device_id] = value in (1, 2)
        elif action == "Z":
            self.stepper_running[device_id] = False
        elif action == "Y":
            self.stepper_running[device_id] = False

    def _update_speed_state(self, device_id: int, cmd_str: str):
        parts = cmd_str.split(",")
        action = parts[0]

        if action == "C" and len(parts) >= 3 and parts[2].lstrip("-").isdigit():
            self.stepper_speeds[device_id] = max(1, min(16, int(parts[2])))
            return

        if len(parts) >= 4 and parts[3].lstrip("-").isdigit():
            self.stepper_speeds[device_id] = max(1, min(16, int(parts[3])))

    def _update_matcher_state(self, device_id: int, cmd_str: str):
        if self.chinese_matcher is None or device_id < 0:
            return

        parts = cmd_str.split(",")
        action = parts[0]

        if action == "C" and len(parts) >= 3 and parts[2].lstrip("-").isdigit():
            self.chinese_matcher.current_speeds[device_id] = max(1, min(10, int(parts[2])))
            return

        if len(parts) >= 4 and parts[3].lstrip("-").isdigit():
            self.chinese_matcher.current_speeds[device_id] = max(1, min(10, int(parts[3])))

        if action in {"T", "U"}:
            self.chinese_matcher.current_dirs[device_id] = 1
        elif action == "V":
            self.chinese_matcher.current_dirs[device_id] = 2
        elif action == "X" and len(parts) >= 3 and parts[2].isdigit():
            direction = int(parts[2])
            if direction in (1, 2):
                self.chinese_matcher.current_dirs[device_id] = direction
        elif action == "Y" and len(parts) >= 3 and parts[2].lstrip("-").isdigit():
            signed_steps = int(parts[2])
            if signed_steps > 0:
                self.chinese_matcher.current_dirs[device_id] = 1
            elif signed_steps < 0:
                self.chinese_matcher.current_dirs[device_id] = 2

    def _execute_batch_command(self, cmd_str: str, msg: str, entry: dict):
        entry["arduino_sent"] = cmd_str
        result = self._send_batch_command(cmd_str)
        if result is None:
            self._mark_arduino_failure(entry, "batch command failed")
            return

        entry["arduino_success"] = True
        entry["arduino_response"] = json.dumps(result, ensure_ascii=False)
        self._speak_and_log(entry, msg)

    def _execute_stepper_command(self, cmd_str: str, msg: str, device_id: int, entry: dict):
        entry["arduino_sent"] = cmd_str
        new_angle = self._send_command(cmd_str, device_id)
        if new_angle is None:
            self._mark_arduino_failure(entry, "stepper command failed")
            return

        self.stepper_angles[device_id] = new_angle
        self._update_running_state(device_id, cmd_str)
        self._update_speed_state(device_id, cmd_str)
        self._update_matcher_state(device_id, cmd_str)
        entry["arduino_success"] = True
        entry["arduino_response"] = f"OKS,{device_id},{new_angle}"
        self._speak_and_log(entry, msg)

    def _execute_parsed_command(self, cmd: tuple, entry: dict):
        cmd_str, msg, device_id, device_type, _speed = cmd
        self._record_parsed_command(entry, cmd)

        if device_type == "batch":
            self._execute_batch_command(cmd_str, msg, entry)
        elif device_type == "stepper":
            self._execute_stepper_command(cmd_str, msg, device_id, entry)

        if self.status_json:
            self._print_status_json()

    def _process_input(self, text: str):
        entry = self._new_log_entry(text)
        received_message = f"收到指令：{text}" if self._contains_cjk(text) else f"received command: {text}"
        self._speak_and_log(entry, received_message)

        entry["parse_start_time"] = time.time()
        cmd = self._parse_command(text)
        entry["parse_end_time"] = time.time()
        entry["parse_duration_ms"] = round((entry["parse_end_time"] - entry["parse_start_time"]) * 1000, 2)

        if not cmd:
            entry["parse_success"] = False
            entry["parse_error"] = "unable to parse command"
            failure_message = self.PARSE_FAILURE_MESSAGE_ZH if self._contains_cjk(text) else self.PARSE_FAILURE_MESSAGE
            self._speak_and_log(entry, failure_message)
            print(failure_message, flush=True)
            self._write_log(entry)
            return

        entry["parse_success"] = True
        self._execute_parsed_command(cmd, entry)
        self._write_log(entry)

    def _print_status_json(self):
        device_ids = self._available_device_ids()
        status = {
            "stepper_angles": {str(i): self.stepper_angles[i] for i in device_ids},
            "stepper_running": {str(i): self.stepper_running[i] for i in device_ids},
            "stepper_speeds": {str(i): self.stepper_speeds[i] for i in device_ids},
        }
        print(f"[E2E_STATUS] {json.dumps(status, ensure_ascii=False)}", flush=True)

    # ---- run modes ----

    def _init_connection(self, mode_name: str):
        print("=" * 56)
        print(f"  Stepper Controller - {mode_name}")
        print("=" * 56)
        if not self.test_mode and not self._connect_serial():
            print("❌ 无法连接 Arduino，退出")
            sys.exit(1)

    def run_stdin(self):
        self._init_connection("stdin interactive mode")
        print("\n⌨️ Enter commands. Ctrl+C to exit.\n", flush=True)

        while self.running:
            print("CMD> ", end="", flush=True)
            line = sys.stdin.readline()
            if not line:
                break
            text = line.strip()
            if not text:
                continue
            self._process_input(text)
            if self.one_shot:
                break

        self.cleanup()

    def run_file(self):
        self._init_connection("file batch mode")
        print(f"\n📄 reading command file: {self.file_path}\n", flush=True)

        try:
            lines = Path(self.file_path).read_text(encoding="utf-8").splitlines()
        except Exception as e:
            print(f"❌ 无法读取文件: {e}")
            sys.exit(1)

        commands = []
        for i, line in enumerate(lines, 1):
            t = line.strip()
            if not t or t.startswith("#"):
                continue
            commands.append((i, t))

        print(f"📋 total commands: {len(commands)}")

        for idx, text in commands:
            if not self.running:
                break
            print(f"\n--- [{idx}] {text}")
            self._process_input(text)
            time.sleep(0.05)

        self._generate_report()
        self.cleanup()

    def _generate_report(self):
        if not self.log_file or not self.log_file.exists():
            return

        entries = []
        try:
            with self.log_file.open("r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if line:
                        entries.append(json.loads(line))
        except Exception as e:
            print(f"⚠️ 读取日志失败: {e}")
            return

        if not entries:
            return

        total = len(entries)
        parse_failed = sum(1 for e in entries if not e.get("parse_success"))
        parse_ok_rate = 1.0 - parse_failed / total

        sent = [e for e in entries if e.get("arduino_sent")]
        arduino_ok = sum(1 for e in sent if e.get("arduino_success"))
        arduino_ok_rate = (arduino_ok / len(sent)) if sent else 0.0

        total_time = time.time() - self.session_start_time

        print("\n📈 report")
        print("-" * 40)
        print(f"total commands: {total}")
        print(f"parse success: {parse_ok_rate * 100:.1f}% ({total - parse_failed}/{total})")
        print(f"arduino success: {arduino_ok_rate * 100:.1f}% ({arduino_ok}/{len(sent)})")
        print(f"total time: {total_time:.1f}s")
        print("-" * 40)

    def cleanup(self):
        for conn in list(self.serial_conns.values()):
            try:
                if conn and conn.is_open:
                    conn.close()
            except Exception:
                pass
        print("\n👋 bye")


def main():
    parser = argparse.ArgumentParser(description="Stepper controller (stdin-first)")
    parser.add_argument("--test", action="store_true", help="test mode without arduino")
    parser.add_argument("--file", type=str, help="batch mode from text file")
    parser.add_argument("--boards", type=int, default=None, help="max number of boards to use")
    parser.add_argument("--status-json", action="store_true", help="print status json after each command")
    parser.add_argument("--no-feedback", action="store_true", help="disable speak output")
    parser.add_argument("--one-shot", action="store_true", help="execute one command then exit")
    args = parser.parse_args()

    controller = StepperVoiceController(
        test_mode=args.test,
        file_path=args.file,
        board_count=args.boards,
        status_json=args.status_json,
        no_feedback=args.no_feedback,
        one_shot=args.one_shot,
    )

    try:
        if args.file:
            controller.run_file()
        else:
            controller.run_stdin()
    except KeyboardInterrupt:
        controller.running = False
        controller.cleanup()


if __name__ == "__main__":
    main()


ServoVoiceController = StepperVoiceController
