from copy import deepcopy
from pathlib import Path

import numpy as np
import pytest
import yaml

from dobot_vision.__main__ import automatic_station_draft
from dobot_vision.commissioning import approved_candidate, calibrated_camera_transform
from dobot_vision.reference import automatic_geometry, load_preset
from dobot_vision.robot_model import inspect_model, model_reference

CONFIG = Path(__file__).resolve().parents[1] / "config"


def offline_state():
    return {"robot": {}, "robot_feedback_fresh": False, "camera_metrics": {}, "color": False,
            "rgbd": False, "lab_source": "", "saved_colors": [], "arm_connected": False, "pose_candidate": None}


def resolve(previous=None, payload=None, state=None, active=None):
    base = yaml.safe_load((CONFIG / "station.yaml").read_text())
    base["motion"] = active
    template = yaml.safe_load((CONFIG / "motion-profile.example.yaml").read_text())["motion"]
    return automatic_station_draft(base, template, base["camera"], state or offline_state(), previous, payload)


def test_d240730_and_drawing_provenance():
    p = load_preset()["parameters"]
    assert (p["robot_weight_kg"]["value"], p["current_a"]["value"], p["operating_temperature_c"]["value"]) == (3.4, 6.5, [-10, 60])
    assert p["manufacturer_joint_limits_deg"]["value"][0] == [-120, 120]
    assert p["joint_limits_deg"]["source_version"].startswith("V2.3.1")
    assert p["max_reach_mm"]["source_version"] == "D240730"
    assert all("Figures" in p[k]["source_section"] for k in ("end_mount_thread", "shoulder_height_reference_mm"))
    assert p["illustrated_angular_range_deg"]["value"] == 180


def test_default_assignment_and_inventory_without_feedback():
    draft, view = resolve()
    assert draft["station_name"] == "Dobot Magician AI Vision"
    assert draft["motion"]["joint_limits_deg"][0] == [-90, 90]
    assert draft["vision"]["center_deadband_ratio"] == [.02, .02]
    assert set(draft["motion_draft"]) == {"velocity_ratio_percent", "acceleration_ratio_percent"}
    assert "jump_reference" not in draft and "vision_draft" not in draft
    table = draft["table_geometry"]
    assert table["table_z_candidate_mm"] == -138 and table["table_z_mm"] is None
    assert not table["coordinate_frame_verified"] and draft["motion"]["measured_table_z_mm"] is None
    assert table["table_z_reference"]["source_type"] == "CALCULATED_REFERENCE"
    assert resolve(previous=draft)[0]["table_geometry"] == table
    assert draft["motion"]["workspace_mm"] is None and not draft["motion"]["verified"]
    inventory = view["inventory"]
    assert inventory["fields"]["effective_draft.velocity_mm_s"]["value"] == 1
    assert inventory["fields"]["effective_draft.acceleration_mm_s2"]["value"] == 2
    assert inventory["fields"]["geometry.assembly_drop_mm"]["value"] is None
    assert inventory["counts"].get("FIRMWARE_DETECTED", 0) == 0
    assert inventory["assigned"] + inventory["missing"] == len(inventory["fields"])
    assert inventory["fields"]["station.external_obstacles_reported"]["value"] is False


def test_prior_approval_and_narrower_limits_survive_autofill():
    active = {"verified": True, "joint_limits_deg": [[-35, 35], [5, 80], [0, 80], [-65, 65]],
              "velocity_mm_s": 4, "workspace_mm": [[160, 180], [-3, 3], [50, 60]]}
    before = deepcopy(active)
    draft, view = resolve(active=active)
    assert active == before and draft["motion"]["verified"] is False
    assert draft["motion"]["joint_limits_deg"] == active["joint_limits_deg"]
    assert draft["motion"]["velocity_mm_s"] == 4 and not draft["use_reference_vision"]
    assert view["suggestions"]["joint_limits_deg"] == active["joint_limits_deg"]
    assert view["approved_workspace"] == active["workspace_mm"]


def test_component_recalculation_and_scale_confirmation():
    first, _ = resolve()
    assert first["payload"]["known_additional_load_g"] is None and first["motion"]["tool_mass_g"] is None
    second, _ = resolve(first, {"payload_parts": {"camera_and_mount_weight_g": 45, "end_effector_weight_g": 25, "additional_accessories_weight_g": 0},
                                 "payload_scale_confirmed": True})
    assert second["motion"]["tool_mass_g"] == 70 and second["payload"]["total_load_g"] == 72
    third, _ = resolve(second, {"payload_parts": {"additional_accessories_weight_g": None}})
    assert third["motion"]["tool_mass_g"] is None and not third["payload_scale_confirmed"]
    third["motion"]["tool_mass_g"] = 27
    with pytest.raises(ValueError, match="installed payload"):
        approved_candidate(third, None)


def test_fresh_readback_only_and_no_bias_as_clearance():
    state = {**offline_state(), "robot_feedback_fresh": True, "tool_bias_mm": [60, 0, -7],
             "robot": {"firmware": "test", "tcp": [150, 0, 80, 0], "alarm_bits": "00"}}
    _, view = resolve(state=state)
    assert view["detected"]["tool_bias_mm"]["value"] == [60, 0, -7]
    assert view["inventory"]["counts"]["FIRMWARE_DETECTED"] == 4
    assert view["automatic_geometry"]["assembly_drop_mm"] is None
    state["robot_feedback_fresh"] = False
    assert not resolve(state=state)[1]["detected"]


def test_missing_model_and_failed_three_pose_validation(tmp_path, monkeypatch):
    assert model_reference(root=tmp_path)["status"] == "FILE_MISSING"
    # A named model and firmware TCP bias alone cannot establish the table datum.
    monkeypatch.setattr("dobot_vision.reference.model_reference",
                        lambda *a, **kw: {"parameters": {}, "feedback_matches": True})
    assert not automatic_geometry({**offline_state(), "tool_bias_mm": [0, 0, 0]})["coordinate_frame_verified"]


def test_model_extraction_requires_four_real_limits():
    class Vector(list):
        def list(self):
            return self
    class WrongRobot:
        def JointLimits(self):
            return Vector([-90]*6), Vector([90]*6), 0
    with pytest.raises(ValueError, match="four"):
        inspect_model(WrongRobot(), ())


def test_camera_registration_uses_holdout_and_requires_matching_station():
    state = {**offline_state(), "robot_feedback_fresh": True, "rgbd": True, "tool_bias_mm": [60, 0, -7],
             "robot": {"device_serial": "dobot"}, "camera_controls": {"device": {"serial": "camera"}},
             "camera_info": {"optical_frame": "optical"}}
    record = {"robot_serial": "dobot", "camera_serial": "camera", "optical_frame": "optical",
              "tool_bias_mm": [60, 0, -7], "tolerance_mm": .3,
              "fit_pairs_mm": [[[0,0,10],[5,0,10]], [[10,0,10],[15,0,10]], [[0,10,10],[5,10,10]]],
              "check_pairs_mm": [[[0,0,20],[5,0,20]]]}
    matrix, error = calibrated_camera_transform(record, state)
    assert np.allclose(np.array(matrix)[:3, 3], [5,0,0]) and error < .001
    with pytest.raises(ValueError, match="exceeds"):
        calibrated_camera_transform({**record, "check_pairs_mm": [[[0,0,20],[9,0,20]]]}, state)
    with pytest.raises(ValueError, match="matching"):
        calibrated_camera_transform({**record, "camera_serial": "other"}, state)


def test_full_path_collision_denial_precedes_command(tmp_path, monkeypatch):
    from dobot_vision.magician import Magician
    from dobot_vision.station import Station
    from test_pipeline import station_settings

    station = Station({**station_settings(tmp_path), "robot_model_sha256": "test-model"})
    points_seen = []

    def collision(poses, joints):
        points_seen.extend(poses)
        assert len(poses) == len(joints) > 2
        raise ValueError("interior collision")

    monkeypatch.setattr(station.model_guard, "simulate", collision)
    adapter = Magician.__new__(Magician)
    adapter.verified_pose = lambda station: station.observe.copy()
    adapter.exchange = lambda *args, **kwargs: pytest.fail("motion command during rejected preflight")
    with pytest.raises(RuntimeError, match="interior collision"):
        adapter.move(station, station.observe + [3,0,0,0], lambda: None)
    assert points_seen[1][0] == station.observe[0] + 1


def test_draft_limits_programmed_only_through_reviewed_station(tmp_path):
    import struct
    from dobot_vision.magician import Magician
    from dobot_vision.station import Station
    from test_pipeline import station_settings

    for extra, expected in (({}, (100, 100)), ({"velocity_ratio_percent": 10, "acceleration_ratio_percent": 10}, (10, 10))):
        station = Station({**station_settings(tmp_path), **extra})
        written = {20: bytes(16)}
        adapter = Magician.__new__(Magician)
        adapter.stop = lambda: None

        def exchange(command, control=0, data=b"", size=0):
            if control:
                written[command] = data
                return b""
            return written[command]

        adapter.exchange = exchange
        adapter.prepare(station, lambda: None)
        assert struct.unpack("<2f", written[83]) == expected
        assert 84 not in written


def test_calculated_lift_stays_inside_measured_corridor():
    fields = {"workspace_mm": [[100,220],[-50,50],[0,100]], "pick_surface_z_mm": [20,30], "cup_z_offset_mm": 5,
              "clearance_mm": 20, "place_pose_mm_deg": [150,5,10,0]}
    state = {**offline_state(), "pose_candidate": [150,0,50,0]}
    draft, _ = resolve(payload={"measurements": fields}, state=state)
    assert draft["motion"]["safe_z_mm"] == 55
    fields["workspace_mm"][2][1] = 52
    assert resolve(payload={"measurements": fields}, state=state)[0]["motion"]["safe_z_mm"] is None


def test_validated_frame_fills_geometry_but_not_tool_drop(monkeypatch):
    samples = []
    bias = [60., 0., -7.]
    for j1, j2, j3, j4 in [(5,20,25,2), (10,30,40,4), (15,40,30,1)]:
        yaw, shoulder, forearm = np.radians([j1,j2,j3])
        radial = 135*np.sin(shoulder) + 147*np.cos(forearm) + bias[0]
        z = 135*np.cos(shoulder) - 147*np.sin(forearm) + bias[2]
        samples.append(([radial*np.cos(yaw), radial*np.sin(yaw), z, j1+j4], [j1,j2,j3,j4]))
    model = {"parameters": {}, "sha256": "fixture", "feedback_matches": True}
    monkeypatch.setattr("dobot_vision.reference.model_reference", lambda *args, **kw: model)
    state = {**offline_state(), "frame_samples": samples, "tool_bias_mm": bias, "robot_feedback_fresh": True}
    draft, _ = resolve(state=state)
    assert draft["table_geometry"]["table_z_mm"] == pytest.approx(-138)
    assert draft["motion"]["assembly_drop_mm"] is None and draft["motion"]["workspace_mm"] is None
    conflicting, details = resolve(payload={"measurements": {"measured_table_z_mm": -120}}, state=state)
    assert not details["datum_save_needed"] and not conflicting["table_geometry"]["coordinate_frame_verified"]
    assert conflicting["motion"]["measured_table_z_mm"] == -120
    evidence = details["automatic_geometry"]["frame_evidence"]
    assert evidence["joint_rank"] == 2 and evidence["table_z_mismatch"]
    assert evidence["table_z_delta_mm"] == pytest.approx(-18)
    assert evidence["calculated_table_z_mm"] == pytest.approx(-138)
    _, compatible = resolve(payload={"measurements": {"measured_table_z_mm": -138, "assembly_drop_mm": 76}},
                            state={**state, "pose_candidate": samples[0][0]})
    geometry = compatible["automatic_geometry"]
    assert not geometry["frame_evidence"]["table_z_mismatch"]
    assert geometry["clearance_at_pose_mm"] == pytest.approx(samples[0][0][2] + 62)
    from dobot_vision.reference import load_installation

    installation = deepcopy(load_installation())
    box = [[-5., 5.], [-4., 4.], [-21., 5.]]
    installation["mounted_bounds_mm"].update(
        verified_camera_serial="camera-test", verified_tool_bias_mm=bias,
        suction_and_holder=box, camera_enclosure=box, camera_mount_and_cables=box)
    monkeypatch.setattr("dobot_vision.reference.load_installation", lambda: installation)
    state.update(color=True, lab=[[0, 0, 0], [255, 255, 255]],
                 camera_controls={"device": {"model": "SV1301S_U3", "serial": "camera-test"}})
    calculated, details = resolve(state=state)
    assert calculated["motion"]["assembly_drop_mm"] == 14
    assert details["automatic_geometry"]["assembly_mounting_pending"] == []
    assert calculated["parameter_metadata"]["assembly_drop_mm"]["source_type"] == "CALCULATED"
    assert resolve(previous=calculated)[0]["motion"]["assembly_drop_mm"] == 14
    assert calculated["motion"]["tool_mass_g"] is None
    state["camera_controls"]["device"]["serial"] = "replacement"
    unmatched, details = resolve(state=state)
    assert unmatched["motion"]["assembly_drop_mm"] is None
    assert "installed_camera_and_tcp_identity" in details["automatic_geometry"]["assembly_mounting_pending"]

    model["feedback_matches"] = False
    draft, details = resolve(state=state)
    assert draft["table_geometry"]["table_z_mm"] is None
    assert draft["motion"]["kinematics_mm"] is None
    assert details["automatic_geometry"]["native_frame_candidate"]["samples"] == 3
    assert "table_z_mm" in details["inventory"]["pending"]["calculation"]



def test_fixed_profile_startup_and_reviewed_settings():
    from dobot_vision.reference import fixed_station_config

    config = yaml.safe_load((CONFIG / "station.yaml").read_text())
    initial = fixed_station_config(config)
    assert initial["configuration_mode"] == "fixed_station"
    assert initial["station_name"] == "Dobot Magician AI Vision"
    assert initial["motion"] is None and initial["vision"]["depth_roi_size_px"] == 10
    assert initial["vision"]["stability_s"] == 2 and initial["vision"]["depth_valid_fraction"] == .80
    assert "depth_roi_size_px" not in config["vision"]
    reviewed = {**initial, "motion": {"verified": True}, "vision": {**initial["vision"], "depth_valid_fraction": .9}}
    assert fixed_station_config(reviewed)["vision"]["depth_valid_fraction"] == .9
    draft, details = resolve()
    assert draft["motion"]["payload_limit_g"] == 500 and not draft["payload_scale_confirmed"]
    assert details["inventory"]["fields"]["station.configuration_mode"]["value"] == "fixed_station"
    assert "feedback_path" in details["inventory"]["pending"]["device"]
    assert "tool_from_camera" in details["inventory"]["grasp_measurements_pending"]
    assert "tool_from_camera" not in details["inventory"]["measurements_pending"]



def test_camera_readback_without_depth_and_implausible_payload():
    state = {**offline_state(), "color": True,
             "camera_controls": {"device": {"model": "SV1301S_U3", "serial": "astra"}},
             "camera_info": {"optical_frame": "rgb", "resolution": [640, 480],
                             "intrinsics": [[200, 0, 320], [0, 200, 240], [0, 0, 1]]}}
    payload = {"payload_parts": {"camera_and_mount_weight_g": 2, "end_effector_weight_g": 16,
                                 "additional_accessories_weight_g": 0}, "payload_scale_confirmed": True}
    draft, view = resolve(payload=payload, state=state)
    assert view["detected"]["intrinsics"]["value"] == state["camera_info"]["intrinsics"]
    assert "depth_mm_per_unit" not in view["detected"] and "registered_depth_frame" not in view["detected"]
    assert not draft["payload_scale_confirmed"] and "tool_mass_g" in view["inventory"]["pending"]["measurement"]
    payload["payload_parts"]["camera_and_mount_weight_g"] = 48
    assert resolve(payload=payload, state=state)[0]["payload_scale_confirmed"]

def test_station_defaults_survive_draft_reload_without_grasp_fields():
    first, _ = resolve()
    second, details = resolve(previous=first)
    motion = second["motion"]
    assert motion["move_timeout_s"] == 4 and motion["feedback_max_age_s"] == .25
    assert motion["model_tolerance_deg"] == 1 and motion["max_segment_mm"] == motion["tracking_step_mm"]
    assert motion["tool_from_camera"] is None and motion["workspace_mm"] is None
    assert not motion["verified"] and "feedback_path" in details["inventory"]["pending"]["device"]
    assert "jacobian_probe_mm" not in details["inventory"]["measurements_pending"]

def test_single_weighing_replaces_component_requirements_and_reloads():
    state = {**offline_state(), "camera_controls": {"device": {"model": "SV1301S_U3", "serial": "astra"}}}
    previous, _ = resolve(payload={"payload_parts": {"camera_and_mount_weight_g": 2}})
    draft, view = resolve(previous, {"payload_parts": {"tool_mass_g": 86}, "payload_scale_confirmed": True}, state)
    assert draft["payload_scale_confirmed"] and draft["payload"]["total_load_g"] == 88
    assert draft["payload_parts"]["end_effector_weight_g"] is None
    assert draft["payload_parts"]["camera_and_mount_weight_g"] is None
    assert draft["reported_payload_estimates"]["camera_and_mount_weight_g"] == 2
    assert view["reported_payload_estimates"] == draft["reported_payload_estimates"]
    assert view["inventory"]["pending"]["measurement"] == ["assembly_drop_mm"]
    assert "feedback_path" in view["inventory"]["pending"]["device"]
    assert "tool_from_camera" in view["inventory"]["pending"]["deferred_grasp"]
    assert resolve(draft, state=state)[0]["payload_scale_confirmed"]
    low, _ = resolve(draft, {"payload_parts": {"tool_mass_g": 10}, "payload_scale_confirmed": True}, state)
    assert not low["payload_scale_confirmed"]
    cleared, _ = resolve(draft, {"payload_parts": {"tool_mass_g": None}}, state)
    assert not cleared["payload_scale_confirmed"] and cleared["motion"]["tool_mass_g"] is None
    heavy, _ = resolve(draft, {"payload_parts": {"tool_mass_g": 499}, "payload_scale_confirmed": True}, state)
    with pytest.raises(ValueError, match="installed payload"):
        approved_candidate(heavy, None)


def test_fixed_station_reuses_accepted_mass_and_separate_segment_limit():
    approved = {"verified": True, "tool_mass_g": 85, "part_mass_g": 2,
                "max_segment_mm": 1.5, "tracking_step_mm": 1, "table_clearance_mm": 19}
    draft, view = resolve(active=approved, state={**offline_state(), "camera_controls": None, "camera_info": None})
    assert draft["payload_scale_confirmed"] and draft["payload"]["total_load_g"] == 87
    assert draft["motion"]["max_segment_mm"] == 1.5 and draft["motion"]["table_clearance_mm"] == 19
    assert "tool_mass_g" not in view["inventory"]["pending"]["measurement"]


def test_hardware_feedback_autofills_only_from_current_gpio_publication(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from dobot_vision import interlock
    from dobot_vision.interlock import SETTING, configured_input, publish_once

    now = 0.0
    # Use the publication's actual mtime for freshness and a fixed clock for the mock GPIO read.
    monkeypatch.setattr(interlock, "time", SimpleNamespace(time=lambda: now, monotonic=lambda: 0.0))
    monkeypatch.setenv(SETTING, "/dev/gpiochip1:12:high")
    monkeypatch.setenv("RUNTIME_DIRECTORY", str(tmp_path))
    assert resolve()[0]["motion"]["feedback_path"] is None

    chip, offset, active, path = configured_input()
    assert publish_once(path, (chip, offset, active), lambda: 0)
    published_at = path.stat().st_mtime
    now = published_at + .25
    draft, _ = resolve()
    # An open input identifies the source without allowing motion.
    assert draft["motion"]["feedback_max_age_s"] == .25
    assert draft["motion"]["feedback_path"] == str(path)
    legacy = "/run/station-feedback.json"
    draft, _ = resolve(active={"verified": True, "feedback_path": legacy})
    assert draft["motion"]["feedback_path"] == legacy

    now = published_at + .251
    assert resolve()[0]["motion"]["feedback_path"] is None
    path.unlink()
    now = published_at
    assert resolve()[0]["motion"]["feedback_path"] is None


def test_measured_assembly_draft_keeps_provenance_without_approval():
    parts = {"camera_and_mount_weight_g": 90, "end_effector_weight_g": 60,
             "additional_accessories_weight_g": 10, "tool_mass_g": 250, "object_weight_g": 2}
    draft, _ = resolve(payload={"payload_parts": parts,
                                "measurements": {"assembly_drop_mm": 76, "measured_table_z_mm": -138}})
    saved, view = resolve(draft)
    assert saved["payload"]["total_load_g"] == 252
    assert saved["payload"]["remaining_payload_g"] == 248
    for key, value, unit in (("tool_mass_g", 250, "g"), ("payload.tool_mass_g", 250, "g"),
                             ("assembly_drop_mm", 76, "mm"), ("measured_table_z_mm", -138, "mm")):
        entry = saved["parameter_metadata"][key]
        assert (entry["value"], entry["unit"], entry["source_type"]) == (value, unit, "STATION_MEASURED")
    assert not saved["payload_scale_confirmed"] and not saved["payload"]["verified"]
    assert saved["motion"]["verified"] is False and saved["motion"]["workspace_mm"] is None
    assert not view["automatic_geometry"]["coordinate_frame_verified"]
    assert view["inventory"]["pending"]["measurement"] == ["tool_mass_g"]
