<div align="center">

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/brand/logo-dark.svg">
  <img src="docs/brand/logo.svg" alt="bashcam" height="92">
</picture>

**A dashcam for your Bash scripts.**<br>
Record one run, then rewind it in the browser.

[![CI](https://github.com/1Eymen-Baki1/bashcam/actions/workflows/ci.yml/badge.svg)](https://github.com/1Eymen-Baki1/bashcam/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-FFB84D)](LICENSE)
![Bash 5.0+](https://img.shields.io/badge/bash-5.0%2B-171C22)
![No dependencies](https://img.shields.io/badge/dependencies-0-171C22)

[Install](#install) · [Use](#use) · [What it points out](#what-it-points-out) · [Limits](#limits) · [Türkçe](README.tr.md)

</div>

![bashcam replaying a deploy script that deleted its own release](docs/demo.gif)

This deploy script printed `Deployed 3 files` and exited 0. It had just deleted the release it uploaded.
bashcam opens on the line that did it, shows that `$previous_version` was empty, and takes you to the command that left it empty.

```console
$ bashcam deploy.sh
Building site
Uploading
Removing the previous release
Deployed 3 files

● bashcam  42 commands, 47ms, exit 0
  line 40  rm ran while $previous_version was empty
           rm -rf "$SITE/releases/$previous_version"
  line 28  exit 1, and nothing checked it
           version=$(cat "$SITE/version.txt" 2> /dev/null)
  line 36  part of this pipeline failed (exit codes 1 | 0)
           grep -h "<title>" "$release"/*.html | sort > "$SITE/titles.txt"
  Replay: deploy.bashcam.html
```

## Install

You need Python 3.9+ and Bash 5.0+, on Linux, macOS or WSL. There are no other dependencies.

```sh
uv tool install git+https://github.com/1Eymen-Baki1/bashcam
# or
pipx install git+https://github.com/1Eymen-Baki1/bashcam
```

To try it without installing:

```sh
uvx --from git+https://github.com/1Eymen-Baki1/bashcam bashcam --open your-script.sh
```

macOS ships Bash 3.2, so run `brew install bash` first. bashcam finds it by itself.

## Use

```sh
bashcam deploy.sh staging        # run it, write deploy.bashcam.html
bashcam --open backup.sh         # open the replay when it is done
bashcam -o out.html ci.sh --all  # options after the script name go to the script
```

Your script needs no changes. Its output still appears live, and bashcam exits with the script's own exit status.

In the replay:

| Do this | To |
| --- | --- |
| <kbd>←</kbd> <kbd>→</kbd>, or drag the timeline | step through the run in either direction |
| <kbd>Shift</kbd>+<kbd>→</kbd> | step over a function |
| <kbd>N</kbd> | jump to the next problem |
| click a variable | go to the command that last changed it |
| click a line | go to the next time it ran |

The replay is one HTML file. It works offline and loads nothing from the network, so you can attach it to an issue or a CI run.

### In CI

Keep the replay when a job fails:

```yaml
- run: uvx --from git+https://github.com/1Eymen-Baki1/bashcam bashcam -o replay.html ./deploy.sh
- uses: actions/upload-artifact@v4
  if: failure()
  with:
    name: replay
    path: replay.html
```

## What it points out

- The command whose failure ended the script, even inside a function under `set -e`.
- Commands that failed while the script carried on. Failures you handle with `if`, `||`, `&&`, `!` or `$?` are not reported.
- Pipelines that failed in the middle and still returned 0.
- Variables that were empty when a command used them. An empty variable in `rm`, `mv` or `chmod` goes to the top.

These are hints from one real run, not proof of a bug. When bashcam cannot tell a command's exit status, it shows none.

## Secrets

A replay contains your script, its variables and its output, so look at it before you share it.

- Values of variables with names like `*_TOKEN`, `*PASSWORD*` or `*SECRET*` are masked everywhere they appear.
- Environment variables are left out unless the script changes or mentions them.
- A secret in a variable with a harmless name is **not** recognised.

`--no-redact` turns masking off.

## How it works

Bash loads a small hook before your script and runs it ahead of every command (a `DEBUG` trap). The hook writes down the command, the line, `$?`, `PIPESTATUS` and all variables. It also puts an invisible marker into stdout and stderr, so output is matched to the exact command that wrote it. Python then turns the records into one HTML file.

The test suite runs a set of scripts with and without bashcam and checks that output and exit status stay the same.

## Limits

- Recording costs roughly 0.1 to 0.5 ms per command (measured on one Linux machine; a large environment makes it slower). Durations of very short commands are not meaningful.
- stdout and stderr are pipes during a recording, so programs that check for a terminal may drop colours or progress bars.
- Bash scripts that your script starts as separate processes show up as one command.
- A script that sets its own `DEBUG` trap ends the recording there.
- `set -x` inside the script also prints bashcam's hook.
- `#!/bin/sh` scripts are run with Bash.
- Recording stops after 10,000 commands per shell. Change that with `--max-steps`.

## Related tools

- [ShellCheck](https://www.shellcheck.net) finds problems without running the script. Use it first.
- [bashdb](https://bashdb.sourceforge.net) is an interactive debugger with breakpoints. It cannot go back.
- [timep](https://github.com/jkool702/timep) is a profiler. Use it when the question is where the time goes.

## Contributing

Bug reports with a small script are the most useful thing you can send. See [CONTRIBUTING.md](CONTRIBUTING.md).

## License

[MIT](LICENSE)
