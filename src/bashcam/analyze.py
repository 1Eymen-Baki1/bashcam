"""Turn a raw recording into the model that the viewer and the summary use."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field

from bashcam import __version__
from bashcam.declare import parse
from bashcam.recorder import Recording

# Bash's own bookkeeping. It changes on every command and would drown the real variables.
HIDDEN = set(
    "_ BASH BASHOPTS BASHPID BASH_ALIASES BASH_ARGC BASH_ARGV BASH_ARGV0 BASH_CMDS BASH_COMMAND "
    "BASH_LINENO BASH_LOADABLES_PATH BASH_MONOSECONDS BASH_SOURCE BASH_SUBSHELL BASH_TRAPSIG "
    "BASH_VERSINFO BASH_VERSION BASH_EXECUTION_STRING COLUMNS COMP_WORDBREAKS DIRSTACK EPOCHREALTIME "
    "EPOCHSECONDS EUID FUNCNAME GROUPS HISTCMD LINENO LINES PIPESTATUS PPID RANDOM SECONDS SHELLOPTS "
    "SHLVL SRANDOM UID BASH_ENV".split()
)
MAX_VALUE = 2000
SECRET_NAME = re.compile(r"pass(wd|word|phrase)?(_|$)|secret|token|api_?key|private_?key|access_?key|credential|auth(_|$)", re.I)
MASK = "••••••"

# A non-zero status from these is an answer, not a failure.
QUESTIONS = re.compile(r"^\s*(\[\[|\[\s|\(\(|test\s|let\s|read\b|return\b|exit\b|mapfile\b|readarray\b|false$|true$|for\s|case\s)")
CONDITION_LINE = re.compile(r"^\s*(\}?\s*)(if|elif|while|until|!)\b|\|\||&&|;\s*(if|while|until)\s|(\s|^)!\s")
# Commands where an empty argument is noise and not a hazard.
EMPTY_OK = re.compile(
    r"^\s*(\[\[|\[\s|\(\(|test\s|echo\b|printf\b|read\b|return\b|exit\b|local\b|declare\b|typeset\b|"
    r"readonly\b|export\b|let\b|case\s|for\s|unset\b|shift\b|set\b|:)"
)
OPEN_ENDED = re.compile(r"(\\|\|\|?|&&)\s*$")
JOINS_PREVIOUS = re.compile(r"\s*(\|\|?|&&)")
HEADER = re.compile(r"(for|case|select)\s")
DESTRUCTIVE = re.compile(r"^\s*(sudo\s+)?(rm|rmdir|mv|chmod|chown|rsync|dd|truncate|shred)\s")
VAR_REF = re.compile(r"\$(?:([A-Za-z_]\w*)|\{([A-Za-z_]\w*)(\[[^\]]*\])?([^}]*)\})")


@dataclass(eq=False)
class Step:
    trace: str
    seq: int
    begin: float  # when the previous command had finished
    ready: float  # when this command was about to start
    depth: int
    func: str
    file: str
    line: int
    cmd: str
    args: list[str]
    before_status: int
    before_pipe: list[int]
    vars: dict  # only what differs from the baseline
    status: int | None = None
    pipe: list[int] | None = None
    ms: float | None = None
    children: list[str] = field(default_factory=list)
    covered: bool = False  # its failure is already reported by a pipeline or by x=$(...)
    handler: bool = False  # ran inside a trap handler


def _clock(raw: str) -> float:
    # EPOCHREALTIME uses the locale's decimal separator ("1700000000,123456" in Turkish).
    return float(raw.replace(",", "."))


def _changes(variables: dict, baseline: dict) -> dict:
    """Keep what differs from the state before the script began. None means unset."""
    changed = {
        k: v for k, v in variables.items() if k not in HIDDEN and not k.startswith("__bc_") and (k not in baseline or baseline[k] != v)
    }
    if len(variables) < len(baseline) + len(changed):
        changed.update((k, None) for k in baseline if k not in variables and k not in HIDDEN)
    return changed


def parse_trace(name: str, data: bytes, token: str, baseline: dict) -> tuple[tuple[str, int] | None, list[Step], bool]:
    chunks = data.split(b"\x1e" + token.encode() + b"\x1f")
    parent = None
    if chunks[0].strip():
        pid, _, seq = chunks[0].strip().decode().partition(":")
        parent = (pid, int(seq))
    steps: list[Step] = []
    truncated = False
    previous_depth, previous_cmd = 0, None
    for chunk in chunks[1:]:
        if chunk.startswith(b"TRUNCATED"):
            truncated = True
            continue
        head, sep, rest = chunk.partition(b"\x1f\x1d")
        dump, sep2, ready = rest.rpartition(b"\x1d")
        if not sep or not sep2:
            continue  # the script was killed halfway through a record
        f = [part.decode("utf-8", "replace") for part in head.split(b"\x1f")]
        npipe = int(f[9])
        depth = int(f[2])
        cmd = f[7]
        if depth == previous_depth + 1 and cmd == previous_cmd:
            previous_depth = depth
            continue  # Bash fires the trap a second time on function entry
        previous_depth, previous_cmd = depth, cmd
        steps.append(
            Step(
                trace=name, seq=int(f[0]), begin=_clock(f[1]), ready=_clock(ready.decode()),
                depth=depth - 2, func="" if f[3] == "main" else f[3], file=f[4],
                before_status=int(f[5]), line=int(f[6]), cmd=cmd,
                before_pipe=[int(x) for x in f[10 : 10 + npipe]], args=f[10 + npipe :],
                vars=_changes(parse(dump), baseline),
            )
        )  # fmt: skip
    return parent, steps, truncated


def _has_substitution(cmd: str) -> bool:
    return any(mark in cmd for mark in ("$(", "`", "<(", ">("))


class Sources:
    """The text of every file that appears in the trace, so the viewer works offline."""

    def __init__(self, rec: Recording):
        self.rec = rec
        self.files: list[dict] = [{"path": rec.script, "text": rec.source}]
        self.index = {rec.script: 0, os.path.join(".", rec.script): 0}

    def id(self, path: str, cwd: str | None) -> int:
        if path in self.index:
            return self.index[path]
        text = None
        for base in (cwd or self.rec.cwd, self.rec.cwd):
            try:
                with open(os.path.join(base, path), encoding="utf-8", errors="replace") as handle:
                    text = handle.read()
                break
            except (OSError, ValueError):
                continue
        self.files.append({"path": path, "text": text})
        self.index[path] = len(self.files) - 1
        return self.index[path]

    def line(self, file: int, line: int) -> str:
        text = self.files[file]["text"]
        lines = text.split("\n") if text else []
        return lines[line - 1] if 0 < line <= len(lines) else ""

    def logical_line(self, file: int, line: int) -> str:
        """The line together with the lines it continues on, or continues from."""
        first = last = line
        while first > 1 and OPEN_ENDED.search(self.line(file, first - 1)):
            first -= 1
        while OPEN_ENDED.search(self.line(file, last)) or JOINS_PREVIOUS.match(self.line(file, last + 1)):
            last += 1
        return " ".join(self.line(file, n).strip().rstrip("\\") for n in range(first, last + 1))


def _joined(a: Step, b: Step, source_line, logical_line) -> bool:
    """Whether b looks like the next command of the pipeline that a belongs to."""
    if a.depth != b.depth:
        return False
    if a.line == b.line:
        return bool(re.search(r"(?<!\|)\|(?!\|)", logical_line(a)))
    first, second = source_line(a), source_line(b)
    return bool(re.search(r"(?<!\|)\|&?\s*\\?\s*$", first) or re.match(r"\s*\|(?!\|)", second))


def _separate(a: Step, b: Step, source_line, logical_line) -> bool:
    """Whether the source proves that a had finished before b started.

    Inside $(...) Bash may report the line where a long command ends, so the text of the
    line only counts as proof when the command is really on it.
    """
    # Redirections are left out because Bash prints them with its own spacing.
    start = re.split(r"\d*[<>\n]", a.cmd.strip())[0][:16].strip()
    return bool(start) and start in source_line(a) and not _joined(a, b, source_line, logical_line)


def assign_results(steps: list[Step], tails: dict[str, Step], source_line, logical_line) -> None:
    """Work out exit status and duration of each step from the state seen by a later one.

    When the evidence is ambiguous the status stays None. A missing status is fine, a
    wrong one is not.
    """
    for i, step in enumerate(steps):
        j = i + 1
        while j < len(steps) and steps[j].depth > step.depth:
            j += 1  # skip what ran inside the function that this step calls
        if j == len(steps):
            continue
        after, last = steps[j], steps[j - 1]
        status, pipe = after.before_status, after.before_pipe
        unchanged = status == step.before_status and pipe == step.before_pipe
        if unchanged and last is step and not _separate(step, after, source_line, logical_line):
            continue  # maybe a pipeline that is still being set up; its last command fills this in
        step.ms = max(0.0, (after.begin - step.ready) * 1000)

        # A subshell that did not come from $(...) is a ( group ), a pipeline member or a
        # background job. The status then belongs to that and not to the step before it.
        if last.children and not _has_substitution(last.cmd):
            if len(pipe) > 1:
                last.pipe = pipe
            elif len(last.children) == 1 and last.children[0] in tails:
                tails[last.children[0]].status = status
            continue
        if last is not step:
            step.status = status
            continue
        returned = after.depth < step.depth
        if len(pipe) > 1 and not returned:
            step.pipe = pipe
            members = steps[max(0, i - len(pipe) + 1) : i + 1]
            if (
                len(members) == len(pipe)
                and not any(m.children for m in members)
                and all(_joined(a, b, source_line, logical_line) for a, b in zip(members, members[1:]))
            ):
                for member, code in zip(members, pipe):
                    member.status = code
                    member.covered = member is not step
            continue
        if status == 0 and not returned and pipe and pipe[0] != 0:
            status = pipe[0]  # `if cmd` hides the status of cmd in $?, but not in PIPESTATUS
        if HEADER.match(step.cmd):
            continue  # `for` and `case` headers leave $? as it was
        if returned and status == 0 and CONDITION_LINE.search(source_line(step)):
            continue
        step.status = status
        only_child = step.children[0] if len(step.children) == 1 else None
        if only_child in tails and re.fullmatch(r"[A-Za-z_]\w*=\"?\$\(.*\)\"?", step.cmd, re.S):
            tails[only_child].status = status  # x=$(...) passes the status on
            tails[only_child].covered = True


def _expandable(cmd: str) -> str:
    """Drop the parts of a command where $NAME is not expanded by this command itself."""
    cmd = re.split(r"<<-?\s*['\"\\]?\w", cmd, maxsplit=1)[0]
    out, i, in_double = [], 0, False
    while i < len(cmd):
        ch = cmd[i]
        if ch == "\\":
            i += 2
            continue
        if ch == '"':
            in_double = not in_double
        elif ch == "'" and not in_double:
            end = cmd.find("'", i + 1)
            i = len(cmd) if end == -1 else end + 1
            continue
        elif cmd.startswith("$(", i):
            level, i = 1, i + 2
            while i < len(cmd) and level:
                level += {"(": 1, ")": -1}.get(cmd[i], 0)
                i += 1
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def _ends_in_handler(steps: list[Step]) -> bool:
    """Whether the last step belongs to an EXIT trap, whose status is not that of the script."""
    for i in range(len(steps) - 1, -1, -1):
        if steps[i].handler:
            return all(s.handler or s.depth > steps[i].depth for s in steps[i + 1 :])
    return False


def _is_assignment(cmd: str) -> bool:
    bare = re.sub(r"\"(?:[^\"\\]|\\.)*\"|'[^']*'", "", _expandable(cmd), flags=re.S)
    return bool(re.fullmatch(r"\s*([A-Za-z_]\w*(\[[^\]]*\])?\+?=(\([^)]*\)|\S*)\s*)+", bare))


def empty_references(cmd: str, variables: dict, baseline: dict) -> list[str]:
    if EMPTY_OK.match(cmd) or _is_assignment(cmd):
        return []
    found = []
    for match in VAR_REF.finditer(_expandable(cmd)):
        name, index, operator = match[1] or match[2], match[3], match[4] or ""
        if operator[:1] in ("-", "+", "=", "?") or operator[:2] in (":-", ":+", ":=", ":?"):
            continue  # the author has thought about the empty case
        value = variables[name] if name in variables else baseline.get(name)
        if index and index not in ("[@]", "[*]", "[0]"):
            continue
        if value in (None, "", ()) and name not in HIDDEN and name not in found:
            found.append(name)
    return found


def label_trap_handlers(steps: list[Step], source_line) -> None:
    """Give commands in trap handlers a truthful label.

    While a handler runs, $BASH_COMMAND keeps naming the command that was interrupted.
    Inside a function $LINENO is still right, so the source line tells what really runs.
    """
    stale, outer = None, ""
    for before, step in zip(steps, steps[1:]):
        if step.cmd != (stale if stale is not None else before.cmd):
            stale = None
            continue
        text = source_line(step)
        word = step.cmd.split(None, 1)[0] if step.cmd.strip() else ""
        if stale is None:
            if step.line == before.line or word in text:
                continue
            outer = step.func
        stale = step.cmd
        step.handler = True
        step.cmd = text.strip() if step.func != outer and text.strip() else "(trap handler)"


class Redactor:
    def __init__(self, enabled: bool):
        self.enabled = enabled
        self.values: set[str] = set()
        self.used = False
        self._re = None

    def learn(self, variables: dict) -> None:
        if not self.enabled:
            return
        for name, value in variables.items():
            if SECRET_NAME.search(name):
                items = [v for _, v in value] if isinstance(value, tuple) else [value]
                new = {v for v in items if v and len(v) >= 6} - self.values
                if new:
                    self.values |= new
                    self._re = None

    def text(self, text: str) -> str:
        if not self.values:
            return text
        if self._re is None:
            longest_first = sorted(self.values, key=len, reverse=True)
            self._re = re.compile("|".join(map(re.escape, longest_first)))
        text, count = self._re.subn(MASK, text)
        self.used |= bool(count)
        return text

    def value(self, name: str, value):
        if self.enabled and value and SECRET_NAME.search(name):
            self.used = True
            return MASK
        if isinstance(value, tuple):
            return [[self.text(k), self.text(v)[:MAX_VALUE]] for k, v in value[:500]]
        if isinstance(value, str):
            value = self.text(value)
            return value if len(value) <= MAX_VALUE else value[:MAX_VALUE] + "… (truncated)"
        return value


def build(rec: Recording, *, redact: bool = True) -> dict:
    traces: dict[str, list[Step]] = {}
    parents: dict[str, tuple[str, int]] = {}
    truncated = False
    baseline = parse(rec.baseline)
    for name, data in rec.traces.items():
        parent, steps, cut = parse_trace(name, data, rec.token, baseline)
        truncated |= cut
        if steps:
            traces[name] = steps
            if parent:
                parents[name] = parent

    by_key = {(s.trace, s.seq): s for steps in traces.values() for s in steps}

    def resolve(key):
        """Function-entry records are dropped, so step back to the call that caused them."""
        name, seq = key
        while (name, seq) not in by_key:
            if seq > 0:
                seq -= 1
            elif name in parents:
                name, seq = parents[name]
            else:
                return None
        return by_key[(name, seq)]

    # A function that runs as a pipeline member enters in a new subshell, so the entry
    # record can only be recognised by comparing it with the parent.
    for name, key in parents.items():
        first, call = traces[name][0], resolve(key)
        if call and first.cmd == call.cmd and first.depth == call.depth + 1:
            del by_key[(name, first.seq)], traces[name][0]
    traces = {name: steps for name, steps in traces.items() if steps}
    parents = {name: key for name, key in parents.items() if name in traces}

    parent_step = {name: resolve(key) for name, key in parents.items()}
    for name, step in parent_step.items():
        if step:
            step.children.append(name)

    sources = Sources(rec)
    everything = sorted(by_key.values(), key=lambda s: (s.begin, s.trace != "main", s.seq))
    file_of = {id(s): sources.id(s.file, s.vars.get("PWD") or baseline.get("PWD")) for s in everything}

    def source_line(step):
        return sources.line(file_of[id(step)], step.line)

    def logical_line(step):
        return sources.logical_line(file_of[id(step)], step.line)

    tails = {name: steps[-1] for name, steps in traces.items()}
    for steps in traces.values():
        label_trap_handlers(steps, source_line)
        assign_results(steps, tails, source_line, logical_line)
    last_main = traces["main"][-1] if "main" in traces else None
    syntax_error = None
    if rec.returncode == 2:
        stderr = b"".join(d for stream, *_, d in rec.output if stream == "err").decode("utf-8", "replace")
        syntax_error = re.search(r"line (\d+): (syntax error.*|unexpected EOF.*)", stderr)
    own = last_main and not (last_main.children or syntax_error or _ends_in_handler(traces["main"]))
    if own and last_main.status is None and rec.returncode >= 0:
        last_main.status = rec.returncode

    # --- secrets -----------------------------------------------------------------
    redactor = Redactor(redact)
    redactor.learn(baseline)
    for step in everything:
        redactor.learn(step.vars)

    # --- variables, as changes against the previous step of the same shell ---------
    script_text = "\n".join(f["text"] or "" for f in sources.files)
    mentioned = set(re.findall(r"[A-Za-z_]\w*", script_text))

    # Environment variables are left out unless the script changes or at least mentions them.
    inherited = {k: v for k, v in baseline.items() if k in mentioned - HIDDEN - {"IFS", "PATH"}}

    def visible(step):
        shown = {**inherited, **step.vars}
        for n, arg in enumerate(step.args, 1):
            shown[f"${n}"] = arg
        return shown

    index = {id(s): n for n, s in enumerate(everything)}
    shown_by: dict[int, dict] = {}
    previous: dict[str, Step] = {}
    out_steps = []
    for step in everything:
        before = previous.get(step.trace) or parent_step.get(step.trace)
        shown = visible(step)
        old = shown_by.get(id(before), {}) if before else {}
        delta = {k: redactor.value(k, v) for k, v in shown.items() if k not in old or old[k] != v}
        gone = [k for k in old if k not in shown]
        shown_by[id(step)] = shown
        if step.trace in previous:
            shown_by.pop(id(before), None) if not before.children else None
        previous[step.trace] = step
        item = {
            "f": file_of[id(step)], "l": step.line, "c": redactor.text(step.cmd), "d": step.depth,
            "t": round((step.ready - rec.started) * 1000, 2),
        }  # fmt: skip
        if before is not None:
            item["p"] = index[id(before)]
        if step.trace != "main":
            item["sub"] = step.trace.split("-")[0]
        if step.func:
            item["fn"] = step.func
        if step.handler:
            item["trap"] = 1
        if step.status is not None:
            item["s"] = step.status
        if step.pipe:
            item["ps"] = step.pipe
        if step.ms is not None:
            item["ms"] = round(step.ms, 2)
        if delta:
            item["v"] = delta
        if gone:
            item["x"] = gone
        out_steps.append(item)
    # Link each step to the next one of the same shell: that is where its effects show.
    for steps in traces.values():
        for a, b in zip(steps, steps[1:]):
            out_steps[index[id(a)]]["n"] = index[id(b)]

    # --- output ------------------------------------------------------------------
    output = []
    for stream, trace, seq, data in rec.output:
        step = resolve((trace, seq)) if trace else None
        where = index[id(step)] if step else -1
        if output and output[-1][0] == where and output[-1][1] == stream:
            output[-1][2] += data
        else:
            output.append([where, stream, data])
    output = [[w, s, redactor.text(d.decode("utf-8", "replace"))] for w, s, d in output]

    findings = find_problems(rec, everything, baseline, index, logical_line, syntax_error)
    for finding in findings:
        finding["message"] = redactor.text(finding["message"])
        finding["cmd"] = redactor.text(finding["cmd"])
    files = [{"path": f["path"], "text": redactor.text(f["text"]) if f["text"] else f["text"]} for f in sources.files]
    return {
        "version": __version__,
        "script": rec.script,
        "args": [redactor.text(a) for a in rec.args],
        "exit": rec.returncode,
        "started": rec.started,
        "ms": round(rec.duration * 1000, 1),
        "truncated": truncated,
        "outputTruncated": rec.output_truncated,
        "redacted": redactor.used,
        "files": files,
        "steps": out_steps,
        "output": output,
        "findings": findings,
    }


def find_problems(rec, everything, baseline, index, logical_line, syntax_error) -> list[dict]:
    findings: list[dict] = []
    seen = set()

    def add(kind, step, message, cmd=None, **extra):
        key = (kind, step.file, step.line, step.cmd)
        if key in seen:
            next(f for f in findings if f["key"] == key)["count"] += 1
            return
        seen.add(key)
        findings.append(
            {"key": key, "kind": kind, "step": index[id(step)], "line": step.line, "file": step.file,
             "cmd": cmd or step.cmd, "message": message, "count": 1, **extra}
        )  # fmt: skip

    by_trace: dict[str, list[Step]] = {}
    for step in everything:
        by_trace.setdefault(step.trace, []).append(step)
    main = by_trace.get("main", [])
    functions = {s.func for s in everything}
    fatal = None
    if syntax_error and main:
        # Bash reads a script bit by bit, so everything above the error has already run.
        add("fatal", main[-1], f"Bash stopped after this: line {syntax_error[1]}, {syntax_error[2]}")
    elif rec.returncode > 0:
        for step in reversed(main):
            status = step.status
            if status is None and step.pipe:
                status = next((p for p in reversed(step.pipe) if p), 0)
            if status == rec.returncode:
                fatal = step
                break
        # Prefer the command inside a function over the call that passed its status on.
        if fatal:
            for step in _inside(main, main.index(fatal)):
                if step.status == rec.returncode:
                    fatal = step
            add("fatal", fatal, f"exit {rec.returncode}, and the script ended with that status")

    for step in everything:
        empties = empty_references(step.cmd, step.vars, baseline)
        # Handing an empty argument to one of the script's own functions is usually on purpose.
        if empties and step.cmd.split(None, 1)[0] not in functions:
            names = ", ".join("$" + n for n in empties)
            verb = "was" if len(empties) == 1 else "were"
            danger = DESTRUCTIVE.match(step.cmd)
            message = f"{danger[2]} ran while {names} {verb} empty" if danger else f"{names} {verb} empty"
            add("empty", step, message, danger=bool(danger))
        if step is fatal or step.covered:
            continue
        if step.pipe and step.pipe[-1] == 0 and any(p not in (0, 141) for p in step.pipe[:-1]):
            if not CONDITION_LINE.search(logical_line(step)):
                codes = " | ".join(map(str, step.pipe))
                add("pipe", step, f"part of this pipeline failed (exit codes {codes})", logical_line(step).strip())
            continue
        if (
            step.status
            and not step.pipe
            and step.status != 141
            and not QUESTIONS.match(step.cmd)
            and not CONDITION_LINE.search(logical_line(step))
        ):
            # A function call repeats the status of the command that failed inside it.
            siblings = by_trace[step.trace]
            position = siblings.index(step)
            if any(s.status == step.status for s in _inside(siblings, position)):
                continue
            if any("$?" in s.cmd or "PIPESTATUS" in s.cmd for s in siblings[position + 1 : position + 2]):
                continue  # the next command looks at the status
            add("failed", step, f"exit {step.status}, and nothing checked it")
    findings.sort(key=lambda f: (0 if f["kind"] == "fatal" else 1 if f.get("danger") else 2, f["step"]))
    for finding in findings:
        del finding["key"]
    return findings


def _inside(steps: list[Step], position: int):
    """Steps that ran inside the function called by steps[position]."""
    for i in range(position + 1, len(steps)):
        if steps[i].depth <= steps[position].depth:
            return
        yield steps[i]
