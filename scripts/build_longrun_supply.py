#!/usr/bin/env python3
"""長期供給序列 — 大專校院畢業生，1998→2024（98–113 學年）.

三年跨距看不出週期，這支把供給端拉到 16 年。

資料：教育部《大專校院概況統計》歷年版，表 A1-6「畢業生人數—按學科類別與性別分」。
每一版含 8 年序列，跨版拼接可得長序列。

兩個實測到的陷阱，程式都已處理：
  1. 學科分類在 105 學年改制（設計併入藝術、新增語文學門）。104 學年以前
     的學門數字與之後不可比，因此學門層級只輸出 105 學年起。
  2. 110 版年報的**表頭標籤未隨改制更新**（仍寫「設計學門／傳播學門」），
     但資料欄位與 114 版逐欄相同（已對 106–109 四年逐欄驗證）。
     因此一律採用 114 版表頭為準。
總計欄不受改制影響，可回溯到 98 學年。

Usage:
    python scripts/build_longrun_supply.py
"""

from __future__ import annotations

import argparse
import json
import logging
import re
import sys
import zipfile
from pathlib import Path
from typing import Any, Final

import requests
from lxml import etree

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT / "src"))

logger = logging.getLogger("longrun-supply")

_TABLE_NS: Final = "urn:oasis:names:tc:opendocument:xmlns:table:1.0"
_USER_AGENT: Final = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)"
_MAX_COLUMN_REPEAT: Final = 40

# 各版年報。114 版是表頭與分類的基準版。
EDITIONS: Final[dict[int, str]] = {
    106: "https://stats.moe.gov.tw/files/ebook/higher/106/106higher.ods",
    110: "https://stats.moe.gov.tw/files/ebook/higher/110/110higher.ods",
    114: "https://stats.moe.gov.tw/files/ebook/higher/114/114higher.ods",
}
CANONICAL_EDITION: Final = 114

# 105 學年起為現行學科分類；之前的學門數字與之後不可比。
FIELD_SCHEME_START_YEAR: Final = 105


def download(url: str, destination: Path) -> Path:
    if destination.exists() and destination.stat().st_size > 0:
        return destination
    destination.parent.mkdir(parents=True, exist_ok=True)
    response = requests.get(url, headers={"User-Agent": _USER_AGENT}, timeout=120)
    response.raise_for_status()
    destination.write_bytes(response.content)
    logger.info("downloaded %d bytes -> %s", len(response.content), destination.name)
    return destination


def _rows(cell_source: etree._Element) -> list[list[str]]:
    out: list[list[str]] = []
    for row in cell_source.iter(f"{{{_TABLE_NS}}}table-row"):
        values: list[str] = []
        for cell in row.findall(f"{{{_TABLE_NS}}}table-cell"):
            repeat = int(cell.get(f"{{{_TABLE_NS}}}number-columns-repeated", "1"))
            values.extend(["".join(cell.itertext()).strip()] * min(repeat, _MAX_COLUMN_REPEAT))
        while values and not values[-1]:
            values.pop()
        out.append(values)
    return out


def graduate_sheet(ods_path: Path) -> list[list[str]]:
    """Return the 畢業生—按學科類別 sheet, whichever name the edition gave it."""
    with zipfile.ZipFile(ods_path) as archive:
        root = etree.fromstring(archive.read("content.xml"))
    for table in root.iter(f"{{{_TABLE_NS}}}table"):
        rows = _rows(table)
        title = " ".join(rows[0]) if rows and rows[0] else ""
        if "畢業生" in title and "學科" in title:
            return rows
    return []


def header_of(rows: list[list[str]]) -> list[str]:
    for row in rows:
        if "總計" in row and len(row) > 10:
            start = row.index("總計")
            return [cell.replace("\n", "").strip() for cell in row[start:]]
    return []


def year_rows(rows: list[list[str]]) -> dict[int, list[str]]:
    """民國學年 -> 該年『計』列的數值欄（未套表頭）。"""
    out: dict[int, list[str]] = {}
    for row in rows:
        match = re.match(r"^(\d+)學年$", row[0]) if row else None
        if match and len(row) > 2 and row[1] == "計":
            out[int(match.group(1))] = [cell.replace(",", "") for cell in row[2:]]
    return out


def verify_column_alignment(
    a: dict[int, list[str]], b: dict[int, list[str]], depth: int = 12
) -> list[int]:
    """Return the overlapping years whose columns disagree. Empty means aligned."""
    return [
        year
        for year in sorted(set(a) & set(b))
        if a[year][:depth] != b[year][:depth]
    ]


def main() -> int:
    parser = argparse.ArgumentParser(description="Build the long-run supply series")
    parser.add_argument("--cache", default="data/curriculum_map/raw")
    parser.add_argument("--out-json", default="data/curriculum_map/longrun_supply.json")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    cache = PROJECT_ROOT / args.cache

    sheets: dict[int, list[list[str]]] = {}
    for edition, url in EDITIONS.items():
        path = download(url, cache / f"moe_{edition}higher.ods")
        sheets[edition] = graduate_sheet(path)

    canonical_header = header_of(sheets[CANONICAL_EDITION])
    if not canonical_header:
        logger.error("could not read the canonical header from edition %d", CANONICAL_EDITION)
        return 1

    raw = {edition: year_rows(rows) for edition, rows in sheets.items()}

    mismatches = verify_column_alignment(raw[110], raw[CANONICAL_EDITION])
    if mismatches:
        logger.error("editions disagree on years %s — refusing to stitch", mismatches)
        return 1
    logger.info(
        "column alignment verified across editions on %d overlapping years",
        len(set(raw[110]) & set(raw[CANONICAL_EDITION])),
    )

    totals: dict[int, int] = {}
    fields: dict[int, dict[str, int]] = {}
    for edition in sorted(raw):
        for year, values in raw[edition].items():
            if values and values[0].isdigit():
                totals[year] = int(values[0])
            if year >= FIELD_SCHEME_START_YEAR:
                fields[year] = {
                    canonical_header[index]: int(value)
                    for index, value in enumerate(values)
                    if index < len(canonical_header) and value.isdigit()
                }

    total_years = sorted(totals)
    field_years = sorted(fields)
    span = field_years[-1] - field_years[0]
    baseline_cagr = (
        (totals[field_years[-1]] / totals[field_years[0]]) ** (1 / span) - 1
    ) * 100

    field_rows: list[dict[str, Any]] = []
    for name in canonical_header:
        if name == "總計":
            continue
        first = fields[field_years[0]].get(name)
        last = fields[field_years[-1]].get(name)
        if not first or not last or first < 200:
            continue
        cagr = ((last / first) ** (1 / span) - 1) * 100
        field_rows.append(
            {
                "field": name,
                "first": first,
                "last": last,
                "cagr_pct": round(cagr, 2),
                # 相對於全體萎縮基線的超額成長 —— 這才是「學生往哪移動」
                "relative_pp": round(cagr - baseline_cagr, 2),
            }
        )
    field_rows.sort(key=lambda r: -r["relative_pp"])

    peak_year = max(totals, key=lambda y: totals[y])
    report = {
        "source": "教育部 大專校院概況統計 表A1-6，106／110／114 版拼接",
        "total_series": {str(y): totals[y] for y in total_years},
        "total_span": [total_years[0], total_years[-1]],
        "peak_year": peak_year,
        "peak_value": totals[peak_year],
        "latest_value": totals[total_years[-1]],
        "peak_to_latest_pct": round(
            (totals[total_years[-1]] / totals[peak_year] - 1) * 100, 1
        ),
        "field_span": [field_years[0], field_years[-1]],
        "baseline_cagr_pct": round(baseline_cagr, 2),
        "fields": field_rows,
        "field_series": {str(y): fields[y] for y in field_years},
        "caveats": [
            "學科分類於 105 學年改制，104 學年以前的學門數字不可比，故學門層級自 105 學年起。",
            "110 版年報表頭標籤未隨改制更新，已改用 114 版表頭；106–109 年逐欄驗證資料一致。",
            "總計欄不受改制影響，回溯至 98 學年。",
        ],
    }

    out = PROJECT_ROOT / args.out_json
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"\n畢業生總數 {total_years[0]}–{total_years[-1]} 學年")
    for year in total_years:
        bar = "█" * round(totals[year] / 7000)
        mark = "  ← 高峰" if year == peak_year else ""
        print(f"  {year}學年 {totals[year]:>8,} {bar}{mark}")
    print(
        f"\n高峰 {peak_year}學年 {totals[peak_year]:,} → "
        f"{total_years[-1]}學年 {report['latest_value']:,} "
        f"({report['peak_to_latest_pct']:+.1f}%)"
    )
    print(f"\n學門相對移動 {field_years[0]}–{field_years[-1]}（基線 {baseline_cagr:.1f}%/年）")
    print(f"{'學門':<24}{'年增':>8}{'相對基線':>10}")
    print("-" * 44)
    for row in field_rows:
        print(f"{row['field'][:22]:<24}{row['cagr_pct']:>7.1f}%{row['relative_pp']:>+9.1f}pp")
    print(f"\njson -> {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
