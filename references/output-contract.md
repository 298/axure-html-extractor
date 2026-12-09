# 输出与验收契约

用户指定了交付格式时遵循其格式，但保留以下信息。用户只要求分析时，不擅自制作 Demo。

## 最小可用结果

1. **范围与能力**：源包/版本、导出画布总数与本次分析范围、模型成功/降级、看图/运行验证能力、未覆盖内容。用户确认的历史材料单列，不进入当前需求与覆盖分母；需追溯旧稿时显式标为历史，不能与当前规则混写。
2. **页面与状态清单**：产品页面、状态、弹窗、说明材料的区分；页面 URL、元件/图片锚点。字段含原生控件值、选项、必填和约束，截图内字段注明视觉来源。
3. **关系清单**：逐条写明起点状态、触发对象/事件、完整条件、按顺序的动作和目标、结果状态、证据、确定程度。相同功能可复用，但不能合并掉分支差异。
4. **问题与覆盖**：冲突、未知、推断与不支持项；已核查区域/关系及未核查区域。保留明确分母，不用“基本准确”“零遗漏”替代范围。

字段、视图归属与因果关系是不同维度。文案全量命中只帮助发现文本遗漏；JS 中存在某字符串也不能证明用户能够看到它，更不能证明联动正确。

## 五种确定程度

| status | 含义 | 最低证据要求 |
|---|---|---|
| `observed` | 在原型运行中实际复现 | 操作前置状态、步骤、实际结果、对应截图或日志 |
| `specified` | 原型配置、批注或用户明示要求 | 明确交互定义，或原句与对象锚点；尚不宣称跑通 |
| `inferred` | 有线索的解释，仍需核查 | 原始线索、推断理由及缺少什么证据 |
| `conflict` | 证据之间尚有未解决矛盾 | 相互冲突的证据与待决定问题 |
| `unknown` | 当前不能判断 | 已查证据、无法判断原因和需补充的问题 |

一条关系混有明示与推断时，拆成独立关系或使用较弱状态，不能把整条提升为已证实。

## 可选机器格式

需要脚本校验或后续交给 Demo 实现者时，保存 UTF-8 `relations.json`：

```json
{
  "regions": [],
  "relations": [
    {
      "id": "r1",
      "page": "示例.html",
      "from_state": "未展开",
      "trigger": {"uid": "u2", "label": "功能 A", "event": "onClick"},
      "condition": "模式=标准 AND 已选中",
      "effects": [
        {"action": "show", "page": "示例.html", "uid": "u1", "label": "字段 a1"}
      ],
      "to_state": "字段已展开",
      "status": "specified",
      "evidence": [
        {"kind": "model", "page": "示例.html", "uid": "u2"}
      ]
    }
  ],
  "open_questions": []
}
```

此例仅说明格式，ID/条件必须换成实际证据；没有对应交互时不能套用 `model` 证据。字段说明：

- `page` 使用 manifest 中的精确 URL，`uid` 使用页面内真实产品对象 ID。**独立批注和连接线只作证据，不进入 trigger/effects 充当控件。** 页面级事件可用 `uid: "page"`；跳转目标页面可用 `uid: null` 和 `label`，目标须在全包页面清单中，即使本次仅提取了部分页。
- 图片内没有独立 ID 的控件：`uid: null`，写 `label`、`visual_ref`（包含图片元件、文件和局部矩形）；保留它是“图片内概念对象”的事实。
- `condition: null` 表示条件未知；`condition: "always"` 表示已明示无附加条件，两者不能混用。缺少关键条件的整条关系通常应为 `unknown`。
- `effects` 按动作顺序排列。默认 `target_kind: "product"` 表示对产品对象的操作，需要真实UID或视觉定位。toast、拨号、发通知、无需传额外内容等不指向既有画布对象的结果，写 `target_kind: "outcome", uid: null, label: "实际结果"`，无需虚构坐标；仍须有明示证据。不能用outcome绕过真实按钮/输入框定位。复杂条件可另存表达式，原句不能丢。`target_uids` 是候选，不可整组复制为同一action的确定目标。
- `evidence.kind` 可为 `model / annotation / visual / runtime / user`。model/annotation 证据必须指向可读取的真实 UID；批注 quote 必须为原文连续片段，不能是空白、人工省略号或改写。看图证据需 `artifact` 和局部定位；运行证据需 `artifact / steps / observed`；用户证据需原句和可定位的消息信息。
- 无 DOM ID 的批注可用 `visual` 证据保留原句及截图定位，此时单凭图片对应关系仍应谨慎定级；未转成精确 DOM 批注并不意味着没有明示意图，可另附可读说明。
- `conflict / unknown` 关系补 `question`；`inferred` 关系补 `reason` 与待核查点。纯文本执行者可保留原文，明确“规则已明示，但产品对象位置待视觉补齐”，由视觉协作者完成定位；不要丢掉规则或伪造坐标。`observed` 只覆盖实际走过的路径。

UID用于追溯原型中的产品对象，不是后续Demo的DOM ID。目标为一个逻辑弹层/字段组时，可以用该产品区域内真实标题或边框作定位锚点，同时用label说明整体范围；这不意味着仅显示标题那个div。触发对象则必须对应实际入口，不能把另一个弹层的标题写成按钮。

`validate` 只检查关系所引用的页面/元件、部分原文及证据字段是否完整，**不会证明引用图片真实存在、运行记录真实、条件解释正确或业务无遗漏**。它不校验 `regions`、`open_questions` 或完整 JSON Schema。不要把退出 0 当作上述各项通过。

当前关系不能用历史元件作当前操作对象或当前依据；确需留档旧规则时将整条关系标 `scope: "historical"`，单列统计。默认 current 数量与历史数量分别看 manifest，不能把 total_widgets 当当前覆盖分母。

## 静态批注与图片内控件：一个可模仿的例子

假设图 `u10` 展示一个“方式”选择器及内容区，旁边便签 `u20` 明写：“选择文本时显示输入框，最多1000字符；选择图片时显示上传框，只传1张；选择公示时无需传内容”。图内控件没有独立 DOM ID。**先看图确认区域**，再把关系分为三个条件分支；以下是示意格式，ID与区域必须替换成实际证据。

```json
{
  "relations": [
    {
      "id": "text-mode", "page": "示例.html", "status": "specified",
      "trigger": {"uid": null, "label": "方式选择", "event": "selection_changed", "visual_ref": {"image_uid": "u10", "region": [40, 80, 120, 24]}},
      "condition": "方式=文本",
      "effects": [{"action": "show", "uid": null, "label": "内容输入框，最多1000字符", "visual_ref": {"image_uid": "u10", "region": [40, 120, 240, 80]}}],
      "evidence": [{"kind": "annotation", "uid": "u20", "quote": "选择文本时显示输入框，最多1000字符"}]
    },
    {
      "id": "image-mode", "page": "示例.html", "status": "specified",
      "trigger": {"uid": null, "label": "方式选择", "event": "selection_changed", "visual_ref": {"image_uid": "u10", "region": [40, 80, 120, 24]}},
      "condition": "方式=图片",
      "effects": [{"action": "show", "uid": null, "label": "图片上传框，仅1张", "visual_ref": {"image_uid": "u10", "region": [40, 120, 240, 80]}}],
      "evidence": [{"kind": "annotation", "uid": "u20", "quote": "选择图片时显示上传框，只传1张"}]
    },
    {
      "id": "notice-mode", "page": "示例.html", "status": "specified",
      "trigger": {"uid": null, "label": "方式选择", "event": "selection_changed", "visual_ref": {"image_uid": "u10", "region": [40, 80, 120, 24]}},
      "condition": "方式=公示",
      "effects": [{"action": "not_required", "target_kind": "outcome", "uid": null, "label": "无需传额外内容"}],
      "evidence": [{"kind": "annotation", "uid": "u20", "quote": "选择公示时无需传内容"}]
    }
  ]
}
```

`region` 是图片内部的 `[x,y,w,h]`，不是页面画布坐标；区域相同可代表同一位置的互斥静态示意，不等于动态面板。不能把 `u20` 填进 trigger，也不能用一个 show 动作把三种不同结果塞进 label。实际控件有 DOM ID 时优先用真实控件 ID，图片证据仍可另留。

批注没有说切换后是否清空旧值，就保留未知，不补出 reset；“无需传内容”也不自动等于“隐藏所有旧控件”。如果尚未看图、不能确认控件与区域，把这部分写为 unknown 并说明待补证据，不伪造坐标来过检查。这样既保存已明确的业务要求，也不假装已经解决对象归属。

## 交付前的核对

先按范围检查所有待处理页面的完成状态，再对关键关系核对：

- 源证据中明确的条件、动作、目标是否都进入清单；计遗漏与误报，而不只计已写条目。
- 目标是否指向正确页面与状态，同名字段是否错配，相邻批注是否被误归属。
- 输入值、选择项、禁用/只读、隐藏内容和截图内信息是否被考虑。
- 程序行为与批注意图是否混淆；推断、冲突或能力降级是否仍被当作通过。

验证统计中，`observed`、`specified`、`inferred`、`unknown/conflict` 分开计数；只在独立建立的原型对照上谈准确率/召回率，标出样本数量和选择方式。没有独立分母时，不报告准确率。

## 依据与适用范围

目录组织遵循 [Agent Skills 格式规范](https://agentskills.io/specification)。交互的事件、用例、动作及条件分支参照 [Axure 交互文档](https://docs.axure.com/axure-rp/reference/events-cases-actions/)、[条件逻辑](https://docs.axure.com/axure-rp/reference/conditional-logic/)。这些链接用于溯源，执行本 Skill 不依赖联网或阅读外部文档。
