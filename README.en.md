# axure-html-extractor

**Axure Prototype Information Extraction**

Read exported Axure HTML with an AI assistant and turn text, screenshots, annotations and interaction settings into handoff notes with traceable sources.

<!-- README-I18N:START -->

[简体中文](./README.md) | **English**

<!-- README-I18N:END -->

**v1.2.0** adds continuous reading in outline order. For large prototypes, save your notes and reading position as you go, then resume in a new session.

## Getting started

Load this directory in an AI tool that supports Skills and local files. Provide a trusted export ZIP or an export directory with its assets intact. Specify the scope and desired output. Screenshots require vision capabilities. See [SKILL.md](SKILL.md) for the workflow.

> Read the entire Checkout chapter, including screenshots and annotations. Prepare Markdown notes for colleagues. Preserve conditions, units, distinct states and source references.

For a small page, deliver the result directly. For large prototypes, follow the author's outline in batches and write as you go. Update earlier sections when later pages add information. To resume in a new session, keep the original export, extracted evidence, work in progress and a short bookmark.

## Try the command line

Use Python 3.9+ and Node.js 18+ for model extraction. No third-party dependencies are required. From this directory, substitute your paths and choose a new output directory outside the source.

```bash
python3 scripts/axure_extract.py extract "prototype.zip" --out "evidence" --brief
python3 scripts/axure_extract.py toc "evidence"
python3 scripts/axure_extract.py read "evidence"
```

This opens the first batch of the full scope. To limit reading to a chapter, add `--chapter "Full/Chapter/Path"` to `toc` and replace `read "evidence"` in the third command with the returned `start:` fragment. Follow `next:` for subsequent batches. Prefix each fragment with `python3 scripts/axure_extract.py`. Check the actual pages and review scope warnings at `EOF`. Image references still require visual inspection.

`--brief` shortens the printed statistics only. Existing JSON commands, `summary`, `query --view` and `validate` remain available. See the [reading guide](references/interpretation.md) for detailed checks and the [output guide](references/output-contract.md) for resuming and optional relationship records.

## Output and limits

Organize pages, static states, dialogs, field constraints and basic interactions as requested. Keep examples, initial values, explicit rules and conflicting source statements distinct. The results can support a product knowledge base or demo. Automatic ingestion and complete demo generation are outside the scope.

Testing focuses on static Axure RP9 exports. Dynamic panel runtime behavior and complex animations are unsupported. Report degraded model coverage and missing or illegible images. Process only trusted exports. Node's `vm` provides no security isolation. Avoid external links, paths outside the export and scripts embedded in images. Keep originals and results local unless sharing is authorized.
