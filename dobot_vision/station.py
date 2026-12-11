"""Runtime validation of measured station geometry and interlock feedback."""
import json
import math
import os
from pathlib import Path
import stat
import time

import numpy as np

from .vision import cartesian_correction
from .robot_model import ModelPathCheck

MAGICIAN_JOINT_LIMITS = np.array([[-120, 120], [-5, 90], [-15, 90], [-140, 140]])
MAGICIAN_PAYLOAD_G = 500
GRASP_FIELDS = frozenset({"hand_eye_verified", "tracking_verified", "approach_verified",
                         "tool_from_camera", "pick_xy_mm", "pick_surface_z_mm", "place_pose_mm_deg",
                         "cup_z_offset_mm", "clearance_mm", "safe_z_mm", "part_mass_g"})


def array(mapping, name, shape):
    value = np.asarray(mapping[name], dtype=float)
    if value.shape != shape or not np.isfinite(value).all():
        raise ValueError(f"Invalid station field {name}")
    return value


def positive(mapping, name):
    value = float(mapping[name])
    if not math.isfinite(value) or value <= 0:
        raise ValueError(f"Invalid station field {name}")
    return value


def inverse_kinematics(pose, link, joint_map, elbow):
    x, y, z, rotation = pose
    upper, lower, base_z, radial_offset = link
    yaw = math.atan2(y, x)
    radius = math.hypot(x, y) - radial_offset
    vertical = z - base_z
    cosine = (radius ** 2 + vertical ** 2 - upper ** 2 - lower ** 2) / (2 * upper * lower)
    if radius <= 0 or not -0.998 < cosine < 0.998:
        raise RuntimeError("Pose outside the commissioned kinematic branch")
    relative = elbow * math.acos(cosine)
    shoulder = math.atan2(vertical, radius) - math.atan2(lower * math.sin(relative),
                                                        upper + lower * math.cos(relative))
    geometric = np.degrees([yaw, shoulder, shoulder + relative, math.radians(rotation) - yaw])
    return geometric * joint_map[:, 0] + joint_map[:, 1]



class Station:
    def __init__(self, values):
        if not isinstance(values, dict) or values.get("verified") is not True:
            raise ValueError("Station measurements have not been verified")
        self.values = values
        self.model_guard = ModelPathCheck(values["robot_model_sha256"]) if values.get("robot_model_sha256") else None
        self.workspace = array(values, "workspace_mm", (3, 2))
        self.joints = array(values, "joint_limits_deg", (4, 2))
        if np.any(self.workspace[:, 0] >= self.workspace[:, 1]) or np.any(self.joints[:, 0] >= self.joints[:, 1]):
            raise ValueError("Inverted limits")
        if (np.any(self.joints[:, 0] < MAGICIAN_JOINT_LIMITS[:, 0])
                or np.any(self.joints[:, 1] > MAGICIAN_JOINT_LIMITS[:, 1])):
            raise ValueError("Station joint limits exceed the Dobot Magician specifications")
        self.observe = (array(values, "observe_pose_mm_deg", (4,))
                        if values.get("observe_pose_mm_deg") is not None else None)
        self.tracking_axes = (array(values, "tracking_axes", (3, 2))
                              if values.get("tracking_axes") is not None else None)
        self.gains = (array(values, "pid_gains", (2, 3)) if values.get("pid_gains") is not None
                      else np.array([[.25, 0, 0], [.25, 0, 0]]))
        self.image_jacobian = self.jacobian_resolution = self.jacobian_radius = None
        self.probe = (positive(values, "jacobian_probe_mm")
                      if values.get("jacobian_probe_mm") is not None else None)
        if values.get("image_jacobian_px_per_mm") is not None:
            self.image_jacobian = array(values, "image_jacobian_px_per_mm", (2, 2))
            resolution = array(values, "image_jacobian_resolution", (2,))
            if np.linalg.cond(self.image_jacobian) > 10 or np.any(resolution <= 0) or np.any(resolution % 1):
                raise ValueError("Invalid measured image Jacobian or resolution")
            self.jacobian_resolution = tuple(int(value) for value in resolution)
            self.jacobian_radius = positive(values, "image_jacobian_radius_mm")
        self.coupled = None
        if values.get("joint_2_minus_3_limits_deg") is not None:
            self.coupled = array(values, "joint_2_minus_3_limits_deg", (2,))
            if self.coupled[0] >= self.coupled[1]:
                raise ValueError("Inverted joint 2 minus joint 3 limits")
        self.link = array(values, "kinematics_mm", (4,))
        self.minimum_tcp_z = None
        self.reach = values.get("manufacturer_reach_mm")
        table_fields = ("shoulder_above_mount_mm", "assembly_drop_mm", "table_clearance_mm", "measured_table_z_mm")
        if any(values.get(field) is not None for field in table_fields):
            clearance = positive(values, "table_clearance_mm")
            drop = float(values["assembly_drop_mm"])
            if not math.isfinite(drop) or drop < 0:
                raise ValueError("Invalid camera and tool drop below TCP")
            bias = values.get("verified_tool_bias_mm")
            bias_z = 0 if bias is None else array(values, "verified_tool_bias_mm", (3,))[2]
            measured_plane = values.get("measured_table_z_mm")
            plane = (float(measured_plane) if measured_plane is not None else
                     self.link[2] - bias_z - positive(values, "shoulder_above_mount_mm"))
            if not math.isfinite(plane):
                raise ValueError("Invalid measured table plane")
            self.minimum_tcp_z = plane + drop + clearance
        self.joint_map = array(values, "joint_map", (4, 2))
        self.elbow = values["elbow_branch"]
        if self.elbow not in (-1, 1) or np.any(self.link[:2] <= 0) or not np.all(np.abs(self.joint_map[:, 0]) == 1):
            raise ValueError("Invalid kinematic model")
        if np.any(self.gains < 0) or (self.tracking_axes is not None
                                     and np.linalg.matrix_rank(self.tracking_axes) != 2):
            raise ValueError("Invalid tracking controller")
        self.step = positive(values, "tracking_step_mm")
        self.max_segment = positive(values, "max_segment_mm")
        self.velocity = positive(values, "velocity_mm_s")
        self.acceleration = positive(values, "acceleration_mm_s2")
        self.ptp_ratios = tuple(values.get(key, 100) for key in ("velocity_ratio_percent", "acceleration_ratio_percent"))
        if any(type(v) not in (int, float) or not 0 < v <= 100 for v in self.ptp_ratios):
            raise ValueError("Invalid PTP common velocity or acceleration ratio")
        self.timeout = positive(values, "move_timeout_s")
        self.feedback_age = positive(values, "feedback_max_age_s")
        self.kinematic_tolerance = positive(values, "model_tolerance_deg")
        self.payload = positive(values, "payload_limit_g")
        self.tool_mass = positive(values, "tool_mass_g")
        if self.payload > MAGICIAN_PAYLOAD_G or self.tool_mass > self.payload:
            raise ValueError("Tool payload exceeds station limit")
        if self.step > self.max_segment or self.feedback_age > 0.5 or self.kinematic_tolerance > 5:
            raise ValueError("Tracking, kinematic or feedback limit out of range")
        if self.probe is not None and not 1.6 < self.probe <= self.step:
            raise ValueError("Probe distance must exceed two TCP arrival tolerances and stay within the tracking step")
        self.feedback_path = Path(values["feedback_path"])
        self.port = values["port"]
        if not self.feedback_path.is_absolute() or not self.port.startswith("/dev/serial/by-id/"):
            raise ValueError("A station feedback path and verified serial identity are required")
        if not isinstance(values["camera_frame"], str) or not values["camera_frame"]:
            raise ValueError("Missing commissioned camera optical frame")
        if self.observe is not None:
            self.check_pose(self.observe)
        self.grasp_error = ""
        try:
            self.load_grasp(values)
        except (KeyError, TypeError, ValueError, RuntimeError) as error:
            self.grasp_error = str(error)

    def load_grasp(self, values):
        if self.observe is None:
            raise ValueError("Approve an observation pose")
        self.tool_from_camera = array(values, "tool_from_camera", (4, 4))
        rotation = self.tool_from_camera[:3, :3]
        if not (np.allclose(rotation.T @ rotation, np.eye(3), atol=1e-5)
                and np.isclose(np.linalg.det(rotation), 1, atol=1e-5)
                and np.allclose(self.tool_from_camera[3], [0, 0, 0, 1])):
            raise ValueError("Invalid rigid camera transform")
        self.pick_surface = array(values, "pick_surface_z_mm", (2,))
        self.pick_xy = array(values, "pick_xy_mm", (2, 2))
        self.place = array(values, "place_pose_mm_deg", (4,))
        if np.any(self.pick_xy[:, 0] >= self.pick_xy[:, 1]) or self.pick_surface[0] >= self.pick_surface[1]:
            raise ValueError("Invalid pick region")
        self.cycle_clearance = positive(values, "clearance_mm")
        self.safe_z = float(values["safe_z_mm"]) if values.get("safe_z_mm") is not None else None
        if self.safe_z is not None and (not math.isfinite(self.safe_z) or
                not max(self.observe[2], self.place[2] + self.cycle_clearance) <= self.safe_z <= self.workspace[2, 1]):
            raise ValueError("Safe Z is outside the commissioned lift corridor")
        self.cup_z_offset = float(values["cup_z_offset_mm"])
        if not math.isfinite(self.cup_z_offset):
            raise ValueError("Invalid cup offset")
        if positive(values, "part_mass_g") + self.tool_mass > self.payload:
            raise ValueError("Grasp payload exceeds station limit")
        self.check_pose(self.place)

    def tracking_delta(self, output, shape):
        if self.image_jacobian is None:
            return cartesian_correction(output, self.tracking_axes, self.step)
        if (shape[1], shape[0]) != self.jacobian_resolution:
            raise RuntimeError("RGB resolution changed since Jacobian identification")
        pixel_output = output * (np.array(self.jacobian_resolution) / 2)
        axes = np.vstack((-np.linalg.inv(self.image_jacobian), np.zeros((1, 2))))
        return cartesian_correction(pixel_output, axes, self.step)

    def check_tracking_pose(self, pose):
        if self.image_jacobian is None:
            return
        if (np.linalg.norm(pose[:2] - self.observe[:2], ord=1) > self.jacobian_radius
                or abs(pose[2] - self.observe[2]) > .8
                or abs(pose[3] - self.observe[3]) > .2):
            raise RuntimeError("TCP is outside the measured image Jacobian envelope")

    def jacobian_waypoints(self, start, end):
        # Each command reserves the driver's 0.8 mm arrival tolerance.
        distance = float(np.linalg.norm(end[:3] - start[:3]))
        count = max(1, math.ceil(distance / (self.max_segment - .8)))
        waypoints = np.linspace(start, end, count + 1)
        for previous, target in zip(waypoints, waypoints[1:]):
            self.check_segment(previous, target)
        return waypoints[1:]

    def jacobian_destinations(self, start):
        destinations = []
        for axis, sign in ((0, 1), (0, -1), (1, 1), (1, -1)):
            offset = self.observe.copy()
            offset[axis] += self.probe * sign
            self.jacobian_waypoints(start, offset)
            self.jacobian_waypoints(offset, self.observe)
            destinations.append((axis, sign, offset))
        return destinations

    def feedback(self):
        return self.read_safety_feedback(require_vacuum=True)

    @property
    def operator_safety(self):
        evidence = self.values.get("operator_safety")
        if (isinstance(evidence, dict) and evidence.get("source") == "station_operator"
                and evidence.get("reviewed_at") and evidence.get("draft_sha256")
                and evidence.get("feedback_path") == str(self.feedback_path)
                and evidence.get("robot_serial") and evidence["robot_serial"] == self.values.get("robot_serial")
                and evidence.get("robot_firmware") == self.values.get("robot_firmware")):
            return evidence
        return {}

    @property
    def stop_is_verified(self):
        return self.values.get("stop_verified") is True and (
            "operator_safety" not in self.values or bool(self.operator_safety))

    def motion_feedback(self, require_vacuum=False):
        if require_vacuum or self.operator_safety.get("tracking_without_vacuum") is not True:
            return self.feedback()
        return self.read_safety_feedback(require_vacuum=False)

    def read_safety_feedback(self, require_vacuum):
        state = self.check_interlock()
        if "vacuum" not in state and not require_vacuum:
            return None
        if type(state.get("vacuum")) is not bool:
            raise RuntimeError("Live vacuum feedback is required or invalid")
        return state["vacuum"]

    def check_interlock(self):
        with os.fdopen(os.open(self.feedback_path, os.O_RDONLY | os.O_NONBLOCK)) as source:
            metadata = os.fstat(source.fileno())
            age = time.time() - metadata.st_mtime
            if not stat.S_ISREG(metadata.st_mode) or not 0 <= age <= self.feedback_age:
                raise RuntimeError("Station feedback is stale")
            raw = source.read(1025)
        if len(raw) > 1024:
            raise RuntimeError("Station feedback exceeds the size limit")
        state = json.loads(raw)
        if not isinstance(state, dict) or state.get("permit") is not True or "error" in state:
            raise RuntimeError("Station interlock is open or feedback is invalid")
        return state

    def check_joints(self, joints, margin=0):
        joints = np.asarray(joints)
        if (not np.isfinite(joints).all() or np.any(joints < self.joints[:, 0] + margin)
                or np.any(joints > self.joints[:, 1] - margin)):
            raise RuntimeError("Joint limit")
        if self.coupled is not None and not self.coupled[0] + margin <= joints[1] - joints[2] <= self.coupled[1] - margin:
            raise RuntimeError("Combined joint 2 / joint 3 limit")

    def inverse(self, pose):
        return inverse_kinematics(pose, self.link, self.joint_map, self.elbow)

    def check_pose(self, pose):
        pose = np.asarray(pose, dtype=float)
        if (pose.shape != (4,) or not np.isfinite(pose).all()
                or np.any(pose[:3] < self.workspace[:, 0]) or np.any(pose[:3] > self.workspace[:, 1])):
            raise RuntimeError("TCP outside the commissioned workspace")
        if self.minimum_tcp_z is not None and pose[2] < self.minimum_tcp_z:
            raise RuntimeError("TCP position does not clear the measured table and assembly")
        if self.reach is not None and math.hypot(*pose[:2]) > self.reach:
            raise RuntimeError("TCP outside the manufacturer reach")
        self.check_joints(self.inverse(pose), self.kinematic_tolerance)

    def check_segment(self, start, end, monitor=None):
        distance = np.linalg.norm(end[:3] - start[:3])
        if distance > self.max_segment or abs(end[3] - start[3]) > 0.25:
            raise RuntimeError("Cartesian segment exceeds the station limit or changes yaw")
        points = np.linspace(start, end, max(2, math.ceil(distance) + 1))
        for point in points:
            self.check_pose(point)
        if monitor is not None and self.model_guard:
            self.model_guard.check(points, [self.inverse(p) for p in points], monitor, self.timeout)
