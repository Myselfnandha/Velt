import copy
import io
import logging
import sys
from unittest.mock import patch

import uvicorn
import uvicorn.config

import run as backend_run


def _close_replaced_streams(orig_out, orig_err):
    for orig, name in ((orig_out, "stdout"), (orig_err, "stderr")):
        current = getattr(sys, name, None)
        if current is not None and current is not orig:
            try:
                current.close()
            except Exception:
                pass


def test_ensure_stdio_streams_and_uvicorn_configure_logging(monkeypatch):
    orig_out, orig_err = sys.stdout, sys.stderr
    root_logger = logging.getLogger()
    orig_root_handlers = list(root_logger.handlers)
    orig_uvicorn_handlers = {
        name: list(logging.getLogger(name).handlers)
        for name in ("uvicorn", "uvicorn.error", "uvicorn.access")
    }

    monkeypatch.setattr(sys, "stdout", None)
    monkeypatch.setattr(sys, "stderr", None)

    try:
        assert backend_run._stdio_supports_colors() is False

        backend_run._ensure_stdio_streams()

        assert sys.stdout is not None
        assert sys.stderr is not None
        assert sys.stdout.writable()
        assert sys.stderr.writable()
        assert sys.stdout.isatty() is False
        assert sys.stderr.isatty() is False
        assert backend_run._stdio_supports_colors() is False

        log_config = copy.deepcopy(uvicorn.config.LOGGING_CONFIG)
        cfg = uvicorn.Config(
            app="app.main:socket_app",
            log_config=log_config,
            use_colors=backend_run._stdio_supports_colors(),
        )
        cfg.configure_logging()

        assert log_config["formatters"]["default"]["use_colors"] is False
        assert log_config["formatters"]["access"]["use_colors"] is False
        sys.stdout.write("probe\n")
        sys.stderr.write("probe\n")
    finally:
        _close_replaced_streams(orig_out, orig_err)
        root_logger.handlers[:] = orig_root_handlers
        for name, handlers in orig_uvicorn_handlers.items():
            logging.getLogger(name).handlers[:] = handlers


def test_ensure_stdio_streams_falls_back_to_stringio(monkeypatch):
    orig_out, orig_err = sys.stdout, sys.stderr
    monkeypatch.setattr(sys, "stdout", None)
    monkeypatch.setattr(sys, "stderr", None)

    def _fail_open(*args, **kwargs):
        raise OSError("devnull unavailable")

    monkeypatch.setattr("builtins.open", _fail_open)

    try:
        backend_run._ensure_stdio_streams()
        assert isinstance(sys.stdout, io.StringIO)
        assert isinstance(sys.stderr, io.StringIO)
        assert backend_run._stdio_supports_colors() is False
    finally:
        _close_replaced_streams(orig_out, orig_err)


def test_setup_file_logging_handles_none_stdio(monkeypatch, tmp_path):
    orig_out, orig_err = sys.stdout, sys.stderr
    root_logger = logging.getLogger()
    orig_root_handlers = list(root_logger.handlers)
    orig_root_level = root_logger.level
    root_logger.handlers.clear()

    monkeypatch.setattr(backend_run, "DATA_DIR", tmp_path)
    monkeypatch.setattr(backend_run, "LOG_FILE", tmp_path / "test.log")
    monkeypatch.setattr(sys, "stdout", None)
    monkeypatch.setattr(sys, "stderr", None)

    try:
        backend_run.setup_file_logging()
        assert sys.stdout is not None
        assert sys.stderr is not None
        logging.getLogger("test.windowed").info("hello windowed")
        assert (tmp_path / "test.log").exists()
    finally:
        for handler in list(root_logger.handlers):
            if handler not in orig_root_handlers:
                try:
                    handler.close()
                except Exception:
                    pass
        root_logger.handlers[:] = orig_root_handlers
        root_logger.setLevel(orig_root_level)
        _close_replaced_streams(orig_out, orig_err)


def test_run_server_passes_use_colors_false_when_stdio_missing(monkeypatch):
    orig_out, orig_err = sys.stdout, sys.stderr
    monkeypatch.setenv("TG_TEST_MODE", "1")
    monkeypatch.setattr(sys, "stdout", None)
    monkeypatch.setattr(sys, "stderr", None)
    monkeypatch.setattr(backend_run, "acquire_pid_lock", lambda: (True, 12345))
    monkeypatch.setattr(backend_run, "release_pid_lock", lambda: None)
    monkeypatch.setattr(backend_run, "setup_file_logging", lambda: None)

    try:
        with patch.object(backend_run.uvicorn, "run") as mock_uvicorn_run:
            backend_run.run_server(enable_tray=False)
            assert mock_uvicorn_run.called
            kwargs = mock_uvicorn_run.call_args.kwargs
            assert kwargs["use_colors"] is False
    finally:
        _close_replaced_streams(orig_out, orig_err)
