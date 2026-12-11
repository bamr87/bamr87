# 0002. The model answers in JSON and never acts

- Status: accepted
- Date: 2026-12-10

## Context

Agent loops usually let the model call tools: edit files, run commands. A small model doing that unattended makes mistakes that are hard to undo and easy to miss, and its tool calls are a channel for content the operator never sees until it is in the repository.

## Decision

The model never touches the repository and never runs anything. Each request carries a JSON Schema, which Ollama enforces with structured output (`format`), and the answer is data: a draft, a part of a draft, or a review. The task's code renders pages, runs commands in a sandbox, writes files, and puts files back.

## Consequences

- Malformed output is impossible at the server; a wrong shape cannot reach the checks.
- What the model may produce is exactly what the schema allows. Template mode narrows it to words (0005).
- The loop does not need the model to support tool calling, and any model the server can constrain will do.
