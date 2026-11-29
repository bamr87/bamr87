### Fixed

- The `console-instance` feature fragment declared `surface: console`, which the feature index refuses, so `jev-number.yml` failed its verification on main and published no numbers; it is `surface: ui`.

### Added

- `python3 -m tools.jev number verify` compiles the pending fragments in a scratch copy and checks the result as `jev-number.yml` does on main, so a fragment main would refuse fails in its own pull request (drift check (t); `focus.py` owes it when fragments change).
