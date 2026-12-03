#!/usr/bin/env python3
"""供需與風險面板 — 在 Track A 的薪資排序之外，補上供給、需求與風險三層。

每個學科算出：
  供給流量   每年畢業生數（教育部學門數按權重攤到學科）
  市場存量   加權受僱人數（勞動部職類）
  供給壓力   年畢業生數 ÷ 加權受僱人數，越高代表每年擠進來的新人越多
  加權職缺   各職類依大類職缺數按人數比例分攤後，再依學科權重加總
  職缺率     加權職缺 ÷ (加權職缺 + 加權受僱人數)
  招募難度   加權平均對外招募時間（月）
  AI 曝險    加權「顯著影響」比例（ILO/NASK 2025，僅部分大類有公布）

Usage:
    python scripts/build_risk_panel.py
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

from content_farm.curriculum_map import (  # noqa: E402
    salary_data,
    subject_map,
    supply_demand,
    weights,
)

logger = logging.getLogger("risk-panel")


def _vacancies_per_occupation(
    occupations: tuple[salary_data.Occupation, ...]
) -> dict[str, float]:
    """把每個大類的職缺數，依該大類內各職類的受僱人數比例分攤下去。"""
    group_headcount: dict[str, int] = defaultdict(int)
    for occupation in occupations:
        group_headcount[occupation.major_group] += occupation.headcount

    allocated: dict[str, float] = {}
    for occupation in occupations:
        group_total = group_headcount.get(occupation.major_group, 0)
        group_vacancies = supply_demand.VACANCIES_BY_MAJOR_GROUP.get(
            occupation.major_group
        )
        if not group_total or group_vacancies is None:
            allocated[occupation.name] = 0.0
            continue
        allocated[occupation.name] = group_vacancies * (
            occupation.headcount / group_total
        )
    return allocated


def build_panel(
    occupations: tuple[salary_data.Occupation, ...],
    resolver: weights.WeightResolver,
) -> dict[str, Any]:
    vacancies = _vacancies_per_occupation(occupations)
    graduates = supply_demand.graduates_by_subject()

    headcount: dict[str, float] = defaultdict(float)
    vacancy: dict[str, float] = defaultdict(float)
    recruit_weighted: dict[str, float] = defaultdict(float)
    recruit_base: dict[str, float] = defaultdict(float)
    exposure_weighted: dict[str, float] = defaultdict(float)
    exposure_base: dict[str, float] = defaultdict(float)
    total_base: dict[str, float] = defaultdict(float)

    for occupation in occupations:
        subject_weights = resolver.weights_for(occupation.name)
        if not subject_weights:
            continue
        months = supply_demand.RECRUIT_MONTHS_BY_MAJOR_GROUP.get(occupation.major_group)
        exposure = supply_demand.AI_EXPOSURE_BY_MAJOR_GROUP.get(occupation.major_group)
        significant = exposure.headline if exposure else None

        for subject, weight in subject_weights.items():
            share = occupation.headcount * weight
            headcount[subject] += share
            vacancy[subject] += vacancies.get(occupation.name, 0.0) * weight
            total_base[subject] += share
            if months is not None:
                recruit_weighted[subject] += months * share
                recruit_base[subject] += share
            if significant is not None:
                exposure_weighted[subject] += significant * share
                exposure_base[subject] += share

    # Below this stock the subject barely appears in the occupation map, so the
    # supply-pressure ratio is an artefact of the mapping rather than a finding.
    min_reliable_stock = 50_000
    # An AI-exposure average built on a small slice of a subject's weight is not
    # comparable across subjects.
    min_reliable_ai_coverage = 40.0

    rows: list[dict[str, Any]] = []
    for subject in sorted(headcount, key=lambda s: -headcount[s]):
        stock = headcount[subject]
        supply = graduates.get(subject, 0.0)
        vac = vacancy[subject]
        ai_coverage = (
            exposure_base[subject] / total_base[subject] * 100 if total_base[subject] else 0.0
        )
        rows.append(
            {
                "subject": subject,
                "annual_graduates": round(supply),
                "weighted_headcount": round(stock),
                "supply_pressure_reliable": stock >= min_reliable_stock,
                "ai_exposure_reliable": ai_coverage >= min_reliable_ai_coverage,
                "supply_pressure_pct": round(supply / stock * 100, 2) if stock else None,
                "weighted_vacancies": round(vac),
                "vacancy_rate_pct": round(vac / (vac + stock) * 100, 2) if stock else None,
                "recruit_months": (
                    round(recruit_weighted[subject] / recruit_base[subject], 2)
                    if recruit_base[subject]
                    else None
                ),
                "ai_significant_pct": (
                    round(exposure_weighted[subject] / exposure_base[subject], 1)
                    if exposure_base[subject]
                    else None
                ),
                "ai_coverage_pct": (
                    round(exposure_base[subject] / total_base[subject] * 100, 1)
                    if total_base[subject]
                    else 0.0
                ),
            }
        )

    return {
        "sources": {
            "supply": f"教育部 大專校院概況統計 {supply_demand.GRADUATE_ACADEMIC_YEAR} 表A3-4",
            "demand": f"勞動部 職位空缺概況調查 {supply_demand.VACANCY_SURVEY_PERIOD}",
            "stock": "勞動部 114年職類別薪資調查 表3",
            "risk": supply_demand.AI_EXPOSURE_SOURCE,
            "overseas": f"主計總處 國人赴海外工作人數統計 {supply_demand.OVERSEAS_YEAR}",
        },
        "granularity_warning": (
            "職缺與 AI 曝險僅有 ISCO 大類（8 類）粒度，係按受僱人數比例分攤到職類後再加權；"
            "不可解讀為逐職類的實際職缺數。"
        ),
        "reliability_notes": {
            "supply_pressure": (
                f"受僱存量低於 {min_reliable_stock:,} 的學科，供給壓力比是對應表的假影而非發現，"
                "已標記 supply_pressure_reliable=false。"
            ),
            "ai_exposure": (
                f"ILO 只公布四個大類的數字，加權覆蓋率低於 {min_reliable_ai_coverage:.0f}% 者不可跨學科比較，"
                "已標記 ai_exposure_reliable=false。此層僅適合當全域提醒，不適合當排序依據。"
            ),
        },
        "totals": {
            "graduates": supply_demand.GRADUATE_TOTAL,
            "graduates_106": supply_demand.GRADUATE_TOTAL_106,
            "graduate_change_pct": round(
                (supply_demand.GRADUATE_TOTAL - supply_demand.GRADUATE_TOTAL_106)
                / supply_demand.GRADUATE_TOTAL_106 * 100,
                1,
            ),
            "vacancies": supply_demand.VACANCY_TOTAL,
            "recruit_months_overall": supply_demand.RECRUIT_MONTHS_OVERALL,
            "overseas_workers": supply_demand.OVERSEAS_TOTAL,
            "overseas_tertiary": supply_demand.OVERSEAS_TERTIARY,
            "overseas_has_field_breakdown": supply_demand.OVERSEAS_HAS_FIELD_BREAKDOWN,
        },
        "rows": rows,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Build the supply/demand/risk panel")
    parser.add_argument("--cache", default="data/curriculum_map/raw")
    parser.add_argument("--out-json", default="data/curriculum_map/risk_panel.json")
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
    panel = build_panel(occupations, resolver)
    panel["weight_source"] = resolver.describe()

    out = PROJECT_ROOT / args.out_json
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(panel, ensure_ascii=False, indent=2), encoding="utf-8")

    header = (
        f"{'學科':<11}{'年畢業生':>9}{'受僱存量':>11}{'供給壓力':>9}"
        f"{'職缺':>9}{'職缺率':>8}{'招募月':>8}{'AI曝險':>8}"
    )
    print("\n" + header)
    print("-" * len(header))
    for row in panel["rows"]:
        pressure = f"{row['supply_pressure_pct']:.1f}%" if row["supply_pressure_pct"] else "—"
        vrate = f"{row['vacancy_rate_pct']:.1f}%" if row["vacancy_rate_pct"] else "—"
        months = f"{row['recruit_months']:.1f}" if row["recruit_months"] else "—"
        ai = f"{row['ai_significant_pct']:.1f}%" if row["ai_significant_pct"] else "—"
        print(
            f"{row['subject']:<11}{row['annual_graduates']:>9,}"
            f"{row['weighted_headcount']:>11,}{pressure:>9}"
            f"{row['weighted_vacancies']:>9,}{vrate:>8}{months:>8}{ai:>8}"
        )
    print(f"\njson -> {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
