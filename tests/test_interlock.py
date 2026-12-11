"""Tests for the hardware publication contract. GPIO reads here are test doubles only."""
import json
import os
import time

import pytest

from dobot_vision.interlock import SETTING, configured_input, live_feedback_path, publish_once
from dobot_vision.station import Station
from test_pipeline import station_settings


@pytest.mark.parametrize("polarity,level,permit", [
    ("high", 1, True), ("high", 0, False), ("low", 0, True), ("low", 1, False),
])
def test_gpio_provider_uses_actual_read_and_configured_polarity(tmp_path, monkeypatch, polarity, level, permit):
    monkeypatch.setenv(SETTING, f"/dev/gpiochip1:12:{polarity}")
    monkeypatch.setenv("RUNTIME_DIRECTORY", str(tmp_path))
    chip, offset, active, path = configured_input()
    assert live_feedback_path(.25) is None
    assert publish_once(path, (chip, offset, active), lambda: level)
    state = json.loads(path.read_text())
    assert state["permit"] is permit and "vacuum" not in state
    assert live_feedback_path(.25) == str(path)
    station = Station({**station_settings(tmp_path), "feedback_path": str(path), "feedback_max_age_s": .25})
    if permit:
        assert station.check_interlock()["permit"] is True
        with pytest.raises(RuntimeError, match="vacuum feedback"):
            station.feedback()
    else:
        with pytest.raises(RuntimeError, match="interlock is open"):
            station.check_interlock()


@pytest.mark.parametrize("failure", ["lost", "read_error", "stale", "stopped"])
def test_gpio_provider_failures_revoke_permit(tmp_path, monkeypatch, failure):
    monkeypatch.setenv(SETTING, "/dev/gpiochip0:7:high")
    monkeypatch.setenv("RUNTIME_DIRECTORY", str(tmp_path))
    chip, offset, active, path = configured_input()
    assert publish_once(path, (chip, offset, active), lambda: 1)
    station = Station({**station_settings(tmp_path), "feedback_path": str(path), "feedback_max_age_s": .25})

    def disconnected():
        raise OSError("GPIO device disconnected")

    if failure in ("lost", "read_error"):
        assert not publish_once(path, (chip, offset, active),
                                disconnected if failure == "lost" else lambda: -1)
        assert json.loads(path.read_text())["permit"] is False
    elif failure == "stale":
        now = time.time()
        os.utime(path, (now - 1, now - 1))
    else:
        path.unlink()
    assert live_feedback_path(.25) is None
    with pytest.raises((RuntimeError, OSError)):
        station.check_interlock()


def test_mapping_requires_an_explicit_line_and_polarity(tmp_path):
    assert configured_input({}) is None
    with pytest.raises(ValueError):
        configured_input({SETTING: "/dev/gpiochip0:7", "RUNTIME_DIRECTORY": str(tmp_path)})
    assert configured_input({SETTING: "/dev/gpiochip0:7:high", "RUNTIME_DIRECTORY": str(tmp_path)})[-1] != (
        configured_input({SETTING: "/dev/gpiochip0:7:low", "RUNTIME_DIRECTORY": str(tmp_path)})[-1])
