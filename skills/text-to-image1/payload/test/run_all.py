# -*- coding: utf-8 -*-
"""一键验证：分析链路 → 提示词校验 → 台账与图册 → 侵权拦截 → 误报回归 → 源码零外网。

重点有两类反向断言：
1. 该拦的必须拦下（品牌/IP/艺术家/真人/敏感词/候选不足/构图单一…）
2. 不该拦的绝不能拦（负向提示词里的 "no logo"、英文里的 "context" 等）
「无侵权风险」这条验收标准，只有第 1 类成立才谈得上；只有第 2 类成立才用得住。
"""
import copy
import json
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PY = sys.executable
SCRIPTS = os.path.join(ROOT, "scripts")
EXAMPLES = os.path.join(ROOT, "examples")
TESTDIR = os.path.dirname(os.path.abspath(__file__))

NET_PAT = re.compile(r"\brequests\b|\burllib\b|\bsocket\b|http\.client|https?://")
fails, oks = [], 0


def run(args, cwd=ROOT):
    p = subprocess.run([PY] + args, cwd=cwd, capture_output=True, text=True, encoding="utf-8")
    return p.returncode, (p.stdout or "") + (p.stderr or "")


def expect(name, cond, detail=""):
    global oks
    if cond:
        oks += 1
        print("  [OK]   %s" % name)
    else:
        fails.append(name)
        print("  [FAIL] %s %s" % (name, detail))


def make(ir, name):
    path = os.path.join(TESTDIR, "bad_%s.json" % name)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(ir, f, ensure_ascii=False, indent=2)
    return path


def base_ir():
    return json.load(open(os.path.join(EXAMPLES, "demo_shotlist.json"), encoding="utf-8"))


print("[1/6] 分析链路（原文 → 分镜与提示词，期望 EXIT 0）")
rc, out = run(["scripts/analyze_article.py", "--input", os.path.join(EXAMPLES, "demo_资讯原文.txt"),
               "--output", os.path.join(EXAMPLES, "demo_shotlist.json"),
               "--prompts", os.path.join(EXAMPLES, "demo_提示词清单.md"),
               "--activity-id", "2026城市数字经济峰会", "--count", "4"])
expect("分析退出码为 0", rc == 0, out[-400:])
ir = base_ir()
expect("内容类型识别为「会议/论坛」", ir["meta"]["content_type"] == "conference",
       ir["meta"]["content_type"])
expect("时间线索抽取正确", ir["meta"]["entities"]["time_hint"] == "2026年10月18日",
       str(ir["meta"]["entities"]))
expect("地点前缀污染已剥离", ir["meta"]["entities"]["place_hint"] == "南京市",
       str(ir["meta"]["entities"]))
expect("候选数量在 3-5 之间", 3 <= len(ir["shots"]) <= 5, str(len(ir["shots"])))
expect("风格已锁定且记录了原因", bool(ir["style_lock"].get("style_code"))
       and bool(ir["style_lock"].get("lock_reason")), str(ir["style_lock"]))

print("\n[2/6] 提示词校验（期望 ERROR 0 / WARN 0）")
rc, out = run(["scripts/check_shots.py", "--shots", os.path.join(EXAMPLES, "demo_shotlist.json"),
               "--report", os.path.join(EXAMPLES, "demo_核验报告.md")])
expect("校验退出码为 0", rc == 0, out[-400:])
expect("无 ERROR 无 WARN", "ERROR 0 / WARN 0" in out, out[-300:])
expect("英文提示词为纯英文（无中文混排）",
       not any(re.search(r"[\u4e00-\u9fa5]", s["prompt_en"]) for s in ir["shots"]))
expect("每条分镜都有负向提示词",
       all(s.get("negative_prompt") for s in ir["shots"]))
expect("每条分镜都有原文依据",
       all(s.get("source_excerpt") for s in ir["shots"]))
expect("构图种类 ≥3", len({s["composition"] for s in ir["shots"]}) >= 3)

print("\n[3/6] 风格锁定确定性（同活动多图统一）")
_, out1 = run(["scripts/analyze_article.py", "--input", os.path.join(EXAMPLES, "demo_资讯原文.txt"),
               "--output", os.path.join(TESTDIR, "lock_a.json"),
               "--activity-id", "固定活动A", "--count", "3"])
_, out2 = run(["scripts/analyze_article.py", "--input", os.path.join(EXAMPLES, "demo_资讯原文.txt"),
               "--output", os.path.join(TESTDIR, "lock_b.json"),
               "--activity-id", "固定活动A", "--count", "3"])
a = json.load(open(os.path.join(TESTDIR, "lock_a.json"), encoding="utf-8"))
b = json.load(open(os.path.join(TESTDIR, "lock_b.json"), encoding="utf-8"))
expect("同 activity_id 两次运行风格一致",
       a["style_lock"]["style_code"] == b["style_lock"]["style_code"],
       "%s vs %s" % (a["style_lock"]["style_code"], b["style_lock"]["style_code"]))
expect("同活动多图共用一套 style_lock",
       a["style_lock"] == b["style_lock"])
_, out3 = run(["scripts/analyze_article.py", "--input", os.path.join(EXAMPLES, "demo_资讯原文.txt"),
               "--output", os.path.join(TESTDIR, "lock_c.json"),
               "--style", "ink_wash", "--count", "3"])
c = json.load(open(os.path.join(TESTDIR, "lock_c.json"), encoding="utf-8"))
expect("--style 可显式覆盖锁定结果", c["style_lock"]["style_code"] == "ink_wash",
       c["style_lock"]["style_code"])

print("\n[4/6] 侵权与质量拦截（该拦的必须拦下）")


def inject_text(ir, field, text, shot_index=0):
    ir["shots"][shot_index][field] = ir["shots"][shot_index][field] + " " + text


cases = [
    ("brand", lambda i: inject_text(i, "prompt_zh", "画面中出现 Nike 运动鞋"), "品牌名 Nike"),
    ("brand_en", lambda i: inject_text(i, "prompt_en", "with an Apple iPhone on the desk"),
     "英文品牌名 Apple/iPhone"),
    ("ip", lambda i: inject_text(i, "subject", "皮卡丘形象"), "受版权 IP 形象"),
    ("artist", lambda i: inject_text(i, "prompt_zh", "宫崎骏的风格"), "艺术家个人风格"),
    ("celebrity", lambda i: inject_text(i, "prompt_zh", "周杰伦的肖像"), "真实人物姓名与肖像"),
    ("sensitive", lambda i: inject_text(i, "prompt_zh", "血腥暴力场面"), "敏感内容"),
    ("too_few", lambda i: i.update({"shots": i["shots"][:2]}), "候选只剩 2 张"),
    ("same_comp", lambda i: [s.update({"composition": "center_hero"}) for s in i["shots"]],
     "全部同一构图"),
    ("no_negative", lambda i: i["shots"][0].update({"negative_prompt": ""}), "缺负向提示词"),
    ("no_excerpt", lambda i: i["shots"][0].update({"source_excerpt": ""}), "缺溯源依据"),
    ("short_en", lambda i: i["shots"][0].update({"prompt_en": "tech blue"}), "英文提示词过短"),
    ("short_zh", lambda i: i["shots"][0].update({"prompt_zh": "科技风"}), "中文提示词过短"),
    ("no_main", lambda i: [s.update({"role": "variant"}) for s in i["shots"]], "没有主视觉"),
]
for name, mutate, desc in cases:
    it = copy.deepcopy(base_ir())
    mutate(it)
    path = make(it, name)
    rc, out = run(["scripts/check_shots.py", "--shots", path])
    expect("拦截：%s" % desc, rc == 1, "退出码 %d" % rc)

# 中英混排是 WARN 级（不阻断但必须提示），用 --strict 验证能被拦下
mixed = copy.deepcopy(base_ir())
inject_text(mixed, "prompt_en", "主色调 blue")
rc, out = run(["scripts/check_shots.py", "--shots", make(mixed, "mixed_lang"), "--strict"])
expect("拦截（strict）：英文提示词混入中文", rc == 1, "退出码 %d" % rc)

# 源材料风险：原文的品牌/IP/名人不会进提示词，但必须被识别并给出画面回避清单
risky = os.path.join(TESTDIR, "risky_source.txt")
with open(risky, "w", encoding="utf-8") as f:
    f.write("标题：某品牌联名活动\n本次活动由小米与迪士尼联合推出米老鼠主题周边，\n"
            "宣传画面参考宫崎骏的动画风格，并邀请周杰伦担任代言人。\n")
risky_out = os.path.join(TESTDIR, "risky_shots.json")
risky_prompts = os.path.join(TESTDIR, "risky_prompts.md")
rc, out = run(["scripts/analyze_article.py", "--input", risky, "--output", risky_out,
               "--prompts", risky_prompts, "--count", "3"])
expect("原文含风险词不阻断生成（画面可规避）", rc == 0, out[-400:])
rd = json.load(open(risky_out, encoding="utf-8"))
expect("原文风险被识别（品牌/IP/艺术家/名人 ≥4 类）",
       len(rd["risk_scan"]["source_blocked"]) >= 4,
       str([b["category"] for b in rd["risk_scan"]["source_blocked"]]))
expect("生成的提示词本身不含风险词",
       not rd["risk_scan"]["blocked"], str(rd["risk_scan"]["blocked"]))
expect("提示词清单含「画面必须回避」清单",
       "画面必须回避" in open(risky_prompts, encoding="utf-8").read())

print("\n[5/6] 误报回归（不该拦的绝不能拦）")
clean = copy.deepcopy(base_ir())
clean["shots"][0]["negative_prompt"] = "no logo, no watermark, no brand marks, no recognizable real person, no signature"
rc, out = run(["scripts/check_shots.py", "--shots", make(clean, "neg_safe")])
expect("负向提示词里的 no logo 不误报（自己不能拦自己）", rc == 0, out[-500:])

ctx = copy.deepcopy(base_ir())
ctx["shots"][2]["prompt_en"] += ", complete environmental context with texture details"
rc, out = run(["scripts/check_shots.py", "--shots", make(ctx, "ctx_safe")])
expect("environmental context 不被当成图内文字 text", rc == 0, out[-500:])

ch = copy.deepcopy(base_ir())
ch["shots"][1]["prompt_zh"] += "画面中出现中国风的灯笼与窗花"
rc, out = run(["scripts/check_shots.py", "--shots", make(ch, "cn_safe")])
expect("正常中文描述（灯笼/窗花）不误报", rc == 0, out[-500:])

print("\n[6/6] 台账、图册与源码扫描")
rc, out = run(["scripts/register_manifest.py", "--shots", os.path.join(EXAMPLES, "demo_shotlist.json"),
               "--image-dir", EXAMPLES, "--image-base", ".",
               "--output", os.path.join(EXAMPLES, "demo_manifest.json")])
expect("台账生成成功", rc == 0, out[-300:])
mf = json.load(open(os.path.join(EXAMPLES, "demo_manifest.json"), encoding="utf-8"))
expect("台账记录许可声明", bool(mf.get("license_note")))
expect("台账含风险扫描结论", mf["risk_scan"]["verdict"] == "clear", str(mf["risk_scan"]))
expect("台账图片匹配数≥1", mf["counts"]["generated"] >= 1, str(mf["counts"]))
rc, out = run(["scripts/render_catalog.py", "--manifest", os.path.join(EXAMPLES, "demo_manifest.json"),
               "--output", os.path.join(EXAMPLES, "demo_图册.md")])
expect("图册渲染成功", rc == 0, out[-300:])
cat = open(os.path.join(EXAMPLES, "demo_图册.md"), encoding="utf-8").read()
expect("图册含图片引用与合规声明", "![" in cat and "溯源与合规声明" in cat)
expect("图册记录了风格锁定与配色", "风格锁定" in cat and "配色" in cat)

offenders = []
for fn in sorted(os.listdir(SCRIPTS)):
    if fn.endswith(".py"):
        body = open(os.path.join(SCRIPTS, fn), encoding="utf-8").read()
        for m in NET_PAT.finditer(body):
            offenders.append("%s:%d %s" % (fn, body[:m.start()].count("\n") + 1, m.group(0)))
        for mod in ("import requests", "import numpy", "from PIL", "import PIL"):
            if mod in body:
                offenders.append("%s 引入 %s" % (fn, mod))
expect("scripts/ 零网络调用、零第三方依赖", not offenders, str(offenders))

print("\n" + "=" * 60)
print("通过 %d 项，失败 %d 项" % (oks, len(fails)))
if fails:
    for f in fails:
        print("  FAILED: %s" % f)
    sys.exit(1)
print("全部通过")
sys.exit(0)
