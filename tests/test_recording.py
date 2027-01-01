"""What bashcam records, and the promise that recording does not change the script."""

import os
import subprocess
import sys

import pytest

from bashcam.analyze import _clock
from bashcam.recorder import BashcamError, find_bash, record, shebang_flags

TRANSPARENT = {
    "status": "false; echo $?; true; echo $?",
    "underscore": 'true one two; echo "$_"; echo x "$_"',
    "pipestatus": 'false | true | (exit 3); echo "${PIPESTATUS[*]}"',
    "rematch": '[[ abc =~ b(.) ]]; true; echo "${BASH_REMATCH[1]}"',
    "random": "RANDOM=42; echo $RANDOM; x=1; echo $RANDOM",
    "strict": "set -euo pipefail; f() { local a=$1; echo $a; }; f 1; x=${nope:-d}; echo $x; false; echo never",
    "nounset": "set -u; echo $undefined; echo never",
    "ifs": 'IFS=,; a="1,2"; for i in $a; do echo "<$i>"; done; echo "$*"',
    "stdin": "while read -r l; do echo got $l; done",
    "positional": 'echo "$0 $# $1"; shift; echo "$1"; set -- a b c; echo "$*"',
    "noclobber": "set -C; echo hi; x=$(echo sub); echo $x",
    "streams": "echo out; echo err >&2; exec 2>/dev/null; echo gone >&2",
    "traps": "trap 'echo bye $?' EXIT; f() { return 4; }; f; exit 7",
    "posix": "set -o posix; x=1; echo $x",
    "readonly": "readonly r=1; echo $r",
    "no_newline": "printf 'no newline'",
    "control": r"printf 'a\036b\037c'",
    "bash_env": 'echo "[${BASH_ENV-unset}] [${BASHCAM_DIR-unset}]"; bash -c "echo child"',
    "background": "sleep 0.1 & wait; echo done",
    "shadowed": "printf() { echo mine; }; declare() { echo mine; }; x=1; printf; echo $x",
    "kill": "kill -TERM $$; sleep 1",
}


@pytest.mark.parametrize("name", TRANSPARENT)
def test_recording_does_not_change_behaviour(name, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("BASH_ENV", raising=False)
    script = tmp_path / "s.sh"
    script.write_text(TRANSPARENT[name] + "\n")
    (tmp_path / "in").write_text("1\n2\n")
    with open("in") as stdin:
        plain = subprocess.run([find_bash(), "./s.sh", "A 1", "B"], stdin=stdin, capture_output=True)
    # The recorder passes its own stdin on, so run it as a process with the same input.
    code = (
        "import sys; from bashcam.recorder import record; "
        "r = record('s.sh', ['A 1', 'B'], quiet=True); "
        "[(sys.stdout if s == 'out' else sys.stderr).buffer.write(d) for s, _, _, d in r.output]; "
        "print(r.returncode, file=open('rc', 'w'))"
    )
    env = {**os.environ, "PYTHONPATH": os.pathsep.join(sys.path)}
    with open("in") as stdin:
        recorded = subprocess.run([sys.executable, "-c", code], stdin=stdin, capture_output=True, env=env)
    assert recorded.stdout == plain.stdout
    assert recorded.stderr == plain.stderr
    assert int((tmp_path / "rc").read_text()) == plain.returncode


def test_output_belongs_to_the_command_that_wrote_it(run):
    m = run("echo one\nprintf two\nls /nope-nope\necho three\n")
    texts = [(m["steps"][i]["c"].split()[0], stream, text) for i, stream, text in m["output"]]
    assert texts[0] == ("echo", "out", "one\n")
    assert texts[1] == ("printf", "out", "two")
    assert texts[2][:2] == ("ls", "err")
    assert texts[3] == ("echo", "out", "three\n")


def test_variables_are_stored_as_changes(run, step):
    m = run("a=1\na=2\nf() { local b=x; echo $b; }\nf\necho end\n")
    assert step(m, "a=2")["v"] == {"a": "1"}
    assert step(m, "f")["v"] == {"a": "2"}
    assert step(m, "echo $b")["v"] == {"b": "x"}
    assert step(m, "echo end")["x"] == ["b"]


def test_subshell_starts_from_the_state_of_its_parent(run, step):
    m = run("a=1\nx=$(a=2; echo $a)\necho $a$x\n")
    inner = step(m, "echo $a")
    assert inner["v"] == {"a": "2"}
    assert m["steps"][inner["p"]]["c"] == "a=2"
    assert m["steps"][m["steps"][inner["p"]]["p"]]["c"].startswith("x=$(")
    assert step(m, "echo $a$x")["v"] == {"x": "2"}


def test_function_call_is_recorded_once(run):
    m = run("f() { echo in; }\nf\n")
    assert [s["c"] for s in m["steps"]] == ["f", "echo in"]
    assert m["steps"][1]["fn"] == "f"


def test_sourced_files_are_embedded(run, tmp_path, step):
    (tmp_path / "lib.sh").write_text("hello() {\n  echo hi\n}\n")
    m = run("cd /\n. " + str(tmp_path / "lib.sh") + "\nhello\n")
    inner = step(m, "echo hi")
    assert m["files"][inner["f"]]["text"].startswith("hello()")
    assert inner["l"] == 2


def test_step_limit_stops_recording_but_not_the_script(run):
    m = run("for i in 1 2 3 4 5 6 7 8 9; do x=$i; done\necho finished\n", max_steps=5)
    assert len(m["steps"]) == 5
    assert m["truncated"]
    assert m["output"][-1][2] == "finished\n"


def test_script_that_never_finishes_its_background_job(run):
    m = run("sleep 5 &\necho started\n")
    assert m["exit"] == 0
    assert m["output"][-1][2] == "started\n"
    assert m["ms"] < 4000


def test_locale_with_a_decimal_comma():
    assert _clock("1700000000,250000") == 1700000000.25


def test_shebang_flags():
    assert shebang_flags("#!/bin/bash -eu\n") == ["-eu"]
    assert shebang_flags("#!/usr/bin/env -S bash -e\n") == ["-e"]
    assert shebang_flags("echo hi\n") == []
    with pytest.raises(BashcamError, match="python3 script"):
        shebang_flags("#!/usr/bin/env python3\n")


def test_shebang_flags_are_applied(run):
    assert run("#!/bin/bash -e\nfalse\necho never\n")["exit"] == 1


def test_errors_are_readable(tmp_path):
    with pytest.raises(BashcamError, match="cannot read"):
        record(str(tmp_path / "missing.sh"), [])
    with pytest.raises(BashcamError, match="Bash 5.0"):
        record(__file__.replace("test_recording.py", "../examples/deploy.sh"), [], bash="/bin/false")
