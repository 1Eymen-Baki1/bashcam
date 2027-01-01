import subprocess

from bashcam.declare import parse
from bashcam.recorder import find_bash


def declared(code):
    return parse(subprocess.run([find_bash(), "-c", code + "\ndeclare -p"], capture_output=True, check=True).stdout)


def test_scalars_with_awkward_characters():
    v = declared(r"""a='two words'; b='q"u$o`t\e'; c=$'line1\nline2\ttab'; d=; e='çğş €'; declare f""")
    assert v["a"] == "two words"
    assert v["b"] == 'q"u$o`t\\e'
    assert v["c"] == "line1\nline2\ttab"
    assert v["d"] == ""
    assert v["e"] == "çğş €"
    assert v["f"] is None


def test_arrays():
    v = declared("""a=(1 "b c" $'x\\ny' ')'); declare -A m=([k]="v v" ["a b"]=1); e=()""")
    assert v["a"] == (("0", "1"), ("1", "b c"), ("2", "x\ny"), ("3", ")"))
    assert dict(v["m"]) == {"k": "v v", "a b": "1"}
    assert v["e"] == ()


def test_value_that_looks_like_a_declaration():
    v = declared("""a=$'x\\ndeclare -- fake="1"'; z=1""")
    assert v["a"] == 'x\ndeclare -- fake="1"'
    assert "fake" not in v
    assert v["z"] == "1"


def test_literal_newlines_from_older_bash():
    v = parse(b'declare -- a="one\ntwo"\ndeclare -a b=([0]="x\ny" [1]="z")\ndeclare -i n="4"\n')
    assert v == {"a": "one\ntwo", "b": (("0", "x\ny"), ("1", "z")), "n": "4"}
