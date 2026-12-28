# ADR 0037 — One component contract, met through three standard libraries, and Mantine stays for the console and zer0-CMS

- **Status**: proposed
- **Date**: 2026-12-28
- **Deciders**: Amr chose this on 2026-12-28 ("go with your recommendations", on the plan in PR #1468); an agent drafted the record
- **Related**: constitution § 18, § 33 and § 38; [amendment 0041](../amendments/0041-standard-ui-ux-toolkit.md) (the standard toolkit); [amendment 0052](../amendments/0052-ui-ux-design-system.md) (zer0-mistakes owns the design system); [ADR 0031](0031-console-app-shell.md) (the console's shell); [the plan](../DESIGN-HARMONIZATION.md); epic #1450

<!-- Accepted in and Completed are added by the post-merge ratify job when the maintainer merges this ADR's PR and when the maintainer closes the Tracking issue as completed (docs/adr/README.md#lifecycle). Never write them by hand. A PR that adds or changes an ADR is gated (constitution § 12.3). -->

## Context

The fleet is moving to one UI, based on the Harness Console and owned by `bamr87/zer0-mistakes`. Its frontends are built on different component libraries: the Jekyll sites on Bootstrap 5.3, cv-pro on shadcn/ui, the console and zer0-CMS on Mantine, and several apps on their own CSS.

§ 33 names shadcn/ui as the standard for new or reworked React interfaces. It lets existing Mantine surfaces stay until a rework, as a temporary deviation, and amendment 0041 asks for a longer-lived ADR if Mantine should stay. The console has about 60 pages on Mantine and is the design the rest of the fleet will copy. Rebuilding it first would hold up the shared shell and components, and would change the reference while others are matching it.

Without a decision, the shared component work would start against a console whose own library is due to be replaced.

## Decision

1. **One contract per component, in zer0-mistakes.** It names the component's parts, states, tokens and keyboard behaviour. No new component library is written.
2. **Three libraries meet it.** Bootstrap 5.3 for the Jekyll sites, and for Django and static HTML apps when they are reworked. shadcn/ui on Radix and Tailwind for every other React app. Mantine for the console and zer0-CMS.
3. **Mantine stays for those two repos**, as a standing deviation from § 33 rather than a temporary one. zer0-mistakes ships the Mantine theme, taken from the console's `theme.ts`. No other repo adopts Mantine, and a new React surface starts on shadcn/ui.
4. **The three are held together by a test.** One sample screen is built in each library, and zer0-mistakes CI compares their sizes, colours and states with the contract.

## Consequences

**Positive**

- The console stays the reference while the rest of the fleet moves toward it.
- Each repo keeps the library it knows, and accessible behaviour comes from maintained projects.

**Negative**

- A change to a component's contract is made three times, once per library.
- The console and zer0-CMS cannot take components from the shadcn registry, and the other React apps cannot take theirs.
- Bootstrap, Radix and Mantine differ in small behaviours, so the contract can require only what all three can do.

## Alternatives considered

- **Rebuild the console and zer0-CMS on shadcn/ui.** Two libraries instead of three, but it comes before any fleet benefit and moves the reference during the rollout.
- **Move every React app to Mantine.** It matches the console most closely, but it contradicts § 33 and rebuilds the apps already on Tailwind.
- **One Web Components library for every framework.** A single implementation, but it would sit beside Bootstrap, Mantine and shadcn in every repo, and UPS-FE-08 forbids loading two UI frameworks.

## Supersedes / Superseded by

- Supersedes: none
- Superseded by: none
