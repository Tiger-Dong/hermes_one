"""
LLM-based command parser for natural language servo/stepper control.
Falls back to regex parser when LLM is unavailable.
"""

import json
import os
import time
from typing import Optional

from openai import OpenAI


class LLMCommandParser:
    """使用本地 MLX LLM 解析自然语言为 Arduino 串口命令"""

    DEFAULT_BASE_URL = "http://localhost:8000/v1"
    DEFAULT_API_KEY = "swqslwlCloud"
    # DEFAULT_MODEL = "Qwen3.6-27B-4bit"
    DEFAULT_MODEL = "Qwen3.5-9B-MLX-8bit"
    WARMUP_TIMEOUT = 30  # seconds
    REQUEST_TIMEOUT = 30  # seconds

    # 系统提示词：定义输出格式、可用设备、命令协议
    SYSTEM_PROMPT = """You are a command parser for an Arduino servo/stepper motor control system.
Output ONLY a raw JSON object. ABSOLUTELY NO other text, no thinking, no explanation.
Start your response with { and end with }. Nothing before or after the JSON.

## Available devices
- Servo #0 (一号舵机), Servo #1 (二号舵机) — angle range 0-180°
- Stepper #0 (一号步进), Stepper #1 (二号步进) — angle range 0-360°, supports continuous rotation

## Serial protocol commands
- Servo: R=rel CW, L=rel CCW, A=abs angle, H=home(0°), S=status
- Stepper: T=abs angle, U=rel CW, V=rel CCW, W=home, X=continuous rotation, C=set speed, Z=stop
- For X (continuous rotation), use value=1 for CW and value=2 for CCW
- Batch: D=home all, E=query all, F=stop all steppers
- Format: servo uses "action,id,value"; stepper uses "action,id,value,speed" (except W,C,Z)
- For X, the "value" field is the direction code, not an angle

## CRITICAL DISTINCTION: Speed Setting vs Position/Rotation
When the user says ONLY speed-related words like "慢速" / "中速" / "快速" without ANY angle or direction words:
- This means "set speed" (action=C), NOT "go to position" or "rotate".
- Examples of pure speed commands: "步进慢速" / "一号步进慢速" / "慢速" / "中速" / "快速" / "加速" / "减速"
- For action=C, the "value" field is the speed number (2=慢, 5=中, 8=快).
- The user is setting the motor's running speed, NOT commanding it to move to a position.

When the user mentions angles or directions like "转到" / "正转" / "反转" / "顺时针" / "逆时针" / "旋转" / "XX度" / "回零":
- These are position or rotation commands (T, U, V, W, X), NOT speed settings.

## CRITICAL: Speech Recognition Errors — Be EXTREMELY Tolerant

The input is from Whisper speech-to-text and VERY likely contains errors.
Use pinyin phonetic similarity to match garbled text to real commands.

Device reference errors: "1号"/"一号"/"1" all mean device_id=0; "2号"/"二号"/"2" mean device_id=1
- "步进" → "不进", "不近", "部近", "报进", "步近"
- "舵机" → "堕机", "堕基", "夺机", "朵花"
- "顺时针" → "顺序针", "顺时钟", "顺时真"
- "逆时针" → "即时针", "议时针", "类时针"
- "正转" → "证转", "征转", "整转", "正钻", "蒸转"
- "反转" → "返转", "翻转", "贩转"
- "回零" → "国会", "归灵", "龟零"
- "停止" → "庭止", "停只", "廷指", "亭止"
- "连续" → "连需", "莲续", "涟续"
- "旋转" → "选转", "玄转", "悬转"
- "九十度" → "旧时度", "酒石度", "就时读"
- "打开冰箱" is NOT a motor command — return understood=false

Examples (garbled → correct interpretation):
- "不进顺序针" → "步进顺时针"
- "堕机转到九十度" → "舵机转到九十度"
- "不近连续玄转" → "步进连续旋转"
- "1号步进正钻" → stepper device_id=0 正转(CW)
- "一号报进停止" → stepper device_id=0 停止
- "国灵" → "回零"

ALWAYS interpret phonetically similar text as a valid command when possible.
Only return understood=false when the text is completely random with no recognizable pattern.

## Output (RAW JSON ONLY — no prefix, no suffix, no markdown, no thinking)

When you can interpret (even with typos):
{"understood":true,"commands":[{"action":"A","device_id":0,"device_type":"servo","value":90,"speed":null,"msg":"一号舵机已转到90度"}],"raw_text":"输入文本"}

When truly nonsensical:
{"understood":false,"commands":[],"raw_text":"输入文本","reason":"无法理解"}

## Rules
- Start response with { and end with }. NOTHING ELSE.
- NEVER use ```json```, NEVER write "Here's", "I think", "The user wants", or any explanation.
- BE EXTREMELY TOLERANT of speech errors — prefer interpreting over rejecting.
- Default device_id is 0 when not specified. Speed: 慢=2, 中=5, 快=8. Default 5.
- For X: value=1 for CW, value=2 for CCW. For batch (D,E,F): device_id=-1, device_type="batch".
- "步进慢速" → action="C", value=2; "步进中速" → action="C", value=5; "步进快速" → action="C", value=8.
- "慢速" / "中速" / "快速" by itself means set current device speed (action=C).
"""

    def __init__(
        self,
        base_url: Optional[str] = None,
        api_key: Optional[str] = None,
        model: Optional[str] = None,
    ):
        self.base_url = base_url or os.getenv("MLX_BASE_URL", self.DEFAULT_BASE_URL)
        self.api_key = api_key or os.getenv("MLX_API_KEY", self.DEFAULT_API_KEY)
        self.model = model or os.getenv("MLX_MODEL", self.DEFAULT_MODEL)
        self.client: Optional[OpenAI] = None
        self.available = False
        self._init_client()

    def _init_client(self):
        """初始化 OpenAI client 并检测 MLX server 可用性"""
        try:
            self.client = OpenAI(
                base_url=self.base_url,
                api_key=self.api_key,
                timeout=self.WARMUP_TIMEOUT,
            )
            # Health check: list models
            self.client.models.list()
            self.available = True
            print(f"✅ MLX LLM 已连接 ({self.base_url}, model={self.model})")
            self._warmup()
        except Exception as e:
            self.available = False
            self.client = None
            print(f"⚠️ MLX LLM 不可用 ({self.base_url}): {e}")
            print("   将使用正则解析 fallback")

    def _warmup(self):
        """发送 lightweight 请求预热模型，消除首次推理延迟"""
        if not self.available or not self.client:
            return
        try:
            print("🔥 预热 MLX 模型...")
            start = time.time()
            resp = self.client.chat.completions.create(
                model=self.model,
                messages=[
                    {"role": "system", "content": self.SYSTEM_PROMPT},
                    {"role": "user", "content": "转到90度"},
                ],
                max_tokens=1,
                temperature=0.0,
            )
            elapsed = time.time() - start
            print(f"✅ 预热完成 ({elapsed:.1f}s)")
        except Exception as e:
            print(f"⚠️ 预热失败: {e}")

    def parse(self, text: str) -> Optional[list]:
        """
        解析自然语言文本为命令列表。

        Returns:
            list of tuples: [(cmd_str, msg, device_id, device_type, speed), ...]
            或 None 表示解析失败
        """
        if not self.available or not self.client:
            return None

        try:
            resp = self.client.chat.completions.create(
                model=self.model,
                messages=[
                    {"role": "system", "content": self.SYSTEM_PROMPT},
                    {"role": "user", "content": text},
                ],
                max_tokens=256,
                temperature=0.0,
                timeout=self.REQUEST_TIMEOUT,
            )
            content = resp.choices[0].message.content
            if content is None:
                print("⚠️ LLM 返回空内容")
                return None
            content = content.strip()
            return self._parse_json_response(content, text)
        except Exception as e:
            print(f"⚠️ LLM 解析失败: {e}")
            return None

    def _parse_json_response(self, content: str, raw_text: str) -> Optional[list]:
        """将 LLM 返回的 JSON 解析为标准命令元组列表"""
        # Strip markdown code fences if present
        if content.startswith("```"):
            lines = content.splitlines()
            if lines[0].startswith("```"):
                lines = lines[1:]
            if lines and lines[-1].startswith("```"):
                lines = lines[:-1]
            content = "\n".join(lines).strip()

        # Try to extract JSON from potentially noisy response (e.g., includes thinking text)
        json_text = self._extract_json(content)

        try:
            data = json.loads(json_text)
        except json.JSONDecodeError as e:
            print(f"⚠️ LLM 返回非 JSON: {e}\n   Content: {content[:200]}")
            return None

        # Handle "not understood" response (understood=false)
        if data.get("understood") is False:
            reason = data.get("reason", "无法理解")
            print(f"⚠️ LLM 无法理解: {reason}")
            return None

        commands = data.get("commands", [])
        if not commands:
            return None

        results = []
        for cmd in commands:
            action = cmd.get("action", "")
            device_id = cmd.get("device_id", 0)
            device_type = cmd.get("device_type", "servo")
            value = cmd.get("value", 0)
            speed = cmd.get("speed")
            msg = cmd.get("msg", "已执行")

            # Build serial command string
            cmd_str = self._build_serial_command(
                action, device_id, device_type, value, speed
            )
            if cmd_str:
                results.append((cmd_str, msg, device_id, device_type, speed))

        return results if results else None

    def _extract_json(self, content: str) -> str:
        """从 LLM 返回的文本中提取 JSON（可能包含思考过程或其他文本）"""
        # Try direct parse first
        try:
            json.loads(content)
            return content
        except json.JSONDecodeError:
            pass

        # Try to find JSON object within the text (handles LLM adding thinking text)
        depth = 0
        start = None
        for i, ch in enumerate(content):
            if ch == '{':
                if start is None:
                    start = i
                depth += 1
            elif ch == '}':
                depth -= 1
                if depth == 0 and start is not None:
                    return content[start:i+1]

        # No JSON found — LLM returned thinking text. Try heuristic extraction.
        extracted = self._extract_from_thinking(content)
        if extracted:
            return extracted

        # If no JSON found, return the original content for the error message
        return content

    def _extract_from_thinking(self, content: str) -> Optional[str]:
        """从 LLM 的思考过程中推断命令并构建 JSON

        Handles patterns like:
        "The user wants to control a stepper motor.
         Input: \"一号步进归零\" (Stepper #1 home/zero).
         1. **Analyze Input**: * \"一号\" -> ID 1. * \"步进\" -> Stepper. * \"归零\" -> Home/Zero.
         2. **Map to Proto"
        """
        import re

        # Extract the original input text from thinking
        input_match = re.search(r'Input:.*?["\u201c](.+?)["\u201d]', content)
        if not input_match:
            input_match = re.search(r'"(.+?)"', content)
        raw_text = input_match.group(1) if input_match else ""

        # Detect device type from thinking text
        content_lower = content.lower()
        if "stepper" in content_lower:
            device_type = "stepper"
        elif "servo" in content_lower:
            device_type = "servo"
        elif "batch" in content_lower or "all" in content_lower:
            device_type = "batch"
        else:
            # Fallback: check raw text
            if "步进" in raw_text or "舵机" in raw_text:
                device_type = "stepper" if "步进" in raw_text else "servo"
            else:
                return None

        # Extract device_id from thinking
        device_id = 0
        if re.search(r'id\s*[=:]\s*1', content_lower):
            device_id = 1
        elif re.search(r'id\s*[=:]\s*0', content_lower):
            device_id = 0

        # Extract action from thinking
        action = None
        if "home" in content_lower or "zero" in content_lower or "归零" in raw_text:
            action = "W" if device_type == "stepper" else "D"
            value = 0
        elif "stop" in content_lower or "停止" in raw_text:
            action = "Z" if device_type == "stepper" else "D"
            value = 0
        elif "cw" in content_lower or "clockwise" in content_lower or "正转" in raw_text or "顺时针" in raw_text:
            action = "U" if device_type == "stepper" else "R"
            value = 90
        elif "ccw" in content_lower or "counter" in content_lower or "反转" in raw_text or "逆时针" in raw_text:
            action = "V" if device_type == "stepper" else "L"
            value = 90
        elif "reverse" in content_lower:
            action = "V" if device_type == "stepper" else "L"
            value = 90
        elif "continuous" in content_lower or "旋转" in raw_text:
            action = "X"
            if "cw" in content_lower or "正" in raw_text:
                value = 1
            else:
                value = 2
        elif "angle" in content_lower or "转到" in raw_text or "度" in raw_text:
            action = "T" if device_type == "stepper" else "A"
            num_match = re.search(r'(\d+)', raw_text)
            value = int(num_match.group(1)) if num_match else 90
        else:
            return None

        # Build JSON
        if device_type == "batch":
            json_obj = {
                "understood": True,
                "commands": [{"action": action, "device_id": -1, "device_type": "batch", "value": value, "speed": None, "msg": "已执行"}],
                "raw_text": raw_text
            }
        else:
            speed = 5
            json_obj = {
                "understood": True,
                "commands": [{"action": action, "device_id": device_id, "device_type": device_type, "value": value, "speed": speed, "msg": "已执行"}],
                "raw_text": raw_text
            }

        return json.dumps(json_obj, ensure_ascii=False)

    def _build_serial_command(
        self,
        action: str,
        device_id: int,
        device_type: str,
        value: int,
        speed: Optional[int],
    ) -> Optional[str]:
        """根据协议构建串口命令字符串"""
        # Batch commands
        if device_type == "batch":
            if action == "D":
                return f"D,{value}"
            return action  # E, F

        # Servo: action,id,value
        if device_type == "servo":
            return f"{action},{device_id},{value}"

        # Stepper
        if action in ("W", "Z"):
            return f"{action},{device_id},0"
        if action == "C":
            return f"{action},{device_id},{value}"
        if action == "X":
            direction = 2 if str(value) == "2" else 1
            return f"{action},{device_id},{direction},{speed or 5}"
        # T, U, V
        return f"{action},{device_id},{value},{speed or 5}"
