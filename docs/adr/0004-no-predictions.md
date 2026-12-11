# 0004. Do not ask a small model to predict

- Status: accepted
- Date: 2026-12-10

## Context

The first design asked the model for each step's expected output, and checked the prediction against the lab. The model was wrong about a quarter of the time, mostly about details (spacing, counts, order) of commands that were otherwise fine, and repairs spent their attempts on predictions.

## Decision

The lab supplies the output, and the page is rendered from what the lab printed, never from what the model expected. A prediction is asked for only where it is cheap and telling: the last step's result in invent mode, held against the draft as evidence that the model understood its own commands. A wrong guess about a middle step is dropped. In template mode the model is shown the real output and asked to describe it.

## Consequences

- Fewer wasted attempts, and no published output that the lab did not print.
- The model can still describe the output wrongly; that is what the groundedness check in template mode is for.
