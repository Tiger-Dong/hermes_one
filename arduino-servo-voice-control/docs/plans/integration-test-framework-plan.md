# 集成测试框架 + 性能基线建设 — 实施计划

## 目标

建立一套自动化集成测试框架，覆盖「语音合成 → 语音识别 → 命令解析 → 命令执行 → 执行反馈」完整链路，同时建立性能 Metrics 基线并定位瓶颈。

---

## 架构设计

```
tests/integration/
├── conftest.py              # pytest fixtures: whisper_model, test_controller, metrics
├── test_voice_pipeline.py   # 端到端语音→命令测试（正确/错误指令矩阵）
├── test_performance.py      # 性能基准测试 + 瓶颈定位
├── test_batch_stress.py     # 批量指令压力测试（可选扩展）
├── fixtures/
│   └── audio/               # TTS 生成的测试音频 .wav
└── reports/
    └── YYYYMMDD_HHMMSS/     # 每次运行的 JSON/CSV/Markdown 报告

src/test_framework/
├── __init__.py
├── audio_generator.py       # pyttsx3 生成测试音频（中文语音）
├── pipeline_runner.py       # 封装完整 pipeline 执行
├── metrics_collector.py     # 装饰器/上下文管理器收集各阶段耗时
├── report_generator.py      # 生成 Markdown 报告 + 基线对比
└── bottleneck_analyzer.py   # 分析瓶颈：慢阶段定位 + 建议
```

---

## Task 分解

### Task 1: 测试音频生成器 (`audio_generator.py`)

**目标**: 用系统 TTS（pyttsx3 + Tingting 中文语音）生成标准测试音频。

**测试指令矩阵**:

| 类别 | 指令文本 | 期望结果 |
|------|----------|----------|
| **正确-舵机** | "舵机左转三十度" | L,0,30 → 角度+30 |
| **正确-舵机** | "舵机右转四十五度" | R,0,45 → 角度-45 |
| **正确-舵机** | "舵机转到九十度" | A,0,90 → 角度=90 |
| **正确-舵机** | "舵机归零" | H,0,0 → 角度=0 |
| **正确-步进** | "步进电机正转九十度" | U,0,90,5 |
| **正确-步进** | "步进电机停止" | Z,0,0 |
| **正确-步进** | "步进电机连续旋转" | X,0,1,5 |
| **正确-批量** | "全部归零" | D,0 |
| **正确-批量** | "查询所有状态" | Q |
| **错误-无关** | "打开冰箱" | 无命令 / 无法识别 |
| **错误-越界** | "舵机转到九百度" | 超出范围（需看实际行为） |
| **错误-模糊** | "转一下" | 设备类型不明确 |

**实现要点**:
- `pyttsx3.init()` + `voice = voices[174]` (Tingting 中文)
- `engine.save_to_file(text, wav_path)` 保存为 .wav
- 采样率转换为 16kHz（Whisper 要求）
- 生成后缓存，避免重复生成

**测试**: 验证生成的音频可以被 Whisper 正确识别（人工抽查关键几条）。

---

### Task 2: Pipeline 执行器 + Metrics 收集器

**目标**: 封装「音频 → Whisper → _process_input → _send_command → TTS 反馈」完整流程，并在每个阶段注入时间戳。

**Pipeline 阶段定义**:

| 阶段 | 时间戳 | 说明 |
|------|--------|------|
| t0_audio_load | 音频加载开始 | 从文件读入 |
| t1_whisper_start | Whisper 推理开始 | |
| t2_whisper_end | Whisper 识别完成 | 得到文本 |
| t3_parse_start | 命令解析开始 | LLM 或正则 |
| t4_parse_end | 命令解析完成 | 得到命令元组 |
| t5_serial_start | 串口发送开始 | |
| t6_serial_end | 串口响应接收 | Arduino 返回 OK/ERR |
| t7_tts_start | TTS 反馈开始 | |
| t8_tts_end | TTS 反馈结束 | |

**Metrics 计算**:
- `whisper_time = t2 - t1`
- `parse_time = t4 - t3`
- `serial_rtt = t6 - t5`
- `tts_time = t8 - t7`
- `e2e_latency = t6 - t0`（不含 TTS，因为反馈是异步用户体验）
- `total_time = t8 - t0`

**实现要点**:
- `PipelineRunner` 类，接收 `ServoVoiceController` 实例
- `MetricsCollector` 用字典收集每个 test case 的时间数据
- 在测试模式下运行（跳过真实串口，模拟 Arduino 响应）
- 但 Whisper 必须真实加载和推理（这是测试重点）

**测试**: 单元测试验证 MetricsCollector 正确记录时间戳。

---

### Task 3: 端到端集成测试 (`test_voice_pipeline.py`)

**目标**: 对所有测试音频运行完整 pipeline，断言识别结果、执行结果、反馈内容。

**测试用例结构**:

```python
@pytest.mark.parametrize("audio_file,expected_text,expected_commands", [...])
def test_voice_command(audio_file, expected_text, expected_commands, whisper_model, controller, metrics):
    result = pipeline.run(audio_file)
    assert result.recognized_text == expected_text
    assert result.executed_commands == expected_commands
    assert result.feedback_spoken is not None
    metrics.record(result)
```

**断言维度**:
1. **识别准确率**: `recognized_text` 与期望文本的相似度（允许 Whisper 微小差异）
2. **命令解析正确性**: 生成的串口命令是否符合预期
3. **执行状态正确性**: `current_angle` / `stepper_angles` 是否按预期更新
4. **反馈覆盖**: TTS 是否被调用（mock 验证）

**错误指令测试**:
- 无关指令 → `_process_input` 返回空 / 无命令执行
- 越界值 → 命令生成后执行时角度钳位
- 模糊指令 → 需要确认实际行为并记录

**测试**: 全量通过。

---

### Task 4: 性能基准测试 (`test_performance.py`)

**目标**: 多次运行同一组指令，收集稳定的性能 Metrics，建立基线。

**测试设计**:
- 对每个正确指令运行 **10 轮**（warmup 1 轮 + 测量 9 轮）
- 记录每个阶段的 `min/max/mean/median/p95/p99`
- 特别关注 **Whisper 推理时间**（GPU/CPU 差异大）和 **LLM 解析时间**（如果启用）

**基线报告格式** (JSON + Markdown):

```json
{
  "baseline_id": "20250602_143022",
  "environment": {
    "cpu": "Apple M1 Pro",
    "ram_gb": 16,
    "whisper_model": "base",
    "llm_enabled": false,
    "test_mode": true
  },
  "metrics": {
    "whisper_time_ms": {"mean": 850, "p95": 1200, "p99": 1500},
    "parse_time_ms": {"mean": 5, "p95": 12, "p99": 20},
    "serial_rtt_ms": {"mean": 0, "p95": 0, "p99": 0},
    "e2e_latency_ms": {"mean": 860, "p95": 1210, "p99": 1520}
  },
  "accuracy": {
    "command_recognition_rate": 0.95,
    "command_execution_success": 1.00
  }
}
```

**测试**: 验证报告文件正确生成。

---

### Task 5: 瓶颈分析器 (`bottleneck_analyzer.py`)

**目标**: 自动分析性能数据，定位瓶颈并给出优化建议。

**分析规则**:
1. **Whisper 占 e2e > 80%** → 瓶颈在语音识别
   - 建议: 换 smaller model (tiny), 量化, 或换 faster-whisper
2. **LLM parse > 500ms** → 瓶颈在 LLM 解析
   - 建议: 改用更快的本地模型，或降级到正则 fallback
3. **Serial RTT > 100ms** → 瓶颈在串口通信
   - 建议: 检查波特率，减少往返次数
4. **TTS > 500ms** → 瓶颈在语音反馈
   - 建议: 异步 TTS，或使用更快引擎

**输出**: 在 Markdown 报告中添加「瓶颈诊断」章节。

**测试**: 用模拟数据验证分析规则触发正确。

---

### Task 6: 报告生成 + 基线对比

**目标**: 生成人类可读的测试报告，支持历史基线对比。

**功能**:
- `report_generator.py`: 从 Metrics 数据生成 Markdown 表格 + 图表（ASCII/文本图）
- `baseline_compare.py`: 对比当前运行与历史基线，标记回归（> 20% 变差）
- 报告保存到 `reports/YYYYMMDD_HHMMSS/`

**报告内容**:
1. 执行摘要（通过率、平均延迟）
2. 详细结果表格（每个指令的识别/执行/反馈状态）
3. 性能 Metrics（各阶段耗时分布）
4. 瓶颈诊断
5. 基线对比（如果有历史数据）

**测试**: 验证报告文件生成且格式正确。

---

## 依赖

新增 Python 依赖:
- `pytest-asyncio` (如需要异步 TTS)
- `statistics` (stdlib，无需安装)

无需新增（已存在）:
- `openai-whisper` — 语音识别
- `pyttsx3` — TTS 音频生成
- `pytest` — 测试框架

---

## 执行顺序

```
Task 1 → Task 2 → Task 3 → Task 4 → Task 5 → Task 6
```

每个 Task 独立 commit，全量 pytest 通过后 push。

---

## 预期产出

1. `src/test_framework/` — 4 个模块，约 500 行
2. `tests/integration/` — 3 个测试文件 + conftest，约 400 行
3. `tests/fixtures/audio/` — 12+ 个 .wav 文件（gitignore，按需生成）
4. `reports/` — 每次运行自动生成 JSON + Markdown
5. 性能基线 JSON — 供后续回归对比
