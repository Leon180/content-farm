---
name: topics
description: Discover trending and engaging video topics for short-form content
allowed-tools: WebSearch, Read, Write
argument-hint: "[category] [--count N]"
---

Find trending video topics. Category: $ARGUMENTS

## Categories

These categories are for the entertainment channel; the 學科地圖 education channel picks topics with its own dual-track method, not this skill. If no category is specified, cover all of the entertainment channel's focus categories (set 2026-11-17):

| Category | Scope |
|---|---|
| `ai` | AI tools, AI news with a human angle, what AI changes for ordinary people |
| `money` | 搞錢: side hustles, how businesses actually make money, pricing tricks, personal finance stories (no investment advice) |
| `relationships` | 情感: dating, friendship, family, workplace psychology |
| `fitness` | 健身健康: training, diet myths, sleep, body science |
| `gaming` | 遊戲: game industry stories, design secrets, records, controversies |
| `film` | 電影: behind-the-scenes, box-office stories, hidden details, industry economics |
| `history` | 歷史八卦: gossip, scandals and odd true stories of historical figures |

The older generic 冷知識 verticals (`science`, `space`, `culture`) are saturated, so cover them only when asked by name.

## Process

1. **Search for trends** — run WebSearch queries:
   - `"trending [category] topics 2026 YouTube shorts"` (English)
   - `"[category] 冷知識 熱門話題"` (zh-TW)
   - `"viral [category] facts most people don't know"`
   - `"Reddit TIL [category]"` for counter-intuitive facts
   - For `money`: also search `"副業 真實收入"`, `"商業模式 怎麼賺錢"`
   - For `relationships`: also search `"Dcard 感情 熱門"`, `"PTT 感情版"`
   - For `gaming` / `film`: also search `"遊戲 幕後 冷知識"`, `"電影 幕後 彩蛋"`, `"票房 失敗 原因"`
   - For `history`: also search `"歷史人物 八卦"`, `"歷史 野史 真相"`

2. **Filter for short-form potential** — good topics have:
   - A clear hook (surprising fact, counter-intuitive truth, mystery)
   - Explainable in 30-90 seconds
   - Visual potential (can find stock footage)
   - Emotional arc (curiosity → surprise → understanding)

3. **Score each topic** (internal, don't show scores):
   - Hook strength: does it stop scrolling?
   - Shareability: would someone send this to a friend?
   - Visual potential: can we find footage?
   - Uniqueness: not already overdone on YouTube?

4. **Output format** — print a ranked list:

```
## [Category] — 推薦主題

1. **[Topic Title in zh-TW]**
   Hook: [one-sentence hook that would open the video]
   Why: [why this topic works for short-form]
   Keywords: [English keywords for stock footage search]

2. **[Topic Title]**
   ...
```

5. **Save to file** — write the full list to `topics_YYYYMMDD.md` in the project root

## Taiwan Localization

- Include at least 1-2 topics per batch with a **Taiwan angle**
- Taiwan angle examples: "台灣全球第X名", "台灣在這件事上領先全球", "台灣人不知道的台灣冷知識"
- Use Taiwan-specific terms (計程車 not 出租車, 捷運 not 地鐵)
- Connect global facts to Taiwan when natural (e.g., "全球只有X個國家做到，台灣是其中之一")

## Guidelines

- Aim for 5-8 topics per category
- Topics should be timeless (not news-dependent) unless specifically trending
- Prefer topics with a "wow factor" or counter-intuitive angle
- Avoid topics that require complex visual effects (animation-heavy)
- Each topic should be self-contained (no Part 1/Part 2)
- Consider zh-TW audience interests and cultural relevance
- Prefer suspense-reveal (懸念揭曉) topics over listicle-style ("X個你不知道的...")
- Within each category, prefer angles few channels cover; skip anything that is the same generic 冷知識 every channel already posts
