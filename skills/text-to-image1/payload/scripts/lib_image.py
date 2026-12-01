# -*- coding: utf-8 -*-
"""文生图要素抽取、风格锁定、提示词拼装与侵权风险扫描。

设计边界：
- 本模块不生成图片（生成由平台的图像生成能力完成），只负责「把文章变成安全、可用的提示词」。
- 纯标准库、零第三方依赖、零网络请求。
- 规则全部来自 references/*.json，改规则不改代码。
"""
import hashlib
import json
import os
import re

ERROR, WARN, INFO = "ERROR", "WARN", "INFO"


def load_references(root):
    refs = {}
    for name in ("style_library", "risk_lexicon", "scene_elements",
                 "composition_templates", "shot_schema"):
        path = os.path.join(root, "references", name + ".json")
        try:
            with open(path, "r", encoding="utf-8") as f:
                refs[name] = json.load(f)
        except Exception:
            refs[name] = {}
    return refs


def load_json(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def read_text(path):
    with open(path, "r", encoding="utf-8", errors="ignore") as f:
        return f.read()


def _strip(s):
    return re.sub(r"\s+", "", s or "")


# --------------------------------------------------------------------------
# 内容识别与要素抽取
# --------------------------------------------------------------------------

def detect_content_type(text, scene_elements):
    """按关键词命中数判定内容类型；全不命中则回落到 general。"""
    types = scene_elements.get("content_types") or []
    best, best_hits = None, 0
    for t in types:
        hits = [k for k in (t.get("keywords") or []) if k and k in text]
        if len(hits) > best_hits:
            best, best_hits = t, len(hits)
    if not best:
        best = scene_elements.get("default_type") or {
            "code": "general", "name": "通用资讯", "subjects": [], "scene": [],
            "props": [], "mood": "清晰、协调、易读", "recommended_styles": []}
        best_hits = 0
    return best, best_hits


_PLACE_PREFIX_NOISE = ("由", "在", "于", "从", "向", "到", "至", "和", "与", "及",
                       "或", "对", "为", "把", "被", "让", "使", "给", "等", "的", "是")


def extract_entities(text):
    """抽取时间与地点线索（确定性规则）。

    用固定宽度负向后瞻排除「由南京市」「在…中心」这类把动词和前缀一起吞掉的误匹配。
    """
    dates = re.findall(r"(20\d{2})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日?", text)
    months = re.findall(r"(?<![\u4e00-\u9fa5])(\d{1,2})\s*月\s*(\d{1,2})\s*日", text)
    places = re.findall(r"(?<![\u4e00-\u9fa5])([\u4e00-\u9fa5]{2,6}(?:市|区|县|省))", text)
    # 「由南京市」这类把介词/动词一起吞掉的匹配，剥掉首字还原为干净地名
    places = [p[1:] if p[:1] in _PLACE_PREFIX_NOISE else p for p in places]
    orgs = re.findall(r"(?<![\u4e00-\u9fa5])([\u4e00-\u9fa5]{2,10}(?:公司|集团|研究院|大学|学院|协会|基金会))",
                      text)
    time_hint = ""
    if dates:
        y, m, d = dates[0]
        time_hint = "%s年%s月%s日" % (y, m, d)
    elif months:
        m, d = months[0]
        time_hint = "%s月%s日" % (m, d)
    place_hint = places[0] if places else ""
    orgs = [o for o in dict.fromkeys(orgs)][:3]
    return {"time_hint": time_hint, "place_hint": place_hint, "orgs": orgs}


def pick_title(text):
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        m = re.match(r"^(?:标题|主题)\s*[:：]\s*(.+)$", line)
        if m:
            return m.group(1).strip()
    for line in text.splitlines():
        line = line.strip()
        if line and len(line) <= 40 and not line.startswith(("#", "-", "一、", "1.")):
            return line
    return "资讯配图"


# --------------------------------------------------------------------------
# 风格锁定
# --------------------------------------------------------------------------

def lock_style(activity_id, style_library, content_type=None, explicit=None):
    """按 activity_id 稳定哈希锁定风格——同活动每次结果一致。

    explicit 优先；其次取内容类型推荐风格中的第一个；最后哈希兜底。
    """
    styles = style_library.get("styles") or []
    if not styles:
        return {}
    by_code = {s.get("code"): s for s in styles}
    if explicit and explicit in by_code:
        chosen, reason = by_code[explicit], "显式指定 --style %s" % explicit
    else:
        rec = (content_type or {}).get("recommended_styles") or []
        rec = [c for c in rec if c in by_code]
        if rec:
            chosen = by_code[rec[0]]
            reason = "内容类型「%s」推荐风格" % ((content_type or {}).get("name") or "")
        else:
            h = int(hashlib.md5((activity_id or "").encode("utf-8")).hexdigest()[:8], 16)
            chosen = styles[h % len(styles)]
            reason = "按 activity_id 稳定哈希锁定（同活动多图风格统一）"
    return {
        "style_code": chosen.get("code"),
        "style_name": chosen.get("name"),
        "palette": chosen.get("palette") or [],
        "lighting": chosen.get("lighting") or "",
        "lighting_en": chosen.get("lighting_en") or "",
        "composition_language": chosen.get("prompt_zh") or "",
        "lock_reason": reason,
        "_prompt_zh": chosen.get("prompt_zh") or "",
        "_prompt_en": chosen.get("prompt_en") or "",
    }


def palette_text(palette, lang="zh"):
    if not palette:
        return ""
    if lang == "en":
        return "primary colors " + ", ".join(palette)
    return "主色调 " + "、".join(palette)


# --------------------------------------------------------------------------
# 提示词拼装
# --------------------------------------------------------------------------

def build_prompt(spec, style, comp, scene_elements, lexicon):
    """拼装中英双语提示词。结构：风格 + 主体 + 场景 + 道具 + 情绪 + 构图 + 配色 + 光线 + 安全后缀。"""
    mood = spec.get("mood") or ""
    mood_palette = (scene_elements.get("mood_to_palette") or {}).get(mood, "")
    props = "、".join(spec.get("props") or [])
    parts_zh = [
        style.get("_prompt_zh") or style.get("composition_language") or "",
        spec.get("subject") or "",
        spec.get("scene") or "",
        props,
        mood + ("（%s）" % mood_palette if mood_palette else ""),
        comp.get("prompt_zh") or "",
        palette_text(style.get("palette")),
        style.get("lighting") or "",
        comp.get("negative_bias") or "",
        "高清细节，构图完整",
        lexicon.get("mandatory_safe_suffix_zh") or "原创构图，无版权风险，商业可用",
    ]
    # 英文侧只使用 *_en 要素：中文混入英文提示词会显著降低主流图像模型的生成质量，
    # 因此宁可用泛化英文兜底，也不做中英混排。
    parts_en = [
        style.get("_prompt_en") or "",
        spec.get("subject_en") or "a core visual subject related to the topic",
        spec.get("scene_en") or "clean uncluttered background",
        ", ".join(spec.get("props_en") or []),
        spec.get("mood_en") or "",
        comp.get("prompt_en") or "",
        palette_text(style.get("palette"), "en"),
        style.get("lighting_en") or style.get("lighting") or "",
        "high detail, complete composition",
        lexicon.get("mandatory_safe_suffix_en") or "original composition, copyright-clear, commercial use safe",
    ]
    zh = "，".join([p for p in parts_zh if p and _strip(p)])
    en = ", ".join([p for p in parts_en if p and p.strip()])
    zh = re.sub(r"，{2,}", "，", zh).strip("，")
    en = re.sub(r",\s*,+", ",", en).strip(", ")
    return zh, en


def build_negative(lexicon):
    return "%s | %s" % (lexicon.get("negative_prompt_zh") or "",
                        lexicon.get("negative_prompt_en") or "")


# --------------------------------------------------------------------------
# 侵权风险扫描
# --------------------------------------------------------------------------

def _keyword_hit(keyword, text):
    """英文关键词按词边界匹配，中文按子串匹配。

    不这么做的话 "environmental context" 会被当成图内文字 "text" 命中，
    "portrait of" 也可能被无关短语误伤——英文子串匹配是这套扫描最大的误报源。
    """
    if re.fullmatch(r"[A-Za-z0-9 ._\-]+", keyword or ""):
        pat = r"(?<![A-Za-z0-9])" + re.escape(keyword) + r"(?![A-Za-z0-9])"
        return re.search(pat, text) is not None
    return bool(keyword) and keyword in text


def scan_risk(text, lexicon):
    """返回 (blocks, warns)：blocks 为必须拦截的命中，warns 为需人工确认的命中。"""
    blocks, warns = [], []
    for cat in (lexicon.get("categories") or []):
        hits = [k for k in (cat.get("keywords") or []) if _keyword_hit(k, text)]
        if not hits:
            continue
        item = {"category": cat.get("code"), "name": cat.get("name"),
                "hits": hits, "replace_hint": cat.get("replace_hint", "")}
        (blocks if cat.get("severity") == "block" else warns).append(item)
    return blocks, warns


NEGATIVE_KEYS = ("negative_prompt",)


def positive_text_of(shot):
    """只取正向提示词与画面要素做风险扫描。

    关键：负向提示词里必然含 "no logo""no real person" 等词，
    若把它一起扫描，等于用安全护栏把自己拦死——这是必须排除的。
    """
    parts = [shot.get("prompt_zh") or "", shot.get("prompt_en") or "",
             shot.get("subject") or "", shot.get("scene") or "",
             shot.get("mood") or "", " ".join(shot.get("props") or [])]
    return " ".join(parts)


def scan_shotlist(ir, lexicon):
    """对 shot list 的正向文本做风险扫描，返回 (blocks, warns, detail_by_shot)。"""
    blocks, warns, detail = [], [], {}
    for s in ir.get("shots") or []:
        b, w = scan_risk(positive_text_of(s), lexicon)
        detail[s.get("id")] = {"blocks": b, "warns": w}
        for item in b:
            item = dict(item, shot=s.get("id"))
            blocks.append(item)
        for item in w:
            item = dict(item, shot=s.get("id"))
            warns.append(item)
    return blocks, warns, detail
