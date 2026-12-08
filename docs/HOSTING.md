# Hosting — the platform on Google Cloud, entered through the main site

> Where the platform runs in the cloud, how a person gets into it from bash-365.com, and the four switches that decide what exists and what is reachable. Nothing here has been applied.

The decision record is [ADR 0020](adr/0020-platform-on-google-cloud.md). This page covers phase G0: the description, the infrastructure as code and the rules. Where repos deploy today is [CLOUDS.md](CLOUDS.md); how a machine becomes a node is [PLATFORM.md](PLATFORM.md).

## The model in one paragraph

The platform (bashOS, the Harness Console, zer0-CMS and each repo's application) is hosted on **Google Cloud**, first on **one machine that is a fleet node**: a virtual machine on Debian with bashOS, running the same compose stacks as any node. **The main site is the way in**: bash-365.com carries a sign-in page that links to each hosted service's own sign-in. A service signs people in on its own host, so it is linked and never framed. One file, [`_data/hosting.yml`](../_data/hosting.yml), says what is hosted, and four switches in it decide what exists and what the internet can reach. Three are the platform's and ship off. The fourth, `dev.enabled`, is for a smaller **development instance** beside it, which is never public; it ships on because the maintainer asked for the instance. No switch creates anything until you apply a plan.

```text
   a visitor                     bash-365.com  (the main site, Azure Static Web Apps)
       │                                  │  /sign-in/  lists each ENABLED service
       ▼                                  ▼
   https://cms.bash-365.com/studio/  ─────────────────────────────┐
       │  ports 80 and 443, only while node.public is true         │ DNS: Microsoft 365
       ▼                                                           │
 ┌───────────── Google Cloud · one machine · a fleet node ────────┴──────────────┐
 │ reverse proxy with certificates (G2)                                           │
 │   └─ zer0-CMS: web · worker · scheduler · relay · Postgres (vector) · Redis    │
 │ bashOS · the Harness Console on loopback (never public: G4)                    │
 │ data disk: databases, media, checkouts  ── daily snapshots                     │
 │                                         ── backups to a bucket it cannot erase │
 └──────▲──────────────────────────────────────────────────────────────────────── ┘
        │ SSH, only through the provider's identity-aware tunnel, as yourself
   the maintainer:  infra/gcp/deploy.sh  (plans by default, applies a saved plan)
```

## The four switches

All four are in `_data/hosting.yml`. Flipping one is a pull request, then a plan you read and apply. The first three are the platform's: they ship `false` and are flipped in order. `dev.enabled` is on its own and ships `true`, because the maintainer asked for a development instance on 2026-11-28. It still creates nothing until `infra/gcp/deploy.sh dev --apply`.

| Switch | While it is `false` | Flip it when |
| --- | --- | --- |
| `node.enabled` | `infra/gcp/node` plans nothing; no machine exists and nothing is billed | the landing zone is applied and you are ready for a machine that costs money every hour |
| `node.public` | no rule lets the internet reach ports 80 and 443; the machine is reached only by SSH through the tunnel | a service on the machine answers, has its own sign-in with sign-up closed, and its DNS record exists |
| `services.<name>.enabled` | the main site's sign-in page does not offer the service | nothing is left in the service's `needs` and `node.public` is true |
| `dev.enabled` | `infra/gcp/deploy.sh dev` plans nothing; no development instance exists and none is billed | it ships `true`; set it `false` and apply to remove the instance |

`tools/test_hosting.py` holds the order: `node.public` needs `node.enabled`, and a service cannot be enabled while it still owes something or while the front door is shut.

`node.enabled` is one-way once it is applied; see [Taking the node down](#taking-the-node-down). The other three go both ways.

## Operate — the short card

A new project needs two APIs before the landing zone's first plan. The plan itself reads the project through Cloud Resource Manager, so the module cannot be what enables it. Run this once for each project, and give it a minute to take effect:

```bash
gcloud auth login                          # gcloud's own sign-in, as yourself
gcloud services enable cloudresourcemanager.googleapis.com serviceusage.googleapis.com --project <the project>
```

Then:

```bash
gcloud auth application-default login      # once, as yourself: what OpenTofu signs in with
export GCP_PROJECT_ID=<the project>        # never committed
infra/gcp/deploy.sh foundation             # plan the landing zone
infra/gcp/deploy.sh foundation --apply     # apply exactly that plan
infra/gcp/deploy.sh node                   # plan the machine (nothing while node.enabled is false)
python3 tools/test_hosting.py              # the rules, offline
```

`deploy.sh` needs OpenTofu (`brew install opentofu`). It never applies without `--apply`, and `--apply` uses the plan the last run saved and refuses if the module or `_data/hosting.yml` changed since, or if `GCP_PROJECT_ID` names another project than the plan was made for. State lives in `~/.local/state/bamr87-infra/`, outside every checkout.

## A development instance

`_data/hosting.yml` `dev:` describes a second, smaller machine for review and validation. Its switch, `dev.enabled`, ships `true` at the maintainer's request (2026-11-28), and nothing exists or is billed until `deploy.sh dev --apply`. It is the same module as the platform's machine with its own state, and three rules that `tools/test_hosting.py` holds:

- **Never public.** `dev.public` is always false. It is reached through the identity-aware tunnel and shows up on your own `127.0.0.1`.
- **Nothing durable.** No data disk, no snapshots, no backups bucket and no deletion protection, so `infra/gcp/deploy.sh dev --destroy` and then `--apply` removes all of it.
- **No client data.** It runs a service's development stack with made-up content. Sign-in codes are printed to the app's log because it has no email sender.

```bash
infra/gcp/deploy.sh dev              # plan, then: infra/gcp/deploy.sh dev --apply
infra/gcp/dev/up.sh                  # zer0-CMS's own `docker compose --profile content`, on the machine
infra/gcp/dev/up.sh --tunnel         # forward it, then open http://127.0.0.1:8000/studio/
infra/gcp/dev/up.sh --account        # make the first account
infra/gcp/dev/up.sh --codes          # the mail the app and its worker logged: the sign-in codes
```

It is billed for every hour it exists, like any machine. `dev.enabled: false` and an apply, or the `--destroy` plan, ends that.

## Taking the node down

Once the node is applied, `node.enabled: false` does not remove it. The plan fails, because the data disk and the backups bucket carry `prevent_destroy`, and the machine has deletion protection behind that. Nothing changes, and the machine keeps running and billing. That is deliberate: one line in a data file must not be able to delete the platform's data.

**To pause it**, stop the machine: `gcloud compute instances stop <name> --zone <zone>`. The machine type is no longer billed; its disks, its address, its snapshots and its backups still are. `gcloud compute instances start` brings it back.

**To remove it**, take the protections off first and the machine second:

1. Copy out what you want to keep. Every service is off the main site (`services.<name>.enabled: false`), and the last backup has been restored somewhere else once.
2. In a pull request that says it is a teardown, leave `node.enabled: true` and edit `infra/gcp/node/main.tf`: `prevent_destroy = false` on the data disk and on the bucket, and `deletion_protection = false` on the machine. `tools/test_hosting.py` holds all three, so the same pull request changes it. Plan and apply `node`: the plan changes the machine's deletion protection and destroys nothing.
3. Empty the backups bucket, deleted versions included. The provider refuses to delete a bucket that still holds anything.
4. Set `node.public: false` and `node.enabled: false`, plan `node`, and read it: it destroys the machine, its data disk, its address, its network and the bucket. Apply it.
5. Delete the snapshots by hand. The schedule keeps them when their disk is deleted, and they are billed until they go.
6. Put the protections back in `main.tf` before the node is ever enabled again.

## What is created

| Module | Creates | Billed while idle |
| --- | --- | --- |
| [`infra/gcp/foundation`](../infra/gcp/foundation/SCHEMA.md) | the APIs the platform uses; a keyless sign-in for GitHub Actions (Workload Identity Federation) with a deploy identity for each service that names one; a pull-through of ghcr.io; a budget alert when `GCP_BILLING_ACCOUNT` is set | No |
| [`infra/gcp/node`](../infra/gcp/node/SCHEMA.md) | a private network with two firewall rules; a fixed address; the machine; a data disk with daily snapshots; a backups bucket; the machine's own identity with three roles | Yes: the machine, its disks, its address and its snapshots |

The budget alert warns at 50, 90 and 100 percent of its amount. It does not stop spending. Read the machine type's price in the provider's calculator before flipping `node.enabled`.

## How a person gets in

1. They open the main site and choose **Sign in**.
2. The sign-in page lists each service whose `enabled` is true, with a link to `https://<host><sign_in>`.
3. The service signs them in on its own host. For zer0-CMS that is its studio: a local account with an emailed code, a passkey or a second factor, or single sign-on through an OpenID Connect provider. Sign-up is closed, and a new account sees nothing until an operator gives it a group.

Nothing is framed and no session is shared between the main site and a service. Each service has its own host name under the main site's domain, so its cookies and its content policy stay its own.

## What is public, and what is not

- **Public, once its switches are on:** a service that has its own sign-in with sign-up closed. zer0-CMS is the first.
- **Never public as it is:** the Harness Console. It holds the fleet's GitHub credentials and runs jobs, and it has no sign-in. On the machine it binds loopback and is reached over the node's link, until private mode (ADR 0006) or an identity-aware proxy stands in front of it (ADR 0020, G4).
- **Public already, and separate:** the read-only portal build of the console. It is a static site and may be served from anywhere.

## Security

- **No stored cloud key.** A workflow signs in with GitHub's own token through Workload Identity Federation, and only from a repo and GitHub environment `_data/hosting.yml` names. Each deploy identity trusts its own repo and environment together, so a job in one environment cannot sign in as the identity of another. A person signs in as themselves. No service account key is created.
- **No SSH from the internet.** Port 22 is open only to the provider's identity-aware tunnel. The operator connects with `gcloud compute ssh <name> --tunnel-through-iap` and their own identity. This module writes no SSH key to the project or the machine, but one does exist: the first `gcloud compute ssh` makes a key pair on the operator's own computer (`~/.ssh/google_compute_engine`) and registers its public half with their OS Login profile. The private half is a file on that computer; guard it like one.
- **The machine cannot erase its backups.** It may add a backup to the bucket and read one back. It may not delete or replace one, and the bucket keeps versions.
- **No backup expires on its own.** The bucket deletes only what a person already deleted or replaced, 90 days after that. A live backup is never removed for its age, so if backups stop, the last ones stay. The bucket therefore grows until something prunes it: keeping the newest by count is part of the backup schedule (G3).
- **What holds data cannot be planned away.** The data disk and the backups bucket carry `prevent_destroy`, and the machine has deletion protection.
- **No identifier in the repo.** The project id, its number, the billing account and the machine's address come from the environment or from an apply's output. `_data/` is public site data.
- **CI holds no cloud credential.** `.github/workflows/infra.yml` formats and validates the modules. Only the maintainer plans and applies.

## What is yours

- Choosing the Google Cloud project and linking billing.
- Every `infra/gcp/deploy.sh … --apply`.
- Each switch in `_data/hosting.yml`.
- The DNS record for each host, in the Microsoft 365 admin center.
- Every secret a service needs, and the choice of an email sender.

## What comes next

| Phase | Adds |
| --- | --- |
| G1 | The landing zone and the machine applied; bashOS installed; the machine enrolled in `_data/fleet.yml` `nodes:` |
| G2 | zer0-CMS on the machine: its image and production compose file (built in its own repo), a reverse proxy with certificates, an email sender, its DNS record, and the main site offering it |
| G3 | Database backups on a schedule, pruned by count, and a restore drill, before any client data |
| G4 | The console behind a sign-in, and where the portal build is served |
| G5 | Each repo's application, one per change |
| G6 | One sign-in for every service |
| G7 | Managed services where they pay for themselves, then a cluster |

## Files

| File | Role |
| --- | --- |
| `_data/hosting.yml` | What is hosted: the provider and region, the main site, the machine, the development instance, each service, and the four switches |
| `infra/gcp/foundation/` | The landing zone in OpenTofu |
| `infra/gcp/node/` | The machine in OpenTofu |
| `infra/gcp/deploy.sh` | Plan a target (`foundation`, `node`, `dev`), apply its saved plan, or plan the development instance's removal |
| `infra/gcp/dev/` | The scripts that start a service's development stack on the development instance and forward it to your loopback |
| `tools/test_hosting.py` | The rules of `hosting.yml`, no identifier in the repo, the switches gating every resource, the two ways in, and the script planning by default |
| `.github/workflows/infra.yml` | Formats and validates each module; holds no credential |
| [ADR 0020](adr/0020-platform-on-google-cloud.md) | The decision, the prior art and the phases |
