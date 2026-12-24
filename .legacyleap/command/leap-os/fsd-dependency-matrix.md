---
description: Rebuild the Functional Dependency Matrix for an already generated FSD version
agent: fsd-dependency-matrix
---

Build `Latest_fsd_dependency_matrix.json` for one FSD version that `/fsd`
already published. The matrix is read from that FSD's section and lineage
files only; MCM, source code and MCP tools are never used.

Pass all of:

- `project_id=<id>` or `application_id=<id>` (exactly one)
- `version=<n>` — the published `v_<n>`
- optional `roadmap_snapshot=<path>` — the last roadmap sync JSON

Resolve the inputs for the agent:

- project mode: `working_root` is `.legacyleap/fsd-output/<project_id>`,
  `doc_id` is the `project_id`, and `matrix_output` is
  `comprehend/functional_doc/v_<n>/Latest_FSD_Document/Latest_fsd_dependency_matrix.json`
- application mode: `working_root` is `.legacyleap/fsd-output/app_<application_id>`,
  `doc_id` is the `application_id`, and `matrix_output` is
  `comprehend/functional_doc/application/<application_id>/v_<n>/Latest_FSD_Document/Latest_fsd_dependency_matrix.json`

The working root's `sections/` must still hold the pairs that produced
`v_<n>`. Claims are reused when the FSD is unchanged.

$ARGUMENTS
