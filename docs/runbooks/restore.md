# Runbook · Restoring a backup

**For:** the Owner at the keyboard (with Claude reading along), or a person
without Claude. **Why:** [U0.11](../roadmap/units/u0.11-design.md) (AC9–AC13).
One command, `scripts.restore`, is the only way a copy goes back: a deploy
rollback, a move to another host and the yearly drill all use it. It replaces
the **whole** database, so read the part you need before typing.

Commands run on the Mac or server you are restoring onto, in an `ssh -t`
session, from `~/cucumber/tools` (a clone on `main`, like the deploy). Every step says what to expect.

## What you need before anything

| You need | Where it is |
|---|---|
| The **age private key** (`AGE-SECRET-KEY-…`) | the password manager (entry "Cucumber backup key") **and** the printed copy in the Owner's safe. Without it the copies cannot be opened ([If the key is lost](#if-the-key-is-lost)) |
| The Cloudflare R2 login | the password manager; the bucket is `cucumber-backups` |
| `secrets.env` for the host | the values are kept in Bitwarden (U0.11 does not store them): `POSTGRES_PASSWORD`, `DB_OWNER_PASSWORD`, `DB_APP_PASSWORD`, `DJANGO_SECRET_KEY` and the tunnel token. Make a new file from `deploy/secrets.env.example` with `make_secrets` |
| The repo, Docker and `age` | `brew install age` on a Mac; `age --version` prints a version |

## Find the copy

In the R2 dashboard open `cucumber-backups`, then `daily/` (30 days) or
`monthly/` (12 months). Names look like

```
daily/cucumber-production-2026-11-05-0200-nightly-2026.11.1.dump.age
daily/cucumber-production-2026-11-05-0200-nightly-2026.11.1.counts.json.age
```

The date and time are Bangkok time and the last part is the app version the
copy was taken under. Take **last night's** pair (the `.dump.age` and the
`.counts.json.age` with the same name). If the check below fails on it, take the
one before. A `before` name is a copy a deploy took.

Download both files to `~/Downloads` on the host you restore onto.

## Restore onto staging (the drill)

Time each part and write the times in the unit's verify note (AC13).

```bash
ssh -t cucumber-staging
cd ~/cucumber/tools
# 1. Deploy the version in the copy's name, so the database fits it
uv run --no-dev python -m scripts.deploy staging 2026.11.1
# 2. Restore; it asks where the private key file is (put it in a temp file
#    from the password manager, and delete the file afterwards)
uv run --no-dev python -m scripts.restore staging \
  ~/Downloads/cucumber-production-2026-11-05-0200-nightly-2026.11.1.dump.age \
  --counts ~/Downloads/cucumber-production-2026-11-05-0200-nightly-2026.11.1.counts.json.age
```

It stops the app, first saves the database as it is now in `backups/`
(`…-prerestore-….dump`, so a wrong copy can be undone), replaces the database,
checks migrations and protections, starts the app and compares every table.
It refuses to run while a backup is running; wait a few minutes. If a restore
failed after the database was dropped, the next try can't save it (it is
gone): run the same command again with `--without-saving`. A good restore ends with one line:

```
Restore checked: 41 tables, 0 differences, 10,030 batches
```

Anything else is a failure: it names the table (`public.events: copy 214876,
restored 214870`) and leaves the app **stopped**. Do not start it by hand;
restore the previous night's pair instead. The command also prints the time of
the newest entry in the copy.

Then run the smoke test of [release.md §6](release.md#6-smoke-test-claude) and
write the times in the verify note.

## Restore onto the fallback cloud server

For when the Mac is gone (ADR-0001 "How to move"). The same restore, after a
new host exists:

1. Install Docker, `age` and `uv`; clone the repo; make `secrets.env` from the
   template with the Bitwarden values.
2. Deploy the version in the copy's name to the new host (`scripts.deploy`).
3. Restore exactly as above, with `production` and `--production` (it asks you
   to type `production`).
4. Move the name and the tunnel to the new host with [dns-move.md](dns-move.md).
5. Smoke test, then [After a restore](#after-a-restore).

Written and rehearsed on staging; the cloud host itself is not built yet.

## Roll back a deploy

A failed deploy prints the exact command. It uses the copy the deploy took
(`backups/<date>-before-<version>.dump`) and counts the live database first,
so the check lists what the rollback undoes instead of failing on it:

```bash
cd ~/cucumber/tools
uv run --no-dev python -m scripts.restore production 2026-11-03-2140-before-2026.11.1.dump \
  --counts-from-source --expect-loss --production
```

It asks you to type `production`. The lines it prints (`public.events: copy 8,
restored 7`) are the rows saved since the copy; those entries must be keyed
again. A whole table missing from the restore still fails. If it says
`Deploy <version> first`, deploy that version, then run the command again.

## After a restore

1. Open the unit's re-entry list: everything keyed **after** the time the
   command printed ("The copy holds entries up to …") must be keyed again.
2. Tell the staff what happened and from what time to key again.
3. Check the audit trail page: the entries up to the copy are there (the audit
   trail is inside the backup).
4. Production only: confirm `/health/` says ok and one login works.

## Files

The database is all there is to back up today. When Phase 3 adds photos and
documents they join the same upload and the same check (a `media/` listing
with hashes in the counts file).

## If the key is lost

The copies in the bucket are unreadable without the private key, by design:
nobody, including Cloudflare, can open them. If both copies of the key (the
password manager and the paper) are lost, **every copy made so far is lost**.
Make a new key pair with `age-keygen`, put the new public key in `secrets.env`
(`BACKUP_AGE_PUBLIC_KEY`), store the private key in both places at once, and
take a backup that night. The Owner owns the two copies of the key.
