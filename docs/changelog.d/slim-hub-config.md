### Changed

- `_data/fleet.yml` is 4,651 lines instead of 5,309: the prose banner above each section moved verbatim to `docs/FLEET-CONFIG.md`, and the file keeps a one-line pointer per section and its inline comments.
- The profile README is back under its UPS-DOC-08 budget (933 prose words, was 2,037): the experience, services and skills blocks link the site's profile pages instead of repeating them.
- fleet-infra, kvlite and netprobe leave the weekly repo-evolution loop (`auto_evolve: false`): at the experiment tier they carry the lite kit only (constitution § 36.5).

### Removed

- The `verification:` block of `_data/fleet.yml`, which no code read; fleet-verify's knobs live in its workflow and `templates/verify/`.
