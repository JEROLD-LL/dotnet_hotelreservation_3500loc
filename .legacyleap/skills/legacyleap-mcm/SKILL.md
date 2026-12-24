---
name: legacyleap-mcm
description: Use when extracting application domains, extending the meta-model, or reading legacy code facts through source-code-fabric mcm_* tools. Explains what the Meta Cognitive Model (MCM) stores and how MCP exposes it.
---

# LegacyLeap MCM

Procedure (budgets, batch sizes, paths, retries) stays in the agent markdown and
`registry.json`. This skill explains what the graph stores and why those rules
exist.

## What MCM is

The Meta Cognitive Model is the knowledge graph about a scanned codebase. It
lives in Neo4j (required) and optional Qdrant vectors. The LegacyLeap scan
produces the structural layer. Agents read that layer and append the
application-domain layer; they never build the structural graph from scratch.

Everything is scoped by `projectId`. Hierarchy:

`application_id` → `project_id` → `component_id` → `Part` / `Assembly`

### Structural layer (from scan)

- **Part** — one code unit. Flat props: `id`, `name`, `type`, `kind`,
  `part_number`, and `code` when the scan stored it. Grouped props: `identity`
  (`qualified_name`, `language`, `file_path`, `line_start`, `line_end`),
  `structural` (`ast_type`, `metrics`), `cognitive` (`intent`, `behavior`,
  `impact`), `temporal`, `boundary` (`architecture_layer`, `domain`,
  `security_zone`). `domain` is a boundary field, not a cognitive one.
  `mcm_get_symbol_details` hands back the span as `start_line` / `end_line`,
  which is exactly what `mcm_read_source_file` accepts.
- **Assembly** — module grouping: `name`, `intent`, `description`, `domain`.
  `CONTAINS` Parts (up to five levels deep).
- Also: `Metadata`, `Knowledge`.

`mcm_get_component_context` returns five layers for a named component: identity,
structural, cognitive, temporal, boundary.

### Application-domain layer (written by this pipeline)

```
ApplicationDomain -[:HAS_CATEGORY]-> DomainCategory
ApplicationDomain -[:HAS_ITEM]-> DomainRecord
DomainCategory    -[:HAS_ITEM]-> DomainRecord
DomainRecord      -[:EVIDENCED_BY]-> Part
DomainRecord      -[:SCOPED_TO]-> Assembly
DomainRecord      -[:RELATES_TO]-> DomainRecord
```

## Write / ingest contract (critical for extraction)

`mcm_extend_application_domains` receives one domain's consolidated
`items.json` body as `dataset_json`. Fabric never reads workspace files. The
TUI `scan_extend` tool loads local JSON and calls this MCP tool.

**Three things disappear at ingest with no error.** The call succeeds; the data
simply never reaches Neo4j, so FSD cannot see it.

1. **A record whose evidence resolves to no real `Part`** for that `projectId`.
   The guard is `any(evidence)`, so a single resolvable `part_id` keeps the
   record. `part_id` must come from a tool result (`mcm_get_symbol_details` or a
   discovery candidate). Never invent or rebuild one from a name.
2. **Individual evidence rows** whose `part_id` does not resolve, even when the
   record survives on another row. It publishes with thinner evidence than you
   wrote, and nothing reports the loss.
3. **A record whose `category_key` is not a published category** of that domain.
   Ingest matches the `DomainCategory` before writing the record, so an unknown
   or renamed key removes the record outright.

- **EVIDENCED_BY** is keyed on `role`, `file_path`, `line_number`, and carries
  `quote`, `enclosing_symbol`, `part_name`.
- **SCOPED_TO** is derived by Fabric from the evidence Parts' containing
  Assemblies, capped by `maximum_assembly_member_share` and
  `maximum_assembly_edges`. Never invent assembly ids.
- **RELATES_TO** only links when the target `DomainRecord` already exists. That
  is why `registry.run_order` runs technical domains before business domains.
- Extend also fills Qdrant collection `{project_id}__domain_records`. Until
  then, `mcm_search_application_domains` is empty.
- After extend, `mcm_list_application_domains` → `records_without_evidence`
  is the readiness check (should be zero for a clean domain).

## How MCP exposes MCM

source-code-fabric is an MCP server. Agents call tools; Fabric runs Cypher /
vectors. Agents do not talk to Neo4j directly.

### Name matching

Python functions use short names (`mcm_domain_bundle`). MCP exposes agent-facing
names (`mcm_get_domain_bundle`) via `TOOL_REGISTRY`. The TUI may prepend a
server key. **Match the `mcm_*` suffix; ignore the prefix.**

| Layer / need | MCP tool suffix |
| --- | --- |
| Symbol / Part by id | `mcm_get_symbol_details` |
| Source text | `mcm_grep_source_code`, `mcm_read_source_file` |
| Module map | `mcm_list_assemblies` |
| Component context | `mcm_get_component_context` |
| Domain roster | `mcm_list_application_domains` |
| Domain catalog page | `mcm_get_domain_bundle` |
| One record + evidence | `mcm_get_domain_record_detail` |
| Vector search over records | `mcm_search_application_domains` |
| Ingest domain JSON | `mcm_extend_application_domains` |
| Live tool inventory | `mcm_list_server_capabilities` |

In application mode, pass an explicit `project_id` on every call.

### Getting data efficiently

Most read tools take a verbosity argument, and it is the largest cost lever in
this server: every result you receive stays in context and is re-sent on each
later turn, so an oversized response is paid for many times.

- `fields` on component and architecture tools: `essential` < `standard`
  (the default) < `full`. For `mcm_get_component_context` those are documented
  at roughly 200B, 600B, and 2–5KB per component, because `full` adds source
  code and complete dependency lists. Reach for `full` only when you actually
  need source text.
- `detail` on domain-record tools: `essential` | `standard` (default) | `full`.
  An unrecognised value falls back to `standard` silently.
- A few whole-project analyses take no verbosity argument at all, including
  `mcm_assess_security_posture` and `mcm_map_business_domains`. Their payload
  size is fixed, so call them once and reuse the answer.
- Page rather than widen: `limit` / `offset` with `_pagination.has_more` on
  record listings (`limit` is capped at 500 server-side), and `max_records` on
  `mcm_get_domain_bundle`.
- `evidence_per_record` on `mcm_get_domain_bundle` defaults to 1 and caps at 3.
  It cannot be switched off: the server coerces `0` back to `1`, so asking for
  zero evidence silently returns one row. Use `detail: essential` when you want
  a lean bundle.

`mcm_list_server_capabilities` is the entry point; it reports the live tools and
backends. The registry publishes 97 tools and marks 47 of them tier 2, the
standard working set. Prefer a tier-2 tool before reaching for a specialised
one.

### Response envelope

Typical fields: `_source`, `_timing_ms`, `_next_tools`. Follow `_next_tools` only
when it advances your current task. Blind chaining burns MCP budgets.

## Mental model for extract → FSD

1. Scan → structural Parts / Assemblies in Neo4j.
2. Extract batches write local batch JSON with real `part_id` evidence.
3. `scan_consolidate` → `items.json`; `scan_extend` → Domain* nodes + vectors.
4. FSD reads published domains (`mcm_get_domain_bundle`, etc.), not local
   `items.json`, and not inventable Part ids.

If a claim cannot be grounded in a resolvable Part, reject it rather than emit
a record that Fabric will drop.
