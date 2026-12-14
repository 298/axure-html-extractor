# 复杂材料的忠实读法

## 1. 章节和画布

先看作者的目录、标题、空间布局与明确引用。按 `toc` 列出的原始 URL 识别画布，保留同页在不同章节的引用语境。`filename_fallback` 表示没有可用目录，按文件名排列。核查 `[Unlisted / Outside Sitemap]` 中的范围内页面。短章节名可能命中多处，优先用完整路径。一个带子页的父页也有自己的内容。

`manifest.json` 的 `page_inventory` 是导出清单，`pages[]` 是已提取页。`extract --page` 按子串选页，`toc/read --page` 找不到精确 URL 时会退到名称或子串等匹配。核对返回的实际 URL。遇到未命中筛选、未提取、缺失、歧义或同名，先核清范围。在新目录补提或注明限制，不能靠命令成功证明读全。当前数量看 `widgets`，`total_widgets` 含历史。

一张画布可有多个界面、局部放大、弹窗、不同状态或说明。用 `PageMap` 定位，保留组外、跨区与缺坐标的材料。`context_repeat` 重复的是上下文提示，本批元件仍要读。`canvas_bbox` 合成普通静态父级偏移，未还原完整级联、复杂变换、滚动或响应式布局。几何分组、`region_candidates` 和箭头两端的近邻只提供线索，不能按最近距离或固定屏宽硬分配归属。

## 2. 局部查证

- 表格先对表头、行列与单元格，长文保留原段落的限定条件。嵌套归属不清时查页面 JSON 的 `widgets[idx]` 中的 `parent_uid` 和 `model_parent_uid`，后者说明模型层级，不能直接加到 CSS 坐标。
- 并排画面分开阅读，结合标题、图层、批注和箭头两端定位对象。完整线段见元件 `connector.segments`。画面差异只能证明所见差异，不能凭空推断触发条件。
- `summary` 提供概览。需要旧版画布视图时，用下方命令，涉及内联图时优先直接读证据字段，避免输出编码。

```bash
python3 "<SKILL_DIR>/scripts/axure_extract.py" query "<证据目录>" --page "页面.html" --view --limit 20
```

`--text`、`--role`、`--uid`、`--box X Y W H` 仅用于查证。`--box` 按左上角命中，宽高非负。对 `crossing` 列出的 UID 去框查，遇 `unlocated`、`incomplete_size` 或 `requires_visual` 时查无框结果并核对画面。视图 `truncated=true` 时按其 `next` 保留筛选和 `--offset`，页首提示的说明、批注和事件去页面 JSON 查。视图分页结束不推进主线。回到原来的 `read` 位置继续。`--view` 与 `--full`、`--output-file` 互斥。

## 3. 图片和实例

`Assets (visual=unread)` 只索引当前批次触及的图片。`batch` 列本批引用元件，`page_uses` 按全页引用次数计，含历史，同一元件可引用多次。`other_uids` 可能截断且不标历史，默认查不到时核实范围。旧视图 `Images` 列出本批图片在同一画布的全部引用。两类索引都没有读取像素。

- **本地文件**　用 `manifest.json` 中核实过的 `root` 拼接 `status=local` 的相对 `asset`，确认解析后仍在导出根目录内。ZIP 内可能有嵌套根目录。目录迁移后要重新核对同一版原件，即使旧根仍可访问。不要访问外链或越界文件。
- **内联图**　从 `evidence_file` 中按元件 `idx` 定向取 `widgets[idx].images[].src`。也可给该元件的 `full:` 查询追加 `--output-file "临时目录/widget.json"`，只读命中对象的所需字段。不要把整段编码打印到会话。核实媒体类型，按 data URL 的编码在本地解码到临时图片，使用禁脚本、禁联网的安全查看器打开。混有折叠文字时同时查 `model.notes`、`interactions` 和 `controls` 里的属性与选项。
- **看图**　截图、图示和非 image 角色下的 SVG 也可能有文字或位图。检查宽画布右侧和底部、裁剪、遮挡、叠字、状态和批注。图内无独立元件时记宿主、图内位置和文案，宿主 UID 只定位整图。缺图、看不到或辨认失败时标出未覆盖部分。

## 4. 复用和差异

只复用同版原件中确认相同且已看清的部分。即使底图相同，也要分别记录每处的适用范围、按钮、状态、批注和不同数值。重复文案未必代表相同规则。跨会话后如无法可靠确认，直接重看相应原件。无需另建复用台账。

## 5. 交互事件与静态批注

页级 `page_notes`、`page_annotations` 和 `page_interactions` 会出现在 G0，可能独占一批。按提示用 `read "<证据目录>" --page "精确URL" --page-meta` 子命令展开。元件查 `interactions`，过长时沿 `full:` 展开，内联图按第 3 节处理。历史元件保留 `--include-history`。

按来源、事件、用例、条件和动作顺序理解。查页面 JSON 顶层 `interaction_cases` 与清单的 `global_variables`，保留 `is_new_if_group`、条件、分支与动作次序。`target_uids` 是候选，需核对原动作和 `objectPath`。导航、设变量等可能没有目标元件。配置可标 `specified`，仅真实复现前置状态、触发和结果后才可标 `observed`。关系文件中的 `uid: "page"` 不能传给元件查询。

静态批注可能只是普通矩形或灰字。先看说明指向哪个对象，再保留触发、动作、单位、限定和例外。便签与连接线只作来源。指向不清时保留原句与位置。检查 `unmapped_html_uids`、`model_only_uids` 和降级警告，回原 HTML 或模型核实，无法确认时说明限制，不自行补造解析结果。

## 6. 初始值、规则与历史

分开记录画面示例、原生控件的初始值和批注明示的规则。保留彼此冲突的原文和来源，不补写取消、权限、异常等未说出的行为。历史稿只按已确认的约定单列。负坐标或隐藏本身不能证明废弃。自适应视图、复用母版、中继器、外部框架或缺少模型时，保留可查内容并说明实际边界。
