"""Put one copy of the database back and prove it (U0.11 design §6, AC9-AC11).

    uv run --no-dev python -m scripts.restore staging <copy> --counts <counts>
    uv run --no-dev python -m scripts.restore production <copy> --counts <counts> \
        --production
    uv run --no-dev python -m scripts.restore staging <copy> --counts-from-source \
        --expect-loss

`<copy>` is a `.dump`, a `.dump.age` from the bucket (it asks where the
private key is), or a bare name found in the environment's backups folder.
The one path for a deploy rollback, the drill and a host move: checks the
copy reads, stops the app, replaces the whole database, checks migrations
and protections, starts the app, then compares every table's rows with the
counts and runs `check_projections`. The app is left stopped unless the
check passes.
"""

from collections.abc import Mapping, Sequence

from scripts.server import Tools

CONFIRM_WORD = "production"  # typed to replace the production database


def main(
    argv: Sequence[str] | None = None,
    tools: Tools | None = None,
    os_environ: Mapping[str, str] | None = None,
) -> int:
    """One restore; 0 when the check passes (or, with --expect-loss, when
    only row counts differ), 1 otherwise."""
    raise NotImplementedError("U0.11 G3")


if __name__ == "__main__":
    raise SystemExit(main())
