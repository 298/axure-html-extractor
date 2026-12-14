# axure-html-extractor

**Axure 原型信息提取**

让 AI 阅读 Axure HTML 导出，把分散在文字、截图、批注和交互配置里的产品信息整理成可回查的交接材料。

<!-- README-I18N:START -->

**简体中文** | [English](./README.en.md)

<!-- README-I18N:END -->

**v1.2.0** 支持按原型目录连续阅读。整理大型原型时，可以分批写入成果，保存阅读位置后在新会话中继续。

## 开始使用

在支持 Skill 和本地文件的 AI 工具里加载本目录，提供可信的导出 ZIP 或保留资源的导出目录，说明范围和交付方式。阅读截图需要视觉能力。具体工作方法见 [SKILL.md](SKILL.md)。

> 请读完“下单”章节，包括截图和批注，整理成供同事使用的中文 Markdown。保留条件、单位、不同状态和可回查来源。

小页面可直接交付。大型原型按作者目录分批阅读，边读边写。后页补充前页时局部更新。换会话时保留原件、提取证据、成果和简短书签。

## 在命令行试读

需要 Python 3.9+。读取模型还需 Node.js 18+，无需第三方依赖。在本目录运行，替换示例路径，使用原件之外的新输出目录。

```bash
python3 scripts/axure_extract.py extract "prototype.zip" --out "evidence" --brief
python3 scripts/axure_extract.py toc "evidence"
python3 scripts/axure_extract.py read "evidence"
```

以上读取全范围的第一批。限定章节时给 `toc` 加 `--chapter "完整目录路径"`，用返回的 `start:` 替换第三条命令中的 `read "evidence"`。后续按 `next:` 继续，每次都要在子命令前加 `python3 scripts/axure_extract.py`。先核对实际页面，末批检查 `EOF` 和范围警告。图片索引只说明引用关系，仍须看图。

`--brief` 只精简统计。旧版 JSON 命令、`summary`、`query --view` 和 `validate` 仍可用。查证细节见[复杂材料读法](references/interpretation.md)，中断恢复和可选关系格式见[输出约定](references/output-contract.md)。

## 成果与边界

可按任务整理页面、静态状态、弹窗、字段约束和基础交互。分别保留示例、初始值、明确规则和相互矛盾的原文。交付材料可用于产品知识库或 Demo 准备，不自动入库或生成完整 Demo。

主要验证对象为静态 Axure RP9 导出。无法还原动态面板运行机制和复杂动效。模型读取降级、图片缺失或无法辨认时注明限制。只对可信输入运行，Node `vm` 不提供安全隔离。不跟随外链或越界路径，不执行图片脚本，未经授权不外传原件或成果。
