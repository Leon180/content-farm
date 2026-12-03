"""行業別受僱員工人數長期序列（主計總處），與行業→學科對應.

職類別薪資調查只能回到 111 年（母體定義變更），要更長的需求端序列只能改用
主計總處《受僱員工薪資調查》的**行業別**資料。代價是行業不等於職業，需要另
建一套行業→學科對應。

資料來源：主計總處「薪資及生產力統計」月報附表，跨三個年份的發布拼接：
    107 年 5 月發布  表2  → 102–106 年平均
    110 年 3 月發布  表2  → 105–109 年平均
    115 年 8 月發布  表11 → 110–114 年平均

兩個實測到的性質，程式都已處理：
  1. 三版的**欄位位置完全一致**，只有標籤縮寫不同 → 一律採最新版表頭。
     105–106 兩年在 107 版與 110 版重疊，用來驗證位置對齊。
  2. 109→110 之間有**版本修訂**（最新版把 109 年受僱人數上修約 2%），
     所以跨該點的絕對人數年增率不可引用。本模組因此輸出**結構占比**，
     占比對涵蓋範圍修訂穩健，也正是「產業輪動」要看的東西。
"""

from __future__ import annotations

import logging
import re
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Final

import requests
from lxml import etree

logger = logging.getLogger(__name__)

_TABLE_NS: Final = "urn:oasis:names:tc:opendocument:xmlns:table:1.0"
_MAX_COLUMN_REPEAT: Final = 30
_USER_AGENT: Final = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)"

_RELEASE_BASE: Final = "https://ws.dgbas.gov.tw"


@dataclass(frozen=True)
class ReleaseTable:
    """一份月報附表：哪一次發布、哪張表、涵蓋哪些年。"""

    label: str
    url: str
    expected_years: tuple[int, ...]


# 最新版（115 年 8 月發布）是表頭與修訂基準。
RELEASES: Final[tuple[ReleaseTable, ...]] = (
    ReleaseTable(
        "107年5月發布 表2",
        f"{_RELEASE_BASE}/public/attachment/8510142018sqkvqls8.ods",
        (102, 103, 104, 105, 106),
    ),
    ReleaseTable(
        "110年3月發布 表2",
        f"{_RELEASE_BASE}/public/attachment/131191443vtn8s5vb.ods",
        (105, 106, 107, 108, 109),
    ),
    ReleaseTable(
        "115年8月發布 表11",
        f"{_RELEASE_BASE}/001/Upload/463/relfile/10980/236558/%E8%A1%A811.ods",
        (110, 111, 112, 113, 114),
    ),
)
CANONICAL_RELEASE_INDEX: Final = 2

# 版本修訂落在 109/110 之間，跨此點的絕對人數變化不可引用。
REVISION_BREAK_YEAR: Final = 110

# 行業 → 學科權重。行業不等於職業，所以這裡描述的是「該行業的人力
# 主要由哪些學科訓練支撐」，而非行業內每個人都念過那些科。
INDUSTRY_TO_SUBJECT: Final[dict[str, dict[str, float]]] = {
    "礦業及土石採取業": {"地球科學": 0.4, "化學": 0.3, "物理": 0.3},
    "製造業": {"物理": 0.35, "數學": 0.3, "化學": 0.2, "生活科技": 0.15},
    "電力及燃氣供應業": {"物理": 0.5, "數學": 0.3, "化學": 0.2},
    "用水供應及污染整治業": {"化學": 0.4, "生物": 0.3, "地球科學": 0.3},
    "營建工程業": {"物理": 0.35, "數學": 0.35, "藝術/設計": 0.3},
    "批發及零售業": {"公民/經濟": 0.45, "國文": 0.3, "數學": 0.25},
    "運輸及倉儲業": {"物理": 0.35, "地理": 0.3, "數學": 0.35},
    "住宿及餐飲業": {"國文": 0.35, "生活科技": 0.35, "健康/體育": 0.3},
    "出版影音及資通訊業": {"資訊/程式": 0.5, "數學": 0.3, "國文": 0.2},
    "金融及保險業": {"數學": 0.5, "公民/經濟": 0.4, "英文": 0.1},
    "不動產業": {"公民/經濟": 0.5, "數學": 0.3, "藝術/設計": 0.2},
    "專業、科學及技術服務業": {"數學": 0.35, "物理": 0.25, "資訊/程式": 0.2, "公民/經濟": 0.2},
    "支援服務業": {"國文": 0.4, "公民/經濟": 0.35, "生活科技": 0.25},
    "教育業(不含小學以上各級公私立學校等)": {"國文": 0.35, "數學": 0.25, "英文": 0.2, "藝術/設計": 0.2},
    "醫療保健及社會工作服務業": {"生物": 0.45, "化學": 0.25, "健康/體育": 0.3},
    "藝術、娛樂及休閒服務業": {"藝術/設計": 0.5, "健康/體育": 0.3, "國文": 0.2},
    "其他服務業": {"生活科技": 0.4, "國文": 0.35, "健康/體育": 0.25},
}

# 這兩個是部門小計，不是行業，計算時必須排除以免重複計數。
SECTOR_TOTALS: Final[frozenset[str]] = frozenset({"合計", "總計"})


def download(url: str, destination: Path) -> Path:
    """Fetch `url`, falling back to curl when the host serves an incomplete chain.

    ws.dgbas.gov.tw omits its intermediate certificate, which python's bundled
    CA store cannot resolve. curl uses the system keychain and still verifies,
    so the fallback keeps certificate validation rather than disabling it.
    """
    if destination.exists() and destination.stat().st_size > 0:
        return destination
    destination.parent.mkdir(parents=True, exist_ok=True)

    try:
        response = requests.get(url, headers={"User-Agent": _USER_AGENT}, timeout=120)
        response.raise_for_status()
        destination.write_bytes(response.content)
    except requests.exceptions.SSLError:
        logger.info("incomplete TLS chain for %s — retrying via curl", url)
        _download_with_curl(url, destination)

    logger.info("fetched %d bytes -> %s", destination.stat().st_size, destination.name)
    return destination


def _download_with_curl(url: str, destination: Path) -> None:
    import subprocess

    result = subprocess.run(
        ["curl", "-sL", "--max-time", "120", "-A", _USER_AGENT, "-o", str(destination), url],
        capture_output=True,
        check=False,
    )
    if result.returncode != 0 or not destination.exists() or destination.stat().st_size == 0:
        raise RuntimeError(
            f"curl fallback failed for {url}: rc={result.returncode} "
            f"{result.stderr.decode(errors='replace')[:200]}"
        )


def _sheet_rows(ods_path: Path) -> list[list[str]]:
    with zipfile.ZipFile(ods_path) as archive:
        root = etree.fromstring(archive.read("content.xml"))
    out: list[list[str]] = []
    for row in root.iter(f"{{{_TABLE_NS}}}table-row"):
        values: list[str] = []
        for cell in row.findall(f"{{{_TABLE_NS}}}table-cell"):
            repeat = int(cell.get(f"{{{_TABLE_NS}}}number-columns-repeated", "1"))
            text = "".join(cell.itertext()).strip().replace("　", "")
            values.extend([text] * min(repeat, _MAX_COLUMN_REPEAT))
        while values and not values[-1]:
            values.pop()
        out.append(values)
    return out


def industry_header(ods_path: Path) -> list[str]:
    """最長的一列表頭就是行業名列（含部門小計）。"""
    rows = _sheet_rows(ods_path)
    best: list[str] = []
    for row in rows[:8]:
        if len(row) > len(best) and "製造業" in row:
            best = row
    return best


def annual_rows(ods_path: Path) -> dict[int, list[float]]:
    """民國年 -> 該年平均的各欄數值（千人）。"""
    out: dict[int, list[float]] = {}
    for row in _sheet_rows(ods_path):
        if not row:
            continue
        match = re.match(r"^(\d+)年平均", row[0])
        if not match:
            continue
        values: list[float] = []
        for cell in row[1:]:
            cleaned = cell.replace(" ", "").replace(",", "").replace("\xa0", "")
            try:
                values.append(float(cleaned))
            except ValueError:
                values.append(float("nan"))
        out[int(match.group(1))] = values
    return out
