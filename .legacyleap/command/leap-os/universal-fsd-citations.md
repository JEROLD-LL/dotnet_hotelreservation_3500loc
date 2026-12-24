---
description: Add source citations to an already generated FSD (CLI draft or refined) and save it as BlockNote blocks + citations in MongoDB. Input - optional path of the FSD Markdown or its version folder (default the newest under comprehend/functional_doc); optional key=value - application_id, project_id, scope=application|project, version, persist=off, max_parallel, batch_size.
agent: universal-fsd-citations
---

Run the universal FSD citations. The arguments may be empty. Do not ask the user for anything.

Your first action is this command, with the text after "Arguments:" placed in `--raw`
(use `--raw ''` when that text is empty):

```
python3 .legacyleap/scripts/leap-os/universal-fsd-citations/fsd-citations-utils.py start --raw '<arguments text>'
```

A bare path in the arguments is the input: the FSD `Latest_fsd.md`, or a folder holding it such as
`comprehend/functional_doc/v_0`. Without one, the newest `comprehend/functional_doc/*/Latest_fsd.md` is
used. The FSD files are only read. The result is `.legacyleap/fsd-citations/<app_id>/fsd-editor.contract.json`
(`{citations, blocks}`, each source with its MCM part `code`), saved to MongoDB `fsd_blocks` and
`fsd_citations` under `appId`, `projectId`, `type` `fsd` and `version` (from the `v_<n>` folder unless
given). An application-level FSD is stored with `projectId` null; that is the normal case, not a
failure. `scope=project` stores a project-level FSD under its `project_id`.

`start` prints the first action. Then follow your instructions: launch what each action lists, run `step`,
until the action is `done`.

Arguments:
$ARGUMENTS
