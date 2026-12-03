#!/usr/bin/env python3
"""蛛網對照 — 把供給與需求放到同一條學科軸上比較結構占比的移動.

單看供給或單看需求都不夠。Freeman 蛛網模型要問的是：
**供給正在往需求增加的方向移動，還是往需求減少的方向移動？**

供給占比 = 各學門畢業生數 × 學門→學科權重，正規化（教育部，105–113 學年）
需求占比 = 各行業受僱人數 × 行業→學科權重，正規化（主計總處，102–114 年）

兩者共同年份為 105–113。占比而非絕對值，因為兩邊的母體與版本修訂都不可比，
但「結構往哪偏」是可比的。

判讀：
    供給↑ 需求↓  → 過剩訊號（學生正湧入需求萎縮的方向）
    供給↓ 需求↑  → 短缺訊號
    同向        → 市場在調整

Usage:
    python scripts/build_cobweb.py
"""

from __future__ import annotations

import argparse
import json
import logging
import re
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any, Final

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from content_farm.curriculum_map import supply_demand  # noqa: E402

logger = logging.getLogger("cobweb")


def _strip_isced_code(name: str) -> str:
    """「011 教育學門」→「教育學門」。

    表A3-4 的學門帶 ISCED 代碼，表A1-6 的表頭不帶；兩張表都要餵進同一組權重。
    """
    return re.sub(r"^\d{3}\s*", "", name).strip()


# 以無代碼的學門名為鍵，兩種來源都能查得到
_FIELD_WEIGHTS: Final[dict[str, dict[str, float]]] = {
    _strip_isced_code(field): weights
    for field, weights in supply_demand.FIELD_TO_SUBJECT.items()
}


def supply_shares(field_series: dict[str, dict[str, int]]) -> dict[int, dict[str, float]]:
    """各學年的學科供給結構占比（%）。"""
    out: dict[int, dict[str, float]] = {}
    unmatched: set[str] = set()
    for year_text, fields in field_series.items():
        weighted: dict[str, float] = defaultdict(float)
        for field, count in fields.items():
            key = _strip_isced_code(field)
            if key == "總計":
                continue
            weights = _FIELD_WEIGHTS.get(key)
            if not weights:
                unmatched.add(key)
                continue
            for subject, weight in weights.items():
                weighted[subject] += count * weight
        total = sum(weighted.values())
        if total:
            out[int(year_text)] = {s: v / total * 100 for s, v in weighted.items()}
    if unmatched:
        logger.warning("學門未對應到學科（已略過）：%s", sorted(unmatched))
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description="Compare supply and demand structural drift")
    parser.add_argument("--supply", default="data/curriculum_map/longrun_supply.json")
    parser.add_argument("--demand", default="data/curriculum_map/industry_trend.json")
    parser.add_argument("--out-json", default="data/curriculum_map/cobweb.json")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")

    supply_report = json.loads((PROJECT_ROOT / args.supply).read_text(encoding="utf-8"))
    demand_report = json.loads((PROJECT_ROOT / args.demand).read_text(encoding="utf-8"))

    supply = supply_shares(supply_report["field_series"])
    demand = {
        int(year): {
            row["subject"]: value
            for row in demand_report["subject_shares"]
            for y, value in row["by_year"].items()
            if int(y) == int(year)
        }
        for year in demand_report["years"]
    }

    common = sorted(set(supply) & set(demand))
    if len(common) < 3:
        logger.error("共同年份不足：%s", common)
        return 1
    first, last = common[0], common[-1]
    logger.info("共同年份 %s–%s（%d 年）", first, last, len(common))

    rows: list[dict[str, Any]] = []
    for subject in sorted(set(supply[last]) & set(demand[last])):
        s_first = supply[first].get(subject)
        s_last = supply[last].get(subject)
        d_first = demand[first].get(subject)
        d_last = demand[last].get(subject)
        if s_first is None or s_last is None or d_first is None or d_last is None:
            continue
        s_drift = s_last - s_first
        d_drift = d_last - d_first
        if s_drift > 0.15 and d_drift < -0.15:
            signal = "oversupply"
        elif s_drift < -0.15 and d_drift > 0.15:
            signal = "shortage"
        elif abs(s_drift) <= 0.15 and abs(d_drift) <= 0.15:
            signal = "stable"
        else:
            signal = "aligned"
        rows.append(
            {
                "subject": subject,
                "supply_share_first": round(s_first, 2),
                "supply_share_last": round(s_last, 2),
                "supply_drift_pp": round(s_drift, 2),
                "demand_share_first": round(d_first, 2),
                "demand_share_last": round(d_last, 2),
                "demand_drift_pp": round(d_drift, 2),
                "gap_pp": round(s_drift - d_drift, 2),
                "signal": signal,
            }
        )
    rows.sort(key=lambda r: -r["gap_pp"])

    report = {
        "supply_source": supply_report["source"],
        "demand_source": demand_report["source"],
        "years": common,
        "metric": "結構占比漂移（百分點）—— 供給與需求各自正規化後的占比變化",
        "interpretation": {
            "oversupply": "供給占比上升、需求占比下降 —— 蛛網模型的過剩訊號",
            "shortage": "供給占比下降、需求占比上升 —— 短缺訊號",
            "aligned": "兩者同向，市場在調整",
            "stable": "兩者都幾乎沒動",
        },
        "caveats": [
            "供給以學門、需求以行業為單位，各自透過不同的對應表落到學科軸，兩套映射是獨立建構的。",
            "占比漂移是相關而非因果；學生流向也可能受政策宣傳、家長期待與話題能見度影響。",
            f"共同年份僅 {len(common)} 年，只能看方向，不足以辨識完整週期。",
        ],
        "rows": rows,
    }

    out = PROJECT_ROOT / args.out_json
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    label = {
        "oversupply": "過剩訊號",
        "shortage": "短缺訊號",
        "aligned": "同向調整",
        "stable": "幾乎未動",
    }
    print(f"\n供需結構漂移 {first}–{last}（百分點）")
    print(f"{'學科':<11}{'供給漂移':>10}{'需求漂移':>10}{'落差':>9}  訊號")
    print("-" * 52)
    for row in rows:
        print(
            f"{row['subject']:<11}{row['supply_drift_pp']:>+9.2f}"
            f"{row['demand_drift_pp']:>+10.2f}{row['gap_pp']:>+9.2f}  {label[row['signal']]}"
        )
    print(f"\njson -> {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
