---
name: om-report-hub
description: 用户手册项目的报告登记与总览索引（横切技能，不占撰写阶段）。把基础信息报告、资料可用性判定、参数差异报告、撰写建议、审校报告等单文件 HTML 统一登记到 om-project/reports.json，注入统一的「报告档案」版本头与修订记录，并渲染一份 index.html 总览，标出现行/已取代/未登记/断链/口径待回灌。当用户说“报告太多找不到/汇总报告/建索引/这份是不是最新的/报告版本乱了/口径变了要更新所有报告/新项目开工”时使用。不做内容撰写、不改报告正文结论。
---

# 报告登记与总览索引

一句话定位：**一份报告一个文件，版本活在文件里；清单是唯一事实；索引由脚本渲染，不手工维护。**

本技能不产出任何报告内容，只负责「登记 → 注入版本头 → 渲染索引 → 校验」。

## 何时被调用（三个入口）

| 时机 | 调用方 | 动作 |
|---|---|---|
| 新项目开工 | `om-source-audit` 第 0 步 | `init` 建清单 + `build` 出首版空索引 |
| 任一份 HTML 报告产出或迭代后 | 产出方 skill 收尾 | `add` 登记（同 kind 覆盖，版本自增，带 `--based-on`）+ `annotate` + `build` |
| **口径决定落地**（用户改定位/定词/定参数/改目录） | 任意阶段 | 追加 `om-project/decisions.md` 一条 D 编号 → `baseline --date <决定日期>` → `check` 列出待回灌 → 逐份回灌后 `add --based-on <基线>` → `build` |
| 用户问“哪份最新/报告都在哪/是否过期” | 用户直接触发 | `check` 先校验，再 `build` |

阶段 3（分节撰写，出 pptx）与阶段 5（索引标注，出 PDF）**不登记**。

## 六个子命令

```bash
PY=<python 解释器>

# 建清单（已存在则跳过，--force 覆盖）
$PY scripts/report_hub.py init --project-dir <工作区> --project-code DEMO-OM-001 --vehicle DEMO

# 登记或迭代一份报告（同 kind 视为同一份的迭代，不新增条目）
$PY scripts/report_hub.py add --project-dir <工作区> \
    --kind base-info --path DEMO_基础信息报告.html \
    --version v2.2 --date 2026-12-08 --status 现行 \
    --change "补 C27 七条证据" --basis "质保表核查" --based-on 2026-12-15

# 口径决定落地：推进口径基线（日期 = decisions.md 最新一条决定的日期）
$PY scripts/report_hub.py baseline --project-dir <工作区> --date 2026-12-15

# 按清单给每个 HTML 注入 meta 与「报告档案」块（幂等，可反复跑）
$PY scripts/report_hub.py annotate --project-dir <工作区>

# 交叉校验 + 渲染 index.html
$PY scripts/report_hub.py build --project-dir <工作区>

# 只校验不改文件
$PY scripts/report_hub.py check --project-dir <工作区>
```

`add` 必填：`--kind --path --version --date`。迭代时带 `--change` 与 `--basis`，否则修订记录为空；`--based-on` 填该报告内容对齐的口径基线（回灌到最新基线时等于 `reports.json` 的 `baseline`）。

## kind 枚举（固定，不新增）

| kind | 显示名 | 阶段 | 产出技能 |
|---|---|---|---|
| `base-info` | 基础信息报告 | 1 | om-source-audit |
| `availability` | 资料可用性判定 | 1 | om-source-audit |
| `param-diff` | 参数差异报告 | 1 | om-source-audit |
| `plan` | 新说明书撰写建议 | 2 | om-plan-writer |
| `toc-proposal` | 目录提案 | 2 | om-toc-proposal |
| `review` | 审校报告 | 4 | manual-review-checker |
| `reference` | 方法 / 参考文档 | 9 | — |
| `other` | 其他 | 9 | — |

新增报告类型先改脚本里的 `KINDS`，再改本表，两处必须同步。

**每个项目必备的标准报告**（脚本 `STANDARD_REPORTS`）：`base-info` 基础信息报告、`availability` 资料可用性判定、`param-diff` 参数差异报告。缺任一项 `check` 报「标准缺项」。`review`、`plan`、`toc-proposal` 按项目阶段产出，不属必备。

## 硬规则

1. **文件名不带版本与日期**。`DEMO_基础信息报告.html`，不是 `DEMO基础信息报告_v1_20261208.html`。版本只在文件内与清单里。
2. **单文件迭代**：同一 kind 永远只有一个文件。改内容就地改，版本 +0.1，修订记录追加一行。
3. **旧版全文不保留**，只留修订记录的文字摘要。交付节点（交客户版、终稿）才另存快照到 `_snapshot/`，快照不进清单、不进索引。
4. **报告档案块由脚本生成**，不手写。手工改会被下次 `annotate` 覆盖。
5. **清单是唯一事实**。文件与清单不一致时，以 `check` 报出的差异为准，不要凭印象补。
6. **口径基线必须显形**：`reports.json` 顶层 `baseline` = 最近一条口径决定的日期；每份报告 `based_on` = 其内容对齐的基线。`based_on < baseline` 即「待回灌」，`check` / `build` 必报，索引页黄色徽标 + KPI 计数。**「更新所有内容」= 跑 `check` 清掉全部待回灌**，不是凭印象逐份翻。
7. **决定先入台账**：任何口径变更先在 `om-project/decisions.md` 追加 D 编号（决定 / 作废了什么 / 影响对象），再改 `baseline`；不得只改某一份报告。
8. **更新必须全量同步**（用户 2026-12-15）：信息/资料更新时，把受影响的所有资料一起改到位——`decisions.md`、`reports.json baseline`、`base-info`、`plan`、`toc-draft` / `toc-proposal.json`、`terminology`、`open-items`、`sources-map`、`materials-ledger`、相关小节初稿；改完 `check`（待回灌 0 / 标准缺项 0）→ `annotate` → `build`。**影响面不确定时先问用户**，不要只改当轮点名的那一份。

## 校验的差异（必须显形，不许静默）

| 差异 | 含义 | 索引表现 |
|---|---|---|
| 断链 | 清单有记录、文件不存在 | 红色徽标 |
| 未登记 | 文件在、清单无记录 | 黄色徽标 |
| 多版本 | 同 kind 存在多份 | 日期最新判现行，其余灰显「已取代」 |
| 待回灌 | `based_on < baseline`，或未声明 `based_on` | 卡片黄色徽标 + KPI +「口径待回灌」区 |
| 标准缺项 | 必备标准报告（base-info / availability / param-diff）未登记 | 「标准报告缺项」区 |

判定口径：**断链按文件系统判断**，所以 xlsx 类报告（如目录提案）同样适用；
**未登记只扫 `*.html`**，避免把清单、数据表等附件类 xlsx 误报成未登记。
**待回灌**不校验 `reference` / `other`（方法文档不随口径变）、`已取代` 条目，以及标了 `"frozen": true` 的条目（**临时产物，冻结不回灌**，索引灰徽标「临时产物 · 不回灌」；解除冻结需用户明确指示）。

## 与其它技能的接口

- `om-source-audit`：第 0 步复制项目包模板（五件套，含 `reports.json`）后跑 `init`；产出基础信息报告后跑 `add`。
- `om-plan-writer`：`build.py` 出 HTML 之后跑 `add`（kind=`plan`）。
- `manual-review-checker`：出审校报告之后跑 `add`（kind=`review`）。
- 临时报告（如参数差异报告）：由产出方手动跑 `add`，kind 用 `param-diff`。

## 验收判据

1. `python scripts/report_hub.py --help` 正常输出六个子命令（init / add / baseline / annotate / build / check）。
2. 对同一目录连跑两次 `annotate`，文件内 `omr:start` 块数量仍为 1（幂等）。
3. `build` 后 `index.html` 顶部 KPI 的「已登记」数等于 `reports.json` 的 `reports` 长度。
4. 故意改错一条 `path`，`build` 必须在「待处理」区列出断链，且 KPI 断链数 +1。
5. 故意放一个未登记的 HTML，`build` 必须在「待处理」区列出未登记。
6. 索引页链接一律 `target="_blank"`，不用 iframe（`file://` 下 iframe 同源受限）。
7. 把 `baseline` 改到某报告 `based_on` 之后，`check` 必须列出该报告「待回灌」，`build` 索引出现黄色「待回灌」徽标且 KPI 计数 +1；回灌并 `add --based-on` 后归零。
8. 删掉清单里 `availability` 一条，`check` 必须报「标准缺项」。
