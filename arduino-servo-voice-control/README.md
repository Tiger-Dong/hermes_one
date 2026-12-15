# 步进电机文本控制系统 V5

基于 Arduino + macOS 的文本控制系统，直接从标准输入或文件读取命令，解析后通过串口执行步进控制。

**V5 特性**: stdin 文本输入 + 稳定 Step 映射持久化 + 速度控制 + 连续/步数移动 + 批量指令，单板双步进并可扩展到三板六步进。

## 近期变更（已对齐当前代码）

- 程序默认自动探测最多 `3` 块 Arduino 面板；每块面板控制 `2` 个步进，共最多 `6` 个步进，可通过 `--boards` 或 `ARDUINO_BOARD_COUNT` 限制使用数量。
- 指令解析流程为双通道：优先英文规则解析（忽略大小写），未命中时回退到中文/拼音归一化解析。
- 默认速度已与 `normal` 动态对齐：`slow=3`、`normal=default=8`、`fast=16`，主控、测试和固件保持一致。
- 英文速度短句已兼容 `step five faster`、`step five: move faster`、`step five. fast` 等写法；未带设备名的 `fast` / `slow` 仍会拒绝。
- 中文回执已统一为明确编号格式，例如 `电机5逆时针150度`、`电机1归零`，不再附带括号别名。
- 同一块 Arduino 上挂两路步进时，主控会在发新命令前清理延迟回包，并校验 `OKS,id,angle` 的本地电机 ID，避免 Step 5/6 或 Step 3/4 串包误判。
- 长动作（如 `100~300` 度相对旋转）已放宽串口等待时间；空回包和 `ERR,...` 不再被当作成功角度。
- 文件批处理模式执行结束后会输出统计并生成 JSON 报告到 `logs/`。
- 新增英文命令回归测试（flow + e2e + parse 矩阵）。

## 功能特性

- ⌨️ 标准输入文本控制（stdin）
- 🧭 **稳定映射**: Step 1..N 与物理电机关系持久化到 `config/stepper_mapping.json`
- 🔧 步进电机精确定位（0-360°）与连续旋转
- 🔢 支持按步数移动（move N steps）
- 📐 相对/绝对角度控制
- ⚡ 速度调节：`slowly=3`, `default=normal=8`, `quickly=16`
- 🎛️ **多设备支持**: 默认自动检测最多 3 块 Arduino 面板，共 6 个步进
- 📤 **批量指令**: 全部归零 / 全部归位 / 查询状态 / 所有停止

## 硬件清单

- Arduino Uno × 1~3（每块面板控制 2 个步进）
- 28BYJ-48 步进电机 × 2~6
- ULN2003 步进驱动板 × 2~6
- 杜邦线若干
- 面包板

## 硬件接线

### 单块 Arduino 面板接线

当前 Python 程序会自动扫描多块 Arduino；如果你使用 2 块或 3 块面板，每块面板都按下表重复同样接线并分别烧录相同固件即可。

| Arduino 引脚 | 连接设备 |
|-------------|---------|
| D2~D5 | 步进 #0 IN1~IN4 (ULN2003) |
| D6~D9 | 步进 #1 IN1~IN4 (ULN2003) |
| D10 | 已释放（可用作通用 GPIO）|
| D11 | 已释放（可用作通用 GPIO）|
| 5V | 步进电源线（建议外部电源）|
| GND | 步进地线 |
| D12 | 预留 |
| D13 | LED 状态灯（板载）|

### 单块面板接线图

```
Arduino Uno
┌─────────────────┐
│  GND   ────├──┼── GND (步进 #0)
│            │  ├── GND (步进 #1)
│            │
│  5V     ───├──┼── VCC (步进 #0) [建议外部5V电源]
│            │  ├── VCC (步进 #1)
│  D2~D5  ──├──┼── IN1~IN4 (步进 #0)
│  D6~D9  ──├──┼── IN1~IN4 (步进 #1)
│  D12    ───├──┼── 预留
│  D13    ───├──┼── LED (板载)
└─────────────────┘
```

> ⚠️ **供电注意**: 每块面板带 2 个步进时，Arduino 5V 可能供电不足。建议每块面板配外部 5V 电源并与 Arduino 共地；多板同时运行时要按总电流预留余量。

## 软件安装

### 1. 安装 Python 依赖

```bash
cd arduino-servo-voice-control
uv sync
```

### 2. 上传 Arduino 固件

```bash
# 打开 Arduino IDE
# 打开文件: servo_controller/servo_controller.ino
# 选择对应 Arduino 板型和串口
# 上传到每一块 Arduino Uno（多板时每块都烧录同一个固件）
```

## 运行模式

```bash
# 标准输入模式（默认）
uv run voice_controller.py

# 测试模式（无需 Arduino）
uv run voice_controller.py --test

# 文件批处理模式
uv run voice_controller.py --file tests/e2e/test_commands_english.txt

# 只使用 1 块 Arduino 面板（2 个步进）
uv run voice_controller.py --boards 1

# E2E 常用参数
uv run voice_controller.py --one-shot --no-feedback --status-json
```

参数补充（简要）：
- `--boards`：限制启用的 Arduino 面板数量；默认自动检测，最大 3 块。也可用环境变量 `ARDUINO_BOARD_COUNT` 设置。
- `--status-json`：每次执行后输出状态 JSON（E2E 读取）。
- `--no-feedback`：禁用 speak 输出。
- `--one-shot`：执行一条后退出。

## 英文命令格式

格式要点（忽略大小写）：
- 主体：`step 1|2|3...`、`step one|two|three...`，也兼容 `stepper two` 这类说法
- 动作：`rotate` / `turn` / `move` / `stop`
- rotate 方向：`clockwise` / `counterclockwise`（缺省 `clockwise`）
- move 方向：`forward` / `backward`（缺省 `forward`）
- rotate 数值：`N degrees`
- move 数值：`N steps` 或 `N degrees`
- 持续 move：必须显式带 `continuously`，例如 `move forward continuously`
- 数值支持阿拉伯数字与英文数字词（如 `15` / `fifteen`，`50` / `fifty`）
- 速度：`quickly`(16) / `slowly`(3)，`normal`(8)，缺省速度与 `normal` 一致，都是 8
- 运行中调速：`slow` / `slower`(3)，`normal`(8)，`fast` / `faster`(16)
- 速度短句支持 `step five faster`、`step five: move faster`、`step five. fast`
- 设备名前缀不能省略；例如单独输入 `fast`、`rotate counter clockwise fifty degree` 会被拒绝

示例：
- `step 1 rotate clockwise 20 degrees`
- `stepper two turn clockwise thirty degree`
- `step 2 rotate 50 degrees slowly`
- `step two rotate counterclockwise 15 degrees`
- `step two rotate counterclockwise fifteen degrees`
- `step four rotate fifty degrees`
- `step two move backward 50 degrees`
- `step four move forward 1000 steps`
- `step 2 move backward 100 steps`
- `step 2 move backward continuously`
- `step 2 move forward continuously quickly`
- `step three fast`
- `step five: move faster`
- `step five. fast`
- `step 2 stop`

## 中文命令格式（已恢复）

支持直接输入中文，也支持常见同音错字通过拼音归一化识别：

- `转到90度`
- `顺时针30度`
- `张飞顺时针旋转三十度`
- `赵云逆时针旋转二十度快速`
- `步进归零`
- `正转` / `反转` / `停止`
- `慢速` / `中速` / `快速`
- `粗调快速`
- `一号顺时针`
- `全部归零` / `汇报状态` / `所有停止`

当前中文回执示例：

- `电机5顺时针150度`
- `电机5逆时针150度`
- `电机1归零`

命名补充：

- 默认设备名：`张飞`、`赵云`、`前张飞`、`前赵云`、`右张飞`、`右赵云`
- 兼容编号称呼：`一号` 到 `六号`
- 兼容调试称呼：`粗调`、`细调`、`前粗调`、`前细调`、`右粗调`、`右细调`

## 串口协议 V5

### 命令格式

| 命令 | 格式 | 说明 |
|-----|------|------|
| T | `T,id,angle,speed` | 绝对角度（0-360°） |
| U | `U,id,angle,speed` | 顺时针相对角度 |
| V | `V,id,angle,speed` | 逆时针相对角度 |
| W | `W,id,0` | 归零 |
| X | `X,id,direction,speed` | 连续旋转（1=CW, 2=CCW） |
| Y | `Y,id,signed_steps,speed` | 按步数移动（正=forward, 负=backward） |
| C | `C,id,speed` | 设置速度（1-16） |
| Z | `Z,id,0` | 停止 |
| D | `D,angle` | 批量移动到指定角度，例如 `D,0`=全部归零，`D,90`=全部归位 |
| E | `E` | 查询所有状态 |
| F | `F` | 停止所有步进 |

### 响应格式

- `OKS,id,angle` - 步进命令成功
- `ALL,S0:a,S1:b` - 单块面板上的所有步进状态（Python 端会汇总多板结果）
- `ERR,XX` - 错误码
- `READY` - Arduino 初始化完成

说明：

- 对于角度/步数运动命令，Python 端会按当前角度估算合理结果；若回包角度明显不合理，会立即做一次 `E` 同步复核。
- 若同板另一电机有延迟回包，主控会先吸收该旧回包并更新缓存，不会把它误判为当前命令结果。

## 故障排查

- 如果出现 `设备 X 回包角度异常: 预期约 ...`，优先检查该板上的前一条长动作是否刚结束；当前版本已自动清理大多数延迟回包，但持续复现通常说明该板串口或该路电机通道仍不稳定。
- 如果看到 `execution failed` 且日志中的 `arduino_response` 为 `null`，通常表示该板在等待时间内没有给出有效 `OKS/ALL` 回包。
- 如果 `Step 5/6` 或 `Step 3/4` 偶发互相干扰，先确认它们是否共用同一块 Arduino；当前版本已按本地电机 ID 过滤同板旧回包。
- 如果主控提示执行成功但物理不转，说明串口链路已通，下一步应检查对应 ULN2003 驱动板、电机线序、供电和该板固件通道。

## 稳定映射

Step 编号与物理设备的对应关系由 `config/stepper_mapping.json` 持久化。程序首次启动时会自动创建该文件。

- 首次启动时会自动为检测到的板卡分配 slot。
- 后续重启优先复用同一 fingerprint 到同一 slot。
- 每个 slot 对应两个 step：
  - slot 0 => step 1 / step 2
  - slot 1 => step 3 / step 4
  - slot 2 => step 5 / step 6

## 项目结构

```
arduino-servo-voice-control/
├── voice_controller.py      # 主程序（stdin 文本控制入口）
├── src/
│   ├── test_framework/      # 指标与集成测试工具
│   └── ...
├── servo_controller/
│   └── servo_controller.ino # Arduino 固件（步进专用 V5）
├── tests/
│   ├── test_voice_controller_flow.py # 输入处理与执行分发的定向回归测试
│   ├── test_english_command_parse.py # 英文命令解析测试
│   ├── test_command_parse.py         # 英文命令解析矩阵测试
│   ├── test_stepper_parse.py         # 英文步进解析矩阵测试
│   ├── test_stepper_protocol.py    # 串口协议测试
│   ├── e2e/                        # 端到端命令与文本模式测试
│   └── integration/                # 集成与报表相关测试
├── generate_test_commands.py    # 测试命令生成器
├── analyze_log.py               # 离线日志分析工具
├── pyproject.toml
└── README.md
```

## 日志与分析

运行时日志保存在 `logs/` 目录（已加入 `.gitignore`）：

```bash
# 查看日志
python analyze_log.py logs/voice_controller_*.jsonl

# 导出报表
python analyze_log.py logs/voice_controller_*.jsonl --json report.json --csv report.csv
```

## 开发计划

- [x] Phase 1: 步进电机基础控制
- [x] Phase 2: 连续旋转 + 速度控制
- [x] Phase 3: 文本 stdin + 英文命令解析
- [x] Phase 4: 批处理 + 日志 + 分析工具
- [x] Phase 5: 稳定映射 + 回归测试迁移

## 许可证

MIT
