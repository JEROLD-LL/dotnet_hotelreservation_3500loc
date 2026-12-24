---
description: Refine a CLI-generated FSD (any source language) into comprehend/functional_doc/v<n+1>_refine/ beside its v_<n> folder. Input - optional path of the draft or its v_<n> folder (default the newest draft); optional key=value - output, project_id, application_id, threshold, max_iterations, source, mcm, baseline=off, services=off, resume=yes, writer_words, max_writers, shard_words, max_shards, claims, gaps.
agent: universal-fsd-refine
---

Run the universal FSD refinement. The arguments may be empty. Do not ask the user for anything.

Your first action is this command, with the text after "Arguments:" placed in `--raw`
(use `--raw ''` when that text is empty):

```
python3 .legacyleap/scripts/leap-os/universal-fsd-refine/universal-fsd-refine-utils.py start --raw '<arguments text>'
```

A bare path in the arguments is the input: the draft `Latest_fsd.md`, or a folder holding it such as
`comprehend/functional_doc/v_0`. Without one, the newest CLI draft of this workspace is used (or, with
no draft, the FSD is written from the code). The `legacy_code` tree and the scan's
`meta_cognitive_model.json` are found in the workspace when not given. The refined FSD is published
beside the draft's version folder, in the CLI's layout: a draft in `v_0/` gives
`comprehend/functional_doc/v1_refine/Latest_FSD_Document/Latest_fsd.md` with `Latest_fsd.json` (with
`v1_refine/services/<service>/Latest_FSD_Document/` per service for a microservices application), unless
`output=` says otherwise.

Writer and judge budgets are optional whole numbers of at least 1. A budget that isn't given takes its default from
the project's size in code lines (`tiny` under 1,000, `small` under 3,000, `medium` under 20,000, otherwise `large`):

| option | what it sets | tiny | small | medium | large |
|---|---|---|---|---|---|
| `writer_words` | one writer per this many planned words | 9000 | 6000 | 4000 | 4000 |
| `max_writers` | most writers in parallel (at most 8) | 1 | 3 | 5 | 8 |
| `shard_words` | one claim checker per this many words | 3500 | 3500 | 3000 | 3000 |
| `max_shards` | most claim checkers in parallel | 2 | 3 | 4 | 5 |
| `claims` | claims each checker verifies when the document is split | 20 | 15 | 20 | 25 |
| `gaps` | most gaps the quality judge lists | 25 | 25 | 40 | 50 |

The options also apply to every service of a microservices application; each service's defaults follow its own
size. The size profile is recorded in `Latest_fsd_metrics.json` as `size_profile`.

`start` prints the first action. Then follow your instructions: launch what each action lists, run `step`,
until the action is `done`.

Arguments:
$ARGUMENTS
