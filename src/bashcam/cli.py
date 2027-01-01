"""Command line interface."""

from __future__ import annotations

import argparse
import os
import sys
import webbrowser
from pathlib import Path

from bashcam import __version__
from bashcam.analyze import build
from bashcam.recorder import BashcamError, record
from bashcam.report import write

EPILOG = """\
examples:
  bashcam deploy.sh staging        record a run, write deploy.bashcam.html
  bashcam --open backup.sh         record a run and open the replay
  bashcam -o out.html ci.sh --all  options after the script name go to the script

The exit status is the exit status of the script.
"""


def make_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="bashcam",
        usage="bashcam [options] SCRIPT [ARGS...]",
        description="A dashcam for your Bash scripts: record one run, then rewind it in the browser.",
        epilog=EPILOG,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("script", metavar="SCRIPT", help="the Bash script to run")
    parser.add_argument("args", metavar="ARGS", nargs=argparse.REMAINDER, help="arguments for the script")
    parser.add_argument("-o", "--output", metavar="FILE", help="where to write the replay (default: SCRIPT.bashcam.html)")
    parser.add_argument("--open", action="store_true", help="open the replay in the browser")
    parser.add_argument("-q", "--quiet", action="store_true", help="hide the script's own output")
    parser.add_argument(
        "--max-steps", type=int, default=10000, metavar="N", help="stop recording a shell after N commands (default: %(default)s)"
    )
    parser.add_argument("--no-redact", action="store_true", help="keep values that look like secrets")
    parser.add_argument("--bash", metavar="PATH", help="the Bash to use (5.0 or newer)")
    parser.add_argument("--version", action="version", version=f"bashcam {__version__}")
    return parser


def summary(model: dict, path: Path, color: bool) -> str:
    def paint(code, text):
        return f"\033[{code}m{text}\033[0m" if color else text

    steps, ms = len(model["steps"]), model["ms"]
    took = f"{ms / 1000:.1f}s" if ms >= 1000 else f"{ms:.0f}ms"
    code = model["exit"]
    result = f"exit {code}" if code >= 0 else f"killed by signal {-code}"
    lines = ["", f"{paint('31', '●')} {paint('1', 'bashcam')}  {steps} commands, {took}, {result}"]
    for finding in model["findings"][:8]:
        times = f" ({finding['count']} times)" if finding["count"] > 1 else ""
        cmd = " ".join(finding["cmd"].split())
        cmd = cmd if len(cmd) <= 72 else cmd[:71] + "…"
        lines.append(f"  {paint('31', 'line ' + str(finding['line']))}  {finding['message']}{times}")
        lines.append(f"  {' ' * len('line ' + str(finding['line']))}  {paint('2', cmd)}")
    if len(model["findings"]) > 8:
        lines.append(f"  … and {len(model['findings']) - 8} more in the replay")
    if model["truncated"]:
        lines.append("  Recording stopped at the step limit. Raise it with --max-steps.")
    lines.append(f"  Replay: {path}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = make_parser()
    options = parser.parse_args(argv)
    if options.max_steps < 1:
        parser.error("--max-steps must be at least 1")
    path = Path(options.output or Path(options.script).stem + ".bashcam.html")
    if not path.parent.is_dir():
        # Checked before the run: a recording that cannot be saved is a wasted run.
        parser.error(f"{path.parent} is not a directory")
    try:
        recording = record(options.script, options.args, bash=options.bash, max_steps=options.max_steps, quiet=options.quiet)
        model = build(recording, redact=not options.no_redact)
        write(model, path)
    except BashcamError as exc:
        print(f"bashcam: {exc}", file=sys.stderr)
        return 2
    except OSError as exc:
        print(f"bashcam: cannot write the replay: {exc}", file=sys.stderr)
        return 2
    color = sys.stderr.isatty() and "NO_COLOR" not in os.environ
    print(summary(model, path, color), file=sys.stderr)
    if options.open:
        webbrowser.open(path.resolve().as_uri())
    code = recording.returncode
    return code if code >= 0 else 128 - code
