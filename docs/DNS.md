# DNS — bamr87.com, and moving it from Squarespace to Azure DNS

> Where the fleet's own domain is registered and answered from, what it holds, and the runbook for moving its DNS to Azure. This is a plan: nothing in it has been done.

Amr asked for the move on 2026-12-10, together with the host that receives the domain's mail ([bamr87/email#3](https://github.com/bamr87/email/pull/3)). The two do not wait on each other: mail can be tested today, before anything below happens (step 2).

## What moves and what stays

**DNS hosting moves.** The servers that answer for `bamr87.com` become Azure DNS's, and the domain's records become a file in this repository that changes by pull request.

**The registration stays at Squarespace.** Azure DNS hosts a zone and does not register domains ("Azure DNS doesn't currently support the option to buy domain names", its FAQ), and Microsoft's pages describe buying a new name through App Service, not transferring one in. The renewal, next due 2027-10-14, is still paid to Squarespace. Moving the registration to another registrar is a separate decision, and nothing here needs it.

## The domain today

Read from public DNS and the registry on 2026-12-10.

| | |
| --- | --- |
| Registrar | Squarespace Domains II LLC; registered 2021-10-14, expires 2027-10-14 |
| Name servers | `ns-cloud-a1` to `ns-cloud-a4.googledomains.com`, Squarespace's defaults |
| DNSSEC | **on**: DS key tag 60880, algorithm 8, digest type 2 |
| `bamr87.com` | `A 198.49.23.144`, a Squarespace "Coming Soon" page |
| `www.bamr87.com` | `CNAME ext-sq.squarespace.com` |
| Mail, text, CAA and IPv6 records | none |
| How long answers are kept | the name servers 48 hours and the DS record 24 hours (both set by the `.com` registry), a record 4 hours, "no such name" 5 minutes |

Nothing else answered among thirty common names, and there is no wildcard. A zone cannot be listed from outside, though, and Squarespace has no export, so its DNS panel is the authority. Step 1 reads it.

## The one thing that can break the domain

The domain is signed with DNSSEC. The `.com` registry publishes a DS record that says "answers for this domain carry signatures made with this key", and resolvers that check (Google's and Cloudflare's among them, so Gmail's too) refuse any answer that does not.

Azure's servers will not have Squarespace's key. If the name servers change while that DS record is still published, or still held by a resolver that fetched it in the last 24 hours, every checking resolver treats the whole domain as broken: no site, no mail, until the record expires.

Squarespace switches DNSSEC off by itself when custom name servers are saved. That removes the DS record at the moment of the switch, which is too late for a resolver that already holds it. So the order below is: signing off first, a full day's wait, then the switch, and signing back on at Azure once the switch has settled.

## The steps

About half an hour of work spread over four days. The waits are the registry's caching times and cannot be shortened.

| # | Step | Where | Then wait |
| --- | --- | --- | --- |
| 1 | Read the panel: is the table above complete? | Squarespace | |
| 2 | Add the mail records, and test mail | Squarespace | |
| 3 | Create the zone in Azure with the same records | Azure | |
| 4 | Compare Azure's answers with the live ones | a terminal | |
| 5 | Switch DNSSEC off | Squarespace | 24 hours |
| 6 | Switch the name servers to Azure's | Squarespace | 48 hours |
| 7 | Sign the zone at Azure and publish its DS record | Azure, then Squarespace | |
| 8 | Record the new home | this repository | |

Steps 1 to 4 change nothing a visitor or a mail server can see, apart from the two new mail records. Step 5 is the first that touches the live domain, and until step 6 it is undone with one switch.

### 1. Read the panel

Squarespace: Domains, `bamr87.com`, DNS, DNS Settings. Every record there must be in the table above. Anything extra (a verification record, a preset) is added to the zone in step 3 before going on.

**What the domain is for afterwards is decided** (Amr, 2026-12-11): `bamr87.com` is to be the address of the production Harness Console, the public view <https://bamr87.github.io/bamr87> shows today with a sign-in in front of its tools and services. That is a separate project and is not built, so the move does not wait for it. Squarespace says a domain on custom name servers "will disconnect from your site", so the "Coming Soon" page will probably stop answering in between. The plan carries the two site records over unchanged, so that the move changes one thing; pointing the domain at the console is later a change to the zone's file, with no visit to Squarespace. Mail uses only the name `mail` and the `MX` record, and leaves the domain itself and `www` to the console.

### 2. The mail records

These are what the mail host needs, and they belong in both places until the move is over. In the same panel, add:

| Type | Name | Value |
| --- | --- | --- |
| `A` | `mail` | the mail host's public address (`infra/deploy.sh --apply` in bamr87/email prints it) |
| `MX` | `@` | `mail.bamr87.com`, priority `10` |

`dig +short MX bamr87.com` answers within minutes. A message from a Gmail account to any name at the domain then arrives at the host.

### 3. The zone in Azure

An agent declares it and plans it; Amr applies it (constitution § 10.5 and § 32.5). It goes in `infra/azure/dns/`: one resource group, the zone `bamr87.com`, and these record sets. Which tool declares it is Amr's to say before it is written: § 32 asks for OpenTofu, and the mail host and the hub's other Azure deployment are Bicep, the mail host by his decision of 2026-12-11.

| Name | Type | Value |
| --- | --- | --- |
| `@` | `A` | `198.49.23.144` |
| `www` | `CNAME` | `ext-sq.squarespace.com` |
| `mail` | `A` | the mail host's address |
| `@` | `MX` | `10 mail.bamr87.com` |

Creating the zone has no effect on the live domain: nobody asks Azure's servers until step 6. Azure assigns the zone four name servers, read with `az network dns zone show --resource-group <group> --name bamr87.com --query nameServers`.

### 4. Compare before switching

Ask one of Azure's servers directly and compare with what the world gets now. Every pair must match.

```bash
for q in "bamr87.com A" "bamr87.com MX" "www.bamr87.com CNAME" "mail.bamr87.com A"; do
  echo "$q: live=$(dig +short $q | tr '\n' ' ') azure=$(dig +short $q @<an Azure name server> | tr '\n' ' ')"
done
```

### 5. DNSSEC off

Squarespace: Domains, `bamr87.com`, DNS, DNSSEC, switch off, Confirm. The domain keeps working, unsigned.

`dig +short DS bamr87.com @a.gtld-servers.net` must print nothing. Note the time, and **wait 24 hours** from the moment it first prints nothing: that is how long a resolver may keep the old record.

### 6. The name servers

Squarespace: Domains, `bamr87.com`, DNS, Domain Nameservers, Use Custom Nameservers. Enter all four of Azure's names (Azure asks for all four) and save.

`dig +short NS bamr87.com @a.gtld-servers.net` must print the four Azure names. Resolvers move over as their copies expire, within 48 hours. During that time either provider may be asked, which is why both hold the same records.

### 7. Sign again

No sooner than 48 hours after step 6. Signing is switched on at Azure with `az network dns dnssec-config create --resource-group <group> --zone-name bamr87.com`. Azure then shows the zone's DS record (`az network dns zone show ... --query 'signingKeys[].delegationSignerInfo'`): a key tag, algorithm 13, digest type 2, a digest.

Squarespace: Domains, `bamr87.com`, DNS, DNSSEC, Add record, with those four values. `dig +dnssec A bamr87.com @8.8.8.8` then carries the `ad` flag, which is the resolver saying the answer was checked.

### 8. Record it

This page's "today" table is rewritten to say Azure, and the plan's steps are removed. From then on a DNS change is a pull request to the zone's file, a plan, and Amr's apply.

## Going back

- **Before step 5**, nothing has changed. Delete the zone in Azure, or leave it.
- **Between steps 5 and 6**, switch DNSSEC back on at Squarespace.
- **After step 6**, Squarespace: Domain Nameservers, reset to Squarespace's name servers. Its panel's records apply again. Allow 48 hours.
- **After step 7**, delete the DS record at Squarespace first, wait 24 hours, then reset the name servers. The same rule as the way in: the signature goes before the servers change.

## What it costs

Azure DNS list prices on 2026-12-10: $0.50 a month for the zone and $0.40 for each million lookups. For this domain that is about fifty cents a month. Squarespace's registration fee does not change.

## What is not known

- **Whether Squarespace's servers keep answering after step 6.** It says only that its DNS settings "won't apply to the domain". If they stop at once, some lookups fail until copies of the old name servers expire, at most 48 hours. For a placeholder page and a test mailbox that is acceptable. Do not run step 6 the day before something depends on the domain.
- **Whether Squarespace's DS form takes algorithm 13.** Its help page does not list what it accepts. It is the algorithm Squarespace's own providers use, so it should. If the form refuses, the domain stays unsigned, which is weaker than today, and the choice is then between that and going back.
- **What the site records do once the domain is "disconnected"** (step 1).

## Who does what

- **Squarespace's panel is Amr's.** No agent has a login there, and none should.
- **Azure changes are Amr's to apply.** An agent writes the zone, runs the plan and shows it.
- **The checks are an agent's.** Before steps 5, 6 and 7 an agent runs the `dig` lines above and says whether the next step is safe, and whether its wait has passed.

## After the move

Worth adding once the zone is a file, and not part of the move: the mail host only receives, so nothing legitimate ever sends as `@bamr87.com`. A `TXT` record `v=spf1 -all` at the domain and `v=DMARC1; p=reject` at `_dmarc` tell every mail server to refuse mail that claims to. If the Harness Console is to send mail from the domain (a sign-in link, a notice), these records are decided with it instead: as written they would refuse its mail too.
