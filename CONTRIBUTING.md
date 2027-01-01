# Contributing

## Reporting a bug

Send the smallest script that shows the problem, the output of `bash --version`, and what you expected.
Check a replay for private data before you attach it.

The two most valuable kinds of report:

- **The script behaves differently under bashcam.** This breaks the main promise of the tool.
- **A false alarm.** bashcam reported something that your script handles on purpose.

## Working on the code

```sh
git clone https://github.com/1Eymen-Baki1/bashcam && cd bashcam
uv run pytest
uv run ruff check . && uv run ruff format --check .
```

The browser tests are skipped unless Playwright is there:

```sh
uv run --with playwright playwright install chromium
uv run --with playwright pytest
```

Test against another Bash with `BASHCAM_BASH=/path/to/bash uv run pytest`.

| File | Job |
| --- | --- |
| `hook.sh` | runs inside the recorded script and writes raw records |
| `recorder.py` | starts Bash, passes output through, collects the records |
| `declare.py` | parses `declare -p` |
| `analyze.py` | exit statuses, variable changes, masking, problems |
| `viewer.html` | the replay page, with no build step |

## Ground rules

- No runtime dependencies, and nothing in the replay may load from the network.
- Changes to `hook.sh` need a case in `TRANSPARENT` in `tests/test_recording.py`.
- If the evidence for an exit status is ambiguous, leave it unknown. A missing status is fine, a wrong one is not.

`docs/demo.gif` is made from a real recording:

```sh
cd examples && uv run bashcam -o ../docs/demo.html deploy.sh && cd ..
node tools/demo.js docs/demo.html docs
```
