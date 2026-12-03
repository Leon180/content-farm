"""以 O*NET 的職業知識評分取代手寫的職類→學科權重.

手寫權重是整份分析最脆弱的一環：它決定了每個學科「支撐多少經濟規模」，
卻沒有任何外部驗證。O*NET 對每個職業的 33 個知識領域都有實證的重要性評分
（Importance，1–5 量表，由在職者與職業分析師評定），正好可以取代它。

接法：
    台灣職類（中華民國職業標準分類，ISCO-08 相容的 4 位碼）
      → 取前 3 碼（ISCO 小類）
      → ISCO-08 ↔ SOC-2010 對照表
      → O*NET-SOC 職業的知識重要性評分
      → 依下表折算成台灣課綱學科

資料來源：
    O*NET 30.3 Database（美國勞工部，公開授權）
    ISCO-08 ↔ SOC-2010 crosswalk（iscoCrosswalks R 套件，源自 ibs.org.pl）
    職業名稱代碼一覽表（勞動部 114 年職類別薪資調查）

限制必須講清楚：
  * O*NET 描述的是**美國**職業的知識需求，不是台灣的。同名職業的技能組成
    可能不同（尤其服務業與受法規影響的職業）。
  * 對照表只到 ISCO 3 位小類，同一小類內的職類會拿到相同的知識輪廓。
  * O*NET 的 "English Language" 指的是「本國語文」能力（文法、寫作、字詞），
    對台灣情境應對應到國文；外語能力另有 "Foreign Language"。
"""

from __future__ import annotations

import logging
from typing import Final

logger = logging.getLogger(__name__)

ONET_VERSION: Final = "30.3"
ONET_TEXT_URL: Final = "https://www.onetcenter.org/dl_files/database/db_30_3_text.zip"
CROSSWALK_SOURCE: Final = "iscoCrosswalks 1.0.0 (CRAN)，ISCO-08 3 位 ↔ SOC-2010"

# 只取 Importance 量表；Level 量表衡量的是熟練度而非需求強度。
IMPORTANCE_SCALE_ID: Final = "IM"

# O*NET 知識領域 → 課綱學科。權重和不必為 1：一個知識領域可以同時餵養兩科。
# 未列出的領域（管理、行政、客服、人資、銷售、媒體、哲學宗教、教育訓練）
# 沒有對應的中學學科，計算時直接忽略，並回報被忽略的重要性總量。
KNOWLEDGE_TO_SUBJECT: Final[dict[str, dict[str, float]]] = {
    "Mathematics": {"數學": 1.0},
    "Physics": {"物理": 1.0},
    "Chemistry": {"化學": 1.0},
    "Biology": {"生物": 1.0},
    "Geography": {"地理": 1.0},
    "History and Archeology": {"歷史": 1.0},
    "English Language": {"國文": 1.0},
    "Foreign Language": {"英文": 1.0},
    "Computers and Electronics": {"資訊/程式": 0.8, "物理": 0.2},
    "Telecommunications": {"資訊/程式": 0.6, "物理": 0.4},
    "Engineering and Technology": {"物理": 0.5, "數學": 0.25, "生活科技": 0.25},
    "Mechanical": {"生活科技": 0.6, "物理": 0.4},
    "Building and Construction": {"生活科技": 0.7, "物理": 0.3},
    "Production and Processing": {"生活科技": 0.8, "化學": 0.2},
    "Food Production": {"生活科技": 0.5, "生物": 0.3, "化學": 0.2},
    "Design": {"藝術/設計": 0.8, "數學": 0.2},
    "Fine Arts": {"藝術/設計": 1.0},
    "Economics and Accounting": {"公民/經濟": 0.7, "數學": 0.3},
    "Law and Government": {"公民/經濟": 1.0},
    "Sociology and Anthropology": {"公民/經濟": 0.7, "歷史": 0.3},
    "Psychology": {"公民/經濟": 0.6, "生物": 0.4},
    "Medicine and Dentistry": {"生物": 0.8, "化學": 0.2},
    "Therapy and Counseling": {"健康/體育": 0.6, "生物": 0.4},
    "Public Safety and Security": {"健康/體育": 0.7, "公民/經濟": 0.3},
    "Transportation": {"地理": 0.6, "生活科技": 0.4},
}

# 這些領域沒有對應的中學學科，但仍占掉職業的知識重要性。
UNMAPPED_KNOWLEDGE: Final[frozenset[str]] = frozenset(
    {
        "Administration and Management",
        "Administrative",
        "Customer and Personal Service",
        "Personnel and Human Resources",
        "Sales and Marketing",
        "Communications and Media",
        "Philosophy and Theology",
        "Education and Training",
    }
)


# 中華民國職業標準分類保留了一批**自訂擴充碼**，不是標準 ISCO-08 小類
# （例如 1200 中階主管、2500 資訊及通訊專業人員、791x/792x/793x 技藝工作人員）。
# 這張表把它們對到語意最接近的標準 ISCO 小類；一對多時取平均。
TAIWAN_EXTENSION_TO_ISCO: Final[dict[str, tuple[str, ...]]] = {
    "120": ("121", "122", "132", "134"),  # 中階主管（經理）—— 跨管理職的聚合類
    "250": ("251", "252"),                # 資訊及通訊專業人員聚合類
    "217": ("216",),                      # 產品／平面／室內設計師 → 建築師與設計師
    "229": ("226",),                      # 治療師、營養師、勞安管理師 → 其他醫療專業
    "239": ("235",),                      # 補教業教師 → 其他教學專業
    "329": ("325",),                      # 牙醫助理、病歷管理 → 其他醫療助理專業
    "351": ("351",),                      # 標準碼，僅為顯式列出
    "491": ("441",),                      # 人事事務人員 → 其他事務支援
    "499": ("441",),                      # 郵件投遞、教務人員 → 其他事務支援
    "519": ("516",),                      # 按摩師、殯葬、寵物美容 → 其他個人服務
    "529": ("524",),                      # 電話行銷、加油站服務員 → 其他銷售
    "540": ("541",),                      # 保全、警衛、救生員 → 保護服務
    "599": ("524",),                      # 其他服務及銷售
    "601": ("613",),                      # 園藝及農牧業生產 → 混合作物與畜牧
    "740": ("741",),                      # 電力電子資通訊裝修 → 電氣設備安裝維修
    "791": ("751",),                      # 食品製造處理、產品分級 → 食品加工
    "792": ("752",),                      # 木材處理、家具木工 → 木工
    "793": ("753",),                      # 服飾打樣、製鞋、鞣革 → 成衣及有關工作
    "799": ("754",),                      # 消毒及除蟲 → 其他技藝工作
    "820": ("821",),                      # 組裝人員、半導體產線 → 裝配工
    "930": ("933",),                      # 勞力工、理貨、行李搬運 → 運輸及倉儲勞力工
    "950": ("961",),                      # 廢棄物收集分類 → 廢棄物處理
    "990": ("962",),                      # 廚房幫工、收票員、停車場管理 → 其他基層工作
}

# 少數職類在代碼表裡的名稱與統計表不同，無法自動比對，直接指定。
UNMATCHED_NAME_TO_ISCO: Final[dict[str, tuple[str, ...]]] = {
    "生產機械設備操作人員、剪裁或裁縫人員": ("815",),  # 紡織及成衣機械操作
    "光學鏡片製作人員": ("731",),                      # 精密儀器製作
}


def resolve_isco_groups(code: str | None, occupation_name: str) -> tuple[str, ...]:
    """回傳該職類應查詢的標準 ISCO 三位小類清單。"""
    if code:
        prefix = code[:3]
        mapped = TAIWAN_EXTENSION_TO_ISCO.get(prefix)
        if mapped:
            return mapped
        return (prefix,)
    return UNMATCHED_NAME_TO_ISCO.get(occupation_name, ())


def soc_lookup_keys(soc_code: str) -> tuple[str, ...]:
    """SOC 查詢鍵，由精確到粗略。

    交叉表用的是 SOC-2010，O*NET 30.3 用 SOC-2018，部分職業重新編碼過
    （例如醫師由 29-1061 改為 29-1211/1216）。逐級退到 broad group 與
    minor group 前綴，可以救回大部分改編過的職業。
    """
    return (soc_code, soc_code[:5], soc_code[:4])


def subject_weights_from_importance(
    importance: dict[str, float], *, floor: float = 1.0
) -> dict[str, float]:
    """把一個職業的 33 個知識重要性評分折算成學科權重（總和為 1）。

    `floor` 扣掉量表下界：O*NET 的 Importance 最低分是 1（Not Important），
    直接加總會讓所有職業看起來都需要所有知識。扣掉之後才是「高於基線的需求」。
    """
    subject_score: dict[str, float] = {}
    for element, value in importance.items():
        weights = KNOWLEDGE_TO_SUBJECT.get(element)
        if not weights:
            continue
        excess = max(value - floor, 0.0)
        if excess <= 0:
            continue
        for subject, share in weights.items():
            subject_score[subject] = subject_score.get(subject, 0.0) + excess * share

    total = sum(subject_score.values())
    if not total:
        return {}
    return {subject: score / total for subject, score in subject_score.items()}


def unmapped_share(importance: dict[str, float], *, floor: float = 1.0) -> float:
    """回報有多少「高於基線的知識需求」落在沒有對應學科的領域上。"""
    mapped = 0.0
    unmapped = 0.0
    for element, value in importance.items():
        excess = max(value - floor, 0.0)
        if element in KNOWLEDGE_TO_SUBJECT:
            mapped += excess
        elif element in UNMAPPED_KNOWLEDGE:
            unmapped += excess
    total = mapped + unmapped
    return unmapped / total if total else 0.0
