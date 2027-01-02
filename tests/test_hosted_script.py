# Tests for scripts/hosted.sh, which runs laptop jobs against the hosted database. They use a
# stand-in for Python and for the Mac's scheduler, so nothing is downloaded or scheduled.

import plistlib
import shutil
import stat
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parent.parent / "scripts" / "hosted.sh"
ADDRESS = "postgresql://sid:s3cret@db.example/macros"
FAKE_PYTHON = '''#!/bin/bash
if [ "$1" = -c ]; then echo 2027-01-02; exit; fi
echo "$@" >> "$HOME/calls"; [ "$DATABASE_URL" = "{}" ] && echo "address ok" >> "$HOME/calls"
[ -z "$FAIL" ]
'''.format(ADDRESS)


def write_program(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    path.chmod(0o755)


@pytest.fixture
def run(tmp_path):
    """Returns a function that runs the script in a pretend repo and home folder."""
    repo, home, bin_dir = tmp_path / "home/code/repo", tmp_path / "home", tmp_path / "bin"
    (repo / "scripts").mkdir(parents=True)
    shutil.copy(SCRIPT, repo / "scripts")
    write_program(repo / ".venv/bin/python", FAKE_PYTHON)
    write_program(bin_dir / "uname", "#!/bin/bash\necho Darwin\n")
    write_program(bin_dir / "launchctl", '#!/bin/bash\necho "launchctl $1" >> "$HOME/calls"\n')

    def run_script(*args, typed="", **env):
        return subprocess.run(
            ["bash", str(repo / "scripts/hosted.sh"), *args], input=typed, capture_output=True, text=True,
            env={"HOME": str(home), "PATH": f"{bin_dir}:/usr/bin:/bin", **env},
        )

    run_script.home = home
    return run_script


def calls(run) -> list[str]:
    return (run.home / "calls").read_text().splitlines()


def test_setup_saves_the_address_privately_without_showing_it(run):
    result = run("setup", typed=ADDRESS + "\n")
    saved = run.home / ".config/umd-macros/database_url"
    assert saved.read_text().strip() == ADDRESS
    assert stat.S_IMODE(saved.stat().st_mode) == 0o600
    assert "s3cret" not in result.stdout + result.stderr


def test_setup_refuses_something_that_is_not_an_address(run):
    result = run("setup", typed="hunter2\n")
    assert result.returncode == 1 and "hunter2" not in result.stderr
    assert not (run.home / ".config/umd-macros/database_url").exists()


def test_scrape_gets_today_and_tomorrow_even_if_today_fails(run):
    run("setup", typed=ADDRESS + "\n")
    result = run("scrape", FAIL="yes")
    assert result.returncode == 1
    assert calls(run) == ["-m scraper.daily_scrape", "address ok",
                          "-m scraper.daily_scrape --date 2027-01-02", "address ok"]


def test_move_passes_the_device_codes_on(run):
    run("setup", typed=ADDRESS + "\n")
    assert run("move", "3f2a9c1e", "7b4d1c2e").returncode == 0
    assert calls(run)[0] == ("-m db.move_to_hosted --from-db docker-data/macros.db"
                             " --old-device 3f2a9c1e --new-device 7b4d1c2e")


def test_schedule_writes_a_valid_job_without_the_password(run):
    run("setup", typed=ADDRESS + "\n")
    assert run("schedule").returncode == 0
    text = (run.home / "Library/LaunchAgents/com.umd-macros.scrape.plist").read_bytes()
    job = plistlib.loads(text)
    assert job["ProgramArguments"][-1] == "scrape" and job["StartCalendarInterval"] == {"Hour": 7, "Minute": 0}
    assert b"s3cret" not in text
    assert calls(run) == ["launchctl bootout", "launchctl bootstrap"]


@pytest.mark.parametrize("command", ["scrape", "schedule"])
def test_setup_has_to_come_first(run, command):
    result = run(command)
    assert result.returncode == 1 and "hosted.sh setup" in result.stderr
