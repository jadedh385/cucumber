"""Copy the database off the Mac, encrypted (U0.11 design §3-§5, AC1-AC8).

    uv run --no-dev python -m scripts.backup production

Run at 02:00 by the `launchd` agent in deploy/. Dumps, proves the copy reads,
counts its rows in a scratch restore, encrypts the copy and its counts with
the Owner's public key, uploads both to the bucket, keeps the plain copy as
the last nightly one, and pings the heartbeat. A failed step stops the run
and is sent to Discord; the heartbeat is pinged only after a good upload.
"""

from collections.abc import Mapping, Sequence
from pathlib import Path

from scripts.server import Place, Tools

# The values in secrets.env the backup reads (design §3, §5).
BACKUP_SECRETS = (
    "BACKUP_AGE_PUBLIC_KEY",
    "BACKUP_R2_URL",  # https://<account>.r2.cloudflarestorage.com/<bucket>
    "BACKUP_R2_ACCESS_KEY_ID",
    "BACKUP_R2_SECRET_ACCESS_KEY",
    "BACKUP_DISCORD_WEBHOOK",
    "BACKUP_HEARTBEAT_URL",
)
LOCK_NAME = "backup.lock"  # in ~/cucumber, beside deploy.lock


def upload_copy(
    place: Place, tools: Tools, shell: Mapping[str, str], copy: Path
) -> bool:
    """Steps 4-6 and 8 for a copy the deploy already proved reads (design §4.2).

    False after a failure, which is said and sent to Discord; the deploy
    carries on, since the release is done and the local copy exists.
    """
    raise NotImplementedError("U0.11 G3")


def main(
    argv: Sequence[str] | None = None,
    tools: Tools | None = None,
    os_environ: Mapping[str, str] | None = None,
) -> int:
    """One backup run; 0 when the copy is in the bucket or another run holds
    the lock, 1 after a failed step."""
    raise NotImplementedError("U0.11 G3")


if __name__ == "__main__":
    raise SystemExit(main())
