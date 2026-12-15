---
name: bw-spec-sheet
description: Read raw technical sources (documents, repositories, code, notes, or web docs) from scratch and produce a concise, non-narrative, pure black-and-white Microsoft Word style technical specification PDF (명세표) with structured tables and official documentation evidence boxes. Use whenever the user asks to read information and create a 명세표, 기술 명세서, 스펙표, 흑백 명세표, or Word-style engineering specification PDF from any project, hardware, sensor, software, or experiment data.
---
# bw-spec-sheet

Turn raw technical information from any domain into a crisp, non-narrative, pure black-and-white Microsoft Word style PDF specification sheet backed by official documentation evidence.

## When to Use

- The user points to files, code, notes, URLs, or a topic and asks to read the information and make a 명세표 (specification sheet).
- The user wants a clean black-and-white Word-style PDF with compact tables, zero essay prose, and verifiable official source excerpts.
- The user wants a repeatable engineering spec format without manually re-explaining styling and layout rules.

## Workflow

1. **Read and Extract Raw Facts First**
   - Read all user-provided files, workspace docs, repositories, or notes thoroughly before drafting.
   - Extract concrete numbers, units, frequencies, exact counts per sub-condition, algorithms, parameters, rules, and core formulas or pseudocode.
   - Never fabricate missing parameters; omit unverified items or note gaps briefly only if critical.

2. **Eliminate Narrative Prose (구술형 금지)**
   - Do not write introductory paragraphs, background essays, executive summaries, or concluding remarks.
   - Do not include a document title banner, date, author, project name, branch name, change history, or "removed items" notes.
   - Disable all running headers, footers, and page numbers (`@top-*` and `@bottom-*` set to `content: none`).
   - Start Page 1 directly with `1. ...` (Section 1 heading + table).

3. **Structure into Minimal, Concrete Tables**
   - For numeric specification tables (frequencies, dimensions, hardware limits), use 2 columns (`항목`, `값/주기`) and state exact values only (for example, `500 Hz (2 ms)`, `30 Hz (33.3 ms)`) with zero filler explanations and no redundant `기준` column.
   - For experimental, parallel, or dataset splits, list exact numeric counts per sub-condition rather than vague grouped percentages.
   - Keep short condition/trigger text only in rule tables (such as reward functions, scoring criteria, or safety/termination rules), omitting arbitrary ratio columns unless explicitly asked.
   - Include a compact core code or formula `<pre><code>` block at the end only when exact calculation logic helps verify the spec.

4. **Verify and Attach Official Documentation Evidence (`[공식 근거 N]`)**
   - Whenever key numeric specs come from external hardware, SDKs, sensors, standards, or papers, locate the primary official source (official developer documentation, official PDF datasheet table, or original paper).
   - Place bordered `[공식 근거 N]` boxes directly below the table they support.
   - Quote verbatim official documentation prose or embed cropped grayscale PNG captures of the exact datasheet table or paper paragraph that proves the number, citing the exact source title, page/table, and URL.
   - Never substitute marketing product photos for numeric evidence, and never substitute example source code when official developer documentation prose states the specification.

5. **Render Using the Exact B&W Word Template and Inspect**
   - Use the bundled HTML/CSS template at `assets/template.html` as the exact visual baseline (A4 portrait, `15mm` margins, `#000000` text, `#ffffff` background, `1px solid #333333` table borders, `#ececec` header shading, `#f5f5f5` label shading, `#f7f7f7` evidence/code shading, zero color anywhere).
   - Convert all embedded evidence images to pure grayscale before compiling.
   - Target 1 to 2 compact, balanced pages (`<= 2` pages by default).
   - Load `pdf-processing`, compile the HTML to PDF, visually inspect the rendered contact sheet for zero color, zero overlap, zero clipping, and balanced page fill, then deliver the final PDF.

## Gotchas

- **Zero color means zero color:** Check every embedded screenshot or diagram and convert it to grayscale so no blue links, colored table headers, or colored highlights leak into the PDF.
- **Keep Page 1 clean:** Never add a cover title, date, or metadata block above Section 1 unless the user explicitly overrides this rule.
- **No prose walls:** If a bullet or table cell starts reading like a paragraph, cut it down to a concise parameter-value or trigger-condition phrase.
