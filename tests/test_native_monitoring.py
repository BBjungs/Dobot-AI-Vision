"""Serial and motion doubles only. Never open a device or publish hardware feedback."""
import struct
import time
from types import SimpleNamespace

import numpy as np
import pytest

from dobot_vision.cycle import Cycle
from dobot_vision.magician import Magician, ProtocolError
from dobot_vision.station import Station
from test_pipeline import vision_settings, station_settings


def worker(tmp_path):
    camera = SimpleNamespace(settings={"max_age_s": .4}, rgb=None, rgbd=None, fresh=lambda _: False)
    return Cycle(camera, vision_settings(), None, "No accepted station",
                 stop_marker=tmp_path / "motion-pending.local")


def test_alarm_bits_and_suction_command_only():
    arm = Magician.__new__(Magician)
    arm.identity = {"firmware": "test"}
    arm.io = SimpleNamespace(port="test", baudrate=115200)
    replies = {10: bytes(32), 20: b"\x81" + bytes(14) + b"\x80", 62: b"\x01\x01"}
    calls = []

    def read(command, size):
        calls.append(command)
        assert size == len(replies[command])
        return replies[command]

    arm.exchange = read
    result = arm.status()
    assert calls == [10, 20, 62]
    assert result["alarm_bit_indices"] == [0, 7, 127] and result["alarm_active"]
    assert result["suction"] and "vacuum" not in result
    with pytest.raises(RuntimeError, match="Dobot alarms"):
        arm.alarms()


@pytest.mark.parametrize("failure", ["timeout", "usb"])
def test_failed_alarm_read_revokes_status(tmp_path, failure):
    cycle = worker(tmp_path)
    arm = Magician.__new__(Magician)
    arm.read_only = True
    arm.buffer = bytearray()
    arm.close = lambda: None
    arm.serial_settings = lambda: {}
    arm.sample = lambda: (np.zeros(4), np.zeros(4))

    def read(_):
        if failure == "usb":
            raise OSError("USB disconnected")
        time.sleep(.01)
        return b""

    arm.io = SimpleNamespace(write=len, in_waiting=0, read=read)
    cycle.serial_reader = arm
    cycle.poll_robot()
    assert arm.last_exchange["command_id"] == 20
    assert arm.last_exchange["result"] == ("rx_error" if failure == "usb" else "no_rx")
    assert cycle.phase == "FAULT" and not cycle.robot["connected"]
    assert cycle.start_blocker("track")


def test_monitor_without_provider_and_alarm_latch(tmp_path, monkeypatch):
    for key in ("DOBOT_VISION_INTERLOCK_GPIO", "DOBOT_VISION_INTERLOCK_FILE"):
        monkeypatch.delenv(key, raising=False)
    cycle = worker(tmp_path)
    robot = dict(connected=True, tcp=[0]*4, joints=[0]*4, suction=False, alarm_active=False)
    cycle.serial_reader = SimpleNamespace(status=lambda: robot.copy(), serial_settings=lambda: {}, last_exchange={})
    cycle.poll_robot()
    assert not cycle.robot_blocker(cycle.robot)
    assert "No accepted station" in cycle.start_blockers("track")
    cycle.robot_updated -= 2
    assert "Fresh TCP" in cycle.robot_blocker(cycle.robot)
    robot.update(alarm_active=True, alarm_bits="01" + "00"*15)
    cycle.poll_robot()
    robot.update(alarm_active=False, alarm_bits="00"*16)
    cycle.poll_robot()
    assert cycle.phase == "FAULT" and "Dobot alarms" in cycle.start_blocker("track")


@pytest.mark.parametrize("failed", [True, False])
def test_restart_stop_latch(tmp_path, failed):
    cycle = worker(tmp_path)
    cycle.mark_motion_pending()
    assert worker(tmp_path).stop_unconfirmed

    def stop():
        if failed:
            raise ProtocolError("stop timeout")

    cycle.arm = SimpleNamespace(stop=stop, close=lambda: None, sample=lambda: (np.zeros(4), np.zeros(4)))
    cycle.halt("Operator stop", False)
    restarted = worker(tmp_path)
    assert restarted.stop_unconfirmed is failed
    if failed:
        with pytest.raises(RuntimeError, match="unconfirmed"):
            restarted.request_start("track")


def test_queue_matches_pose_and_preserves_uint64(tmp_path):
    station = Station(station_settings(tmp_path))
    arm = Magician.__new__(Magician)
    arm.verified_pose = lambda _: station.observe
    index = 2**63 + 9
    results = iter([index, index-1, index])
    arm.exchange = lambda cmd, *args, **kwargs: bytes(16) if cmd == 20 else struct.pack("<Q", next(results))
    arm.move(station, station.observe, lambda: None)
    assert arm.queue_status == dict(requested=str(index), current=str(index), arrived=True)


def test_unknown_alarm_or_bad_joints_reject_start(tmp_path):
    cycle = worker(tmp_path)
    station = Station(station_settings(tmp_path))
    cycle.configure_controller(station)
    cycle.robot_updated = time.monotonic()
    cycle.serial_reader = object()
    cycle.robot = dict(connected=True, tcp=station.observe.tolist(), suction=False,
                       joints=station.inverse(station.observe).tolist())
    assert "Dobot alarm status unavailable" in cycle.start_blockers("track")
    cycle.robot.update(alarm_active=False, joints=[0])
    assert "Joint limit" in cycle.start_blockers("track")


def test_alarm_prevents_suction_command(tmp_path):
    cycle = worker(tmp_path)
    calls = []

    def alarm():
        raise RuntimeError("Dobot alarms")

    cycle.arm = SimpleNamespace(alarms=alarm, suction=calls.append)
    with pytest.raises(RuntimeError, match="Dobot alarms"):
        cycle.vacuum(True)
    assert not calls


def test_active_link_failure_attempts_stop_even_during_cancel(tmp_path):
    cycle = worker(tmp_path)
    cycle.mark_motion_pending()
    events = []

    def communication_lost():
        cycle.cancel.set()
        raise ProtocolError("link failed")

    def stop():
        events.append("stop")
        raise ProtocolError("USB offline")

    def close():
        events.append("close")
        cycle.shutdown.set()

    cycle.check = communication_lost
    cycle.arm = SimpleNamespace(stop=stop, close=close)
    cycle.run()
    assert events == ["stop", "close"]
    assert cycle.phase == "FAULT" and cycle.stop_unconfirmed
    assert "link failed" in cycle.fault_reason and worker(tmp_path).stop_unconfirmed


@pytest.mark.parametrize("failure", ["alarm", "timeout"])
def test_diagnostic_alarm_fault_survives_next_clear_poll(tmp_path, failure):
    cycle = worker(tmp_path)
    arm = Magician.__new__(Magician)
    arm.identity = {}
    arm.io = SimpleNamespace(port="test", baudrate=115200)
    arm.serial_settings = lambda: {}
    reads = []

    def exchange(command, size=None):
        arm.last_exchange = {"command_id": command, "result": "ok"}
        if command == 20:
            reads.append(command)
            if len(reads) == 1:
                if failure == "timeout":
                    arm.last_exchange["result"] = "no_rx"
                    raise ProtocolError("Dobot command 20 timed out")
                return bytes([1]) + bytes(15)
        return bytes(size or 3)

    arm.exchange = exchange
    cycle.serial_reader = arm
    cycle.test_serial()
    assert reads == [20, 20] and cycle.robot["alarm_active"] is False
    assert cycle.phase == "FAULT"
    assert ("timed out" if failure == "timeout" else "Dobot alarms") in cycle.fault_reason
    assert cycle.fault_reason in cycle.start_blockers("track")
    assert cycle.serial_diagnostics["checks"]["alarms"]["command_id"] == 20


@pytest.mark.parametrize("action", ["prepare", "move"])
@pytest.mark.parametrize("fault", ["alarm", "timeout", "interlock"])
def test_final_command_checks_after_setup_or_path_validation(tmp_path, action, fault):
    station = Station(station_settings(tmp_path))
    arm = Magician.__new__(Magician)
    arm.verified_pose = lambda _: station.observe
    settings = {}
    events = []

    def exchange(cmd, control=0, payload=b"", size=None):
        events.append(cmd)
        if cmd == 20:
            assert size == 16
            if fault == "timeout":
                raise ProtocolError("alarm timeout")
            return bytes([1 if fault == "alarm" else 0]) + bytes(15)
        assert cmd in (242, 245, 81, 83)
        if control:
            settings[cmd] = payload
            return b""
        return settings[cmd]

    def check():
        if 20 in events:
            raise RuntimeError("interlock opened")

    arm.exchange = exchange
    expected = {"alarm": "Dobot alarms", "timeout": "alarm timeout", "interlock": "interlock opened"}
    with pytest.raises((RuntimeError, ProtocolError), match=expected[fault]):
        if action == "prepare":
            arm.prepare(station, check)
        else:
            arm.move(station, station.observe, check)
    assert events[-1] == 20
    assert 240 not in events and 84 not in events
