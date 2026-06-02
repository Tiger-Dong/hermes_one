# AI 语音命令解析 Implementation Plan

> **For Hermes:** Use subagent-driven-development skill to implement this plan task-by-task.

**Goal:** 用本地 MLX LLM (Qwen3.6-27B-4bit) 替代脆弱的正则表达式解析，将自然语言语音指令转换为精确的 Arduino 串口命令。保留现有解析逻辑作为 fallback，LLM 不可用时自动降级。

**Architecture:** 在 `voice_controller.py` 中新增 `LLMCommandParser` 类，通过 OpenAI-compatible API 调用本地 MLX server。解析结果与现有 `_parse_command()` 输出格式一致（`(cmd_str, msg, device_id, device_type, speed)`），实现无缝替换。程序初始化时发送 warmup 请求消除冷启动延迟。

**Tech Stack:** Python `openai` SDK, MLX LM HTTP server (OpenAI-compatible), existing regex parser as fallback.

---

## 背景与现状

当前 `_parse_command()` 使用大量正则表达式和硬编码关键词匹配自然语言指令，存在以下问题：

1. **鲁棒性差**：语音识别的文本常常带有语气词、语序变化、同义词替换，正则无法覆盖
2. **维护成本高**：每增加一种说法就要新增正则分支
3. **语义理解缺失**：无法处理复合指令（如"一号舵机转到90度，同时二号步进正转"）
4. **上下文缺失**：无法理解指代和隐含信息

**MLX Server 现状**（已确认）：
- `mlx_lm.server` **没有** `keep_alive` 参数，也没有空闲卸载机制
- 模型一旦加载会**永久驻留内存**直到服务器进程退出
- 27B-4bit 模型约占用 14GB 统一内存
- **不存在冷启动问题**（模型不会自动卸载），但首次请求仍需编译/预热
- 建议程序初始化时发送 warmup 请求消除首次推理延迟

---

## 设计决策

### 决策 1: LLM 解析输出格式

LLM 返回 **严格的 JSON**，由 `LLMCommandParser` 解析后转换为与现有 `_parse_command()` 一致的元组：

```json
{
  "commands": [
    {
      "action": "A",
      "device_id": 0,
      "device_type": "servo",
      "value": 90,
      "speed": null,
      "msg": "一号舵机已转到 90 度"
    }
  ],
  "raw_text": "一号舵机转到90度"
}
```

`LLMCommandParser.parse(text)` → `list[tuple]`，每个 tuple 格式与现有 `_parse_command()` 输出一致：`(cmd_str, msg, device_id, device_type, speed)`。

### 决策 2: Fallback 策略

```
_parse_command_ai(text)
  ├─ 尝试 LLM 解析
  │   ├─ MLX server 可达? → 发送请求
  │   │   ├─ 返回有效 JSON → 使用 LLM 结果
  │   │   └─ 返回无效/超时 → 记录日志，降级
  │   └─ MLX server 不可达 → 记录日志，降级
  └─ Fallback: 调用现有 _parse_command()（正则解析）
```

### 决策 3: 不实现 MCP Server（Phase 2 可选）

当前 scope 聚焦在**命令解析层**替换。USB 串口通信改为 MCP server 需要：
- 编写独立的 MCP server 进程
- 配置 Hermes native MCP client
- 额外维护一个长期运行的进程

**建议 Phase 1 保持现有的 `_send_command()` 串口通信方式不变**，Phase 2 再评估是否需要 MCP 化。

### 决策 4: MLX Warmup 策略

程序 `__init__` 中初始化 `LLMCommandParser` 时：
1. 检测 MLX server 是否在线（`GET /v1/models` with api_key）
2. 若在线，发送 lightweight warmup 请求（`max_tokens=1`）触发模型预热
3. 记录 LLM 可用状态
4. 若不在线或检测失败，标记 LLM 不可用，后续全部 fallback

---

## 任务分解

### Task 1: 添加 openai SDK 依赖

**Objective:** 添加调用 MLX server 所需的 Python 依赖

**Files:**
- Modify: `pyproject.toml`

**Step 1: 添加依赖**

```toml
dependencies = [
    "pyaudio>=0.2.14",
    "pyserial>=3.5",
    "pyttsx3>=2.99",
    "openai-whisper>=20240930",
    "numpy>=1.26",
    "opencc>=1.3.1",
    "pytest>=9.0.3",
    "openai>=1.60",
]
```

**Step 2: 同步依赖**

Run: `uv sync`
Expected: 成功安装 openai 包

**Step 3: Commit**

```bash
git add pyproject.toml uv.lock
git commit -m "deps: add openai SDK for MLX LLM integration"
```

---

### Task 2: 创建 LLM 命令解析模块

**Objective:** 实现 `LLMCommandParser` 类，封装 MLX server 调用和 JSON 解析

**Files:**
- Create: `src/llm_parser.py`

**Step 1: 编写解析器核心**

```python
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
    REQUEST_TIMEOUT = 10  # seconds

    # 系统提示词：定义输出格式、可用设备、命令协议
    SYSTEM_PROMPT = """You are a command parser for an Arduino servo/stepper motor control system.

Available devices:
- Servo #0 (一号舵机), Servo #1 (二号舵机) — angle range 0-180°
- Stepper #0 (一号步进), Stepper #1 (二号步进) — angle range 0-360°, supports continuous rotation

Serial protocol commands:
- Servo: R=rel CW, L=rel CCW, A=abs angle, H=home(0°), S=status
- Stepper: T=abs angle, U=rel CW, V=rel CCW, W=home, X=continuous(1=CW,2=CCW), C=set speed, Z=stop
- Batch: D=home all, E=query all, F=stop all steppers
- Format: servo uses "action,id,value"; stepper uses "action,id,value,speed" (except W,C,Z)

Given user voice text (Chinese), output STRICT JSON:
{
  "commands": [
    {
      "action": "A",           // single char command
      "device_id": 0,          // 0 or 1
      "device_type": "servo",  // "servo", "stepper", or "batch"
      "value": 90,             // numeric value (use 0 if not applicable)
      "speed": null,           // 1-10 for stepper, null for servo
      "msg": "一号舵机已转到90度"  // human-readable Chinese feedback
    }
  ],
  "raw_text": "一号舵机转到90度"
}

Rules:
- If text contains multiple independent commands, return multiple entries in "commands".
- Default device_id is 0 when not specified.
- Speed: 慢=2, 中=5, 快=8. Default 5.
- For batch commands (D, E, F), set device_id=-1, device_type="batch", value=0, speed=null.
- Output ONLY valid JSON. No markdown, no explanation."""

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
            content = resp.choices[0].message.content.strip()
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

        try:
            data = json.loads(content)
        except json.JSONDecodeError as e:
            print(f"⚠️ LLM 返回非 JSON: {e}\n   Content: {content[:200]}")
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
            cmd_str = self._build_serial_command(action, device_id, device_type, value, speed)
            if cmd_str:
                results.append((cmd_str, msg, device_id, device_type, speed))

        return results if results else None

    def _build_serial_command(
        self, action: str, device_id: int, device_type: str, value: int, speed: Optional[int]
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
            return f"{action},{device_id},{value},{speed or 5}"
        # T, U, V
        return f"{action},{device_id},{value},{speed or 5}"
```

**Step 2: 验证文件语法**

Run: `uv run python -m py_compile src/llm_parser.py`
Expected: 无错误

**Step 3: Commit**

```bash
git add src/llm_parser.py
git commit -m "feat: add LLMCommandParser for natural language command parsing"
```

---

### Task 3: 集成 LLM 解析到 voice_controller.py

**Objective:** 在 `ServoVoiceController` 中初始化 `LLMCommandParser`，修改 `_process_input()` 优先使用 LLM 解析，失败时 fallback 到正则

**Files:**
- Modify: `voice_controller.py`
- Modify: `tests/test_llm_parser.py` (新建)

**Step 1: 修改 imports**

在 `voice_controller.py` 顶部添加：

```python
from src.llm_parser import LLMCommandParser
```

**Step 2: 修改 __init__**

在 `__init__` 中初始化 LLM parser：

```python
def __init__(self, test_mode: bool = False):
    # ... existing init ...
    self.llm_parser = LLMCommandParser()
    # ... rest of init ...
```

**Step 3: 修改 _process_input 添加 LLM 分支**

```python
def _process_input(self, text: str):
    """统一的指令处理入口（语音和文本共用）"""
    print(f"📝 识别结果: {text}")

    # --- Phase 1: 尝试 LLM 解析 ---
    if self.llm_parser.available:
        try:
            llm_results = self.llm_parser.parse(text)
            if llm_results:
                print(f"🤖 LLM 解析成功，共 {len(llm_results)} 条命令")
                for cmd in llm_results:
                    self._execute_parsed_command(cmd)
                return
            else:
                print("🤖 LLM 无法解析，fallback 到正则...")
        except Exception as e:
            print(f"⚠️ LLM 解析异常: {e}, fallback...")

    # --- Phase 2: Fallback 到现有正则解析 ---
    cmd = self._parse_command(text)
    if cmd:
        self._execute_parsed_command(cmd)
    else:
        self._speak(f"听到：{text}，但无法理解")

def _execute_parsed_command(self, cmd):
    """执行已解析的命令元组 (cmd_str, msg, device_id, device_type, speed)"""
    cmd_str, msg, device_id, device_type, speed = cmd
    print(f"🔧 执行: {cmd_str} (设备={device_id}, 类型={device_type})")

    if device_type == 'batch':
        # ... existing batch logic ...
    elif device_type == 'servo':
        # ... existing servo logic ...
    elif device_type == 'stepper':
        # ... existing stepper logic ...
```

将原有的 batch/servo/stepper 执行逻辑从 `_process_input` 抽离到 `_execute_parsed_command`，供 LLM 和正则两条路径共用。

**Step 4: 编写 LLM parser 单元测试**

Create `tests/test_llm_parser.py`：

```python
import unittest
from unittest.mock import MagicMock, patch
from src.llm_parser import LLMCommandParser


class TestLLMCommandParserInit(unittest.TestCase):
    def test_fallback_when_server_unreachable(self):
        """MLX server 不可用时标记 unavailable"""
        parser = LLMCommandParser(base_url="http://localhost:99999/v1")
        self.assertFalse(parser.available)
        self.assertIsNone(parser.client)


class TestLLMCommandParserParseJSON(unittest.TestCase):
    def setUp(self):
        self.parser = LLMCommandParser.__new__(LLMCommandParser)
        self.parser.available = True

    def test_parse_single_servo_command(self):
        json_str = '{"commands":[{"action":"A","device_id":0,"device_type":"servo","value":90,"speed":null,"msg":"一号舵机已转到90度"}]}'
        results = self.parser._parse_json_response(json_str, "转到90度")
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0], ("A,0,90", "一号舵机已转到90度", 0, "servo", None))

    def test_parse_stepper_stop(self):
        json_str = '{"commands":[{"action":"Z","device_id":0,"device_type":"stepper","value":0,"speed":null,"msg":"步进已停止"}]}'
        results = self.parser._parse_json_response(json_str, "步进停止")
        self.assertEqual(results[0], ("Z,0,0", "步进已停止", 0, "stepper", None))

    def test_parse_batch_home(self):
        json_str = '{"commands":[{"action":"D","device_id":-1,"device_type":"batch","value":0,"speed":null,"msg":"所有设备已归零"}]}'
        results = self.parser._parse_json_response(json_str, "全部归零")
        self.assertEqual(results[0], ("D,0", "所有设备已归零", -1, "batch", None))

    def test_parse_multiple_commands(self):
        json_str = '{"commands":[{"action":"A","device_id":0,"device_type":"servo","value":90,"speed":null,"msg":"一号舵机已转到90度"},{"action":"X","device_id":0,"device_type":"stepper","value":1,"speed":5,"msg":"一号步进开始正转"}]}'
        results = self.parser._parse_json_response(json_str, "一号舵机90度，一号步进正转")
        self.assertEqual(len(results), 2)

    def test_invalid_json_returns_none(self):
        results = self.parser._parse_json_response("not json", "test")
        self.assertIsNone(results)

    def test_empty_commands_returns_none(self):
        json_str = '{"commands":[]}'
        results = self.parser._parse_json_response(json_str, "test")
        self.assertIsNone(results)


class TestBuildSerialCommand(unittest.TestCase):
    def setUp(self):
        self.parser = LLMCommandParser.__new__(LLMCommandParser)

    def test_servo_abs(self):
        self.assertEqual(self.parser._build_serial_command("A", 0, "servo", 90, None), "A,0,90")

    def test_stepper_stop(self):
        self.assertEqual(self.parser._build_serial_command("Z", 0, "stepper", 0, None), "Z,0,0")

    def test_stepper_continuous(self):
        self.assertEqual(self.parser._build_serial_command("X", 0, "stepper", 1, 8), "X,0,1,8")

    def test_batch_home(self):
        self.assertEqual(self.parser._build_serial_command("D", -1, "batch", 0, None), "D,0")

    def test_batch_query(self):
        self.assertEqual(self.parser._build_serial_command("E", -1, "batch", 0, None), "E")


if __name__ == "__main__":
    unittest.main()
```

**Step 5: 运行测试**

Run: `uv run pytest tests/test_llm_parser.py -v`
Expected: 全部通过

**Step 6: 运行全部测试确保无回归**

Run: `uv run pytest tests/ -v`
Expected: 全部通过（包括现有 172 个测试）

**Step 7: Commit**

```bash
git add voice_controller.py tests/test_llm_parser.py
git commit -m "feat: integrate LLM parser with regex fallback into voice_controller"
```

---

### Task 4: 更新文档与 README

**Objective:** 在 README 和 需求文档 中补充 LLM 解析相关说明

**Files:**
- Modify: `README.md`
- Modify: `需求文档.md`

**Step 1: 在 README 中添加 LLM 配置章节**

在 "软件安装" 后新增：

```markdown
### 4. (可选) 配置本地 LLM 解析

系统支持使用本地 MLX LLM 解析自然语言指令，替代正则表达式解析。

**前提**: 已启动 MLX server：

```bash
mlx_lm.server --model mlx-community/Qwen3.6-27B-4bit --port 8000
```

**配置环境变量**（可选，有默认值）：

```bash
export MLX_BASE_URL="http://localhost:8000/v1"
export MLX_API_KEY="swqslwlCloud"
export MLX_MODEL="Qwen3.6-27B-4bit"
```

LLM 不可用时系统**自动降级**到现有正则解析，无需额外配置。
```

**Step 2: 在 需求文档.md 中补充设计说明**

新增章节说明 LLM 解析的架构设计、fallback 策略、warmup 机制。

**Step 3: Commit**

```bash
git add README.md 需求文档.md
git commit -m "docs: add LLM parser configuration and architecture docs"
```

---

### Task 5: 端到端集成测试

**Objective:** 在 test 模式下验证 LLM 解析链路（使用 mock）

**Files:**
- Create: `tests/test_llm_integration.py`

**Step 1: 编写集成测试**

```python
import unittest
from unittest.mock import patch, MagicMock
from voice_controller import ServoVoiceController


class TestLLMIntegration(unittest.TestCase):
    """测试 LLM 解析集成到 voice_controller 的完整链路"""

    def setUp(self):
        self.ctrl = ServoVoiceController(test_mode=True)

    @patch("voice_controller.LLMCommandParser")
    def test_llm_available_uses_llm(self, MockParser):
        """LLM 可用时优先使用 LLM 解析"""
        mock_parser = MagicMock()
        mock_parser.available = True
        mock_parser.parse.return_value = [("A,0,90", "已转到90度", 0, "servo", None)]
        MockParser.return_value = mock_parser

        # Re-init with mocked parser
        self.ctrl.llm_parser = mock_parser
        self.ctrl._process_input("转到90度")
        mock_parser.parse.assert_called_once_with("转到90度")

    @patch("voice_controller.LLMCommandParser")
    def test_llm_unavailable_fallback_to_regex(self, MockParser):
        """LLM 不可用时 fallback 到正则解析"""
        mock_parser = MagicMock()
        mock_parser.available = False
        MockParser.return_value = mock_parser

        self.ctrl.llm_parser = mock_parser
        # 正则解析应该能处理 "转到90度"
        with patch.object(self.ctrl, '_speak') as mock_speak:
            self.ctrl._process_input("转到90度")
            # 确认正则解析成功执行
            mock_speak.assert_called()

    def test_execute_parsed_command_servo(self):
        """_execute_parsed_command 正确执行舵机命令"""
        self.ctrl.current_angles = {0: 90, 1: 90}
        self.ctrl._execute_parsed_command(("A,0,45", "已转到45度", 0, "servo", None))
        self.assertEqual(self.ctrl.current_angles[0], 45)

    def test_execute_parsed_command_stepper(self):
        """_execute_parsed_command 正确执行步进命令"""
        self.ctrl.stepper_angles = {0: 0, 1: 0}
        self.ctrl._execute_parsed_command(("Z,0,0", "步进已停止", 0, "stepper", None))
        self.assertFalse(self.ctrl.stepper_running[0])


if __name__ == "__main__":
    unittest.main()
```

**Step 2: 运行测试**

Run: `uv run pytest tests/test_llm_integration.py -v`
Expected: 全部通过

**Step 3: 运行全量测试**

Run: `uv run pytest tests/ -v`
Expected: 全部通过（现有 + 新增）

**Step 4: Commit**

```bash
git add tests/test_llm_integration.py
git commit -m "test: add LLM integration end-to-end tests"
```

---

## Phase 2 (可选 / 未来): USB 通信 MCP Server

如果主公后续希望将 USB 串口通信暴露为 MCP server，供更广泛的 AI Agent 生态使用：

### 方案

1. **创建独立 MCP server**: `mcp_server/arduino_mcp.py`
   - 使用 `mcp` Python SDK 实现 stdio transport
   - 暴露 tools: `send_servo_command`, `send_stepper_command`, `query_status`, `batch_command`
   - 内部复用现有的 `_send_command()` 串口通信逻辑

2. **Hermes 配置**: 在 `~/.hermes/config.yaml` 中注册：
   ```yaml
   mcp_servers:
     arduino:
       command: "uv"
       args: ["run", "python", "mcp_server/arduino_mcp.py"]
   ```

3. **优势**: 任何支持 MCP 的 Agent（Claude Desktop, Cursor, 等）都可以直接控制 Arduino

4. **劣势**: 需要额外维护一个长期运行的子进程；对于当前单用户语音控制场景，收益有限

---

## 验证清单

- [ ] `uv sync` 成功安装 openai
- [ ] `src/llm_parser.py` 语法正确
- [ ] `tests/test_llm_parser.py` 全部通过
- [ ] `voice_controller.py` 集成后所有现有测试通过（172+）
- [ ] LLM 不可用时自动 fallback，无异常
- [ ] README 已更新
- [ ] 提交到 `ai_parse_cmd` 分支

---

## 风险与缓解

| 风险 | 缓解措施 |
|------|---------|
| MLX server 未启动 | 自动 fallback 到正则解析，程序不崩溃 |
| LLM 返回无效 JSON | `_parse_json_response` 捕获异常，fallback |
| LLM 解析超时 (10s) | 设置 timeout，fallback 到正则 |
| 首次推理冷启动慢 | 初始化时 warmup，消除首次延迟 |
| LLM 占用大量内存 | MLX server 独立进程管理，与 Python 程序解耦 |
| 新增依赖冲突 | 使用 uv 管理，隔离虚拟环境 |
