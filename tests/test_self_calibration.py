"""No serial devices, GPIO, ROS or physical motion in these tests."""
from types import SimpleNamespace
import threading
import time

import numpy as np
import pytest

from dobot_vision import calibration
from dobot_vision.__main__ import command_reply
from dobot_vision.cycle import Cycle
from dobot_vision.station import Station
from test_pipeline import vision_settings, station_settings, frame


class VirtualArm:
    def __init__(self, station):
        self.station = station
        self.pose = station.observe.copy()
        self.moves = []
        self.stops = 0
        self.queue_status = None

    def sample(self):
        return self.pose.copy(), self.station.inverse(self.pose)

    def status(self):
        pose, joints = self.sample()
        return dict(connected=True, tcp=pose.tolist(), joints=joints.tolist(), device_serial="virtual",
                    firmware="fixture", alarm_active=False, alarm_bits="00"*16, suction=False)

    def move(self, station, destination, check, *, pose_guard):
        pose_guard(self.pose, True)
        pose_guard(destination, False)
        station.check_segment(self.pose, destination, check)
        check()
        self.pose = destination.copy()
        self.moves.append(self.pose.tolist())
        self.queue_status = dict(requested="1", current="1", arrived=True)

    def stop(self):
        self.stops += 1

    def prepare(self, station, check):
        check()

    def verified_pose(self, station):
        return self.pose.copy()

    def tool_bias(self):
        return [0.,0.,0.]

    def require_suction_off(self):
        pass

    def alarms(self):
        pass

    def close(self):
        pass


@pytest.fixture
def virtual(tmp_path):
    values = station_settings(tmp_path)
    values.update(robot_serial="virtual", robot_firmware="fixture", robot_model_sha256="a"*64,
                  kinematics_mm=[135,147,0,0], jacobian_probe_mm=2, stop_verified=True,
                  joint_2_minus_3_limits_deg=[-70,70], verified_tool_bias_mm=[0.,0.,0.],
                  measured_table_z_mm=-138, assembly_drop_mm=76, table_clearance_mm=10,
                  observe_pose_mm_deg=[190,0,60,0])
    bounds = [[150,230],[-20,20],[25,100]]
    poses = [[215,0,60,0],[190,0,35,0],[170,0,60,0]]
    values["calibration_routes"] = dict(independent_round_trips_verified=True, acceptance_id="simulation-only",
        profile_sha256=calibration.digest(values), route_sha256=calibration.digest([bounds,poses]),
        bounds_mm=bounds, poses_mm_deg=poses)
    station = Station(values)
    station.model_guard = SimpleNamespace(check=lambda points,joints,monitor,timeout,**options: monitor())
    station.feedback = lambda: False
    arm = VirtualArm(station)
    image = frame()
    camera = SimpleNamespace(settings={"max_age_s": .4}, rgb=image, rgbd=None, error="", fresh=lambda x: x is image)
    c = Cycle(camera, vision_settings(), station, "", driver=lambda port: arm, write_station=lambda _:None)
    c.taught_colors = {"target": vision_settings()["lab"]}
    c.select_color("target", saved=True)
    c.observer_reset.clear()
    c.vision_snapshot = image, dict(target_id=1, color_stable=True)
    c.serial_reader = arm
    c.robot = arm.status()
    c.robot_updated = time.monotonic()
    c.robot_still_since = time.monotonic()-1
    c.collect_stationary_frame()
    c.calibration_draft = lambda: {"motion":values}
    return c, arm


def test_isolated_simulation():
    result = calibration.simulation()
    assert result["stage"] == "COMPLETE" and result["source"] == "SIMULATION"
    assert result["evidence"]["joint_rank"] == 2 and result["evidence"]["table_z_delta_mm"] == 0
    assert not {"records","token","poses"}.intersection(result)


def test_round_trip_and_review(virtual):
    c, arm = virtual
    plan = c.calibration_preview(c.calibration_draft())
    assert plan["stage"] == "WAIT_FOR_AUTHORIZATION", plan
    assert len(plan["poses"]) == 2 and not arm.moves
    assert command_reply(c,"auto-calibrate",dict(confirmed=True,plan_token=plan["token"]))["accepted"]
    command, args = c.commands.get_nowait()
    assert command == "motion"
    c.start(*args)
    assert c.phase == "IDLE" and c.arm is None and arm.stops == 1
    assert len(arm.moves) == 4 and arm.moves[-1] == plan["origin"]
    run = c.calibration_run
    assert run["progress"] == 100 and run["stage"] == "REVIEW_REQUIRED"
    assert run["evidence"]["status"] == "MATCHED" and run["evidence"]["joint_rank"] == 2
    assert run["evidence"]["max_joint_error_deg"] < .001 and c.jacobian_candidate is None
    assert len(run["records"]) == 3 and run["records"][1]["motion_completion"] == "ARRIVED"
    draft = dict(c.calibration_draft(), calibration_evidence=run)
    reuse = calibration.plan(c.station, draft, (), arm.status(), arm.tool_bias(), True)
    assert reuse["minimum_additional"] == 0 and not reuse["poses"] and "token" not in reuse


@pytest.mark.parametrize("condition", ["alarm","disconnected","stale","safety","route","workspace","stop","monitor","authorization","changed"])
def test_no_start(virtual, condition):
    c, arm = virtual
    token = c.calibration_preview(c.calibration_draft())["token"]
    if condition == "alarm":
        c.robot["alarm_active"] = True
    elif condition == "disconnected":
        c.robot["connected"] = False
    elif condition == "stale":
        c.robot_updated -= 2
    elif condition == "safety":
        c.station.feedback = lambda: (_ for _ in ()).throw(RuntimeError("No physical provider"))
    elif condition == "route":
        c.station.values.pop("calibration_routes")
    elif condition == "workspace":
        c.station.workspace[0,1] = 200
    elif condition == "stop":
        c.stop_unconfirmed = True
    elif condition == "monitor":
        c.monitor_only = True
    elif condition == "authorization":
        c.direct = SimpleNamespace(allows_grant=lambda _: False)
    else:
        c.station.values["calibration_routes"]["poses_mm_deg"][0][0] += 1
    assert not command_reply(c,"auto-calibrate",dict(confirmed=True,plan_token=token))["accepted"]
    assert not arm.moves and c.commands.empty()


@pytest.mark.parametrize("condition", ["alarm","usb","cancel","stop","path","queue"])
def test_cycle_fault_or_cancellation(virtual,condition):
    c, arm = virtual
    token = c.calibration_preview(c.calibration_draft())["token"]
    c.request_start("calibrate",plan_token=token)

    def fail():
        if condition == "cancel":
            c.cancel.set()
        elif condition == "alarm":
            raise RuntimeError("Native alarm")
        else:
            raise OSError("USB lost")

    if condition == "path":
        c.station.model_guard.check = lambda *args: fail()
    elif condition == "queue":
        original = arm.move
        def incomplete(*args, **kwargs):
            original(*args, **kwargs)
            arm.queue_status["arrived"] = False
        arm.move = incomplete
    else:
        arm.alarms = fail
    if condition == "stop":
        arm.stop = fail
    worker = threading.Thread(target=c.run)
    worker.start()
    try:
        deadline = time.monotonic()+4
        while "ended_at_s" not in c.calibration_run and time.monotonic() < deadline:
            time.sleep(.02)
        assert c.calibration_run["stage"] == ("IDLE" if condition=="cancel" else
            "STOP_UNCONFIRMED" if condition=="stop" else "FAULT")
        assert c.stop_unconfirmed == (condition=="stop")
        assert len(arm.moves) == (0 if condition=="path" else 1)
        assert c.arm is None and c.commands.empty()
        assert c.phase == ("IDLE" if condition=="cancel" else "FAULT")
    finally:
        c.shutdown.set()
        worker.join(5)


def test_reject_bad_saved_records(virtual):
    c, arm = virtual
    row = c.frame_records[0]
    broken = [dict(row,**change) for change in (
        dict(device_serial="other"), dict(tcp=[1]), dict(alarm_bits=None), dict(source="SIMULATION"),
        dict(received_at_s=None), dict(tool_bias_mm=[1,0,0]))]
    rows,reasons = calibration.select_records({"calibration_evidence":{"records":broken}},(),c.robot,c.tool_bias_mm)
    assert not rows and len(reasons)==6
