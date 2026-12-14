# x870e monitoring & observability plan

Status as of 2026-12-03. twindash already **shows** most of what is below in both UIs (terminal boards +
Grafana), but nothing **alerts**: a check turning red is only seen if someone is looking. The NVMe incident
(below) went 50 hours unnoticed for exactly that reason. This plan adds the missing pieces — alert rules,
notifications, and a handful of collectors — and fixes the thresholds per domain.

Legend for the *have* column: **✅** collected and shown · **◐** collected, needs a rule · **✚** needs a new collector
or tool. Severities: **crit** = page now (push), **warn** = digest (grouped, 30 min), **info** = dashboards and
annotations only.

---

## 0. What prompted this: the NVMe write storm (30 Nov 22:25 → 3 Dec 00:17)

* **What happened**: VS Code's *Tailwind CSS IntelliSense* language server (`bradlc.vscode-tailwindcss-0.16.0`,
  `tailwindServer.js`, cwd `/home/deck/bamr87`) ran out of V8 heap — 2,653 `FATAL ERROR … JavaScript heap out of
  memory` aborts (844 + 1,809 over two VS Code sessions), one every ~68 s for 50 h. VS Code restarted it each time;
  each SIGABRT produced a multi-GB core dump that systemd-coredump wrote, compressed and later vacuumed (MaxUse cap),
  and DrKonqi picked up. Net effect: **~18 TiB written to the NVMe in two days** (≈105 MB/s average, in 1-minute
  bursts of 250–480 MB/s every ~2 min) with almost nothing left on disk. It stopped when VS Code itself crashed at
  00:09–00:16 on 3 Dec.
* **Evidence, proven vs inferred**:
  * *Proven by timing*:
    * Bursts begin 3 min after the VS Code session started (22:22:28 → 22:25).
    * They pause exactly at the VS Code relaunch (1 Dec 19:51–19:53).
    * They stop with the last crashes (00:17).
    * The crash records show `tailwindServer.js` aborting every 114 s (108–119 s), the same cycle as the bursts
      (13–18 GB each).
    * Nothing else changed: container activity and network were flat, and `/home` didn't grow.
  * *Inferred, to be measured*: the bytes one crash costs. It is ~7 GB if each of the 2,653 FATAL log lines is
    one crash, ~13 GB if the 114 s cycle is the crash rate. The likely make-up is the full uncompressed dump
    (systemd-coredump writes it before analysing and compressing it) plus the ~1.3 GB `.zst` it keeps. This is
    settled by the controlled test below.
  * *Controlled test, when the box is back*:
    1. Quiet the box.
    2. Run a plain `node` that fills ~1 GB of heap and calls `process.abort()`, with core dumps on.
    3. Record the nvme0n1 `/proc/diskstats` sectors written before and after.
    4. Repeat with `ulimit -c 0`.
    5. Repeat after the core-dump cap.

    About 1–2 GB written in total.
* **Why Tailwind blew up**: it indexes the whole bamr87 workspace (monorepo + `projects/*`) and logs ~590
  unresolvable `tsconfig` `extends` per session (`projects/ocrmd/mobile`, `projects/skills/docs-site`,
  `projects/it-journey/astro`).
* **Drive health now** — fine, but the loop cost ~1.8 % of rated life in two days:

  | WD_BLACK SN8100 2 TB (fw 830ZRR02) | value | verdict |
  |---|---|---|
  | rated endurance | 1,200 TBW / 5 years → **657 GB/day budget** | |
  | lifetime written | 21.6 TB (1.8 % of TBW) in 253 power-on hours | ok now; the storm ran at **~15× budget** (≈9.6 TB/day) |
  | percent used / available spare | 0 % / 100 % (threshold 10 %) | ok |
  | media errors / error-log entries / critical warnings | 0 / 0 / none | ok |
  | temperature | 35–39 °C; never above warning (90 °C) or critical (94 °C) | ok |
  | PCIe link | 32 GT/s ×4 (Gen5, full) | ok |
  | unsafe shutdowns | 4 | watch |
  | last self-test | success | schedule regular ones |

* **Status 2026-12-06**:
  * **Tailwind**: removed. Uninstalled, and listed in `~/bamr87/.vscode/extensions.json` `unwantedRecommendations`
    (commit `be9bf60f`, 2026-12-04).
  * **Core-dump cap**: in place (`/etc/systemd/coredump.conf.d/50-size-cap.conf`: `ProcessSizeMax=1G`,
    `ExternalSizeMax=1G`), verified by controlled crashes:
    * a 512 MB dump wrote 514 MB;
    * a 2 GB dump was truncated and wrote exactly 1,024 MB;
    * with `RLIMIT_CORE=0` nothing was written.
    So a crash now costs at most ~1 GB, against 7–13 GB before. SteamOS pipes cores through
    `steamos_log_submitter.hooks.coredump` (a Python tee into systemd-coredump, plus Breakpad for non-flatpak
    paths); it passes the crashing process's `RLIMIT_CORE` on, and systemd-coredump honours it.
  * **Detection**: live in twindash. The `crashes` check warns on 3 crashes of one program in 15 min and is crit
    at 10 in 1 h. Each drive line now carries its write rate against the endurance budget (warn 2× for 1 h,
    crit 10× for 15 min).
  * **Still open**: journald retention (≈45 MB, about 20 minutes here) and the alert routing that would push
    these to a phone.
  * **The NVMe**: its own wear counter moved from 0 % to 1 % after the storm.
* **Original fixes (now applied, except journald)**:
  1. Stop the loop at the source — in `~/bamr87/.vscode/settings.json` either disable the extension for the
     workspace or narrow it: `"tailwindCSS.files.exclude": ["**/node_modules/**", "**/.git/**", "**/projects/**"]`
     (or point `tailwindCSS.experimental.configFile` at the real configs).
  2. Make any crash loop cheap — `sudo` drop-in `/etc/systemd/coredump.conf.d/50-cap.conf`:
     `[Coredump]` `ProcessSizeMax=2G` `ExternalSizeMax=2G` `MaxUse=8G` (huge cores get logged, not written).
  3. Keep evidence — journald holds only ~47 MB (about two hours here; the storm's logs were gone):
     `/etc/systemd/journald.conf.d/50-size.conf` `[Journal]` `SystemMaxUse=2G` `SystemMaxFileSize=128M`.
  4. Separately: **krfb** (the VNC server) crash-looped 681 times on 15–16 Nov — check it isn't still unstable.

---

## 1. Architecture: one alert definition, three outputs

```
machines/x870e.toml ──► twindash rules.py ──► Prometheus rule file (evaluated every 30 s)
  (thresholds)               │                       │
                             │                       ▼
                             │                 Alertmanager (new container, loopback) ──► notifications
                             │                       │                                   crit: push (ntfy/Pushover)
                             ▼                       ▼                                   warn: digest (email/Slack)
                       both UIs: "alerts" feed (exporter reads /api/v2/alerts) + an alerts board,
                       Grafana annotations for alert start/stop, game sessions, deploys, reboots
```

* Rules live next to the boards (`twindash/rules.py`), parameterised by the machine file, so every machine gets
  them; the TOML only overrides thresholds (`[alerts.<name>] warn/crit/for/enabled`).
* The exporter's existing health checks become the same rules (one source of truth): `check_level` stays as the
  live verdict, Prometheus adds `for:` durations, history and routing.
* **Dead man's switch**: Alertmanager can't report the box being down. A Watchdog alert that always fires, pinged to
  an external heartbeat (healthchecks.io or a launchd job on the Mac checking `xe` every 2 min) catches host down,
  network down and a dead Prometheus.
* Inhibitions: host down silences everything else; a running Steam game inhibits CPU/GPU *utilisation* warnings
  (not temperatures); maintenance silences via `twindash silence 2h "reason"`.

---

## 2. Tools: have, extend, add

| tool | role | have | plan |
|---|---|---|---|
| twindash exporter | host, GPU (+per-process), containers, app probes, network, journal, storage/SMART, Steam | ✅ | add collectors in §3–§8 marked ✚ |
| node_exporter | per-core CPU, PSI, disks, filesystems, netstat, hwmon, DRM | ✅ | add `--collector.systemd` (unit states, restarts) if it works rootless; else exporter does it |
| Prometheus | 1 y / 60 GB, 5 s for own jobs | ✅ | add rule files + Alertmanager target; recording rules for the heavy panels |
| Grafana (+Infinity) | web UI | ✅ | alert list panel, annotations, `xe-alerts` board |
| terminal UI (tmux) | same boards + btop/amdgpu_top/nethogs | ✅ | alerts board (F1 banner when anything fires) |
| **Alertmanager** | routing, grouping, silences, inhibition | ✚ | container on 127.0.0.1:9093 in the xe-metrics stack |
| **notification channel** | crit push, warn digest | ✚ | **decision needed**: ntfy (self-host or ntfy.sh), Pushover, email, Slack |
| **external heartbeat** | host/network down | ✚ | healthchecks.io ping from Alertmanager Watchdog, or Mac launchd probe |
| **logs: Loki + Alloy** | journald + container logs, LogQL in both UIs, log-based alerts | ✚ | 30 d retention on `/var/mnt/llm`; independent of the fleet's ELK (which can be down) |
| journald | system log | ✅ (tiny) | raise retention (sudo, §0) |
| systemd-coredump / DrKonqi | crash capture | ✅ (uncapped) | cap sizes (sudo, §0); crash-loop collector (§3) |
| udisks2 SMART | drive health without root | ✅ | scheduled self-tests (§5) |
| fleet ELK, Phoenix, otel | app logs, LLM traces | ✅ (fleet) | probes already; alert when the fleet is down (§6) |
| backups | — | ✚ | `/var/mnt/llm/backup` is **empty**: pick a tool (restic/borg to the 8 TB) + freshness metric |

---

## 3. Machine (host)

| alert | signal | threshold / for | sev | have |
|---|---|---|---|---|
| HostDown | external heartbeat missed | 2 min | crit | ✚ |
| HostRebooted | `xe_host_uptime_seconds < 600` | — | info (annotation) | ◐ |
| UnexpectedShutdown | NVMe `unsafe_shutdowns` increased | any | warn | ◐ |
| **CrashLoop** | core dumps per program (systemd-coredump dir + journal "dumped core") | ≥3 in 15 min warn · ≥10 in 1 h crit | warn/crit | ✚ |
| CoreDumpSpace | `/var/lib/systemd/coredump` size | > 5 GB | warn | ✚ |
| CPUSaturated | busy % (all threads) | > 90 % for 15 min | warn (inhibited while gaming) | ◐ |
| LoadHigh | load1 / threads | > 1.5 for 15 min warn · > 3 for 10 min crit | warn/crit | ◐ |
| CPUHot | Tctl | ≥ 85 °C 5 min warn · ≥ 95 °C 1 min crit | warn/crit | ◐ |
| MemoryLow | MemAvailable | < 10 % 10 min warn · < 3 % 2 min crit | warn/crit | ◐ |
| SwapFull | zram used | > 80 % 15 min warn (half full is normal) | warn | ◐ |
| OOMKill | `node_vmstat_oom_kill` increase | any | warn | ◐ |
| Pressure | PSI some: memory > 20 %, io > 30 %, cpu > 50 % | 10 min | warn | ◐ |
| FailedUnits | failed systemd units (system + user) | > 0 for 10 min | warn | ◐ (now: `podman-user-wait-network-online.service`) |
| ClockSkew | timesyncd offset | > 1 s | warn | ✚ |
| JournalErrors | err+ lines/min (non-container) | > 20/min for 10 min | warn | ◐ |
| JournalRetention | oldest journal entry | < 7 days | warn | ✚ |
| ExporterErrors | `xe_exporter_collector_errors_total` increase | > 0 in 15 min | warn | ◐ |

## 4. GPU (RX 9070 XT + iGPU) and LLM serving

| alert | signal | threshold / for | sev | have |
|---|---|---|---|---|
| GPUHot | junction | ≥ 95 °C 5 min warn · ≥ 105 °C 1 min crit | warn/crit | ◐ |
| GPUMemHot | VRAM temperature | ≥ 90 °C 5 min warn · ≥ 100 °C crit | warn/crit | ◐ |
| GPUFanStopped | fan 0 rpm while junction ≥ 80 °C | 2 min | crit | ◐ |
| GPUPower | board power | ≥ 320 W for 5 min | warn | ◐ |
| GPUReset | kernel log `amdgpu … GPU reset` / ring timeout | any | crit | ✚ (log rule) |
| VRAMFull | VRAM used | ≥ 98 % for 30 min | warn (info while ollama holds a model) | ◐ |
| OllamaDown | `xe_ollama_up == 0` | 2 min | crit | ◐ |
| OllamaErrors | failed / total requests | > 5 % over 15 min | warn | ◐ |
| OllamaSlow | generation tok/s vs its 7-day median | < 50 % for 15 min | warn | ◐ |

## 5. Storage

| alert | signal | threshold / for | sev | have |
|---|---|---|---|---|
| FilesystemFull | used % per mount (`[host].mounts`, default 85/95; `/` 95/98) | warn/crit for 5 min | warn/crit | ✅ |
| FilesystemFillingFast | `predict_linear(avail[6h], 7d) < 0` · `(…[1h], 24h) < 0` | 30 min | warn · crit | ◐ (now: `/home` ≈ 100 days) |
| InodesFull | inodes used | ≥ 90 % | warn | ✅ |
| **DriveWriteBudget** | write rate vs endurance budget (TBW ÷ warranty days; SN8100: 657 GB/day) | 1 h rate > 2× budget for 1 h warn · > 10× for 15 min crit | warn/crit | ✚ (would have fired 3 min into the storm) |
| DriveFailing | udisks SmartFailing / NVMe critical warning / spare ≤ threshold | any | crit | ✅ |
| DriveDegrading | bad/reallocated/pending sectors, media errors increase | any | warn (crit if rising) | ✅ |
| DriveWear | rated life used | ≥ 80 % warn · ≥ 95 % crit | warn/crit | ✅ |
| DriveHot | NVMe ≥ 70 °C warn · ≥ 80 °C crit (drive limits 90/94); HDD ≥ 50/60 °C | 5 min | warn/crit | ✅ |
| DriveSelfTest | last self-test result / age (short weekly, extended monthly via udisks) | failed → crit · > 35 d → warn | warn/crit | ✚ |
| DiskLatency | avg ms per write: NVMe > 5 ms, SSD > 20 ms, HDD > 100 ms | 10 min | warn | ◐ |
| DiskBusy | io_time > 90 % | 15 min | warn | ◐ |
| ContainerStorageBloat | podman reclaimable | > 30 GB | info | ✅ (now 15.6 GB) |
| BackupStale | newest backup age | > 26 h warn · > 7 d crit | warn/crit | ✚ (no backups exist) |
| SteamOnNVMe | info card, not an alert: 958 GB of games on `/home` while the 2 TB SSD is empty and unregistered as a library | — | info | ✅ |

## 6. Containers and applications

| alert | signal | threshold / for | sev | have |
|---|---|---|---|---|
| StackDown | containers running vs the expected set (per compose project) | any expected one missing 5 min | crit for core (db, redis, ollama, xe-*) · warn otherwise | ✚ (expected-set config) — the fleet has been down since 12:54 today |
| ContainerUnhealthy | podman health | unhealthy 2 min warn · 10 min crit | warn/crit | ✅ |
| ContainerCrashed | exited with non-zero code | any | warn | ✅ |
| ContainerRestartLoop | RestartCount increase | ≥ 3 in 15 min | crit | ✚ (add RestartCount) |
| ContainerOOM | cgroup `memory.events` oom_kill | any | crit | ✚ |
| ContainerMemoryLimit | memory ≥ 90 % of its limit | 10 min | warn | ✅ |
| ContainerCPU | > 400 % of a core | 30 min | warn | ◐ |
| ContainerLogErrors | error lines/s | > 1/s for 10 min | warn | ✅ |
| AppDown | probe level 2 (not answering) | 3 min | crit for core apps · warn others | ✅ |
| PostgresConnections | connections vs max_connections | > 80 % | warn | ◐ (needs max) |
| ElasticsearchStatus | yellow / red | 10 min / 2 min | warn / crit | ✅ |
| LogstashGC | % time in GC | > 50 % for 15 min | warn | ✅ (the 256 MB heap finding) |
| PrometheusTargetDown | fleet & own targets | own 2 min crit · fleet 10 min warn | crit/warn | ✅ |
| ImageStale | image age / available updates | > 90 days | info | ✚ |

## 7. Network

| alert | signal | threshold / for | sev | have |
|---|---|---|---|---|
| UplinkDown | eno1 operstate | 1 min | crit | ✅ |
| LinkDegraded | negotiated speed < 2.5 Gb/s, carrier changes | 5 min / > 3 per hour | warn | ✅ |
| GatewayLoss | ICMP loss to gateway | > 5 % 5 min warn · 100 % 2 min crit | warn/crit | ✅ |
| InternetLoss | loss to 1.1.1.1 / v6 | > 5 % for 5 min | warn | ✅ |
| InternetLatency | average rtt | > 100 ms for 10 min | warn | ✅ |
| DNSFailures | lookup failures | > 0 for 5 min | warn | ✅ |
| TCPRetransmits | retransmitted / sent | > 2 % for 10 min | warn | ✅ |
| ListenDrops | listen queue overflows | any increase | warn | ✅ |
| Conntrack | entries / limit | > 80 % | warn | ✅ |
| InterfaceErrors | rx/tx errors increase (not the steady eno1 drops) | > 10 in 10 min | warn | ✅ |
| **NewLANExposure** | a listener became reachable from the LAN (`xe_net_listener{firewall="open"}` new series) | any | warn | ✅ |
| FirewallDown | firewalld not running | 1 min | crit | ✅ |
| EgressSpike | off-box traffic per process vs 7-day p99 | 3× for 15 min | info | ✅ |

## 8. Security and access

| alert | signal | threshold / for | sev | have |
|---|---|---|---|---|
| SSHBruteForce | failed ssh auths (journal) | > 10 in 10 min | warn | ✚ (log rule) |
| SSHLoginNew | accepted login from a new source address | any | info | ✚ |
| SudoUsed | sudo sessions | any | info (annotation) | ✚ |
| VNCExposed | 5900 reachable beyond the LAN rule | any | crit | ✅ (exposure table) |

## 9. The monitoring stack itself

| alert | signal | threshold / for | sev | have |
|---|---|---|---|---|
| Watchdog | always firing → external heartbeat | missed 5 min | crit (external) | ✚ |
| ScrapeSlow | exporter scrape duration | > 2 s | warn | ◐ |
| TSDBNearRetention | TSDB size vs 60 GB | > 80 % | warn | ◐ |
| RuleFailures / NotificationFailures | Prometheus rule eval, Alertmanager notify errors | any | warn (to a second channel) | ✚ |
| GrafanaDown / PluginMissing | `/api/health`, Infinity installed | 5 min | warn | ✅ (status) |

---

## 10. AI agents: retrieval, triage, action

Goal: an agent (Claude Code on the Mac or on the box, where `~/.local/bin/claude` already exists) can answer
"what's wrong, why, and what should we do" in a few calls, and can act within a policy. The NVMe investigation
took ~30 manual steps, mostly because of four gaps: no per-process attribution, journal history gone, no
change/event log, and metrics an agent had to discover by guessing PromQL. The items below close them.

### 10.1 Retrieval: built for agents, not just eyes

| piece | what | have |
|---|---|---|
| **MCP server** `twindash mcp` | stdio, run over ssh (`ssh x870e python3 -m twindash mcp`), so nothing new listens on the network. Registered in the twindash and bamr87 `.mcp.json`. Read tools: `health`, `alerts`, `feed(name)`, `query(promql, range)`, `metric_catalog(search)`, `logs(query, since)`, `container(name)`, `drive(disk)`, `top_processes(by=cpu\|mem\|io)`, `events(since)`, `incident(id)` | ✚ |
| **`/api/summary`** | one compact, token-cheap answer to "what's abnormal right now": firing alerts, non-OK checks, deviations from baseline, capacity forecasts, recent events (≈1–2 KB of text/JSON) | ✚ |
| **metric catalog** `/api/catalog` | every metric: name, labels, unit, meaning, normal range on this machine, the thresholds and alerts that use it, example PromQL; generated from the exporter's help strings + the machine file | ✚ |
| **`--json` everywhere** | `twindash health/alerts/feed/query/events/top --json`, stable schemas, plus TSV for large tables | ◐ (feeds are JSON already) |
| **event log** `events.jsonl` | one timeline: reboots, logins, deploys, container start/stop/restart, unit failures, config changes, crashes, alert start/stop, every agent action. Shown in both UIs and as Grafana annotations | ✚ |
| **evidence retention** | journald 2 GB (§0) + Loki 30 d; per-process CPU/mem/**disk-write** top-N every minute, kept 30 d (`xe_process_*`, folded by program name); crash records with the crashing command line | ✚ |
| **baselines** | recording rules for hour-of-week p50/p95 per key signal (CPU, disk writes, egress, latency, container CPU), so "unusual" is computed, not guessed. The storm was 100× the baseline write rate | ✚ |
| **AGENTS.md / CLAUDE.md** | on the box (`~/.local/share/twindash/AGENTS.md`) and in the repo: entry points, tool list, how to investigate common symptoms, what an agent may and may not change | ✚ |
| **Claude Code skill** `xe-triage` | the triage procedure as a skill: summary → alert → runbook → evidence queries → hypothesis → proposed action, citing metrics | ✚ |

### 10.2 Real time: alert → triage → action

```
Prometheus rule fires ─► Alertmanager ─┬─► push / digest (humans)
                                       └─► webhook ─► twindash triage (on the box)
                                                        1. evidence bundle: alert, related metrics ±1 h, logs, top
                                                           processes, recent events, runbook  → incidents/<id>/
                                                        2. claude -p (headless, MCP read tools only, budget-capped)
                                                           → diagnosis + ranked actions with risk
                                                        3. policy: auto-run "safe" actions, ask for the rest
                                                           (push notification with approve / deny), audit to events
```

* **Streaming**: `twindash watch --alerts --events` prints one line per change, which fits Claude Code's
  `Monitor`. The exporter also serves the same as SSE (`/api/stream`), so a long-running agent reacts in
  seconds instead of polling.
* **Runbooks**: `docs/runbooks/<Alert>.md` for every alert, with *diagnose* (exact MCP calls and queries) and
  *remediate* (actions with risk levels). The alert annotation links them, and triage loads them.
* **Actions** go through one policy file (`[actions]` in the machine TOML). Each action is: allow (auto) · ask
  (approve from the phone) · deny. Every one is dry-run first, rate-limited and audited.

  | action | default | why |
  |---|---|---|
  | restart a crashed / unhealthy non-core container | allow (max 3 per hour) | cheap, reversible |
  | silence an alert during declared maintenance | allow | |
  | stop a process in a crash loop that is wearing a drive (e.g. the Tailwind server) | ask | user's session |
  | `podman image prune` / build-cache prune when a filesystem > 95 % | ask | frees space, but deletes |
  | start a SMART short self-test | allow (weekly at most) | non-destructive |
  | restart core services (db, ollama, the stack) | ask | user-visible |
  | anything with `sudo`, deleting data, firewall changes | deny (propose only) | |

* **Scheduled agent checks**:
  * a daily digest (headless `claude -p` or a Claude Code routine): trends, capacity forecasts, drive wear rate,
    anomalies vs baseline, open incidents, one paragraph to the warn channel;
  * a weekly capacity & hygiene report: reclaimable space, stale images, failed units, update status.
* **Guardrails**:
  * agents get the read-only MCP tools by default, and action tools only through the policy;
  * the triage agent runs with a token/time budget and never chains actions without a fresh evidence check;
  * every agent action becomes an event, so the next agent (or human) sees what was done.

---

### 10.3 Built (2026-12-06): journal triage

The log side of 10.2 exists as `twindash triage` (README § Journal triage): deterministic log rules for the §3–§8
signals that live in the journal (GPU resets, disk/NVMe errors, OOM, ssh/sudo, crash and restart loops, floods),
a local-LLM verdict per new or alerting pattern, `events.jsonl`, desktop + Mac notifications (decision 1: Mac + box
desktop, no external service) and an on-demand Ollama that pauses for games (decision 7, for the log side: on the
box, local model, no spend). Still open from this plan: Alertmanager for the metric rules, the external heartbeat
beyond the Mac poller's "box not answering" notice, the MCP server and the action policy.

## 11. Phases

1. **This week**
   * The three fixes in §0 (Tailwind workspace setting; core-dump cap; journald retention).
   * `rules.py`: rules from the tables above, thresholds in TOML; the alerts feed and alerts board in both UIs.
   * Alertmanager + one channel; an external heartbeat.
   * Collectors: crash loop, drive write budget, container RestartCount and OOM.
   * Agent basics: `/api/summary`, the metric catalog, `--json` on the CLI, `events.jsonl`, AGENTS.md, and the
     read-only MCP server.
2. **Next**
   * Loki + Alloy (journald + container logs) for the log-based rules (GPU reset, SSH, journal errors).
   * Per-process disk/CPU top-N, so a writer like the Tailwind loop is named, not inferred. This needs the `io`
     cgroup controller delegated (root) or `/proc/<pid>/io` sampling.
   * SMART self-test schedule.
   * Backup job + freshness metric.
   * The expected-containers set per project.
   * Agent triage: the webhook → `twindash triage` → headless Claude pipeline; runbooks for the crit alerts; the
     action policy with "ask" approvals; the `xe-triage` skill; `watch` / SSE streaming.
3. **Later**
   * Grafana annotations (game sessions, deploys, reboots, alerts).
   * Image-update and SteamOS-update tracking.
   * Runbook links on every alert.
   * Recording rules for heavy panels, plus hour-of-week baselines.
   * The daily digest and weekly report agents.
   * Widening "allow" actions as trust builds.

## 12. Decisions needed

1. Notification channel(s) for crit and for warn (ntfy / Pushover / email / Slack) and quiet hours, if any.
2. Which containers are "must run" (crit when down) vs best-effort; and whether today's fleet outage (everything
   stopped 12:54, three reboots) was intended.
3. The `sudo` changes in §0 (core-dump cap, journald size) and, optionally, `io` controller delegation.
4. Backup target and scope (the 8 TB `/var/mnt/llm/backup` is empty).
5. Whether gaming should silence utilisation warnings (proposed: yes, never temperatures).
6. The agent action policy (§10.2): which actions run on their own, and where approvals arrive (the same push
   channel with approve / deny, or only in a Claude Code session).
7. Which Claude Code runs triage: headless on the box (always on, uses the box's `claude` login) or on the Mac
   (only while it's awake). Also a spend cap per incident and per day.
