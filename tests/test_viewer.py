"""Open real replays in a real browser. Skipped when Playwright is not installed."""

from pathlib import Path

import pytest

from bashcam.analyze import build
from bashcam.recorder import record
from bashcam.report import write

playwright = pytest.importorskip("playwright.sync_api")
DEMO = Path(__file__).parent.parent / "examples" / "deploy.sh"


@pytest.fixture(scope="module")
def browser():
    with playwright.sync_playwright() as p:
        try:
            browser = p.chromium.launch()
        except playwright.Error as exc:
            pytest.skip(f"no browser: {exc}")
        yield browser
        browser.close()


@pytest.fixture
def replay(browser, tmp_path):
    problems = []

    def _open(script):
        path = tmp_path / "script.sh"
        if isinstance(script, Path):
            path = script
        else:
            path.write_text(script)
        out = tmp_path / "out.html"
        write(build(record(str(path), [], quiet=True)), out)
        page = browser.new_page()
        page.on("pageerror", lambda e: problems.append(e.message))
        page.on("console", lambda m: problems.append(m.text))
        page.on("dialog", lambda d: (problems.append("dialog"), d.dismiss()))
        page.goto(out.as_uri())
        return page

    yield _open
    assert problems == []


def here(page):
    return page.evaluate("S[cur].l")


def test_opens_at_the_worst_problem_and_finds_who_caused_it(replay):
    page = replay(DEMO)
    assert here(page) == 40
    assert "previous_version = empty" in page.inner_text(".ln.on")
    page.click('#vars button:has-text("previous_version")')
    assert here(page) == 39


def test_keys(replay):
    page = replay(DEMO)
    page.keyboard.press("Home")
    assert here(page) == 5
    page.keyboard.press("n")
    assert here(page) == 28
    page.evaluate("go(S.findIndex(s => s.c === 'prepare'))")
    page.keyboard.press("Shift+ArrowRight")
    assert here(page) == 28  # stepped over the function


def test_every_step_of_a_clean_script_can_be_shown(replay):
    page = replay("a=1\nb=(1 2)\nunset a\necho \"${b[@]}\"\nprintf '\\e[31mred\\e[0m\\n'\n")
    page.evaluate("S.forEach((_, i) => go(i))")
    assert page.inner_text("#out") == "1 2\nred\n"


def test_hostile_values_stay_text(replay):
    page = replay("x='</script><img src=x onerror=alert(1)>'\necho \"$x\"\necho end\n")
    page.keyboard.press("End")
    assert "<img src=x" in page.inner_text("#vars")


def test_empty_recording(replay):
    assert "before it ran a single command" in replay("# nothing\n").inner_text("#source")
