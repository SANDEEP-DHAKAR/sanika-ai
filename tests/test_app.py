import threading

from app import main as main_module
from app.core import identity
from app.services import health
from app.services.health import Status, run_checks
from app.ui.tasks import TaskRunner
from tests.helpers import wait_until


def test_health_checks_pass(ctx):
    results = {c.name: c.status for c in run_checks(ctx)}
    assert results["Local database"] is Status.OK
    assert Status.FAIL not in results.values()


def test_one_broken_check_does_not_hide_others(ctx, monkeypatch):
    def broken(_):
        raise RuntimeError
    monkeypatch.setattr(health, "CHECKS", [("Bad", broken), ("Python", health._python)])
    assert [c.status for c in run_checks(ctx)] == [Status.FAIL, Status.OK]


def test_task_runs_in_background_and_returns_to_ui_thread(qt):
    runner, seen = TaskRunner(), {}
    ui = threading.get_ident()
    runner.run(threading.get_ident,
               lambda worker: seen.update(worker=worker, callback=threading.get_ident()))
    wait_until(lambda: seen)
    assert seen["worker"] != ui and seen["callback"] == ui
    assert runner.stop()


def test_task_error_is_reported(qt):
    runner, errors = TaskRunner(), []
    runner.run(lambda: 1 / 0, lambda _: None, errors.append)
    wait_until(lambda: errors)
    assert isinstance(errors[0], ZeroDivisionError)
    assert runner.stop()


def test_check_command(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("SANIKA_DATA_DIR", str(tmp_path))
    assert main_module.main(["--check"]) == 0
    assert "Local database" in capsys.readouterr().out
    assert (tmp_path / "logs" / "sanika.log").exists()


def test_identity():
    assert identity.OWNER == "Sandeep" and set(identity.NAME_MEANING) == {"SAN", "NA", "KA"}


def test_showing_the_window_of_a_process_without_one():
    import os

    from app.utils.windows_shell import show_window_of

    assert show_window_of(os.getpid(), "No such Sanika window") is False


def test_second_start_shows_the_open_window(qt, settings, monkeypatch):
    import os

    from PySide6.QtCore import QLockFile

    from app.main import run_window

    shown = []
    monkeypatch.setattr("app.utils.windows_shell.show_window_of",
                        lambda process_id, title: shown.append((process_id, title)) or True)
    lock = QLockFile(str(settings.paths.lock_file))
    assert lock.tryLock(100)
    assert run_window(settings) == 0
    assert shown == [(os.getpid(), "SANIKA AI")]
    lock.unlock()
