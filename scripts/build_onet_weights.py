#!/usr/bin/env python3
"""用 O*NET 知識評分推導職類→學科權重，並與手寫權重對照.

市場調查的目標是排出「先做哪幾科的大綱」的施工順序。決定那個順序的核心參數
就是職類→學科權重，而它原本完全是手寫的。這支用 O*NET 的實證知識評分重算一次，
兩份排序若一致，順序就可信；若不一致，就知道結論對假設有多敏感。

Usage:
    python scripts/build_onet_weights.py
"""

from __future__ import annotations

import argparse
import json
import logging
import re
import sys
import zipfile
from collections import defaultdict
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from content_farm.curriculum_map import (  # noqa: E402
    onet_knowledge,
    salary_data,
    subject_map,
)

logger = logging.getLogger("onet-weights")

_WAN = 10_000


def load_onet_importance(zip_path: Path) -> dict[str, dict[str, float]]:
    """SOC 6 碼（無連字號）→ {知識領域: 重要性}。同一 SOC 多筆取平均。"""
    accumulator: dict[str, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
    with zipfile.ZipFile(zip_path) as archive:
        name = next(n for n in archive.namelist() if n.endswith("Knowledge.txt"))
        with archive.open(name) as handle:
            header = handle.readline().decode("utf-8").rstrip("\n").split("\t")
            index = {column: position for position, column in enumerate(header)}
            for raw in handle:
                parts = raw.decode("utf-8").rstrip("\n").split("\t")
                if len(parts) <= index["Data Value"]:
                    continue
                if parts[index["Scale ID"]] != onet_knowledge.IMPORTANCE_SCALE_ID:
                    continue
                soc = parts[index["O*NET-SOC Code"]][:7].replace("-", "")[:6]
                element = parts[index["Element Name"]]
                try:
                    value = float(parts[index["Data Value"]])
                except ValueError:
                    continue
                accumulator[soc][element].append(value)

    return {
        soc: {element: sum(values) / len(values) for element, values in elements.items()}
        for soc, elements in accumulator.items()
    }


def build_soc_prefix_index(
    importance: dict[str, dict[str, float]]
) -> dict[str, list[str]]:
    """SOC 前綴 → 該前綴下的所有 O*NET 職業，供改編碼退階查詢。"""
    index: dict[str, list[str]] = defaultdict(list)
    for soc in importance:
        index[soc[:5]].append(soc)
        index[soc[:4]].append(soc)
    return index


def _match_soc(
    soc: str,
    importance: dict[str, dict[str, float]],
    prefix_index: dict[str, list[str]],
) -> dict[str, float] | None:
    """精確比對失敗時退到 broad / minor group 平均。"""
    for key in onet_knowledge.soc_lookup_keys(soc):
        if key in importance:
            return importance[key]
        candidates = prefix_index.get(key)
        if candidates:
            merged: dict[str, float] = defaultdict(float)
            for candidate in candidates:
                for element, value in importance[candidate].items():
                    merged[element] += value / len(candidates)
            return dict(merged)
    return None


def load_taiwan_codes(path: Path) -> dict[str, str]:
    """職類名稱 → 中華民國職業標準分類代碼（ISCO-08 相容）。"""
    items = json.loads(path.read_text(encoding="utf-8"))
    return {re.sub(r"\s+", "", name): code for code, name in items}


def main() -> int:
    parser = argparse.ArgumentParser(description="Derive subject weights from O*NET")
    parser.add_argument("--onet-zip", required=True, help="db_30_3_text.zip")
    parser.add_argument("--isco2soc", required=True, help="isco 3-digit -> [soc] JSON")
    parser.add_argument("--tw-codes", required=True, help="[[code, name], ...] JSON")
    parser.add_argument("--cache", default="data/curriculum_map/raw")
    parser.add_argument("--out-json", default="data/curriculum_map/onet_weights.json")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")

    importance = load_onet_importance(Path(args.onet_zip))
    isco2soc = json.loads(Path(args.isco2soc).read_text(encoding="utf-8"))
    codes = load_taiwan_codes(Path(args.tw_codes))
    occupations = salary_data.load_occupations(PROJECT_ROOT / args.cache)
    soc_index = build_soc_prefix_index(importance)
    logger.info("O*NET SOC 職業 %d 筆；ISCO 小類 %d 組", len(importance), len(isco2soc))

    derived: dict[str, dict[str, float]] = {}
    unmapped_shares: list[float] = []
    covered_payroll = 0.0
    total_payroll = 0.0
    no_code: list[str] = []
    no_soc: list[str] = []

    for occupation in occupations:
        payroll = occupation.headcount * occupation.annual_income_wan
        total_payroll += payroll
        key = re.sub(r"\s+", "", occupation.name)
        code = codes.get(key)
        isco_groups = onet_knowledge.resolve_isco_groups(code, occupation.name)
        if not isco_groups:
            no_code.append(occupation.name)
            continue

        soc_list = [soc for group in isco_groups for soc in isco2soc.get(group, [])]
        profiles = [
            profile
            for soc in soc_list
            for profile in (_match_soc(soc, importance, soc_index),)
            if profile
        ]
        if not profiles:
            no_soc.append(occupation.name)
            continue

        merged: dict[str, float] = defaultdict(float)
        for profile in profiles:
            for element, value in profile.items():
                merged[element] += value / len(profiles)

        weights = onet_knowledge.subject_weights_from_importance(dict(merged))
        if not weights:
            no_soc.append(occupation.name)
            continue
        derived[occupation.name] = weights
        unmapped_shares.append(onet_knowledge.unmapped_share(dict(merged)))
        covered_payroll += payroll

    coverage = covered_payroll / total_payroll * 100 if total_payroll else 0.0
    logger.info(
        "推導成功 %d/%d 職類，涵蓋 %.1f%% 的年薪資總額；無代碼 %d、無 SOC %d",
        len(derived), len(occupations), coverage, len(no_code), len(no_soc),
    )

    # 用兩套權重各跑一次學科排序
    def rank(weight_source) -> dict[str, float]:
        totals: dict[str, float] = defaultdict(float)
        for occupation in occupations:
            weights = weight_source(occupation.name)
            if not weights:
                continue
            payroll = (
                occupation.headcount
                * occupation.annual_income_wan
                * subject_map.strategic_multiplier(occupation.name)
            )
            for subject, weight in weights.items():
                totals[subject] += payroll * weight
        grand = sum(totals.values())
        return {s: v / grand * 100 for s, v in totals.items()} if grand else {}

    # 為求可比，兩套都只用 O*NET 有涵蓋的職類
    covered = set(derived)
    hand_rank = rank(lambda n: subject_map.subject_weights(n) if n in covered else {})
    onet_rank = rank(lambda n: derived.get(n, {}))

    subjects = sorted(set(hand_rank) | set(onet_rank), key=lambda s: -onet_rank.get(s, 0))
    comparison = [
        {
            "subject": subject,
            "hand_pct": round(hand_rank.get(subject, 0.0), 2),
            "onet_pct": round(onet_rank.get(subject, 0.0), 2),
            "delta_pp": round(onet_rank.get(subject, 0.0) - hand_rank.get(subject, 0.0), 2),
        }
        for subject in subjects
    ]

    hand_order = [s for s in sorted(hand_rank, key=lambda s: -hand_rank[s])]
    onet_order = [s for s in sorted(onet_rank, key=lambda s: -onet_rank[s])]
    top5_overlap = len(set(hand_order[:5]) & set(onet_order[:5]))

    report: dict[str, Any] = {
        "onet_version": onet_knowledge.ONET_VERSION,
        "crosswalk": onet_knowledge.CROSSWALK_SOURCE,
        "occupations_derived": len(derived),
        "occupations_total": len(occupations),
        "payroll_coverage_pct": round(coverage, 1),
        "mean_unmapped_knowledge_share_pct": (
            round(sum(unmapped_shares) / len(unmapped_shares) * 100, 1)
            if unmapped_shares
            else 0.0
        ),
        "hand_order": hand_order,
        "onet_order": onet_order,
        "top5_overlap": top5_overlap,
        "comparison": comparison,
        "derived_weights": derived,
        "caveats": [
            "O*NET 描述美國職業的知識需求，不是台灣的。",
            "對照表僅到 ISCO 3 位小類，同小類職類共用知識輪廓。",
            "管理、行政、客服、人資、銷售、媒體等知識領域沒有對應的中學學科，已排除；"
            "其占比另行回報。",
        ],
    }

    out = PROJECT_ROOT / args.out_json
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"\n涵蓋 {coverage:.1f}% 年薪資總額；"
          f"無對應學科的知識領域平均占 {report['mean_unmapped_knowledge_share_pct']}%")
    print(f"\n{'學科':<11}{'手寫權重':>10}{'O*NET':>10}{'差異':>10}")
    print("-" * 42)
    for row in comparison:
        print(f"{row['subject']:<11}{row['hand_pct']:>9.1f}%{row['onet_pct']:>9.1f}%"
              f"{row['delta_pp']:>+9.1f}pp")
    print(f"\n手寫排序 : {' > '.join(hand_order[:6])}")
    print(f"O*NET排序: {' > '.join(onet_order[:6])}")
    print(f"前五名重疊: {top5_overlap}/5")
    print(f"\njson -> {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
