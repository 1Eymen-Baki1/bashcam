import pytest

from bashcam.analyze import build
from bashcam.recorder import record


@pytest.fixture
def run(tmp_path, monkeypatch):
    """Record a script given as text and return the report model."""

    def _run(text, *args, redact=True, **options):
        path = tmp_path / "script.sh"
        path.write_text(text)
        monkeypatch.chdir(tmp_path)
        return build(record("script.sh", list(args), quiet=True, **options), redact=redact)

    return _run


@pytest.fixture
def step():
    """Find the first step whose command starts with the given text."""

    def _step(model, start, nth=0):
        return [s for s in model["steps"] if s["c"].startswith(start)][nth]

    return _step
