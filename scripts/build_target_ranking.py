#!/usr/bin/env python3
"""Track A — rank school subjects by the economic opportunity they underpin.

Metric: for each 職類, total annual payroll = headcount × annual income. That is
literally the size of the economic activity the occupation represents. Each
occupation's payroll is then distributed across the school subjects that feed it,
with a bonus for 五大信賴產業 occupations.

Usage:
    python scripts/build_target_ranking.py
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from content_farm.curriculum_map import salary_data, subject_map, weights  # noqa: E402

logger = logging.getLogger("target-ranking")

_WAN = 10_000


_STRATEGIC_MIN_SHARE = 0.02  # 貢獻低於 2% 的產業不列，否則每科都會亮滿五個


def _significant_industries(
    contributions: list[dict[str, Any]], subject_payroll: float
) -> list[str]:
    """只列出對該學科貢獻達門檻的信賴產業。"""
    if not subject_payroll:
        return []
    by_industry: dict[str, float] = defaultdict(float)
    for item in contributions:
        industry = item["strategic_industry"]
        if industry:
            by_industry[industry] += item["contribution_wan"]
    return sorted(
        industry
        for industry, amount in by_industry.items()
        if amount / subject_payroll >= _STRATEGIC_MIN_SHARE
    )


def build_ranking(
    occupations: tuple[salary_data.Occupation, ...],
    resolver: weights.WeightResolver,
) -> dict[str, Any]:
    """Distribute each occupation's payroll across the subjects that feed it."""
    subject_payroll: dict[str, float] = defaultdict(float)
    subject_headcount: dict[str, float] = defaultdict(float)
    subject_income_weight: dict[str, float] = defaultdict(float)
    subject_occupations: dict[str, list[dict[str, Any]]] = defaultdict(list)

    unmapped: list[str] = []
    total_payroll = 0.0

    for occupation in occupations:
        subject_weights = resolver.weights_for(occupation.name)
        if not subject_weights:
            unmapped.append(occupation.name)
            continue

        multiplier = subject_map.strategic_multiplier(occupation.name)
        payroll_wan = occupation.headcount * occupation.annual_income_wan
        weighted_payroll = payroll_wan * multiplier
        total_payroll += weighted_payroll

        for subject, weight in subject_weights.items():
            subject_payroll[subject] += weighted_payroll * weight
            subject_headcount[subject] += occupation.headcount * weight
            subject_income_weight[subject] += (
                occupation.annual_income_wan * occupation.headcount * weight
            )
            subject_occupations[subject].append(
                {
                    "name": occupation.name,
                    "weight": weight,
                    "headcount": occupation.headcount,
                    "annual_income_wan": occupation.annual_income_wan,
                    "strategic_industry": subject_map.strategic_industry(occupation.name),
                    "contribution_wan": weighted_payroll * weight,
                }
            )

    ranking: list[dict[str, Any]] = []
    for subject, payroll in sorted(subject_payroll.items(), key=lambda kv: -kv[1]):
        headcount = subject_headcount[subject]
        top = sorted(
            subject_occupations[subject], key=lambda o: -o["contribution_wan"]
        )[:6]
        ranking.append(
            {
                "subject": subject,
                "payroll_wan": round(payroll, 1),
                "payroll_share": round(payroll / total_payroll, 4) if total_payroll else 0.0,
                "weighted_headcount": round(headcount),
                "avg_annual_income_wan": (
                    round(subject_income_weight[subject] / headcount, 1) if headcount else 0.0
                ),
                # O*NET 權重會把每個職類攤到很多學科，若只看「有沒有碰到」，
                # 五大信賴產業會在每一科都亮燈而失去鑑別力。改看實際貢獻占比。
                "strategic_occupations": _significant_industries(
                    subject_occupations[subject], payroll
                ),
                "strategic_share_pct": round(
                    sum(
                        o["contribution_wan"]
                        for o in subject_occupations[subject]
                        if o["strategic_industry"]
                    )
                    / payroll
                    * 100,
                    1,
                )
                if payroll
                else 0.0,
                "top_occupations": top,
            }
        )

    return {
        "source": {
            "dataset": "勞動部 114年職類別薪資調查 表3",
            "url": salary_data.SURVEY_TABLE_URL,
            "reference_period": "受僱人數與經常性薪資為114年7月；全年薪資所得為113年",
        },
        "metric": "payroll_wan = Σ(headcount × annual_income_wan × strategic_multiplier × subject_weight)",
        "strategic_bonus": "五大信賴產業職類 ×1.35",
        "occupations_parsed": len(occupations),
        "occupations_mapped": len(occupations) - len(unmapped),
        "unmapped_sample": unmapped[:20],
        "total_payroll_wan": round(total_payroll, 1),
        "ranking": ranking,
    }


def render_markdown(report: dict[str, Any]) -> str:
    lines = [
        "# Track A — 優先學科排序表",
        "",
        f"**資料來源**：{report['source']['dataset']}　({report['source']['reference_period']})",
        "",
        f"**指標**：`{report['metric']}`",
        "",
        f"職類解析 {report['occupations_parsed']} 筆，成功對應學科 {report['occupations_mapped']} 筆。",
        "",
        "| # | 學科 | 支撐年薪資總額(億元) | 佔比 | 加權人數 | 平均年薪(萬) | 戰略產業 |",
        "|---|------|------------------|------|---------|------------|---------|",
    ]
    for index, row in enumerate(report["ranking"], start=1):
        strategic = "、".join(row["strategic_occupations"]) or "—"
        lines.append(
            f"| {index} | {row['subject']} | {row['payroll_wan'] / _WAN:,.0f} | "
            f"{row['payroll_share'] * 100:.1f}% | {row['weighted_headcount']:,} | "
            f"{row['avg_annual_income_wan']:.1f} | {strategic} |"
        )

    lines += ["", "## 各學科的主要支撐職類", ""]
    for row in report["ranking"][:6]:
        lines.append(f"### {row['subject']}")
        lines.append("")
        lines.append("| 職類 | 學科權重 | 人數 | 年薪(萬) | 戰略產業 |")
        lines.append("|------|---------|------|---------|---------|")
        for occupation in row["top_occupations"]:
            lines.append(
                f"| {occupation['name']} | {occupation['weight']:.2f} | "
                f"{occupation['headcount']:,} | {occupation['annual_income_wan']:.1f} | "
                f"{occupation['strategic_industry'] or '—'} |"
            )
        lines.append("")
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description="Build the subject priority ranking")
    parser.add_argument("--cache", default="data/curriculum_map/raw")
    parser.add_argument("--out-json", default="data/curriculum_map/target_ranking.json")
    parser.add_argument("--out-md", default="docs/curriculum-map/target-ranking.md")
    parser.add_argument(
        "--weights",
        choices=[s.value for s in weights.WeightSource],
        default=weights.WeightSource.ONET.value,
        help="職類→學科權重來源：onet=O*NET 優先手寫回退（預設）、hand=全部手寫",
    )
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")

    resolver = weights.WeightResolver.load(
        weights.WeightSource(args.weights), PROJECT_ROOT / "data/curriculum_map/onet_weights.json"
    )
    occupations = salary_data.load_occupations(PROJECT_ROOT / args.cache)
    report = build_ranking(occupations, resolver)
    report["weight_source"] = resolver.describe()

    json_path = PROJECT_ROOT / args.out_json
    json_path.parent.mkdir(parents=True, exist_ok=True)
    json_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    md_path = PROJECT_ROOT / args.out_md
    md_path.parent.mkdir(parents=True, exist_ok=True)
    md_path.write_text(render_markdown(report), encoding="utf-8")

    print(f"\n{'#':>2}  {'學科':<12} {'年薪資總額(億)':>14} {'佔比':>7} {'平均年薪':>9}")
    for index, row in enumerate(report["ranking"], start=1):
        print(
            f"{index:>2}  {row['subject']:<12} {row['payroll_wan'] / _WAN:>14,.0f} "
            f"{row['payroll_share'] * 100:>6.1f}% {row['avg_annual_income_wan']:>8.1f}萬"
        )
    print(f"\n權重來源：{resolver.describe()}")
    print(f"\nunmapped: {len(report['unmapped_sample'])} shown -> {report['unmapped_sample'][:10]}")
    print(f"json -> {json_path}\nmd   -> {md_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
