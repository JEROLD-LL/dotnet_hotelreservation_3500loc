---
name: fsd-mongodb-persist
description: Persist the assembled fsd-editor.contract.json into MongoDB (fsd_citations + fsd_blocks) through persist_fsd.py. The fsd parent runs it once after assemble.
---

# FSD MongoDB persist

Load this skill before invoking persistence. Do not open pymongo. Do not
construct Mongo documents.

The k8s pod has TUI + Python only (no conda). Run **exactly** the commands
below as **single** bash calls. `{pwd}` is the absolute instance directory
from `pwd`. `n` is the integer from the resolved `v_<n>`. Do not rewrite.

Never `cd`. Never `2>&1`. Never `|`. Never `head`. Never a relative
`.legacyleap/` script path. Never `conda`. Use `python3`.

If bash permission-denies a line, retry **the same line once**.

## Document key

Every document is keyed by `appId`, `projectId`, `type` and `version`. Pass
raw ids. Do not add a prefix.

- **Application mode:** an application-level document. `--app-id <application_id>`,
  no `--project-id`. Working root `.legacyleap/fsd-output/app_<application_id>/`.
- **Project mode:** a project-level document. `--app-id <app_id> --project-id <project_id>`,
  where `<app_id>` is the `application_id` in `{pwd}/.legacyleap/metadata.json`,
  or `<project_id>` when that file has none. Working root `.legacyleap/fsd-output/<project_id>/`.

`--type fsd` for every FSD.

## Persist

Run after `assemble_editor_contract.py` has written the contract. Substitute
the actual ids and working root path.

**Project mode:**

```bash
python3 {pwd}/.legacyleap/scripts/leap-os/mongodb-fsd-citations/persist_fsd.py --app-id <app_id> --project-id <project_id> --type fsd --version <n> --editor-json {pwd}/.legacyleap/fsd-output/<project_id>/fsd-editor.contract.json
```

**Application mode:**

```bash
python3 {pwd}/.legacyleap/scripts/leap-os/mongodb-fsd-citations/persist_fsd.py --app-id <application_id> --type fsd --version <n> --editor-json {pwd}/.legacyleap/fsd-output/app_<application_id>/fsd-editor.contract.json
```

The script validates the contract against the BlockNote rules, then replaces
the `{appId, projectId, type, version}` document in each collection. Rerunning
it is the repair path.

## Stored shape

These two documents are the whole FSD in MongoDB. API consumers return
`citations` and `blocks` unchanged. `projectId` is `null` for an
application-level document.

`fsd_citations` — the contract's `citations` object. Each source carries the
`code` attribute of its MCM part node:

```json
{
  "appId": "<application_id>",
  "projectId": null,
  "type": "fsd",
  "version": 0,
  "citations": {
    "cite-what_this_system_does-0001": {
      "confidence": 0.95,
      "sources": [
        {
          "id": "<mcm part_id>",
          "type": "code",
          "name": "OrderServiceImpl.java",
          "path": "src/main/java/order/service/OrderServiceImpl.java",
          "lineStart": 102,
          "lineEnd": 111,
          "code": "public void cancel(Order order) {\n    order.cancel();\n}"
        }
      ]
    }
  }
}
```

`fsd_blocks` — the contract's nested BlockNote `blocks` array:

```json
{
  "appId": "<application_id>",
  "projectId": null,
  "type": "fsd",
  "version": 0,
  "blocks": [
    {
      "id": "title",
      "type": "heading",
      "props": { "level": 1 },
      "content": [{ "type": "text", "text": "Functional Specification Document", "styles": {} }],
      "children": [{ "type": "paragraph", "content": [{ "type": "text", "text": "…", "styles": {} }] }]
    },
    { "type": "divider" },
    {
      "id": "business-overview",
      "type": "heading",
      "props": { "level": 2 },
      "content": [{ "type": "text", "text": "Business Overview", "styles": {} }],
      "children": [
        {
          "id": "what-this-system-does",
          "type": "heading",
          "props": { "level": 3 },
          "content": [{ "type": "text", "text": "What This System Does", "styles": {} }],
          "children": [
            {
              "type": "paragraph",
              "content": [
                { "type": "text", "text": "Orders move ", "styles": {} },
                { "type": "text", "text": "from purchase to cancellation.", "styles": { "citation": "cite-what_this_system_does-0001" } }
              ]
            }
          ]
        }
      ]
    }
  ]
}
```

Both collections are unique on `(appId, projectId, type, version)`; the latest
version is the highest `version` for a key.

The same database also holds `fsd_dependency_matrix`, keyed the same way
(`appId`, `projectId`, `type`, `version`). The
fsd-dependency-matrix agent writes it with `persist_matrix.py`; this skill does
not touch it.

## Result

Exit 0 prints `OK: persisted appId=... projectId=... type=fsd version=... blocks=<n> citations=<n>`.
Exit 1: report stderr. Do not invent success.

## Do not

- Insert via `mongosh`, ad-hoc Python, or a second Mongo client.
- Persist before the contract exists, or from a section writer.
- Store section JSON fields (`content`, `journey_blocks`, `template_path`,
  `block_id`) in Mongo.
