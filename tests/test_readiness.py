"""Isolated synthetic fixtures only. No runtime station or USB access."""
import json
import subprocess
import sys
import time

import numpy as np
import pytest

from dobot_vision.station import Station
from dobot_vision.vision import Tracker, fit_image_jacobian
from test_native_monitoring import worker
from test_pipeline import frame, station_settings, vision_settings


def test_dry_run_without_driver_or_robodk():
    result = subprocess.check_output([sys.executable, '-c', '''
import sys,json
for key in ("serial","robodk","dobot_vision.magician","dobot_vision.cycle"):
    sys.modules[key] = None
from dobot_vision.dry_run import exercise
print(json.dumps(exercise()))'''], text=True)
    report = json.loads(result)
    assert report['source'] == 'SIMULATION' and report['mesh_collision'] == 'NOT TESTED'
    assert report['samples'] == 69 and report['max_step_mm'] <= 2 and report['point_plane_gap_mm'] > 0
    assert report['fk_error_mm'] < 1e-6 and report['final_error_px'] < 1
    assert not {'token', 'records', 'verified'} & report.keys()


@pytest.mark.parametrize('joints', [[0]*3, [0]*5, [0, 0, float('nan'), 0]])
def test_bad_feedback_before_commissioning(tmp_path, joints):
    c = worker(tmp_path)
    c.camera.error = "No RGB-D"
    c.robot_updated = time.monotonic()
    assert c.robot_blocker(dict(connected=True, tcp=[0]*4, joints=joints, alarm_active=False, suction=False))
    with pytest.raises(RuntimeError):
        Station(station_settings(tmp_path)).check_joints(joints)


@pytest.mark.parametrize('key,value', [('velocity_mm_s',0),('acceleration_mm_s2',-1),('move_timeout_s',0),
                                       ('tracking_step_mm',46),('acceleration_ratio_percent',101)])
def test_invalid_motion_limits(tmp_path, key, value):
    with pytest.raises(ValueError):
        Station({**station_settings(tmp_path), key: value})


def test_workspace_and_segments(tmp_path):
    station = Station(station_settings(tmp_path))
    with pytest.raises(RuntimeError, match='workspace'):
        station.check_pose([300, 0, 110, 0])
    with pytest.raises(RuntimeError, match='segment'):
        station.check_segment(station.observe, station.observe + [46,0,0,0])


def test_stale_samples_and_operator_report_are_not_authority(tmp_path):
    c = worker(tmp_path)
    c.camera.error = "No RGB-D"
    c.robot = dict(connected=True,tcp=[0]*4,joints=[0]*4,alarm_active=False,suction=False)
    c.robot_updated = time.monotonic()-2
    c.frame_records = (dict(received_at_s=time.time(), joints=[0]*4),)
    c.tool_bias_mm = [0]*3
    s = c.status()
    assert s['operator_report']['source']=='OPERATOR_REPORTED'
    assert s['frame_sample_count']==0 and s['tool_bias_mm'] is None
    assert s['physical_safety']=='NOT READY' and not s['station_checks']['interlock']
    with pytest.raises(RuntimeError):
        c.request_start('track')
    assert c.commands.empty() and not c.arm


def test_feedback_deduplicated_only_for_status(tmp_path):
    c = worker(tmp_path)
    c.camera.error = "No RGB-D"
    c.configure_controller(Station(station_settings(tmp_path)))
    calls = []
    def deny(require_vacuum):
        calls.append(require_vacuum)
        raise RuntimeError('denied')
    c.station.motion_feedback = deny
    s = c.status()
    assert calls == [False,True]
    assert all('denied' in s[k] for k in ('tracking_blockers','grab_blockers','jacobian_blockers'))
    c.start_blockers('track')
    assert calls == [False,True,False]


def test_pid_snapshot_cleared_on_color_change(tmp_path):
    c = worker(tmp_path)
    c.camera.error = "No RGB-D"
    c.camera.rgb = frame()
    c.camera.fresh = lambda f: f is not None
    c.vision_snapshot = c.camera.rgb, dict(target_id=2,color_stable=True,tracking_preview=dict(output=[1,1]))
    c.reset_tracking()
    state = c.status()
    assert state['target_id'] is None and state['tracking_preview']['output'] is None


def test_tracker_loss_and_reacquisition():
    t = Tracker(vision_settings())
    assert t.detect(frame().bgr) is not None
    assert t.detect(np.zeros_like(frame().bgr)) is None and t.previous is None
    assert t.detect(frame().bgr) is not None


def test_malformed_jacobian():
    with pytest.raises(ValueError, match='XYZ'):
        fit_image_jacobian([dict(delta_tcp_mm=[1,2], delta_pixel=[1,2])]*8)


def test_old_target_denied_even_when_camera_stream_continues(tmp_path):
    c = worker(tmp_path)
    c.check = lambda: None
    c.active_target_id = 1
    c.vision_snapshot = frame(), dict(target_id=1)
    c.camera.rgb = frame(captured=20)
    c.camera.fresh = lambda f: f is c.camera.rgb
    with pytest.raises(RuntimeError, match='Target lock'):
        c.check_follow()


def test_unexpected_motion_during_validation(tmp_path):
    from dobot_vision.magician import Magician
    station = Station(station_settings(tmp_path))
    station.model_guard = type('Guard', (), {'check': lambda *_: None})()
    samples = iter([station.observe, station.observe + [1.,0.,0.,0.]])
    arm = Magician.__new__(Magician)
    arm.verified_pose = lambda _: next(samples)
    arm.exchange = lambda *a, **kw: pytest.fail("driver command")
    with pytest.raises(RuntimeError, match='pose changed'):
        arm.move(station, station.observe, lambda: None)


def test_watchdog_and_poll_sequence(tmp_path):
    from types import SimpleNamespace
    c = worker(tmp_path)
    c.serial_reader = SimpleNamespace(status=lambda: dict(tcp=[0]*4, joints=[0]*4, connected=True,
                                     alarm_active=False, suction=False), serial_settings=dict,
                                     last_exchange={}, close=lambda: None)
    c.poll_robot()
    assert c.serial_diagnostics['poll']['ok']
    c.serial_reader.status = lambda: time.sleep(1.01) or {}
    c.poll_robot()
    assert c.phase == 'FAULT' and not c.robot['connected']
    assert c.serial_diagnostics['poll']['seq'] == 2 and not c.serial_diagnostics['poll']['ok']


def test_camera_timeout_denies_idle_transition(tmp_path):
    c = worker(tmp_path)
    c.configure_controller(Station(station_settings(tmp_path)))
    c.mode = 'track'
    c.station.motion_feedback = lambda **kwargs: False
    c.camera.rgb = frame()
    with pytest.raises(RuntimeError, match="Fresh imagery"):
        c.check()
    assert c.arm is None and c.commands.empty()


def test_motion_deadline_with_stuck_virtual_queue(tmp_path):
    import struct
    from dobot_vision.magician import Magician
    station = Station({**station_settings(tmp_path), 'move_timeout_s': .03})
    arm = Magician.__new__(Magician)
    arm.verified_pose = lambda _: station.observe
    replies = {20: bytes(16), 84: struct.pack('<Q', 3), 246: struct.pack('<Q', 2)}
    arm.exchange = lambda command, *a, **kw: replies[command]
    with pytest.raises(RuntimeError, match='did not complete'):
        arm.move(station, station.observe, lambda: None)
    assert not arm.queue_status['arrived']
