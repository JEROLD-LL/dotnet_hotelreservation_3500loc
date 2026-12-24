---
description: Generate a Functional Specification Document from MCM domain catalog + source-code-fabric MCP
agent: fsd
---

Generate the stakeholder FSD using `.legacyleap/scripts/leap-os/fsd/sections.json`
and `.legacyleap/scripts/leap-os/fsd/template.md.j2`.
An architecture analyst then a system analyst write shared briefs first.
Section agents research from those briefs, ApplicationDomain catalogs, and any
other `source-code-fabric` MCP tool their section needs, then write fragments.
Each section agent validates its section/lineage pair with `lineage.py` and
returns `OK: valid <section_key>` before the parent proceeds.
Assemble `Latest_fsd.md` only via `render_template`. After a successful render,
the parent assembles a BlockNote editor contract and persists it to MongoDB
(`fsd_citations` + `fsd_blocks`). The persist step never blocks `Latest_fsd.md`.
Finally an `fsd-dependency-matrix` agent builds
`Latest_fsd_dependency_matrix.json` next to `Latest_fsd.md` from the FSD text
and citations alone. A matrix failure never blocks `Latest_fsd.md` either.

Arguments must be labeled. Pass exactly one of:

- `project_id=<id>`
- `application_id=<id>`

An unlabeled bare id is rejected. Show both labeled forms in the error.

When `project_id=` is given, keep section JSON under
`.legacyleap/fsd-output/<project_id>/`.

When `application_id=` is given, the agent lists every project in that
application, requires published domains on each, and builds one FSD covering
all of them. Scratch lives under `.legacyleap/fsd-output/app_<application_id>/`.

**Both modes** publish only under `comprehend/functional_doc/v_<n>/Latest_fsd.md`
(and sibling `Latest_fsd_metrics.json`). Do not use
`comprehend/functional_doc/application/<application_id>/` or a
`Latest_FSD_Document/` subfolder. Use `v_0` on the first run and the next
`v_<n>` when `Latest_fsd.md` already exists in the highest version folder.

$ARGUMENTS
