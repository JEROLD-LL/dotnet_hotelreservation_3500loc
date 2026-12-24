---
description: Local run of php-fsd-refine. The hosted FSD pod does not use this command; it starts the php-fsd-refine agent with the token line.
agent: php-fsd-refine
---

Local run of the PHP FSD refine agent. The arguments may be empty. Do not ask the user for anything.

Your first action is this command, with the text after "Arguments:" placed in `--raw`
(use `--raw ''` when that text is empty):

```
python3 .legacyleap/scripts/leap-os/php-fsd-refine/php-fsd-refine-utils.py resolve-input --raw '<arguments text>'
```

It accepts `key=value` tokens, or three words in order (project id, input path, output path).
Anything left out is found in the current workspace. It prints JSON with `project_id`,
`input`, `output` and optionally `application_id`, `threshold`, `max_iterations`,
`source` (the `legacy_code` tree) and `mcm` (the scan's `meta_cognitive_model.json`),
found the way the Java `/fsd-refine` finds them.
Use exactly those values for step 1 `init` and continue the refine loop.
Stop only when it exits non-zero, and then show its error message to the user.

Arguments:
$ARGUMENTS
