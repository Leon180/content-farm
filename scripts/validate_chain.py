#!/usr/bin/env python3
"""學科地圖鏈的來源檢查 —— 沒有來源的節點不准進旁白.

這個頻道唯一不能失守的東西是信譽。地圖上每一個「這科通到那裡」的說法，
都必須有可查證的來源；LLM 生成的合理推測不算來源。

這支腳本把那條規則變成可執行的檢查：
  * 每個節點都要有 status
  * status=verified 必須附 source
  * status=needs_source 會被列出來，並在報告中標為「不得口播」
  * 每條連結的兩端都要存在，且 kind 必須申報是課綱明文還是數學前置

Usage:
    python scripts/validate_chain.py
    python scripts/validate_chain.py --chain data/curriculum_map/chains/pythagorean.json
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent

VALID_STATUS = {"verified", "needs_source"}
VALID_LINK_KINDS = {
    "curriculum_stated",  # 課綱明文寫出的銜接
    "prerequisite",       # 數學上的前置關係，非課綱明文
    "application",        # 通往現實應用，最需要外部佐證
}


def validate(chain: dict[str, Any]) -> tuple[list[str], list[str], dict[str, int]]:
    """回傳 (錯誤, 警告, 統計)。錯誤會讓檢查失敗。"""
    errors: list[str] = []
    warnings: list[str] = []

    nodes = chain.get("nodes", [])
    ids = {node.get("id") for node in nodes}
    if len(ids) != len(nodes):
        errors.append("節點 id 有重複")

    counts = {"verified": 0, "needs_source": 0}
    for node in nodes:
        node_id = node.get("id", "<無 id>")
        status = node.get("status")
        if status not in VALID_STATUS:
            errors.append(f"{node_id}: status 必須是 {VALID_STATUS}，實際為 {status!r}")
            continue
        counts[status] += 1
        if status == "verified" and not node.get("source"):
            errors.append(f"{node_id}: 標記 verified 卻沒有 source")
        if status == "needs_source":
            if not node.get("todo"):
                warnings.append(f"{node_id}: needs_source 但沒寫 todo，之後沒人知道要補什麼")

    for link in chain.get("links", []):
        source_id, target_id = link.get("from"), link.get("to")
        if source_id not in ids:
            errors.append(f"連結起點不存在：{source_id}")
        if target_id not in ids:
            errors.append(f"連結終點不存在：{target_id}")
        kind = link.get("kind")
        if kind not in VALID_LINK_KINDS:
            errors.append(f"{source_id}→{target_id}: kind 必須是 {VALID_LINK_KINDS}，實際為 {kind!r}")
        if kind == "prerequisite" and not link.get("note"):
            warnings.append(
                f"{source_id}→{target_id}: 標為數學前置關係但沒寫理由，讀者無從判斷是課綱還是你接的"
            )

    entry = chain.get("entry_node")
    if entry and entry not in ids:
        errors.append(f"entry_node {entry} 不在節點清單裡")

    return errors, warnings, counts


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate a curriculum-map chain")
    parser.add_argument("--chain", default="data/curriculum_map/chains/pythagorean.json")
    args = parser.parse_args()

    path = PROJECT_ROOT / args.chain
    chain = json.loads(path.read_text(encoding="utf-8"))
    errors, warnings, counts = validate(chain)

    print(f"\n鏈：{chain.get('title')}（{path.name}）")
    print(f"起點：{chain.get('entry_node')}　對象：{chain.get('audience')}")
    print(f"節點 {counts['verified'] + counts['needs_source']} 個 —— "
          f"已查證 {counts['verified']}、待補來源 {counts['needs_source']}")

    blocked = [n for n in chain.get("nodes", []) if n.get("status") == "needs_source"]
    if blocked:
        print("\n⛔ 以下節點尚未取得來源，不得寫進旁白：")
        for node in blocked:
            print(f"   {node['id']:<14} {node.get('label','')}")
            if node.get("todo"):
                print(f"      需要：{node['todo']}")

    for gap in chain.get("known_gaps", []):
        print(f"\n⚠ 已知缺口：{gap}")

    if warnings:
        print("\n提醒：")
        for warning in warnings:
            print(f"   {warning}")

    if errors:
        print("\n錯誤：")
        for error in errors:
            print(f"   {error}")
        return 1

    print("\n結構檢查通過。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
