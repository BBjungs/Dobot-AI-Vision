"""Read-only evidence selection and planning. Only Cycle owns the robot."""
from hashlib import sha256
from itertools import combinations
import json
import math
import time

import numpy as np

from .commissioning import numeric_shape
from .reference import compare_table, load_installation, manufacturer_frame_evidence


def digest(data):
    return sha256(json.dumps(data, sort_keys=True, allow_nan=False).encode()).hexdigest()


def evaluate(records, bias, table):
    samples = [(r["tcp"], r["joints"]) for r in records]
    installation = load_installation()
    result = manufacturer_frame_evidence(samples, bias, installation["geometry"])
    compare_table(result, table, installation)
    return result


def record_error(row, robot, bias):
    if not isinstance(row, dict) or not all(numeric_shape(row.get(k), (4,)) for k in ("tcp", "joints")):
        return "Incomplete TCP or joint feedback"
    if row.get("source") != "GetPose" or row.get("motion_completion") not in ("STATIONARY_READBACK", "ARRIVED"):
        return "Missing stationary or queue completion evidence"
    if not all(robot.get(k) and robot[k] == row.get(k) for k in ("device_serial", "firmware")):
        return "Robot identity or firmware missing or changed"
    if bias is None or row.get("tool_bias_mm") != bias:
        return "TCP offset missing or changed"
    if row.get("alarm_active") is not False or row.get("alarm_bits") != "00"*16:
        return "Alarm active or bitmap unavailable"
    stamp = row.get("received_at_s")
    if type(stamp) not in (float, int) or not 0 < stamp <= time.time():
        return "Missing or invalid feedback timestamp"
    if row["motion_completion"] == "ARRIVED":
        queue = row.get("queue_status") or {}
        if not isinstance(queue, dict) or queue.get("arrived") is not True or not queue.get("requested") or queue["requested"] != queue.get("current"):
            return "Incomplete motion queue evidence"
    return ""


def select_records(draft, live, robot, bias):
    selected, rejected = [], []
    history = draft.get("calibration_evidence") or {}
    saved = history.get("records", []) if isinstance(history, dict) else []
    obs = draft.get("observations") or {}
    legacy = sum(bool(obs.get(k)) for k in ("current_joints_deg", "observation_candidate_joints_deg"))
    if legacy:
        rejected.append(f"{legacy} legacy poses lack per-pose alarm, timestamp and completion evidence")
    for row in reversed([*(saved if isinstance(saved, list) else []), *live]):
        reason = record_error(row, robot, bias)
        if reason:
            rejected.append(reason)
        elif all(math.dist(row["joints"][1:3], r["joints"][1:3]) >= 1 for r in selected):
            selected.append(row)
        if len(selected) == 6:
            break
    return selected[::-1], list(dict.fromkeys(rejected))


def shortest(records, candidates, bias, table):
    """Only approved independent out-and-back legs can be omitted/reordered."""
    for count in range(min(len(candidates), 6-len(records))+1):
        for extra in combinations(candidates, count):
            trial = [*records, *extra]
            if any(math.dist(a["joints"][1:3], b["joints"][1:3]) < 1 for a,b in combinations(trial, 2)):
                continue
            check = evaluate(trial, bias, table)
            if check["status"] == "MATCHED" and check.get("table_z_mismatch") is False:
                return list(extra)
    return None


def approved_legs(station):
    if station is None:
        raise ValueError("Missing verified motion profile and accepted calibration routes")
    values = station.values
    routes = values.get("calibration_routes")
    if not isinstance(routes, dict) or routes.get("independent_round_trips_verified") is not True:
        raise ValueError("Missing independently accepted calibration round trips")
    data = {k:v for k,v in values.items() if k != "calibration_routes"}
    if (not routes.get("acceptance_id") or routes.get("profile_sha256") != digest(data)
            or routes.get("route_sha256") != digest([routes.get("bounds_mm"), routes.get("poses_mm_deg")])):
        raise ValueError("Calibration acceptance does not match profile and route data")
    if (station.observe is None or station.coupled is None or station.model_guard is None
            or station.minimum_tcp_z is None or not numeric_shape(values.get("measured_table_z_mm"))
            or not numeric_shape(values.get("verified_tool_bias_mm"), (3,))
            or not values.get("robot_serial") or not values.get("robot_firmware")):
        raise ValueError("Verify identity, model, TCP, table, joint coupling and observation pose")
    poses = routes.get("poses_mm_deg")
    if (not numeric_shape(routes.get("bounds_mm"), (3,2)) or not isinstance(poses, list)
            or not 1 <= len(poses) <= 12 or not numeric_shape(poses, (len(poses),4))):
        raise ValueError("Invalid calibration envelope or pose list")
    bounds = np.asarray(routes["bounds_mm"])
    if np.any(bounds[:,0] >= bounds[:,1]) or np.any(bounds[:,0] < station.workspace[:,0]) or np.any(bounds[:,1] > station.workspace[:,1]):
        raise ValueError("Calibration envelope exceeds approved workspace")
    legs = []
    for pose in np.asarray(poses, dtype=float):
        for end in (station.observe, pose):
            check_bounds(bounds, end)
        station.check_segment(station.observe, pose)
        station.check_segment(pose, station.observe)
        legs.append(dict(tcp=pose.tolist(), joints=station.inverse(pose).tolist()))
    return bounds, legs


def check_bounds(bounds, pose):
    if not np.isfinite(pose).all() or np.any(pose[:3] < bounds[:,0]) or np.any(pose[:3] > bounds[:,1]):
        raise RuntimeError("TCP outside dedicated calibration envelope")


def plan(station, draft, records, robot, bias, fresh):
    rows, rejected = select_records(draft, records, robot, bias)
    table = (draft.get("motion") or {}).get("measured_table_z_mm")
    evidence = evaluate(rows, bias, table)
    result = dict(records=rows, rejected=rejected, evidence=evidence, poses=[], minimum_additional=max(0,3-len(rows)),
                  stage="PLAN_CALIBRATION", blockers=[])
    blockers = result["blockers"]
    if not fresh or not robot.get("connected"):
        blockers.append("Fresh live robot feedback required")
    if robot.get("alarm_active") is not False or robot.get("alarm_bits") != "00"*16:
        blockers.append("Native alarm active or unavailable")
    if evidence["status"] == "MATCHED":
        result["stage"] = "REVIEW_REQUIRED"
        blockers.append("Review table discrepancy" if evidence.get("table_z_mismatch") else "Samples sufficient; review before Jacobian")
        return result
    result["minimum_additional"] = max(1,3-len(rows))
    if evidence["status"] not in ("NEED_STATIONARY_POSES","NEED_INDEPENDENT_JOINT_POSES"):
        blockers.append(evidence["status"])
    try:
        bounds, legs = approved_legs(station)
        result["bounds_mm"] = bounds.tolist()
        if not rows or not fresh or not records or rows[-1] != records[-1]:
            raise ValueError("Capture a fresh stationary sample at observation first")
        if (table != station.values["measured_table_z_mm"] or bias != station.values["verified_tool_bias_mm"]
                or any(draft["motion"].get(k) != station.values.get(k) for k in
                       ("tool_mass_g","assembly_drop_mm","table_clearance_mm"))):
            raise ValueError("Draft geometry differs from accepted profile")
        for row in rows:
            station.check_feedback(np.asarray(row["tcp"]), row["joints"])
        if not numeric_shape(robot.get("tcp"), (4,)) or math.dist(robot["tcp"], station.observe) > .15:
            raise ValueError("Start at accepted calibration origin")
        check_bounds(bounds, np.asarray(robot["tcp"]))
        extra = shortest(rows, legs, bias, table)
        if not extra:
            raise ValueError("Accepted routes cannot resolve sample diversity or model mismatch")
        result.update(poses=[row["tcp"] for row in extra], minimum_additional=len(extra),
                      origin=station.observe.tolist(), acceptance_id=station.values["calibration_routes"]["acceptance_id"])
        if not blockers:
            result["stage"] = "WAIT_FOR_AUTHORIZATION"
            result["token"] = digest([station.values, rows, result["poses"]])
    except (ValueError, RuntimeError, TypeError, KeyError, ArithmeticError) as error:
        blockers.append(str(error))
    return result


def simulation():
    """Fixed virtual joint fixtures. No Cycle, driver, draft or measured input."""
    geometry = load_installation()["geometry"]
    table = -geometry["shoulder_height_reference_mm"]
    bias = [0., 0., 0.]
    virtual = []
    for shoulder, forearm in ((20,25), (30,40), (40,30)):
        a,b = np.radians([shoulder,forearm])
        upper, lower = geometry["rear_arm_length_mm"], geometry["forearm_length_mm"]
        virtual.append(dict(tcp=[upper*np.sin(a)+lower*np.cos(b), 0., upper*np.cos(a)-lower*np.sin(b), 0.],
                            joints=[0.,shoulder,forearm,0.]))
    rows = virtual[:1]
    extra = shortest(rows, virtual[1:], bias, table)
    if not extra:
        return dict(source="SIMULATION", stage="REVIEW_REQUIRED")
    for row in extra:
        rows.append(row)
        result = evaluate(rows, bias, table)
    return dict(source="SIMULATION", stage="COMPLETE", evidence=result, additional=len(extra))
