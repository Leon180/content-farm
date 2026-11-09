"""Tests for narration number fact check against research.md."""

from __future__ import annotations

import pytest

from content_farm.script_gen.fact_check import (
    describe_mention,
    extract_numbers,
    find_unverified_numbers,
    parse_chinese_number,
)


class TestParseChineseNumber:
    @pytest.mark.parametrize(
        ("token", "expected"),
        [
            ("十", 10),
            ("十五", 15),
            ("二十", 20),
            ("三百零五", 305),
            ("兩千", 2000),
            ("一億三千九百萬", 139_000_000),
            ("五十九兆", 59e12),
            ("五十九兆八千億", 59.8e12),
            ("二千五百六十萬", 25_600_000),
            ("二零二零", 2020),
            ("一九八七", 1987),
            ("二〇二四", 2024),
            ("三點五", 3.5),
        ],
    )
    def test_parses(self, token: str, expected: float) -> None:
        assert parse_chinese_number(token) == pytest.approx(expected)

    def test_dangling_decimal_point_is_not_a_number(self) -> None:
        assert parse_chinese_number("一點") is None


class TestExtractNumbers:
    def test_chinese_and_arabic(self) -> None:
        values = [m.value for m in extract_numbers("一克五十九兆美元，1.56 克拉")]
        assert values == pytest.approx([1, 59e12, 1.56])

    def test_arabic_with_commas_and_unit(self) -> None:
        values = [m.value for m in extract_numbers("$59,800,000,000,000 與 5000萬")]
        assert values == pytest.approx([59.8e12, 5e7])

    def test_english_scale_words(self) -> None:
        values = [m.value for m in extract_numbers("costs $27 million per gram")]
        assert values == pytest.approx([27e6])

    def test_percent_phrase(self) -> None:
        values = [m.value for m in extract_numbers("百分之六十五的人")]
        assert values == pytest.approx([65])

    @pytest.mark.parametrize("text", ["萬一失敗", "千萬別忘了", "億萬富翁", "萬物"])
    def test_idioms_are_ignored(self, text: str) -> None:
        assert extract_numbers(text) == ()

    def test_mention_keeps_source_text_and_context(self) -> None:
        (mention,) = extract_numbers("全世界只有兩百座反應爐")
        assert mention.text == "兩百"
        assert "反應爐" in mention.context


class TestFindUnverifiedNumbers:
    RESEARCH = (
        "- 反物質 — 每克約五十九兆八千億美元\n"
        "- 一毫克每分鐘釋放一億三千九百萬個中子\n"
        "- 二零二零年關閉；1.56 克拉以 $4.2 million 成交\n"
    )

    def test_matching_numbers_pass(self) -> None:
        narrations = ["一克五十九兆美元", "每分鐘一億三千九百萬個中子", "二零二零年關閉"]
        assert find_unverified_numbers(narrations, self.RESEARCH) == ()

    def test_rounding_within_tolerance_passes(self) -> None:
        assert find_unverified_numbers(["大約六十兆美元"], self.RESEARCH) == ()

    def test_one_significant_figure_rounding_passes(self) -> None:
        research = "全球補品市場：2025 年 2,095 億美元"
        assert find_unverified_numbers(["補品市場達到兩千億美元"], research) == ()

    def test_unit_conversion_passes(self) -> None:
        assert find_unverified_numbers(["成交價四百二十萬美元"], self.RESEARCH) == ()

    def test_invented_number_is_flagged(self) -> None:
        (flagged,) = find_unverified_numbers(["一克可以買下三百個城市"], self.RESEARCH)
        assert flagged.text == "三百"

    def test_small_integers_are_rhetorical(self) -> None:
        narration = ["全世界只有兩座反應爐，前五大公司，一克"]
        assert find_unverified_numbers(narration, self.RESEARCH) == ()

    def test_small_decimals_are_checked(self) -> None:
        (flagged,) = find_unverified_numbers(["2.7 克拉"], self.RESEARCH)
        assert flagged.value == pytest.approx(2.7)

    def test_empty_research_flags_every_checkable_number(self) -> None:
        flagged = find_unverified_numbers(["五十九兆，一億三千九百萬"], "")
        assert [m.text for m in flagged] == ["五十九兆", "一億三千九百萬"]


def test_describe_mention_shows_number_and_context() -> None:
    *_, mention = extract_numbers("它運作一年，要燒超過一百萬美元的電")
    assert describe_mention(mention) == "一百萬 ← 「它運作一年，要燒超過一百萬美元的電」"
