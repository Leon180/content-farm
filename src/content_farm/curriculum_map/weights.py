"""職類→學科權重的來源切換器.

有兩套權重：
  * ``hand``  —— subject_map 裡手寫的規則，涵蓋全部 204 個職類
  * ``onet``  —— 由 O*NET 知識重要性評分推導，涵蓋 152 個職類、68.6% 的年薪資總額

O*NET 是外部實證來源，優先採用；它沒涵蓋到的職類回退到手寫規則，否則會憑空
損失三成薪資總額，讓排序偏向 O*NET 剛好涵蓋到的那些行業。

`WeightSource.HAND` 保留下來當對照組 —— 兩套跑出來的差異就是結論對假設的敏感度。
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path

from content_farm.curriculum_map import subject_map

logger = logging.getLogger(__name__)

DEFAULT_ONET_WEIGHTS_PATH = Path("data/curriculum_map/onet_weights.json")


class WeightSource(str, Enum):
    ONET = "onet"   # O*NET 優先、手寫回退
    HAND = "hand"   # 全部使用手寫規則


@dataclass
class WeightResolver:
    """依來源回傳某個職類的學科權重，並記錄每個職類實際用了哪一套。"""

    source: WeightSource = WeightSource.ONET
    onet_weights: dict[str, dict[str, float]] = field(default_factory=dict)
    _used_onet: set[str] = field(default_factory=set, repr=False)
    _used_hand: set[str] = field(default_factory=set, repr=False)

    @classmethod
    def load(
        cls,
        source: WeightSource = WeightSource.ONET,
        weights_path: Path | None = None,
    ) -> "WeightResolver":
        onet: dict[str, dict[str, float]] = {}
        if source is WeightSource.ONET:
            path = weights_path or DEFAULT_ONET_WEIGHTS_PATH
            if path.exists():
                payload = json.loads(path.read_text(encoding="utf-8"))
                onet = payload.get("derived_weights", {})
                logger.info("載入 O*NET 權重 %d 個職類（%s）", len(onet), path)
            else:
                logger.warning("找不到 %s，全部回退到手寫權重", path)
        return cls(source=source, onet_weights=onet)

    def weights_for(self, occupation_name: str) -> dict[str, float]:
        if self.source is WeightSource.ONET:
            derived = self.onet_weights.get(occupation_name)
            if derived:
                self._used_onet.add(occupation_name)
                return dict(derived)
        hand = subject_map.subject_weights(occupation_name)
        if hand:
            self._used_hand.add(occupation_name)
        return hand

    def provenance(self) -> dict[str, int]:
        return {
            "onet": len(self._used_onet),
            "hand_fallback": len(self._used_hand),
        }

    def describe(self) -> str:
        counts = self.provenance()
        if self.source is WeightSource.HAND:
            return f"手寫權重（{counts['hand_fallback']} 職類）"
        return (
            f"O*NET 優先（{counts['onet']} 職類）＋手寫回退"
            f"（{counts['hand_fallback']} 職類）"
        )
