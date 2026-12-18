from types import SimpleNamespace
import time

import cv2
import numpy as np
import pytest

from dobot_vision.cycle import Cycle
from dobot_vision.commissioning import approved_candidate, GEOMETRY
from dobot_vision.magician import Magician, packet
from dobot_vision.reference import (apply_automatic_geometry, commissioning_envelope, estimate_plane, load_preset,
                                   load_installation, manufacturer_frame, manufacturer_frame_evidence, mounted_assembly_drop, payload_totals, reference_details,
                                   workspace_preview)
from dobot_vision.station import Station
from dobot_vision.vision import Stability, Tracker, deproject, fit_image_jacobian, measure_depth, sample_depth, to_robot


def vision_settings():
    return {"lab": [[100, 175, 170], [170, 240, 230]], "area_px": [50, 3000],
            "association_px": 22, "center_deadband_px": 4, "stability_s": .2,
            "stability_px": 2, "stability_depth_mm": 5, "depth_roi_px": 4,
            "depth_range_mm": [100, 900], "depth_valid_fraction": .7, "depth_surface_span_mm": 10}


def frame(x=80, measurement=200, captured=10):
    image = np.zeros((120, 160, 3), np.uint8)
    cv2.circle(image, (x, 60), 12, (0, 0, 255), -1)
    k = np.array([[100., 0, 80], [0, 100., 60], [0, 0, 1.]])
    return SimpleNamespace(bgr=image, depth_mm=np.full(image.shape[:2], measurement),
                           k=k, d=np.zeros(5), model="plumb_bob", optical_frame="test",
                           captured=captured, stamp=round(captured * 1e9))


def station_settings(tmp_path):
    return {
        "verified": True, "workspace_mm": [[120, 240], [-70, 70], [-30, 180]],
        "joint_limits_deg": [[-65, 65], [-5, 90], [-15, 90], [-70, 70]],
        "tool_from_camera": [[1, 0, 0, 0], [0, -1, 0, 0], [0, 0, -1, 80], [0, 0, 0, 1]],
        "pick_surface_z_mm": [-25, 0], "pick_xy_mm": [[160, 195], [-20, 20]],
        "place_pose_mm_deg": [170, 30, 10, 0], "observe_pose_mm_deg": [180, 0, 110, 0],
        "tracking_axes": [[1, 0], [0, 1], [0, 0]], "pid_gains": [[30, 1, 0], [30, 1, 0]],
        "kinematics_mm": [140, 140, 0, 0], "joint_map": [[1, 0], [-1, 90], [-1, 0], [1, 0]],
        "elbow_branch": -1,
        "tracking_step_mm": 5, "max_segment_mm": 45, "velocity_mm_s": 12,
        "acceleration_mm_s2": 30, "clearance_mm": 25, "move_timeout_s": 4,
        "feedback_max_age_s": .4, "model_tolerance_deg": 2, "cup_z_offset_mm": 0,
        "part_mass_g": 30, "tool_mass_g": 35, "payload_limit_g": 100,
        "feedback_path": str(tmp_path / "feedback.json"), "port": "/dev/serial/by-id/test",
        "camera_frame": "test",
    }


def test_commissioning_approval_requires_real_feedback_and_preserves_separate_pose_review(tmp_path):
    values = station_settings(tmp_path)
    model = Station(values)
    tracking_only = {key: value for key, value in values.items() if key not in GEOMETRY}
    camera_device = {"model": "Orbbec", "firmware": "test", "serial": "camera-test"}
    draft = {"motion": {**tracking_only, "verified": False},
             "observations": {"robot_serial": "magician-test", "robot_firmware": "3.7.0",
                              "camera_info": {"resolution": [160, 120]},
                              "camera_controls": {"device": camera_device}}}
    camera = SimpleNamespace(rgb=frame(), fresh=lambda view: view is not None,
                             controls=SimpleNamespace(status=lambda: {"device": camera_device}))
    cycle = SimpleNamespace(
        camera=camera, serial_reader=object(), station=None, settings={}, calibrated_lab=None, taught_colors={},
        poll_robot=lambda: None,
        robot={"alarm_active": False, "suction": False, "tcp": model.observe.tolist(), "joints": model.inverse(model.observe).tolist(),
               "device_serial": "magician-test", "firmware": "3.7.0", "port": values["port"]})
    evidence = {"source": "station_operator", "reviewed_at": "2026-12-11T14:00:00+00:00",
                "draft_sha256": "a" * 64, "tracking_without_vacuum": False}
    feedback = tmp_path / "feedback.json"
    feedback.write_text('{"permit": false, "vacuum": false}')
    with pytest.raises(RuntimeError, match="interlock is open"):
        approved_candidate(draft, cycle, safety_review=evidence)
    feedback.write_text('{"permit": true, "vacuum": false}')
    with pytest.raises(ValueError, match="Local station operator acceptance"):
        approved_candidate(draft, cycle)
    approved, lab = approved_candidate(draft, cycle, safety_review=evidence)
    assert approved.values["verified"] and approved.values["stop_verified"]
    assert approved.observe is None and approved.image_jacobian is None
    assert approved.grasp_error and lab is None
    assert draft["motion"]["verified"] is False

    cycle.station = approved
    feedback.write_text('{"permit": true, "vacuum": false}')
    reused, _ = approved_candidate(draft, cycle)
    assert reused.operator_safety == approved.operator_safety
    feedback.write_text('{"permit": false, "vacuum": false}')
    with pytest.raises(RuntimeError, match="interlock is open"):
        approved_candidate(draft, cycle)
    feedback.write_text('{"permit": true, "vacuum": false}')
    changed = {**draft, "motion": {**draft["motion"], "feedback_path": str(tmp_path / "replacement.json")}}
    with pytest.raises(ValueError, match="Local station operator acceptance"):
        approved_candidate(changed, cycle)

    # With recorded joints and a matching tool offset, the local review can reuse the pose.
    draft["observations"]["observation_candidate_joints_deg"] = cycle.robot["joints"]
    draft["observations"]["tool_bias_mm"] = [60, 0, -7]
    cycle.serial_reader = SimpleNamespace(tool_bias=lambda: [60, 0, -7])
    approved, _ = approved_candidate(draft, cycle, safety_review=evidence)
    assert approved.observe.tolist() == tracking_only["observe_pose_mm_deg"]
    assert approved.image_jacobian is None
    cycle.robot["tcp"] = [180.5, 0, 110, 0]
    with pytest.raises(RuntimeError, match="Return the arm to the saved observation pose"):
        approved_candidate(draft, cycle, safety_review=evidence)
    cycle.robot["tcp"] = model.observe.tolist()
    cycle.serial_reader = SimpleNamespace(tool_bias=lambda: [60, 0, 0])
    assert approved_candidate(draft, cycle, safety_review=evidence)[0].observe is None
    cycle.robot["device_serial"] = "different-dobot"
    with pytest.raises(RuntimeError, match="matching Dobot identity"):
        approved_candidate(draft, cycle, safety_review=evidence)


def test_tracking_continues_at_center_and_requires_contour_depth():
    settings = vision_settings()
    tracker = Tracker(settings)
    for x in (70, 80, 80, 87):
        view = frame(x)
        target = tracker.detect(view.bgr)
        assert target.x == pytest.approx(x)
        assert measure_depth(view.depth_mm, target, settings) == 200
    view.depth_mm[:, :] = 0
    assert measure_depth(view.depth_mm, target, settings) is None
    view.depth_mm[:, :x] = 200
    view.depth_mm[:, x:] = 360
    assert measure_depth(view.depth_mm, target, settings) is None


def test_verified_reference_requires_identity_and_keeps_workspace_separate(tmp_path):
    parameters = load_preset()["parameters"]
    assert parameters["joint_limits_deg"]["value"] == [[-90, 90], [0, 85], [-10, 90], [-90, 90]]
    assert all(row["verification_status"] != "STATION_APPROVED" for row in parameters.values())
    state = {"robot": {"device_name": "Dobot Magician"}, "robot_feedback_fresh": True}
    reference = reference_details(state, {}, {})
    assert not reference["model_match"] and reference["installation"]["station"]["robot_model"] == "Dobot Magician"
    assert reference["suggestions"]["joint_limits_deg"] == parameters["joint_limits_deg"]["value"]
    assert reference["camera_mass"] is None
    state["robot"]["device_name"] = "Dobot Magician V2"
    reference = reference_details(state, {}, {})
    assert reference["suggestions"]["kinematics_mm"] == [135, 147, None, None]
    assert reference["approved_workspace"] is None
    preview = workspace_preview({}, {})
    assert preview["nominal_wrist"]["side_mm"] and preview["calculated_tcp"] is None
    values = station_settings(tmp_path)
    values["joint_limits_deg"][1:3] = [[0, 85], [-10, 90]]
    values["joint_2_minus_3_limits_deg"] = [-20, 20]
    station = Station(values)
    station.check_joints(np.asarray([0, 30, 20, 0]))
    with pytest.raises(RuntimeError, match="Combined joint"):
        station.check_joints(np.asarray([0, 40, 10, 0]))
    preview = workspace_preview({**values, "kinematics_mm": [135, 147, 4, 20]}, values)
    assert preview["calculated_tcp"]["coupled_checked"] and preview["calculated_tcp"]["side_mm"]
    assert preview["approved_workspace"] == values["workspace_mm"]


def test_stationary_frame_collection_retries_offset_and_skips_yaw_duplicates():
    from dobot_vision.magician import ProtocolError

    cycle = Cycle(SimpleNamespace(settings={"max_age_s": .4}), vision_settings(), None, "")
    pose = [180, 0, 110, 0]
    joints = [0, 20, 15, 0]

    def read_offset():
        if cycle.serial_diagnostics.get("tool_bias_error") is None and cycle.tool_bias_mm is None:
            raise ProtocolError("Transient firmware read failure")
        return [0, 0, 0]

    cycle.serial_reader = SimpleNamespace(tool_bias=read_offset, sample=lambda: (np.array(pose), np.array(joints)))
    cycle.robot = {"connected": True, "tcp": pose, "joints": joints, "device_serial": "test",
                   "firmware": "3.7", "alarm_active": False, "alarm_bits": "00"*16, "suction": False}
    cycle.robot_updated = time.monotonic()
    cycle.robot_still_since = time.monotonic() - 1
    cycle.collect_stationary_frame()
    assert cycle.frame_samples == () and cycle.phase == "IDLE"
    assert "Transient" in cycle.serial_diagnostics["tool_bias_error"]
    cycle.collect_stationary_frame()
    assert len(cycle.frame_samples) == 1 and cycle.tool_bias_mm == [0, 0, 0]
    joints[0] += 8
    cycle.collect_stationary_frame()
    assert len(cycle.frame_samples) == 1
    assert "different stationary J2/J3" in cycle.frame_sampling_state()
    joints[1] += 6
    cycle.collect_stationary_frame()
    assert len(cycle.frame_samples) == 2
    joints[2] += 7
    cycle.robot_updated -= 2
    cycle.collect_stationary_frame()
    cycle.robot_updated = time.monotonic()
    cycle.robot["alarm_active"] = True
    cycle.collect_stationary_frame()
    assert len(cycle.frame_records) == 2
    cycle.robot["alarm_active"] = False
    cycle.collect_stationary_frame()
    records, pairs = cycle.frame_snapshot()
    assert len(pairs) == 3 and pairs[-1] == (pose, joints)
    assert records[-1]["device_serial"] == "test" and records[-1]["firmware"] == "3.7"
    assert records[-1]["alarm_bits"] == "00"*16 and records[-1]["tool_bias_mm"] == [0, 0, 0]
    assert records[-1]["received_at_s"] <= time.time()
    for _ in range(5):
        joints[1] += 2
        cycle.collect_stationary_frame()
    assert len(cycle.frame_records) == 6 and cycle.frame_records[0] == records[2]
    assert cycle.frame_samples[-1][1] == joints


def test_open_station_envelope_uses_table_datum_and_assembly_clearance(tmp_path):
    values = station_settings(tmp_path)
    values.update(kinematics_mm=[140, 140, 20, 0], joint_2_minus_3_limits_deg=[-120, 120],
                  shoulder_above_mount_mm=130, assembly_drop_mm=40, table_clearance_mm=15,
                  jacobian_probe_mm=2)
    pose = [180, 0, 110, 0]
    result = commissioning_envelope(values, pose)
    assert result["table_z_mm"] == -110
    assert result["assembly_clearance_at_pose_mm"] == 180
    assert result["bounds"][0] == pytest.approx([177.2, 182.8])
    assert result["verification_status"] == "CALCULATED"
    assert values["workspace_mm"] == [[120, 240], [-70, 70], [-30, 180]]
    with pytest.raises(RuntimeError, match="clear the measured table"):
        commissioning_envelope({**values, "assembly_drop_mm": 210}, pose)


def test_manufacturer_datum_requires_matching_pose_samples_and_keeps_tcp_bias_separate():
    bias = [60., 0., -7.]
    samples = []
    for j1, j2, j3, j4 in [(5, 20, 25, 2), (10, 30, 40, 4), (15, 40, 30, 1)]:
        yaw, shoulder, forearm = np.radians([j1, j2, j3])
        radial = 135*np.sin(shoulder) + 147*np.cos(forearm) + bias[0]
        z = 135*np.cos(shoulder) - 147*np.sin(forearm) + bias[2] + .25
        samples.append(([radial*np.cos(yaw), radial*np.sin(yaw), z, j1+j4], [j1,j2,j3,j4]))
    geometry = load_installation()["geometry"]
    single = manufacturer_frame_evidence(samples[:1], bias, geometry)
    assert single["status"] == "NEED_STATIONARY_POSES" and single["max_xy_error_mm"] < .001
    assert manufacturer_frame_evidence(samples[:1] * 3, bias, geometry)["status"] == "NEED_INDEPENDENT_JOINT_POSES"
    # Three distinct poses with wide but proportional joint changes still fail.
    coupled = samples[:2]
    angle = np.radians([25, 32.5])
    coupled.append(([135*np.sin(angle[0]) + 147*np.cos(angle[1]) + bias[0], 0,
                     135*np.cos(angle[0]) - 147*np.sin(angle[1]) + bias[2] + .25, 0], [0, 25, 32.5, 0]))
    dependent = manufacturer_frame_evidence(coupled, bias, geometry)
    assert dependent["joint_rank"] == 1 and dependent["status"] == "NEED_INDEPENDENT_JOINT_POSES"
    assert manufacturer_frame_evidence(samples, [0., 0., 0.], geometry)["status"] == "FRAME_MISMATCH"
    assert manufacturer_frame(samples[:2], bias) is None
    assert manufacturer_frame(samples, [60., 3., -7.]) is None
    assert manufacturer_frame(samples, [60., 0., 0.]) is None
    frame = manufacturer_frame(samples, bias)
    assert frame["shoulder_z_mm"] == pytest.approx(.25)
    assert frame["kinematics_mm"][2] == pytest.approx(-6.75)
    table = frame["shoulder_z_mm"] - frame["shoulder_above_mount_mm"]
    assert table == pytest.approx(-137.75)
    geometry = {"frame": frame, "table_z_mm": table, "assembly_drop_mm": None}
    result, saved_bias = apply_automatic_geometry({}, geometry, {})
    assert saved_bias == bias and result["shoulder_above_mount_mm"] == 138
    assert "assembly_drop_mm" not in result
    assert apply_automatic_geometry({"kinematics_mm": [140,140,0,0]}, geometry, {})[1] is None
    bounds = {key: [[-4,4], [-5,5], [z,3]] for key, z in
              [("suction_and_holder",-25), ("camera_enclosure",-28), ("camera_mount_and_cables",-12)]}
    assert mounted_assembly_drop(bounds, bias) == pytest.approx(21)
    bounds["camera_mount_and_cables"] = None
    assert mounted_assembly_drop(bounds, bias) is None


def test_reference_vision_and_payload_readback():
    parameters = load_preset()["parameters"]
    settings = {**vision_settings(), **{key: parameters[key]["value"]
                                       for key in ("center_deadband_ratio", "depth_roi_size_px",
                                                   "depth_valid_fraction", "max_rgb_depth_skew_ms")}}
    view = frame()
    view.rgb_depth_skew_ms = 51
    camera = SimpleNamespace(settings={"max_age_s": .4}, rgb=view, rgbd=view)
    cycle = Cycle(camera, settings, None, "Unverified", monitor_only=True)
    assert tuple(cycle.deadband((480, 640, 3))) == pytest.approx((12.8, 9.6))
    assert cycle.motion_frame("track") is view and cycle.motion_frame("grab") is None
    view.rgb_depth_skew_ms = 50
    assert cycle.motion_frame("grab") is view
    target = cycle.tracker.detect(view.bgr)
    assert sample_depth(view.depth_mm, target, settings).roi[2:] == (10, 10)
    assert estimate_plane(view)["offset_mm"] == pytest.approx(200)
    parts = {"camera_weight_g": 35, "camera_mount_weight_g": 10, "end_effector_weight_g": 25,
             "additional_accessories_weight_g": None, "object_weight_g": 50}
    assert payload_totals(parts, 500)["total_load_g"] is None
    parts["additional_accessories_weight_g"] = 0
    assert payload_totals(parts, 500)["remaining_payload_g"] == 380


def test_rgb_only_preview_tracks_at_center_and_latches_target_loss():
    camera = SimpleNamespace(settings={"max_age_s": .4}, fresh=lambda view: view is not None,
                             rgbd=None, rgb=None, error="Waiting for synchronized RGB-D")
    cycle = Cycle(camera, vision_settings(), None, "Missing motion profile", monitor_only=True)
    views = [frame(x=80), frame(x=91), frame(), frame()]
    for index, view in enumerate(views):
        view.depth_mm = None
        view.stamp = index
        view.captured += .1 * index
        if index > 1:
            view.bgr.fill(0)
    snapshots = []
    camera.rgb = views[0]

    def next_frame(_):
        snapshots.append(cycle.status())
        if len(snapshots) == len(views):
            cycle.shutdown.set()
        else:
            camera.rgb = views[len(snapshots)]

    cycle.shutdown.wait = next_frame
    cycle.observe()
    centered, moved, lost, still_lost = snapshots
    assert centered["target_id"] == moved["target_id"] and moved["target_id"] is not None
    assert centered["tracking_preview"]["output"] == [0, 0]
    assert moved["tracking_preview"]["output"][0] > 0
    for state in snapshots:
        assert state["monitor_only"] and not state["motion_active"]
        assert state["tracking_preview"]["cartesian_mm"] is None
        assert state["camera_xyz"] is None
    assert lost["target_lost"] and still_lost["target_lost"]
    assert still_lost["tracking_preview"]["output"] is None
    assert "Missing motion profile" in still_lost["tracking_blockers"]
    assert "Fresh registered RGB-D is required" in still_lost["grab_blockers"]
    assert "Fresh registered RGB-D is required" not in still_lost["tracking_blockers"]


def test_stability_resets_on_drift_gap_and_depth_jump():
    stable = Stability(.2, 3, 5, .15)
    for stamp, x, depth in [(0, 10, 200), (.1, 11, 200), (.2, 14, 200), (.3, 14, 215),
                             (.65, 14, 215), (.75, 14, 215)]:
        assert not stable.update(stamp, x, 10, depth)
    assert stable.update(.86, 14, 10, 215)


def test_measurements_and_safe_path(tmp_path):
    settings = station_settings(tmp_path)
    station = Station(settings)
    view = frame()
    target = Tracker(vision_settings()).detect(view.bgr)
    xyz = deproject(target, 200, view.k, view.d, view.model)
    assert np.allclose(to_robot(xyz, station.observe, station.tool_from_camera), [180, 0, -10])
    with pytest.raises(RuntimeError, match="segment"):
        station.check_segment(station.observe, station.place)
    with pytest.raises(RuntimeError, match="workspace"):
        station.check_pose([1000, 0, 0, 0])
    settings["payload_limit_g"] = 50
    assert "Grasp payload" in Station(settings).grasp_error
    settings["payload_limit_g"] = 20
    with pytest.raises(ValueError, match="Tool payload"):
        Station(settings)


def test_color_tracking_profile_does_not_require_grasp_geometry(tmp_path):
    values = station_settings(tmp_path)
    for field in ("tool_from_camera", "place_pose_mm_deg", "cup_z_offset_mm", "part_mass_g"):
        values.pop(field)
    values.update(tracking_axes_verified=True, stop_verified=True)
    station = Station(values)
    station.feedback_path.write_text('{"permit": true, "vacuum": false}')
    camera = SimpleNamespace(settings={"max_age_s": .4}, fresh=lambda view: view is not None,
                             rgb=frame(), rgbd=None)
    settings = vision_settings()
    settings["lab_verified"] = True
    cycle = Cycle(camera, settings, station, "")
    cycle.robot = {"connected": True, "alarm_active": False, "suction": False, "tcp": station.observe.tolist(),
                   "joints": station.inverse(station.observe).tolist()}
    cycle.serial_reader = object()
    cycle.robot_updated = time.monotonic()
    cycle.vision_snapshot = camera.rgb, {"target_id": 1, "color_stable": True, "depth_mm": None}
    cycle.taught_colors = {"Yellow-green": settings["lab"]}
    cycle.select_color("Yellow-green")
    cycle.observer_reset.clear()
    assert cycle.start_blocker("track") == ""
    assert "Fresh registered RGB-D is required" in cycle.start_blockers("grab")
    assert any("tool_from_camera" in item for item in cycle.start_blockers("grab"))
    displaced = frame(x=100)
    target = Tracker(settings).detect(displaced.bgr)
    proposed = cycle.preview_correction(displaced, target)
    assert proposed["cartesian_mm"] == [5.0, 0.0, 0.0]
    assert cycle.arm is None
    assert cycle.preview_correction(displaced, None)["cartesian_mm"] is None


def test_first_jacobian_uses_rgb_and_approved_probe_without_a_tracking_map(tmp_path):
    values = {key: value for key, value in station_settings(tmp_path).items() if key not in GEOMETRY}
    values.update(tracking_axes=None, stop_verified=True, jacobian_probe_mm=2,
                  tracking_step_mm=2, max_segment_mm=2)
    station = Station(values)
    rgb = frame()
    camera = SimpleNamespace(settings={"max_age_s": .4}, rgb=rgb, rgbd=None, fresh=lambda f: f is rgb)
    cycle = Cycle(camera, vision_settings(), station, "", write_station=lambda _: [])
    cycle.taught_colors = {"target": vision_settings()["lab"]}
    cycle.select_color("target", saved=True)
    cycle.observer_reset.clear()
    start = station.observe + np.array([.4, 0, 0, 0])
    cycle.robot = {"connected": True, "alarm_active": False, "suction": False, "tcp": start.tolist(),
                   "joints": station.inverse(start).tolist()}
    cycle.robot_updated = time.monotonic()
    cycle.serial_reader = object()
    cycle.vision_snapshot = rgb, {"target_id": 1, "color_stable": True}
    station.feedback = lambda: False
    assert not cycle.start_blockers("jacobian")
    assert len(station.jacobian_waypoints(start, start + np.array([-2.4, 0, 0, 0]))) >= 2
    assert "Jacobian" in cycle.start_blocker("track")
    assert cycle.start_blockers("grab")
    station.feedback = lambda: True
    assert "Vacuum feedback is active" in cycle.start_blockers("jacobian")


def test_tracking_without_vacuum_requires_accepted_live_permit(tmp_path):
    values = station_settings(tmp_path)
    values.update(robot_serial="robot", robot_firmware="3.7", stop_verified=True)
    values["operator_safety"] = {
        "source": "station_operator", "reviewed_at": "2026-12-11T14:00:00+00:00",
        "draft_sha256": "a" * 64, "tracking_without_vacuum": True,
        "robot_serial": "robot", "robot_firmware": "3.7", "feedback_path": values["feedback_path"],
    }
    station = Station(values)
    station.feedback_path.write_text('{"permit": true}')
    assert station.stop_is_verified and station.motion_feedback() is None
    with pytest.raises(RuntimeError, match="vacuum feedback"):
        station.motion_feedback(require_vacuum=True)
    station.feedback_path.write_text('{"permit": true, "vacuum": null}')
    with pytest.raises(RuntimeError, match="vacuum feedback"):
        station.motion_feedback()
    station.feedback_path.write_text('{"permit": false}')
    with pytest.raises(RuntimeError, match="interlock is open"):
        station.motion_feedback()
    station.feedback_path.write_text('{"permit": true}')
    station.feedback_age = 0
    with pytest.raises(RuntimeError, match="stale"):
        station.motion_feedback()
    values["robot_firmware"] = "3.8"
    assert not Station(values).stop_is_verified


def test_feedback_fails_closed(tmp_path):
    station = Station(station_settings(tmp_path))
    station.feedback_path.write_text('{"permit": true, "vacuum": false}')
    assert not station.feedback()
    station.feedback_path.write_text('{"permit": false, "vacuum": true}')
    with pytest.raises(RuntimeError, match="interlock"):
        station.feedback()
    station.feedback_path.write_text('{"permit": true, "vacuum": true}')
    time.sleep(.42)
    with pytest.raises(RuntimeError, match="stale"):
        station.feedback()


def test_alarm_after_prepare_blocks_tracking_with_interlock_closed(tmp_path):
    station = Station({**station_settings(tmp_path), "tracking_axes_verified": True, "stop_verified": True})
    station.feedback_path.write_text('{"permit":true,"vacuum":false}')
    camera = SimpleNamespace(settings={"max_age_s": .4}, fresh=lambda view: view is not None,
                             rgb=frame(), rgbd=None)
    alarm = "01" + "00" * 15
    arm = SimpleNamespace(verified_pose=lambda _: station.observe, require_suction_off=lambda: None,
                          prepare=lambda _, check: check(),
                          status=lambda: {"alarm_active": True, "alarm_bits": alarm, "suction": False})
    cycle = Cycle(camera, vision_settings(), station, "", driver=lambda _: arm)
    cycle.serial_reader = SimpleNamespace(close=lambda: None)
    cycle.robot = {"connected": True, "tcp": station.observe.tolist(), "alarm_active": False, "suction": False,
                   "joints": station.inverse(station.observe).tolist()}
    cycle.robot_updated = time.monotonic()
    cycle.taught_colors = {"target": vision_settings()["lab"]}
    cycle.select_color("target", saved=True)
    cycle.observer_reset.clear()
    cycle.vision_snapshot = camera.rgb, {"target_id": 1, "color_stable": True}
    with pytest.raises(RuntimeError, match=alarm):
        cycle.start("track")


@pytest.mark.parametrize("failure,reason", [("alarm", "Dobot alarms"), ("interlock", "interlock is open")])
def test_pick_requires_both_dobot_and_interlock_between_segments(tmp_path, failure, reason):
    station = Station(station_settings(tmp_path))
    station.feedback_path.write_text('{"permit":true,"vacuum":false}')
    camera = SimpleNamespace(settings={"max_age_s": .4}, fresh=lambda view: view is not None, rgbd=frame())
    cycle = Cycle(camera, vision_settings(), station, "")
    positions = []

    def move(_, target, check):
        check()
        positions.append(target)
        if failure == "interlock":
            station.feedback_path.write_text('{"permit":false,"vacuum":false}')

    alarm = failure == "alarm"
    cycle.arm = SimpleNamespace(move=move, status=lambda: {
        "tcp": station.observe.tolist(), "joints": station.inverse(station.observe).tolist(),
        "alarm_active": alarm, "alarm_bits": ("01" if alarm else "00") + "00" * 15, "suction": False})
    with pytest.raises(RuntimeError, match=reason):
        cycle.pick_place(station.observe, np.asarray([180, 0, -10]))
    assert len(positions) == 1
    assert cycle.completed == 0


def test_two_full_cycles_and_stop_on_vacuum_loss(tmp_path):
    station = Station(station_settings(tmp_path))
    vacuum = [False]
    station.feedback = lambda: vacuum[0]
    camera = SimpleNamespace(settings={"max_age_s": .4}, fresh=lambda view: view is not None,
                             rgbd=frame(), rgb=frame())
    cycle = Cycle(camera, vision_settings(), station, "")
    seen = []

    class Arm:
        pose = station.observe.copy()

        def verified_pose(self, _):
            return self.pose.copy()

        def move(self, station, target, check):
            check()
            station.check_segment(self.pose, target)
            self.pose = target.copy()
            seen.append(cycle.phase)

        def alarms(self):
            seen.append("alarm read")

        def suction(self, wanted):
            vacuum[0] = wanted
            seen.append(wanted)

    cycle.arm = Arm()
    for run in range(2):
        start = time.monotonic() + 1 + run
        for delay in (0, .1, .21):
            view = frame(captured=start + delay)
            cycle.process(view, cycle.tracker.detect(view.bgr))
        assert cycle.phase == "REPEAT" and cycle.completed == run + 1
        assert np.allclose(cycle.arm.pose, station.observe)
    assert seen.count("alarm read") == 4
    assert seen.count(True) == seen.count(False) == 2
    assert "PICK" in seen and "PLACE" in seen
    cycle.carrying = True
    with pytest.raises(RuntimeError, match="Vacuum lost"):
        cycle.check()


def test_serial_frame_and_checksum_validation():
    assert packet(10, 0, b"") == bytes.fromhex("aa aa 02 0a 00 f6")
    bad = bytearray(packet(20, 0, bytes(16)))
    bad[-1] ^= 1

    class Wire:
        rx = bytearray(b"noise" + bad + packet(20, 0, bytes(16)))

        @property
        def in_waiting(self):
            return len(self.rx)

        def read(self, count):
            data = self.rx[:count]
            del self.rx[:count]
            return data

        def write(self, value):
            return len(value)

    adapter = Magician.__new__(Magician)
    adapter.read_only = True
    adapter.io = Wire()
    adapter.buffer = bytearray()
    adapter.alarms()
    assert adapter.packet_counts["bad_checksum"] == 1 and adapter.packet_counts["valid"] == 1
    with pytest.raises(RuntimeError, match="read-only"):
        adapter.stop()
    reply = bytes.fromhex("03 07 00 01 00 00 00 00 00 00 03 07 00 00")
    adapter.io.rx = bytearray(packet(2, 0, reply))
    assert adapter.version() == "3.7.0"
    assert adapter.last_exchange["checksum_ok"] is True
    assert adapter.last_exchange["version_extension_hex"] == reply[3:].hex(" ")


def test_unconfirmed_stop_remains_latched(tmp_path):
    station = Station(station_settings(tmp_path))
    camera = SimpleNamespace(settings={"max_age_s": .4}, fresh=lambda view: True, rgbd=frame())
    cycle = Cycle(camera, vision_settings(), station, "")

    def fail_stop():
        raise RuntimeError("Dobot command 242 timed out")

    cycle.arm = SimpleNamespace(stop=fail_stop, close=lambda: None)
    cycle.halt("Operator stop", False)
    assert cycle.phase == "FAULT" and "stop unconfirmed" in cycle.reason
    cycle.halt("Operator stop", False)
    with pytest.raises(RuntimeError, match="stop unconfirmed"):
        cycle.request_start()


def test_tracking_can_correct_again_after_centering_and_stops_for_lost_target(tmp_path):
    station = Station(station_settings(tmp_path))
    station.feedback = lambda: False
    camera = SimpleNamespace(settings={"max_age_s": .4}, fresh=lambda view: view is not None,
                             rgb=frame(), rgbd=None)
    cycle = Cycle(camera, vision_settings(), station, "")
    cycle.mode = "track_x"
    movements = []

    def move(_, target, check):
        check()
        movements.append(target)

    cycle.arm = SimpleNamespace(verified_pose=lambda _: station.observe, move=move)
    centered = camera.rgb
    cycle.process(centered, cycle.tracker.detect(centered.bgr))
    assert cycle.phase == "CENTERED" and not movements
    moved = frame(x=92)
    camera.rgb = moved
    cycle.process(moved, cycle.tracker.detect(moved.bgr))
    assert len(movements) == 1
    assert movements[0][0] > station.observe[0]
    assert movements[0][1] == station.observe[1]
    camera.rgb = frame(x=150)
    with pytest.raises(RuntimeError, match="Target lost"):
        cycle.check_follow()
    camera.brightness = {"warning": "RGB image is underexposed"}
    with pytest.raises(RuntimeError, match="underexposed"):
        cycle.check_follow()


def test_identification_preserves_measured_sign_and_requires_separate_save(tmp_path):
    values = station_settings(tmp_path)
    (tmp_path / "feedback.json").write_text('{"permit": true, "vacuum": false}')
    values.update(jacobian_probe_mm=3, tracking_axes=None, stop_verified=True)
    station = Station(values)
    rgb = frame()
    camera = SimpleNamespace(settings={"max_age_s": .4}, fresh=lambda view: view is not None, rgb=rgb, rgbd=None)
    writes = []
    cycle = Cycle(camera, vision_settings(), station, "", write_station=lambda profile: writes.append(profile) or [])
    cycle.mode = "jacobian"
    cycle.probe_shape = rgb.bgr.shape
    cycle.observation = rgb, cycle.tracker.detect(rgb.bgr)
    tcp = station.observe.copy()
    matrix = np.array([[-2.0, .5], [.3, 2.5]])

    def sample():
        return tcp.copy(), np.array([80., 60.]) + matrix @ (tcp - station.observe)[:2]

    def move(destination, follow=False):
        assert follow
        station.check_segment(tcp, destination)
        tcp[:] = destination

    cycle.move = move
    cycle.probe_sample = sample
    cycle.identify_jacobian(tcp.copy())
    assert np.allclose(cycle.jacobian_candidate["matrix"], matrix)
    assert np.allclose(tcp, station.observe)
    assert len(cycle.jacobian_candidate["samples"]) == 8 and not writes
    corrupt = [dict(sample) for sample in cycle.jacobian_candidate["samples"]]
    corrupt[-1]["delta_pixel"] = [30, 30]
    with pytest.raises(ValueError, match="did not repeat"):
        fit_image_jacobian(corrupt)
    cycle.approve_jacobian()
    assert len(writes) == 1 and writes[0]["tracking_axes_verified"]
    assert not writes[0]["tracking_verified"]
    output = np.array([.04, .04])
    correction = cycle.station.tracking_delta(output, rgb.bgr.shape)
    assert np.allclose(matrix @ correction[:2], -output * [80, 60])
    with pytest.raises(RuntimeError, match="envelope"):
        cycle.station.check_tracking_pose(station.observe + [3, 0, 0, 0])


def test_controller_stop_ack_without_settled_tcp_latches_fault(tmp_path):
    station = Station(station_settings(tmp_path))
    camera = SimpleNamespace(settings={"max_age_s": .4})
    cycle = Cycle(camera, vision_settings(), station, "")
    feedback = iter([(station.observe, np.zeros(4)),
                     (station.observe + [1, 0, 0, 0], np.zeros(4))])
    cycle.arm = SimpleNamespace(stop=lambda: None, close=lambda: None, sample=lambda: next(feedback))
    cycle.halt("Target lost", False)
    assert cycle.phase == "FAULT" and cycle.stop_unconfirmed
    assert cycle.motion_log[-1]["event"] == "stop_unconfirmed"


def test_approach_returns_without_suction(tmp_path):
    station = Station(station_settings(tmp_path))
    station.feedback = lambda: False
    camera = SimpleNamespace(settings={"max_age_s": .4}, fresh=lambda view: view is not None,
                             rgbd=frame())
    cycle = Cycle(camera, vision_settings(), station, "")
    cycle.mode = "approach"
    positions = []

    def move(_, target, check):
        check()
        positions.append(target)

    cycle.arm = SimpleNamespace(move=move, stop=lambda: None, close=lambda: None,
                                sample=lambda: (station.observe, np.zeros(4)))
    cycle.pick_place(station.observe, np.asarray([180, 0, -10]))
    assert np.allclose(positions[-1], station.observe)
    assert min(pose[2] for pose in positions) == -10
    assert cycle.completed == 0 and cycle.phase == "IDLE"
