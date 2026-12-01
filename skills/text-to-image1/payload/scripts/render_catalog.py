# -*- coding: utf-8 -*-
"""把溯源台账渲染成 Markdown 图册，供运营挑图与法务抽查。

挑图的人只看这张图册就够了：图、提示词、依据、合规状态一屏可见。
"""
import argparse
import os

from datetime import date

ROLE_NAME = {"main": "主视觉", "variant": "候选变体", "support": "辅助插图"}


def main():
    ap = argparse.ArgumentParser(description="渲染配图图册")
    ap.add_argument("--manifest", required=True, help="溯源台账 manifest.json")
    ap.add_argument("--output", required=True, help="图册输出路径（Markdown）")
    args = ap.parse_args()

    import json
    with open(args.manifest, "r", encoding="utf-8") as f:
        m = json.load(f)

    sl = m.get("style_lock") or {}
    shots = m.get("shots") or []
    imgdir = m.get("image_dir") or "images"
    lines = []
    lines.append("# 配图图册 · %s" % (m.get("title") or "资讯配图"))
    lines.append("")
    lines.append("> 生成时间：%s　|　生成器：%s　|　候选 %d 张（已生成 %d 张）"
                 % (m.get("generated_at") or date.today().isoformat(),
                    m.get("generator") or "—", m.get("counts", {}).get("total", len(shots)),
                    m.get("counts", {}).get("generated", 0)))
    lines.append("")
    lines.append("| 项 | 内容 |")
    lines.append("|---|---|")
    lines.append("| 原文来源 | %s |" % (m.get("source_file") or "—"))
    lines.append("| 内容类型 | %s |" % (m.get("content_type_name") or m.get("content_type") or "—"))
    lines.append("| 活动标识 | %s |" % (m.get("activity_id") or "—"))
    lines.append("| 风格锁定 | %s（%s） |" % (sl.get("style_name") or "—",
                                             sl.get("lock_reason") or "—"))
    lines.append("| 配色 | %s |" % ("、".join(sl.get("palette") or []) or "—"))
    lines.append("| 光线 | %s |" % (sl.get("lighting") or "—"))
    lines.append("| 风险扫描 | %s |" % ("无阻断词 ✅" if (m.get("risk_scan") or {}).get("verdict") == "clear"
                                        else "**存在阻断词，不得交付** ❌"))
    lines.append("")
    lines.append("## 候选图")
    lines.append("")
    for s in shots:
        sid = s.get("id")
        lines.append("### %s　%s　%s" % (sid, ROLE_NAME.get(s.get("role"), s.get("role") or "—"),
                                         s.get("composition_name") or s.get("composition") or ""))
        lines.append("")
        if s.get("file"):
            lines.append("![%s](%s/%s)" % (sid, imgdir, s["file"]))
        else:
            lines.append("_（未生成，状态：%s）_" % (s.get("status") or "pending"))
        lines.append("")
        lines.append("- **画面主体**：%s" % (s.get("subject") or "—"))
        lines.append("- **场景**：%s" % (s.get("scene") or "—"))
        lines.append("- **情绪基调**：%s" % (s.get("mood") or "—"))
        lines.append("- **尺寸**：%s" % (s.get("size") or "—"))
        lines.append("- **溯源依据**：%s" % (s.get("source_excerpt") or "—"))
        rs = s.get("risk_scan") or {}
        lines.append("- **合规状态**：%s" % ("无阻断词 ✅"
                                            if not rs.get("blocked") else "**存在阻断词** ❌"))
        lines.append("")
        lines.append("<details><summary>完整提示词</summary>")
        lines.append("")
        lines.append("**中文**")
        lines.append("")
        lines.append("```")
        lines.append(s.get("prompt_zh") or "")
        lines.append("```")
        lines.append("")
        lines.append("**English**")
        lines.append("")
        lines.append("```")
        lines.append(s.get("prompt_en") or "")
        lines.append("```")
        lines.append("")
        lines.append("**负向提示词**：%s" % (s.get("negative_prompt") or "—"))
        lines.append("")
        lines.append("</details>")
        lines.append("")
    lines.append("## 溯源与合规声明")
    lines.append("")
    lines.append("- %s" % (m.get("license_note") or ""))
    if m.get("disclaimer"):
        lines.append("- %s" % m["disclaimer"])
    lines.append("- 台账文件：`%s`（含每张图的原文依据、完整提示词与风险扫描结果，可随时抽查）"
                 % os.path.basename(args.manifest))
    lines.append("")
    warn = (m.get("risk_scan") or {}).get("warned") or []
    if warn:
        lines.append("### 需人工确认项")
        lines.append("")
        for w in warn:
            lines.append("- [%s] %s：命中 %s → %s"
                         % (w.get("shot"), w.get("name"), "、".join(w.get("hits")),
                            w.get("replace_hint")))
        lines.append("")
    os.makedirs(os.path.dirname(os.path.abspath(args.output)), exist_ok=True)
    with open(args.output, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    print("图册：%s（%d 张）" % (os.path.abspath(args.output), len(shots)))


if __name__ == "__main__":
    main()
