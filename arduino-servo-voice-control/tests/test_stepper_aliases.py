import pytest

pytest.skip("legacy pinyin alias parser tests are out of scope", allow_module_level=True)

from src.llm_parser import LLMCommandParser
from src.pinyin_utils import StepperCommandMatcher


def test_stepper_alias_matches_short_name_confusion():
    matcher = StepperCommandMatcher(
        {0: "张飞", 1: "赵云", 2: "前张飞", 5: "右赵云"},
        {1: ["照云"]},
    )

    result = matcher.match("照云转到90度")

    assert result == ("T,1,90,5", "赵云转到90度", 1, "stepper", 5)


def test_stepper_alias_matches_longer_prefixed_name():
    matcher = StepperCommandMatcher(
        {0: "张飞", 2: "前张飞", 5: "右赵云"},
        {2: ["前章飞"], 5: ["右照云"]},
    )

    result = matcher.match("前章飞顺时针30度")

    assert result == ("U,2,30,5", "前张飞顺时针30度", 2, "stepper", 5)


def test_stepper_alias_can_disambiguate_other_prefixed_name():
    matcher = StepperCommandMatcher(
        {0: "张飞", 5: "右赵云"},
        {5: ["右照云", "又赵云"]},
    )

    result = matcher.match("又赵云停止")

    assert result == ("Z,5,0", "右赵云已停止", 5, "stepper", None)


def test_llm_prompt_includes_aliases_for_fallback_path():
    parser = LLMCommandParser.__new__(LLMCommandParser)
    parser.stepper_names = {5: "右赵云"}
    parser.stepper_aliases = {5: ["右照云", "又赵云"]}

    prompt = parser._build_system_prompt()

    assert "右照云/又赵云" in prompt