#!/usr/bin/env python3
"""影片稿的事實核對 —— 旁白裡出現未登記的數字就中止.

跟 validate_chain.py 同一套邏輯，換到旁白層：稿子裡每一個數字都必須在
對應的 facts 檔登記並附來源。這擋掉的不是惡意造假，是更常見的那種
——寫稿寫順了，順手多加一個看起來合理的數字。

同時回報旁白字數與各語速下的預估長度，因為 8:00 是 YouTube 中插廣告門檻。

Usage:
    python scripts/validate_script_facts.py --script docs/curriculum-map/video-01-script.md \
        --facts data/curriculum_map/scripts/video-01-facts.json
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent

# 旁白行以「> 」開頭；其餘（引用標註、畫面說明、設計註記）不計入檢查。
NARRATION_PREFIX = "> "

# 語速區間：中文知識型旁白的合理範圍
SPEECH_RATES = (170, 190, 210)
MIDROLL_THRESHOLD_SECONDS = 8 * 60


def narration_lines(markdown: str) -> list[str]:
    return [
        line[len(NARRATION_PREFIX):].strip()
        for line in markdown.splitlines()
        if line.startswith(NARRATION_PREFIX)
    ]


def extract_numbers(text: str) -> list[str]:
    """抓阿拉伯數字（含小數與千分位）。中文數字不抓，因為多為修辭而非統計。"""
    return re.findall(r"\d+(?:\.\d+)?", text.replace(",", ""))


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate script facts")
    parser.add_argument("--script", required=True)
    parser.add_argument("--facts", required=True)
    args = parser.parse_args()

    script_path = PROJECT_ROOT / args.script
    facts = json.loads((PROJECT_ROOT / args.facts).read_text(encoding="utf-8"))
    markdown = script_path.read_text(encoding="utf-8")

    lines = narration_lines(markdown)
    body = "".join(lines)
    chinese_chars = len(re.findall(r"[一-鿿]", body))

    registered: set[str] = set(facts.get("allowed_bare_numbers", []))
    for claim in facts["claims"]:
        registered.update(claim.get("numbers", []))

    unregistered: list[tuple[str, str]] = []
    for line in lines:
        for number in extract_numbers(line):
            if number not in registered:
                unregistered.append((number, line[:60]))

    unverified = [c for c in facts["claims"] if c.get("status") != "verified"]

    print(f"\n稿件：{facts['title']}（{script_path.name}）")
    print(f"旁白 {len(lines)} 行、中文 {chinese_chars} 字")
    print(f"登記事實 {len(facts['claims'])} 條 —— 已查證 {len(facts['claims']) - len(unverified)}")

    print("\n預估長度：")
    passes_threshold = False
    for rate in SPEECH_RATES:
        seconds = chinese_chars / rate * 60
        mark = "✓ 過 8:00" if seconds >= MIDROLL_THRESHOLD_SECONDS else "✗ 未達 8:00"
        passes_threshold = passes_threshold or seconds >= MIDROLL_THRESHOLD_SECONDS
        print(f"  {rate} 字/分 → {int(seconds // 60)}:{int(seconds % 60):02d}  {mark}")
    if not passes_threshold:
        print("  ⚠ 所有語速都低於中插廣告門檻，需加內容或整體放慢")

    if facts.get("banned_claims"):
        print("\n錄音前確認以下事項未被違反：")
        for banned in facts["banned_claims"]:
            print(f"  · {banned}")

    failed = False
    if unverified:
        failed = True
        print("\n⛔ 未查證的事實：")
        for claim in unverified:
            print(f"   {claim['id']}: {claim['statement'][:60]}")

    if unregistered:
        failed = True
        print("\n⛔ 旁白出現未登記的數字：")
        for number, context in unregistered:
            print(f"   {number}  ←  「{context}…」")
        print("   每個數字都要在 facts 檔登記並附來源，或加進 allowed_bare_numbers。")

    if failed:
        return 1
    print("\n事實核對通過。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
