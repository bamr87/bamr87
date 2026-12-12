# tools/localloop/systemd

`localloop@.service` runs one run file as a systemd user service: `localloop@NAME` runs `targets/NAME.toml`, logs to `~/.local/state/localloop/NAME.log`, and stops cleanly on `systemctl --user stop` (the attempts in flight finish, within five minutes).

```bash
systemctl --user link ~/bamr87/tools/localloop/systemd/localloop@.service   # once
systemctl --user start localloop@lifehacker-wargames
systemctl --user stop localloop@lifehacker-wargames
```

The unit assumes the hub is checked out at `~/bamr87`, and runs the localloop in that checkout. It wants `ollama.service` started first; the run file's `start_cmd` starts it too if it stops during a run. Exit status 1 (some items failed) counts as success: failures are a result, recorded in the ledger. See [docs/OPERATIONS.md](../docs/OPERATIONS.md#as-a-service).
