import json
import os
import signal
import subprocess
import threading
import urllib.error
from io import BytesIO
from unittest.mock import MagicMock, patch

import pytest

import run as backend_run


def _patch_paths(monkeypatch, tmp_path):
    monkeypatch.setattr(backend_run, "DATA_DIR", tmp_path)
    monkeypatch.setattr(backend_run, "PID_FILE", tmp_path / "tg_power_suite.pid")
    monkeypatch.setattr(backend_run, "INSTANCE_META_FILE", tmp_path / "tg_power_suite.instance.json")
    monkeypatch.setattr(backend_run, "LOG_FILE", tmp_path / "tg_power_suite.log")


class _FakeResponse:
    def __init__(self, status=200, body=b'{"status":"ok"}'):
        self.status = status
        self._body = body

    def read(self):
        return self._body

    def getcode(self):
        return self.status

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def test_probe_instance_health_ok_and_errors(monkeypatch):
    monkeypatch.setattr(
        backend_run.urllib.request,
        "urlopen",
        lambda req, timeout=2.0: _FakeResponse(200, b'{"status":"ok"}'),
    )
    ok, reason = backend_run.probe_instance_health(port=8088)
    assert ok is True
    assert reason == "ok"

    monkeypatch.setattr(
        backend_run.urllib.request,
        "urlopen",
        lambda req, timeout=2.0: _FakeResponse(503, b'{"status":"error"}'),
    )
    ok, reason = backend_run.probe_instance_health(port=8088)
    assert ok is False
    assert "503" in reason

    def _raise_http_error(req, timeout=2.0):
        raise urllib.error.HTTPError(req.full_url, 500, "Internal Server Error", {}, BytesIO(b""))

    monkeypatch.setattr(backend_run.urllib.request, "urlopen", _raise_http_error)
    ok, reason = backend_run.probe_instance_health(port=8088)
    assert ok is False
    assert "500" in reason

    def _raise_timeout(req, timeout=2.0):
        raise TimeoutError("timed out")

    monkeypatch.setattr(backend_run.urllib.request, "urlopen", _raise_timeout)
    ok, reason = backend_run.probe_instance_health(port=8088)
    assert ok is False
    assert "timed out" in reason


def test_healthy_existing_instance_skips_launch_opens_dashboard_and_exits_zero(monkeypatch, tmp_path):
    _patch_paths(monkeypatch, tmp_path)
    monkeypatch.delenv("TG_TEST_MODE", raising=False)
    monkeypatch.setattr(backend_run, "PORT", 18088)
    monkeypatch.setattr(backend_run, "setup_file_logging", lambda: None)
    monkeypatch.setattr(backend_run, "get_running_pid", lambda: 42424)
    monkeypatch.setattr(backend_run, "probe_instance_health", lambda port=None, timeout=2.0: (True, "ok"))

    opened_urls = []
    monkeypatch.setattr(backend_run, "open_dashboard_browser", lambda url: opened_urls.append(url) or True)

    with patch.object(backend_run.uvicorn, "run") as mock_uvicorn_run:
        with pytest.raises(SystemExit) as exc_info:
            backend_run.run_server(enable_tray=False, open_browser=True)

    assert exc_info.value.code == 0
    assert opened_urls == ["http://localhost:18088"]
    mock_uvicorn_run.assert_not_called()


def test_healthy_instance_without_pid_file_skips_launch_and_opens_dashboard(monkeypatch, tmp_path):
    _patch_paths(monkeypatch, tmp_path)
    monkeypatch.setattr(backend_run, "get_running_pid", lambda: None)
    monkeypatch.setattr(backend_run, "_is_port_bound", lambda port=None, timeout=0.5: True)
    monkeypatch.setattr(backend_run, "probe_instance_health", lambda port=None, timeout=2.0: (True, "ok"))

    opened_urls = []
    monkeypatch.setattr(backend_run, "open_dashboard_browser", lambda url: opened_urls.append(url) or True)

    ok, active_pid = backend_run.ensure_single_instance_or_restart(port=18089, open_browser=True)
    assert ok is False
    assert active_pid == 0
    assert opened_urls == ["http://localhost:18089"]


def test_unhealthy_existing_instance_is_terminated_and_restarted(monkeypatch, tmp_path):
    _patch_paths(monkeypatch, tmp_path)
    pid_file = tmp_path / "tg_power_suite.pid"
    meta_file = tmp_path / "tg_power_suite.instance.json"
    pid_file.write_text("55555")
    meta_file.write_text(json.dumps({"pid": 55555, "port": 18090}))

    terminated = []
    repo_cleanup_called = []

    monkeypatch.setattr(backend_run, "PORT", 18090)
    monkeypatch.setattr(backend_run, "get_running_pid", lambda: 55555 if pid_file.exists() else None)
    monkeypatch.setattr(
        backend_run,
        "probe_instance_health",
        lambda port=None, timeout=2.0: (False, "HTTP 502"),
    )
    monkeypatch.setattr(backend_run, "terminate_process", lambda pid: terminated.append(pid) or True)
    monkeypatch.setattr(
        backend_run,
        "_terminate_matching_repo_processes",
        lambda: repo_cleanup_called.append(True),
    )
    monkeypatch.setattr(backend_run, "_wait_for_port_release", lambda port, timeout=3.0: True)
    monkeypatch.setattr(backend_run, "_is_port_bound", lambda port=None, timeout=0.5: False)

    ok, active_pid = backend_run.ensure_single_instance_or_restart(port=18090, open_browser=False)

    assert ok is True
    assert active_pid == os.getpid()
    assert terminated == [55555]
    assert repo_cleanup_called == [True]
    assert pid_file.read_text().strip() == str(os.getpid())
    meta = json.loads(meta_file.read_text())
    assert meta["pid"] == os.getpid()
    assert meta["port"] == 18090

    backend_run.release_pid_lock()
    assert not pid_file.exists()
    assert not meta_file.exists()


def test_stale_dead_pid_file_is_cleaned_up_and_launches(monkeypatch, tmp_path):
    _patch_paths(monkeypatch, tmp_path)
    pid_file = tmp_path / "tg_power_suite.pid"
    meta_file = tmp_path / "tg_power_suite.instance.json"
    pid_file.write_text("99999999")
    meta_file.write_text(json.dumps({"pid": 99999999, "port": 18091}))

    monkeypatch.setattr(backend_run, "PORT", 18091)
    monkeypatch.setattr(backend_run, "get_running_pid", lambda: None)
    monkeypatch.setattr(backend_run, "_is_port_bound", lambda port=None, timeout=0.5: False)

    ok, active_pid = backend_run.ensure_single_instance_or_restart(port=18091, open_browser=False)

    assert ok is True
    assert active_pid == os.getpid()
    assert pid_file.read_text().strip() == str(os.getpid())
    assert json.loads(meta_file.read_text())["pid"] == os.getpid()

    backend_run.release_pid_lock()
    assert not pid_file.exists()
    assert not meta_file.exists()


def test_fresh_launch_waits_for_health_then_opens_dashboard(monkeypatch):
    calls = []
    outcomes = iter([(False, "connection refused"), (False, "starting"), (True, "ok")])

    def _fake_probe(port=None, timeout=1.5):
        calls.append(port)
        return next(outcomes)

    opened = []
    monkeypatch.setattr(backend_run, "probe_instance_health", _fake_probe)
    monkeypatch.setattr(backend_run, "open_dashboard_browser", lambda url: opened.append(url) or True)

    result = backend_run.wait_for_health_and_open_browser(
        "http://localhost:18092",
        port=18092,
        timeout=5.0,
        interval=0.01,
    )

    assert result is True
    assert calls == [18092, 18092, 18092]
    assert opened == ["http://localhost:18092"]


def test_wait_for_health_stops_when_event_set(monkeypatch):
    stop_event = threading.Event()
    stop_event.set()
    opened = []
    monkeypatch.setattr(backend_run, "open_dashboard_browser", lambda url: opened.append(url) or True)

    result = backend_run.wait_for_health_and_open_browser(
        "http://localhost:18093",
        port=18093,
        timeout=2.0,
        interval=0.01,
        stop_event=stop_event,
    )
    assert result is False
    assert opened == []


def test_run_server_fresh_launch_starts_browser_opener_thread(monkeypatch, tmp_path):
    _patch_paths(monkeypatch, tmp_path)
    monkeypatch.delenv("TG_TEST_MODE", raising=False)
    # keep unit test from running alembic migrations (fileConfig disables existing loggers)
    monkeypatch.setattr(backend_run, "ROOT_DIR", tmp_path)
    monkeypatch.setattr(backend_run, "PORT", 18094)
    monkeypatch.setattr(backend_run, "setup_file_logging", lambda: None)
    monkeypatch.setattr(
        backend_run,
        "ensure_single_instance_or_restart",
        lambda port=None, open_browser=False: (True, os.getpid()),
    )
    monkeypatch.setattr(backend_run, "release_pid_lock", lambda: None)

    opened = []
    monkeypatch.setattr(backend_run, "probe_instance_health", lambda port=None, timeout=1.5: (True, "ok"))
    monkeypatch.setattr(backend_run, "open_dashboard_browser", lambda url: opened.append(url) or True)

    def _fake_uvicorn_run(*args, **kwargs):
        # give daemon thread a brief moment to complete the mocked health poll
        for _ in range(50):
            if opened:
                break
            threading.Event().wait(0.01)

    with patch.object(backend_run.uvicorn, "run", side_effect=_fake_uvicorn_run):
        backend_run.run_server(enable_tray=False, open_browser=True)

    assert opened == ["http://localhost:18094"]


def test_should_open_browser_matrix():
    assert backend_run.should_open_browser(argv=["--no-browser"], env={"DISPLAY": ":0"}, platform="linux") is False
    assert backend_run.should_open_browser(argv=["--open-browser"], env={"CI": "true"}, platform="linux") is True
    assert backend_run.should_open_browser(argv=[], env={"AUTO_OPEN_BROWSER": "0"}, platform="darwin") is False
    assert backend_run.should_open_browser(argv=[], env={"AUTO_OPEN_BROWSER": "true"}, platform="linux") is True
    assert backend_run.should_open_browser(argv=[], env={"TG_TEST_MODE": "1"}, platform="win32") is False
    assert backend_run.should_open_browser(argv=[], env={"CI": "1"}, platform="darwin") is False
    assert backend_run.should_open_browser(argv=[], env={}, platform="win32") is True
    assert backend_run.should_open_browser(argv=[], env={}, platform="darwin") is True
    assert backend_run.should_open_browser(argv=[], env={}, platform="linux") is False
    assert backend_run.should_open_browser(argv=[], env={"WAYLAND_DISPLAY": "wayland-0"}, platform="linux") is True


def test_terminate_process_escalates_posix_and_windows(monkeypatch):
    # posix: SIGTERM then SIGKILL escalation
    monkeypatch.setattr(backend_run.sys, "platform", "linux")
    signals_sent = []
    clock = {"now": 0.0}

    def _fake_monotonic():
        return clock["now"]

    def _fake_sleep(s):
        clock["now"] += s

    alive_checks = iter([True, True, True, False])
    monkeypatch.setattr(backend_run.time, "monotonic", _fake_monotonic)
    monkeypatch.setattr(backend_run.time, "sleep", _fake_sleep)
    monkeypatch.setattr(backend_run, "is_pid_alive", lambda pid: next(alive_checks, False))
    monkeypatch.setattr(backend_run.os, "kill", lambda pid, sig: signals_sent.append((pid, sig)))

    assert backend_run.terminate_process(7777, graceful_timeout=0.2) is True
    assert signals_sent == [(7777, signal.SIGTERM), (7777, signal.SIGKILL)]

    # windows: taskkill then taskkill /F
    monkeypatch.setattr(backend_run.sys, "platform", "win32")
    commands = []
    clock["now"] = 0.0
    win_alive = iter([True, True, True, False])
    monkeypatch.setattr(backend_run, "is_pid_alive", lambda pid: next(win_alive, False))
    monkeypatch.setattr(
        backend_run.subprocess,
        "run",
        lambda cmd, **kwargs: commands.append(cmd) or MagicMock(spec=subprocess.CompletedProcess),
    )

    assert backend_run.terminate_process(8888, graceful_timeout=0.2) is True
    assert commands == [["taskkill", "/PID", "8888"], ["taskkill", "/F", "/PID", "8888"]]
