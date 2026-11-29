### Added

- The hub's compose stack and dev container run on rootless Podman: `FLEET_USERNS_MODE=keep-id` and `DOCKER_SOCK` in `.env` give `devenv`, `console` and `tui` a writable `/workspace` and the Podman socket; both are no-ops under Docker (docs/CONTAINERS.md#podman).

### Fixed

- "Reopen in Container" failed on every engine: the `docker-in-docker` feature refuses `moby: true` on the Debian trixie base, and the `node` feature (a second, nvm-managed Node beside the image's pinned one) failed enabling corepack. The first now uses Docker CE packages and the second is gone.
- `tools/dash serve` in `devenv` failed (`npx tsc` fetched an unrelated npm package): `tools/console/web/node_modules` is the `console` service's volume mount point, left empty in the bind-mounted tree, so `web-deps.sh` skipped the install. `devenv` now mounts the same `console-web-modules` volume, and `web_deps` tests for an install rather than the directory.
- `tools/setup.sh` created no README venv in the dev container, because the `.venv` named-volume mount point already existed (empty), and the `postCreateCommand` then failed on the missing `pip`.
