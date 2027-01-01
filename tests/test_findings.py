import pytest


def kinds(model):
    return [(f["kind"], f["line"]) for f in model["findings"]]


def test_statuses(run, step):
    m = run("if grep -q zz /dev/null; then :; fi\ntrue a\n(exit 4)\ntrue b\nf() { return 3; }\nf\ntrue c\nx=$(false)\ntrue d\n")
    assert step(m, "grep")["s"] == 1  # hidden from $?, visible in PIPESTATUS
    assert "s" not in step(m, "true a")  # the 4 belongs to the ( ) after it
    assert step(m, "exit 4")["s"] == 4
    assert step(m, "f")["s"] == 3
    assert step(m, "x=$(")["s"] == 1


def test_pipeline_members_get_their_own_status(run, step):
    m = run("cat /dev/null |\n  grep x |\n  sort\nfalse | true\necho\n")
    assert [step(m, c)["s"] for c in ("cat", "grep", "sort", "false", "true")] == [0, 1, 0, 1, 0]
    assert step(m, "sort")["ps"] == [0, 1, 0]


def test_unknown_is_better_than_wrong(run, step):
    # The last pipeline of a subshell has no later command that could reveal its members.
    m = run("x=$(false | true)\necho\n")
    assert "s" not in step(m, "false")


def test_ignored_failure(run):
    assert kinds(run("cp /nope /tmp/x 2>/dev/null\necho done\n")) == [("failed", 1)]


@pytest.mark.parametrize(
    "line",
    [
        "cp /nope /x 2>/dev/null || true",
        "if cp /nope /x 2>/dev/null; then echo; fi",
        "! cp /nope /x 2>/dev/null",
        "[ 1 = 2 ]",
        "[[ a == b ]]",
        "i=0; ((i++))",
        "read -r x </dev/null",
        "yes | head -1 >/dev/null",
        "cp /nope \\\n  /x 2>/dev/null \\\n  || true",
        "cp /nope /x 2>/dev/null ||\n  true",
        'cp /nope /x 2>/dev/null\necho "it was $?"',
    ],
)
def test_checked_or_harmless_failures_are_not_reported(run, line):
    assert kinds(run(f"{line}\necho done\n")) == []


def test_failure_inside_a_function_is_reported_once(run):
    m = run("f() {\n  cp /nope /x 2>/dev/null\n}\nf\necho done\n")
    assert kinds(m) == [("failed", 2)]


def test_repeated_problems_are_counted(run):
    m = run("for i in 1 2 3; do\n  cp /nope /x 2>/dev/null\ndone\necho\n")
    assert [(f["line"], f["count"]) for f in m["findings"]] == [(2, 3)]


def test_hidden_pipeline_failure(run):
    m = run("ls /nope 2>/dev/null | sort\necho\n")
    assert kinds(m) == [("pipe", 1)]
    assert m["findings"][0]["cmd"] == "ls /nope 2>/dev/null | sort"


def test_fatal_points_into_the_function(run):
    m = run("set -e\ncleanup() { echo bye; }\ntrap cleanup EXIT\ninner() {\n  grep zz /dev/null\n}\ninner\necho never\n")
    assert m["exit"] == 1
    assert kinds(m)[0] == ("fatal", 5)
    assert len(m["findings"]) == 1


def test_trap_handlers_are_not_mislabelled(run):
    m = run("cleanup() {\n  echo bye\n}\ntrap cleanup EXIT\nls / >/dev/null\n")
    commands = [s["c"] for s in m["steps"]]
    assert commands == ["trap cleanup EXIT", "ls / > /dev/null", "(trap handler)", "echo bye"]


@pytest.mark.parametrize(
    "line, names",
    [
        ('ls "/tmp/$typo" >/dev/null', "$typo was empty"),
        ('ls "/tmp/${typo}" "$other" >/dev/null', "$typo, $other were empty"),
        ('rm -rf "/tmp/bashcam-none/$typo"', "rm ran while $typo was empty"),
        ('ls "/tmp/${typo:-}" >/dev/null', None),
        ("ls '/tmp' '$typo' >/dev/null 2>&1 || :", None),
        ('[ -z "$typo" ]', None),
        ('echo "$typo"', None),
        ('x="$typo"', None),
        ('x="a b=$typo c" y=$typo', None),
        ("x=(a $typo)", None),
        ('f() { :; }; f "$typo"', None),
        ('LC_ALL=$typo ls "/tmp/$typo" >/dev/null', "$typo was empty"),
        ("awk 'BEGIN { print $x }'", None),
        ('ls "$HOME" >/dev/null', None),
        ('a=(1); ls /tmp "${a[0]}" >/dev/null 2>&1 || :', None),
    ],
)
def test_empty_variables(run, line, names):
    found = [f["message"] for f in run(line + "\necho end\n")["findings"] if f["kind"] == "empty"]
    assert found == ([names] if names else [])


def test_dangerous_empty_variable_comes_first(run):
    m = run('cp /nope /x 2>/dev/null\nrm -f "/tmp/bashcam-none/$typo"\necho\n')
    assert m["findings"][0]["line"] == 2


def test_syntax_error_is_not_blamed_on_the_last_command(run, step):
    m = run("echo a\nif then\n")
    assert m["exit"] == 2
    assert "s" not in step(m, "echo a")
    assert m["findings"][0]["kind"] == "fatal"
    assert "line 2, syntax error" in m["findings"][0]["message"]


def test_function_in_a_pipeline(run):
    m = run("f() {\n  cat\n}\ntrue\necho hi | f | f\necho end\n")
    assert [s["c"] for s in m["steps"]].count("f") == 2
    assert m["findings"] == []


def test_old_status_is_not_repeated_for_later_commands(run, step):
    """In a pipeline, and after `case`, $? still holds the status of something older."""
    m = run("[ 1 = 2 ]\ncase x in\n  x) x=$(printf a |\n    cat | \\\n    cat);;\nesac\necho\n")
    assert "s" not in step(m, "case")
    assert "s" not in step(m, "printf")
    assert m["findings"] == []
