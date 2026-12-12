### Fixed

- `tools/conformance.py` UPS-QA-10 (tests present) recognises Go `*_test.go`, Java/Kotlin `*Test` and `*Tests` files and Rust/Go/Java files in a tests directory, so a Go repo with root tests (netprobe) no longer fails it as having none (#1002).
