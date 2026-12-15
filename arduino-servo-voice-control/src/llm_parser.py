"""
LLM-based command parser for natural language stepper motor control.
Falls back to regex parser when LLM is unavailable.
"""

import json
import os
import time
from typing import Optional, Any

try:
    from openai import OpenAI
except ModuleNotFoundError:  # optional dependency in stdin-first mode
    OpenAI = None


class LLMCommandParser:
    """使用本地 MLX LLM 解析自然语言为 Arduino 串口命令 — 步进专用"""

    DEFAULT_BASE_URL = "http://localhost:8000/v1"
    DEFAULT_API_KEY = "swqslwlCloud"
    DEFAULT_MODEL = "Qwen3.5-9B-MLX-8bit"
    WARMUP_TIMEOUT = 30  # seconds
    REQUEST_TIMEOUT = 30  # seconds

    # 默认步进命名（仅作为 fallback，优先使用外部传入）
    DEFAULT_STEPPER_NAMES = {0: "张飞", 1: "赵云"}  # 粗调细调

    def __init__(
        self,
        base_url: Optional[str] = None,
        api_key: Optional[str] = None,
        model: Optional[str] = None,
        stepper_names: Optional[dict] = None,
        stepper_aliases: Optional[dict] = None,
    ):
        self.base_url = base_url or os.getenv("MLX_BASE_URL", self.DEFAULT_BASE_URL)
        self.api_key = api_key or os.getenv("MLX_API_KEY", self.DEFAULT_API_KEY)
        self.model = model or os.getenv("MLX_MODEL", self.DEFAULT_MODEL)
        self.stepper_names = stepper_names or dict(self.DEFAULT_STEPPER_NAMES)
        self.stepper_aliases = stepper_aliases or {}
        self.client: Optional[Any] = None
        self.available = False
        self._init_client()

    def _build_system_prompt(self) -> str:
        """根据当前步进命名动态生成 SYSTEM_PROMPT"""
        device_lines = []
        for dev_id in sorted(self.stepper_names.keys()):
            name = self.stepper_names.get(dev_id, f"步进{dev_id}")
            cn_id = dev_id + 1
            aliases = self.stepper_aliases.get(dev_id, [])
            alias_text = f"; aliases: {'/'.join(aliases)}" if aliases else ""
            device_lines.append(
                f"- Stepper #{dev_id} ({cn_id}号步进/{name}{alias_text}) — angle range 0-360°, supports continuous rotation"
            )

        n0 = self.stepper_names.get(0, "一号")
        n1 = self.stepper_names.get(1, "二号")

        return f"""You are a command parser for an Arduino stepper motor control system.
Output ONLY a raw JSON object. ABSOLUTELY NO other text, no thinking, no explanation.
Start your response with {{ and end with }}. Nothing before or after the JSON.

## Available devices
{chr(10).join(device_lines)}

## Serial protocol commands
- T=abs angle, U=rel CW, V=rel CCW, W=home, X=continuous rotation, C=set speed, Z=stop
- For X (continuous rotation), use value=1 for CW and value=2 for CCW
- Batch: D=home all steppers, E=query all, F=stop all steppers
- Format: "action,id,value,speed" (except W,C,Z which use "action,id,value")
- For X, the "value" field is the direction code (1 or 2), not an angle

## CRITICAL DISTINCTION: Speed Setting vs Position/Rotation
When the user says ONLY speed-related words like "慢速" / "中速" / "快速" without ANY angle or direction words:
- This means "set speed" (action=C), NOT "go to position" or "rotate".
- Examples of pure speed commands: "{n0}慢速" / "{n1}中速" / "慢速" / "中速" / "快速"
- For action=C, the "value" field is the speed number (2=慢, 5=中, 8=快).
- The user is setting the motor's running speed, NOT commanding it to move to a position.

When the user mentions angles or directions like "转到" / "正转" / "反转" / "顺时针" / "逆时针" / "旋转" / "XX度" / "回零":
- These are position or rotation commands (T, U, V, W, X), NOT speed settings.

## CRITICAL: Speech Recognition Errors — Be EXTREMELY Tolerant

The input is from Whisper speech-to-text and VERY likely contains errors.
Use pinyin phonetic similarity to match garbled text to real commands.

The system converts Chinese to pinyin before parsing, so:
- "不禁" and "步进" both become "bu jin" → both mean stepper
- "部近" and "步近" both become "bu jin" → both mean stepper
- "正传" and "正转" both become "zheng zhuan" → both mean CW rotation
- "国灵" and "归零" both become "gui ling" → both mean home/zero

Device reference: "1号"/"一号"/"1" all mean device_id=0; "2号"/"二号"/"2" mean device_id=1; "3号"/"三号"/"3" mean device_id=2; "4号"/"四号"/"4" mean device_id=3; "5号"/"五号"/"5" mean device_id=4; "6号"/"六号"/"6" mean device_id=5
Also "{n0}" means device_id=0 and "{n1}" means device_id=1.

Common speech errors:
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
- "不禁归零" → stepper device_id=0 home (W)
- "部近玄转" → stepper device_id=0 continuous rotation (X, value=1)
- "{n0}正钻" → stepper device_id=0 CW (U)
- "{n1}停止" → stepper device_id=1 stop (Z)
- "国灵" → stepper device_id=0 home (W)

ALWAYS interpret phonetically similar text as a valid command when possible.
Only return understood=false when the text is completely random with no recognizable pattern.

## Output (RAW JSON ONLY — no prefix, no suffix, no markdown, no thinking)

When you can interpret (even with typos):
{{"understood":true,"commands":[{{"action":"T","device_id":0,"device_type":"stepper","value":90,"speed":5,"msg":"{n0}已转到90度"}}],"raw_text":"输入文本"}}

When truly nonsensical:
{{"understood":false,"commands":[],"raw_text":"输入文本","reason":"无法理解"}}

## Rules
- Start response with {{ and end with }}. NOTHING ELSE.
- NEVER use ```json```, NEVER write "Here's", "I think", "The user wants", or any explanation.
- BE EXTREMELY TOLERANT of speech errors — prefer interpreting over rejecting.
- Default device_id is 0 when not specified. Speed: 慢=2, 中=5, 快=8. Default 5.
- For X: value=1 for CW, value=2 for CCW. For batch (D,E,F): device_id=-1, device_type="batch".
- "{n0}慢速" → action="C", value=2; "{n1}中速" → action="C", value=5.
- "慢速" / "中速" / "快速" by itself means set current device speed (action=C).
"""

    def _init_client(self):
        """初始化 OpenAI client 并检测 MLX server 可用性"""
        if OpenAI is None:
            self.available = False
            self.client = None
            print("⚠️ openai 未安装，LLM 解析不可用")
            return

        try:
            self.client = OpenAI(
                base_url=self.base_url,
                api_key=self.api_key,
                timeout=self.WARMUP_TIMEOUT,
            )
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
                    {"role": "system", "content": self._build_system_prompt()},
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
                    {"role": "system", "content": self._build_system_prompt()},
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
        if content.startswith("```"):
            lines = content.splitlines()
            if lines[0].startswith("```"):
                lines = lines[1:]
            if lines and lines[-1].startswith("```"):
                lines = lines[:-1]
            content = "\n".join(lines).strip()

        json_text = self._extract_json(content)

        try:
            data = json.loads(json_text)
        except json.JSONDecodeError as e:
            print(f"⚠️ LLM 返回非 JSON: {e}\n   Content: {content[:200]}")
            return None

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
            device_type = cmd.get("device_type", "stepper")
            value = cmd.get("value", 0)
            speed = cmd.get("speed")
            msg = cmd.get("msg", "已执行")

            cmd_str = self._build_serial_command(
                action, device_id, device_type, value, speed
            )
            if cmd_str:
                results.append((cmd_str, msg, device_id, device_type, speed))

        return results if results else None

    def _extract_json(self, content: str) -> str:
        """从 LLM 返回的文本中提取 JSON"""
        try:
            json.loads(content)
            return content
        except json.JSONDecodeError:
            pass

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

        extracted = self._extract_from_thinking(content)
        if extracted:
            return extracted

        return content

    def _extract_from_thinking(self, content: str) -> Optional[str]:
        """从 LLM 的思考过程中推断命令并构建 JSON"""
        import re

        input_match = re.search(r'Input:.*?["\u201c](.+?)["\u201d]', content)
        if not input_match:
            input_match = re.search(r'"(.+?)"', content)
        raw_text = input_match.group(1) if input_match else ""

        content_lower = content.lower()
        device_type = "stepper"
        if "batch" in content_lower or "all" in content_lower:
            device_type = "batch"

        device_id = 0
        if re.search(r'id\s*[=:]\s*1', content_lower):
            device_id = 1
        elif re.search(r'id\s*[=:]\s*0', content_lower):
            device_id = 0

        # 检查是否提及自定义名称
        for dev_id, name in self.stepper_names.items():
            if name in raw_text:
                device_id = dev_id
                break

        action = None
        if "home" in content_lower or "zero" in content_lower or "归零" in raw_text:
            action = "W"
            value = 0
        elif "stop" in content_lower or "停止" in raw_text:
            action = "Z"
            value = 0
        elif "cw" in content_lower or "clockwise" in content_lower or "正转" in raw_text or "顺时针" in raw_text:
            action = "U"
            value = 90
        elif "ccw" in content_lower or "counter" in content_lower or "反转" in raw_text or "逆时针" in raw_text:
            action = "V"
            value = 90
        elif "continuous" in content_lower or "旋转" in raw_text:
            action = "X"
            if "cw" in content_lower or "正" in raw_text:
                value = 1
            else:
                value = 2
        elif "angle" in content_lower or "转到" in raw_text or "度" in raw_text:
            action = "T"
            num_match = re.search(r'(\d+)', raw_text)
            value = int(num_match.group(1)) if num_match else 90
        elif "speed" in content_lower or "速度" in raw_text or "慢" in raw_text or "快" in raw_text:
            action = "C"
            if "慢" in raw_text:
                value = 2
            elif "快" in raw_text:
                value = 8
            else:
                value = 5
        else:
            return None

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
                "commands": [{"action": action, "device_id": device_id, "device_type": "stepper", "value": value, "speed": speed, "msg": "已执行"}],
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
        if device_type == "batch":
            if action == "D":
                return f"D,{value}"
            return action

        if action in ("W", "Z"):
            return f"{action},{device_id},0"
        if action == "C":
            return f"{action},{device_id},{value}"
        if action == "X":
            direction = 2 if str(value) == "2" else 1
            return f"{action},{device_id},{direction},{speed or 5}"
        return f"{action},{device_id},{value},{speed or 5}"
