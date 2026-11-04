"""A pretend server for the deploy and flag command tests (U0.4a design §10).

It records every command and answers like git, docker and the app would,
using a real folder under pytest's `tmp_path` for `~/cucumber`. Commands are
recognised by their distinctive words, so the tests check what the commands
do, not every option they pass.
"""

import json
import os
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path

from scripts.backup_steps import AGE_HEADER, SCRATCH_DB
from scripts.server import Tools

SHA = "a" * 40
OTHER_SHA = "b" * 40
PREVIOUS = "2026.09.3"
NEW = "2026.10.1"
APP_PORT = "8001"
PUBLIC_HOST = "cucumber-staging.example.com"
SECRET_VALUE = "sentinel-secret-key-never-shown-1234567890-abcdefghij"  # noqa: S105 (pretend)
OWNER_PASSWORD = "sentinel-owner-password-never-shown"  # noqa: S105 (pretend)
STRAY_SHELL_PASSWORD = "stray-shell-password"  # noqa: S105 (pretend)
START = datetime(2026, 10, 13, 7, 5, tzinfo=UTC)  # 14:05 in Bangkok
NO_CHANGES = json.dumps({"pending": [], "unknown": []})
APP_LOG = [f"app log line {number}" for number in range(1, 41)]
# Seconds a command takes on the pretend clock; the build is the slow one.
COMMAND_SECONDS = {"build": 120.0}
LISTING = (
    "; Archive created at 2026-10-13 14:05:00\n; dbname: cucumber\n"
    "3456; 0 16390 TABLE DATA public batches cucumber_owner\n"
)
# The backup's values in secrets.env (U0.11 design §3, §5).
AGE_PUBLIC_KEY = "age1pretendpublickeyqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqq"
R2_URL = "https://pretend-account.r2.example/cucumber-backups"
R2_KEY_ID = "pretend-r2-key-id"
R2_SECRET = "sentinel-r2-secret-never-shown"  # noqa: S105 (pretend)
DISCORD_WEBHOOK = "https://discord.example/api/webhooks/pretend-never-shown"
HEARTBEAT_URL = "https://heartbeat.example/pretend-never-shown"
TABLE_COUNTS = {"public.batches": 3, "public.events": 7, "public.plants": 2}
LAST_EVENT = {"id": 7, "recorded_at": "2026-11-04T18:44:02+07:00"}
# A counts file as the bucket holds it, once decrypted (design §3.4).
COUNTS_DOCUMENT = {
    "taken": "2026-11-05T02:00:07+07:00",
    "version": NEW,
    "migrations": 41,
    "tables": TABLE_COUNTS,
    "last_event": LAST_EVENT,
}


def rollback_line(environment: str, copy: str) -> str:
    """What a failed deploy says to put its copy back (U0.11 design §7)."""
    production = " --production" if environment == "production" else ""
    return (
        "Restore the copy saved in step 4: uv run --no-dev python -m scripts.restore "
        f"{environment} {copy} --counts-from-source --expect-loss{production}. "
        "See docs/runbooks/restore.md#roll-back-a-deploy"
    )


@dataclass
class Call:
    kind: str
    command: list[str]
    env: dict[str, str] | None = None
    stdin: Path | None = None
    stdout: Path | None = None


@dataclass
class Upload:
    url: str
    name: str
    data: bytes  # read when uploaded: the command deletes the file afterwards


def kind_of(command: Sequence[str]) -> str:
    """Which step a command belongs to, from its distinctive words."""
    words = set(command)
    is_age = command[:1] == ["age"]
    rules = [
        # U0.11: backup and restore, before the deploy's copy rules below.
        ("scratch-drop", "dropdb" in words and SCRATCH_DB in words),
        ("scratch-create", "createdb" in words),
        ("scratch-restore", "pg_restore" in words and SCRATCH_DB in words),
        ("drop", "dropdb" in words),
        ("restore", "pg_restore" in words and "--create" in words),
        ("counts", "cucumber_table_counts" in words or "psql" in words),
        ("projections", "check_projections" in words),
        ("decrypt", is_age and "-d" in words),
        ("encrypt", is_age),
        ("heartbeat", HEARTBEAT_URL in words),
        ("alert", DISCORD_WEBHOOK in words),
        ("upload", "--upload-file" in words),
        ("stop", "stop" in words),
        # The deploy.
        ("tag-check", "ls-remote" in words),
        ("stray-check", "status" in words and "--porcelain" in words),
        ("fetch", "fetch" in words),
        ("checkout", "checkout" in words),
        ("rev-parse", "rev-parse" in words),
        ("pending", "pending_migrations" in words),
        ("guards", "cucumber_check_guards" in words),
        ("flag", "cucumber_flag" in words),
        ("backup", "pg_dump" in words),
        ("backup-check", "pg_restore" in words),
        ("prune", "prune" in words),
        ("image-list", "images" in words or {"image", "ls"} <= words),
        ("image-remove", "rmi" in words or {"image", "rm"} <= words),
        ("build", command[:1] == ["docker"] and "build" in words),
        ("migrate", "migrate" in words and "run" in words),
        ("up", "up" in words),
        ("logs", "logs" in words),
    ]
    return next((kind for kind, matches in rules if matches), "other")


@dataclass
class FakeServer:
    """Answers commands; tests change the fields to make a step go wrong."""

    tags_on_github: set[str] = field(default_factory=lambda: {PREVIOUS, NEW})
    head_sha: str = SHA
    tag_sha: str = SHA
    stray_files: str = ""
    pending_outputs: list[str] = field(default_factory=lambda: [NO_CHANGES])
    # Each guard check in turn: None passes, a text fails with it (the last repeats).
    guard_results: list[str | None] = field(default_factory=lambda: [None])
    failing: set[str] = field(default_factory=set)
    broken_versions: set[str] = field(default_factory=set)
    image_tags: list[str] = field(default_factory=list)
    flag_output: str = ""
    answers: list[str] = field(default_factory=list)
    calls: list[Call] = field(default_factory=list)
    said: list[str] = field(default_factory=list)
    asked: list[str] = field(default_factory=list)
    clock: datetime = START
    slept: float = 0.0
    running_version: str | None = PREVIOUS
    # U0.11: what `pg_restore --list` prints; each table count in turn (the
    # last repeats); what reached the bucket; whether the app is up.
    listing: str = LISTING
    table_counts: list[str] = field(default_factory=lambda: [json.dumps(TABLE_COUNTS)])
    uploads: list[Upload] = field(default_factory=list)
    encrypted: dict[str, bytes] = field(default_factory=dict)  # name -> plain bytes
    app_running: bool = True

    def tools(self) -> Tools:
        return Tools(
            run=self.run,
            get=self.get,
            ask=self.ask,
            say=self.said.append,
            now=lambda: self.clock,
            sleep=self.sleep,
        )

    # ----------------------------------------------------------- the tools
    def run(
        self,
        command: Sequence[str],
        env: Mapping[str, str] | None = None,
        *,
        stdin: Path | None = None,
        stdout: Path | None = None,
    ) -> str:
        kind = kind_of(command)
        recorded_env = dict(env) if env is not None else None
        self.calls.append(Call(kind, list(command), recorded_env, stdin, stdout))
        self.clock += timedelta(seconds=COMMAND_SECONDS.get(kind, 1.0))
        if kind in self.failing:
            raise RuntimeError(f"`{' '.join(command)}` failed: pretend {kind} error")
        if kind == "guards":
            return self._guards(command)
        return self._answer(kind, list(command), env or {}, stdout)

    def _guards(self, command: Sequence[str]) -> str:
        """`guard_results` holds the failing lines; like the real command, they
        reach the deploy only inside the error on stderr, never on stdout."""
        result = self.guard_results[0]
        if len(self.guard_results) > 1:
            self.guard_results.pop(0)
        if result is not None:
            stderr = (
                f"CommandError: 1 of the database's protections are not on:\n{result}"
            )
            raise RuntimeError(f"`{' '.join(command)}` failed: {stderr}")
        return "All 120 protections on.\n"

    def get(self, url: str, headers: Mapping[str, str]) -> tuple[int, str]:
        self.calls.append(Call("health", [url], dict(headers)))
        if self.running_version in self.broken_versions:
            return 503, "database unavailable"
        return 200, "ok"

    def ask(self, question: str) -> str:
        self.asked.append(question)
        return self.answers.pop(0) if self.answers else "no"

    def sleep(self, seconds: float) -> None:
        self.slept += seconds
        self.clock += timedelta(seconds=seconds)

    # ------------------------------------------------------------- answers
    def _answer(
        self, kind: str, command: list[str], env: Mapping[str, str], out: Path | None
    ) -> str:
        if kind == "tag-check":
            tag = command[-1].removeprefix("refs/tags/")
            return f"{SHA}\trefs/tags/{tag}\n" if tag in self.tags_on_github else ""
        if kind == "stray-check":
            return self.stray_files
        if kind == "rev-parse":
            asks_head = any(part.startswith("HEAD") for part in command)
            return f"{self.head_sha if asks_head else self.tag_sha}\n"
        if kind == "pending":
            output = self.pending_outputs[0]
            if len(self.pending_outputs) > 1:
                self.pending_outputs.pop(0)
            return output + "\n"
        if kind == "backup" and out is not None:
            out.write_bytes(b"PGDMP pretend database copy")
        if kind == "backup-check":
            return self.listing
        if kind == "image-list":
            return "".join(f"{tag}\n" for tag in self.image_tags)
        if kind == "up":
            self.running_version = env.get("CUCUMBER_VERSION")
            self.app_running = True
        if kind == "stop":
            self.app_running = False
        if kind in {"encrypt", "decrypt", "upload", "counts"}:
            return self._backup_answer(kind, command)
        if kind == "logs":
            return "".join(f"{line}\n" for line in APP_LOG[-tail(command) :])
        if kind == "flag":
            return self.flag_output
        return ""

    def _backup_answer(self, kind: str, command: list[str]) -> str:
        if kind == "encrypt":
            source = Path(command[-1])
            self.encrypted[source.name] = source.read_bytes()
            option(command, "-o").write_bytes(AGE_HEADER + b"pretend ciphertext")
        if kind == "decrypt":
            out = option(command, "-o")
            is_counts = ".counts.json" in Path(command[-1]).name
            plain = json.dumps(COUNTS_DOCUMENT).encode() if is_counts else b"PGDMP copy"
            out.write_bytes(plain)
        if kind == "upload":
            sent = option(command, "--upload-file")
            url = next(word for word in command if word.startswith(R2_URL))
            self.uploads.append(Upload(url, sent.name, sent.read_bytes()))
        if kind == "counts":
            output = self.table_counts[0]
            if len(self.table_counts) > 1:
                self.table_counts.pop(0)
            return output + "\n"
        return ""

    # ------------------------------------------------------------- reading
    def kinds(self) -> list[str]:
        return [call.kind for call in self.calls]

    def first(self, kind: str) -> Call:
        return next(call for call in self.calls if call.kind == kind)

    def all(self, kind: str) -> list[Call]:
        return [call for call in self.calls if call.kind == kind]

    def index(self, kind: str) -> int:
        return self.kinds().index(kind)

    def output(self) -> str:
        return "\n".join(self.said)


def option(command: Sequence[str], name: str) -> Path:
    """The path given after an option, e.g. `-o` or `--upload-file`."""
    return Path(command[list(command).index(name) + 1])


def tail(command: Sequence[str]) -> int:
    """The number after `--tail` (or `-n`), or every line."""
    for option in ("--tail", "-n"):
        if option in command:
            return int(command[command.index(option) + 1])
    return len(APP_LOG)


def make_home(
    root: Path,
    environment: str = "staging",
    *,
    current: str | None = PREVIOUS,
    secrets_mode: int = 0o600,
    named: str | None = None,
) -> Path:
    """`~/cucumber` with one environment's folder, secrets file and clone.

    The secrets file names its own environment; `named` makes it say another.
    """
    home = root / "cucumber"
    folder = home / environment
    (folder / "src" / "deploy").mkdir(parents=True)
    (folder / "backups").mkdir()
    (folder / "logs").mkdir()
    secrets = folder / "secrets.env"
    secrets.write_text(
        "# pretend secrets for tests\n"
        f"DJANGO_ENVIRONMENT={named or environment}\n"
        f"APP_PORT={APP_PORT}\n"
        f"DJANGO_ALLOWED_HOSTS={PUBLIC_HOST},localhost\n"
        f"DJANGO_SECRET_KEY={SECRET_VALUE}\n"
        f"DB_OWNER_PASSWORD={OWNER_PASSWORD}\n"
        f"BACKUP_AGE_PUBLIC_KEY={AGE_PUBLIC_KEY}\n"
        f"BACKUP_R2_URL={R2_URL}\n"
        f"BACKUP_R2_ACCESS_KEY_ID={R2_KEY_ID}\n"
        f"BACKUP_R2_SECRET_ACCESS_KEY={R2_SECRET}\n"
        f"BACKUP_DISCORD_WEBHOOK={DISCORD_WEBHOOK}\n"
        f"BACKUP_HEARTBEAT_URL={HEARTBEAT_URL}\n"
    )
    os.chmod(secrets, secrets_mode)
    if current is not None:
        (folder / "current").write_text(f"{current}\n")
    return home


SSH_USER = "sawat"
SSH_CONNECTION = "203.0.113.5 52211 10.0.0.2 22"


def shell_environment(home: Path) -> dict[str, str]:
    """The Owner's shell: what the commands may pass on, plus strays they mustn't."""
    return {
        "PATH": "/usr/local/bin:/usr/bin:/bin",
        "HOME": str(home.parent),
        "CUCUMBER_HOME": str(home),
        "DOCKER_HOST": "unix:///pretend/docker.sock",
        "USER": SSH_USER,
        "SSH_CONNECTION": SSH_CONNECTION,
        "DB_PASSWORD": STRAY_SHELL_PASSWORD,
        "DJANGO_SECRET_KEY": "stray-shell-secret-key",
    }
