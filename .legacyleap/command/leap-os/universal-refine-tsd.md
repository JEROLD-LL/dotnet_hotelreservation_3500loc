---
description: Refine a CLI-generated TSD (any source language) into comprehend/technical_doc/v<n+1>_refine/Latest_TSD_Document/ beside its v_<n> folder, rendered with the CLI's template. Input - optional path of the draft or its v_<n> folder (default the newest draft); optional key=value - output, project_id, application_id, source, threshold, max_fix_rounds (or max_iterations), baseline=off, resume=yes.
agent: universal-tsd-refine
---

Run the universal TSD refinement. The arguments may be empty. Do not ask the user for anything.

Your first action is this command, with the text after "Arguments:" placed in `--raw`
(use `--raw ''` when that text is empty):

```
python3 .legacyleap/scripts/leap-os/universal-tsd-refine/universal-tsd-refine-utils.py start --raw '<arguments text>'
```

A bare path in the arguments is the input: the draft `Latest_tsd.md`, or a folder holding it such as
`comprehend/technical_doc/v_0`. Without one, the newest CLI draft (`comprehend/technical_doc/v_<n>/.../Latest_tsd.md`)
is used (or, with no draft, the TSD is written from the code). The `legacy_code` tree and the project id are
found in the workspace when not given. The refined TSD is published beside the draft's version folder, in the
CLI's layout: a draft in `v_0/` gives `comprehend/technical_doc/v1_refine/Latest_TSD_Document/Latest_tsd.md` with
`Latest_tsd.json`, unless `output=` says otherwise.

`start` extracts the code facts and prints the first action. Then follow your instructions: launch what
each action lists, run `step`, until the action is `done`.

Arguments:
$ARGUMENTS
