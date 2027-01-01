import json
import os
import re
import subprocess
import sys

from bashcam.cli import main
from bashcam.report import render

SECRET = "hunter2-very-secret"


def test_secrets_are_masked_everywhere(run):
    text = f'DB_PASSWORD={SECRET}\nurl="db://u:$DB_PASSWORD@h"\necho "$url"\nf() {{ :; }}\nf "$DB_PASSWORD"\n'
    assert SECRET not in json.dumps(run(text))
    assert SECRET in json.dumps(run(text, redact=False))


def test_secret_arguments_from_the_environment(run, monkeypatch):
    monkeypatch.setenv("GITHUB_TOKEN", SECRET)
    assert SECRET not in json.dumps(run('echo "$1"\n', SECRET))


def test_untouched_environment_is_left_out(run, monkeypatch):
    monkeypatch.setenv("PRIVATE_THING", "do-not-share")
    monkeypatch.setenv("USED_THING", "fine")
    out = json.dumps(run('x="$USED_THING"\necho\n'))
    assert "do-not-share" not in out
    assert "fine" in out


def test_report_cannot_be_broken_out_of(run):
    html = render(run("x='</script><script>alert(1)</script><!--'\necho \"$x\"\n"))
    assert html.count("</script>") == 2
    data = re.search(r'id="data">(.*?)</script>', html, re.S)[1]
    assert json.loads(data)["steps"]


def test_report_loads_nothing_from_the_network(run):
    html = render(run("echo\n"))
    assert "default-src 'none'" in html
    assert not re.search(r"(src|href)=|https?://|@import|fetch\(", html)


def test_cli(tmp_path, monkeypatch, capfd):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "job.sh").write_text('echo "arg $1 $2"\nexit 5\n')
    assert main(["job.sh", "--open", "-q"]) == 5  # options after the script belong to the script
    out, err = capfd.readouterr()
    assert out == "arg --open -q\n"
    assert "exit 5" in err
    assert (tmp_path / "job.bashcam.html").exists()


def test_cli_errors(tmp_path, monkeypatch, capfd):
    monkeypatch.chdir(tmp_path)
    assert main(["missing.sh"]) == 2
    assert "cannot read missing.sh" in capfd.readouterr().err


def test_module_entry_point():
    env = {**os.environ, "PYTHONPATH": os.pathsep.join(sys.path)}
    out = subprocess.run([sys.executable, "-m", "bashcam", "--version"], capture_output=True, text=True, env=env)
    assert out.stdout.startswith("bashcam ")
