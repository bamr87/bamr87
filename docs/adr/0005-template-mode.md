# 0005. Templates: people write the labs, the model writes the words

- Status: accepted
- Date: 2026-12-11

## Context

In invent mode the model writes a whole tutorial from nothing. The second full run reached 79 pages in an hour; the checks accepted 23; a person's read kept none. The commands ran, but the words described something else, carried notes about a repair, hid failures behind `|| true`, repeated steps, or framed a harmless lab as an attack, and one page crossed the content boundary (SAFETY.md). Tightened checks reject 13 of the 23 by code, but 10 still pass every check and are wrong. Inventing a working, truthful exercise is beyond what an 8B model does reliably, and no mechanical check can tell a true explanation from a plausible one in general.

## Decision

Move the hard part out of the model. People write labs as templates (TOML, with slots and options); code picks one by matching topic patterns against the page's study guide, fills an option, and runs it in the lab before any model call. The model writes only the words around known-good commands, shown each step's purpose note, commands and real output. The words are held to the content rules and to a groundedness check: every name and number they use must be visible in what the reader has seen by then. A reviewer objection sets the template aside for that page and plans the next. Invent mode stays for comparison.

## Consequences

- The commands of every tutorial are vetted by a person once per template, not once per page, and cannot cross the content boundary.
- Variety is limited to the templates: 29 templates with 3 options each serve 213 pages, and the ranking spreads them within a game. Pages that match no topic get a family default, which may fit loosely.
- The words can still be wrong in ways the checks cannot see, so a person still reads every page; but there is much less to get wrong.
- Adding a template is the way to improve coverage, and `selftest` plus the offline tests keep each one honest.
