"""Fixed mathematical exercise. No device, runtime configuration or command interface."""
import math

import numpy as np

from .offline_geometry import inspect_path
from .station import inverse_kinematics
from .vision import PID, fit_image_jacobian


def exercise():
    # Virtual cell, mm. Point tool and horizontal keep-out plane only.
    nodes = np.array([[190, 0, 90], [190, 0, 65], [190, 0, 90],
                      [190, 15, 90], [190, 15, 65], [190, 15, 90], [190, 0, 90]], float)
    path = [nodes[0]]
    for a, b in zip(nodes, nodes[1:]):
        path.extend(np.linspace(a, b, 1 + math.ceil(math.dist(a, b) / 2))[1:])
    points = np.array(path)
    if np.any(points < [170, -20, 50]) or np.any(points > [210, 20, 110]):
        raise ValueError("Outside virtual cell")
    mapping = np.array([[1, 0], [-1, 90], [-1, 0], [1, 0]])
    joints = np.array([inverse_kinematics((*p, 0), (135, 147, 0, 0), mapping, -1) for p in path])
    if np.any(joints < [-90, 0, -15, -90]) or np.any(joints > [90, 85, 85, 90]):
        raise ValueError("Outside virtual joint limits")
    yaw, a, b, wrist = np.radians(joints.T)
    radius = 135*np.sin(a) + 147*np.cos(b)
    xyz = np.column_stack([radius*np.cos(yaw), radius*np.sin(yaw), 135*np.cos(a)-147*np.sin(b)])
    error = np.max(np.linalg.norm(xyz-points, axis=1))
    step = np.max(np.linalg.norm(np.diff(points, axis=0), axis=1))
    gap = np.min(points[:, 2]) - 40
    if not (gap > 0 and error < 1e-6 and step <= 2 and np.max(abs(yaw+wrist)) < 1e-6):
        raise ValueError("Virtual path check failed")

    axes = [[2,0,0],[-2,0,0],[0,2,0],[0,-2,0]] * 2
    matrix, residual = fit_image_jacobian([
        dict(delta_tcp_mm=v, delta_pixel=[-3*v[0], 2*v[1]]) for v in axes])
    pid = PID([[.5,.01,.001]]*2, 1)
    pixel = np.array([18., -12.])
    for i in range(10):
        correction = -np.linalg.solve(matrix, pid.step(pixel/32, i*.1)*32)
        pixel += matrix @ (correction / max(1, np.linalg.norm(correction)/2))
    if not np.linalg.norm(pixel) < 1:
        raise ValueError("Virtual centering failed")
    collision = inspect_path(points, workspace=[[170,210],[-20,20],[50,110]],
                             joint_limits=[[-90,90],[0,85],[-10,90],[-90,90]])
    return dict(capsules=collision, source="SIMULATION", sequence="home → pick → lift → transfer → place → lift → home",
                xyz_mm=nodes.tolist(), samples=len(path), max_step_mm=float(step), fk_error_mm=float(error),
                point_plane_gap_mm=float(gap), mesh_collision="NOT TESTED", jacobian=matrix.tolist(),
                residual_px=residual, final_error_px=float(np.linalg.norm(pixel)))


if __name__ == '__main__':
    import json
    print(json.dumps(exercise(), ensure_ascii=False))
