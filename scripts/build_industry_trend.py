#!/usr/bin/env python3
"""需求端長期序列 — 行業別受僱結構，102–114 學年（13 年）.

職類別薪資調查只到 111 年，看不出週期。這支改用主計總處《受僱員工薪資調查》
的行業別人數，跨三次發布拼接成 13 年，再透過行業→學科對應把它落到學科軸上。

輸出的是**結構占比**而非絕對人數：109/110 之間有版本修訂（最新版把 109 年
受僱人數上修約 2%），絕對值跨該點不可比，但占比對涵蓋範圍修訂穩健 ——
而且占比才是「產業輪動」的定義。

Usage:
    python scripts/build_industry_trend.py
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

from content_farm.curriculum_map import industry_data  # noqa: E402

logger = logging.getLogger("industry-trend")


def load_series(cache: Path) -> tuple[list[str], dict[int, dict[str, float]]]:
    """回傳 (行業名列, {民國年: {行業: 千人}})，重疊年以最新版本為準。"""
    paths: list[Path] = []
    for index, release in enumerate(industry_data.RELEASES):
        path = industry_data.download(release.url, cache / f"dgbas_industry_{index}.ods")
        paths.append(path)

    canonical = industry_data.industry_header(paths[industry_data.CANONICAL_RELEASE_INDEX])
    if not canonical or "製造業" not in canonical:
        raise RuntimeError("無法從最新版取得行業表頭")

    by_year: dict[int, dict[str, float]] = {}
    provenance: dict[int, str] = {}
    for index, release in enumerate(industry_data.RELEASES):
        rows = industry_data.annual_rows(paths[index])
        missing = set(release.expected_years) - set(rows)
        if missing:
            logger.warning("%s 缺少預期年度 %s", release.label, sorted(missing))
        for year, values in rows.items():
            record = {
                canonical[column]: values[column]
                for column in range(min(len(canonical), len(values)))
                if values[column] == values[column]  # drop NaN
            }
            # 後面的發布較新，覆蓋前面的修訂前數值
            by_year[year] = record
            provenance[year] = release.label

    logger.info("年度來源：%s", {y: provenance[y] for y in sorted(provenance)})
    return canonical, by_year


def verify_overlap(cache: Path, misalignment_ratio: float = 2.0) -> dict[str, Any]:
    """比對 107 版與 110 版的重疊年（105–106）。

    要區分兩件不同的事：
      * **欄位錯位** —— 同一位置放的是不同行業。相鄰行業的規模常差一個數量級
        （製造業 2,700 千人 vs 電力 31 千人），所以用「相差 2 倍以上」判定。
      * **版本修訂** —— 同一行業被事後修正。108 年調查涵蓋範圍擴大並回溯適用，
        因此 110 版的數值系統性高於 107 版，小型行業的百分比差異可達 20–30%，
        但方向一致且量級不變。處理方式是採用較新版本的數值。
    """
    older = industry_data.annual_rows(cache / "dgbas_industry_0.ods")
    newer = industry_data.annual_rows(cache / "dgbas_industry_1.ods")
    header = industry_data.industry_header(
        cache / f"dgbas_industry_{industry_data.CANONICAL_RELEASE_INDEX}.ods"
    )

    misaligned: list[tuple[int, str, float, float]] = []
    diffs: list[float] = []
    upward = 0
    for year in sorted(set(older) & set(newer)):
        for column in range(min(len(header), len(older[year]), len(newer[year]))):
            a, b = older[year][column], newer[year][column]
            if a != a or b != b or a == 0:
                continue
            ratio = b / a
            if ratio > misalignment_ratio or ratio < 1 / misalignment_ratio:
                misaligned.append((year, header[column], a, b))
                continue
            diffs.append(abs(ratio - 1) * 100)
            upward += 1 if b >= a else 0

    diffs.sort()
    median = diffs[len(diffs) // 2] if diffs else 0.0
    return {
        "compared_cells": len(diffs),
        "misaligned": misaligned,
        "median_revision_pct": round(median, 2),
        "max_revision_pct": round(diffs[-1], 2) if diffs else 0.0,
        "upward_share_pct": round(upward / len(diffs) * 100, 1) if diffs else 0.0,
    }


def to_subject_shares(
    by_year: dict[int, dict[str, float]]
) -> dict[int, dict[str, float]]:
    """把行業結構轉成學科結構占比（%）。"""
    result: dict[int, dict[str, float]] = {}
    for year, industries in by_year.items():
        subject_weight: dict[str, float] = defaultdict(float)
        for industry, headcount in industries.items():
            if industry in industry_data.SECTOR_TOTALS:
                continue
            weights = industry_data.INDUSTRY_TO_SUBJECT.get(industry)
            if not weights:
                continue
            for subject, weight in weights.items():
                subject_weight[subject] += headcount * weight
        total = sum(subject_weight.values())
        if total:
            result[year] = {s: v / total * 100 for s, v in subject_weight.items()}
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description="Build the long-run industry demand trend")
    parser.add_argument("--cache", default="data/curriculum_map/raw")
    parser.add_argument("--out-json", default="data/curriculum_map/industry_trend.json")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    cache = PROJECT_ROOT / args.cache

    header, by_year = load_series(cache)
    overlap = verify_overlap(cache)
    if overlap["misaligned"]:
        logger.error(
            "重疊年度有 %d 個欄位相差 2 倍以上，疑似欄位錯位，中止：",
            len(overlap["misaligned"]),
        )
        for year, name, a, b in overlap["misaligned"][:5]:
            logger.error("  %s年 %s: %s vs %s", year, name, a, b)
        return 1
    logger.info(
        "欄位對齊確認（%d 格比對，無相差 2 倍者）；版本修訂中位數 %.2f%%、最大 %.2f%%、上修占 %.0f%%",
        overlap["compared_cells"],
        overlap["median_revision_pct"],
        overlap["max_revision_pct"],
        overlap["upward_share_pct"],
    )

    shares = to_subject_shares(by_year)
    years = sorted(shares)
    first, last = years[0], years[-1]

    rows: list[dict[str, Any]] = []
    for subject in sorted(shares[last], key=lambda s: -shares[last][s]):
        a, b = shares[first].get(subject), shares[last].get(subject)
        if a is None or b is None:
            continue
        rows.append(
            {
                "subject": subject,
                "share_first_pct": round(a, 2),
                "share_last_pct": round(b, 2),
                "share_change_pp": round(b - a, 2),
                "by_year": {str(y): round(shares[y].get(subject, 0.0), 2) for y in years},
            }
        )
    rows.sort(key=lambda r: -r["share_change_pp"])

    industries = {
        name: {str(y): by_year[y].get(name) for y in years}
        for name in header
        if name not in industry_data.SECTOR_TOTALS and name in industry_data.INDUSTRY_TO_SUBJECT
    }

    report = {
        "source": "主計總處 受僱員工薪資調查月報附表，107／110／115 三次發布拼接",
        "releases": [r.label for r in industry_data.RELEASES],
        "years": years,
        "metric": "學科需求結構占比（%）= Σ(行業受僱人數 × 行業→學科權重) 正規化",
        "revision_break_year": industry_data.REVISION_BREAK_YEAR,
        "caveats": [
            "109/110 之間有版本修訂（最新版將 109 年受僱人數上修約 2%），"
            "絕對人數跨該點不可比，故輸出結構占比。",
            "行業不等於職業：行業→學科對應描述的是該行業的人力主要由哪些學科訓練支撐，"
            "不是行業內每個人都念過那些科。與職類→學科對應是兩套獨立映射。",
            "教育業不含小學以上各級公私立學校，係調查母體定義所致。",
        ],
        "subject_shares": rows,
        "industry_headcount_thousands": industries,
    }

    out = PROJECT_ROOT / args.out_json
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"\n需求端結構占比 {first}–{last} 年（{len(years)} 年）")
    print(f"{'學科':<11}{f'{first}年':>9}{f'{last}年':>9}{'變化':>10}")
    print("-" * 40)
    for row in rows:
        print(
            f"{row['subject']:<11}{row['share_first_pct']:>8.1f}%"
            f"{row['share_last_pct']:>8.1f}%{row['share_change_pp']:>+9.2f}pp"
        )

    print(f"\n行業受僱人數（千人）{first} → {last}")
    for name, series in industries.items():
        a, b = series.get(str(first)), series.get(str(last))
        if a and b:
            print(f"  {name[:26]:<28}{a:>8,.0f} → {b:>8,.0f}  ({(b/a-1)*100:+.1f}%)")
    print(f"\njson -> {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
