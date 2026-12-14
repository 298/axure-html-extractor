# axure-html-extractor

**Axure Prototype Information Extraction**

Extract product information from Axure HTML for knowledge bases and interactive demos.

Help AI quickly read Axure HTML (product prototypes) and extract traceable product information for building product knowledge bases and interactive product demo pages.

<!-- README-I18N:START -->

[简体中文](./README.md) | **English**

<!-- README-I18N:END -->

## Primary Use Cases

Quickly extract pages and states, fields and controls, business rules, basic interaction relationships, source evidence, and open questions from Axure HTML (product prototypes), helping AI understand product information scattered across text and images. The extracted materials can be used to build product knowledge bases, create product demo pages, and support product analysis and handoffs.

## Core Capabilities

The 1.1.0 candidate adds an optional reading view. Read a page or a region in small batches, follow references to the original evidence, and inspect images as needed. Existing JSON commands remain available.

- Identify and organize product pages, static business states, dialogs, and the relationships between them.
- Extract text, fields, native form options, default values, and input constraints.
- Combine annotations and diagrams to organize basic interaction requirements such as field visibility, conditional branches, and page navigation.
- Distinguish between UI content, design notes, current materials, and confirmed historical materials.
- Preserve source references for extracted results, and separately list inferences, conflicts, and open questions.
- Support using vision-capable AI to read information inside screenshots.

## Getting Started

Load this project in an AI tool that supports Skills and local file processing, provide an Axure HTML export ZIP or an export directory with assets preserved, and specify your goal and scope. See [Skill Instructions](SKILL.md) for detailed usage requirements.

For example:

> Please use axure-html-extractor to read this Axure HTML prototype and organize the product pages, fields, business rules, and sources for building a product knowledge base. List any unconfirmed items as open questions.

Or:

> Please use axure-html-extractor to extract the states, dialogs, field constraints, and basic interaction relationships for the specified pages so they can be used to build a product demo page.

## What You Get

Depending on your task, you can obtain structured inventories of pages and states, field and control specifications, business rules, basic interaction relationships, source evidence, and open questions.

This project provides reusable information materials; automatic ingestion into a knowledge base and automatic generation of complete demos are outside the current scope.

## Scope

Designed for mainstream static Axure HTML scenarios, prioritizing content completeness and comprehension accuracy. Currently focuses primarily on Axure RP9. Axure dynamic panels and complex interactive animations are not supported.

Run extraction only on trusted exports. The script locates images. Reading their contents requires vision capabilities. Record gaps when images are unavailable. Complex or ambiguous cases may need human judgment.
