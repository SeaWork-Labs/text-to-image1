# 示例说明

本目录是一份**完整跑通链路**的示例产出，来源是 `demo_资讯原文.txt`（虚构的「2026 城市数字经济峰会」资讯）。

| 文件 | 是什么 |
|---|---|
| `demo_资讯原文.txt` | 输入：一篇活动资讯原文 |
| `demo_shotlist.json` | 分镜清单（4 张候选的完整提示词与要素） |
| `demo_提示词清单.md` | 给人看的提示词清单（含溯源依据、负向提示词） |
| `demo_核验报告.md` | 校验报告（候选数、构图多样性、侵权扫描结论） |
| `demo_S-01.jpg` / `demo_S-02.jpg` / `demo_S-03.jpg` | 实际生成的 3 张候选图（S-04 保留 pending，演示"先出提示词、后挑图生成"的用法） |
| `demo_manifest.json` | 溯源台账：原文来源、风格锁定、完整提示词、风险扫描、许可声明 |
| `demo_图册.md` | 渲染出的配图图册（运营挑图 / 法务抽查用） |

## 复现命令

```bash
# 1. 原文 → 分镜与提示词（--no-generate 时只出提示词、不进入生成环节）
python scripts/analyze_article.py \
    --input examples/demo_资讯原文.txt \
    --output examples/demo_shotlist.json \
    --prompts examples/demo_提示词清单.md \
    --activity-id "2026城市数字经济峰会" --count 4

# 2. 校验（侵权扫描 + 候选数 + 构图多样性 + 提示词质量）
python scripts/check_shots.py --shots examples/demo_shotlist.json --report examples/demo_核验报告.md

# 3. 生成图片（由平台的图像生成能力完成，本技能脚本不联网）
#    生成后登记台账
python scripts/register_manifest.py \
    --shots examples/demo_shotlist.json \
    --image-dir examples --image-base . \
    --output examples/demo_manifest.json

# 4. 渲染图册
python scripts/render_catalog.py --manifest examples/demo_manifest.json --output examples/demo_图册.md
```

## 示例实测结果

- 内容类型自动识别为**会议/论坛**，风格锁定为**科技蓝光影**（同活动多图共用一套风格）
- 4 张候选、4 种不同构图（中心主体 / 左图右文留白 / 场景全景 / 概念象征）
- 侵权扫描：提示词阻断词 **0**，原文提到的高风险内容 **0**
- 生成 3 张，S-04 保留 pending

## 关于示例图的两个提醒

1. **示例图带有生成器水印**（右下角"AI 生成"标识）。这是平台生成环节自带的，负向提示词无法去除。正式使用时请按发布渠道确认水印是否可接受。
2. **S-01 的画面里出现了模型自行添加的文字**（讲台上的名牌）。负向提示词能降低概率但无法完全消除，这也是技能把「图内文字」列为需人工确认项的原因——发布前请务必肉眼核对。
