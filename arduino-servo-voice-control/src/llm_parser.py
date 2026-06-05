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
    DEFAULT_MODEL = "Qwen3.6-27B-4bit"
    WARMUP_TIMEOUT = 30  # seconds
    REQUEST_TIMEOUT = 30  # seconds

    # 系统提示词：定义输出格式、可用设备、命令协议
    SYSTEM_PROMPT = """You are a command parser for an Arduino servo/stepper motor control system.
Your ONLY job is to output a valid JSON object. Never output anything else.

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

## IMPORTANT: Speech Recognition Errors (CRITICAL)

The input text comes from a speech-to-text (Whisper) system and is VERY likely to contain errors.
You MUST be EXTREMELY tolerant of typos and phonetic mistakes.

Common speech recognition error patterns (pinyin/phonetic similarity):
- "步进" (bù jìn) → "不进", "不近", "部近"
- "顺时针" (shùn shí zhēn) → "顺序针", "顺时钟", "顺时真"
- "逆时针" (nì shí zhēn) → "即时针", "议时针", "类时针"
- "舵机" (duò jī) → "堕机", "堕基", "夺机"
- "九十度" (jiǔ shí dù) → "旧时度", "酒石度", "就时读"
- "归零" (guī líng) → "国会", "归灵", "龟零"
- "连续" (lián xù) → "连续", "连需", "莲续"
- "旋转" (xuán zhuǎn) → "选转", "玄转", "悬转"
- "正转" (zhèng zhuǎn) → "证转", "征转", "整转"
- "停止" (tíng zhǐ) → "庭止", "停只", "廷指"

When you see characters that look like garbled speech recognition output,
match them to the correct keywords using phonetic similarity (pinyin) and context.

Examples of how to interpret garbled text:
- "不进顺序针" → clearly means "步进顺时针" (stepper clockwise)
- "堕机转到九十度" → clearly means "舵机转到九十度" (servo to 90°)
- "不近连续玄转" → clearly means "步进连续旋转" (stepper continuous rotation)
- "国灵" → clearly means "归零" (home/zero)
- "旧时度" → clearly means "九十度" (90 degrees)

If the phonetic pattern matches a known command, return understood=true with your best interpretation.
Only return understood=false if the text is completely nonsensical even after phonetic matching.

## Output format (STRICT JSON, no markdown, no explanation)

### When you can interpret the command (even with typos):
{
  "understood": true,
  "commands": [
    {
      "action": "A",
      "device_id": 0,
      "device_type": "servo",
      "value": 90,
      "speed": null,
      "msg": "一号舵机已转到90度"
    }
  ],
  "raw_text": "输入文本"
}

### When the input is truly nonsensical (no recognizable pattern at all):
{
  "understood": false,
  "commands": [],
  "raw_text": "输入文本",
  "reason": "无法理解"
}

## Rules
- ALWAYS return valid JSON. NEVER include markdown formatting like ```json```.
- ALWAYS return valid JSON even if the input looks like gibberish.
- BE EXTREMELY TOLERANT of speech recognition errors — use phonetic matching.
- If the text contains ANY recognizable device or action pattern (even with typos), interpret it.
- Default device_id is 0 when not specified.
- Speed: 慢=2, 中=5, 快=8. Default 5.
- For X, set value=1 for CW and value=2 for CCW.
- For batch commands (D, E, F), set device_id=-1, device_type="batch", value=0, speed=null.
- Output ONLY the JSON object. No prefix, no suffix, no explanation text.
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
        # Look for the first { and its matching }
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

        # If no JSON found, return the original content for the error message
        return content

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
