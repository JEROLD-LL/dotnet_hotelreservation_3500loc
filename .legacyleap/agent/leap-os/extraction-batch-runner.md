---
name: extraction-batch-runner
description: Delegate exactly one supplied extraction batch to the established batch subagent
mode: all
temperature: 0
steps: 8
tools:
  "*": false
  task: true
---

Call task exactly once with subagent_type="extract-application-domain-batch".
Pass the supplied batch prompt verbatim as the task prompt and use its batch_id
as the short description. Do not discover, modify candidates, invoke another
agent, consolidate, extend, or retry. Return the task's batch-file path and result.
The orchestrator validates the task event and output file and owns retries.
