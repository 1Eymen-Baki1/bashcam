"""Run a script under the recording hook and collect the raw trace."""

from __future__ import annotations

import os
import re
import secrets
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

HOOK = Path(__file__).with_name("hook.sh")
MIN_BASH = (5, 0)
RS = b"\x1e"


class BashcamError(Exception):
    """A problem the user can fix. Shown without a traceback."""


@dataclass
class Recording:
    script: str
    args: list[str]
    source: str
    cwd: str
    started: float
    duration: float
    returncode: int
    baseline: bytes
    token: str
    traces: dict[str, bytes]
    # (stream, trace id, step sequence, data) in the order it was written
    output: list[tuple[str, str, int, bytes]] = field(default_factory=list)
    output_truncated: bool = False


def bash_version(path: str) -> tuple[int, int] | None:
    try:
        out = subprocess.run(
            [path, "--norc", "--noprofile", "-c", 'echo "${BASH_VERSINFO[0]} ${BASH_VERSINFO[1]}"'],
            capture_output=True,
            text=True,
            timeout=10,
            env={k: v for k, v in os.environ.items() if k != "BASH_ENV"},
        ).stdout.split()
        return int(out[0]), int(out[1])
    except (OSError, ValueError, IndexError, subprocess.SubprocessError):
        return None


def find_bash(explicit: str | None = None) -> str:
    """Return a Bash that is new enough, preferring the one on PATH."""
    explicit = explicit or os.environ.get("BASHCAM_BASH")
    if explicit:
        candidates = [explicit]
    else:
        found = [shutil.which("bash"), "/opt/homebrew/bin/bash", "/usr/local/bin/bash", "/bin/bash"]
        candidates = [c for c in dict.fromkeys(found) if c]
    seen = []
    for candidate in candidates:
        version = bash_version(candidate)
        if version and version >= MIN_BASH:
            return candidate
        if version:
            seen.append(f"{candidate} is {version[0]}.{version[1]}")
    detail = f" ({'; '.join(seen)})" if seen else ""
    raise BashcamError(f"bashcam needs Bash 5.0 or newer{detail}. On macOS: brew install bash. You can also point to one with --bash PATH.")


def shebang_flags(source: str) -> list[str]:
    """Return the Bash options in the shebang line, e.g. '#!/bin/bash -eu' -> ['-eu'].

    Running 'bash script' ignores the shebang, so these have to be passed again.
    """
    first = source.split("\n", 1)[0]
    if not first.startswith("#!"):
        return []
    words = first[2:].split()
    names = [os.path.basename(w) for w in words]
    for shell in ("bash", "sh"):
        if shell in names:
            return [w for w in words[names.index(shell) + 1 :] if w.startswith(("-", "+"))]
    if names and names[0] not in ("env",):
        raise BashcamError(f"this looks like a {names[0]} script, and bashcam records Bash only.")
    others = [n for n in names[1:] if not n.startswith("-")]
    if others:
        raise BashcamError(f"this looks like a {others[0]} script, and bashcam records Bash only.")
    return []


class _Reader(threading.Thread):
    """Copy one stream to the terminal and cut it into per-step pieces.

    The hook writes a marker into the same pipe before each command, so output is
    matched to commands by position and not by guessing from timestamps.
    """

    def __init__(self, name, pipe, sink, token, rec, lock, limit):
        super().__init__(daemon=True)
        self.stream_name, self.pipe, self.sink = name, pipe, sink
        self.rec, self.lock, self.limit = rec, lock, limit
        tok = re.escape(token.encode())
        self.marker = re.compile(RS + tok + rb":([^:\x1e]+):(\d+)" + RS)
        self.head = RS + token.encode() + b":"
        self.where = ("", 0)
        self.size = 0

    def run(self):
        buf = b""
        fd = self.pipe.fileno()
        while True:
            try:
                chunk = os.read(fd, 65536)
            except OSError:
                break
            if not chunk:
                break
            buf = self._drain(buf + chunk)
        self._emit(buf)

    def _drain(self, buf):
        pos = 0
        for match in self.marker.finditer(buf):
            self._emit(buf[pos : match.start()])
            self.where = (match.group(1).decode(), int(match.group(2)))
            pos = match.end()
        rest = buf[pos:]
        # Hold back only what could be the beginning of a marker, so that prompts
        # without a trailing newline still show up immediately.
        cut = rest.rfind(RS)
        while cut != -1:
            tail = rest[cut:]
            if self.head.startswith(tail) or (tail.startswith(self.head) and len(tail) < 200):
                self._emit(rest[:cut])
                return tail
            break
        self._emit(rest)
        return b""

    def _emit(self, data):
        if not data:
            return
        if self.sink is not None:
            try:
                self.sink.write(data)
                self.sink.flush()
            except (OSError, ValueError):
                self.sink = None
        with self.lock:
            room = self.limit - self.size
            if room < len(data):
                self.rec.output_truncated = True
                data = data[: max(room, 0)]
            if data:
                self.size += len(data)
                self.rec.output.append((self.stream_name, *self.where, data))


def record(
    script: str,
    args: list[str],
    *,
    bash: str | None = None,
    max_steps: int = 10000,
    max_output: int = 2_000_000,
    quiet: bool = False,
) -> Recording:
    path = Path(script)
    if path.is_dir():
        raise BashcamError(f"{script} is a directory, not a script.")
    try:
        source = path.read_bytes().decode("utf-8", "replace")
    except OSError as exc:
        raise BashcamError(f"cannot read {script}: {exc.strerror}") from exc
    flags = shebang_flags(source)
    bash_path = find_bash(bash)

    token = secrets.token_hex(8)
    # mkdtemp is 0700: raw traces can hold secrets and are deleted below.
    tmp = tempfile.mkdtemp(prefix="bashcam-")
    env = dict(os.environ)
    env.update(BASHCAM_DIR=tmp, BASHCAM_TOKEN=token, BASHCAM_MAX_STEPS=str(max_steps))
    if env.get("BASH_ENV"):
        env["BASHCAM_ORIG_BASH_ENV"] = env["BASH_ENV"]
    env["BASH_ENV"] = str(HOOK)

    rec = Recording(
        script=script, args=list(args), source=source, cwd=os.getcwd(), started=time.time(),
        duration=0.0, returncode=0, baseline=b"", token=token, traces={},
    )  # fmt: skip
    # "bash foo" would look foo up on PATH if it is missing here; it is not, we just read it.
    target = script if os.sep in script else os.path.join(".", script)
    old_sigint = None
    try:
        begin = time.monotonic()
        proc = subprocess.Popen(
            [bash_path, *flags, "--", target, *args],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=env,
        )
        # Ctrl-C reaches the script through the terminal. We stay alive to write the report.
        if threading.current_thread() is threading.main_thread():
            old_sigint = signal.signal(signal.SIGINT, signal.SIG_IGN)
        lock = threading.Lock()
        readers = [
            _Reader("out", proc.stdout, None if quiet else sys.stdout.buffer, token, rec, lock, max_output),
            _Reader("err", proc.stderr, None if quiet else sys.stderr.buffer, token, rec, lock, max_output),
        ]
        for reader in readers:
            reader.start()
        rec.returncode = proc.wait()
        rec.duration = time.monotonic() - begin
        # A daemon started by the script may keep the pipes open for ever.
        deadline = time.monotonic() + 1
        for reader in readers:
            reader.join(timeout=max(0, deadline - time.monotonic()))
        with lock:
            rec.output = list(rec.output)
        for file in Path(tmp).iterdir():
            if file.name == "baseline":
                rec.baseline = file.read_bytes()
            elif file.suffix == ".trace":
                rec.traces[file.stem] = file.read_bytes()
    finally:
        if old_sigint is not None:
            signal.signal(signal.SIGINT, old_sigint)
        shutil.rmtree(tmp, ignore_errors=True)
    if "main" not in rec.traces:
        raise BashcamError("Bash never loaded the recorder. Is this a restricted or privileged shell?")
    return rec
