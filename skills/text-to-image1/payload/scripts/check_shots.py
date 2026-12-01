# -*- coding: utf-8 -*-
"""分镜清单验收自检。

把「无侵权风险」「多候选可挑」「同活动风格统一」三条落成可执行断言：
- 侵权阻断词命中 → 直接判失败，不进入生成环节
- 候选数量与构图多样性 → 保证真的是「供挑」而不是同一张图换措辞
- 风格锁定与溯源依据 → 保证可追溯、可举证
"""
import argparse
import json
import os
import re
import sys
from datetime import date

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lib_image as L  # noqa: E402

ROLE_NAME = {"main": "主视觉", "variant": "候选变体", "support": "辅助插图"}


def validate(ir, refs):
    issues = []
    lexicon = refs["risk_lexicon"]
    gates = (refs["shot_schema"] or {}).get("quality_gates") or {}
    comps = {c.get("code") for c in (refs["composition_templates"] or {}).get("templates") or []}
    styles = {s.get("code") for s in (refs["style_library"] or {}).get("styles") or []}

    meta = ir.get("meta") or {}
    for k in ("activity_id", "title", "source_file", "content_type"):
        if not meta.get(k):
            issues.append((L.ERROR, "M-%s" % k.upper(), "meta.%s 为空" % k))

    sl = ir.get("style_lock") or {}
    if not sl:
        issues.append((L.ERROR, "S-STYLE", "缺少 style_lock，无法保证同活动多图风格统一"))
    elif sl.get("style_code") and sl["style_code"] not in styles:
        issues.append((L.ERROR, "S-STYLE-CODE",
                       "style_code=%r 不在风格库内" % sl.get("style_code")))
    if not sl.get("lock_reason"):
        issues.append((L.WARN, "S-STYLE-REASON", "未记录风格锁定原因，不利于复盘"))

    shots = ir.get("shots") or []
    mn = gates.get("min_shots", 3)
    mx = gates.get("max_shots", 5)
    if len(shots) < mn:
        issues.append((L.ERROR, "SH-COUNT", "候选仅 %d 张，少于下限 %d——达不到「供挑」" % (len(shots), mn)))
    if len(shots) > mx:
        issues.append((L.WARN, "SH-COUNT", "候选 %d 张超过上限 %d，挑选成本上升" % (len(shots), mx)))
    if gates.get("require_one_main") and not any(s.get("role") == "main" for s in shots):
        issues.append((L.ERROR, "SH-MAIN", "没有标注 main 主视觉，运营无从下手"))

    ids, seen = set(), set()
    for s in shots:
        sid = s.get("id")
        if not sid:
            issues.append((L.ERROR, "SH-ID", "存在无 id 的分镜"))
            continue
        if sid in seen:
            issues.append((L.ERROR, "SH-ID-DUP", "分镜 id 重复：%s" % sid))
        seen.add(sid)
        ids.add(sid)
        if not re.match(r"^S-\d{2,}$", str(sid)):
            issues.append((L.WARN, "SH-ID-FMT", "分镜 %s 的 id 不符合 S-xx 格式" % sid))
        if s.get("composition") and comps and s["composition"] not in comps:
            issues.append((L.WARN, "SH-COMP-%s" % sid,
                           "分镜 %s 的 composition=%r 不在构图模板内" % (sid, s.get("composition"))))
        zh = L._strip(s.get("prompt_zh"))
        if len(zh) < 30:
            issues.append((L.ERROR, "SH-PROMPT-ZH-%s" % sid,
                           "分镜 %s 中文提示词仅 %d 字（<30），信息量不足以稳定出图" % (sid, len(zh))))
        en = (s.get("prompt_en") or "").strip()
        if len(en) < 40:
            issues.append((L.ERROR, "SH-PROMPT-EN-%s" % sid,
                           "分镜 %s 英文提示词仅 %d 字符（<40）" % (sid, len(en))))
        if re.search(r"[\u4e00-\u9fa5]", en):
            issues.append((L.WARN, "SH-PROMPT-MIX-%s" % sid,
                           "分镜 %s 英文提示词混入中文，主流图像模型对中英混排的理解与出图质量明显下降，"
                           "请改为纯英文（配色与光线也要用英文）" % sid))
        if not (s.get("negative_prompt") or "").strip():
            issues.append((L.ERROR, "SH-NEG-%s" % sid,
                           "分镜 %s 缺少负向提示词，无法压制水印/文字/畸形等风险" % sid))
        if not (s.get("source_excerpt") or "").strip():
            issues.append((L.ERROR, "SH-SRC-%s" % sid,
                           "分镜 %s 未记录原文依据，无法证明画面与资讯相关" % sid))
        if not re.match(r"^\d{3,4}x\d{3,4}$", str(s.get("size") or "")):
            issues.append((L.WARN, "SH-SIZE-%s" % sid,
                           "分镜 %s 的 size=%r 不符合 WxH 格式" % (sid, s.get("size"))))

    distinct = {s.get("composition") for s in shots}
    need = gates.get("min_distinct_compositions", 3)
    if len(distinct) < need:
        issues.append((L.ERROR, "SH-DISTINCT",
                       "仅 %d 种构图（需 ≥%d）——只换提示词措辞不算多候选" % (len(distinct), need)))

    blocks, warns, _ = L.scan_shotlist(ir, lexicon)
    for b in blocks:
        issues.append((L.ERROR, "RISK-BLOCK-%s" % (b.get("shot") or ""),
                       "分镜 %s 命中侵权阻断词「%s」（%s）：%s"
                       % (b.get("shot"), "、".join(b.get("hits")), b.get("name"),
                          b.get("replace_hint"))))
    for w in warns:
        issues.append((L.WARN, "RISK-WARN-%s" % (w.get("shot") or ""),
                       "分镜 %s 命中「%s」（%s）：%s"
                       % (w.get("shot"), "、".join(w.get("hits")), w.get("name"),
                          w.get("replace_hint"))))
    return issues, blocks, warns


def build_report(ir, refs, issues, blocks, warns):
    meta = ir.get("meta") or {}
    sl = ir.get("style_lock") or {}
    shots = ir.get("shots") or []
    lines = ["# 配图方案 · 核验报告", ""]
    lines.append("- 资讯：%s" % (meta.get("title") or "—"))
    lines.append("- 活动标识：%s" % (meta.get("activity_id") or "—"))
    lines.append("- 内容类型：%s" % (meta.get("content_type_name") or meta.get("content_type") or "—"))
    lines.append("- 原文来源：%s" % (meta.get("source_file") or "—"))
    lines.append("- 模式：%s" % ("仅提示词" if meta.get("mode") == "prompt_only" else "出图 + 台账"))
    lines.append("")
    errs = [i for i in issues if i[0] == L.ERROR]
    lines.append("## 一、结论")
    lines.append("")
    lines.append("**%s**　ERROR %d 项 / WARN %d 项" % ("PASS" if not errs else "FAIL", len(errs),
                                                       len([i for i in issues if i[0] == L.WARN])))
    lines.append("")
    lines.append("| 指标 | 实测 | 门槛 | 结论 |")
    lines.append("|---|---|---|---|")
    rows = [
        ("候选数量", len(shots), "3-5", 3 <= len(shots) <= 5),
        ("构图种类", len({s.get("composition") for s in shots}), "≥3",
         len({s.get("composition") for s in shots}) >= 3),
        ("含主视觉", "是" if any(s.get("role") == "main" for s in shots) else "否", "是",
         any(s.get("role") == "main" for s in shots)),
        ("侵权阻断词", len(blocks), "0", not blocks),
        ("待确认风险", len(warns), "—", True),
        ("风格锁定", sl.get("style_name") or "—", "已锁定", bool(sl.get("style_code"))),
    ]
    for n, v, g, ok in rows:
        lines.append("| %s | %s | %s | %s |" % (n, v, g, "✅" if ok else "❌"))
    lines.append("")
    lines.append("## 二、候选一览")
    lines.append("")
    lines.append("| ID | 角色 | 构图 | 主体 | 提示词长度 | 溯源 |")
    lines.append("|---|---|---|---|---|---|")
    for s in shots:
        lines.append("| %s | %s | %s | %s | %d 字 | %s |"
                     % (s.get("id"), ROLE_NAME.get(s.get("role"), s.get("role")),
                        s.get("composition_name") or s.get("composition"),
                        s.get("subject"), len(L._strip(s.get("prompt_zh"))),
                        "有" if s.get("source_excerpt") else "无"))
    lines.append("")
    lines.append("## 三、问题清单")
    lines.append("")
    lines.append("### ERROR（%d）" % len(errs))
    lines.append("")
    if errs:
        for lv, code, msg in errs:
            lines.append("- `%s` %s" % (code, msg))
    else:
        lines.append("- 无")
    lines.append("")
    wn = [i for i in issues if i[0] == L.WARN]
    lines.append("### WARN（%d）" % len(wn))
    lines.append("")
    if wn:
        for lv, code, msg in wn:
            lines.append("- `%s` %s" % (code, msg))
    else:
        lines.append("- 无")
    lines.append("")
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser(description="分镜清单验收自检")
    ap.add_argument("--shots", required=True, help="shot list（JSON）")
    ap.add_argument("--report", help="核验报告输出路径")
    ap.add_argument("--strict", action="store_true", help="存在 WARN 也判失败")
    args = ap.parse_args()
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    refs = L.load_references(root)
    ir = L.load_json(args.shots)
    issues, blocks, warns = validate(ir, refs)
    errs = [i for i in issues if i[0] == L.ERROR]
    report = build_report(ir, refs, issues, blocks, warns)
    if args.report:
        os.makedirs(os.path.dirname(os.path.abspath(args.report)), exist_ok=True)
        with open(args.report, "w", encoding="utf-8") as f:
            f.write(report)
    print("候选 %d 张 / 侵权阻断 %d / 待确认 %d / ERROR %d / WARN %d"
          % (len(ir.get("shots") or []), len(blocks), len(warns), len(errs),
             len([i for i in issues if i[0] == L.WARN])))
    for lv, code, msg in issues:
        print("  [%s] %s %s" % (lv, code, msg))
    if errs:
        return 1
    if args.strict and any(i[0] == L.WARN for i in issues):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
