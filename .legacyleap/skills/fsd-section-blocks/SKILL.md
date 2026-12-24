---
name: fsd-section-blocks
description: Structure one FSD section as ordered text blocks and write the matching lineage (citations + cited sentences). Use when writing sections/<section_key>.json or .lineage.json.
---

# FSD section blocks

Load this skill before writing the section JSON and lineage JSON.

## What a block is

A block is a coherent piece of stakeholder prose: one or more consecutive
lines that belong together. Typical grain is one `###` heading and its body,
or one journey's text. A block may be one line or many. Do not split a
sentence or a numbered step across two blocks.

Catalog keys, tool names, graph ids, class names, and file paths do not
appear in block `text`. Those belong on lineage `citations` sources.

## Which text this rule covers

This rule covers all published section prose:

- Standard sections: every line of prose, including a validated Mermaid fence
  when one is required.
- `primary_user_journeys`: each journey's prose (each journey is one block).

It does not change diagram generation, Mermaid validation, `template_path`,
the `journey_blocks` fields (`journey_type`, `journey_name`, `parent_journey`),
or `services`.

## Section JSON

Write exactly one file at the path the parent gave you. Write the prose once,
in `blocks[].text`. Do not write `content` or `journey_blocks[].text_content`:
`lineage.py --build` derives both from `blocks[]`.

Required:

- `template_path` from `sections.json`.
- `blocks[]` — ordered, 1-based `block_index` with no gaps.
- `journey_blocks` for journey sections only: metadata (`journey_type`,
  `journey_name`, `parent_journey`), one entry per block, in the same order.

Each `blocks[]` entry:

| Field | Rule |
|---|---|
| `block_id` | `blk_<section_key>_0001`, `0002`, … |
| `block_index` | 1..N, consecutive |
| `text` | The stakeholder Markdown for this block, written once |
| `domain_key`, `item_key` | DomainRecord this chunk used |
| `items[]` | Only when one chunk used more than one DomainRecord |

```json
{
  "template_path": "<template_path from sections.json>",
  "blocks": [
    {
      "block_id": "blk_<section_key>_0001",
      "block_index": 1,
      "text": "<N-line stakeholder markdown>",
      "domain_key": "<domain>",
      "item_key": "<item_key>"
    }
  ]
}
```

For `primary_user_journeys`, keep `journey_blocks` (metadata only) and emit one
`blocks[]` entry per journey:

```json
{
  "template_path": "functional_specification_document.user_journeys.primary_user_journeys",
  "journey_blocks": [
    {
      "journey_type": "primary",
      "journey_name": "<name>"
    }
  ],
  "blocks": [
    {
      "block_id": "blk_primary_user_journeys_0001",
      "block_index": 1,
      "text": "<journey markdown with optional validated Mermaid fence>",
      "domain_key": "<domain>",
      "item_key": "<item_key>"
    }
  ]
}
```

Do not set `diagram`, `diagram_path`, or `diagram_type`. Put Mermaid inside the
block `text` (as a fenced ```` ```mermaid ```` block).

Do not put `citation`, `citation_id`, `part_ids`, `assembly_ids`, or
`file_path` on a section block. Pair with lineage using `block_id`.

### Supported Markdown in block text

- `**bold**` for bold labels and terms.
- `#`, `##`, … headings. They are published as bold paragraphs.
- `-` or `*` bullets; indent a child item to nest it.
- `1.` numbered steps. Indent each continuation line under its step. The build
  nests that line as a child of the numbered item, so the next step keeps its
  number.
- Pipe tables with a header row and a `|---|` separator row.
- ` ```mermaid ` fences.
- Blank lines between paragraphs, list groups, and tables.

Do not use italics, links, inline code, or the characters `<`, `>`, `[`, `]`.
Write placeholders as plain words (`status`, not `<status>`).

Write only this section file and its sibling lineage file. Do not write
`Latest_fsd.md` or `context.json`.

## Lineage JSON

Write the sibling path: same directory, `.lineage.json` instead of `.json`.
Required root keys: `section_key`, `services`, `citations`, `units`.
`project_id` is also set in project mode (omit in application mode).

- `services`: fill `service_names`/`edge_ids` when those tools ran; otherwise
  empty arrays.
- `citations`: BlockNote citation objects, keyed `cite-<section_key>-NNNN`.
- `units`: only the cited sentences (see Cited-sentence rules). Never repeat
  the uncited text.

Every citation source `id` must be a confirmed `part_id`. The assembler copies
the derived `units` under the section heading (dropping `block_id`); every unit
must be valid BlockNote.

```json
{
  "section_key": "what_this_system_does",
  "project_id": "3ec69b64-1689-4c7e-b20e-43e0f2a53309",
  "services": { "service_names": [], "edge_ids": [] },
  "citations": {
    "cite-what_this_system_does-0001": {
      "confidence": 0.92,
      "sources": [
        {
          "id": "ed3c77e9-00ad-4425-95d9-5d6ff232f7ad",
          "type": "code",
          "name": "OrderServiceImpl.java",
          "path": "src/main/java/order/service/OrderServiceImpl.java",
          "lineStart": 38,
          "lineEnd": 120
        },
        {
          "id": "a1b2c3d4-0000-4000-8000-000000000002",
          "type": "code",
          "name": "OrderController.java",
          "path": "src/main/java/order/web/OrderController.java",
          "lineStart": 12,
          "lineEnd": 40
        }
      ]
    }
  },
  "units": [
    {
      "block_id": "blk_what_this_system_does_0001",
      "type": "paragraph",
      "content": [
        {
          "type": "text",
          "text": "This system manages train ticket orders from purchase to cancellation.",
          "styles": { "citation": "cite-what_this_system_does-0001" }
        }
      ]
    }
  ]
}
```

### Citation rules

- Keys are `cite-<section_key>-NNNN` (`0001`, `0002`, …).
- A citation has exactly `confidence` (0 to 1, your confidence that the cited
  text is supported) and `sources`.
- Each source has exactly `id`, `type`, `name`, `path`, `lineStart`, `lineEnd`.
  `id` is a confirmed MCM part id. The same id appears at most once in that
  citation. List every confirmed part that supports the claim. `type` is
  `"code"`. `lineStart` and `lineEnd` are integers with
  `1 <= lineStart <= lineEnd`.
- Every citation is referenced by at least one cited sentence, and every
  referenced citation exists in `citations`.

### Cited-sentence rules

Each cited sentence is one unit in lineage `units`:

```json
{
  "block_id": "blk_<section_key>_0001",
  "type": "paragraph",
  "content": [
    {
      "type": "text",
      "text": "<the cited sentence, copied exactly from that block's text>",
      "styles": { "citation": "cite-<section_key>-0001" }
    }
  ]
}
```

- The sentence is copied exactly from the `text` of its `block_id`: same
  characters, same order. `**` markers are optional in the copy.
- The sentence occurs exactly once in that block's `text`.
- The sentence lies inside one paragraph, one list item, or one table cell. It
  does not cross a line break into another item.
- Two cited sentences in the same block do not overlap.
- `styles.citation` is a key defined in `citations`.
- Write one unit per cited sentence. Write nothing else in `units`: no
  headings, lists, tables, Mermaid fences, or uncited text.
- Each unit is one sentence you can tie to a part that `mcm_get_symbol_details`
  confirmed in this run, copied exactly from the block text. Give it the key of
  a citation whose `sources` list those parts. Sentences with the same sources
  and confidence may share a key; otherwise use a new key. Include weakly
  supported sentences too, at a lower `confidence`, when one confirmed part is
  a plausible source. Sentences with no plausible confirmed source are left out
  of `units`; `lineage.py --build` gives them `styles: {}`. Bold labels, headings,
  and list markers are never units.

### What the build derives

`lineage.py --build` reads the cited sentences above and derives the rest from
`blocks[].text`:

- `content` (standard sections) is the block texts, each trimmed of outer
  blank lines, joined by a blank line. Each `journey_blocks[].text_content` is
  its block's trimmed text.
- `units` covers all of the block text, in reading order:
  - uncited text is a run with `styles: {}`; each cited sentence is a run with
    `styles.citation`;
  - `**bold**` becomes `styles.bold: true`;
  - headings become bold paragraphs;
  - bullets become `bulletListItem` (nested children for indented items);
    numbered steps become `numberedListItem`; an indented continuation line
    becomes a paragraph child of that numbered item;
  - pipe tables become `table` units (`headerRows: 1` when a separator row
    follows the first row);
  - Mermaid fences become `mermaid` units.

Example. Block text:

```
**Guest** — A guest books a stay. Related terms: Reservation.
```

Cited sentence `"A guest books a stay."` with `cite-glossary-0007`, in lineage
`units`. The build derives:

```json
[
  { "type": "text", "text": "Guest", "styles": { "bold": true } },
  { "type": "text", "text": " — ", "styles": {} },
  { "type": "text", "text": "A guest books a stay.", "styles": { "citation": "cite-glossary-0007" } },
  { "type": "text", "text": " Related terms: Reservation.", "styles": {} }
]
```

## Constraints

- This skill defines the JSON shape and the cited sentences. After both files
  exist, the writer runs `lineage.py --build` (see the `fsd-section` agent),
  which writes `content`, `journey_blocks[].text_content`, and the full `units`
  into the files and then validates them. Do not call pymongo.
- `block_id` values must match across the two files.
- Published Markdown stays stakeholder language.
