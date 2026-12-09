---
name: axure-html-extractor
description: Use when interpreting static Axure RP exported HTML or ZIP prototypes, especially multi-screen canvases, annotated screenshots, dialogs, conditional fields, and UX requirements for an interactive demo. Dynamic panel behavior and complex animation are out of scope.
metadata:
  version: "1.0.0"
---

# Axure 原型信息提取

Extract product information from Axure HTML for knowledge bases and interactive demos.

目标：提取页面、字段及基础业务关系，让后续实现者知道“哪个对象，在什么条件下，发生什么变化”。脚本整理事实；你解释意图。**说明这条规则的便签，与被操作的产品控件是两个对象。**

范围：静态画布、截图、批注、箭头、业务状态示意、基础跳转/弹窗/字段联动。动态面板运行机制和复杂动效不解析。Python 3.9+，读取模型需 Node.js 18+；无第三方依赖。视觉核验需浏览器/看图能力。仅运行可信导出；Node `vm` 不是安全隔离。

## 一条常用执行路径

`<SKILL_DIR>` 为本文件所在目录，命令中换成实际路径；无需复制代码。Windows 可使用已验证的 `python`。

1. **提取。** 指定可信 ZIP 或导出目录，使用新输出目录。只按用户范围工作，不自动制作 Demo。

   ```bash
   python3 "<SKILL_DIR>/scripts/axure_extract.py" extract "<输入.zip或目录>" --out "<新输出目录>"
   ```

   用户确认画布上方负 y 是历史废稿时，追加 `--history-above-origin`。这是材料约定，不是所有 Axure 的默认规则。`--page "名称或URL片段"` 可重复，限定提取范围；manifest 同时保留全包页清单与本次范围。非空输出目录会被拒绝，重跑换新目录。
2. **看概览，再按角色读取。** 先看 `manifest.json` 中的范围、当前/历史数量、模型状态与警告。重名页传精确 URL，避免仅凭标题。随后：

   ```bash
   python3 "<SKILL_DIR>/scripts/axure_extract.py" summary "<输出目录>" --page "<页面.html>"
   python3 "<SKILL_DIR>/scripts/axure_extract.py" query "<输出目录>" --page "<页面.html>" --role annotation
   python3 "<SKILL_DIR>/scripts/axure_extract.py" query "<输出目录>" --page "<页面.html>" --role connector
   ```

   查询默认返回轻量信息，20 项一页；按 `next_offset` 继续 `--offset N`，不要把截断当作读完。还可用 `--text "关键词"`、重复 `--uid u123` 或 `--box X Y W H` 定位；box 使用画布坐标。`--full` 才读取原始样式与线段明细，`--include-history` 才查询已分离的历史材料。完整 `pages/*.json` 是取证存储，不要求一次全文读入。
3. **建立产品视图与关系。** 先阅读 [关系判读](references/interpretation.md)。区分画布文件、产品页面、静态业务状态、弹窗及说明。角色筛选是线索：普通矩形批注可能仍是 `content`，不能只读 `annotation` 就认为看完了全部规则。
4. **按需补视觉证据。** 图片内字段、箭头交汇/两端多候选、嵌入页、坐标警告或视图归属不清时看图或渲染局部。摘要给出画布边界；宽画布用分区截图或调整视口，确认右侧与底部未裁掉。箭头输出的是两端几何候选，尚未证明方向或因果。没有看图能力就记录缺口并交给有视觉能力的协作者，不发明控件身份。
5. **表达结果。** 按 [输出契约与静态示例](references/output-contract.md) 记录触发、分支、动作、目标和证据。同一控件的互斥结果拆条。需要机器结果时可运行：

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

脚本只有这一份来源；不写 Axure 安装目录、不改全局配置。修改后运行 `python3 -m unittest discover -s "<SKILL_DIR>/tests" -v`，再对受影响的代表性真实场景核验；不为每个客户特例堆叠规则或后置检查。当前验证以静态 RP9 导出为主；其他版本/平台不据此宣称已验证。
