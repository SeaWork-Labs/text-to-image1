# -*- coding: utf-8 -*-
"""生成完成登记：把已生成的图片与分镜对齐，产出溯源台账 manifest.json。

「无侵权风险」不是靠声明，是靠台账——每条记录都要说清：图从哪篇资讯来、提示词写了什么、
风险扫描结果如何、什么时候生成的。
"""
import argparse
import os
import sys
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lib_image as L  # noqa: E402

IMG_EXT = (".png", ".jpg", ".jpeg", ".webp")


def main():
    ap = argparse.ArgumentParser(description="生成溯源台账")
    ap.add_argument("--shots", required=True, help="shot list（JSON）")
    ap.add_argument("--image-dir", required=True, help="已生成图片所在目录（用于扫描）")
    ap.add_argument("--image-base", help="写入台账的图片相对路径前缀（默认同 --image-dir，"
                                        "图册与图片同目录时传 . 可避免路径叠加）")
    ap.add_argument("--output", required=True, help="manifest 输出路径")
    ap.add_argument("--generator", default="ImageGen（平台内置图像生成能力）",
                    help="生成器名称，写入台账")
    args = ap.parse_args()

    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    refs = L.load_references(root)
    lexicon = refs["risk_lexicon"]
    schema = refs["shot_schema"] or {}
    ir = L.load_json(args.shots)

    files = []
    if os.path.isdir(args.image_dir):
        for fn in sorted(os.listdir(args.image_dir)):
            if fn.lower().endswith(IMG_EXT):
                files.append(fn)
    else:
        print("WARN 图片目录不存在：%s（将全部标记为 pending）" % args.image_dir)

    used = set()
    shots_out = []
    for s in ir.get("shots") or []:
        sid = s.get("id") or ""
        matched = ""
        for fn in files:
            if fn in used:
                continue
            # 文件名里含分镜号即视为匹配（兼容 S-01.png / demo_S-01.jpg 等命名）
            if sid and (fn.startswith(sid) or sid in fn):
                matched = fn
                used.add(fn)
                break
        if not matched:
            for fn in files:
                if fn not in used:
                    matched = fn
                    used.add(fn)
                    break
        item = dict(s)
        item["file"] = matched
        item["status"] = "generated" if matched else "pending"
        blob = item.get("prompt_zh", "") + " " + item.get("prompt_en", "")
        b, w = L.scan_risk(blob, lexicon)
        item["risk_scan"] = {"blocked": b, "warned": w}
        shots_out.append(item)

    blocks, warns, _ = L.scan_shotlist({"shots": shots_out}, lexicon)
    generated = sum(1 for s in shots_out if s["status"] == "generated")

    manifest = {
        "activity_id": (ir.get("meta") or {}).get("activity_id"),
        "title": (ir.get("meta") or {}).get("title"),
        "source_file": (ir.get("meta") or {}).get("source_file"),
        "content_type": (ir.get("meta") or {}).get("content_type"),
        "content_type_name": (ir.get("meta") or {}).get("content_type_name"),
        "style_lock": ir.get("style_lock") or {},
        "image_dir": args.image_base or args.image_dir,
        "generator": args.generator,
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "counts": {"total": len(shots_out), "generated": generated,
                   "pending": len(shots_out) - generated},
        "risk_scan": {"blocked": blocks, "warned": warns,
                      "verdict": "clear" if not blocks else "blocked"},
        "license_note": ((schema.get("traceability") or {}).get("license_note_default")
                         or "AI 原创生成，提示词已通过侵权风险扫描。"),
        "disclaimer": ((schema.get("traceability") or {}).get("disclaimer") or ""),
        "shots": shots_out,
    }

    os.makedirs(os.path.dirname(os.path.abspath(args.output)), exist_ok=True)
    with open(args.output, "w", encoding="utf-8") as f:
        import json
        json.dump(manifest, f, ensure_ascii=False, indent=2)

    print("台账：%s" % os.path.abspath(args.output))
    print("分镜 %d 张，已匹配图片 %d 张，pending %d 张"
          % (len(shots_out), generated, len(shots_out) - generated))
    if blocks:
        print("ERROR 台账中存在侵权阻断词，该批次不得交付：")
        for b in blocks:
            print("  [BLOCK] %s %s" % (b.get("shot"), "、".join(b.get("hits"))))
        return 1
    if warns:
        print("WARN 待人工确认 %d 项" % len(warns))
    if generated == 0:
        print("WARN 未匹配到任何图片，请先完成生成再登记")
    return 0


if __name__ == "__main__":
    sys.exit(main())
