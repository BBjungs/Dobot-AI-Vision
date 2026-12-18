"""Operator measurements staged in a draft before local-console approval."""
import hashlib
import math

import numpy as np
import yaml

from .station import GRASP_FIELDS, Station
from .reference import (INSTALLATION_PATH, MOTION_DRAFT_FIELDS, PAYLOAD_FIELDS, VISION_FIELDS, automatic_geometry, explicit_model_match,
                        load_installation, load_preset, payload_totals)


# Lengths of flat lists entered in the dashboard, in row order.
SHAPES = {"workspace_mm": (3, 2), "joint_limits_deg": (4, 2), "joint_2_minus_3_limits_deg": (2,),
          "kinematics_mm": (4,), "joint_map": (4, 2), "pick_xy_mm": (2, 2),
          "pick_surface_z_mm": (2,), "place_pose_mm_deg": (4,)}
NUMBERS = frozenset({"elbow_branch", "model_tolerance_deg", "feedback_max_age_s",
                     "jacobian_probe_mm", "tracking_step_mm", "max_segment_mm",
                     "velocity_mm_s", "acceleration_mm_s2", "move_timeout_s",
                     "tool_mass_g", "payload_limit_g", "part_mass_g",
                     "shoulder_above_mount_mm", "assembly_drop_mm", "table_clearance_mm", "measured_table_z_mm",
                     "cup_z_offset_mm", "clearance_mm", "safe_z_mm"})
REVIEWS = ("grasp_calibrated", "tracking_tested", "approach_tested")
GEOMETRY = GRASP_FIELDS - {"hand_eye_verified", "tracking_verified", "approach_verified"}
MEASUREMENTS = frozenset(SHAPES) | NUMBERS | {"feedback_path", "tool_from_camera"}
GRASP_TRANSFORM = "camera_to_tool"


def numeric_shape(value, shape=()):
    if not shape:
        return type(value) in (float, int) and abs(value) <= 100_000 and math.isfinite(value)
    return (isinstance(value, list) and len(value) == shape[0]
            and all(numeric_shape(part, shape[1:]) for part in value))


def camera_transform(values):
    if not numeric_shape(values, (7,)):
        raise ValueError("Enter measured optical-to-TCP translation and quaternion (X/Y/Z/W)")
    tx, ty, tz, x, y, z, w = values
    norm = math.hypot(x, y, z, w)
    if abs(norm - 1) > .01:
        raise ValueError("Camera-to-tool quaternion must have unit length")
    x, y, z, w = (item / norm for item in (x, y, z, w))
    return [
        [1 - 2*(y*y + z*z), 2*(x*y - z*w), 2*(x*z + y*w), tx],
        [2*(x*y + z*w), 1 - 2*(x*x + z*z), 2*(y*z - x*w), ty],
        [2*(x*z - y*w), 2*(y*z + x*w), 1 - 2*(x*x + y*y), tz],
        [0, 0, 0, 1],
    ]


def calibrated_camera_transform(record, state):
    """Rigid registration of surveyed 3-D point pairs with independent check points."""
    device = (state.get("camera_controls") or {}).get("device") or {}
    frame = (state.get("camera_info") or {}).get("optical_frame")
    if (not isinstance(record, dict) or not frame or not state.get("rgbd") or not device.get("serial")
            or record.get("camera_serial") != device["serial"] or record.get("optical_frame") != frame
            or not state.get("robot_feedback_fresh") or not state["robot"].get("device_serial")
            or record.get("robot_serial") != state["robot"]["device_serial"]
            or not numeric_shape(record.get("tool_bias_mm"), (3,))
            or record["tool_bias_mm"] != state.get("tool_bias_mm")):
        raise ValueError("Calibration requires matching camera, optical frame, robot serial and live tool bias")
    tolerance = record.get("tolerance_mm")
    if not numeric_shape(tolerance) or tolerance <= 0:
        raise ValueError("Supply the measured registration acceptance tolerance in mm")

    def pairs(key, minimum):
        data = record.get(key)
        if not isinstance(data, list) or not minimum <= len(data) <= 128 or not numeric_shape(data, (len(data), 2, 3)):
            raise ValueError("Supply surveyed pairs [optical XYZ mm, TCP-frame XYZ mm] and holdout pairs")
        return np.transpose(np.asarray(data, dtype=float), (1, 0, 2))

    optical, tool = pairs("fit_pairs_mm", 3)
    check_optical, check_tool = pairs("check_pairs_mm", 1)
    if any(np.any(np.linalg.norm(optical - point, axis=1) <= tolerance) for point in check_optical):
        raise ValueError("Use independent check points for registration")
    a, b = optical - optical.mean(axis=0), tool - tool.mean(axis=0)
    u, singular, vt = np.linalg.svd(a.T @ b)
    if singular[1] <= len(a) * tolerance ** 2:
        raise ValueError("Calibration points must span two independent directions")
    correction = np.diag([1., 1., np.linalg.det(vt.T @ u.T)])
    rotation = vt.T @ correction @ u.T
    translation = tool.mean(axis=0) - rotation @ optical.mean(axis=0)
    residual = np.linalg.norm(np.vstack((optical, check_optical)) @ rotation.T + translation
                              - np.vstack((tool, check_tool)), axis=1)
    if max(residual) > tolerance:
        raise ValueError("Camera registration exceeds the measured acceptance tolerance")
    transform = np.eye(4)
    transform[:3, :3], transform[:3, 3] = rotation, translation
    return transform.tolist(), float(max(residual))


def measured_values(payload):
    values = payload.get("measurements", {})
    if not isinstance(values, dict) or values.keys() - ((MEASUREMENTS - {"tool_from_camera", "feedback_path"}) | {GRASP_TRANSFORM}):
        raise ValueError("Unknown commissioning measurement")
    measurements = {}
    for field, value in values.items():
        if value is None:
            measurements["tool_from_camera" if field == GRASP_TRANSFORM else field] = None
        elif field == GRASP_TRANSFORM:
            measurements["tool_from_camera"] = camera_transform(value)
        elif numeric_shape(value, SHAPES.get(field, ())):
            measurements[field] = value
        else:
            raise ValueError(f"Invalid measured value for {field}")
    reviews = payload.get("reviews", {})
    if (not isinstance(reviews, dict) or reviews.keys() - set(REVIEWS)
            or any(type(value) is not bool for value in reviews.values())):
        raise ValueError("Invalid commissioning review")
    return measurements, reviews


def read_draft(path):
    contents = path.read_bytes()
    draft = yaml.safe_load(contents)
    if (not isinstance(draft, dict) or not isinstance(draft.get("motion"), dict)
            or draft["motion"].get("verified") is not False):
        raise ValueError("Save an unverified commissioning draft first")
    return draft, hashlib.sha256(contents).hexdigest()


TRACKING_PROFILE_FIELDS = frozenset({
    "workspace_mm", "joint_limits_deg", "kinematics_mm", "joint_map", "elbow_branch",
    "model_tolerance_deg", "feedback_path", "feedback_max_age_s", "tracking_step_mm",
    "max_segment_mm", "velocity_mm_s", "acceleration_mm_s2", "move_timeout_s",
    "tool_mass_g", "payload_limit_g",
})


def saved_observation(draft, robot, tool_bias):
    """Use the stored pose only with matching live readback identity and TCP offset."""
    motion = draft.get("motion", {})
    observations = draft.get("observations", {})
    pose = motion.get("observe_pose_mm_deg")
    joints = observations.get("observation_candidate_joints_deg")
    actual_bias = observations.get("tool_bias_mm")
    if (not numeric_shape(pose, (4,)) or not numeric_shape(joints, (4,))
            or not robot.get("device_serial") or robot["device_serial"] != observations.get("robot_serial")
            or not robot.get("firmware") or robot["firmware"] != observations.get("robot_firmware")
            or not robot.get("port") or robot["port"] != motion.get("port")
            or not numeric_shape(actual_bias, (3,)) or not numeric_shape(tool_bias, (3,))
            or math.dist(actual_bias, tool_bias) > .01):
        return {}
    return {"pose_candidate": pose, "pose_candidate_joints": joints}


def reusable_operator_safety(draft, station):
    """Retain only recorded acceptance of the same hardware and feedback source."""
    if station is None or not station.stop_is_verified:
        return None
    motion = draft["motion"]
    observations = draft.get("observations", {})
    evidence = station.operator_safety
    if (evidence and evidence["feedback_path"] == motion.get("feedback_path")
            and station.port == motion.get("port")
            and evidence["robot_serial"] == observations.get("robot_serial")
            and evidence["robot_firmware"] == observations.get("robot_firmware")):
        return evidence
    return None


def approved_candidate(draft, cycle, *, safety_review=None):
    """Validate against current readback and retain approvals only for unchanged measurements."""
    motion = draft["motion"]
    observations = draft.get("observations", {})
    required = set(TRACKING_PROFILE_FIELDS)
    if draft.get("commissioning_reference_revision"):
        required |= {"joint_2_minus_3_limits_deg"}
    if draft.get("installation_draft"):
        required |= {"assembly_drop_mm", "table_clearance_mm"}
        if draft.get("tool_frame_reference") is None:
            required |= {"measured_table_z_mm"}
        elif motion.get("measured_table_z_mm") is None:
            required |= {"shoulder_above_mount_mm"}
        parts = draft.get("payload_parts", {})
        totals = payload_totals(parts, load_preset()["parameters"]["rated_payload_g"]["value"])
        if (totals["tool_mass_g"] is None or totals["tool_mass_g"] != motion.get("tool_mass_g")
                or totals["total_load_g"] is None or totals["part_mass_g"] != motion.get("part_mass_g")
                or totals["total_load_g"] > (motion.get("payload_limit_g") or 0)):
            raise ValueError("Complete and verify the installed payload including accessories and workpiece")
        if draft.get("payload_scale_confirmed") is not True:
            raise ValueError("Weigh the installed camera with its mount and the suction assembly before approval")
    if draft.get("installation_draft") and not motion.get("feedback_path"):
        raise ValueError("Hardware blocker: commission the physical interlock feedback source before motion approval")
    missing = sorted(field for field in required if motion.get(field) is None)
    if missing:
        raise ValueError("Complete the measured station fields: " + ", ".join(missing))
    if cycle.serial_reader is None:
        raise RuntimeError("Connect to the Dobot before approving the station draft")
    cycle.poll_robot()
    robot = cycle.robot
    if (not robot.get("tcp") or robot.get("alarm_active") is not False or robot.get("suction") is not False
            or not robot.get("device_serial") or observations.get("robot_serial") != robot["device_serial"]
            or not robot.get("firmware") or observations.get("robot_firmware") != robot["firmware"]
            or motion.get("port") != robot.get("port")):
        raise RuntimeError("Draft requires matching Dobot identity and firmware, fresh TCP, clear alarms and suction off")
    rgb = cycle.camera.rgb
    if (not cycle.camera.fresh(rgb) or motion.get("camera_frame") != rgb.optical_frame
            or (observations.get("camera_info") or {}).get("resolution") != list(reversed(rgb.bgr.shape[:2]))):
        raise RuntimeError("Draft requires live RGB with the captured camera frame and resolution")
    observed_camera = (observations.get("camera_controls") or {}).get("device")
    camera_now = cycle.camera.controls.status().get("device") if hasattr(cycle.camera, "controls") else None
    if not observed_camera or not observed_camera.get("serial") or camera_now != observed_camera:
        raise RuntimeError("Draft requires the camera serial read from Orbbec device information")

    if draft.get("installation_draft"):
        name = camera_now.get("model")
        reference = load_preset()["camera_mass_references"].get("Astra Stereo S U3" if name == "SV1301S_U3" else name, {})
        minimum = reference.get("minimum_camera_weight_g")
        combined = parts.get("camera_and_mount_weight_g")
        if combined is None and parts.get("camera_weight_g") is not None and parts.get("camera_mount_weight_g") is not None:
            combined = parts["camera_weight_g"] + parts["camera_mount_weight_g"]
        weighed = parts.get("tool_mass_g") if parts.get("tool_mass_g") is not None else combined
        if minimum is not None and (weighed is None or weighed < minimum):
            raise ValueError("Reweigh the installed camera and mount: recorded mass is below the camera specification")
    previous = cycle.station.values if cycle.station else {}
    current = {field: motion.get(field) for field in MEASUREMENTS}
    if draft.get("commissioning_reference_revision", 0) >= 2:
        for key in ("velocity_ratio_percent", "acceleration_ratio_percent"):
            current[key] = draft["motion_draft"][key]
    else:
        for key in ("velocity_ratio_percent", "acceleration_ratio_percent"):
            if key in previous:
                current[key] = previous[key]
    observation = {}
    if numeric_shape(observations.get("observation_candidate_joints_deg"), (4,)):
        observation = saved_observation(draft, robot, cycle.serial_reader.tool_bias())
    observed_pose = observation.get("pose_candidate")
    if observed_pose is not None:
        if (math.dist(observed_pose, robot["tcp"]) > .2
                or math.dist(observation["pose_candidate_joints"], robot["joints"]) > .2):
            raise RuntimeError("Return the arm to the saved observation pose for local approval")
        current["observe_pose_mm_deg"] = observed_pose
    datum = draft.get("tool_frame_reference") or {}
    bias = datum.get("verified_tool_bias_mm")
    assembly_source = draft.get("parameter_metadata", {}).get("assembly_drop_mm", {}).get("source_type")
    if assembly_source == "CALCULATED" and not datum.get("model_sha256"):
        raise ValueError("Recheck the mounted assembly geometry and tool frame before approval")
    if datum.get("model_sha256") is not None:
        geometry = automatic_geometry({**cycle.status(), **observation, "frame_samples": cycle.frame_samples}, motion)
        if (not geometry["coordinate_frame_verified"] or geometry["model"].get("sha256") != datum["model_sha256"]
                or any(not np.allclose(motion[key], geometry["frame"][key], atol=.001, rtol=0)
                       for key in ("kinematics_mm", "joint_map", "elbow_branch", "shoulder_above_mount_mm"))):
            raise ValueError("Recheck the robot model and current three-pose coordinate frame before approval")
        if not geometry["model"].get("workspace", {}).get("collision_pairs_enabled"):
            raise ValueError("RoboDK model collision geometry needs verification")
        if assembly_source == "CALCULATED" and (
                geometry["assembly_drop_mm"] is None
                or not math.isclose(motion["assembly_drop_mm"], geometry["assembly_drop_mm"], abs_tol=.001, rel_tol=0)):
            raise ValueError("The mounted assembly identity or surveyed bounds changed")
        current["robot_model_sha256"] = datum["model_sha256"]
    elif previous.get("robot_model_sha256"):
        current["robot_model_sha256"] = previous["robot_model_sha256"]
    if bias is not None:
        if not numeric_shape(bias, (3,)) or math.dist(bias, cycle.serial_reader.tool_bias()) > .01:
            raise RuntimeError("Firmware TCP bias changed since the draft was created")
        current["verified_tool_bias_mm"] = bias
    if explicit_model_match(robot.get("device_name")) or draft.get("installation_draft"):
        limits = load_preset()["parameters"]["joint_limits_deg"]["value"]
        if any(low < ref_low or high > ref_high for (low, high), (ref_low, ref_high)
               in zip(current["joint_limits_deg"], limits)):
            raise ValueError("Approved joint limits exceed the Magician V2 reference")
    if draft.get("installation_draft"):
        current["manufacturer_reach_mm"] = load_preset()["parameters"]["max_reach_mm"]["value"]
    if safety_review is None:
        safety_review = reusable_operator_safety(draft, cycle.station)
    if not safety_review:
        raise ValueError("Local station operator acceptance is required for the emergency stop and stop behavior")
    current.update(operator_safety={**safety_review, "feedback_path": motion["feedback_path"],
                                   "robot_serial": robot["device_serial"], "robot_firmware": robot["firmware"]})
    current.update(port=robot["port"], camera_frame=rgb.optical_frame, camera_serial=observed_camera["serial"],
                   robot_serial=robot["device_serial"], robot_firmware=robot["firmware"],
                   verified=True, stop_verified=True)
    same_tracking = bool(previous) and all(previous.get(field) == value for field, value in current.items()
                                         if field not in GEOMETRY and field != "operator_safety")
    if same_tracking and "observe_pose_mm_deg" not in current:
        current["observe_pose_mm_deg"] = previous.get("observe_pose_mm_deg")
    if same_tracking:
        for field in ("tracking_axes", "pid_gains", "tracking_axes_verified",
                      "image_jacobian_px_per_mm", "image_jacobian_resolution", "image_jacobian_radius_mm"):
            current[field] = previous.get(field)

    reviews = draft.get("reviews", {})
    selected = observations.get("selected_color", "")
    lab = draft.get("vision", {}).get("lab")
    saved_lab = next((bounds for name, bounds in cycle.taught_colors.items() if selected == f"Taught {name}"), None)
    same_geometry = same_tracking and all(previous.get(field) == current.get(field) for field in GEOMETRY)
    approved_lab = (cycle.calibrated_lab if same_geometry and cycle.settings.get("lab_verified") else None)
    current["hand_eye_verified"] = same_geometry and previous.get("hand_eye_verified") is True
    if reviews.get("grasp_calibrated") is True:
        if record := draft.get("camera_registration"):
            registration, _ = calibrated_camera_transform(record, {**cycle.status(), "tool_bias_mm": cycle.serial_reader.tool_bias()})
            if not np.allclose(registration, current["tool_from_camera"], atol=1e-6, rtol=0):
                raise ValueError("Camera registration differs from the saved calibration")
        if lab is None or (lab != saved_lab and lab != approved_lab):
            raise ValueError("Select the saved, validated grasp color before saving the draft")
        target = cycle.vision_snapshot
        if (not cycle.camera.fresh(cycle.camera.rgbd) or target is None or not cycle.camera.fresh(target[0])
                or target[1].get("camera_xyz") is None or cycle.settings["lab"] != lab):
            raise RuntimeError("Acquire the reviewed color with valid registered 3D data before approving grasp")
        current["hand_eye_verified"] = True
        approved_lab = lab
    same_grasp = (same_geometry
                  and previous.get("hand_eye_verified") == current.get("hand_eye_verified")
                  and cycle.calibrated_lab == approved_lab)

    current["tracking_verified"] = same_tracking and previous.get("tracking_verified") is True
    if reviews.get("tracking_tested") is True:
        if not same_tracking or not cycle.preview_map_verified or cycle.station.image_jacobian is None:
            raise ValueError("Approve a measured Jacobian and test tracking before accepting the tracking trial")
        if not current["tracking_verified"] and not {"track_x", "track_y", "track"} <= cycle.tracking_trials:
            raise ValueError("Complete X, Y and two-axis corrections with this profile before accepting tracking")
        current["tracking_verified"] = True
    current["approach_verified"] = same_grasp and previous.get("approach_verified") is True
    if reviews.get("approach_tested") is True:
        if not same_grasp or previous.get("tracking_verified") is not True or previous.get("hand_eye_verified") is not True:
            raise ValueError("Approve the grasp geometry and tracking trial before accepting the approach trial")
        if not current["approach_verified"] and not cycle.approach_passed:
            raise ValueError("Complete Test Approach Without Suction with this profile before accepting approach")
        current["approach_verified"] = True

    station = Station(current)
    station.check_feedback(robot["tcp"], robot["joints"])
    if observed_pose is not None:
        station.check_joints(observation["pose_candidate_joints"])
        if np.max(np.abs(station.inverse(observed_pose) - observation["pose_candidate_joints"])) > station.kinematic_tolerance:
            raise RuntimeError("Saved observation joints disagree with the commissioned model")
        if station.probe is not None:
            station.jacobian_destinations(np.asarray(robot["tcp"]))
    vacuum = station.motion_feedback()
    if vacuum:
        raise RuntimeError("Vacuum feedback must be off before approving the station")
    if safety_review.get("tracking_without_vacuum") and vacuum is not None:
        raise ValueError("Approve with vacuum monitoring because the installed provider reports a vacuum sensor")
    if current.get("hand_eye_verified") and (station.grasp_error or station.safe_z is None):
        raise ValueError(station.grasp_error or "Enter the measured safe lift height")
    return station, approved_lab


def draft_payload(payload, previous):
    stored = (previous or {}).get("payload_parts", {})
    parts = dict(stored)
    incoming = payload.get("payload_parts", {})
    if not isinstance(incoming, dict) or incoming.keys() - (set(PAYLOAD_FIELDS) | {"tool_mass_g"}):
        raise ValueError("Invalid payload components")
    if any(value is not None and (not numeric_shape(value) or value < 0) for value in incoming.values()):
        raise ValueError("Enter a measured mass in grams or leave it empty")
    if any(k in incoming and incoming[k] != stored.get(k) for k in PAYLOAD_FIELDS if k != "object_weight_g"):
        parts.pop("tool_mass_g", None)
    parts.update(incoming)
    rated = load_preset()["parameters"]["rated_payload_g"]["value"]
    totals = payload_totals(parts, rated)
    changed = {key for key, value in incoming.items() if value is not None or stored.get(key) is not None}
    masses = {}
    if changed.intersection(set(PAYLOAD_FIELDS) - {"object_weight_g"}) and (
            totals["tool_mass_g"] is not None or "tool_mass_g" in (previous or {}).get("calculated_payload_fields", [])):
        masses["tool_mass_g"] = totals["tool_mass_g"]
    if "object_weight_g" in changed:
        masses["part_mass_g"] = totals["part_mass_g"]
    return parts, masses


def draft_parameter_metadata(draft, parameters):
    motion = draft["motion"]
    observed = draft["observations"]
    model = observed.get("robot_name")
    units = {field: "mm" for field in ("workspace_mm", "kinematics_mm", "tracking_step_mm",
                                      "max_segment_mm", "jacobian_probe_mm", "pick_xy_mm",
                                      "pick_surface_z_mm", "clearance_mm", "safe_z_mm", "cup_z_offset_mm",
                                      "assembly_drop_mm", "measured_table_z_mm")}
    units.update({"joint_limits_deg": "deg", "joint_2_minus_3_limits_deg": "deg", "joint_map": "sign / deg",
                  "model_tolerance_deg": "deg", "move_timeout_s": "s", "feedback_max_age_s": "s",
                  "velocity_mm_s": "mm/s", "acceleration_mm_s2": "mm/s²", "tool_mass_g": "g",
                  "part_mass_g": "g", "payload_limit_g": "g", "observe_pose_mm_deg": "mm / deg",
                  "place_pose_mm_deg": "mm / deg", "tool_from_camera": "rotation / mm"})
    fields = {}
    for key, value in motion.items():
        if key in parameters and value == parameters[key]["value"] and (
                key in MOTION_DRAFT_FIELDS or explicit_model_match(model) or draft.get("installation_draft")):
            fields[key] = parameters[key]
            continue
        status = (
            "FIRMWARE_DETECTED" if key in {"port", "camera_frame", "observe_pose_mm_deg"}
            else "STATION_MEASURED" if key == "tool_mass_g" and draft.get("payload_parts", {}).get(key) is not None
            else "CALCULATED" if key in draft.get("calculated_payload_fields", ()) else "STATION_MEASURED")
        if type(value) is bool:
            status = "ENGINEERING_DRAFT"
        fields[key] = {"value": value, "unit": units.get(key), "source_type": status, "source_url": None,
                       "source_version": None, "source_section": "Commissioning draft",
                       "hardware_model": model, "verification_status": "MISSING" if value is None else status}
    if motion.get("payload_limit_g") == parameters["rated_payload_g"]["value"]:
        fields["payload_limit_g"] = parameters["rated_payload_g"].copy()
    if draft.get("use_reference_vision"):
        fields.update({f"vision.{key}": parameters[key] for key in VISION_FIELDS})
    reported = load_installation()["payload"] if draft.get("installation_draft") else {}
    for key, value in draft.get("payload_parts", {}).items():
        source = "STATION_MEASURED"
        if value is not None and value == reported.get(key) and (key == "object_weight_g"
                or (key == "camera_and_mount_weight_g" and not draft.get("payload_scale_confirmed"))):
            source = "USER_PROVIDED"
        fields[f"payload.{key}"] = {"value": value, "unit": "g", "source_type": source,
                                    "source_url": None, "source_version": None, "source_section": "Payload calculator",
                                    "hardware_model": model,
                                    "verification_status": "MISSING" if value is None else source}
    camera = (observed.get("camera_controls") or {}).get("device") or {}
    ref = load_preset()["camera_mass_references"].get(camera.get("model")) if camera.get("serial") else None
    if ref and draft.get("payload_parts", {}).get("camera_weight_g") == ref["value"]:
        fields["payload.camera_weight_g"] = ref
    return fields


def station_inventory(draft, details, geometry, state, approved):
    """One entry per named parameter. Arrays and matrices each count as one."""
    installation = load_installation()
    parameters = load_preset()["parameters"]
    fields = {f"reference.{key}": entry for key, entry in parameters.items()}

    def add(key, value, source, section, **extra):
        fields[key] = {"value": value, "source_type": source, "source_section": section,
                       "verification_status": "MISSING" if value is None else "DRAFT", **extra}

    reported = {"station": ("name", "configuration_mode", "robot_model", "environment", "external_obstacles_reported",
                            "table_same_plane_as_robot_mount"),
                "tool": ("type", "model"), "camera": ("manufacturer", "type", "mounting"),
                "controller": tuple(installation["controller"]), "network": tuple(installation["network"])}
    for group, keys in reported.items():
        for key in keys:
            value = installation[group][key]
            add(f"{group}.{key}", value, "USER_PROVIDED", INSTALLATION_PATH.name)
    for key, value in draft["motion_draft"].items():
        add("motion_reference." + key, value, "ENGINEERING_DRAFT", "PTP common ratios")
    for key in ("robot_name", "robot_serial", "firmware", "tcp", "joints", "alarm_bits", "tool_bias_mm",
                "camera_model", "camera_serial", "camera_firmware", "rgb_frame", "intrinsics", "distortion",
                "distortion_model", "resolution", "depth_mm_per_unit", "registered_depth_frame"):
        if key in details["detected"]:
            fields["device." + key] = details["detected"][key]
        else:
            add("device." + key, None, "FIRMWARE_DETECTED", "Await fresh Dobot / Orbbec / ROS readback")
    for key, value in geometry["model"]["parameters"].items():
        add("model." + key, value, "ROBOT_MODEL", "Dobot-Magician.robot", sha256=geometry["model"]["sha256"])
    for key in ("model_name", "joint_limits_deg", "base_pose_in_station", "active_reference", "tool_frame",
                "home_joints_deg", "home_link_frames", "first_mesh_bounds_by_link_mm"):
        if "model." + key not in fields:
            add("model." + key, None, "ROBOT_MODEL", "Dobot-Magician.robot")
    for key, value in draft["payload_parts"].items():
        source = "USER_PROVIDED" if key in ("object_weight_g", "camera_and_mount_weight_g") and (
            value == installation["payload"].get(key) and not (key == "camera_and_mount_weight_g"
            and draft["payload_scale_confirmed"])) else "STATION_MEASURED"
        add("payload." + key, value, source, "Installed components", unit="g")
    totals = payload_totals(draft["payload_parts"], parameters["rated_payload_g"]["value"])
    combined = draft["payload_parts"].get("camera_and_mount_weight_g")
    part = totals["part_mass_g"]
    add("payload.known_additional_load_g", combined + part if None not in (combined, part) else None,
        "CALCULATED", "Camera with mount plus workpiece", unit="g")
    for key in ("tool_mass_g", "total_load_g", "remaining_payload_g"):
        if key == "tool_mass_g" and draft["payload_parts"].get(key) is not None:
            # The scale reading takes precedence over the sum of component masses.
            fields["payload.tool_mass_g"] = dict(draft["parameter_metadata"]["tool_mass_g"])
            continue
        add("payload." + key, totals[key], "CALCULATED", "Installed components", unit="g")
    fields["geometry.table_z_candidate_mm"] = dict(geometry["table_z_reference"])
    for key in ("table_z_mm", "assembly_drop_mm", "clearance_at_pose_mm"):
        add("geometry." + key, geometry.get(key), "CALCULATED", "Drawing, measured frame and mounted bounds", unit="mm")
    for key, ratio in (("velocity_mm_s", "velocity_ratio_percent"),
                       ("acceleration_mm_s2", "acceleration_ratio_percent")):
        value = draft["motion"][key]
        add("effective_draft." + key, value * draft["motion_draft"][ratio] / 100,
            "CALCULATED", "Draft packet 81 base × draft packet 83 ratio / 100")

    if geometry["camera_dimensions"]:
        entry = geometry["camera_dimensions"]
        add("camera.enclosure_mm", entry["size_whd_mm"], "MANUFACTURER_SPECIFICATION", entry["source_url"])
    for key, value in draft["motion"].items():
        if key not in MEASUREMENTS:
            continue
        entry = draft["parameter_metadata"][key]
        fields["motion." + key] = entry
    grasp_missing = sorted(key for key in GEOMETRY if draft["motion"].get(key) is None)
    dependencies = []
    if not (draft.get("tool_frame_reference") and draft["motion"].get("shoulder_above_mount_mm") is not None) and draft["motion"].get("measured_table_z_mm") is None:
        dependencies.append("table_frame_or_measured_z")
    if draft["motion"].get("workspace_mm") is None:
        dependencies.append("workspace_or_verified_model")
    checks = state.get("station_checks", {})
    reviews = {key: checks.get(key) is True for key in (
        "workspace", "motion_limits", "interlock", "stop_verified", "grasp_transform", "approach_verified")}
    reviews.update(station_profile=approved.get("verified") is True, jacobian=state.get("tracking_calibration_verified") is True,
                   tracking_trial=approved.get("tracking_verified") is True)
    if approved.get("verified") and any(draft["motion"].get(key) != approved.get(key) for key in MEASUREMENTS):
        reviews["station_profile"] = False
    manual = [] if draft["payload_scale_confirmed"] else ["tool_mass_g"]
    if draft["motion"].get("assembly_drop_mm") is None:
        manual.append("assembly_drop_mm")
    table_pending = "table_frame_or_measured_z" in dependencies
    waiting_for_model = table_pending and geometry.get("table_z_reference") is not None
    if table_pending and not waiting_for_model:
        manual.append("measured_table_z_mm")
    pending = {
        "device": [key for key, ready in (("robot_feedback", state.get("robot_feedback_fresh")),
                   ("rgb", state.get("color")), ("feedback_path", draft["motion"].get("feedback_path"))) if not ready],
        "calculation": [key for key in ("kinematics_mm", "joint_map", "elbow_branch", "joint_2_minus_3_limits_deg",
                                        "workspace_mm") if draft["motion"].get(key) is None]
                       + (["table_z_mm"] if waiting_for_model else []),
        "measurement": manual,
        "acceptance": [key for key, passed in reviews.items() if not passed and key not in
                       ("grasp_transform", "approach_verified")],
        "deferred_grasp": grasp_missing,
    }
    counts = {}
    for entry in fields.values():
        if entry.get("value") is not None:
            source = entry["source_type"]
            counts[source] = counts.get(source, 0) + 1
    return {"pending": pending, "fields": fields, "counts": counts, "assigned": sum(counts.values()),
            "missing": sum(entry.get("value") is None for entry in fields.values()),
            "datasheet": sum(entry.get("source_version") == "D240730" for entry in parameters.values()),
            "grasp_measurements_pending": grasp_missing, "measurements_pending": manual,
            "geometry_pending": dependencies, "acceptance_pending": pending["acceptance"]}
