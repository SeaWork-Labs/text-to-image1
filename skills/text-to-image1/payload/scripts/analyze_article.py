# -*- coding: utf-8 -*-
"""从资讯/活动原文生成分镜清单（shot list）与提示词清单。

--no-generate 时只产出提示词与方案，不进入图片生成环节（用户拿提示词去别处生成）。
本脚本自身不生成图片，图片由平台的图像生成能力完成。
"""
import argparse
import json
import os
import re
import sys
from datetime import date

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lib_image as L  # noqa: E402


def excerpt_for(text, keywords, limit=60):
    """截取原文中与命中关键词相关的句子，作为该图的溯源依据。"""
    for kw in keywords:
        idx = text.find(kw)
        if idx < 0:
            continue
        start = max(0, idx - 30)
        seg = text[start:idx + limit]
        seg = re.sub(r"\s+", " ", seg).strip()
        return ("…" if start > 0 else "") + seg
    body = re.sub(r"\s+", " ", text).strip()
    return body[:limit]


def main():
    ap = argparse.ArgumentParser(description="资讯/活动原文 → 分镜清单与提示词")
    ap.add_argument("--input", required=True, help="资讯原文（txt/md）")
    ap.add_argument("--output", required=True, help="shot list 输出路径（JSON）")
    ap.add_argument("--prompts", help="提示词清单输出路径（Markdown）")
    ap.add_argument("--activity-id", help="活动标识，同活动多图风格统一；缺省用标题哈希")
    ap.add_argument("--title", help="资讯标题；缺省从原文首行推断")
    ap.add_argument("--style", help="显式指定风格 code，覆盖自动锁定")
    ap.add_argument("--count", type=int, default=4, help="候选数量 3-5，默认 4")
    ap.add_argument("--size", default="1024x1024", help="图片尺寸，默认 1024x1024")
    ap.add_argument("--image-dir", default="images", help="图片输出目录（相对路径）")
    ap.add_argument("--no-generate", action="store_true",
                    help="只产出提示词方案，不进入图片生成环节")
    args = ap.parse_args()

    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    refs = L.load_references(root)
    lexicon = refs["risk_lexicon"]
    text = L.read_text(args.input)

    title = args.title or L.pick_title(text)
    activity_id = args.activity_id or ("act-" + title)
    ctype, hits = L.detect_content_type(text, refs["scene_elements"])
    ents = L.extract_entities(text)
    style = L.lock_style(activity_id, refs["style_library"], ctype, args.style)

    comps = (refs["composition_templates"].get("templates") or [])
    comp_by = {c.get("code"): c for c in comps}
    plan = (refs["composition_templates"].get("candidate_plan") or {})
    order = plan.get("recommended_order") or [c.get("code") for c in comps]
    count = max(plan.get("min_count", 3), min(plan.get("max_count", 5), args.count))

    subjects = ctype.get("subjects") or []
    subjects_en = ctype.get("subjects_en") or []
    scenes = ctype.get("scene") or []
    scenes_en = ctype.get("scene_en") or []
    props_all = ctype.get("props") or []
    props_en = ctype.get("props_en") or []
    mood = ctype.get("mood") or ""
    mood_en = ctype.get("mood_en") or ""
    # 地点线索只记入 meta 供人工参考，不写进提示词——
    # 注入具体地名的画面容易生成可识别地标，反而增加肖像权/地标类风险。

    shots = []
    for i, code in enumerate([c for c in order if c in comp_by][:count]):
        comp = comp_by[code]
        si = i % len(subjects) if subjects else 0
        ci = (i * 2 + 1) % len(scenes) if scenes else 0
        subject = subjects[si] if subjects else "与主题相关的核心主体"
        subject_en = subjects_en[si] if len(subjects_en) > si else ""
        scene = scenes[ci] if scenes else "简洁抽象背景"
        scene_en = scenes_en[ci] if len(scenes_en) > ci else ""
        pi = i % len(props_all) if props_all else 0
        props = props_all[pi:pi + 2] if props_all else []
        props_e = props_en[pi:pi + 2] if props_en else []
        spec = {"subject": subject, "subject_en": subject_en,
                "scene": scene, "scene_en": scene_en,
                "props": props, "props_en": props_e,
                "mood": mood, "mood_en": mood_en}
        zh, en = L.build_prompt(spec, style, comp, refs["scene_elements"], lexicon)
        shots.append({
            "id": "S-%02d" % (i + 1),
            "role": "main" if i == 0 else "variant",
            "composition": code,
            "composition_name": comp.get("name"),
            "subject": subject,
            "scene": scene,
            "props": props,
            "mood": mood,
            "prompt_zh": zh,
            "prompt_en": en,
            "negative_prompt": L.build_negative(lexicon),
            "size": args.size,
            "source_excerpt": excerpt_for(text, ctype.get("keywords") or []),
            "file": "",
            "status": "pending",
        })

    ir = {
        "meta": {
            "activity_id": activity_id,
            "title": title,
            "source_file": os.path.basename(args.input),
            "content_type": ctype.get("code"),
            "content_type_name": ctype.get("name"),
            "matched_keywords": hits,
            "date": date.today().isoformat(),
            "image_dir": args.image_dir,
            "entities": ents,
            "mode": "prompt_only" if args.no_generate else "full",
        },
        "style_lock": {k: v for k, v in style.items() if not k.startswith("_")},
        "shots": shots,
    }

    blocks, warns, _ = L.scan_shotlist(ir, lexicon)
    # 源材料风险识别：原文提到的品牌/IP/名人不会自动进入提示词（提示词来自要素库），
    # 但它们恰恰是「配图时最容易被误画进去」的东西——所以单独扫原文并给出回避清单。
    src_blocks, src_warns = L.scan_risk(text, lexicon)
    ir["risk_scan"] = {
        "blocked": blocks,
        "warned": warns,
        "source_blocked": src_blocks,
        "source_warned": src_warns,
        "scanned_at": date.today().isoformat(),
    }

    os.makedirs(os.path.dirname(os.path.abspath(args.output)), exist_ok=True)
    with open(args.output, "w", encoding="utf-8") as f:
        json.dump(ir, f, ensure_ascii=False, indent=2)

    if args.prompts:
        lines = ["# 配图提示词清单 · %s" % title, ""]
        if args.no_generate:
            lines.append("> 模式：**仅提示词**（--no-generate），未生成图片。可将下方提示词粘贴到任意图像生成工具使用。")
            lines.append("")
        lines.append("- 内容类型：%s（命中关键词：%s）"
                     % (ctype.get("name"), "、".join(ctype.get("keywords") or [])[:8] or "无"))
        lines.append("- 风格锁定：%s（%s）" % (style.get("style_name"), style.get("lock_reason")))
        lines.append("- 配色：%s" % L.palette_text(style.get("palette")))
        lines.append("- 光线：%s" % style.get("lighting"))
        lines.append("")
        if src_blocks or src_warns:
            lines.append("## ⚠️ 原文提及的高风险内容（画面必须回避）")
            lines.append("")
            lines.append("原文出现了下列品牌/IP/名人/敏感表述。提示词本身已不含这些词，"
                         "但生成后请核对画面中未出现对应标识或形象：")
            lines.append("")
            for it in (src_blocks + src_warns):
                lines.append("- **%s**：%s → %s"
                             % (it.get("name"), "、".join(it.get("hits")), it.get("replace_hint")))
            lines.append("")
        for s in shots:
            lines.append("## %s　%s（%s）" % (s["id"], s["composition_name"],
                                             "主视觉" if s["role"] == "main" else "候选变体"))
            lines.append("")
            lines.append("**原文依据**：%s" % s["source_excerpt"])
            lines.append("")
            lines.append("**中文提示词**")
            lines.append("")
            lines.append("```")
            lines.append(s["prompt_zh"])
            lines.append("```")
            lines.append("")
            lines.append("**English prompt**")
            lines.append("")
            lines.append("```")
            lines.append(s["prompt_en"])
            lines.append("```")
            lines.append("")
            lines.append("**负向提示词**：%s" % s["negative_prompt"])
            lines.append("")
        if warns:
            lines.append("## 需人工确认的风险提示")
            lines.append("")
            for w in warns:
                lines.append("- [%s] 命中 %s：%s → 建议：%s"
                             % (w.get("shot"), w.get("name"), "、".join(w.get("hits")),
                                w.get("replace_hint")))
            lines.append("")
        with open(args.prompts, "w", encoding="utf-8") as f:
            f.write("\n".join(lines))

    print("内容类型：%s　风格：%s　候选 %d 张" % (ctype.get("name"), style.get("style_name"), len(shots)))
    print("shot list：%s" % os.path.abspath(args.output))
    if args.prompts:
        print("提示词清单：%s" % os.path.abspath(args.prompts))

    if src_blocks or src_warns:
        print("WARN 原文提及高风险内容 %d 项，已生成画面回避清单（提示词中不含这些词）："
              % (len(src_blocks) + len(src_warns)))
        for it in (src_blocks + src_warns):
            print("  [回避] %s：%s" % (it.get("name"), "、".join(it.get("hits"))[:60]))
    if blocks:
        print("ERROR 提示词命中侵权风险阻断词，已拦截：")
        for b in blocks:
            print("  [BLOCK] %s 命中 %s → %s" % (b.get("shot"), "、".join(b.get("hits")),
                                                 b.get("replace_hint")))
        return 1
    if warns:
        print("WARN 提示词需人工确认 %d 项（详见提示词清单）" % len(warns))
    return 0


if __name__ == "__main__":
    sys.exit(main())
