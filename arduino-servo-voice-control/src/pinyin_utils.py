"""
拼音归一化工具 — 将中文语音输入转换为拼音后进行模糊匹配。

解决问题：
- "不禁归零" 与 "步进归零" 拼音相同 (bu jin gui ling)
- "部近玄转" 与 "步进旋转" 拼音相同 (bu jin xuan zhuan)
- 同音字替换在拼音层完全消失

命名配置由 voice_controller.py 传入，本模块不定义默认名称。
"""

import re
from typing import Optional
from difflib import SequenceMatcher

try:
    from pypinyin import pinyin, Style
except ImportError:
    pinyin = None
    Style = None


def to_pinyin(text: str, sep: str = " ") -> str:
    """
    将中文文本转换为拼音字符串。

    - 全部小写，空格分隔
    - 保留数字和英文原样
    - 标点、语气词丢弃
    """
    if not text:
        return ""

    # 标点和多余空格统一处理
    text = re.sub(r"[\uff0c\u3002\uff1f\uff01\u3001\uff1b\uff1a\u2018\u2019\u201c\u201d\s]+", " ", text)
    text = text.strip().lower()

    if pinyin is None:
        # fallback: 无 pypinyin 时返回原文本
        return text

    result = []
    digit_buffer = []

    for ch in text:
        if ch == " ":
            continue
        if ch.isdigit():
            digit_buffer.append(ch)
            continue
        if digit_buffer:
            result.append("".join(digit_buffer))
            digit_buffer = []
        if "\u4e00" <= ch <= "\u9fff":
            py = pinyin(ch, style=Style.NORMAL, heteronym=False, errors="ignore")
            if py:
                result.append(py[0][0])
        else:
            result.append(ch)

    if digit_buffer:
        result.append("".join(digit_buffer))

    return sep.join(result)


def pinyin_similarity(a: str, b: str) -> float:
    """计算两个拼音字符串的相似度 (0.0 ~ 1.0)"""
    a = a.strip()
    b = b.strip()
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    return SequenceMatcher(None, a, b).ratio()


def fuzzy_contains(text_pinyin: str, keyword_pinyin: str, threshold: float = 0.75) -> bool:
    """
    模糊包含检测：判断 keyword_pinyin 是否以一定相似度包含在 text_pinyin 中。

    策略：将 text 切成与 keyword 同长度的滑动窗口，分别计算相似度，
    取最高值与 threshold 比较。
    """
    text_tokens = text_pinyin.split()
    keyword_tokens = keyword_pinyin.split()

    if not keyword_tokens:
        return False

    kw_len = len(keyword_tokens)
    best = 0.0

    for i in range(len(text_tokens) - kw_len + 1):
        window = " ".join(text_tokens[i : i + kw_len])
        sim = pinyin_similarity(window, keyword_pinyin)
        if sim > best:
            best = sim

    return best >= threshold


def _best_window_match(
    text_tokens: list[str], keyword_pinyin: str, threshold: float = 0.8
) -> Optional[tuple[int, int, float]]:
    """在 token 序列上寻找与 keyword 最相似的窗口。

    Returns:
        (start_idx, end_idx, similarity) 或 None
    """
    kw_tokens = [t for t in keyword_pinyin.split() if t]
    if not kw_tokens or not text_tokens:
        return None

    k = len(kw_tokens)
    kw_text = " ".join(kw_tokens)
    best: Optional[tuple[int, int, float]] = None

    for i in range(len(text_tokens) - k + 1):
        seg = " ".join(text_tokens[i : i + k])
        sim = pinyin_similarity(seg, kw_text)
        if sim >= threshold:
            cur = (i, i + k - 1, sim)
            if best is None or sim > best[2]:
                best = cur

    return best


def _exact_window_match(text_tokens: list[str], keyword_pinyin: str) -> Optional[tuple[int, int, float]]:
    """在 token 序列上寻找与 keyword 完全一致的窗口。"""
    kw_tokens = [t for t in keyword_pinyin.split() if t]
    if not kw_tokens or not text_tokens:
        return None

    k = len(kw_tokens)
    for i in range(len(text_tokens) - k + 1):
        if text_tokens[i : i + k] == kw_tokens:
            return (i, i + k - 1, 1.0)

    return None


def extract_number(text_pinyin: str, default: int = 0) -> int:
    """从拼音文本中提取第一个数字。

    支持中文数字的拼音表达（如 "jiu shi" → 90），
    但为简化，先检查原始中文文本中的阿拉伯数字。
    """
    # 首先尝试直接匹配数字（拼音文本中数字保留原样）
    numbers = re.findall(r"\d+", text_pinyin)
    if numbers:
        return int(numbers[0])

    tokens = [t for t in text_pinyin.split() if t]
    if not tokens:
        return default

    digit_map = {
        "ling": 0,
        "yi": 1,
        "er": 2,
        "liang": 2,
        "san": 3,
        "si": 4,
        "wu": 5,
        "liu": 6,
        "qi": 7,
        "ba": 8,
        "jiu": 9,
    }
    unit_small = {"shi": 10, "bai": 100, "qian": 1000}
    unit_big = {"wan": 10000, "yi": 100000000}

    numeral_tokens = set(digit_map) | set(unit_small) | set(unit_big)

    def parse_cn_num(seg: list[str]) -> Optional[int]:
        total = 0
        section = 0
        number = 0
        seen = False

        for tok in seg:
            if tok in digit_map:
                number = digit_map[tok]
                seen = True
            elif tok in unit_small:
                unit = unit_small[tok]
                if number == 0:
                    number = 1
                section += number * unit
                number = 0
                seen = True
            elif tok in unit_big:
                unit = unit_big[tok]
                section += number
                if section == 0:
                    section = 1
                total += section * unit
                section = 0
                number = 0
                seen = True
            else:
                return None

        if not seen:
            return None
        return total + section + number

    # 收集所有中文数字片段
    candidates: list[tuple[int, int, int]] = []  # (start_idx, end_idx, value)
    start = None
    for i, tok in enumerate(tokens):
        if tok in numeral_tokens:
            if start is None:
                start = i
        else:
            if start is not None:
                val = parse_cn_num(tokens[start:i])
                if val is not None:
                    candidates.append((start, i - 1, val))
                start = None
    if start is not None:
        val = parse_cn_num(tokens[start:])
        if val is not None:
            candidates.append((start, len(tokens) - 1, val))

    if not candidates:
        return default

    # 优先取“度(du)”前最近的数字片段（例如：一号顺时针五度 -> 5）
    if "du" in tokens:
        du_idx = tokens.index("du")
        before_du = [c for c in candidates if c[1] < du_idx]
        if before_du:
            _, _, value = max(before_du, key=lambda c: c[1])
            return value

    # 否则回退为最后一个数字片段
    return candidates[-1][2]


class StepperCommandMatcher:
    """
    步进电机指令模糊匹配器。

    支持可配置的设备命名，命名由外部传入，本类不再内置默认值。
    """

    SLOW_SPEED = 3
    NORMAL_SPEED = 8
    FAST_SPEED = 16
    DEFAULT_SPEED = NORMAL_SPEED

    # 命令模式：(拼音关键词, action, 需要角度, 需要速度, 默认值)
    PATTERNS = [
        # 绝对角度
        ("zhuan dao", "T", True, True, None),
        ("ding wei", "T", True, True, None),
        # 相对顺时针
        ("shun shi zhen", "U", True, True, None),
        ("xiang you", "U", True, True, None),
        # 相对逆时针
        ("ni shi zhen", "V", True, True, None),
        ("ji shi zhen", "V", True, True, None),
        ("yi shi zhen", "V", True, True, None),
        ("lei shi zhen", "V", True, True, None),
        ("li shi zhen", "V", True, True, None),
        ("xiang zuo", "V", True, True, None),
        # 连续正转
        ("zheng zhuan", "X", False, True, 1),
        # 连续反转
        ("fan zhuan", "X", False, True, 2),
        # 连续旋转（无方向时默认正转）
        ("xuan zhuan", "X", False, True, 1),
        ("lian xu xuan zhuan", "X", False, True, 1),
        # 停止
        ("ting zhi", "Z", False, False, 0),
        # 归零
        ("gui ling", "W", False, False, 0),
        ("hui ling", "W", False, False, 0),
        # 设速度
        ("man su", "C", False, False, SLOW_SPEED),
        ("zhong su", "C", False, False, NORMAL_SPEED),
        ("kuai su", "C", False, False, FAST_SPEED),
    ]

    # 批量命令
    BATCH_PATTERNS = [
        ("quan bu gui ling", "D", 0, "全部归零"),
        ("quan bu gui wei", "D", 90, "全部归位"),
        ("suo you gui ling", "D", 0, "全部归零"),
        ("hui bao zhuang tai", "E", None, "查询状态"),
        ("suo you ting zhi", "F", None, "全部停止"),
    ]

    def __init__(self, stepper_names: dict, stepper_aliases: Optional[dict] = None):
        """
        Args:
            stepper_names: 步进命名映射，如 {0: "粗调", 1: "细调"}
                           必须传入，不再内置默认值。
            stepper_aliases: 可选别名映射，如 {1: ["照云"], 5: ["右照云"]}
        """
        if not stepper_names:
            raise ValueError("stepper_names 不能为空，请从 voice_controller.STEPPER_NAMES 传入")
        self.stepper_names = dict(stepper_names)
        self.stepper_ids = sorted(self.stepper_names.keys())
        raw_aliases = stepper_aliases or {}
        self.stepper_aliases = {
            dev_id: [alias for alias in raw_aliases.get(dev_id, []) if alias]
            for dev_id in self.stepper_ids
        }

        # 预计算名称的拼音，用于快速匹配
        self._name_pinyins = {}
        for dev_id, name in self.stepper_names.items():
            self._name_pinyins[dev_id] = to_pinyin(name)

        self._alias_pinyins = {}
        for dev_id in self.stepper_ids:
            aliases = self.stepper_aliases.get(dev_id, [])
            self._alias_pinyins[dev_id] = [to_pinyin(alias) for alias in aliases]

        # 也包含默认编号呼称和常见“第X电机”口语化叫法
        default_id_names = ["一号", "二号", "三号", "四号", "五号", "六号"]
        default_cardinals = ["一", "二", "三", "四", "五", "六"]
        default_ordinals = ["第一", "第二", "第三", "第四", "第五", "第六"]
        default_digits = ["1", "2", "3", "4", "5", "6"]
        self._id_pinyins = {}
        for dev_id in self.stepper_ids:
            if dev_id < len(default_id_names):
                variants = [
                    default_id_names[dev_id],
                    f"电机{default_cardinals[dev_id]}",
                    f"{default_cardinals[dev_id]}电机",
                    f"{default_id_names[dev_id]}电机",
                    f"电机{default_id_names[dev_id]}",
                    f"电机{default_ordinals[dev_id]}",
                    f"电机{default_digits[dev_id]}",
                    default_ordinals[dev_id],
                    f"{default_ordinals[dev_id]}电机",
                    f"第{default_digits[dev_id]}电机",
                    f"{default_digits[dev_id]}号电机",
                    f"电机{default_digits[dev_id]}",
                ]
            else:
                number = str(dev_id + 1)
                variants = [
                    f"{number}号",
                    f"{number}号电机",
                    f"电机{number}",
                    f"第{number}电机",
                ]

            unique_variants = []
            seen_variants = set()
            for variant in variants:
                pinyin_variant = to_pinyin(variant)
                if pinyin_variant and pinyin_variant not in seen_variants:
                    unique_variants.append(pinyin_variant)
                    seen_variants.add(pinyin_variant)
            self._id_pinyins[dev_id] = unique_variants

        # 各设备的当前速度和方向（由 voice_controller 更新）
        self.current_speeds = {dev_id: self.DEFAULT_SPEED for dev_id in self.stepper_ids}
        self.current_dirs = {dev_id: 1 for dev_id in self.stepper_ids}  # 1=CW, 2=CCW

    def _find_device_window(self, text_tokens: list[str]) -> tuple[Optional[int], Optional[tuple[int, int]]]:
        """定位设备提及窗口，返回 (device_id, window)。"""
        best_id: Optional[int] = None
        best_window = None
        best_score = 0.0
        best_kw_len = 0

        def update_best(dev_id: int, hit: Optional[tuple[int, int, float]]):
            nonlocal best_id, best_window, best_score, best_kw_len
            if not hit:
                return
            kw_len = hit[1] - hit[0] + 1
            if hit[2] > best_score or (hit[2] == best_score and kw_len > best_kw_len):
                best_score = hit[2]
                best_kw_len = kw_len
                best_id = dev_id
                best_window = (hit[0], hit[1])

        # 自定义名称优先
        for dev_id, name_py in self._name_pinyins.items():
            update_best(dev_id, _best_window_match(text_tokens, name_py, threshold=0.8))

            for alias_py in self._alias_pinyins.get(dev_id, []):
                update_best(dev_id, _best_window_match(text_tokens, alias_py, threshold=0.8))

        # 编号称呼作为补充。这里不做模糊匹配，避免把“右号电机”之类噪声错判成具体编号。
        for dev_id, id_pinyins in self._id_pinyins.items():
            for id_py in id_pinyins:
                hit = _exact_window_match(text_tokens, id_py)
                if hit and hit[2] > best_score:
                    best_score = hit[2]
                    best_id = dev_id
                    best_window = (hit[0], hit[1])

        return best_id, best_window

    def _looks_like_device_reference(self, text_tokens: list[str]) -> bool:
        """判断文本是否明显在尝试指定某个设备。"""
        text_py = " ".join(text_tokens)

        if "dian ji" in text_py:
            return True

        device_hint_tokens = {
            "hao",
            "di",
            "qian",
            "you",
            "zuo",
            "zhang",
            "zhao",
            "cu",
            "xi",
        }
        return any(token in device_hint_tokens for token in text_tokens)

    def _find_action_window(self, text_tokens: list[str]) -> Optional[tuple[tuple, tuple[int, int]]]:
        """定位动作窗口，返回 ((pattern_tuple), (start, end))。"""
        best_pattern = None
        best_window = None
        best_score = 0.0
        best_kw_len = 0

        for pattern in self.PATTERNS:
            kw_py, action, needs_angle, needs_speed, default_value = pattern
            hit = _best_window_match(text_tokens, kw_py, threshold=0.78)
            if not hit:
                continue
            kw_len = len(kw_py.split())
            score = hit[2]
            if (
                score > best_score
                or (score == best_score and kw_len > best_kw_len)
            ):
                best_score = score
                best_kw_len = kw_len
                best_pattern = (kw_py, action, needs_angle, needs_speed, default_value)
                best_window = (hit[0], hit[1])

        if best_pattern is None or best_window is None:
            return None
        return best_pattern, best_window

    def _extract_speed_from_tokens(self, text_tokens: list[str]) -> Optional[int]:
        """在窗口 token 中提取速度。返回 None 表示未检测到。"""
        text_py = " ".join(text_tokens)
        for kw_py, speed in self.SPEED_KEYWORDS.items():
            if fuzzy_contains(text_py, kw_py, threshold=0.85):
                return speed
        return None

    def _build_value_window(
        self,
        text_tokens: list[str],
        action_window: tuple[int, int],
        device_window: Optional[tuple[int, int]],
    ) -> str:
        """构建参数提取窗口：以动作为中心，附带邻近设备窗口。"""
        a_start, a_end = action_window
        start = max(0, a_start - 2)
        end = min(len(text_tokens) - 1, a_end + 6)

        if device_window is not None:
            d_start, d_end = device_window
            # 当设备提及紧邻动作附近时，扩展窗口避免漏掉“二号顺时针三十度”这类表达
            if abs(d_start - a_start) <= 4 or abs(d_end - a_end) <= 4:
                start = min(start, max(0, d_start - 1))
                end = max(end, min(len(text_tokens) - 1, d_end + 3))

        return " ".join(text_tokens[start : end + 1])

    def _extract_angle_value(self, value_window_py: str) -> tuple[int, str]:
        """在参数窗口中提取数值与单位。

        Returns:
            (value, unit)，unit in {"degree", "step", "turn"}
        """
        value = extract_number(value_window_py, default=0)
        tokens = value_window_py.split()

        unit = "degree"
        if "bu" in tokens:
            unit = "step"
        elif "quan" in tokens:
            unit = "turn"

        if value > 0 and unit == "turn" and "du" not in tokens:
            value *= 360

        return value, unit

    def _extract_device_id(self, text_pinyin: str) -> int:
        """从拼音文本中提取设备 ID。

        优先匹配自定义名称，再匹配默认编号。
        """
        best_id = 0
        best_sim = 0.0

        # 检查自定义名称
        for dev_id, name_py in self._name_pinyins.items():
            sim = pinyin_similarity(text_pinyin, name_py)
            # 也检查是否包含
            if fuzzy_contains(text_pinyin, name_py, threshold=0.85):
                return dev_id
            if sim > best_sim and sim > 0.5:
                best_sim = sim
                best_id = dev_id

            for alias_py in self._alias_pinyins.get(dev_id, []):
                sim = pinyin_similarity(text_pinyin, alias_py)
                if fuzzy_contains(text_pinyin, alias_py, threshold=0.85):
                    return dev_id
                if sim > best_sim and sim > 0.5:
                    best_sim = sim
                    best_id = dev_id

        # 检查编号称呼
        for dev_id, id_pinyins in self._id_pinyins.items():
            for id_py in id_pinyins:
                if fuzzy_contains(text_pinyin, id_py, threshold=0.85):
                    return dev_id
                sim = pinyin_similarity(text_pinyin, id_py)
                if sim > best_sim and sim > 0.5:
                    best_sim = sim
                    best_id = dev_id

        return best_id

    # 速度关键词
    SPEED_KEYWORDS = {
        "man su": SLOW_SPEED,
        "zhong su": NORMAL_SPEED,
        "kuai su": FAST_SPEED,
    }

    SINGLE_SPEED_KEYWORDS = {
        "man": SLOW_SPEED,
        "zhong": NORMAL_SPEED,
        "kuai": FAST_SPEED,
    }

    NUMERAL_TOKENS = {
        "ling",
        "yi",
        "er",
        "liang",
        "san",
        "si",
        "wu",
        "liu",
        "qi",
        "ba",
        "jiu",
        "shi",
        "bai",
        "qian",
        "wan",
    }

    VALUE_CONTEXT_TOKENS = {"du", "bu", "quan", "ban"}

    IMPLICIT_DEVICE_PREFIX_TOKENS = {
        "qing",
        "bang",
        "wo",
        "gei",
        "ba",
        "yi",
        "xia",
        "ma",
        "fan",
    }

    def _extract_speed(self, text_pinyin: str) -> Optional[int]:
        """从拼音文本中提取速度。返回 None 表示未检测到速度词。"""
        for kw_py, speed in self.SPEED_KEYWORDS.items():
            if fuzzy_contains(text_pinyin, kw_py, threshold=0.85):
                return speed

        tokens = [t for t in text_pinyin.split() if t]
        if len(tokens) <= 2:
            for kw_py, speed in self.SINGLE_SPEED_KEYWORDS.items():
                if kw_py in tokens:
                    return speed
        return None

    def _allows_implicit_default_device(self, text_tokens: list[str], action_window: tuple[int, int]) -> bool:
        prefix_tokens = text_tokens[: action_window[0]]
        if not prefix_tokens:
            return True

        if not any(token in self.NUMERAL_TOKENS for token in prefix_tokens):
            return True

        allowed_tokens = (
            self.NUMERAL_TOKENS
            | self.VALUE_CONTEXT_TOKENS
            | self.IMPLICIT_DEVICE_PREFIX_TOKENS
        )
        return all(token in allowed_tokens for token in prefix_tokens)

    def _format_device_label(self, device_id: int) -> str:
        return f"电机{device_id + 1}"

    def match(self, text: str) -> Optional[tuple]:
        """
        解析文本指令，返回 (cmd_str, desc, device_id, device_type, speed)。

        device_type 固定为 "stepper"，批量命令为 "batch"。
        """
        # 先转为拼音
        py = to_pinyin(text)
        py_tokens = [t for t in py.split() if t]
        if not py_tokens:
            return None

        # 1. 检查批量命令
        for kw_py, action, value, desc in self.BATCH_PATTERNS:
            if fuzzy_contains(py, kw_py, threshold=0.85):
                if value is not None:
                    return (f"{action},{value}", desc, -1, "batch", None)
                return (action, desc, -1, "batch", None)

        # 2. 提取设备窗口/ID
        device_id, device_window = self._find_device_window(py_tokens)

        # 3. 匹配动作窗口
        action_hit = self._find_action_window(py_tokens)
        if action_hit is None:
            return None

        best_pattern, action_window = action_hit
        _, action, needs_angle, needs_speed, default_value = best_pattern

        if device_id is None:
            if self._looks_like_device_reference(py_tokens):
                return None
            if not self._allows_implicit_default_device(py_tokens, action_window):
                return None
            device_id = 0

        device_label = self._format_device_label(device_id)

        # 4. 先按窗口提取参数
        value_window_py = self._build_value_window(py_tokens, action_window, device_window)
        angle, angle_unit = self._extract_angle_value(value_window_py)

        # 速度：优先在动作窗口附近识别，未命中再退回全文
        explicit_speed = self._extract_speed_from_tokens(value_window_py.split())
        if explicit_speed is None:
            explicit_speed = self._extract_speed(py)
        if explicit_speed is not None:
            self.current_speeds[device_id] = explicit_speed
        speed = self.current_speeds.get(device_id, self.DEFAULT_SPEED)

        # 5. 构建命令
        if action == "X":
            # 方向：优先动作窗口，其次全文；仍保留记忆值
            action_tokens = value_window_py.split()
            if "fan" in action_tokens or "ni" in action_tokens:
                self.current_dirs[device_id] = 2
            elif "zheng" in action_tokens or "shun" in action_tokens:
                self.current_dirs[device_id] = 1
            elif "fan" in py or "ni" in py:
                self.current_dirs[device_id] = 2
            elif "zheng" in py or "shun" in py:
                self.current_dirs[device_id] = 1
            elif default_value in (1, 2):
                self.current_dirs[device_id] = default_value

            direction = self.current_dirs.get(device_id, default_value or 1)

            # 带显式角度/步数的“旋转”更像相对运动，而不是无限连续旋转。
            if angle > 0:
                relative_action = "V" if direction == 2 else "U"
                cmd_str = f"{relative_action},{device_id},{angle},{speed}"
                unit_suffix = "步" if angle_unit == "step" else "度"
                dir_desc = "逆时针" if direction == 2 else "顺时针"
                desc = f"{device_label}{dir_desc}{angle}{unit_suffix}"
                return (cmd_str, desc, device_id, "stepper", speed)

            cmd_str = f"{action},{device_id},{direction},{speed}"
            dir_desc = "正转" if direction == 1 else "反转"
            desc = f"{device_label}{dir_desc}"
        elif action == "C":
            value = explicit_speed if explicit_speed is not None else (
                default_value if default_value is not None else self.DEFAULT_SPEED
            )
            cmd_str = f"{action},{device_id},{value}"
            spd_desc = {
                self.SLOW_SPEED: "慢速",
                self.NORMAL_SPEED: "中速",
                self.FAST_SPEED: "快速",
            }.get(value, str(value))
            desc = f"{device_label}设为{spd_desc}"
        elif action in ("W", "Z"):
            cmd_str = f"{action},{device_id},0"
            desc = f"{device_label}归零" if action == "W" else f"{device_label}已停止"
        elif needs_angle:
            if action in ("U", "V") and angle <= 0:
                angle = 10
            cmd_str = f"{action},{device_id},{angle},{speed}"
            unit_suffix = "步" if angle_unit == "step" else "度"
            action_desc = {
                "T": f"转到{angle}{unit_suffix}",
                "U": f"顺时针{angle}{unit_suffix}",
                "V": f"逆时针{angle}{unit_suffix}",
            }.get(action, action)
            desc = f"{device_label}{action_desc}"
        else:
            cmd_str = f"{action},{device_id},0"
            desc = f"{device_label}执行{action}"

        return (cmd_str, desc, device_id, "stepper", speed if needs_speed else None)
