"""Regression tests for bounded mobile runtime sentinel polling."""

import importlib
import subprocess
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest


@pytest.fixture
def mobile(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parent))
    return importlib.import_module("e2e_mobile")


@pytest.fixture
def clock(monkeypatch, mobile):
    state = SimpleNamespace(now=0.0)

    def sleep(seconds):
        state.now += seconds

    monkeypatch.setattr(mobile, "time", SimpleNamespace(monotonic=lambda: state.now, sleep=sleep))
    return state


def test_sentinel_returns_as_soon_as_expected(clock, mobile):
    read = Mock(return_value=" after\n")
    mobile.wait_for_sentinel(read, timeout=3)
    read.assert_called_once_with()
    assert clock.now == 0


@pytest.mark.parametrize("error", [OSError("file not ready"), subprocess.SubprocessError("adb")])
def test_sentinel_retries_transient_error(clock, mobile, error):
    read = Mock(side_effect=[error, "before", "after"])
    mobile.wait_for_sentinel(read, timeout=3)
    assert read.call_count == 3
    assert clock.now == 2


def test_timeout_preserves_latest_read_failure(clock, mobile):
    first = OSError("not ready")
    last = subprocess.CalledProcessError(1, ["adb", "shell"])
    read = Mock(side_effect=[first, last])
    with pytest.raises(AssertionError, match="sentinel absent or incorrect") as exc:
        mobile.wait_for_sentinel(read, timeout=2)
    assert exc.value.__cause__ is last
    assert read.call_count == 2
    assert clock.now == 2


def test_successful_wrong_read_clears_obsolete_error(clock, mobile):
    read = Mock(side_effect=[OSError("not ready"), "before"])
    with pytest.raises(AssertionError) as exc:
        mobile.wait_for_sentinel(read, timeout=2)
    assert exc.value.__cause__ is None
    assert clock.now == 2


def test_unexpected_error_is_not_swallowed(clock, mobile):
    read = Mock(side_effect=RuntimeError("unexpected failure"))
    with pytest.raises(RuntimeError, match="unexpected failure"):
        mobile.wait_for_sentinel(read, timeout=3)
    assert read.call_count == 1
    assert clock.now == 0


def test_zero_timeout_does_not_read(clock, mobile):
    read = Mock(return_value="after")
    with pytest.raises(AssertionError):
        mobile.wait_for_sentinel(read, timeout=0)
    read.assert_not_called()
