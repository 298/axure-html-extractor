---
name: axure-html-extractor
description: Use when interpreting static Axure RP exported HTML or ZIP prototypes, especially multi-screen canvases, annotated screenshots, dialogs, conditional fields, and UX requirements for an interactive demo. Dynamic panel behavior and complex animation are out of scope.
metadata:
  version: "1.1.0"
---

# Axure 原型信息提取

Extract product information from Axure HTML for knowledge bases and interactive demos.

目标：把用户范围内的原型整理成可接手的产品材料，让后续实现者知道“哪个对象，在什么条件下，发生什么变化”。脚本整理事实；你组织业务含义。**说明这条规则的便签，与被操作的产品控件是两个对象。**

范围：静态画布、截图、批注、箭头、业务状态示意、基础跳转/弹窗/字段联动。动态面板运行机制和复杂动效不解析。Python 3.9+，读取模型需 Node.js 18+；无第三方依赖。视觉核验需浏览器/看图能力。仅运行可信导出；Node `vm` 不是安全隔离。

## 一条常用执行路径

`<SKILL_DIR>` 为本文件所在目录，命令中换成实际路径；无需复制代码。Windows 可使用已验证的 `python`。

先明确用户要整理的功能、材料范围和用途；未指定格式时按最小产品说明交付，不自动制作 Demo。用户不必先给页面、元件或分支清单：从指定入口或材料清单定位候选，随阅读建立业务结构。只有不同解释会改变任务边界时才补问；源中缺失的业务决定留待确认。

1. **取证。** 先核对已有结果是否适用；需要提取时，指定可信 ZIP 或导出目录，使用新输出目录，只处理用户范围内的相关材料。

   ```bash
   python3 "<SKILL_DIR>/scripts/axure_extract.py" extract "<输入.zip或目录>" --out "<新输出目录>"
   ```

   用户确认画布上方负 y 是历史废稿时，追加 `--history-above-origin`。这是材料约定，不是所有 Axure 的默认规则。`--page "名称或URL片段"` 可重复，限定提取范围；manifest 同时保留全包页清单与本次范围。非空输出目录会被拒绝，重跑换新目录。
2. **定位后定向读取。** 看 `manifest.json` 中的范围、当前和历史数量、模型状态与警告。标题只作线索，尤其是同名页，查询使用 `pages[].url`。在范围说明中记录相关候选的纳入、排除理由或待核查状态。可能影响交付又无法排除的材料，补读最小上下文。按需选用下面的命令。

   ```bash
   python3 "<SKILL_DIR>/scripts/axure_extract.py" summary "<输出目录>" --page "<页面.html>"
   python3 "<SKILL_DIR>/scripts/axure_extract.py" query "<输出目录>" --page "<页面.html>" --view --limit 12
   python3 "<SKILL_DIR>/scripts/axure_extract.py" query "<输出目录>" --page "<页面.html>" --uid u123 --full
   ```

   - 找区域先用 `summary`。读内容可用 `query --view`，按画布从上到下、同高从左到右排列。可加 `--text "关键词"`、重复 `--uid u123`、`--role connector` 或 `--box X Y W H`。框选只命中左上角，宽高须非负。遇到 `crossing` 按列出的 UID 去掉框选回查，`unlocated`、`incomplete_size` 或 `requires_visual` 非零时补查无框结果或看图。
   - 默认 20 项，`truncated=true` 时保持筛选和模式，用 `--offset N` 接续 `next_offset`。视图的 `next` 和 `full` 行给出脚本后的参数。将示例 UID 换成实际值。正文默认仅当前稿，`--include-history` 才追加历史分组。页首提示有页面级备注、注释或事件时，在 `evidence_file` 指向的 JSON 定向查对应键。
   - 不加 `--view` 返回原顺序的轻量 JSON。需要原始样式、线段或折叠内容时按 URL 和 UID 用 `--full`。视图与 `--full`、`--output-file` 互斥。已有足够依据就直接整理，无需通读整页或重复读取两种格式。
3. **按功能建立对象、状态与规则。** 阅读 [关系判读](references/interpretation.md)，区分画布文件、产品页面、静态业务状态、弹窗及说明。围绕当前业务问题读取；发现关联状态、引用、条件缺口或冲突时定向补证并回修业务结构，不先假定已懂全包。角色筛选是线索：普通矩形批注可能仍是 `content`，不能只读 `annotation` 就认为看完了全部规则。
4. **按需补视觉证据。** 文字不足且影响实现时，沿 `Images` 索引查看可信本地图或局部画布。优先核实图中字段、箭头两端、嵌入页及归属不明的状态。非图片角色的 SVG 也可能含文字或位图。宽画布核对右侧和底部是否裁掉。箭头端点只是几何候选。按[看图方法](references/interpretation.md#按需看图)记录可读范围和来源。缺图、无视觉能力或预算不足时写明缺口，保留文字已能确定的要求。不要默认外传材料。
5. **整合交付并核对范围。** 按 [输出契约与静态示例](references/output-contract.md) 说明功能、对象/状态、字段约束、规则差异、来源及问题，让接手者无需再拼接几份页面摘要。同一控件的互斥结果拆条，静态要求直接表达。结束时回查相关材料候选和关键业务问题；未核查内容明确限制完整性，不能把自选已读范围当用户范围。需要机器结果时可运行：

   ```bash
   python3 "<SKILL_DIR>/scripts/axure_extract.py" validate "<relations.json>" --evidence "<输出目录>"
   ```

   它只守引用/角色/证据的基本底线，不证明业务语义准确。退出 0 为该项检查通过，1 为关系信息有缺陷，2 为输入/运行错误。提取退出 0 也需看 manifest 的降级与警告。

## 够用的边界

- 有 `interaction_cases` 时保留其条件与动作顺序；没有时走静态批注意图路径，不把无程序事件误当作无产品要求。未实际操作的关系不能标为 `observed`。
- 历史证据仍保留；当前统计、区域候选与默认查询共用同一 `current` 范围。隐藏元件不等于历史废稿，不能据此删除。
- `canvas_bbox` 合成普通静态 HTML 父级偏移；表格子项与零原点分组据此处理。`model_parent_uid` 表示复用身份，不自动加到 CSS 坐标上。非普通变换、布局未确定时按 `geometry_status` 与警告补视觉判断，不把脚本当完整浏览器。
- `region_candidates` 是几何辅助，不是页面识别结论。先明确产品视图，再归属字段与批注；没有足够依据时保留候选与问题。
- `--no-model` 可显式降级为 HTML/CSS，交互覆盖成为未知。模型失败保留错误及可读取部分；不要自行重写第二套解析器掩盖问题。

## 维护

脚本只有这一份来源；不写 Axure 安装目录、不改全局配置。修改脚本后运行 `python3 -m unittest discover -s "<SKILL_DIR>/tests" -v`，再核验受影响的代表性真实场景；指引改动检查实际使用与交付，不以格式检查代替业务效果。不为每个客户特例堆叠规则或后置检查。当前验证以静态 RP9 导出为主；其他版本/平台不据此宣称已验证。
