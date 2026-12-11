# 0003. Repair the part, not the whole

- Status: accepted
- Date: 2026-12-10

## Context

Asked to rewrite a whole tutorial because one step failed, the 8B model fixed that step and broke another often enough that drafts went round in circles until the attempt limit.

## Decision

A task may answer a failed check with a `Patch`: messages that ask for one part of the draft (one step), the schema of that part, and a function that puts the answer back into the draft. The engine then checks the whole draft as usual. After two tries at the same part, the task asks for a whole new draft instead.

## Consequences

- Repairs converge more often, and cost fewer tokens.
- The task has to say which part a problem belongs to; problems that do not name one part get a whole redraft.
- In template mode the model writes only words, so repairs ask for all the words again with the problems and the previous answer: short enough that a patch buys little.
