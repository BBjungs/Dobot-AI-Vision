"""Single motion owner and the continuous detect-to-place cycle."""
import logging
import json
import math
import os
from pathlib import Path
import queue
import threading
import time
from contextlib import nullcontext
from dataclasses import asdict

import cv2
import numpy as np

from . import calibration
from .magician import Magician, ProtocolError, serial_device
from .reference import load_installation
from .station import GRASP_FIELDS, Station
from .vision import (PID, Stability, Tracker, deproject, fit_image_jacobian,
                     measure_depth, sample_depth, teach_lab, to_robot, tracking_step)


RED_PREVIEW_LAB = [[35, 148, 140], [245, 255, 250]]


class OperatorStop(RuntimeError):
    """Distinguish cancellation from a concurrent equipment failure."""


class Cycle:
    def __init__(self, camera, vision, station, station_error, driver=Magician,
                 *, configured_port=None, missing=(), monitor_only=False, write_station=None, direct=None, stop_marker=None):
        self.camera = camera
        self.settings = vision.copy()
        self.station_error = station_error
        self.driver = driver
        self.tracker = Tracker(self.settings)
        self.stability = Stability(vision["stability_s"], vision["stability_px"],
                                   vision["stability_depth_mm"], camera.settings["max_age_s"])
        self.preview_stability = Stability(vision["stability_s"], vision["stability_px"],
                                           vision["stability_depth_mm"], camera.settings["max_age_s"])
        self.color_stability = Stability(vision["stability_s"], vision["stability_px"],
                                        vision["stability_depth_mm"], camera.settings["max_age_s"])
        self.center_frames = 0
        self.configure_controller(station)
        self.write_station = write_station
        self.pose_candidate = self.jacobian_candidate = None
        self.pose_joints = None
        self.tool_bias_mm = None
        self.calibration_draft = lambda: {}
        self.calibration_run = {}
        self.frame_records = ()
        self.calibration_progress = ""
        self.probe_shape = None
        self.motion_log = ()
        self.active_target_id = None
        self.preview_tracking = {"output": None, "cartesian_mm": None, "reason": "Waiting for target"}
        self.lock_sequence = 0
        self.target_id = None
        self.commands = queue.Queue(maxsize=1)
        self.cancel = threading.Event()
        self.shutdown = threading.Event()
        self.arm = None
        self.phase = "IDLE"
        self.reason = ""
        self.completed = 0
        self.preview = None
        self.target = None
        self.depth = None
        self.position = None
        self.after = 0.0
        self.carrying = False
        self.stop_marker = stop_marker
        self.marker_owned = False
        self.stop_unconfirmed = False
        if stop_marker is not None:
            self.stop_unconfirmed = True
            try:
                stop_marker.lstat()
            except FileNotFoundError:
                self.stop_unconfirmed = False
            except OSError:
                logging.exception("Cannot inspect stop marker")
            if self.stop_unconfirmed:
                self.phase = "FAULT"
                self.reason = "Dobot stop unconfirmed; inspect the station"
        self.fault_reason = self.reason if self.phase == "FAULT" else ""
        self.configured_port = configured_port
        self.monitor_only = monitor_only
        self.direct = direct
        self.missing = list(missing)
        self.serial_reader = None
        self.robot = {"connected": False}
        self.robot_error = "Connect to read robot status"
        self.robot_updated = 0.0
        self.mode = "grab"
        self.depth_preview = None
        self.pixel_error = self.bounds = self.camera_xyz = None
        self.calibrated_lab = vision["lab"]
        self.observation = None
        self.vision_snapshot = None
        self.observer_reset = threading.Event()
        self.vision_error = ""
        self.robot_still_since = 0.0
        self.depth_sample = None
        self.target_stable = False
        self.target_lock = "Searching"
        self.serial_diagnostics = {}
        self.poll_sequence = 0
        self.taught_name = None
        self.teach_previous = None
        self.teach_owner = None
        self.taught_at = 0.0
        self.colors_file = Path("config/colors.local.json")
        try:
            self.taught_colors = json.loads(self.colors_file.read_text())
            if not isinstance(self.taught_colors, dict):
                self.taught_colors = {}
        except (OSError, ValueError):
            self.taught_colors = {}
        self.lab_source = "Station LAB" if self.calibrated_lab else "Red preview"
        if not self.calibrated_lab:
            self.settings["lab"] = RED_PREVIEW_LAB

    def configure_controller(self, station):
        self.station = station
        self.tracking_trials = set()
        self.approach_passed = False
        limit = station.step if station and station.image_jacobian is None else 1
        self.pid = PID(station.gains, limit) if station else None
        self.preview_map_verified = bool(station and station.observe is not None
                                         and station.values.get("tracking_axes_verified") is True
                                         and (station.image_jacobian is not None or station.tracking_axes is not None))
        self.preview_pid = (PID(station.gains, limit) if self.preview_map_verified
                            else PID([[1, 0, 0], [1, 0, 0]], 1))

    @staticmethod
    def needs_depth(mode):
        return mode in ("grab", "approach")

    def motion_frame(self, mode):
        return self.registered_frame() if self.needs_depth(mode) else self.camera.rgb

    def registered_frame(self):
        frame = self.camera.rgbd
        limit = self.settings.get("max_rgb_depth_skew_ms")
        if frame is not None and limit is not None:
            skew = getattr(frame, "rgb_depth_skew_ms", None)
            if skew is None or not 0 <= skew <= limit:
                return None
        return frame

    def apply_vision_settings(self, vision):
        self.settings.update({key: value for key, value in vision.items() if key != "lab"})
        self.stability.duration = self.settings["stability_s"]
        self.reset_tracking()

    def deadband(self, shape):
        ratio = self.settings.get("center_deadband_ratio")
        return np.asarray(ratio) * [shape[1], shape[0]] if ratio is not None else self.settings["center_deadband_px"]

    def identity_blocker(self, robot=None):
        if self.station is None:
            return ""
        values = self.station.values
        if serial := values.get("camera_serial"):
            controls = getattr(self.camera, "controls", None)
            camera = (controls.status().get("device") or {}) if controls else {}
            if camera.get("serial") != serial:
                return "Camera identity differs from the commissioned camera"
        if robot is not None:
            for key, field in (("device_serial", "robot_serial"), ("firmware", "robot_firmware")):
                if values.get(field) and values[field] != robot.get(key):
                    return "Dobot identity or firmware differs from the commissioned robot"
        return ""

    def robot_blocker(self, robot):
        if not robot.get("connected"):
            return self.robot_error or "Connect to the robot first"
        if not 0 <= time.monotonic() - self.robot_updated <= 1 or robot.get("tcp") is None:
            return "Fresh TCP feedback is required"
        if robot.get("alarm_active") is not False:
            return "Dobot reports an active alarm" if robot.get("alarm_active") else "Dobot alarm status unavailable"
        if type(robot.get("suction")) is not bool:
            return "Dobot suction command status unavailable"
        if robot.get("joints") is None:
            return "Fresh joint feedback is required"
        for field, issue in (("tcp", "Invalid TCP feedback"), ("joints", "Joint limit")):
            values = robot[field]
            if (not isinstance(values, (list, tuple, np.ndarray)) or (isinstance(values, np.ndarray) and values.ndim == 0)
                    or len(values) != 4 or not all(isinstance(x, (float, int, np.integer, np.floating))
                    and not isinstance(x, bool) and math.isfinite(x) for x in values)):
                return issue
        if self.station:
            try:
                self.station.check_feedback(np.asarray(robot["tcp"]), robot["joints"])
            except (RuntimeError, ValueError, TypeError) as error:
                return str(error)
        return ""

    def start_blocker(self, mode):
        return next(iter(self.start_blockers(mode)), "")

    def start_blockers(self, mode):
        # A start request always gets new readings, independent of dashboard queries.
        return self._blockers(mode, {})

    def _blockers(self, mode, feedback):
        blockers = []
        if self.monitor_only:
            blockers.append("Motion Disabled (DOBOT_VISION_MONITOR_ONLY)")
        if self.direct and (reason := self.direct.motion_blocker()):
            blockers.append(reason)
        if self.stop_unconfirmed:
            blockers.append("Dobot stop unconfirmed; inspect the station")
        if self.phase != "IDLE" or self.shutdown.is_set() or self.cancel.is_set():
            blockers.append((self.fault_reason or self.reason or "Station must be idle")
                            if self.phase == "FAULT" else "Station must be idle")
        if not self.station:
            blockers.append(self.station_error or "Missing verified motion profile")
        elif mode != "jacobian" and not self.preview_map_verified:
            blockers.append("Verify the image Jacobian and camera orientation for Cartesian tracking")
        grasp = self.needs_depth(mode)
        saved_lab = any(self.lab_source == f"Taught {name}" for name in self.taught_colors)
        station_lab = (self.settings.get("lab_verified") is True and self.calibrated_lab is not None
                       and self.settings["lab"] == self.calibrated_lab
                       and (self.lab_source == "Station LAB" or saved_lab))
        if not station_lab and (grasp or not saved_lab):
            blockers.append("Verify and select the station LAB profile" if grasp
                            else "Teach and save a color or select a verified station color")
        frame = self.motion_frame(mode)
        if not self.camera.fresh(frame):
            blockers.append("Fresh registered RGB-D is required" if grasp else "Fresh RGB is required")
        elif self.station and frame.optical_frame != self.station.values["camera_frame"]:
            blockers.append("Camera optical frame differs from the commissioned camera frame")
        elif self.station and mode != "jacobian" and self.station.jacobian_resolution is not None:
            if tuple(reversed(frame.bgr.shape[:2])) != self.station.jacobian_resolution:
                blockers.append("RGB resolution differs from the measured image Jacobian")
        snapshot = self.vision_snapshot
        if (snapshot is None or not self.camera.fresh(snapshot[0]) or self.observer_reset.is_set()
                or snapshot[1]["target_id"] is None):
            blockers.append("Acquire a fresh target with the selected color")
        elif mode == "jacobian" and not snapshot[1]["color_stable"]:
            blockers.append("Hold the target still for Jacobian identification")
        elif grasp and snapshot[1].get("camera_xyz") is None:
            blockers.append(snapshot[1].get("depth_error") or "Acquire valid registered 3D target data")
        if warning := getattr(self.camera, "brightness", {}).get("warning"):
            blockers.append(warning)
        robot = self.robot
        if reason := self.identity_blocker(robot if robot["connected"] else None):
            blockers.append(reason)
        if self.station and (bias := self.station.values.get("verified_tool_bias_mm")) is not None:
            if self.tool_bias_mm is None or math.dist(self.tool_bias_mm, bias) > .01:
                blockers.append("Read and verify the commissioned firmware TCP bias")
        if issue := self.robot_blocker(robot):
            blockers.append(issue)
        elif self.arm is None and not self.serial_reader:
            blockers.append("Connect to the robot first")
        if robot.get("suction"):
            blockers.append("Dobot reports suction active")
        if not self.station:
            return blockers
        if self.station.observe is None:
            blockers.append("Capture and approve the observation pose")
        elif robot.get("tcp") is not None and self.arm is None:
            if not self.at_observation(robot["tcp"], mode):
                blockers.append("TCP is outside the approved observation start pose")
        if mode == "jacobian" and (self.station.probe is None or self.write_station is None):
            blockers.append("Record the approved XY probe distance in the station profile")
        elif (mode == "jacobian" and self.station.observe is not None and robot.get("tcp") is not None
              and self.at_observation(robot["tcp"], mode)):
            try:
                self.station.jacobian_destinations(np.asarray(robot["tcp"]))
            except RuntimeError as error:
                blockers.append(f"Signed XY probe exceeds the approved workspace or limits ({error})")
        if not self.station.stop_is_verified:
            blockers.append("Verify the physical stop and motion stop behavior")
        if mode in ("grab", "approach") and (self.station.grasp_error or
                self.station.values.get("hand_eye_verified") is not True):
            blockers.append(self.station.grasp_error or "Verify the Camera-to-Tool transformation")
        if mode in ("grab", "approach") and self.station.values.get("tracking_verified") is not True:
            blockers.append("Complete supervised tracking validation first")
        if mode in ("grab", "approach") and self.station.values.get("safe_z_mm") is None:
            blockers.append("Measure and verify the station safe Z height")
        if mode == "grab" and self.station.values.get("approach_verified") is not True:
            blockers.append("Complete the supervised approach trial without suction first")
        if grasp not in feedback:
            feedback[grasp] = self._feedback_issue(grasp)
        if feedback[grasp]:
            blockers.append(feedback[grasp])
        return blockers

    def _feedback_issue(self, grasp):
        try:
            return "Vacuum feedback is active" if self.station.motion_feedback(require_vacuum=grasp) else ""
        except (OSError, ValueError, RuntimeError) as error:
            return str(error)

    def at_observation(self, pose, mode):
        reference = self.station.observe
        tolerance = .8 if mode == "jacobian" or self.station.image_jacobian is not None else 2
        if math.dist(pose[:3], reference[:3]) > tolerance or abs(pose[3] - reference[3]) > .2:
            return False
        if mode != "jacobian":
            try:
                self.station.check_tracking_pose(np.asarray(pose))
            except RuntimeError:
                return False
        return True

    def saved_station_settings(self):
        station = self.station
        if station is None:
            return None
        return {
            "workspace_mm": station.workspace.tolist(),
            "joint_limits_deg": station.joints.tolist(),
            "observe_pose_mm_deg": station.observe.tolist() if station.observe is not None else None,
            "camera_frame": station.values["camera_frame"],
            "port": station.port,
            "tracking_step_mm": station.step,
            "max_segment_mm": station.max_segment,
            "velocity_mm_s": station.velocity,
            "acceleration_mm_s2": station.acceleration,
            "move_timeout_s": station.timeout,
            "jacobian_probe_mm": station.probe,
            "clearance_mm": station.cycle_clearance if not station.grasp_error else None,
        }

    def status(self):
        rgb = self.camera.rgb
        color = self.camera.fresh(rgb)
        registered = self.registered_frame()
        rgbd = self.camera.fresh(registered)
        snapshot = self.vision_snapshot
        current = (snapshot[1] if color and snapshot is not None and not self.observer_reset.is_set()
                   and self.camera.fresh(snapshot[0]) else {})
        depth_sample = current.get("depth_sample")
        if not rgbd:
            depth_state = "pair_missing" if registered is None else "pair_expired"
        elif not current:
            depth_state = "snapshot_unavailable"
        elif current.get("target_id") is None:
            depth_state = "target_lost"
        elif depth_sample is None:
            depth_state = "no_depth_in_snapshot"
        elif depth_sample.depth_mm is None:
            depth_state = "depth_spread" if depth_sample.surface_span_mm is not None else "invalid_depth"
        else:
            depth_state = "fresh_xyz" if current.get("camera_xyz") is not None else "deprojection_failed"
        preview = current.get("tracking_preview") or {
            "output": None, "cartesian_mm": None, "reason": "Waiting for fresh vision data"}
        robot = self.robot
        robot_fresh = robot["connected"] and 0 <= time.monotonic() - self.robot_updated <= 1
        safety = self.station_error or "Station safety profile unavailable"
        feedback = {}
        interlock_closed = False
        if self.station:
            try:
                self.station.check_interlock()
                interlock_closed = True
            except (OSError, ValueError, RuntimeError):
                pass
            feedback[False] = self._feedback_issue(False)
            safety = feedback[False] or "Physical interlock closed"
        tracking = self._blockers("track", feedback)
        grasping = self._blockers("grab", feedback)
        color_quality = getattr(self.camera, "brightness", {}) if color else {}
        vision_reason = ("Waiting for a fresh RGB image" if not color else
                         color_quality.get("warning") or self.vision_error or
                         ("No target detected" if current.get("target_id") is None else ""))
        safety_reason = (safety if not self.station or safety != "Physical interlock closed" else
                         ("Verify physical stop and controller stop behavior"
                          if not self.station.stop_is_verified else ""))
        readiness = {
            "robot": self.robot_blocker(robot),
            "camera": "" if color else self.camera.error or "Waiting for RGB",
            "vision": vision_reason,
            "tracking": tracking[0] if tracking else "",
            "grasping": grasping[0] if grasping else "",
            "safety": "Dobot stop unconfirmed" if self.stop_unconfirmed else safety_reason,
        }
        jacobian = self._blockers("jacobian", feedback)
        station = self.station
        grasp_ready = bool(station and not station.grasp_error and station.values.get("hand_eye_verified") is True)
        checks = {
            "workspace": station is not None, "motion_limits": station is not None,
            "interlock": interlock_closed,
            "stop_verified": bool(station and station.stop_is_verified
                                  and not self.stop_unconfirmed),
            "grasp_transform": grasp_ready, "grasp_offset": grasp_ready, "grasp_region": grasp_ready,
            "place_position": grasp_ready,
            "grasp_color": self.settings.get("lab_verified") is True and bool(self.calibrated_lab),
            "approach_verified": bool(station and station.values.get("tracking_verified") is True
                                      and station.values.get("approach_verified") is True),
        }
        rgb_preview, depth_preview = self.preview, self.depth_preview
        records = self.frame_records if robot_fresh else ()
        verified_frame = bool(station and station.model_guard and robot_fresh and not self.identity_blocker(robot)
                              and self.tool_bias_mm is not None and self.tool_bias_mm == station.values.get("verified_tool_bias_mm")
                              and not readiness["robot"])
        installation = load_installation()["station"]
        return {"phase": self.phase, "reason": self.reason, "fault_reason": self.fault_reason, "cycles": self.completed,
                "color": color, "rgbd": rgbd, "camera_error": "" if rgbd else self.camera.error,
                "station": self.station_error or "Verified profile loaded",
                "software_ready": not self.shutdown.is_set(),
                "ros_subscription": getattr(self.camera, "ros_subscription", False),
                "controller_queue": getattr(self.arm, "queue_status", None),
                "robot_health": "NOT READY" if readiness["robot"] else "READY",
                "physical_safety": "NOT READY" if readiness["safety"] else "READY",
                "vision_ready": bool(color and rgb_preview and self.camera.fresh(rgb_preview[0])),
                "tracking_ready": not tracking,
                "grasp_ready": not grasping,
                "station_verified": self.station is not None,
                "operator_stop_verified": bool(checks["stop_verified"] and station.operator_safety),
                "external_safety_installed": installation.get("external_safety_installed") is True,
                "frame_profile_matches": verified_frame,
                "operator_report": installation.get("power_cutoff_report"),
                "image_jacobian_verified": bool(self.preview_map_verified and station.image_jacobian is not None),
                "tracking_without_vacuum_accepted": bool(station and station.operator_safety.get("tracking_without_vacuum") is True),
                "station_checks": checks, "robot_feedback_fresh": robot_fresh,
                "pending_commands": self.commands.qsize(),
                "calibration_progress": self.calibration_progress,
                "operating_mode": self.direct.status(None)["mode"] if self.direct else None,
                "saved_station": self.saved_station_settings(),
                "tracking_calibration_verified": self.preview_map_verified,
                "station_missing": self.missing,
                "tracking_missing": [name for name in self.missing
                                     if name not in GRASP_FIELDS and name not in
                                     ("vision.lab", "jacobian_probe_mm", "tracking_axes", "pid_gains")],
                "grasping_missing": [name for name in self.missing if name in GRASP_FIELDS or name == "vision.lab"],
                "readiness": readiness,
                "motion_active": self.arm is not None, "monitor_only": self.monitor_only,
                "lab": self.settings["lab"], "lab_source": self.lab_source,
                "vision_frame_stamp_ns": current.get("stamp"),
                "target_px": current.get("target_px"), "depth_mm": current.get("depth_mm") if rgbd else None,
                "bounds_px": current.get("bounds_px"), "pixel_error": current.get("pixel_error"),
                "contour_area_px": current.get("contour_area_px"),
                "target_lock": current.get("target_lock", "No fresh color image"),
                "target_lost": current.get("target_lock") == "Lost",
                "target_id": current.get("target_id"),
                "tracking_preview": preview,
                "target_stable": current.get("color_stable", False),
                "target_depth_stable": current.get("target_stable", False) if rgbd else False,
                "depth_state": depth_state,
                "pair_age_ms": round((time.monotonic()-registered.captured)*1000, 2) if registered is not None else None,
                "snapshot_skew_ms": getattr(snapshot[0], "rgb_depth_skew_ms", None) if current else None,
                "depth_sample": asdict(depth_sample) if rgbd and depth_sample else None,
                "depth_error": current.get("depth_error", "") if rgbd else "",
                "camera_xyz": current.get("camera_xyz") if rgbd else None,
                "position_mm": current.get("position_mm") if rgbd else None,
                "robot_base_verified": bool(self.station and not self.station.grasp_error and
                                            self.station.values.get("hand_eye_verified") is True),
                "camera_info": {**(self.camera.color_calibration(rgb) if hasattr(self.camera, "color_calibration") else {}),
                                "optical_frame": rgb.optical_frame,
                                "resolution": list(reversed(rgb.bgr.shape[:2]))} if color else {},
                "camera_metrics": getattr(self.camera, "metrics", {}) if rgbd else {},
                "robot": robot, "robot_error": self.robot_error, "arm_connected": robot["connected"],
                "serial_diagnostics": self.serial_diagnostics,
                "brightness": getattr(self.camera, "brightness", {}) if color else {},
                "camera_controls": self.camera.controls.status() if hasattr(self.camera, "controls") else {},
                "saved_colors": sorted(self.taught_colors), "taught_color": self.taught_name,
                "saved_color_bounds": self.taught_colors,
                "rgb_preview_stamp": (str(rgb_preview[0].stamp)
                                      if rgb_preview and color and self.camera.fresh(rgb_preview[0]) else None),
                "depth_preview_stamp": (str(depth_preview[0].stamp)
                                        if depth_preview and rgbd and self.camera.fresh(depth_preview[0]) else None),
                "station_color_available": bool(self.calibrated_lab), "save_color_blocker": self.color_save_blocker(),
                "vision_error": self.vision_error,
                "mode": self.mode if self.arm else None, "safety": safety,
                "grab_state": self.phase if self.mode in ("grab", "approach") and self.arm else "IDLE",
                "tracking_blockers": tracking, "grab_blockers": grasping,
                "tracking_blocker": readiness["tracking"], "grab_blocker": grasping[0] if grasping else "",
                "approach_blocker": next(iter(self._blockers("approach", feedback)), ""),
                "automatic_calibration": {k:v for k,v in self.calibration_run.items() if k not in ("records", "poses")},
                "jacobian_blocker": next(iter(jacobian), ""),
                "jacobian_blockers": jacobian,
                "image_jacobian": (self.station.image_jacobian.tolist() if self.preview_map_verified
                                   and self.station.image_jacobian is not None else None),
                "pose_candidate": self.pose_candidate, "jacobian_candidate": self.jacobian_candidate,
                "pose_candidate_joints": self.pose_joints,
                "tool_bias_mm": self.tool_bias_mm if robot_fresh else None,
                "frame_sample_count": len(records),
                "frame_sample_time": records[-1]["received_at_s"] if records else None,
                "frame_sampling": self.frame_sampling_state(),
                "frame_joint_span_deg": (np.ptp([row["joints"][1:3] for row in records], axis=0).tolist()
                                         if records else [0.0, 0.0]),
                "completed_tracking_trials": sorted(self.tracking_trials),
                "completed_approach_trial": self.approach_passed,
                "approved_observation_pose": (self.station.observe.tolist() if self.station is not None
                                              and self.station.observe is not None else None),
                "jacobian_probe_mm": self.station.probe if self.station is not None else None,
                "motion_log": self.motion_log,
                "stop_unconfirmed": self.stop_unconfirmed}

    def calibration_preview(self, draft):
        records = self.frame_records
        run = self.calibration_run
        if run.get("stage") == "REVIEW_REQUIRED" and self.robot.get("connected"):
            records = (*run["records"], *records)
        return calibration.plan(self.station, draft, records, self.robot, self.tool_bias_mm,
                                0 <= time.monotonic() - self.robot_updated <= 1)

    def checked_plan(self, token):
        if not token:
            raise RuntimeError("Preview and confirm the calibration plan first")
        try:
            result = self.calibration_preview(self.calibration_draft())
        except (OSError, ValueError) as error:
            raise RuntimeError("Reload the station draft before calibration") from error
        if result.get("token") != token:
            raise RuntimeError("Calibration plan changed or blocked. Preview again")
        return result

    def request_start(self, mode="grab", grant=None, *, plan_token=None):
        if self.direct and not self.direct.allows_grant(grant):
            raise RuntimeError("Use the authorized LAN dashboard to start motion")
        if message := self.start_blocker("jacobian" if mode == "calibrate" else mode):
            raise RuntimeError(message)
        if mode == "calibrate":
            self.checked_plan(plan_token)
            self.request("motion", (mode, grant, plan_token))
        else:
            self.request("motion", (mode, grant) if self.direct else mode)

    def request(self, command, value=None):
        try:
            self.commands.put_nowait((command, value))
        except queue.Full as error:
            raise RuntimeError("Another command is pending") from error

    def connect(self):
        if self.phase not in ("IDLE", "FAULT") or self.arm or self.shutdown.is_set():
            raise RuntimeError("Connect is available while motion is disarmed")
        self.open_readback()
        self.poll_robot()
        if self.serial_reader is not None and self.tool_bias_mm is None:
            try:
                self.read_tool_reference()
            except ProtocolError as error:
                # TCP/joint monitoring remains available on firmware without this read.
                self.serial_diagnostics["tool_bias_error"] = str(error)

    @property
    def frame_samples(self):
        """Keep the FK/IK and simulator inputs as pose and joint pairs."""
        return self.frame_snapshot()[1]

    def frame_snapshot(self):
        records = self.frame_records
        return records, tuple((row["tcp"], row["joints"]) for row in records)

    def frame_sampling_state(self):
        if self.phase != "IDLE" or self.arm is not None:
            return "Waiting for disarmed IDLE"
        if self.serial_reader is None or self.robot.get("tcp") is None:
            return "Waiting for read-only TCP and joint feedback"
        if not self.robot.get("connected") or not 0 <= time.monotonic() - self.robot_updated <= 1:
            return "Waiting for fresh robot feedback"
        if not self.robot.get("device_serial") or not self.robot.get("firmware"):
            return "Waiting for robot identity and firmware"
        if (self.robot.get("alarm_active") is not False or self.robot.get("alarm_bits") != "00" * 16
                or self.robot.get("suction") is not False):
            return "Waiting for clear alarms and suction off"
        if self.tool_bias_mm is None:
            return "Waiting for firmware tool offset"
        if time.monotonic() - self.robot_still_since < .5:
            return "Waiting for the arm to settle"
        if not self.new_frame_angles(self.robot.get("joints", ())):
            return "Waiting for a different stationary J2/J3 combination"
        return "Collecting stationary TCP and joints"

    def new_frame_angles(self, joints):
        return len(joints) == 4 and all(math.dist(joints[1:3], saved[1][1:3]) >= 1
                                       for saved in self.frame_samples)

    def read_tool_reference(self):
        if self.serial_reader is None or self.robot.get("tcp") is None:
            return
        try:
            bias = self.serial_reader.tool_bias()
        except (OSError, RuntimeError):
            self.tool_bias_mm = None
            self.frame_records = ()
            raise
        self.serial_diagnostics.pop("tool_bias_error", None)
        if self.tool_bias_mm != bias:
            self.frame_records = ()
        self.tool_bias_mm = bias
        if self.robot.get("alarm_active") or self.robot.get("suction"):
            return
        pose, joints = self.serial_reader.sample()
        received = time.time()
        if (self.frame_sampling_state() != "Collecting stationary TCP and joints"
                or math.dist(pose, self.robot["tcp"]) > .15
                or math.dist(joints, self.robot["joints"]) > .2):
            return
        if self.new_frame_angles(joints):
            record = {key: self.robot.get(key) for key in
                      ("device_serial", "device_name", "firmware", "alarm_active", "alarm_bits")}
            record.update(source="GetPose", motion_completion="STATIONARY_READBACK", received_at_s=received, tcp=pose.tolist(), joints=joints.tolist(),
                          tool_bias_mm=list(bias))
            self.frame_records = (*self.frame_records[-5:], record)

    def collect_stationary_frame(self):
        if self.frame_sampling_state() not in ("Waiting for firmware tool offset", "Collecting stationary TCP and joints"):
            return
        try:
            self.read_tool_reference()
        except (OSError, ProtocolError) as error:
            self.serial_diagnostics["tool_bias_error"] = str(error)

    def open_readback(self):
        if self.serial_reader is not None:
            return
        port = serial_device(self.configured_port)
        self.serial_reader = self.driver(port, read_only=True)
        self.robot_error = "Waiting for the first valid GetPose response"
        reader = self.serial_reader
        def record(retry, _):
            self.serial_diagnostics = {"configuration": reader.serial_settings(),
                                       "last_exchange": reader.last_exchange, "retry_count": retry,
                                       "startup": list(getattr(reader, "startup", []))}
        try:
            reader.acquire_readback(record)
        except ProtocolError:
            self.disconnect()
            raise

    def test_serial(self):
        if self.phase != "IDLE" or self.arm:
            raise RuntimeError("Serial diagnostics require IDLE")
        self.open_readback()
        reader = self.serial_reader
        reports = {}
        for name, read in (("device_name", reader.name), ("firmware", reader.version),
                           ("pose", reader.sample), ("alarms", reader.alarms),
                           ("suction", lambda: reader.exchange(62, size=2))):
            try:
                read()
            except RuntimeError as error:
                if name == "alarms":
                    # A later clear poll must not erase a failed diagnostic read or alarm.
                    self.halt(str(error), True)
                elif not isinstance(error, ProtocolError):
                    raise
            reports[name] = reader.last_exchange
        self.poll_robot()
        self.serial_diagnostics["checks"] = reports

    def poll_robot(self):
        self.poll_sequence += 1
        started = time.monotonic()

        def diagnostic(ok):
            return {"seq": self.poll_sequence, "ok": ok,
                    "getpose_hex": getattr(self.serial_reader, "getpose_hex", None) if ok else None,
                    "getpose_at": getattr(self.serial_reader, "getpose_at", None) if ok else None,
                    "elapsed_ms": round((time.monotonic() - started) * 1000, 3),
                    "packets": dict(getattr(self.serial_reader, "packet_counts", {}))}

        try:
            previous = self.robot.get("tcp")
            previous_joints = self.robot.get("joints")
            current = self.serial_reader.status()
            now = time.monotonic()
            poll = diagnostic(True)
            if now - started > 1:
                raise ProtocolError("Dobot feedback timed out")
            if any(current.get(k) != self.robot.get(k) for k in ("device_serial", "firmware")):
                self.frame_records = ()
                self.tool_bias_mm = None
                self.robot_still_since = now
            if (previous is None or previous_joints is None or math.dist(previous, current["tcp"]) > .15
                    or math.dist(previous_joints, current["joints"]) > .2):
                self.robot_still_since = now
            self.robot = current
            self.robot_updated = started
            self.robot_error = ""
            if current.get("alarm_active") is not False and self.phase == "IDLE":
                self.halt("Dobot alarms " + current.get("alarm_bits", "unknown"), True)
            self.serial_diagnostics = {**self.serial_diagnostics, "configuration": self.serial_reader.serial_settings(),
                                       "last_exchange": self.serial_reader.last_exchange, "poll": poll}
        except Exception as error:
            self.serial_diagnostics = {"configuration": self.serial_reader.serial_settings(),
                                       "last_exchange": self.serial_reader.last_exchange, "poll": diagnostic(False)}
            self.disconnect()
            if self.phase == "IDLE":
                self.halt(str(error), True)
            self.robot_error = str(error)

    def disconnect(self):
        reader, self.serial_reader = self.serial_reader, None
        self.robot = {"connected": False}
        self.tool_bias_mm = None
        self.frame_records = ()
        self.pose_candidate = self.pose_joints = None
        if reader is not None:
            reader.close()

    def check(self):
        if self.cancel.is_set() or self.shutdown.is_set():
            raise OperatorStop("Operator stop")
        if self.direct and (reason := self.direct.motion_blocker()):
            raise RuntimeError(reason)
        if reason := self.identity_blocker():
            raise RuntimeError(reason)
        vacuum = self.station.motion_feedback(require_vacuum=self.needs_depth(self.mode))
        if vacuum is None and self.arm is not None:
            self.arm.require_suction_off()
        if self.carrying and not vacuum:
            raise RuntimeError("Vacuum lost while carrying a part")
        if vacuum and not self.needs_depth(self.mode):
            raise RuntimeError("Vacuum feedback is active during color tracking")
        frame = self.motion_frame(self.mode)
        if not self.camera.fresh(frame) or frame.optical_frame != self.station.values["camera_frame"]:
            raise RuntimeError("Fresh imagery from the commissioned optical frame is required")
        if self.mode in ("jacobian", "calibrate") and self.probe_shape is not None and frame.bgr.shape != self.probe_shape:
            raise RuntimeError("RGB resolution changed during Jacobian identification")
        if self.mode not in ("jacobian", "calibrate") and self.station.jacobian_resolution is not None:
            if tuple(reversed(frame.bgr.shape[:2])) != self.station.jacobian_resolution:
                raise RuntimeError("RGB resolution changed since Jacobian identification")
        if self.mode == "calibrate" and self.active_target_id is not None:
            if self.direct and not self.direct.allows_grant(self.calibration_grant):
                raise RuntimeError("Calibration motion ownership lost")
            view = self.vision_snapshot
            if not view or not self.camera.fresh(view[0]) or view[1]["target_id"] != self.active_target_id:
                raise RuntimeError("Target lost during calibration")
        if warning := getattr(self.camera, "brightness", {}).get("warning"):
            raise RuntimeError(warning)
        return vacuum

    def refresh_motion_status(self, arm):
        started = time.monotonic()
        status = arm.status()
        if time.monotonic() - started > 1:
            raise ProtocolError("Dobot motion feedback timed out")
        if type(status.get("alarm_active")) is not bool:
            raise RuntimeError("Dobot alarm status unavailable")
        if status["alarm_active"]:
            raise RuntimeError(f"Dobot alarms {status['alarm_bits']}")
        if type(status.get("suction")) is not bool:
            raise RuntimeError("Dobot suction command status unavailable")
        if status["suction"] and (self.mode != "grab" or self.phase == "START"):
            raise RuntimeError("Dobot reports suction active")
        self.station.check_feedback(np.asarray(status["tcp"]), status["joints"])
        self.robot = status
        self.robot_error = ""
        self.robot_updated = started

    def start(self, mode, grant=None, plan_token=None):
        sampling = mode == "calibrate"
        plan = self.checked_plan(plan_token) if sampling else None
        gate = "jacobian" if sampling else mode
        with self.direct.lock if self.direct else nullcontext():
            if self.direct and not self.direct.allows_grant(grant):
                raise RuntimeError("Motion authorization changed before start")
            if message := self.start_blocker(gate):
                raise RuntimeError(message)
            self.mode = mode
            self.probe_shape = None
            self.phase = "START"
            if mode == "approach":
                self.approach_passed = False
        if self.check():
            raise RuntimeError("Vacuum input is active during start")
        entry = self.vision_snapshot
        if entry is None or not self.camera.fresh(entry[0]) or entry[1]["target_id"] is None:
            raise RuntimeError("Tracking target disappeared before start")
        self.active_target_id = None if self.needs_depth(mode) else entry[1]["target_id"]
        if mode == "jacobian":
            self.jacobian_candidate = None
            self.calibration_progress = "prepare"
            self.probe_shape = self.camera.rgb.bgr.shape
        if sampling:
            self.probe_shape = self.camera.rgb.bgr.shape
            self.calibration_grant = grant
            self.calibration_run = dict(stage="PRECHECK", progress=0, records=plan["records"],
                                        poses=plan["poses"], acceptance_id=plan["acceptance_id"],
                                        started_at_s=time.time(), evidence=plan["evidence"])
        self.disconnect()
        adapter = self.driver(self.station.port)
        try:
            if self.station.values.get("robot_serial") or self.station.values.get("robot_firmware"):
                self.refresh_motion_status(adapter)
                if reason := self.identity_blocker(self.robot):
                    raise RuntimeError(reason)
            bias = self.station.values.get("verified_tool_bias_mm")
            if bias is not None and math.dist(bias, adapter.tool_bias()) > .01:
                raise RuntimeError("Firmware TCP bias changed since commissioning")
        except Exception:
            adapter.close()
            raise
        self.arm = adapter
        self.mark_motion_pending()
        pose = self.arm.verified_pose(self.station)
        self.arm.require_suction_off()
        if not self.at_observation(pose, gate):
            raise RuntimeError("Arm is outside the verified observation start pose")
        self.arm.prepare(self.station, self.check)
        self.refresh_motion_status(self.arm)
        self.after = time.monotonic()
        self.phase = "DETECT"
        self.reason = ""
        if sampling:
            self.run_calibration(plan)
            self.halt("Review calibration evidence before Auto Jacobian", False)
        elif mode == "jacobian":
            self.identify_jacobian(pose)
            self.halt("Review and save the measured Jacobian", False)

    def log_motion(self, event, **data):
        record = {"event": event, "time": time.time(), "mode": self.mode, **data}
        self.motion_log = (*self.motion_log[-15:], record)
        logging.info("Dobot motion %s", json.dumps(record))

    def mark_motion_pending(self):
        if self.stop_marker is None:
            return
        try:
            with self.stop_marker.open("x") as marker:
                marker.write("Inspect station before clearing an unconfirmed stop.\n")
                marker.flush()
                os.fsync(marker.fileno())
            self.marker_owned = True
        except OSError:
            self.stop_unconfirmed = True
            raise

    def confirm_stopped(self):
        pose, joints = self.arm.sample()
        start = time.monotonic()
        while time.monotonic() - start < .35:
            time.sleep(.05)
            current, angles = self.arm.sample()
            if math.dist(pose, current) > .15 or math.dist(joints, angles) > .2:
                raise RuntimeError("TCP or joints still moving after controller stop")
        return pose.tolist()

    def halt(self, reason, fault):
        sampling = self.mode == "calibrate" and self.phase not in ("IDLE","FAULT")
        self.phase = "STOPPING"
        was_unconfirmed = self.stop_unconfirmed
        if self.arm is not None:
            try:
                self.arm.stop()
                pose = self.confirm_stopped()
                self.log_motion("stopped", tcp=pose, reason=reason)
            except Exception as error:
                reason = f"{reason}. Dobot stop unconfirmed ({error})"
                self.stop_unconfirmed = True
                self.log_motion("stop_unconfirmed", reason=reason)
            finally:
                try:
                    self.arm.close()
                except Exception:
                    logging.exception("Failed to close Dobot adapter")
                    self.stop_unconfirmed = True
                finally:
                    self.arm = None
            if self.marker_owned and not self.stop_unconfirmed:
                try:
                    self.stop_marker.unlink()
                    self.marker_owned = False
                except OSError as error:
                    self.stop_unconfirmed = True
                    reason = f"{reason}. Cannot retire stop marker ({error})"
        self.carrying = False
        self.active_target_id = None
        self.position = None
        if not was_unconfirmed:
            self.reason = reason
        self.reset_tracking()
        self.phase = "FAULT" if fault or self.stop_unconfirmed else "IDLE"
        if sampling:
            stage = ("STOP_UNCONFIRMED" if self.stop_unconfirmed else "FAULT" if fault else
                     "REVIEW_REQUIRED" if self.calibration_run.get("stage") == "REVIEW_REQUIRED" else "IDLE")
            self.calibration_run = dict(self.calibration_run, stage=stage, reason=reason, ended_at_s=time.time())
            self.calibration_grant = None
        if self.phase == "FAULT":
            self.fault_reason = self.fault_reason or reason
        else:
            self.fault_reason = ""
        if not self.serial_reader:
            self.robot = {"connected": False}
            self.robot_error = "Connect to read robot status"

    def reset_tracking(self):
        self.center_frames = 0
        self.stability.reset()
        self.observer_reset.set()
        if self.pid:
            self.pid.reset()

    def annotate(self, frame, target, depth_sample=None):
        image = frame.bgr.copy()
        h, w = image.shape[:2]
        cv2.drawMarker(image, (w // 2, h // 2), (220, 238, 255), cv2.MARKER_CROSS, 18, 1)
        self.target = None
        self.bounds = self.pixel_error = None
        if target is not None:
            point = (round(target.x), round(target.y))
            cv2.drawContours(image, [target.contour], 0, (160, 245, 70), 2)
            cv2.circle(image, point, 4, (160, 245, 70), -1)
            self.target = point
            x, y, width, height = cv2.boundingRect(target.contour)
            self.bounds = [x, y, width, height]
            self.pixel_error = [round(target.x - w / 2, 1), round(target.y - h / 2, 1)]
            cv2.rectangle(image, (x, y), (x + width, y + height), (160, 245, 70), 1)
        ok, jpeg = cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, 75])
        if ok:
            self.preview = frame, jpeg.tobytes()
        if frame.depth_mm is not None:
            millimeters = frame.depth_mm
            # OpenCV scales directly to bytes. Mask invalid values in the preview only.
            intensity = cv2.convertScaleAbs(millimeters, alpha=255 / 1600)
            colored = cv2.applyColorMap(intensity, cv2.COLORMAP_TURBO)
            colored[~np.isfinite(millimeters) | (millimeters <= 0)] = 0
            if target:
                cv2.drawContours(colored, [target.contour], 0, (245, 245, 245), 1)
            if depth_sample:
                x, y, width, height = depth_sample.roi
                cv2.rectangle(colored, (x, y), (x + width - 1, y + height - 1), (180, 250, 110), 1)
            ok, depth_jpg = cv2.imencode(".jpg", colored)
            if ok:
                self.depth_preview = frame, depth_jpg.tobytes()

    def move(self, target, follow=False, *, pose_guard=None):
        if pose_guard:
            self.arm.move(self.station, target, self.check, pose_guard=pose_guard)
        else:
            self.arm.move(self.station, target, self.check_follow if follow else self.check)
        if hasattr(self.arm, "status"):
            self.refresh_motion_status(self.arm)
        self.after = time.monotonic()

    def check_follow(self):
        self.check()
        snapshot = self.vision_snapshot
        if self.active_target_id is not None and (snapshot is None or not self.camera.fresh(snapshot[0]) or
                snapshot[1]["target_id"] != self.active_target_id):
            raise RuntimeError("Target lock lost during tracking motion")
        frame = self.motion_frame(self.mode)
        if frame is not self.follow_frame:
            self.follow_frame = frame
            target = self.follow_tracker.detect(frame.bgr)
            if target is None or (self.needs_depth(self.mode) and
                                  measure_depth(frame.depth_mm, target, self.settings) is None):
                raise RuntimeError("Target lost or depth invalid during tracking motion")

    def capture_observation(self):
        self.require_idle()
        if self.serial_reader is None:
            raise RuntimeError("Connect to read TCP before capturing the observation pose")
        self.poll_robot()
        if self.robot.get("tcp") is None or self.robot.get("alarm_active") or self.robot.get("suction"):
            raise RuntimeError("Capture requires valid TCP, clear alarms and suction off")
        vectors = [np.asarray(self.robot.get(key), dtype=float) for key in ("tcp", "joints")]
        if any(v.shape != (4,) or not np.isfinite(v).all() for v in vectors):
            raise RuntimeError("Capture requires four finite TCP coordinates and four joint angles")
        self.pose_candidate, self.pose_joints = (v.tolist() for v in vectors)
        self.reason = "Review the captured TCP and approve the physical observation pose"

    def approve_observation(self):
        self.require_idle()
        if self.pose_candidate is None or not self.station or self.write_station is None:
            raise RuntimeError("Capture TCP and load the verified station safety profile first")
        if self.serial_reader is None:
            raise RuntimeError("Reconnect and capture the observation pose again")
        self.poll_robot()
        current = self.robot.get("tcp")
        if (current is None or self.robot.get("alarm_active") or self.robot.get("suction")
                or math.dist(current, self.pose_candidate) > .2
                or (self.pose_joints is not None and math.dist(self.robot["joints"], self.pose_joints) > .2)):
            raise RuntimeError("TCP changed after capture. Capture the observation pose again")
        if reason := self.identity_blocker(self.robot):
            raise RuntimeError(reason)
        if self.station.motion_feedback():
            raise RuntimeError("Vacuum feedback must be off")
        self.station.check_feedback(current, self.robot["joints"])
        if self.station.probe is not None:
            Station({**self.station.values, "observe_pose_mm_deg": self.pose_candidate}).jacobian_destinations(
                np.asarray(current))
        self.update_station({
            "observe_pose_mm_deg": self.pose_candidate, "tracking_axes_verified": False,
            "image_jacobian_px_per_mm": None, "image_jacobian_resolution": None,
            "image_jacobian_radius_mm": None, "tracking_verified": False, "approach_verified": False,
        })
        self.pose_candidate = self.jacobian_candidate = None
        self.pose_joints = None
        self.reason = "Approved observation pose saved. Identify its image Jacobian before tracking."

    def approve_jacobian(self):
        self.require_idle()
        result = self.jacobian_candidate
        if not result or not self.station or self.write_station is None:
            raise RuntimeError("Complete a successful supervised Jacobian trial first")
        if self.station.motion_feedback():
            raise RuntimeError("Vacuum feedback must be off")
        self.update_station({
            "image_jacobian_px_per_mm": result["matrix"],
            "image_jacobian_resolution": result["resolution"],
            "image_jacobian_radius_mm": result["radius_mm"],
            "tracking_axes_verified": True, "tracking_verified": False, "approach_verified": False,
        })
        self.jacobian_candidate = None
        self.reason = "Measured Jacobian saved and loaded"

    def update_station(self, changes):
        candidate = Station({**self.station.values, **changes})
        self.missing = self.write_station(candidate.values)
        self.configure_controller(candidate)
        self.reset_tracking()

    def probe_sample(self):
        stability = Stability(self.settings["stability_s"], min(2, self.settings["stability_px"]),
                              1, self.camera.settings["max_age_s"])
        last_stamp = None
        start_tcp = self.arm.verified_pose(self.station)
        deadline = time.monotonic() + max(3, 3 * stability.duration)
        while time.monotonic() < deadline:
            self.check_follow()
            frame = self.follow_frame
            if frame.captured > self.after and frame.stamp != last_stamp:
                last_stamp = frame.stamp
                target = self.follow_tracker.previous
                if stability.update(frame.captured, target.x, target.y, 0):
                    tcp = self.arm.verified_pose(self.station)
                    if not self.camera.fresh(frame):
                        raise RuntimeError("RGB expired while reading probe TCP")
                    if math.dist(tcp, start_tcp) > .2:
                        raise RuntimeError("TCP moved while sampling a stationary probe")
                    pixels = np.median(np.asarray(stability.samples)[:, 1:3], axis=0)
                    return tcp, pixels
            self.shutdown.wait(.02)
        raise RuntimeError("Target failed to settle between Jacobian probes")

    def calibration_sample(self, target, bounds):
        self.calibration_run = dict(self.calibration_run, stage="WAIT_STABLE")
        queue_status = self.arm.queue_status
        if (not queue_status or queue_status.get("arrived") is not True or not queue_status.get("requested")
                or queue_status["requested"] != queue_status.get("current")):
            raise RuntimeError("Calibration queue completion unconfirmed")
        before = self.robot
        start = time.monotonic()
        while time.monotonic() - start < .5:
            self.check()
            if self.cancel.wait(.025):
                raise OperatorStop("Operator stop")
            self.arm.alarms()
        self.calibration_run = dict(self.calibration_run, stage="CAPTURE_FEEDBACK")
        self.refresh_motion_status(self.arm)
        received = time.time()
        current = self.robot
        bias = self.arm.tool_bias()
        self.check()
        calibration.check_bounds(bounds, np.asarray(current["tcp"]))
        if (time.monotonic() - self.robot_updated > 1 or math.dist(current["tcp"], target) > .15
                or math.dist(current["tcp"], before["tcp"]) > .15
                or math.dist(current["joints"], before["joints"]) > .2):
            raise RuntimeError("Stale, unstable or misplaced calibration feedback")
        row = dict(current, tool_bias_mm=bias, received_at_s=received, source="GetPose",
                   motion_completion="ARRIVED", queue_status=dict(queue_status))
        error = calibration.record_error(row, dict(device_serial=self.station.values["robot_serial"],
            firmware=self.station.values["robot_firmware"]), self.station.values["verified_tool_bias_mm"])
        if error:
            raise RuntimeError(error)
        return row

    def run_calibration(self, plan):
        station = self.station
        center = station.observe
        bounds = np.asarray(plan["bounds_mm"])
        targets = np.asarray(plan["poses"])
        table = station.values["measured_table_z_mm"]
        bias = station.values["verified_tool_bias_mm"]
        records = list(plan["records"])
        self.calibration_run = dict(self.calibration_run, stage="PLAN_CALIBRATION")
        origin = np.asarray(self.robot["tcp"])
        calibration.check_bounds(bounds, origin)
        if math.dist(origin, center) > .15:
            raise RuntimeError("Calibration origin changed")
        for target in targets:
            station.check_segment(origin, target, self.check)
            station.check_segment(target, center, self.check)
            origin = center
        for index, target in enumerate(targets):
            for expected, destination in ((center, target), (target, center)):
                self.check()
                self.refresh_motion_status(self.arm)
                calibration.check_bounds(bounds, np.asarray(self.robot["tcp"]))
                if math.dist(self.robot["tcp"], expected) > .15 or self.arm.tool_bias() != bias:
                    raise RuntimeError("Calibration path start or TCP bias changed")
                self.calibration_run = dict(self.calibration_run, stage="EXECUTE_APPROVED_POSE")
                def guard(pose, starting):
                    calibration.check_bounds(bounds, pose)
                    if starting and math.dist(pose, expected) > .15:
                        raise RuntimeError("Calibration start drifted during path verification")

                self.move(destination, pose_guard=guard)
                row = self.calibration_sample(destination, bounds)
                if destination is target:
                    records.append(row)
                    self.calibration_run = dict(self.calibration_run, stage="VALIDATE_SAMPLES", records=list(records))
                    self.calibration_run = dict(self.calibration_run, stage="COMPUTE_KINEMATICS")
                    check = calibration.evaluate(records, bias, table)
                    self.calibration_run = dict(self.calibration_run, stage="VERIFY_COORDINATE_FRAME", evidence=check)
                    if check["status"] not in ("MATCHED","NEED_STATIONARY_POSES","NEED_INDEPENDENT_JOINT_POSES"):
                        raise RuntimeError(check["status"])
                    self.calibration_run = dict(self.calibration_run, stage="VERIFY_TABLE_Z")
                    if check.get("table_z_mismatch"):
                        raise RuntimeError("Calibration table datum mismatch")
            self.calibration_run = dict(self.calibration_run, progress=int(90*(index+1)/len(targets)))
            if check["status"] == "MATCHED":
                break
        self.check()
        self.calibration_run = dict(self.calibration_run, stage="GENERATE_WORKSPACE_PREVIEW")
        if check["status"] != "MATCHED" or check.get("table_z_mismatch") is not False:
            raise RuntimeError("Insufficient independent measured calibration samples")
        station.model_guard.check([np.asarray(r["tcp"]) for r in records], [np.asarray(r["joints"]) for r in records],
                                  self.check, station.timeout, feedback=True)
        self.check()
        self.calibration_run = dict(self.calibration_run, stage="REVIEW_REQUIRED", progress=100,
                                    model_sha256=station.values["robot_model_sha256"], feedback_matches=True,
                                    sampled_bounds_mm=np.stack([np.min([r["tcp"] for r in records], axis=0),
                                                                np.max([r["tcp"] for r in records], axis=0)], axis=1).tolist())

    def identify_jacobian(self, pose):
        center = self.station.observe
        destinations = self.station.jacobian_destinations(pose)
        self.follow_tracker = Tracker(self.settings)
        observation = self.observation
        if observation is None or observation[1] is None or not self.camera.fresh(observation[0]):
            raise RuntimeError("No fresh target at the start of Jacobian identification")
        self.follow_tracker.previous = observation[1]
        self.follow_frame = None
        shape = self.probe_shape
        samples = []
        actual_excursions = []
        reference_pixel = None
        for axis, sign, offset in destinations * 2:
            self.calibration_progress = "x" if axis == 0 else "y"
            before, pixel_before = self.probe_sample()
            if not self.at_observation(before, "jacobian"):
                raise RuntimeError("TCP drifted from the approved observation pose")
            if reference_pixel is None:
                reference_pixel = pixel_before
            for waypoint in self.station.jacobian_waypoints(before, offset):
                self.move(waypoint, follow=True)
            end, pixel_end = self.probe_sample()
            if abs(end[3] - before[3]) > .15:
                raise RuntimeError("TCP yaw changed during a translation probe")
            sample = {"tcp_before": before.tolist(), "tcp_after": end.tolist(),
                      "pixel_before": pixel_before.tolist(), "pixel_after": pixel_end.tolist(),
                      "delta_tcp_mm": (end[:3] - before[:3]).tolist(),
                      "delta_pixel": (pixel_end - pixel_before).tolist()}
            self.log_motion("jacobian_probe", **sample)
            samples.append(sample)
            actual_excursions.append(sign * (end[axis] - center[axis]))
            for waypoint in self.station.jacobian_waypoints(end, center):
                self.move(waypoint, follow=True)
            _, returned_pixel = self.probe_sample()
            if math.dist(reference_pixel, returned_pixel) > 2:
                raise RuntimeError("Pixel baseline drifted after returning to the observation pose")
        self.calibration_progress = "evaluate"
        matrix, residual = fit_image_jacobian(samples)
        radius = min(actual_excursions) - .8
        if radius <= 0:
            raise RuntimeError("Measured probe travel is too small to establish a tracking envelope")
        self.jacobian_candidate = {"matrix": matrix.tolist(), "resolution": [shape[1], shape[0]],
                                   "radius_mm": radius, "max_residual_px": residual, "samples": samples,
                                   "rank": int(np.linalg.matrix_rank(matrix)),
                                   "condition_number": float(np.linalg.cond(matrix))}

    def path(self, start, waypoints):
        steps = []
        for end in waypoints:
            count = max(1, math.ceil(math.dist(start[:3], end[:3]) / (self.station.max_segment * 0.8)))
            for pose in np.linspace(start, end, count + 1)[1:]:
                self.station.check_segment(start, pose, self.check)
                steps.append(pose)
                start = pose
        return steps

    def vacuum(self, wanted):
        self.arm.alarms()
        self.check()
        self.arm.suction(wanted)
        deadline = time.monotonic() + 1.5
        while time.monotonic() < deadline:
            if self.check() == wanted:
                return
            self.arm.alarms()
            time.sleep(0.03)
        raise RuntimeError("Vacuum feedback did not confirm suction state")

    def pick_place(self, pose, xyz):
        self.phase = "3D POSITION"
        self.position = [round(float(axis), 2) for axis in xyz]
        if (not self.station.pick_surface[0] <= xyz[2] <= self.station.pick_surface[1]
                or np.any(xyz[:2] < self.station.pick_xy[:, 0]) or np.any(xyz[:2] > self.station.pick_xy[:, 1])):
            self.reason = "Target 3D position is outside the commissioned pick region"
            self.stability.reset()
            return
        pick = np.r_[xyz, pose[3]]
        pick[2] += self.station.cup_z_offset
        place = self.station.place
        observe = self.station.observe
        safe_z = max(pose[2], observe[2], place[2] + self.station.cycle_clearance,
                     pick[2] + self.station.cycle_clearance)
        if self.station.safe_z is not None:
            if safe_z > self.station.safe_z:
                raise RuntimeError("Target requires clearance above the commissioned safe Z")
            safe_z = self.station.safe_z
        above = lambda waypoint: np.array([waypoint[0], waypoint[1], safe_z, waypoint[3]])
        down = self.path(pose, [above(pose), above(pick), pick])
        transfer = self.path(pick, [above(pick), above(place), place])
        retreat = self.path(place, [above(place), above(observe), observe])
        trial_return = self.path(pick, [above(pick), above(pose), pose]) if self.mode == "approach" else []
        self.phase, self.reason = "PRE-GRASP", ""
        for point in down:
            self.phase = "APPROACH" if self.mode == "approach" else "PICK"
            self.move(point)
        if self.mode == "approach":
            self.phase = "RETURN"
            for point in trial_return:
                self.move(point)
            self.halt("Approach trial completed with suction off", False)
            self.approach_passed = self.phase == "IDLE" and not self.stop_unconfirmed
            return
        self.phase = "SUCTION"
        self.vacuum(True)
        self.carrying = True
        self.phase = "PLACE"
        for point in transfer:
            self.move(point)
        self.carrying = False
        self.vacuum(False)
        for point in retreat:
            self.move(point)
        self.completed += 1
        self.reset_tracking()
        self.phase = "REPEAT"

    def process(self, frame, target):
        if not self.camera.fresh(frame) or frame.captured <= self.after:
            return
        if target is None:
            self.center_frames = 0
            if self.mode.startswith("track"):
                self.pid.reset()
                raise RuntimeError("Target lost. Tracking stopped")
            self.phase = "DETECT"
            self.reason = ""
            self.position = None
            self.stability.reset()
            self.pid.reset()
            return
        self.phase = "TRACK"
        grasp = self.needs_depth(self.mode)
        depth = measure_depth(frame.depth_mm, target, self.settings) if grasp else None
        if grasp and depth is None:
            self.center_frames = 0
            self.reason = "No reliable measured depth on the target"
            self.stability.reset()
            self.pid.reset()
            return
        active_axes = {"track_x": [1, 0], "track_y": [0, 1]}.get(self.mode, [1, 1])
        error, output, centered = tracking_step(self.pid, target, frame.bgr.shape, frame.captured,
                                             self.deadband(frame.bgr.shape), active_axes)
        self.phase = "CENTER"
        self.reason = ""
        if not centered:
            self.center_frames = 0
            self.stability.reset()
            pose = self.arm.verified_pose(self.station)
            self.station.check_tracking_pose(pose)
            delta = self.station.tracking_delta(output, frame.bgr.shape)
            if np.any(delta):
                requested = pose + np.r_[delta, 0]
                self.station.check_tracking_pose(requested)
                self.follow_tracker = Tracker(self.settings)
                self.follow_tracker.previous = target
                self.follow_frame = frame
                details = {"frame_stamp_ns": str(frame.stamp), "target_id": self.active_target_id,
                           "pixel_error": error.tolist(), "pid_output": output.tolist(),
                           "tcp_before": pose.tolist(), "proposed_tcp": requested.tolist()}
                self.log_motion("proposed", **details)
                self.move(requested, follow=True)
                actual = self.arm.verified_pose(self.station)
                self.station.check_tracking_pose(actual)
                self.log_motion("completed", **details, actual_tcp=actual.tolist())
                if self.mode.startswith("track") and math.dist(actual[:3], pose[:3]) > .15:
                    self.tracking_trials.add(self.mode)
            return
        self.pid.reset()
        self.center_frames += 1
        self.phase = "STABILITY CHECK"
        if self.center_frames < self.settings.get("centered_frames", 1):
            return
        if self.mode.startswith("track"):
            self.phase = "CENTERED"
            return
        if self.stability.update(frame.captured, target.x, target.y, depth):
            self.phase = "DEPTH"
            xyz = deproject(target, depth, frame.k, frame.d, frame.model)
            pose = self.arm.verified_pose(self.station)
            if self.camera.fresh(frame):
                self.pick_place(pose, to_robot(xyz, pose, self.station.tool_from_camera))

    def run(self):
        last_observation = None
        while not self.shutdown.is_set():
            try:
                if self.cancel.is_set():
                    while not self.commands.empty():
                        self.commands.get_nowait()
                    self.halt("Operator stop", self.phase == "FAULT")
                    self.cancel.clear()
                if not self.commands.empty():
                    command, value = self.commands.get_nowait()
                    if self.arm is not None:
                        logging.info("Skipped %s because the arm is already active", command)
                        continue
                    if self.direct and self.direct.status(None)["mode"] == "monitor":
                        logging.info("Skipped %s because Monitor Mode is active", command)
                        continue
                    try:
                        if command == "setup-readback":
                            try:
                                self.require_idle()
                                if self.serial_reader is None:
                                    self.connect()
                                else:
                                    self.poll_robot()
                                    self.read_tool_reference()
                            except (RuntimeError, OSError) as error:
                                self.robot_error = str(error)
                            except Exception as error:
                                value.set_exception(RuntimeError(str(error)))
                                continue
                            value.set_result(None)
                        elif command == "connect":
                            self.connect()
                        elif command == "read-tool-bias":
                            self.open_readback()
                            self.poll_robot()
                            self.read_tool_reference()
                        elif command == "disconnect":
                            if self.arm or self.phase not in ("IDLE", "FAULT"):
                                raise RuntimeError("Disconnect is available while motion is disarmed")
                            self.disconnect()
                            self.robot_error = "Connect to read robot status"
                        elif command == "test-serial":
                            self.test_serial()
                        elif command == "camera-auto":
                            self.require_idle()
                            self.camera.controls.enable_auto()
                        elif command == "save-camera":
                            self.require_idle()
                            if not self.camera.fresh(self.camera.rgb):
                                raise RuntimeError("Fresh color frames are required to save the camera settings")
                            self.camera.controls.save(self.camera.brightness)
                            self.reason = "Saved the verified camera auto settings"
                        elif command == "teach":
                            self.teach_color(value)
                        elif command == "cancel-teach":
                            self.cancel_teach(value)
                        elif command == "save-color":
                            self.save_color()
                        elif command == "capture-observation":
                            if value is None:
                                self.capture_observation()
                            elif value.set_running_or_notify_cancel():
                                try:
                                    self.capture_observation()
                                    value.set_result((self.pose_candidate, self.pose_joints))
                                except Exception as error:
                                    value.set_exception(RuntimeError(str(error)))
                        elif command == "approve-station-profile":
                            activate, result = value
                            if result.set_running_or_notify_cancel():
                                try:
                                    result.set_result(activate())
                                except Exception as error:
                                    result.set_exception(error)
                        elif command in ("approve-observation", "save-jacobian"):
                            with self.direct.lock if self.direct else nullcontext():
                                if self.direct:
                                    review = (command == "approve-observation" and self.direct.mode == "commissioning"
                                              and value == ("review", self.direct.revision))
                                    if (self.monitor_only or self.cancel.is_set() or self.stop_unconfirmed or
                                            not (review or self.direct.allows_grant(value))):
                                        raise RuntimeError("Station authorization changed before approval")
                                (self.approve_observation if command == "approve-observation"
                                 else self.approve_jacobian)()
                        elif command == "motion":
                            if self.direct or isinstance(value, tuple):
                                self.start(*value)
                            else:
                                self.start(value)
                        elif command == "reset":
                            if self.phase == "FAULT" and not self.stop_unconfirmed:
                                self.halt("Fault reset", False)
                        elif command == "saved-color":
                            self.select_color(value, saved=True)
                        elif command == "color":
                            self.select_color(value)
                    except Exception as error:
                        if self.arm or self.phase == "START":
                            raise
                        if command in ("connect", "test-serial"):
                            self.robot_error = str(error)
                            if self.serial_reader is None and not isinstance(error, ProtocolError):
                                self.serial_diagnostics = {"open_error": str(error)}
                        self.reason = str(error)
                if self.serial_reader and time.monotonic() - self.robot_updated >= 0.5:
                    self.poll_robot()
                    if not self.direct or self.direct.status(None)["mode"] == "commissioning":
                        self.collect_stationary_frame()
                if self.arm is not None:
                    self.check()
                    if time.monotonic() - self.robot_updated >= .5:
                        self.refresh_motion_status(self.arm)
                        if not self.needs_depth(self.mode):
                            pose = np.asarray(self.robot["tcp"])
                            self.station.check_tracking_pose(pose)
                observation = self.observation
                if self.arm is not None and observation is not None and observation is not last_observation:
                    last_observation = observation
                    frame, target = observation
                    current = self.vision_snapshot
                    if self.active_target_id is not None and (current is None or
                            current[1]["target_id"] != self.active_target_id):
                        raise RuntimeError("Target lost. Tracking stopped")
                    if ((not self.needs_depth(self.mode) or frame.depth_mm is not None)
                            and frame.optical_frame == self.station.values["camera_frame"]):
                        self.process(frame, target)
                elif self.arm is not None and self.active_target_id is not None:
                    current = self.vision_snapshot
                    if current is None or not self.camera.fresh(current[0]):
                        raise RuntimeError("Target observation stream is stale")
            except Exception as error:
                logging.exception("Vision cycle paused")
                self.halt(str(error), not isinstance(error, OperatorStop))
                self.cancel.clear()
            self.shutdown.wait(0.02)
        self.halt("Service stopped", self.phase == "FAULT")
        self.disconnect()

    def observe(self):
        last_frame = None
        while not self.shutdown.is_set():
            if self.observer_reset.is_set():
                last_frame = None
                self.vision_snapshot = None
                self.tracker.previous = None
                self.preview_stability.reset()
                self.color_stability.reset()
                self.preview_stability.duration = self.color_stability.duration = self.settings["stability_s"]
                self.preview_pid.reset()
                self.target_stable = False
                self.target_lock = "Searching"
                self.target_id = None
                self.observer_reset.clear()
            rgbd = self.registered_frame()
            rgb = self.camera.rgb
            color_motion = self.arm is not None and not self.needs_depth(self.mode)
            use_pair = not color_motion and self.camera.fresh(rgbd)
            frame = rgbd if use_pair else rgb
            if self.camera.fresh(frame) and frame is not last_frame:
                last_frame = frame
                try:
                    was_locked = self.tracker.previous is not None
                    target = self.tracker.detect(frame.bgr)
                    if target:
                        self.target_lock = "Locked" if was_locked else "Acquired"
                        if not was_locked:
                            self.lock_sequence += 1
                            self.target_id = self.lock_sequence
                            self.preview_pid.reset()
                    else:
                        self.target_id = None
                        if was_locked:
                            self.target_lock = "Lost"
                        self.color_stability.reset()
                    color_stable = target is not None and self.color_stability.update(
                        frame.captured, target.x, target.y, 0)
                    self.depth_sample = (sample_depth(frame.depth_mm, target, self.settings)
                                         if target is not None and frame.depth_mm is not None else None)
                    self.annotate(frame, target, self.depth_sample)
                    self.depth = self.depth_sample.depth_mm if self.depth_sample else None
                    if self.depth is None:
                        self.preview_stability.reset()
                        self.target_stable = False
                    else:
                        self.target_stable = self.preview_stability.update(
                            frame.captured, target.x, target.y, self.depth)
                    xyz = None
                    depth_error = ""
                    if self.depth is not None:
                        try:
                            xyz = deproject(target, self.depth, frame.k, frame.d, frame.model)
                        except (cv2.error, ValueError, TypeError) as error:
                            depth_error = str(error)
                    self.camera_xyz = None if xyz is None else xyz.tolist()
                    self.preview_tracking = self.preview_correction(frame, target)
                    if self.arm is None:
                        self.position = None
                        pose = self.robot.get("tcp")
                        if (xyz is not None and self.station and not self.station.grasp_error
                                and self.station.values.get("hand_eye_verified") is True and pose is not None
                                and frame.optical_frame == self.station.values["camera_frame"]
                                and self.robot_still_since < frame.captured - .5
                                and abs(self.robot_updated - frame.captured) < .55):
                            self.position = to_robot(xyz, pose, self.station.tool_from_camera).tolist()
                    self.vision_snapshot = frame, {
                        "stamp": str(frame.stamp), "target_px": self.target, "bounds_px": self.bounds,
                        "contour_area_px": cv2.contourArea(target.contour) if target is not None else None,
                        "pixel_error": self.pixel_error, "target_id": self.target_id,
                        "target_lock": self.target_lock, "target_stable": self.target_stable,
                        "color_stable": color_stable,
                        "depth_sample": self.depth_sample, "depth_mm": self.depth,
                        "depth_error": depth_error,
                        "camera_xyz": self.camera_xyz, "position_mm": self.position,
                        "tracking_preview": self.preview_tracking,
                    }
                    self.observation = frame, target
                    self.vision_error = ""
                except (cv2.error, ValueError, TypeError) as error:
                    self.observation = None
                    self.vision_snapshot = None
                    self.vision_error = str(error)
                    self.preview_pid.reset()
                    self.preview_tracking = {"output": None, "cartesian_mm": None, "reason": str(error)}
            self.shutdown.wait(0.016)

    def preview_correction(self, frame, target):
        preview = {"output": None, "cartesian_mm": None, "reason": ""}
        if target is None:
            self.preview_pid.reset()
            preview["reason"] = "No target"
            return preview
        _, output, centered = tracking_step(self.preview_pid, target, frame.bgr.shape, frame.captured,
                                             self.deadband(frame.bgr.shape))
        preview.update(output=output.tolist(), centered=centered,
                       mode="Verified station PID" if self.preview_map_verified else "Normalized P preview")
        if not self.preview_map_verified or frame.optical_frame != self.station.values["camera_frame"]:
            preview["reason"] = "Cartesian correction requires a verified image Jacobian and matching optical frame"
            return preview
        tcp = self.robot.get("tcp")
        if tcp is None or time.monotonic() - self.robot_updated > 1:
            preview["reason"] = "Fresh idle TCP is required to check the proposed correction"
            return preview
        try:
            pose = np.asarray(tcp)
            self.station.check_tracking_pose(pose)
            offset = self.station.tracking_delta(output, frame.bgr.shape)
            self.station.check_tracking_pose(pose + np.r_[offset, 0])
            self.station.check_segment(pose, pose + np.r_[offset, 0])
            preview["cartesian_mm"] = offset.tolist()
        except RuntimeError as error:
            preview["reason"] = str(error)
        return preview

    def select_color(self, name, *, saved=False):
        if self.arm or self.phase not in ("IDLE", "FAULT"):
            raise RuntimeError("Stop motion before changing the color")
        if saved or (name in self.taught_colors and name not in ("station", "red", "sample")):
            if name not in self.taught_colors:
                raise RuntimeError("Selected taught color is unavailable")
            self.settings["lab"], self.lab_source = self.taught_colors[name], f"Taught {name}"
        elif name == "station" and self.calibrated_lab:
            self.settings["lab"], self.lab_source = self.calibrated_lab, "Station LAB"
        elif name == "red":
            self.settings["lab"], self.lab_source = RED_PREVIEW_LAB, "Red preview"
        elif name == "sample":
            frame = self.camera.rgb
            if not self.camera.fresh(frame):
                raise RuntimeError("Fresh RGB is required to sample the red block")
            h, w = frame.bgr.shape[:2]
            patch = frame.bgr[h // 2 - 7:h // 2 + 8, w // 2 - 7:w // 2 + 8]
            lab = cv2.cvtColor(patch, cv2.COLOR_BGR2LAB)
            pixels = lab[(lab[:, :, 1] >= 155) & (lab[:, :, 2] >= 143)]
            if len(pixels) < 150:
                raise RuntimeError("Fill the center crosshair with the red block before sampling")
            low, high = np.percentile(pixels, (5, 95), axis=0)
            self.settings["lab"] = [np.maximum(low - [18, 11, 11], [0, 146, 137]).astype(int).tolist(),
                                    np.minimum(high + [18, 11, 11], 255).astype(int).tolist()]
            self.lab_source = "Sampled red preview"
        else:
            raise RuntimeError("Selected LAB profile is unavailable")
        self.taught_name = None
        self.teach_previous = self.teach_owner = None
        self.reset_tracking()

    def require_idle(self):
        if self.phase != "IDLE" or self.arm:
            raise RuntimeError("Use this action while the arm is disarmed in IDLE")

    def teach_color(self, selection):
        if self.arm is not None or self.phase not in ("IDLE", "FAULT"):
            raise RuntimeError("Color teaching requires motion to be inactive")
        frame = selection["frame"]
        if frame is None or str(frame.stamp) != selection["stamp"] or time.monotonic() - frame.received > 60:
            raise RuntimeError("Capture a fresh color frame before teaching")
        lab = teach_lab(frame.bgr, selection["x"], selection["y"])
        if self.teach_previous is None:
            self.teach_previous = self.settings["lab"], self.lab_source
        self.teach_owner = selection.get("owner")
        self.settings["lab"] = lab
        self.taught_name = selection["name"]
        self.taught_at = time.monotonic()
        self.lab_source = f"Taught {self.taught_name} preview"
        self.reason = "Inspect the outline on live RGB, then save the taught color"
        self.reset_tracking()

    def cancel_teach(self, owner):
        if self.arm is not None or self.phase not in ("IDLE", "FAULT"):
            raise RuntimeError("Color teaching requires motion to be inactive")
        if self.teach_previous is None or self.teach_owner != owner:
            return
        self.settings["lab"], self.lab_source = self.teach_previous
        self.taught_name = self.teach_previous = self.teach_owner = None
        self.reason = "Color teaching cancelled"
        self.reset_tracking()

    def color_save_blocker(self):
        if self.arm is not None or self.phase not in ("IDLE", "FAULT"):
            return "Color teaching requires motion to be inactive"
        recent = self.observation
        if (self.taught_name is None or recent is None or recent[1] is None
                or recent[0].captured <= self.taught_at or not self.camera.fresh(recent[0])):
            return "Teach a color and confirm its contour in the live view first"
        return ""

    def save_color(self):
        if reason := self.color_save_blocker():
            raise RuntimeError(reason)
        updated = {**self.taught_colors, self.taught_name: self.settings["lab"]}
        pending = self.colors_file.with_suffix(".json.tmp")
        pending.write_text(json.dumps(updated, indent=2) + "\n")
        pending.replace(self.colors_file)
        self.taught_colors = updated
        self.lab_source = f"Taught {self.taught_name}"
        self.teach_previous = self.teach_owner = None
        self.reason = "Saved the taught color for preview"
