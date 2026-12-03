"""Parse 勞動部職類別薪資調查 tables (.ods) into structured occupation records.

Source: 114年職類別薪資調查, 表3「全時受僱員工人數、薪資—按職類分」
        https://statdb.mol.gov.tw/html/s3/svy14/1435003.ods
        (survey reference month 114年7月; annual income column is 113年全年)

`.ods` is a zip of XML, so this parses with the standard library plus lxml —
no spreadsheet dependency needed.
"""

from __future__ import annotations

import logging
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Final

import requests
from lxml import etree

logger = logging.getLogger(__name__)

_TABLE_NS: Final = "urn:oasis:names:tc:opendocument:xmlns:table:1.0"
_MAX_COLUMN_REPEAT: Final = 40
_REQUEST_TIMEOUT_SECONDS: Final = 60
_USER_AGENT: Final = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)"

SURVEY_YEAR: Final = "114"
SURVEY_TABLE_URL: Final = "https://statdb.mol.gov.tw/html/s3/svy14/1435003.ods"

# 歷年表3。統計處在 110 年改過路徑（多了 /s3/），所以不能用單一樣板推導。
#
# 重要：111 年是**結構性斷裂**。
#   109–110 年：全體受僱員工 × 「總薪資／經常性／非經常性」月薪（元）
#   111 年起 ：全時受僱員工 × 「經常性薪資（元）＋全年薪資所得（萬元）」
# 母體（全體 vs 全時）與欄位意義都變了，跨越 111 年的年序比較無效。
# `load_panel()` 只載入同一 schema 的年度，109/110 需另案處理。
SURVEY_TABLE_URLS: Final[dict[int, str]] = {
    111: "https://statdb.mol.gov.tw/html/s3/svy11/1135003.ods",
    112: "https://statdb.mol.gov.tw/html/s3/svy12/1235003.ods",
    113: "https://statdb.mol.gov.tw/html/s3/svy13/1335003.ods",
    114: "https://statdb.mol.gov.tw/html/s3/svy14/1435003.ods",
}

LEGACY_TABLE_URLS: Final[dict[int, str]] = {
    109: "https://statdb.mol.gov.tw/html/svy09/0935003.ods",
    110: "https://statdb.mol.gov.tw/html/s3/svy10/1035003.ods",
}

# The eight ISCO major groups appear as subtotal rows alongside their own detail
# rows. Counting both would double every headcount, so they are excluded.
AGGREGATE_ROWS: Final[frozenset[str]] = frozenset(
    {
        "主管及監督人員",
        "專業人員",
        "技術員及助理專業人員",
        "事務支援人員",
        "服務及銷售工作人員",
        "農、林、漁、牧業生產人員",
        "技藝、機械設備操作及組裝人員",
        "基層技術工及勞力工",
        "總計",
        "合計",
    }
)


@dataclass(frozen=True)
class Occupation:
    """One 職類 row. Frozen — transforms return new copies."""

    name: str
    headcount: int              # 月底受僱員工人數(人)
    monthly_salary: int         # 經常性薪資(元)
    annual_income_wan: float    # 全年薪資所得(萬元) — includes bonuses
    major_group: str = ""       # ISCO-08 大類, carried from the subtotal row above

    @property
    def annual_income_ntd(self) -> int:
        return int(self.annual_income_wan * 10_000)


def _cell_values(row: etree._Element) -> list[str]:
    values: list[str] = []
    for cell in row.findall(f"{{{_TABLE_NS}}}table-cell"):
        repeat = int(cell.get(f"{{{_TABLE_NS}}}number-columns-repeated", "1"))
        text = "".join(cell.itertext()).strip()
        values.extend([text] * min(repeat, _MAX_COLUMN_REPEAT))
    while values and not values[-1]:
        values.pop()
    return values


def _to_number(raw: str) -> float | None:
    try:
        return float(raw.replace(",", ""))
    except ValueError:
        return None


def download_table(destination: Path, url: str = SURVEY_TABLE_URL) -> Path:
    """Download the survey table if it is not already cached locally."""
    if destination.exists() and destination.stat().st_size > 0:
        logger.info("using cached %s", destination)
        return destination

    destination.parent.mkdir(parents=True, exist_ok=True)
    response = requests.get(
        url, headers={"User-Agent": _USER_AGENT}, timeout=_REQUEST_TIMEOUT_SECONDS
    )
    response.raise_for_status()
    destination.write_bytes(response.content)
    logger.info("downloaded %d bytes -> %s", len(response.content), destination)
    return destination


class SchemaMismatch(ValueError):
    """The table is not the 111年-onward layout this parser understands."""


def _assert_supported_schema(rows: list[list[str]], source: str) -> None:
    """Reject the pre-111 layout instead of silently misreading column 4.

    111年起的表頭含「全年薪資所得(萬元)」或「總薪資(萬元)」；
    109–110 年的表頭是「總薪資／經常性薪資／非經常性薪資」月薪，欄位意義完全不同。
    """
    header = " ".join(cell for row in rows[:6] for cell in row)
    header = header.replace(" ", "")
    if "非經常性薪資" in header:
        raise SchemaMismatch(
            f"{source}: 偵測到 109–110 年舊表格式（全體受僱 × 月薪三欄），"
            "與 111 年起的全時受僱 × 全年薪資所得不可比，已拒絕解析。"
        )
    if "萬元" not in header:
        raise SchemaMismatch(f"{source}: 表頭找不到「萬元」欄，格式未知。")


def parse_occupations(ods_path: Path) -> tuple[Occupation, ...]:
    """Parse the .ods table into occupation records, excluding subtotal rows.

    Raises SchemaMismatch when handed a pre-111 table.
    """
    with zipfile.ZipFile(ods_path) as archive:
        root = etree.fromstring(archive.read("content.xml"))

    all_rows = [
        _cell_values(row) for row in root.iter(f"{{{_TABLE_NS}}}table-row")
    ]
    _assert_supported_schema(all_rows, ods_path.name)

    occupations: list[Occupation] = []
    current_major_group = ""
    for row in root.iter(f"{{{_TABLE_NS}}}table-row"):
        values = _cell_values(row)
        if len(values) < 4 or not values[0]:
            continue

        name = values[0].strip()
        # Subtotal rows precede their detail rows, so they name the group below.
        if name in AGGREGATE_ROWS:
            current_major_group = name
            continue

        headcount = _to_number(values[1])
        monthly = _to_number(values[2])
        annual = _to_number(values[3])
        if headcount is None or monthly is None or annual is None:
            continue
        if headcount <= 0 or annual <= 0:
            continue

        occupations.append(
            Occupation(
                name=name,
                headcount=int(headcount),
                monthly_salary=int(monthly),
                annual_income_wan=annual,
                major_group=current_major_group,
            )
        )

    logger.info("parsed %d occupations from %s", len(occupations), ods_path.name)
    return tuple(occupations)


def load_occupations(cache_dir: Path) -> tuple[Occupation, ...]:
    """Download-if-needed then parse. The one call most callers want."""
    ods_path = download_table(cache_dir / f"mol_{SURVEY_YEAR}_table3.ods")
    return parse_occupations(ods_path)


def load_panel(cache_dir: Path) -> dict[int, tuple[Occupation, ...]]:
    """Load every available survey year, keyed by 民國年. Failures are skipped."""
    panel: dict[int, tuple[Occupation, ...]] = {}
    for year, url in sorted(SURVEY_TABLE_URLS.items()):
        try:
            path = download_table(cache_dir / f"mol_{year}_table3.ods", url=url)
            panel[year] = parse_occupations(path)
        except Exception as exc:  # noqa: BLE001 — a missing year must not kill the panel
            logger.warning("survey year %s unavailable: %s", year, exc)
    return panel
