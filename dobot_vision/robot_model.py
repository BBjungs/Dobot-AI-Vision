"""Inspect the local Magician file in a private RoboDK simulation process."""
from concurrent.futures import Future, TimeoutError as FutureTimeout
from functools import lru_cache
import hashlib
from itertools import product
from threading import Lock, Thread
import time
from pathlib import Path

import numpy as np


MODEL_NAME = "Dobot-Magician.robot"
ROOT = Path(__file__).resolve().parents[1]


def matrix(pose):
    return [[float(pose[i, j]) for j in range(4)] for i in range(4)]


def inspect_model(robot, samples):
    low, high, _ = robot.JointLimits()
    limits = np.column_stack((low.list(), high.list()))
    if limits.shape != (4, 2) or not np.isfinite(limits).all() or np.any(limits[:, 0] >= limits[:, 1]):
        raise ValueError("Expected four finite, ordered Magician joint ranges")
    tool = robot.PoseTool()
    rows = {"model_name": robot.Name(), "joint_limits_deg": limits.tolist(),
            "base_pose_in_station": matrix(robot.PoseAbs()), "active_reference": matrix(robot.PoseFrame()),
            "tool_frame": matrix(tool), "home_joints_deg": robot.JointsHome().list(),
            "home_link_frames": [matrix(p) for p in robot.JointPoses(robot.JointsHome())]}
    errors = []
    for pose, joints in samples:
        if np.any(joints < limits[:, 0]) or np.any(joints > limits[:, 1]):
            break
        flange = robot.SolveFK(list(joints))
        tcp = np.asarray(matrix(flange * tool))
        recovered = robot.SolveIK(flange, list(joints)).list()
        if len(recovered) != 4 or not np.allclose(recovered, joints, rtol=0, atol=1):
            break
        yaw = np.degrees(np.arctan2(tcp[1, 0], tcp[0, 0]))
        errors.append((np.linalg.norm(tcp[:3, 3] - pose[:3]), abs((yaw - pose[3] + 180) % 360 - 180)))
    matches = len(errors) == len(samples) >= 3 and np.isfinite(errors).all() and np.max(errors) <= 1
    return rows, bool(matches)


def collision_pairs(simulator, robot, link_count):
    from robodk.robolink import FEATURE_OBJECT_MESH

    mesh_bounds = {}
    for index in range(link_count):
        link = robot.ObjectLink(index)
        if link.Valid():
            try:
                points, _ = link.GetPoints(FEATURE_OBJECT_MESH, 0)
                xyz = np.array(points, dtype=float)[:, :3]
                if len(xyz) >= 3 and xyz.shape[1] == 3 and np.isfinite(xyz).all():
                    mesh_bounds[index] = [xyz.min(0).tolist(), xyz.max(0).tolist()]
            except (IndexError, ValueError, RuntimeError):
                continue
    links = list(mesh_bounds)
    pairs = [(i, j) for i in links for j in links if j > i + 1]
    simulator.setCollisionActive(1)
    enabled = [pair for pair in pairs if simulator.setCollisionActivePair(1, robot, robot, *pair)]
    checked = len(links) == link_count and bool(pairs) and len(enabled) == len(pairs)
    return mesh_bounds, enabled, checked


def simulated_workspace(simulator, robot, rows, constraints, matched, probe):
    """A discrete native-model preview. Only matched models use station constraints."""
    limits = np.array(rows["joint_limits_deg"], dtype=float)
    supplied_limits, coupled, floor_z, reach = constraints
    if matched and supplied_limits:
        bounds = np.asarray(supplied_limits)
        limits[:, 0] = np.maximum(limits[:, 0], bounds[:, 0])
        limits[:, 1] = np.minimum(limits[:, 1], bounds[:, 1])
    mesh_bounds, enabled, checked = collision_pairs(simulator, robot, len(rows["home_link_frames"]))
    points = []
    tool = robot.PoseTool()
    if np.all(limits[:, 0] < limits[:, 1]):
        bands = [np.linspace(lo, hi, 3 if i == 3 else 5) for i, (lo, hi) in enumerate(limits)]
        for joints in product(*bands):
            if matched and coupled and not coupled[0] <= joints[1] - joints[2] <= coupled[1]:
                continue
            q = list(joints)
            flange = robot.SolveFK(q)
            inverse = robot.SolveIK(flange, q).list()
            if len(inverse) != 4 or not np.allclose(q, inverse, atol=.1, rtol=0):
                continue
            robot.setJoints(q)
            if simulator.Collisions():
                continue
            x, y, z = (flange * tool).Pos()
            if not np.isfinite([x, y, z]).all():
                continue
            if matched and ((floor_z is not None and z < floor_z) or np.hypot(x, y) > reach):
                continue
            points.append([x, y, z])
    bounds = None
    if points:
        cloud = np.array(points)
        coords = np.column_stack((cloud, np.hypot(cloud[:, 0], cloud[:, 1])))
        bounds = dict(zip(("x", "y", "z", "radial"), np.column_stack((coords.min(0), coords.max(0))).tolist()))
    paths_ok = False
    if matched and checked and probe:
        from robodk.robomath import transl
        q, distance = probe
        centre = robot.SolveFK(list(q)) * tool
        frame_inverse = robot.PoseFrame().invH()
        paths_ok = True
        for dx, dy in ((distance, 0), (-distance, 0), (0, distance), (0, -distance)):
            target = transl(dx, dy, 0) * centre
            if robot.MoveL_Test(list(q), frame_inverse * target, 1) != 0:
                paths_ok = False
                break
            if robot.MoveL_Test(robot.Joints().list(), frame_inverse * centre, 1) != 0:
                paths_ok = False
                break
    return {"points_mm": points, "sampled_bounds_mm": bounds, "checked_link_pairs": enabled,
            "first_mesh_bounds_by_link_mm": mesh_bounds, "collision_pairs_enabled": checked, "probe_paths_checked": paths_ok}


def open_simulation(path):
    from robodk.robolink import ITEM_TYPE_ROBOT, RUNMODE_SIMULATE, Robolink

    simulator = Robolink(args=["-NEWINSTANCE", "-NOUI", "-SKIPINI", "-EXIT_LAST_COM"])
    try:
        simulator.setRunMode(RUNMODE_SIMULATE)
        robot = simulator.AddFile(str(path))
        if not robot.Valid() or robot.Type() != ITEM_TYPE_ROBOT:
            raise ValueError("File did not load as a robot")
        return simulator, robot
    except Exception:
        simulator.CloseRoboDK()
        raise


class ModelPathCheck:
    """Preflight a model-backed MOVL while the owner continues polling its stop gates."""

    def __init__(self, digest):
        self.digest = digest
        self.simulator = None
        self.pending = None

    def simulate(self, poses, joints):
        path = next((p for p in (ROOT / "config" / MODEL_NAME, ROOT / MODEL_NAME) if p.is_file()), None)
        if path is None:
            raise RuntimeError("Approved robot model file is missing")
        stamp = (path, path.stat().st_mtime_ns, path.stat().st_size)
        if self.simulator is None or self.stamp != stamp:
            if hashlib.sha256(path.read_bytes()).hexdigest() != self.digest:
                raise RuntimeError("Robot model differs from the approved profile")
            if self.simulator is not None:
                self.simulator.CloseRoboDK()
                self.simulator = None
            sim, robot = open_simulation(path)
            try:
                if not collision_pairs(sim, robot, len(robot.JointPoses()))[2]:
                    raise RuntimeError("Could not verify model collision pairs")
            except Exception:
                sim.CloseRoboDK()
                raise
            self.simulator, self.robot, self.stamp = sim, robot, stamp
        robot = self.robot
        tool = robot.PoseTool()
        low, high, _ = robot.JointLimits()
        low, high = np.array(low.list()), np.array(high.list())
        for pose, q in zip(poses, joints):
            if np.any(q < low) or np.any(q > high):
                raise RuntimeError("Path exceeds robot model joint range")
            robot.setJoints(q.tolist())
            tcp = robot.SolveFK(q.tolist()) * tool
            yaw = np.degrees(np.arctan2(tcp[1, 0], tcp[0, 0]))
            if (not np.isfinite([*tcp.Pos(), yaw]).all() or np.linalg.norm(np.asarray(tcp.Pos()) - pose[:3]) > 1 or abs((yaw - pose[3] + 180) % 360 - 180) > 1
                    or self.simulator.Collisions()):
                raise RuntimeError("Path disagrees with model FK or intersects robot geometry")
        if robot.MoveL_Test(joints[0].tolist(), robot.PoseFrame().invH() * tcp, 1) != 0:
            raise RuntimeError("Model MOVL path is unreachable or in collision")

    def check(self, poses, joints, monitor, timeout, *, feedback=False):
        if self.pending is not None and not self.pending.done():
            raise RuntimeError("Previous model preflight is still pending")
        pending = self.pending = Future()

        def run():
            try:
                if feedback:
                    if self.simulator is None or not inspect_model(self.robot, list(zip(poses, joints)))[1]:
                        raise RuntimeError("Measured calibration poses disagree with the accepted RoboDK model")
                else:
                    self.simulate(poses, joints)
            except Exception as error:
                pending.set_exception(RuntimeError(f"Model path verification failed: {error}"))
            else:
                pending.set_result(None)

        deadline = time.monotonic() + timeout
        Thread(target=run, daemon=True).start()
        while True:
            monitor()
            try:
                return pending.result(timeout=.025)
            except FutureTimeout:
                if time.monotonic() >= deadline:
                    raise RuntimeError("Robot model preflight timed out")


@lru_cache(maxsize=2)
def _inspect(path, digest, samples, constraints, probe):
    simulator = None
    try:
        simulator, robot = open_simulation(path)
        rows, matches = inspect_model(robot, samples)
        workspace = simulated_workspace(simulator, robot, rows, constraints, matches, probe)
        if workspace["first_mesh_bounds_by_link_mm"]:
            rows["first_mesh_bounds_by_link_mm"] = workspace["first_mesh_bounds_by_link_mm"]
        return {"workspace": workspace, "status": "EXTRACTED", "sha256": digest, "parameters": rows, "feedback_matches": matches}
    except ImportError:
        return {"status": "ROBODK_UNAVAILABLE", "sha256": digest, "parameters": {}}
    except Exception as error:
        return {"status": "EXTRACTION_FAILED", "error": str(error), "sha256": digest, "parameters": {}}
    finally:
        if simulator is not None:
            simulator.CloseRoboDK()


_model_lock = Lock()
_model_job = {}


def model_reference(samples=(), root=ROOT, limits=None, coupled=None, floor_z=None, reach=320, probe=None):
    for path in (root / "config" / MODEL_NAME, root / MODEL_NAME):
        if not path.is_file():
            continue
        observations = tuple((tuple(pose), tuple(joints)) for pose, joints in samples)
        constraints = (tuple(tuple(axis) for axis in limits or ()), tuple(coupled or ()), floor_z, reach)
        stat = path.stat()
        key = (path, stat.st_mtime_ns, stat.st_size, observations, constraints, probe)

        def run():
            try:
                digest = hashlib.sha256(path.read_bytes()).hexdigest()
                result = _inspect(path, digest, observations, constraints, probe)
            except Exception as error:
                result = {"status": "EXTRACTION_FAILED", "error": str(error), "parameters": {}}
            with _model_lock:
                _model_job.update(key=key, result=result, running=False)

        with _model_lock:
            if _model_job.get("key") == key:
                return _model_job["result"]
            if not _model_job.get("running"):
                _model_job["running"] = True
                Thread(target=run, daemon=True).start()
        return {"status": "READING", "parameters": {}}
    return {"status": "FILE_MISSING", "source_file": MODEL_NAME, "parameters": {}}
