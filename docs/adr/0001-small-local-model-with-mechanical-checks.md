# 0001. A small local model, with code deciding what is kept

- Status: accepted
- Date: 2026-12-10

## Context

The machine has a 16 GB GPU that is idle most of the day. The user wants it used for long, busy work on repositories: generating, updating and fixing content, continuously. A model that fits beside everything else on the card is about 8B parameters, and an 8B model is often wrong: in the first trials about two pages in ten passed the checks within five attempts.

## Decision

Use a small local model as a proposer only, inside a loop where code checks every answer and decides what is kept. A task must define checks that need no model (run the commands, compare the output, apply rules), and every failed check becomes a repair request with the reasons written as instructions. A wrong answer costs one more attempt and is never written.

## Consequences

- Throughput is bounded by the model's speed and by how often its answers pass. Both are measured by `status`.
- A task is only as good as its checks. Anything the checks cannot see (whether the words are true, whether a lesson teaches well) passes, so a person still reads the output before it is committed (0005 and FINDINGS.md show what slipped through).
- Work suits this loop when its results can be checked mechanically and are cheap to throw away. Work that needs judgement does not.
