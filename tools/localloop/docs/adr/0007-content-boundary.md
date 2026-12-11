# 0007. A content boundary enforced in code

- Status: accepted
- Date: 2026-12-10, extended 2026-12-11

## Context

The first task writes tutorials for pages about security wargames. Left alone, a model explaining a level about memory corruption drifts toward demonstrating it, and an operator printing the output can reproduce harmful content without meaning to. Both happened during development (SAFETY.md).

## Decision

Tutorials are benign by construction: build, observe, inspect, compare, fix. No exploits, payloads, injection strings, crashes or memory corruption, no programs that start a shell or change user, no cracking, nothing that touches the games' servers or gives a solution. The boundary is enforced in layers that do not depend on the model's judgement: templates written by people, command rules and word rules in code, an isolated lab, a reviewer objection that sets a template aside, and a person's read before commit. Operators screen output with rule names before reading any page, and never print a flagged one.

## Consequences

- Some levels get a tutorial on a neighbouring defensive skill rather than on their own mechanism, and some may get none. That is accepted.
- New templates and rules are reviewed against SAFETY.md; the boundary is never loosened to raise the yield.
