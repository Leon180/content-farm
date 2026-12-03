#!/usr/bin/env python3
"""時間軸 — 產業輪動下，各學科支撐的就業與薪資怎麼移動.

橫斷面會騙人。學生在高中選組、大學選系，到真正進入市場有 4–6 年落差；
Freeman (1976) 的蛛網模型指出，若學生依「當下」薪資訊號決定志向，供給會
在需求已經轉向後才到位，形成過度反應與週期振盪。所以靶會動 —— 這份面板
就是要看它往哪動、動多快。

資料：勞動部職類別薪資調查表3，109–114 年共 6 期（線上可取得的完整範圍）。

Usage:
    python scripts/build_trend_panel.py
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

logger = logging.getLogger("trend-panel")


def _cagr(first: float, last: float, periods: int) -> float | None:
    """年複合成長率 (%)。periods 為年數間隔。"""
    if first <= 0 or periods <= 0:
        return None
    return ((last / first) ** (1 / periods) - 1) * 100


def subject_series(
    panel: dict[int, tuple[salary_data.Occupation, ...]],
    resolver: weights.WeightResolver,
) -> dict[str, dict[int, dict[str, float]]]:
    """每個學科、每一年的加權受僱人數與加權平均年薪。"""
    series: dict[str, dict[int, dict[str, float]]] = defaultdict(dict)
    for year, occupations in panel.items():
        headcount: dict[str, float] = defaultdict(float)
        income_weighted: dict[str, float] = defaultdict(float)
        for occupation in occupations:
            for subject, weight in resolver.weights_for(occupation.name).items():
                share = occupation.headcount * weight
                headcount[subject] += share
                income_weighted[subject] += occupation.annual_income_wan * share
        for subject, stock in headcount.items():
            series[subject][year] = {
                "headcount": stock,
                "avg_income_wan": income_weighted[subject] / stock if stock else 0.0,
            }
    return series


def strategic_series(
    panel: dict[int, tuple[salary_data.Occupation, ...]]
) -> dict[str, dict[int, float]]:
    """五大信賴產業相關職類的受僱人數，逐年。"""
    series: dict[str, dict[int, float]] = defaultdict(dict)
    for year, occupations in panel.items():
        totals: dict[str, float] = defaultdict(float)
        for occupation in occupations:
            industry = subject_map.strategic_industry(occupation.name)
            if industry:
                totals[industry] += occupation.headcount
        for industry, count in totals.items():
            series[industry][year] = count
    return series


def build_report(
    panel: dict[int, tuple[salary_data.Occupation, ...]],
    resolver: weights.WeightResolver,
) -> dict[str, Any]:
    years = sorted(panel)
    span = years[-1] - years[0]
    series = subject_series(panel, resolver)

    rows: list[dict[str, Any]] = []
    for subject, by_year in series.items():
        if years[0] not in by_year or years[-1] not in by_year:
            continue
        first, last = by_year[years[0]], by_year[years[-1]]
        rows.append(
            {
                "subject": subject,
                "headcount_first": round(first["headcount"]),
                "headcount_last": round(last["headcount"]),
                "headcount_cagr_pct": round(
                    _cagr(first["headcount"], last["headcount"], span) or 0.0, 2
                ),
                "income_first_wan": round(first["avg_income_wan"], 1),
                "income_last_wan": round(last["avg_income_wan"], 1),
                "income_cagr_pct": round(
                    _cagr(first["avg_income_wan"], last["avg_income_wan"], span) or 0.0, 2
                ),
                "by_year": {
                    str(year): {
                        "headcount": round(values["headcount"]),
                        "avg_income_wan": round(values["avg_income_wan"], 1),
                    }
                    for year, values in sorted(by_year.items())
                },
            }
        )
    rows.sort(key=lambda r: -r["headcount_cagr_pct"])

    strategic = strategic_series(panel)
    strategic_rows = []
    for industry, by_year in strategic.items():
        if years[0] not in by_year or years[-1] not in by_year:
            continue
        strategic_rows.append(
            {
                "industry": industry,
                "headcount_first": round(by_year[years[0]]),
                "headcount_last": round(by_year[years[-1]]),
                "cagr_pct": round(_cagr(by_year[years[0]], by_year[years[-1]], span) or 0.0, 2),
                "by_year": {str(y): round(v) for y, v in sorted(by_year.items())},
            }
        )
    strategic_rows.sort(key=lambda r: -r["cagr_pct"])

    return {
        "source": "勞動部 職類別薪資調查 表3，109–114 年",
        "years": years,
        "span_years": span,
        "caveat": (
            "職類分類在期間內有微調，逐年人數以同名職類比對；"
            "學科層級的加權總量對分類微調不敏感，但個別職類的年序不宜單獨引用。"
        ),
        "subjects": rows,
        "strategic_industries": strategic_rows,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Build the multi-year trend panel")
    parser.add_argument("--cache", default="data/curriculum_map/raw")
    parser.add_argument("--out-json", default="data/curriculum_map/trend_panel.json")
    parser.add_argument(
        "--weights",
        choices=[s.value for s in weights.WeightSource],
        default=weights.WeightSource.ONET.value,
        help="職類→學科權重來源：onet=O*NET 優先手寫回退（預設）、hand=全部手寫",
    )
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    panel = salary_data.load_panel(PROJECT_ROOT / args.cache)
    if len(panel) < 2:
        logger.error("need at least two survey years, got %d", len(panel))
        return 1

    resolver = weights.WeightResolver.load(
        weights.WeightSource(args.weights), PROJECT_ROOT / "data/curriculum_map/onet_weights.json"
    )
    report = build_report(panel, resolver)
    report["weight_source"] = resolver.describe()
    out = PROJECT_ROOT / args.out_json
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    years = report["years"]
    print(f"\n面板年度：{years[0]}–{years[-1]}（{report['span_years']} 年間隔）")
    print(f"\n{'學科':<11}{'受僱 ' + str(years[0]):>12}{'受僱 ' + str(years[-1]):>12}"
          f"{'人數年增':>9}{'年薪 ' + str(years[0]):>10}{'年薪 ' + str(years[-1]):>10}{'薪資年增':>9}")
    print("-" * 74)
    for row in report["subjects"]:
        print(
            f"{row['subject']:<11}{row['headcount_first']:>12,}{row['headcount_last']:>12,}"
            f"{row['headcount_cagr_pct']:>8.1f}%{row['income_first_wan']:>10.1f}"
            f"{row['income_last_wan']:>10.1f}{row['income_cagr_pct']:>8.1f}%"
        )

    print(f"\n五大信賴產業相關職類受僱人數：")
    for row in report["strategic_industries"]:
        print(
            f"  {row['industry']:<8}{row['headcount_first']:>10,} → {row['headcount_last']:>10,}"
            f"  ({row['cagr_pct']:+.1f}%/年)"
        )
    print(f"\njson -> {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
