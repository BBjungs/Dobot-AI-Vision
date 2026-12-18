import argparse
from datetime import datetime, timezone
from concurrent.futures import Future, TimeoutError as ApprovalTimeout
import hashlib
import hmac
from ipaddress import IPv4Address
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import logging
import math
import os
from pathlib import Path
import signal
import socket
import ssl
import time
import subprocess
from socketserver import UnixStreamServer, StreamRequestHandler
from threading import Lock, Thread
from urllib.parse import urlsplit

import cv2
import yaml
from wsproto import ConnectionType, WSConnection
from wsproto.events import AcceptConnection, BytesMessage, CloseConnection, Ping, TextMessage
from wsproto.utilities import RemoteProtocolError

from . import calibration
from .auth import DashboardAuth, ROLES, atomic_write, read_accounts
from .commissioning import MEASUREMENTS, approved_candidate, draft_parameter_metadata, draft_payload, measured_values, read_draft, reusable_operator_safety, saved_observation, station_inventory, calibrated_camera_transform
from .interlock import live_feedback_path
from .lan import DirectAccess, LocalConsole, MODES, PRIVATE_RANGES, TAILSCALE_RANGE
from .reference import (INSTALLATION_PATH, PRESET_PATH, VISION_FIELDS, apply_automatic_geometry,
                        automatic_geometry, commissioning_envelope, estimate_plane, fixed_station_config, load_installation, load_preset, payload_totals,
                        reference_details, workspace_preview)


COMMANDS = {
    "disconnect": ("disconnect", None),
    "read-joints": ("connect", None), "read-alarms": ("connect", None),
    "connect": ("connect", None), "red": ("color", "red"), "station-color": ("color", "station"),
    "sample-red": ("color", "sample"), "reset": ("reset", None),
    "test-connection": ("test-serial", None), "read-tcp": ("connect", None),
    "read-tool-bias": ("read-tool-bias", None),
    "camera-auto": ("camera-auto", None), "save-camera": ("save-camera", None),
    "save-color": ("save-color", None),
    "capture-observation": ("capture-observation", None),
}
COLOR_TEACH_COMMANDS = {"teach-color", "cancel-teach-color", "save-color"}
FAULT_COMMANDS = {"connect", "disconnect", "read-tcp", "read-joints", "read-alarms",
                  "red", "station-color", "sample-red", "select-taught-color", "reset"}
REVIEW_COMMANDS = {"approve-observation", "auto-jacobian", "save-jacobian"}
MOTION_COMMANDS = {"start": "grab", "track": "track", "track-x": "track_x", "track-y": "track_y",
                   "approach": "approach"}


def source_version():
    digest = hashlib.sha256()
    root = Path(__file__).parent
    for source in sorted([*root.glob("*.py"), root / "dashboard.html"]):
        digest.update(source.name.encode() + b"\0" + source.read_bytes() + b"\0")
    for preset in (PRESET_PATH, INSTALLATION_PATH):
        digest.update(preset.name.encode() + b"\0" + preset.read_bytes() + b"\0")
    return digest.hexdigest()


def color_name(payload):
    name = (payload or {}).get("name")
    return name.strip() if isinstance(name, str) and 0 < len(name.strip()) <= 40 and name.isprintable() else ""


def command_reply(cycle, command, payload=None, *, teach_frame=None, teach_owner=None, grant=None):
    try:
        if command == "status":
            return cycle.status()
        if command == "stop":
            cycle.cancel.set()
        elif command == "auto-calibrate":
            if not payload or payload.get("confirmed") is not True or not isinstance(payload.get("plan_token"), str):
                raise RuntimeError("Confirm the reviewed calibration plan")
            cycle.request_start("calibrate", grant, plan_token=payload["plan_token"])
        elif command in MOTION_COMMANDS:
            if payload is not None and payload.get("confirmed") is not True:
                raise RuntimeError("Operator confirmation is required before starting motion")
            cycle.request_start(MOTION_COMMANDS[command], grant)
        elif command in REVIEW_COMMANDS:
            if not payload or payload.get("confirmed") is not True:
                raise RuntimeError("Operator confirmation is required")
            if command == "auto-jacobian":
                cycle.request_start("jacobian", grant)
            else:
                cycle.request(command, grant)
        elif command == "teach-color":
            if not color_name(payload) or (
                    not isinstance(payload.get("stamp"), str) or not all(
                        type(payload.get(axis)) in (int, float) and 0 <= payload[axis] <= 1 for axis in ("x", "y"))):
                raise RuntimeError("Select a color and a point in the captured image")
            if teach_frame is None or str(teach_frame.stamp) != payload["stamp"]:
                raise RuntimeError("Capture a fresh color frame before teaching")
            cycle.request("teach", {**payload, "name": color_name(payload), "frame": teach_frame, "owner": teach_owner})
        elif command == "cancel-teach-color":
            cycle.request("cancel-teach", teach_owner)
        elif command == "select-taught-color":
            name = color_name(payload)
            if name not in cycle.taught_colors:
                raise RuntimeError("Select a saved color")
            cycle.request("saved-color", name)
        elif command in COMMANDS:
            if command == "reset" and cycle.stop_unconfirmed:
                raise RuntimeError("Controller stop is unconfirmed. Inspect the station directly.")
            if command == "sample-red" and not cycle.camera.fresh(cycle.camera.rgb):
                raise RuntimeError("Fresh RGB is required to sample the red block")
            if command == "station-color" and not cycle.calibrated_lab:
                raise RuntimeError("Selected LAB profile is unavailable")
            if command == "save-color" and (reason := cycle.color_save_blocker()):
                raise RuntimeError(reason)
            cycle.request(*COMMANDS[command])
        else:
            raise RuntimeError("Unknown command")
        return {"accepted": True, "message": f"{command} requested"}
    except RuntimeError as error:
        return {"accepted": False, "message": str(error)}


def configured_motion(base_config, draft):
    motion = (base_config.get("motion") or {}).copy()
    calculated = (draft or {}).get("calculated_payload_fields", [])
    motion.update({field: value for field, value in ((draft or {}).get("motion") or {}).items()
                   if value is not None or field not in motion or field in calculated})
    return motion


def commissioning_draft(base_config, motion_template, camera_settings, state, workspace=None,
                        measurements=None, reviews=None, previous=None):
    metrics = state.get("camera_metrics") or {}
    robot = state["robot"] if state.get("robot_feedback_fresh", state["arm_connected"]) else {}
    camera_info = state.get("camera_info") or {}
    motion = {**motion_template, "camera_frame": metrics.get("optical_frame") or camera_info.get("optical_frame")}
    saved_station = configured_motion(base_config, previous)
    motion.update({field: value for field, value in saved_station.items()
                   if field in MEASUREMENTS or (field in motion_template and motion_template[field] is None)})
    if frame := metrics.get("optical_frame") or camera_info.get("optical_frame"):
        motion["camera_frame"] = frame
    if workspace is not None:
        motion["workspace_mm"] = workspace
    motion.update(measurements or {})
    if state["pose_candidate"] is not None:
        motion["observe_pose_mm_deg"] = state["pose_candidate"]
    if robot.get("port"):
        motion["port"] = robot["port"]
    vision = {**base_config["vision"], **(previous or {}).get("vision", {})}
    saved_profile = any(state["lab_source"] == f"Taught {name}" for name in state["saved_colors"])
    if state["color"] and (state["lab_source"] == "Sampled red preview" or saved_profile):
        vision["lab"] = state["lab"]
    vision["lab_verified"] = False
    saved_readback = (previous or {}).get("observations", {})
    observations = {
        "camera_connected": state["color"],
        "rgbd_synchronized": state["rgbd"],
        "camera_metrics": metrics,
        "camera_info": camera_info,
        "camera_controls": state.get("camera_controls") or {},
        "robot_usb_identity": robot.get("port"),
        "robot_name": robot.get("device_name"),
        "tool_bias_mm": state.get("tool_bias_mm") if robot else None,
        "robot_serial": robot.get("device_serial"),
        "saved_station_verified": state.get("station_verified", False),
        "saved_image_jacobian_px_per_mm": state.get("image_jacobian"),
        "selected_color": state["lab_source"],
        "robot_connected": state["arm_connected"],
        "robot_firmware": robot.get("firmware"),
        "current_tcp_mm_deg": robot.get("tcp"),
        "current_joints_deg": robot.get("joints"),
        "observation_candidate_joints_deg": (state.get("pose_candidate_joints") if state.get("pose_candidate")
            else (previous or {}).get("observations", {}).get("observation_candidate_joints_deg")),
        "target_px": state.get("target_px"),
        "target_id": state.get("target_id"),
        "target_lock": state.get("target_lock"),
    }
    if not robot:
        for key in ("robot_usb_identity", "robot_name", "robot_serial", "robot_firmware",
                    "tool_bias_mm", "current_tcp_mm_deg", "current_joints_deg"):
            observations[key] = saved_readback.get(key)
    if not observations["camera_connected"]:
        for key in ("camera_metrics", "camera_info", "camera_controls"):
            observations[key] = saved_readback.get(key, {})
    return {**base_config, "camera": camera_settings.copy(), "vision": vision, "motion": motion,
            "observations": observations, "reviews": reviews or {}}


COOKIE = "__Host-dobot_session"
DIRECT_COOKIE = "dobot_lan_session"
COOKIE_FLAGS = "Path=/; Secure; HttpOnly; SameSite=Strict"
CLEAR_COOKIE = f"{COOKIE}=; Max-Age=0; {COOKIE_FLAGS}"
DRAFT_LOCK = Lock()
MOTION_STARTS = {*MOTION_COMMANDS, "auto-jacobian", "auto-calibrate"}
OPERATOR_COMMANDS = {*COMMANDS, "teach-color", "select-taught-color", "cancel-teach-color"}
MOTION_ROLE_COMMANDS = {*MOTION_STARTS, *REVIEW_COMMANDS, "stop"}


def workspace_values(payload):
    workspace = payload.get("workspace")
    if workspace is None:
        return None
    if (not isinstance(workspace, list) or len(workspace) != 3
            or any(not isinstance(axis, list) or len(axis) != 2
                   or any(type(value) not in (int, float) or abs(value) > 100_000
                          or not math.isfinite(value) for value in axis)
                   or axis[0] >= axis[1] for axis in workspace)):
        raise ValueError("Enter ordered minimum and maximum bounds for X, Y and Z")
    return workspace


FRAME_FIELDS = ("kinematics_mm", "joint_map", "elbow_branch", "shoulder_above_mount_mm")


def automatic_station_draft(base_config, template, camera_settings, state, previous=None, payload=None):
    """Resolve the same draft for read, download and save. Only POST persists it."""
    previous, payload = previous or {}, payload or {}
    measurements, reviews = measured_values(payload)
    approved = base_config.get("motion") or {}
    draft = commissioning_draft(base_config, template, camera_settings, state, workspace_values(payload),
                                measurements, reviews, previous)
    if "calibration_evidence" in previous:
        draft["calibration_evidence"] = previous["calibration_evidence"]
    installation = load_installation()
    name = payload.get("station_name", previous.get("station_name", base_config.get("station_name", installation["station"]["name"])))
    if not isinstance(name, str) or not name.strip() or len(name) > 100 or not name.isprintable():
        raise ValueError("Invalid station profile name")
    use_vision = payload.get("use_reference_vision", previous.get("use_reference_vision", not approved.get("verified")))
    if type(use_vision) is not bool:
        raise ValueError("Invalid reference vision selection")
    draft.update(station_name=name.strip(), installation_draft=True, commissioning_reference_revision=2,
                 use_reference_vision=use_vision)
    details = reference_details(state, approved, previous)
    motion = draft["motion"]
    for key in sorted(MEASUREMENTS):
        motion.setdefault(key, None)
    if motion.get("feedback_path") is None:
        motion["feedback_path"] = live_feedback_path(
            motion.get("feedback_max_age_s") or details["suggestions"].get("feedback_max_age_s"))
    if motion.get("payload_limit_g") is None:
        motion["payload_limit_g"] = load_preset()["parameters"]["rated_payload_g"]["value"]
    for key, default in details["suggestions"].items():
        if (motion.get(key) is None or key == "joint_limits_deg" and key not in measurements) and key != "kinematics_mm":
            motion[key] = default
    if "joint_limits_deg" not in details["suggestions"] and "joint_limits_deg" not in measurements:
        motion["joint_limits_deg"] = None
    defaults = {key: installation["payload"][key] for key in ("object_weight_g", "camera_and_mount_weight_g")}
    saved_parts = dict(previous.get("payload_parts", {}))
    estimate = installation["payload"].get("reported_camera_and_mount_estimate_g")
    draft["reported_payload_estimates"] = {"camera_and_mount_weight_g": estimate}
    # Keep the reported estimate in provenance and exclude it from the measured load.
    if saved_parts.get("camera_and_mount_weight_g") == estimate and not previous.get("payload_scale_confirmed"):
        saved_parts["camera_and_mount_weight_g"] = None
    reuse_approved_mass = (not saved_parts and approved.get("verified") is True
                          and approved.get("tool_mass_g") is not None)
    if reuse_approved_mass:
        defaults["tool_mass_g"] = approved["tool_mass_g"]
    if saved_parts.get("camera_weight_g") is not None and saved_parts.get("camera_mount_weight_g") is not None:
        defaults["camera_and_mount_weight_g"] = saved_parts["camera_weight_g"] + saved_parts["camera_mount_weight_g"]
    if motion.get("part_mass_g") is not None:
        defaults["object_weight_g"] = motion["part_mass_g"]
    parts, _ = draft_payload(payload, {**previous, "payload_parts": {**defaults, **saved_parts}})
    for key in ("end_effector_weight_g", "additional_accessories_weight_g"):
        parts.setdefault(key, None)
    totals = payload_totals(parts, load_preset()["parameters"]["rated_payload_g"]["value"])
    motion.update(tool_mass_g=totals["tool_mass_g"], part_mass_g=totals["part_mass_g"])
    same_weighing = all(parts.get(key) == saved_parts.get(key) for key in parts)
    confirmed = payload.get("payload_scale_confirmed",
                            (previous.get("payload_scale_confirmed") and same_weighing) or
                            (reuse_approved_mass and not payload.get("payload_parts")))
    minimum_mass = (details["camera_mass_reference"] or {}).get("minimum_camera_weight_g", 0)
    whole = parts.get("tool_mass_g")
    camera = parts.get("camera_and_mount_weight_g")
    if camera is None and all(parts.get(k) is not None for k in ("camera_weight_g", "camera_mount_weight_g")):
        camera = parts["camera_weight_g"] + parts["camera_mount_weight_g"]
    weighed = whole if whole is not None else camera
    complete = whole is not None or (parts.get("end_effector_weight_g") or 0) > 0
    draft.update(payload_parts=parts, calculated_payload_fields=["tool_mass_g", "part_mass_g"],
                 payload_scale_confirmed=(confirmed is True and complete and (weighed or 0) > 0
                                          and weighed >= minimum_mass and totals["total_load_g"] is not None))
    if state.get("pose_candidate") is None and state.get("robot_feedback_fresh"):
        observation = saved_observation(previous, state["robot"], state.get("tool_bias_mm"))
        state = {**state, **observation}
        if not observation:
            draft["observations"]["observation_candidate_joints_deg"] = None
    elif state.get("pose_candidate") is None:
        stored = previous.get("observations", {})
        if stored.get("observation_candidate_joints_deg") is not None:
            for key in ("robot_serial", "robot_firmware", "tool_bias_mm"):
                draft["observations"][key] = stored.get(key)
    geometry = automatic_geometry(state, motion)
    draft["motion"], bias = apply_automatic_geometry(motion, geometry, approved)
    motion = draft["motion"]
    if bias is not None:
        model_hash = geometry["model"].get("sha256") if geometry["coordinate_frame_verified"] else approved.get("robot_model_sha256")
        draft["tool_frame_reference"] = {"verified_tool_bias_mm": bias, "model_sha256": model_hash}
    elif ((previous.get("tool_frame_reference") or {}).get("model_sha256") and
          all(previous.get("motion", {}).get(key) == motion.get(key)
              for key in ("kinematics_mm", "joint_map", "elbow_branch", "shoulder_above_mount_mm"))):
        draft["tool_frame_reference"] = previous["tool_frame_reference"]
    workspace_calculated = False
    if (geometry["frame"] and bias is not None and geometry.get("table_z_mm") is not None
            and motion.get("workspace_mm") is None
            and geometry["model"].get("workspace", {}).get("probe_paths_checked")):
        try:
            envelope = commissioning_envelope(motion, state.get("pose_candidate"), bias)
            motion["workspace_mm"] = envelope["bounds"]
            workspace_calculated = motion["workspace_mm"] is not None
            if not workspace_calculated:
                geometry["envelope_missing"] = envelope["missing"]
        except (ValueError, RuntimeError) as error:
            geometry["envelope_blocker"] = str(error)
    parameters = load_preset()["parameters"]
    if use_vision:
        draft["vision"].update({key: parameters[key]["value"] for key in VISION_FIELDS})
    draft["motion_draft"] = installation["motion_reference"].copy()
    for key in ("velocity_ratio_percent", "acceleration_ratio_percent"):
        if approved.get(key) is not None:
            draft["motion_draft"][key] = min(draft["motion_draft"][key], approved[key])
    draft["station_information"] = {key: installation[key] for key in ("station", "controller", "network")}
    draft["station_information"]["station"] = installation["station"].copy()
    draft["station_information"]["camera"] = {key: installation["camera"][key] for key in ("manufacturer", "type", "mounting")}
    draft["station_information"]["tool"] = {key: installation["tool"][key] for key in ("type", "model")}
    height_inputs = ("observe_pose_mm_deg", "place_pose_mm_deg", "pick_surface_z_mm", "cup_z_offset_mm",
                     "clearance_mm", "workspace_mm")
    inferred_height = None
    if (motion.get("safe_z_mm") is None and all(motion.get(key) is not None for key in height_inputs)
            and motion["clearance_mm"] > 0):
        height = max(motion["observe_pose_mm_deg"][2], motion["place_pose_mm_deg"][2] + motion["clearance_mm"],
                     max(motion["pick_surface_z_mm"]) + motion["cup_z_offset_mm"] + motion["clearance_mm"])
        if motion["workspace_mm"][2][0] <= height <= motion["workspace_mm"][2][1]:
            inferred_height = motion["safe_z_mm"] = height
    if "camera_registration" in payload:
        transform, residual = calibrated_camera_transform(payload["camera_registration"], state)
        motion["tool_from_camera"] = transform
        draft["camera_registration"] = {**payload["camera_registration"], "maximum_residual_mm": residual}
    elif previous.get("camera_registration") and motion.get("tool_from_camera") == previous["motion"].get("tool_from_camera"):
        draft["camera_registration"] = previous["camera_registration"]
    metadata = draft_parameter_metadata(draft, parameters)
    for key, value in motion.items():
        if value is None:
            continue
        if approved.get("verified") and approved.get(key) == value and key not in measurements:
            metadata[key] = {**metadata[key], "source_type": "STATION_APPROVED", "verification_status": "STATION_APPROVED",
                             "source_section": "Loaded console-approved profile"}
        elif bias is not None and geometry["frame"] and key in (
                "kinematics_mm", "joint_map", "elbow_branch", "shoulder_above_mount_mm"):
            metadata[key] = {**metadata[key], "source_type": "CALCULATED", "source_section": "RoboDK, firmware and dimension drawing"}
        elif (key in previous.get("parameter_metadata", {})
              and previous["parameter_metadata"][key].get("value") == value
              and previous["parameter_metadata"][key].get("source_type") in
              {"STATION_MEASURED", "USER_PROVIDED", "CALCULATED", "ROBOT_MODEL"}):
            metadata[key] = previous["parameter_metadata"][key]
    for key in ("assembly_drop_mm", "cup_z_offset_mm"):
        if (geometry.get(key) is not None and bias is not None and key not in measurements
                and motion.get(key) == geometry[key] and previous.get("motion", {}).get(key) is None
                and approved.get(key) is None):
            metadata[key].update(source_type="CALCULATED", source_section="Station-verified mounted bounds and firmware TCP")
    if workspace_calculated:
        metadata["workspace_mm"].update(source_type="CALCULATED", source_section="Local probe envelope")
    if inferred_height is not None:
        metadata["safe_z_mm"].update(source_type="CALCULATED", source_section="Measured pick, place and observation corridor")
    if draft.get("camera_registration"):
        metadata["tool_from_camera"].update(source_type="CALCULATED", source_section="Measured optical/TCP point registration")
    draft["parameter_metadata"] = metadata
    inventory = station_inventory(draft, details, geometry, state, approved)
    draft["parameter_metadata"].update({key: entry for key, entry in inventory["fields"].items() if not key.startswith("motion.")})
    draft["payload"] = {**parts, "manufacturer_rated_payload_g": parameters["rated_payload_g"]["value"],
                        "known_additional_load_g": inventory["fields"]["payload.known_additional_load_g"]["value"],
                        **totals, "verified": False}
    draft["table_geometry"] = {key: geometry.get(key) for key in
                               ("table_z_candidate_mm", "table_z_reference", "table_z_mm", "coordinate_frame_verified")}
    # Keep the last persisted datum separate from the live verification status.
    saved = previous.get("verified_table_datum")
    if saved and draft.get("tool_frame_reference") and draft["tool_frame_reference"] == previous.get("tool_frame_reference"):
        draft["verified_table_datum"] = saved
    frame = geometry["frame"]
    datum_ready = bool(frame and geometry["model"].get("sha256") and geometry.get("table_z_mm") is not None
                       and bias == frame["tool_bias_mm"] and all(motion[key] == frame[key] for key in FRAME_FIELDS))
    if frame and geometry.get("table_z_mm") is not None and not datum_ready:
        geometry["draft_frame_conflict"] = True
    if datum_ready:
        draft["verified_table_datum"] = {**draft["table_geometry"],
                                         "shoulder_height_reference_mm": geometry["shoulder_height_reference_mm"],
                                         **draft["tool_frame_reference"]}
    details["automatic_values"] = {key: motion[key] for key in
                                   ("workspace_mm", "safe_z_mm", "cup_z_offset_mm", "assembly_drop_mm")
                                   if motion.get(key) is not None and metadata[key]["source_type"] == "CALCULATED"}
    new_geometry = [key for key in ("workspace_mm", "assembly_drop_mm", "cup_z_offset_mm")
                    if key in details["automatic_values"] and previous.get("motion", {}).get(key) is None]
    details["datum_save_needed"] = datum_ready and (draft["verified_table_datum"] != saved or bool(new_geometry))
    details["new_geometry_fields"] = new_geometry
    mass_groups = {
        "camera_and_mount": (parts.get("camera_and_mount_weight_g") is not None
                             or all(parts.get(key) is not None for key in ("camera_weight_g", "camera_mount_weight_g"))),
        "suction": parts.get("end_effector_weight_g") is not None,
        "accessories": parts.get("additional_accessories_weight_g") is not None,
    }
    details["payload_components_pending"] = ([key for key, known in mass_groups.items() if not known]
                                             if totals["tool_mass_g"] is None else [])
    details["payload_scale_confirmed"] = draft["payload_scale_confirmed"]
    details.update(automatic_geometry=geometry, reported_payload_estimates=draft["reported_payload_estimates"], payload_parts=parts, inventory=inventory, station_name=draft["station_name"],
                   table_clearance_mm=motion.get("table_clearance_mm"),
                   measured_component_sum_g=payload_totals({**parts, "tool_mass_g": None}, parameters["rated_payload_g"]["value"])["tool_mass_g"])
    return draft, details


class DashboardServer(ThreadingHTTPServer):
    def __init__(self, address, handler, tls):
        self.tls = tls
        super().__init__(address, handler)

    def process_request_thread(self, request, address):
        if self.tls:
            request.settimeout(3)
            try:
                request = self.tls.wrap_socket(request, server_side=True)
            except OSError:
                self.shutdown_request(request)
                return
        super().process_request_thread(request, address)


def web_server(bind, port, cycle, *, auth=None, tls=None, https_origins=(), viewer_hosts=(),
               draft_path=None, direct=None, base_config=None, viewer_only=False):
    auth = auth if auth is not None else DashboardAuth()
    dashboard = Path(__file__).with_name("dashboard.html").read_bytes()
    version = source_version()
    try:
        host_model = Path("/proc/device-tree/model").read_text().strip("\0\n")
    except OSError:
        host_model = None
    config_dir = Path(__file__).resolve().parents[1] / "config"
    if base_config is None:
        base_config = yaml.safe_load((config_dir / "station.yaml").read_text())
    motion_template = yaml.safe_load((config_dir / "motion-profile.example.yaml").read_text())["motion"]
    draft_path = draft_path if draft_path is not None else config_dir / "station.commissioning.local.yaml"
    def calibration_draft():
        try:
            return read_draft(draft_path)[0]
        except yaml.YAMLError as error:
            raise ValueError("Invalid calibration draft") from error

    if not viewer_only:
        cycle.calibration_draft = calibration_draft
    export_routes = {"/station-profile.yaml", "/system-logs.txt", "/acceptance-report.md"}

    allowed_viewer_hosts = {bind, "127.0.0.1", "localhost", "jetson-dobot", *viewer_hosts}
    allowed_viewer_hosts.discard("0.0.0.0")

    class Handler(BaseHTTPRequestHandler):
        def setup(self):
            super().setup()
            self.connection.settimeout(3)

        def json_response(self, value, code=200, **headers):
            if code >= 400 and isinstance(value, dict):
                self.rejection_reason = value.get("message")
            self.respond("application/json", json.dumps(value, allow_nan=False).encode(), code, **headers)

        def reject(self, message, code):
            self.json_response({"accepted": False, "message": message}, code)

        def origin(self):
            hosts = self.headers.get_all("Host", [])
            if len(hosts) != 1:
                return None
            host = hosts[0]
            if not host or any(char not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789.-:"
                               for char in host):
                return None
            return ("https://" if tls else "http://") + host.lower()

        def allowed_origin(self, origin):
            if tls:
                return origin in https_origins
            suffix = "" if self.server.server_port == 80 else f":{self.server.server_port}"
            return origin in {f"http://{host}{suffix}" for host in allowed_viewer_hosts}

        def same_origin(self):
            origin = self.origin()
            return (origin is not None and self.headers.get_all("Origin", []) == [origin]
                    and self.allowed_origin(origin))

        def token(self):
            if not direct and (not tls or self.origin() not in https_origins):
                return None
            name = DIRECT_COOKIE if direct else COOKIE
            cookies = SimpleCookie()
            try:
                cookies.load(self.headers.get("Cookie", ""))
            except CookieError:
                return None
            return cookies[name].value if name in cookies else None

        def session(self, token=None):
            if direct:
                return direct.session(token, self.client_address[0])
            return auth.session(token)

        def peer_allowed(self):
            if direct and not direct.permits(self.client_address[0], viewer_only=viewer_only):
                self.reject("Client address is outside the station control network", 403)
                return False
            return True

        def read_only(self):
            return bool(direct and (viewer_only or not direct.permits_control(self.client_address[0])))

        def session_status(self, session):
            if direct:
                status = direct.status(session)
                if self.read_only():
                    status.update(mode="monitor", read_only=True)
                return {"direct": True, **status, "authenticated": session is not None,
                        "csrf": session.csrf if session else None}
            origin = self.origin()
            hostname = urlsplit(origin).hostname if origin else None
            https_url = next((value for value in https_origins if urlsplit(value).hostname == hostname),
                             https_origins[0] if https_origins else None)
            return {"role": session.role if session else "viewer", "authenticated": session is not None,
                    "login_enabled": bool(tls and auth.accounts), "https_url": https_url,
                    "csrf": session.csrf if session else None}

        def require_role(self, session, role):
            if session is None:
                self.reject("Dashboard session required" if direct else "Login Required", 401)
            elif direct:
                if role == "viewer" or not self.read_only():
                    return True
                self.reject("Dashboard access is read-only", 403)
            elif ROLES[session.role] < ROLES[role]:
                self.reject("Insufficient Permission", 403)
            else:
                return True
            return False

        def audit(self, session, action, outcome):
            if direct:
                logging.info("LAN dashboard action=%s peer=%s outcome=%s", action, self.client_address[0], outcome)
                return
            logging.info("Dashboard action=%s account=%s role=%s peer=%s outcome=%s", action,
                         session.username if session else "-", session.role if session else "viewer",
                         self.client_address[0], outcome)

        def download_draft(self):
            if draft_path.is_file():
                data = draft_path.read_bytes()
            else:
                draft, _ = automatic_station_draft(base_config, motion_template, cycle.camera.settings,
                                                   {**cycle.status(), "frame_samples": cycle.frame_samples})
                data = yaml.safe_dump(draft, sort_keys=False).encode()
            self.respond("application/yaml; charset=utf-8", data, filename="station.commissioning.yaml")

        def download_export(self, route):
            if route == "/station-profile.yaml":
                config = base_config.copy()
                if not cycle.station or (config.get("motion") or {}).get("verified") is not True:
                    self.reject("No approved station profile", 404)
                    return
                self.respond("application/yaml", yaml.safe_dump(config, sort_keys=False).encode(),
                             filename="station.approved.yaml")
            elif route == "/acceptance-report.md":
                try:
                    data = (config_dir.parent / "docs" / "activation-acceptance.md").read_bytes()
                except OSError:
                    self.reject("No acceptance report on this station", 404)
                    return
                self.respond("text/markdown; charset=utf-8", data, filename="activation-acceptance.md")
            else:
                try:
                    journal = subprocess.run(
                        ["journalctl", "--user", "-u", "dobot-vision.service", "-n", "150",
                         "--no-pager", "--output=short-iso", "--quiet"],
                        capture_output=True, timeout=3, check=False)
                    if journal.returncode or not journal.stdout.strip():
                        raise OSError("Journal unavailable")
                    data = journal.stdout[-128_000:]
                    filename = "dobot-vision.journal.txt"
                except (OSError, subprocess.TimeoutExpired):
                    try:
                        with (config_dir.parent / "log" / "runtime" / "latest" / "launch.log").open("rb") as log:
                            data = log.read(128_000)
                        filename = "dobot-vision.launch.txt"
                    except OSError:
                        self.reject("System logs are unavailable", 404)
                        return
                self.respond("text/plain; charset=utf-8", data, filename=filename)

        def do_GET(self):
            route = self.path.partition("?")[0]
            if not self.peer_allowed():
                return
            if not self.allowed_origin(self.origin()):
                self.reject("Unrecognized dashboard host", 421)
                return
            preview = cycle.preview
            if route == "/":
                self.respond("text/html; charset=utf-8", dashboard)
            elif route == "/api/status":
                self.json_response(self.web_status(self.session(self.token())))
            elif route == "/api/session":
                token = self.token()
                if direct:
                    if self.headers.get("Sec-Fetch-Site") == "cross-site":
                        self.reject("Dashboard origin rejected", 403)
                        return
                    session = direct.session(token, self.client_address[0], create=True)
                    if session is None:
                        self.reject("Dashboard session limit reached", 503)
                        return
                    cookie = (f"{DIRECT_COOKIE}={session.token}; Path=/; HttpOnly; SameSite=Strict"
                              if token != session.token else None)
                else:
                    session = self.session(token)
                    cookie = CLEAR_COOKIE if token and not session else None
                self.json_response(self.session_status(session), cookie=cookie)
            elif route == "/ws/status":
                self.websocket()
            elif route == "/commissioning-draft.yaml":
                session = self.session(self.token())
                if self.require_role(session, "operator"):
                    self.download_draft()
                    self.audit(session, "download-draft", "ok")
            elif route == "/api/calibration-simulation":
                if self.require_role(self.session(self.token()), "operator"):
                    from .dry_run import exercise
                    self.json_response({**calibration.simulation(), "dry_run": exercise()})
            elif route in {"/api/commissioning-draft", "/api/commissioning-reference"}:
                session = self.session(self.token())
                if self.require_role(session, "operator"):
                    try:
                        draft, version = read_draft(draft_path)
                    except FileNotFoundError:
                        draft, version = {}, None
                    except (ValueError, yaml.YAMLError):
                        self.reject("Save a new commissioning draft", 409)
                        return
                    try:
                        records, samples = cycle.frame_snapshot()
                        resolved, details = automatic_station_draft(base_config, motion_template, cycle.camera.settings,
                            {**cycle.status(), "frame_samples": samples}, draft)
                    except (ValueError, RuntimeError) as error:
                        self.reject(str(error), 409)
                        return
                    if route == "/api/commissioning-reference":
                        plan = cycle.calibration_preview(draft)
                        self.json_response({**details, "revision": version, "frame_records": records,
                                            "calibration_plan": plan, "calibration_run": cycle.calibration_run})
                    else:
                        self.json_response({key: resolved[key] for key in
                            ("motion", "station_name", "payload_scale_confirmed", "use_reference_vision")} |
                            {"revision": version})
            elif route in export_routes:
                session = self.session(self.token())
                if self.require_role(session, "operator"):
                    self.download_export(route)
                    self.audit(session, "download-" + route[1:], "requested")
            elif route == "/frame.jpg" and preview and cycle.camera.fresh(preview[0]):
                self.respond("image/jpeg", preview[1], frame_stamp=str(preview[0].stamp))
            elif route == "/depth.jpg" and (depth := cycle.depth_preview) and cycle.camera.fresh(depth[0]):
                self.respond("image/jpeg", depth[1], frame_stamp=str(depth[0].stamp))
            else:
                self.send_error(404)

        def do_POST(self):
            route = self.path
            if not self.peer_allowed():
                return
            if self.read_only():
                self.reject("Dashboard access is read-only", 403)
                return
            access_routes = {"/api/release-motion"} if direct else {"/api/login", "/api/logout"}
            if route not in {"/api/command", "/api/teach-frame", "/api/commissioning-draft",
                             "/api/workspace-preview", "/api/surface-preview", "/api/automatic-setup"} | access_routes:
                self.send_error(404)
                return
            if not tls and not direct:
                self.reject("HTTPS is required for operator access", 403)
                return
            if not self.same_origin():
                self.reject("Dashboard origin rejected", 403)
                return
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if not 0 < length <= (32768 if route == "/api/commissioning-draft" else 4096) or self.headers.get_content_type() != "application/json":
                    raise ValueError
                payload = json.loads(self.rfile.read(length))
                if not isinstance(payload, dict):
                    raise ValueError
            except (ValueError, TimeoutError):
                self.reject("Invalid JSON payload", 400)
                return

            if direct and route == "/api/command" and payload.get("command") == "stop":
                self.audit(None, "stop", "accepted")
                self.json_response(command_reply(cycle, "stop"))
                return

            token = self.token()
            if route == "/api/login":
                if not auth.accounts:
                    self.reject("Dashboard accounts are unavailable", 503)
                    return
                code, new_token, session = auth.login(self.client_address[0], payload.get("username"),
                                                      payload.get("password"), token)
                self.audit(session, "login", code)
                if session:
                    self.json_response(self.session_status(session),
                                       cookie=f"{COOKIE}={new_token}; Max-Age={auth.session_seconds}; {COOKIE_FLAGS}")
                else:
                    self.reject("Too many login attempts. Try again in one minute" if code == 429
                                else "Invalid username or password", code)
                return

            session = self.session(token)
            if not self.require_role(session, "viewer"):
                return
            csrf = self.headers.get("X-CSRF-Token", "").encode("latin1")
            if not hmac.compare_digest(csrf, session.csrf.encode("ascii")):
                self.reject("CSRF validation failed", 403)
                return
            if route == "/api/release-motion":
                try:
                    direct.release_motion(session, cycle)
                except RuntimeError as error:
                    self.reject(str(error), 409)
                    return
                self.audit(session, "release-motion", "ok")
                self.json_response({"accepted": True, "message": "Motion control released"})
                return
            if route == "/api/logout":
                auth.logout(token)
                self.audit(session, "logout", "ok")
                self.json_response(self.session_status(None),
                                   cookie=CLEAR_COOKIE)
                return
            if route == "/api/command":
                self.handle_command(session, payload)
                return
            if not self.require_role(session, "operator"):
                self.audit(session, route, "denied")
                return
            if direct and direct.status(session)["mode"] == "monitor":
                self.reject("Switch to Commissioning Mode at the station console", 409)
                return
            teaching_in_fault = route == "/api/teach-frame" and cycle.phase == "FAULT"
            if cycle.arm is not None or (cycle.phase != "IDLE" and not teaching_in_fault):
                self.reject("Station must be idle and disarmed", 409)
                return
            if route == "/api/automatic-setup":
                if set(payload) != {"revision"}:
                    self.reject("Automatic setup requires the draft revision", 400)
                    return
                finished = Future()
                try:
                    cycle.request("setup-readback", finished)
                    finished.result(timeout=25)
                except (RuntimeError, ApprovalTimeout) as error:
                    self.reject(str(error) or "Robot readback timed out", 409)
                    return
                if cycle.phase != "IDLE" or cycle.arm or (direct and direct.status(session)["mode"] == "monitor"):
                    self.reject("Station must be idle and disarmed in commissioning mode", 409)
                    return
                self.save_draft(session, payload, automatic=True)
            elif route == "/api/commissioning-draft" and payload.get("capture_observation") is True:
                if set(payload) != {"revision", "capture_observation"}:
                    self.reject("Capture requires only the draft revision", 400)
                    return
                captured = Future()
                try:
                    cycle.request("capture-observation", captured)
                    pose, joints = captured.result(timeout=8)
                except (RuntimeError, ApprovalTimeout) as error:
                    captured.cancel()
                    self.reject(str(error) or "Observation capture timed out", 409)
                    return
                self.save_draft(session, payload, capture=(pose, joints))
            elif route == "/api/teach-frame":
                self.capture_frame(session)
            elif route == "/api/workspace-preview":
                try:
                    measurements, _ = measured_values(payload)
                    try:
                        previous, _ = read_draft(draft_path)
                    except FileNotFoundError:
                        previous = {}
                    state = {**cycle.status(), "frame_samples": cycle.frame_samples}
                    resolved, _ = automatic_station_draft(base_config, motion_template, cycle.camera.settings, state, previous)
                    measurements = {**resolved["motion"], **measurements}
                    active = base_config.get("motion") or {}
                    if state.get("pose_candidate") is None and state.get("robot_feedback_fresh"):
                        state.update(saved_observation(resolved, state["robot"], state.get("tool_bias_mm")))
                    geometry = automatic_geometry(state, measurements)
                    values, bias = apply_automatic_geometry(measurements, geometry, active)
                    result = workspace_preview(values, active)
                    result["automatic_geometry"] = geometry
                    envelope = commissioning_envelope(values, state.get("pose_candidate"), bias)
                    if envelope["bounds"] and not (geometry["coordinate_frame_verified"]
                            and geometry["model"].get("workspace", {}).get("probe_paths_checked")):
                        envelope = {"bounds": None, "missing": ["verified_model_probe_paths"]}
                    result["commissioning_envelope"] = envelope
                    self.json_response(result)
                except (RuntimeError, TypeError, ValueError) as error:
                    self.reject(str(error), 400)
            elif route == "/api/surface-preview":
                frame = cycle.registered_frame()
                if not cycle.camera.fresh(frame):
                    self.reject("Fresh registered RGB-D is required", 409)
                    return
                try:
                    self.json_response(estimate_plane(frame))
                except (ValueError, cv2.error) as error:
                    self.reject(str(error), 409)
            else:
                self.save_draft(session, payload)

        def capture_frame(self, session):
            frame = cycle.camera.rgb
            if not cycle.camera.fresh(frame):
                self.reject("Camera Disconnected or RGB is stale", 409)
                return
            ok, jpg = cv2.imencode(".jpg", frame.bgr)
            if not ok:
                self.reject("Could not encode the camera frame", 500)
                return
            session.teach_frame = frame
            self.audit(session, "capture-teach-frame", "ok")
            self.respond("image/jpeg", jpg.tobytes(), frame_stamp=str(frame.stamp))

        def save_draft(self, session, payload, automatic=False, capture=None):
            try:
                with DRAFT_LOCK:
                    try:
                        previous, revision = read_draft(draft_path)
                    except FileNotFoundError:
                        previous, revision = None, None
                    if "revision" in payload and payload["revision"] != revision:
                        self.reject("Draft changed on disk. Reload before saving", 409)
                        return
                    evidence_only = payload.get("save_calibration") is True
                    if evidence_only and (not previous or set(payload) != {"revision", "save_calibration"}):
                        raise ValueError("Save the station draft first and send only its revision")
                    datum_only = payload.get("save_verified_datum") is True
                    if datum_only and set(payload) != {"revision", "save_verified_datum"}:
                        raise ValueError("Datum save requires only the draft revision")
                    state = {**cycle.status(), "frame_samples": cycle.frame_samples}
                    if capture and (cycle.phase != "IDLE" or cycle.arm or
                                    (direct and direct.status(session)["mode"] == "monitor") or
                                    capture != (state["pose_candidate"], state["pose_candidate_joints"])):
                        self.reject("Station changed during observation capture", 409)
                        return
                    draft, details = automatic_station_draft(base_config, motion_template, cycle.camera.settings,
                                                            state, previous, payload)
                    if evidence_only:
                        cycle.require_idle()
                        plan = cycle.calibration_preview(previous)
                        run = cycle.calibration_run
                        rows = plan["records"]
                        if not rows and run.get("stage") == "REVIEW_REQUIRED":
                            rows = run["records"]
                        if not rows:
                            raise ValueError("No matching calibration samples")
                        draft = previous
                        evidence = calibration.evaluate(rows, rows[-1]["tool_bias_mm"],
                                                        draft["motion"].get("measured_table_z_mm"))
                        draft["calibration_evidence"] = dict(records=rows, evidence=evidence, run=run,
                            rejected=plan["rejected"], saved_at_s=time.time(), source_sha256=version,
                            jacobian_candidate=state.get("jacobian_candidate"))
                    if datum_only:
                        if not details["datum_save_needed"]:
                            self.reject("No new verified table datum", 409)
                            return
                        if previous:
                            # Retain unrelated measurements, observations and operator edits.
                            for key in ("table_geometry", "verified_table_datum", "tool_frame_reference"):
                                previous[key] = draft[key]
                            geometry_fields = (*FRAME_FIELDS, *details["new_geometry_fields"])
                            geometry_changed = any(previous["motion"].get(key) != draft["motion"].get(key)
                                                   for key in geometry_fields)
                            for key in geometry_fields:
                                previous["motion"][key] = draft["motion"][key]
                            metadata = previous.setdefault("parameter_metadata", {})
                            for key in (*FRAME_FIELDS, *details["new_geometry_fields"], "geometry.table_z_mm", "geometry.table_z_candidate_mm"):
                                metadata[key] = draft["parameter_metadata"][key]
                            if geometry_changed:
                                previous["reviews"] = {}
                            draft = previous
                    document = yaml.safe_dump(draft, sort_keys=False, allow_unicode=True)
                    if revision:
                        backup = draft_path.with_name(f"{draft_path.name}.{revision}.bak")
                        original = draft_path.read_bytes()
                        if hashlib.sha256(original).hexdigest() != revision:
                            raise ValueError("Draft changed before backup")
                        if not backup.exists():
                            atomic_write(backup, original.decode())
                        if backup.read_bytes() != original:
                            raise ValueError("Station draft backup mismatch")
                    atomic_write(draft_path, document)
                    revision = hashlib.sha256(document.encode()).hexdigest()
            except (ValueError, RuntimeError, yaml.YAMLError) as error:
                self.reject(str(error), 400)
                return
            except OSError:
                logging.exception("Could not save station draft")
                self.reject("Could not save station draft", 500)
                return
            self.audit(session, "automatic-setup" if automatic else "save-draft", "ok")
            reply = {"accepted": True, "message": "Unverified station draft saved", "revision": revision,
                     "payload_scale_confirmed": draft.get("payload_scale_confirmed") is True}
            if automatic:
                reply.update(pending=details["inventory"]["pending"], measurements_pending=details["inventory"]["measurements_pending"])
            self.json_response(reply)

        def handle_command(self, session, payload):
            command = payload.get("command")
            if not isinstance(command, str) or command not in OPERATOR_COMMANDS | MOTION_ROLE_COMMANDS | {"status"}:
                self.reject("Unknown dashboard command", 400)
                return
            role = ("motion_operator" if command in MOTION_ROLE_COMMANDS else
                    "viewer" if command == "status" else "operator")
            if not self.require_role(session, role):
                self.audit(session, command, "denied")
                return
            if direct and command not in {"status", "stop"} and direct.status(session)["mode"] == "monitor":
                self.reject("Switch to Commissioning Mode at the station console", 409)
                return
            if (command in MOTION_STARTS or direct and command in REVIEW_COMMANDS) and cycle.monitor_only:
                self.audit(session, command, "motion-disabled")
                self.reject("Motion Disabled (Monitor Only)", 409)
                return
            if command not in {"stop", "status"} | MOTION_STARTS and (
                    cycle.arm is not None or (cycle.phase != "IDLE" and
                    not (cycle.phase == "FAULT" and command in FAULT_COMMANDS | COLOR_TEACH_COMMANDS))):
                self.audit(session, command, "station-busy")
                self.reject("Station must be idle and disarmed", 409)
                return
            def submit(grant=None):
                return command_reply(cycle, command, payload, teach_frame=session.teach_frame,
                                     teach_owner=session.csrf, grant=grant)

            try:
                if direct and command == "approve-observation":
                    with direct.lock:
                        if not cycle.station or cycle.pose_candidate is None:
                            raise RuntimeError("Capture TCP and load the verified station safety profile first")
                        result = (submit(("review", direct.revision)) if direct.mode == "commissioning"
                                  else direct.submit_motion(session, submit))
                else:
                    result = direct.submit_motion(session, submit) if direct and command in MOTION_ROLE_COMMANDS else submit()
            except RuntimeError as error:
                result = {"accepted": False, "message": str(error)}
            self.audit(session, command, "accepted" if result.get("accepted", True) else "rejected")
            self.json_response(result, 200 if result.get("accepted", True) else 409)

        def web_status(self, session):
            access = self.session_status(session)
            access.pop("csrf")
            return {**cycle.status(), "host_model": host_model, "access": access, "source_sha256": version,
                    "configuration_mode": base_config.get("configuration_mode"), "station_name": base_config.get("station_name")}

        def websocket(self):
            if self.headers.get("Upgrade", "").lower() != "websocket":
                self.send_error(426)
                return
            if not self.same_origin():
                self.reject("Dashboard origin rejected", 403)
                return
            token = self.token()
            session = self.session(token)
            if (direct or token) and session is None:
                self.reject("Session expired", 401)
                return
            ws = WSConnection(ConnectionType.SERVER)
            try:
                ws.initiate_upgrade_connection([(k.encode(), v.encode("latin1")) for k, v in self.headers.items()],
                                               self.path)
                self.connection.sendall(ws.send(AcceptConnection()))
            except RemoteProtocolError:
                self.send_error(400)
                return
            self.log_request(101)
            self.close_connection = True
            self.connection.settimeout(0.3)
            try:
                while not cycle.shutdown.is_set():
                    if session and self.session(token) is not session:
                        self.connection.sendall(ws.send(CloseConnection(code=1008, reason="Session expired")))
                        return
                    self.connection.sendall(ws.send(TextMessage(data=json.dumps(self.web_status(session), allow_nan=False))))
                    try:
                        read = self.connection.recv(4096)
                    except TimeoutError:
                        continue
                    if not read:
                        return
                    ws.receive_data(read)
                    for event in ws.events():
                        if isinstance(event, CloseConnection):
                            self.connection.sendall(ws.send(event.response()))
                            return
                        if isinstance(event, Ping):
                            self.connection.sendall(ws.send(event.response()))
                        if isinstance(event, (TextMessage, BytesMessage)):
                            self.connection.sendall(ws.send(CloseConnection(code=1008, reason="Status is read-only")))
                            return
            except (OSError, RemoteProtocolError):
                return

        def respond(self, kind, data, code=200, filename=None, frame_stamp=None, cookie=None):
            self.send_response(code)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Cross-Origin-Resource-Policy", "same-origin")
            self.send_header("Referrer-Policy", "same-origin")
            if cookie:
                self.send_header("Set-Cookie", cookie)
            if filename:
                self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
            if frame_stamp:
                self.send_header("X-Frame-Stamp", frame_stamp)
            self.end_headers()
            self.wfile.write(data)

        def log_request(self, code="-", size="-"):
            reason = getattr(self, "rejection_reason", None)
            self.rejection_reason = None
            if not reason and isinstance(code, int) and code >= 400:
                reason = self.responses.get(code, ("HTTP error",))[0]
            logging.info("Dashboard client_ip=%s method=%r http_status=%s reason=%r",
                         self.client_address[0], getattr(self, "command", None), code, reason or "-")

        def log_message(self, *_):
            pass

    return DashboardServer((bind, port), Handler, tls)


def control_server(path, cycle, *, draft_path=None, activate=None):
    version = source_version()
    console = LocalConsole() if cycle.direct else None

    class Handler(StreamRequestHandler):
        def handle(self):
            self.connection.settimeout(0.5)
            command, _, revision = self.rfile.readline(128).decode("ascii", errors="replace").strip().partition(" ")
            try:
                if command in {"review-profile", "approve-profile"}:
                    if console is None or not console.permitted(self.connection):
                        raise RuntimeError("Review the station draft from the active local console on Jetson")
                    if draft_path is None or activate is None:
                        raise RuntimeError("Station draft approval is unavailable")
                    draft, digest = read_draft(draft_path)
                    if command == "review-profile":
                        reply = {"accepted": True, "revision": digest, "draft": draft,
                                 "existing_safety_review": reusable_operator_safety(draft, cycle.station)}
                    else:
                        revision, _, assessment = revision.partition(" ")
                        if assessment not in {"reuse", "with-vacuum", "without-vacuum"}:
                            raise RuntimeError("Confirm the stop record and the applicable vacuum assessment from approve-profile")
                        if cycle.direct.status(None)["mode"] != "commissioning":
                            raise RuntimeError("Select Commissioning Mode before approving the station profile")
                        if revision != digest:
                            raise RuntimeError("The station draft changed. Review its current contents again")
                        result = Future()

                        def apply():
                            if read_draft(draft_path)[1] != digest:
                                raise RuntimeError("The station draft changed. Review its current contents again")
                            review = None
                            if assessment != "reuse":
                                review = {"source": "station_operator", "reviewed_at": datetime.now(timezone.utc).isoformat(),
                                          "draft_sha256": digest, "tracking_without_vacuum": assessment == "without-vacuum"}
                            return activate(draft, review)

                        cycle.request("approve-station-profile", (apply, result))
                        try:
                            reply = result.result(timeout=25)
                        except ApprovalTimeout:
                            if result.cancel():
                                raise RuntimeError("Approval expired before the station could apply it")
                            raise RuntimeError("Approval is still finishing. Check station status before retrying")
                elif command in MODES:
                    if console is None:
                        raise RuntimeError("Station modes are available in LAN Direct Control")
                    if command == "operation" and not console.permitted(self.connection):
                        raise RuntimeError("Select Operation Mode from the active local console on Jetson")
                    cycle.direct.select_mode(command, cycle)
                    reply = {"accepted": True, "operating_mode": command}
                elif cycle.direct and command in MOTION_STARTS:
                    raise RuntimeError("Start motion from the authorized LAN dashboard")
                elif cycle.direct and cycle.direct.status(None)["mode"] == "monitor" and command not in {"stop", "status"}:
                    raise RuntimeError("Switch to Commissioning Mode before sending commands")
                else:
                    reply = command_reply(cycle, command)
                    if command == "status":
                        reply["source_sha256"] = version
            except (RuntimeError, OSError, ValueError, KeyError, TypeError, yaml.YAMLError) as error:
                reply = {"accepted": False, "message": str(error)}
            self.wfile.write(json.dumps(reply).encode() + b"\n")

    server = UnixStreamServer(str(path), Handler)
    path.chmod(0o600)
    return server


def main():
    parser = argparse.ArgumentParser(description="Dobot AI Vision")
    parser.add_argument("command", choices=("serve", "stop", "status", "approve-profile",
                                           *MODES, *COMMANDS, *MOTION_COMMANDS))
    parser.add_argument("--config", default="config/station.yaml")
    parser.add_argument("--socket", type=Path, default=Path(os.environ.get("XDG_RUNTIME_DIR", "/run/user/" + str(os.getuid()))) /
                        "dobot-vision/control.sock")
    parser.add_argument("--bind")
    parser.add_argument("--port", type=int)
    args = parser.parse_args()
    if args.command != "serve":
        def send(command, timeout=3):
            with socket.socket(socket.AF_UNIX) as client:
                client.settimeout(timeout)
                client.connect(str(args.socket))
                client.sendall(command.encode() + b"\n")
                with client.makefile() as reader:
                    return json.load(reader)

        if args.command == "approve-profile":
            result = send("review-profile")
            if result.get("accepted"):
                print(yaml.safe_dump(result["draft"], sort_keys=False, allow_unicode=True))
                print("Confirm hardware revision, firmware joint conventions, coupled limits and collision-free paths.")
                print("Verify installed mass, centre of gravity, torque, table clearance, cable clearance, MOVL speed and probe distance.")
                print("Review base and effective packet 81/83 settings, installed assemblies and stop/feedback timeouts.")
                print("Confirm any requested tracking/grasp/approach reviews were completed on this station.")
                existing_review = result.get("existing_safety_review")
                if existing_review:
                    print(f"Existing station operator safety acceptance: {existing_review['reviewed_at']}.")
                    print("Use APPROVE to keep this record when the station safety hardware is unchanged.")
                    print("If the circuit or equipment changed, obtain the applicable review before renewing the record.")
                else:
                    print("Confirm the station operator's existing emergency-stop and physical interlock acceptance applies to this hardware.")
                print("Use APPROVE WITH VACUUM to record safety acceptance with vacuum monitoring.")
                print("Use APPROVE WITHOUT VACUUM only after assessing RGB tracking with suction off and an empty cup.")
                confirmation = input("Enter the applicable approval: ").strip()
                choices = {"APPROVE WITH VACUUM": "with-vacuum", "APPROVE WITHOUT VACUUM": "without-vacuum"}
                if existing_review:
                    choices["APPROVE"] = "reuse"
                else:
                    choices["APPROVE"] = "with-vacuum"
                assessment = choices.get(confirmation)
                if assessment is None:
                    print("Station profile unchanged")
                    return 1
                result = send(f"approve-profile {result['revision']} {assessment}", 30)
        else:
            result = send(args.command)
        print(json.dumps(result, indent=2))
        return int(result.get("accepted") is False)

    from rclpy.signals import SignalHandlerOptions
    import rclpy

    from .camera import Camera
    from .cycle import Cycle
    from .station import Station

    logging.basicConfig(level=logging.INFO)
    cv2.setNumThreads(2)
    profile = Path(args.config)
    draft_path = profile.resolve().parent / "station.commissioning.local.yaml"
    if profile.resolve() == draft_path.resolve():
        parser.error("A commissioning draft cannot be used as the active station profile")
    loaded = profile.read_text()
    config = fixed_station_config(yaml.safe_load(loaded))
    logging.info("Loaded station profile %s", profile.resolve())
    template = Path("config/motion-profile.example.yaml")
    with template.open() as source:
        fields = yaml.safe_load(source)["motion"]
    current = config["motion"] or {}

    def missing_fields(motion):
        result = [key for key, value in fields.items() if key not in {"pid_gains", "tracking_axes", "jacobian_probe_mm"}
                  if motion.get(key) is None or (value is False and motion.get(key) is not True)]
        if motion.get("image_jacobian_px_per_mm") is not None:
            result = [key for key in result if key != "tracking_axes" and key != "pid_gains"]
        if config["vision"].get("lab_verified") is not True or config["vision"].get("lab") is None:
            result.append("vision.lab")
        return result

    def write_station(motion):
        nonlocal loaded
        if profile.read_text() != loaded:
            raise RuntimeError("Station profile changed on disk. Reload the service before saving measurements")
        document = yaml.safe_dump({**config, "motion": motion}, sort_keys=False)
        atomic_write(profile, document)
        loaded = document
        config["motion"] = motion
        return missing_fields(motion)

    def activate(draft, safety_review):
        nonlocal profile, loaded
        with direct.lock:
            cycle.require_idle()
            if direct.mode != "commissioning" or cycle.stop_unconfirmed or cycle.cancel.is_set():
                raise RuntimeError("Approve a profile only in disarmed Commissioning Mode with stop confirmed")
            if not draft.get("installation_draft") or draft.get("commissioning_reference_revision", 0) < 2:
                raise ValueError("Load and save the existing draft in Station Setup to review installed payload and motion settings")
            station, lab = approved_candidate(draft, cycle, safety_review=safety_review)
            if cycle.cancel.is_set() or cycle.shutdown.is_set():
                raise RuntimeError("Station stopped during profile approval")
            if profile.read_text() != loaded:
                raise RuntimeError("Active profile changed on disk. Review it before approving")
            destination = profile.with_name("station.local.yaml") if profile.name == "station.yaml" else profile
            if destination != profile and destination.exists():
                raise RuntimeError("A local station profile already exists. Review it before approving")
            vision = {**config["vision"], "lab": lab, "lab_verified": lab is not None}
            if draft.get("use_reference_vision"):
                parameters = load_preset()["parameters"]
                vision.update({key: parameters[key]["value"] for key in VISION_FIELDS})
            provenance = {key: {**entry, "verification_status": "STATION_APPROVED"}
                          for key, entry in draft.get("parameter_metadata", {}).items()
                          if (key.startswith("vision.") and key[7:] in VISION_FIELDS
                              and draft.get("use_reference_vision"))
                          or (key in station.values and entry.get("value") == station.values[key])}
            for key in ("velocity_ratio_percent", "acceleration_ratio_percent"):
                if entry := draft.get("parameter_metadata", {}).get("motion_reference." + key):
                    provenance[key] = {**entry, "verification_status": "STATION_APPROVED"}
            approved_info = {"station_name": draft["station_name"], "station_information": draft["station_information"]}
            document = yaml.safe_dump({**config, **approved_info, "motion": station.values, "vision": vision,
                                       "parameter_metadata": provenance}, sort_keys=False)
            atomic_write(destination, document)
            profile, loaded = destination, document
            config.update(**approved_info, motion=station.values, vision=vision, parameter_metadata=provenance)
            cycle.configure_controller(station)
            cycle.configured_port = station.port
            cycle.station_error = ""
            cycle.missing = missing_fields(station.values)
            cycle.calibrated_lab = lab
            cycle.apply_vision_settings(vision)
            if lab is not None:
                cycle.select_color("station")
            elif cycle.lab_source == "Station LAB":
                cycle.select_color("red")
            cycle.jacobian_candidate = None
            cycle.reset_tracking()
            cycle.reason = "Station measurements approved. Commissioning remains disarmed"
            return {"accepted": True, "message": cycle.reason, "profile": str(profile)}
    try:
        station = Station(config["motion"])
        limits = load_preset()["parameters"]["joint_limits_deg"]["value"]
        if any(low < allowed_low or high > allowed_high for (low, high), (allowed_low, allowed_high)
               in zip(station.joints, limits)):
            raise ValueError("Review the approved joint limits against the fixed Magician V2 profile")
        station_error = ""
    except (ValueError, KeyError, TypeError, AttributeError, RuntimeError) as error:
        station, station_error = None, str(error)
    bind = args.bind or config["web"]["bind"]
    port = args.port if args.port is not None else config["web"]["port"]
    access_mode = os.environ.get("DOBOT_VISION_WEB_ACCESS", config["web"].get("access", "lan_direct"))
    if access_mode not in ("lan_direct", "authenticated"):
        parser.error("Web access must be lan_direct or authenticated")
    direct = None
    tailscale_bind = None
    if access_mode == "lan_direct":
        try:
            if not any(IPv4Address(bind) in network for network in PRIVATE_RANGES):
                raise ValueError("LAN Direct must bind to a specific private IPv4 address")
            entries = config["web"].get("lan_allowlist", [])
            if not isinstance(entries, list) or any(not isinstance(entry, str) for entry in entries):
                raise ValueError("web.lan_allowlist must be a list of addresses or CIDRs")
            viewers = config["web"].get("viewer_allowlist", [])
            if not isinstance(viewers, list) or any(not isinstance(entry, str) for entry in viewers):
                raise ValueError("web.viewer_allowlist must be a list of individual IPv4 addresses")
            tailscale_bind = config["web"].get("tailscale_bind")
            if tailscale_bind is not None and (not isinstance(tailscale_bind, str)
                                               or IPv4Address(tailscale_bind) not in TAILSCALE_RANGE):
                raise ValueError("web.tailscale_bind must be the station's Tailscale IPv4 address")
            additional = os.environ.get("DOBOT_VISION_LAN_ALLOWLIST", "")
            direct = DirectAccess(["127.0.0.1/32", *entries,
                                   *(entry.strip() for entry in additional.split(",") if entry.strip())],
                                  viewers)
        except ValueError as error:
            parser.error(str(error))
    rclpy.init(args=[], signal_handler_options=SignalHandlerOptions.NO)
    camera = Camera(config["camera"])
    cycle = Cycle(camera, config["vision"], station, station_error,
                  configured_port=current.get("port"), missing=missing_fields(current),
                  write_station=write_station, direct=direct,
                  stop_marker=draft_path.with_name("motion-pending.local"),
                  monitor_only=os.environ.get("DOBOT_VISION_MONITOR_ONLY") == "1")
    origins = tuple(item.strip().lower() for item in
                    os.environ.get("DOBOT_VISION_HTTPS_ORIGINS", "").split(",") if item.strip())
    cert = os.environ.get("DOBOT_VISION_TLS_CERT")
    key = os.environ.get("DOBOT_VISION_TLS_KEY")
    accounts_file = os.environ.get("DOBOT_VISION_ACCOUNTS")
    tls = None
    auth = DashboardAuth()
    if direct:
        origins = ()
    elif any((cert, key, origins, accounts_file)):
        https_port = int(os.environ.get("DOBOT_VISION_HTTPS_PORT", "8443"))
        if not all((cert, key, origins, accounts_file)):
            parser.error("Configure the dashboard TLS certificate, key, HTTPS origins and account file together")
        for origin in origins:
            parsed = urlsplit(origin)
            if (parsed.scheme != "https" or not parsed.hostname or parsed.path or parsed.query
                    or parsed.fragment or parsed.username is not None
                    or (parsed.port or 443) != https_port or (https_port == 443 and parsed.port is not None)
                    or not all(char.isascii() and (char.isalnum() or char in ".-:") for char in parsed.netloc)):
                parser.error(f"Invalid HTTPS origin for dashboard port {https_port}")
        tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        tls.minimum_version = ssl.TLSVersion.TLSv1_2
        tls.load_cert_chain(cert, key)
        auth = DashboardAuth(read_accounts(Path(accounts_file)))
    addresses = (bind, "127.0.0.1") if bind not in ("127.0.0.1", "0.0.0.0") else (bind,)
    viewer_hosts = tuple(dict.fromkeys([bind, *config["web"].get("hosts", [])]))
    options = {"auth": auth, "https_origins": origins, "draft_path": draft_path,
               "viewer_hosts": viewer_hosts, "direct": direct, "base_config": config}
    servers = [web_server(address, port, cycle, **options) for address in addresses]
    web = servers[0]
    if tailscale_bind:
        servers.append(web_server(tailscale_bind, web.server_port, cycle, viewer_only=True, **options))
        logging.info("Read-only Tailscale dashboard listening at %s", servers[-1].server_address)
    if tls:
        servers.extend(web_server(address, https_port, cycle, tls=tls, **options) for address in addresses)
    servers.append(control_server(args.socket, cycle, draft_path=draft_path, activate=activate))
    threads = [Thread(target=server.serve_forever, kwargs={"poll_interval": 0.1}, daemon=True)
               for server in servers]
    worker = Thread(target=cycle.run)
    observer = Thread(target=cycle.observe)
    def stop(*_):
        cycle.shutdown.set()
    signal.signal(signal.SIGINT, stop)
    signal.signal(signal.SIGTERM, stop)
    cycle.request("connect")  # Read-only identity, GetPose, alarms and firmware tool bias.
    for thread in threads:
        thread.start()
    worker.start()
    observer.start()
    logging.info("Dashboard listening at %s, arm disarmed, source SHA-256 %s",
                 web.server_address, source_version())
    if direct:
        logging.info("LAN Direct started in Commissioning Mode; controller networks=%s viewer addresses=%s",
                     ", ".join(map(str, direct.networks)), ", ".join(map(str, direct.viewer_networks)))
    if origins:
        logging.info("Dashboard HTTPS operator origins %s", ", ".join(origins))
    try:
        while rclpy.ok() and not cycle.shutdown.is_set() and worker.is_alive():
            rclpy.spin_once(camera, timeout_sec=0.1)
    finally:
        cycle.shutdown.set()
        worker.join()
        observer.join()
        for server in servers:
            server.shutdown()
            server.server_close()
        args.socket.unlink(missing_ok=True)
        camera.destroy_node()
        rclpy.try_shutdown()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
