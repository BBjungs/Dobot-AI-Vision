"""Source-tagged commissioning suggestions and read-only geometry calculations."""
from functools import lru_cache
import math
from pathlib import Path

import numpy as np
import cv2
import yaml

from .station import inverse_kinematics
from .offline_geometry import pose_errors
from .robot_model import model_reference

PRESET_PATH = Path(__file__).resolve().parents[1] / "config/presets/dobot_magician_v2.yaml"
INSTALLATION_PATH = PRESET_PATH.with_name("dobot_station_open.yaml")
MOTION_DRAFT_FIELDS = ("velocity_mm_s", "acceleration_mm_s2", "tracking_step_mm", "jacobian_probe_mm",
                       "feedback_max_age_s", "model_tolerance_deg", "move_timeout_s", "max_segment_mm", "table_clearance_mm")
VISION_FIELDS = ("center_deadband_ratio", "stability_s", "centered_frames",
                 "depth_roi_size_px", "depth_valid_fraction", "max_rgb_depth_skew_ms")
PAYLOAD_FIELDS = ("camera_weight_g", "camera_mount_weight_g", "end_effector_weight_g",
                  "additional_accessories_weight_g", "object_weight_g", "camera_and_mount_weight_g")


@lru_cache(maxsize=1)
def load_preset():
    preset = yaml.safe_load(PRESET_PATH.read_text())
    return {**preset, "parameters": {
        key: {**entry, "hardware_model": entry.get("hardware_model", preset["hardware_model"])}
        for key, entry in preset["parameters"].items()
    }}


def fixed_station_config(config):
    """Load the installation identity and initial vision settings on every service start."""
    station = load_installation()["station"]
    parameters = load_preset()["parameters"]
    vision = config["vision"].copy()
    if not (config.get("motion") or {}).get("verified"):
        vision.update({key: parameters[key]["value"] for key in VISION_FIELDS})
    return {**config, "station_name": config.get("station_name") or station["name"], "configuration_mode": station["configuration_mode"],
            "vision": vision}


def explicit_model_match(name):
    """GetDeviceName may be generic or user-defined, so require an explicit V2 label."""
    return " ".join(str(name or "").lower().split()) in {"dobot magician v2", "magician v2"}


def payload_totals(parts, rated):
    camera, mount, effector, accessories, part, combined = (parts.get(key) for key in PAYLOAD_FIELDS)
    if combined is None and camera is not None and mount is not None:
        combined = camera + mount
    items = (combined, effector, accessories)
    tool = sum(items) if all(value is not None for value in items) else None
    if parts.get("tool_mass_g") is not None:
        tool = parts["tool_mass_g"]
    total = tool + part if tool is not None and part is not None else None
    return {"tool_mass_g": tool, "part_mass_g": part, "total_load_g": total,
            "remaining_payload_g": rated - total if total is not None else None}


def sample_workspace(link, limits, joint_map, elbow, reach, coupled=None, step=8):
    """Sample XYZ at the wrist/TCP with FK, then round-trip through the controller IK."""
    upper, lower, base_z, offset = link
    mapping = np.asarray(joint_map)
    bands = [np.linspace(low, high, math.ceil((high - low) / step) + 1)
             for low, high in limits[:3]]
    # The displayed volume permits any valid wrist yaw. Use the centre of its range.
    wrist = sum(limits[3]) / 2
    radial_z, top = set(), set()
    for j2 in bands[1]:
        for j3 in bands[2]:
            if coupled is not None and not coupled[0] <= j2 - j3 <= coupled[1]:
                continue
            pitch, fore = np.radians((np.array([j2, j3]) - mapping[1:3, 1]) * mapping[1:3, 0])
            radial = upper * math.cos(pitch) + lower * math.cos(fore) + offset
            z = base_z + upper * math.sin(pitch) + lower * math.sin(fore)
            if radial <= 0 or radial > reach:
                continue
            # Sample base yaw only after validating the planar linkage configuration.
            yaw = (bands[0][0] - mapping[0, 1]) * mapping[0, 0]
            r = yaw + (wrist - mapping[3, 1]) * mapping[3, 0]
            yaw_rad = math.radians(yaw)
            try:
                recovered = inverse_kinematics((radial * math.cos(yaw_rad), radial * math.sin(yaw_rad), z, r),
                                               link, mapping, elbow)
            except RuntimeError:
                continue
            if not np.allclose(recovered[1:3], [j2, j3], atol=1e-6):
                continue
            radial_z.add((round(radial, 1), round(z, 1)))
            for j1 in bands[0]:
                yaw_rad = math.radians((j1 - mapping[0, 1]) * mapping[0, 0])
                top.add((round(radial * math.cos(yaw_rad)), round(radial * math.sin(yaw_rad))))
    extents = None
    if top and radial_z:
        x, y = zip(*top)
        radial, z = zip(*radial_z)
        extents = {key: [min(axis), max(axis)] for key, axis in (("x", x), ("y", y), ("z", z), ("radial", radial))}
    return {"sampled_bounds_mm": extents, "side_mm": sorted(radial_z), "top_mm": sorted(top),
            "point_kind": "TCP",
            "coupled_checked": coupled is not None}


def reference_details(state, approved, draft):
    preset = load_preset()
    parameters = preset["parameters"]
    values = {field: entry["value"] for field, entry in parameters.items()}
    robot = state["robot"]
    fresh = state.get("robot_feedback_fresh")
    matched = bool(fresh and explicit_model_match(robot.get("device_name")))
    lengths = [values["rear_arm_length_mm"], values["forearm_length_mm"]]
    installation = load_installation()
    suggestions = {field: values[field] for field in MOTION_DRAFT_FIELDS}
    if installation["station"]["robot_model"] == "Dobot Magician" or matched:
        suggestions.update(joint_limits_deg=values["joint_limits_deg"],
                           kinematics_mm=[*lengths, None, None])
    ranges = np.array(values["joint_limits_deg"], dtype=float)
    for prior in (approved, (draft or {}).get("motion", {})):
        if prior.get("joint_limits_deg") is not None:
            saved = np.asarray(prior["joint_limits_deg"])
            ranges[:, 0] = np.maximum(ranges[:, 0], saved[:, 0])
            ranges[:, 1] = np.minimum(ranges[:, 1], saved[:, 1])
    if np.all(ranges[:, 0] < ranges[:, 1]):
        suggestions["joint_limits_deg"] = ranges.tolist()
    else:
        suggestions.pop("joint_limits_deg", None)
    detected = {}
    rgb_info = (state.get("camera_info") or {}) if state.get("color") else {}
    metrics = (state.get("camera_metrics") or {}) if state.get("rgbd") else {}
    camera = (state.get("camera_controls") or {}).get("device") or {}
    camera_name = (camera.get("model") if state.get("color") else None) or installation["camera"].get("model")
    camera_mass = preset["camera_mass_references"].get("Astra Stereo S U3" if camera_name == "SV1301S_U3" else camera_name)
    for field, value, unit, section in (
        ("robot_name", robot.get("device_name") if fresh else None, None, "Dobot GetDeviceName"),
        ("robot_serial", robot.get("device_serial") if fresh else None, None, "Dobot GetDeviceSN"),
        ("firmware", robot.get("firmware") if fresh else None, None, "Dobot GetDeviceVersion"),
        ("tcp", robot.get("tcp") if fresh else None, "mm / deg", "Dobot GetPose"),
        ("alarm_bits", robot.get("alarm_bits") if fresh else None, None, "Dobot GetAlarmsState"),
        ("joints", robot.get("joints") if fresh else None, "deg", "Dobot GetPose"),
        ("tool_bias_mm", state.get("tool_bias_mm") if fresh else None, "mm", "Dobot GetEndEffectorParams"),
        *((f"camera_{key}", camera.get(key) if state.get("color") else None, None, "Orbbec SDK GetDeviceInfo")
          for key in ("model", "serial", "firmware")),
        ("rgb_frame", (state.get("camera_info") or {}).get("optical_frame") if state.get("color") else None,
         None, "ROS color image"),
        *((key, metrics.get(key, rgb_info.get(key)), unit,
           "ROS registered Images and CameraInfo") for key, unit in (
               ("intrinsics", "pixel"), ("distortion", None), ("distortion_model", None), ("resolution", "pixel"),
               ("depth_mm_per_unit", "mm/ROS image unit"), ("registered_depth_frame", None))),
    ):
        if value is not None:
            detected[field] = {"value": value, "unit": unit, "source_type": "FIRMWARE_DETECTED",
                               "source_url": None, "source_version": None, "source_section": section,
                               "hardware_model": robot.get("device_name") if not section.startswith(("ROS", "Orbbec"))
                               else camera.get("model"),
                               "verification_status": "FIRMWARE_DETECTED"}
    return {"name": preset["name"], "model_match": matched, "parameters": parameters,
            "suggestions": suggestions, "detected": detected, "camera_mass": None, "camera_mass_reference": camera_mass,
            "installation": installation,
            "approved_workspace": approved.get("workspace_mm") if approved.get("verified") is True else None,
            "payload_parts": (draft or {}).get("payload_parts", {}),
            "draft_metadata": (draft or {}).get("parameter_metadata", {})}


@lru_cache(maxsize=1)
def nominal_workspace():
    p = load_preset()["parameters"]
    return sample_workspace([p["rear_arm_length_mm"]["value"], p["forearm_length_mm"]["value"], 0, 0],
                            p["joint_limits_deg"]["value"], [[1, 0], [-1, 90], [-1, 0], [1, 0]],
                            -1, p["max_reach_mm"]["value"])


def workspace_preview(measurements, approved):
    names = ("kinematics_mm", "joint_limits_deg", "joint_map", "elbow_branch", "joint_2_minus_3_limits_deg")
    link, limits, mapping, elbow, coupled = (measurements.get(key) for key in names)
    p = load_preset()["parameters"]
    reach = p["max_reach_mm"]["value"]
    calculated = None
    if all(value is not None for value in (link, limits, mapping, elbow, coupled)):
        reference = np.asarray(p["joint_limits_deg"]["value"])
        bounds = np.asarray(limits)
        if (np.any(bounds[:, 0] >= bounds[:, 1]) or np.any(bounds[:, 0] < reference[:, 0])
                or np.any(bounds[:, 1] > reference[:, 1])
                or not all(abs(row[0]) == 1 for row in mapping) or elbow not in (-1, 1)
                or not all(0 < length <= reach for length in link[:2])
                or coupled[0] >= coupled[1]):
            raise ValueError("Check the geometry and the individual and combined joint ranges")
        calculated = sample_workspace(link, limits, mapping, elbow, reach, coupled)
    return {"nominal_wrist": nominal_workspace(), "calculated_tcp": calculated, "manufacturer_reach_mm": reach,
            "approved_workspace": approved.get("workspace_mm") if approved.get("verified") is True else None}


def estimate_plane(frame):
    """Estimate a local surface in the camera frame from the central depth patch."""
    h, w = frame.depth_mm.shape
    radius = min(40, h // 4, w // 4)
    y, x = np.mgrid[h // 2 - radius:h // 2 + radius, w // 2 - radius:w // 2 + radius]
    depths = frame.depth_mm[y, x]
    valid = np.isfinite(depths) & (depths > 0)
    if np.count_nonzero(valid) < max(40, .8 * depths.size):
        raise ValueError("Point the centre of the image at a clear, flat surface with valid depth")
    pixels = np.stack([x[valid], y[valid]], axis=1).astype(float).reshape(-1, 1, 2)
    if frame.model == "equidistant":
        rays = cv2.fisheye.undistortPoints(pixels, frame.k, frame.d)
    elif frame.model in {"plumb_bob", "rational_polynomial"} or not np.any(frame.d):
        rays = cv2.undistortPoints(pixels, frame.k, frame.d)
    else:
        raise ValueError("Unsupported camera distortion model")
    points = np.column_stack([rays[:, 0], np.ones(len(rays))]) * depths[valid, None]
    centre = points.mean(axis=0)
    _, spread, directions = np.linalg.svd(points - centre, full_matrices=False)
    normal = directions[-1]
    residual = abs((points - centre) @ normal)
    error = float(np.percentile(residual, 90))
    if spread[1] < 1 or error > 5:
        raise ValueError("The central depth patch does not represent one sufficiently flat surface")
    if normal @ centre > 0:
        normal = -normal
    return {"normal": normal.tolist(), "offset_mm": float(-normal @ centre), "p90_residual_mm": error,
            "frame": frame.optical_frame, "frame_stamp_ns": str(frame.stamp),
            "verification_status": "CALCULATED"}


@lru_cache(maxsize=1)
def load_installation():
    installation = yaml.safe_load(INSTALLATION_PATH.read_text())
    parameters = load_preset()["parameters"]
    geometry = {key: parameters[key]["value"] for key in
                ("shoulder_height_reference_mm", "rear_arm_length_mm", "forearm_length_mm")}
    geometry["table_z_candidate_mm"] = installation["table_z_reference"]["value"]
    return {**installation, "geometry": geometry}


def commissioning_envelope(measurements, pose, tool_bias=None):
    """Propose a local start/probe envelope. Approval and segment validation stay independent."""
    from .station import Station

    parameters = load_preset()["parameters"]
    required = ("kinematics_mm", "joint_map", "elbow_branch", "joint_2_minus_3_limits_deg",
                "assembly_drop_mm", "table_clearance_mm",
                "model_tolerance_deg", "jacobian_probe_mm")
    missing = [key for key in required if measurements.get(key) is None]
    if pose is None:
        missing.append("observe_pose_mm_deg")
    if measurements.get("measured_table_z_mm") is None and measurements.get("shoulder_above_mount_mm") is None:
        missing.append("measured_table_z_mm")
    if missing:
        return {"bounds": None, "missing": missing}
    link = measurements["kinematics_mm"]
    plane = measurements.get("measured_table_z_mm")
    if plane is None:
        plane = link[2] - (tool_bias[2] if tool_bias is not None else 0) - measurements["shoulder_above_mount_mm"]
    probe = measurements["jacobian_probe_mm"]
    if not 1.6 < probe <= 10:
        raise ValueError("The local preview requires a probe between 1.6 and 10 mm")
    # Include the driver's XY and Z arrival tolerance in the proposed box.
    half_span = probe + .8
    bounds = [[value - half_span, value + half_span] for value in pose[:3]]
    guard = Station.__new__(Station)
    guard.workspace = np.asarray(bounds)
    guard.link = np.asarray(link)
    guard.joint_map = np.asarray(measurements["joint_map"])
    guard.elbow = measurements["elbow_branch"]
    guard.joints = np.asarray(measurements.get("joint_limits_deg") or parameters["joint_limits_deg"]["value"])
    guard.coupled = np.asarray(measurements["joint_2_minus_3_limits_deg"])
    guard.kinematic_tolerance = measurements["model_tolerance_deg"]
    guard.minimum_tcp_z = plane + measurements["assembly_drop_mm"] + measurements["table_clearance_mm"]
    guard.reach = parameters["max_reach_mm"]["value"]
    if (guard.elbow not in (-1, 1) or not np.all(np.abs(guard.joint_map[:, 0]) == 1)
            or np.any(guard.link[:2] <= 0) or not 0 < guard.kinematic_tolerance <= 5
            or (measurements.get("shoulder_above_mount_mm") is not None and measurements["shoulder_above_mount_mm"] <= 0)
            or measurements["assembly_drop_mm"] < 0
            or measurements["table_clearance_mm"] <= 0 or not guard.coupled[0] < guard.coupled[1]
            or np.any(guard.joints[:, 0] >= guard.joints[:, 1])):
        raise ValueError("Check the measured model, clearance and joint limits")
    for x in np.linspace(*bounds[0], math.ceil(2 * half_span) + 1):
        for y in np.linspace(*bounds[1], math.ceil(2 * half_span) + 1):
            for z in np.linspace(*bounds[2], math.ceil(2 * half_span) + 1):
                guard.check_pose((x, y, z, pose[3]))
    return {"bounds": bounds, "missing": [], "table_z_mm": plane,
            "assembly_clearance_at_pose_mm": pose[2] - plane - measurements["assembly_drop_mm"],
            "verification_status": "CALCULATED"}


def manufacturer_frame_evidence(samples, bias, geometry):
    """Compare stationary GetPose readings with the documented arm geometry."""
    evidence = {"count": len(samples), "status": "NEED_TOOL_OFFSET"}
    if bias is None:
        return evidence
    bias = np.asarray(bias, dtype=float)
    if bias.shape != (3,) or not np.isfinite(bias).all() or abs(bias[1]) > .001:
        return {**evidence, "status": "UNSUPPORTED_TOOL_OFFSET"}
    offsets = []
    angles = []
    xy_errors, yaw_errors = [], []
    for pose, joints in samples:
        pose, joints = np.asarray(pose, dtype=float), np.asarray(joints, dtype=float)
        if pose.shape != (4,) or joints.shape != (4,) or not np.isfinite([pose, joints]).all():
            return {**evidence, "status": "INVALID_FEEDBACK"}
        yaw, shoulder, forearm, _ = np.radians(joints)
        upper, lower = geometry["rear_arm_length_mm"], geometry["forearm_length_mm"]
        radial = upper * math.sin(shoulder) + lower * math.cos(forearm) + bias[0]
        if radial <= 0:
            return {**evidence, "status": "FRAME_MISMATCH"}
        expected_z = upper * math.cos(shoulder) - lower * math.sin(forearm) + bias[2]
        xy_errors.append(math.hypot(pose[0] - radial * math.cos(yaw), pose[1] - radial * math.sin(yaw)))
        yaw_errors.append(abs(math.remainder(pose[3] - joints[0] - joints[3], 360)))
        offsets.append(pose[2] - expected_z)
        angles.append(joints[1:3])
    if not angles:
        return {**evidence, "status": "NEED_STATIONARY_POSES"}
    spread = np.ptp(angles, axis=0)
    rank = int(np.linalg.matrix_rank(angles - np.mean(angles, axis=0)))
    evidence.update(joint_rank=rank, joint_span_deg=spread.tolist(), max_xy_error_mm=max(xy_errors),
                    max_yaw_error_deg=max(yaw_errors), max_z_error_mm=float(max(map(abs, offsets))),
                    median_z_error_mm=float(np.median(offsets)), z_error_span_mm=float(np.ptp(offsets)))
    if (max(xy_errors) > 1 or max(yaw_errors) > 1 or max(map(abs, offsets)) > 1 or np.ptp(offsets) > .5):
        return {**evidence, "status": "FRAME_MISMATCH"}
    if len(angles) < 3:
        return {**evidence, "status": "NEED_STATIONARY_POSES"}
    if np.any(spread < 5) or rank < 2:
        return {**evidence, "status": "NEED_INDEPENDENT_JOINT_POSES"}
    shoulder_z = evidence["median_z_error_mm"]
    link = [upper, lower, shoulder_z + bias[2], bias[0]]
    joint_map = [[1, 0], [-1, 90], [-1, 0], [1, 0]]
    elbow_branch = -1
    try:
        joint_error = max(
            float(np.max(np.abs(inverse_kinematics(pose, link, np.asarray(joint_map), elbow_branch) - joints)))
            for pose, joints in samples
        )
    except RuntimeError:
        return {**evidence, "status": "FRAME_MISMATCH"}
    if joint_error > load_preset()["parameters"]["model_tolerance_deg"]["value"]:
        return {**evidence, "status": "FRAME_MISMATCH", "max_joint_error_deg": joint_error}
    return {**evidence, "status": "MATCHED", "shoulder_z_mm": shoulder_z,
            "kinematics_mm": [float(value) for value in link], "joint_map": joint_map,
            "elbow_branch": elbow_branch, "max_joint_error_deg": joint_error}


def manufacturer_frame(samples, bias, geometry=None, *, evidence=None):
    """Resolve the documented convention only after matching independent poses."""
    geometry = geometry or load_installation()["geometry"]
    if evidence is None:
        evidence = manufacturer_frame_evidence(samples, bias, geometry)
    if evidence["status"] != "MATCHED":
        return None
    shoulder_z = evidence["shoulder_z_mm"]
    return {"shoulder_z_mm": shoulder_z,
            "shoulder_above_mount_mm": geometry["shoulder_height_reference_mm"],
            **{key: evidence[key] for key in ("kinematics_mm", "joint_map", "elbow_branch")}, "tool_bias_mm": [float(value) for value in bias], "samples": len(samples)}


def mounted_assembly_drop(bounds, bias):
    """Conservative drop of the complete rigid upright assembly relative to firmware TCP."""
    components = ("suction_and_holder", "camera_enclosure", "camera_mount_and_cables")
    if bias is None or any(bounds.get(key) is None for key in components):
        return None
    boxes = np.asarray([bounds[key] for key in components], dtype=float)
    if boxes.shape != (3, 3, 2) or not np.isfinite(boxes).all() or np.any(boxes[:, :, 0] > boxes[:, :, 1]):
        raise ValueError("Invalid mounted assembly bounds")
    return max(0., float(bias[2] - boxes[:, 2, 0].min()))


def compare_table(evidence, measured, installation):
    if evidence["status"] == "MATCHED" and installation["station"]["table_same_plane_as_robot_mount"]:
        z = evidence["shoulder_z_mm"] - installation["geometry"]["shoulder_height_reference_mm"]
        evidence["calculated_table_z_mm"] = z
        if measured is not None:
            evidence.update(table_z_delta_mm=z-measured, table_z_mismatch=abs(z-measured) > 1)


def automatic_geometry(state, measurements=None):
    installation = load_installation()
    camera = (state.get("camera_controls") or {}).get("device") or {}
    camera_model = (camera.get("model") if state.get("color") else None) or installation["camera"].get("model")
    dimensions = installation["camera"]["dimensions_mm_by_sdk_name"].get(camera_model)
    samples = state.get("frame_samples", ()) if state.get("robot_feedback_fresh") else ()
    bias = state.get("tool_bias_mm")
    evidence = manufacturer_frame_evidence(samples, bias, installation["geometry"])
    frame = manufacturer_frame(samples, bias, installation["geometry"], evidence=evidence)
    measurements = measurements or {}
    candidate = state.get("pose_candidate")
    joints = state.get("pose_candidate_joints")
    distance = measurements.get("jacobian_probe_mm")
    probe = (tuple(joints), distance) if candidate and joints and distance and 1.6 < distance <= 10 else None
    floor_z = measurements.get("measured_table_z_mm")
    compare_table(evidence, floor_z, installation)
    if floor_z is None:
        floor_z = evidence.get("calculated_table_z_mm")
    if evidence.get("table_z_mismatch"):
        frame = None
    bounds = installation["mounted_bounds_mm"]
    components = ("suction_and_holder", "camera_enclosure", "camera_mount_and_cables")
    missing_mount = [key for key in components if bounds.get(key) is None]
    mounting_matches = (state.get("color") and dimensions is not None and camera.get("serial")
                        and camera["serial"] == bounds.get("verified_camera_serial")
                        and bias is not None and bounds.get("verified_tool_bias_mm") == bias)
    if not mounting_matches:
        missing_mount.append("installed_camera_and_tcp_identity")
    calculated_drop = mounted_assembly_drop(bounds, bias) if frame and mounting_matches else None
    drop, clearance = measurements.get("assembly_drop_mm"), measurements.get("table_clearance_mm")
    if drop is None:
        drop = calculated_drop
    min_z = floor_z + drop + clearance if None not in (floor_z, drop, clearance) else None
    model = model_reference(samples, limits=measurements.get("joint_limits_deg"),
                            coupled=measurements.get("joint_2_minus_3_limits_deg"), floor_z=min_z, probe=probe)
    alarm_active = bool(state.get("robot", {}).get("alarm_active"))
    native_candidate = frame if not alarm_active else None
    if not samples or not model.get("feedback_matches") or alarm_active:
        frame = None
    result = {"model": model, "alarm_active": alarm_active, "shoulder_height_reference_mm": installation["geometry"]["shoulder_height_reference_mm"],
              "table_z_candidate_mm": installation["geometry"]["table_z_candidate_mm"],
              "table_z_reference": installation["table_z_reference"],
              "coordinate_frame_verified": frame is not None, "native_frame_candidate": native_candidate, "frame_evidence": evidence, "frame": frame, "camera_dimensions": dimensions,
              "assembly_mounting_pending": missing_mount,
              "assembly_drop_mm": calculated_drop if frame else None}
    # Diagnostics use nominal lengths, independent of station approval and the FK fit.
    result["diagram"] = dict(side_mm=nominal_workspace()["side_mm"],
                             table_z_mm=measurements.get("measured_table_z_mm"),
                             drop_mm=measurements.get("assembly_drop_mm"), clearance_mm=clearance,
                             coupled=measurements.get("joint_2_minus_3_limits_deg"))
    if evidence["status"] not in ("NEED_TOOL_OFFSET", "UNSUPPORTED_TOOL_OFFSET", "INVALID_FEEDBACK"):
        lengths = [installation["geometry"][key] for key in ("rear_arm_length_mm","forearm_length_mm")]
        result["pose_diagnostics"] = [pose_errors(p, q, bias, lengths) for p, q in samples]
    if frame:
        result["table_z_mm"] = (frame["shoulder_z_mm"] - frame["shoulder_above_mount_mm"]
                                if installation["station"]["table_same_plane_as_robot_mount"] else None)
        if mounting_matches:
            contact = bounds.get("suction_contact_in_tcp_mm")
            if contact is not None and np.shape(contact) == (3,) and np.isfinite(contact).all():
                result["suction_contact_in_tcp_mm"] = list(contact)
                # Existing grasp planning applies a vertical contact correction only.
                if contact[0] == 0 and contact[1] == 0:
                    result["cup_z_offset_mm"] = -contact[2]
        pose = state.get("pose_candidate")
        if pose is None and state.get("robot_feedback_fresh"):
            pose = state.get("robot", {}).get("tcp")
        if pose is not None and drop is not None and floor_z is not None:
            result["clearance_at_pose_mm"] = pose[2] - floor_z - drop
    return result


def apply_automatic_geometry(measurements, reference, approved):
    """Return draft values and basis only when the readings agree with the chosen model."""
    values = dict(measurements)
    frame = reference["frame"]
    model_keys = ("kinematics_mm", "joint_map", "elbow_branch", "shoulder_above_mount_mm")
    if frame and reference.get("table_z_mm") is not None and all(
            values.get(key) is None or np.allclose(values[key], frame[key], atol=.001, rtol=0)
            for key in model_keys):
        values.update({key: frame[key] for key in model_keys})
        if values.get("assembly_drop_mm") is None and reference["assembly_drop_mm"] is not None:
            values["assembly_drop_mm"] = reference["assembly_drop_mm"]
        if values.get("cup_z_offset_mm") is None and reference.get("cup_z_offset_mm") is not None:
            values["cup_z_offset_mm"] = reference["cup_z_offset_mm"]
        return values, frame["tool_bias_mm"]
    if approved.get("verified_tool_bias_mm") is not None and all(
            values.get(key) == approved.get(key) for key in model_keys):
        return values, approved["verified_tool_bias_mm"]
    return values, None
