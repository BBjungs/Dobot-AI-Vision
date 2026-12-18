"""Sampled geometry diagnostics only. No transport or station authorization."""
import math

import numpy as np

from .station import inverse_kinematics

MAPPING = np.array([[1, 0], [-1, 90], [-1, 0], [1, 0]])


def linkage(joints, lengths=(135., 147.)):
    """Cartesian endpoints in the nominal J2-origin frame, with Z up."""
    yaw, a, b, _ = np.radians(joints)
    direction = np.array([math.cos(yaw), math.sin(yaw), 0.])
    z = np.array([0., 0., 1.])
    elbow = lengths[0]*(math.sin(a)*direction + math.cos(a)*z)
    wrist = elbow + lengths[1]*(math.cos(b)*direction - math.sin(b)*z)
    return elbow, wrist, direction


def pose_errors(pose, joints, bias, lengths):
    """No fitting. Compare the nominal diagram convention even at a single pose."""
    _, wrist, direction = linkage(joints, lengths)
    tcp = wrist + bias[0]*direction + [0., 0., bias[2]]
    delta = tcp - pose[:3]
    try:
        ik = inverse_kinematics(pose, [*lengths, bias[2], bias[0]], MAPPING, -1)
        joint_error = float(np.max(np.abs(ik-joints)))
    except RuntimeError:
        joint_error = None
    return dict(joints_deg=list(joints), tcp=list(pose), fk_mm=float(np.linalg.norm(delta)),
                fk_r_deg=abs(math.remainder(pose[3]-joints[0]-joints[3], 360)),
                ik_deg=joint_error, coupling_deg=float(joints[1]-joints[2]))


def segment_distance(a, b, c, d):
    """Closest distance on two finite segments including endpoints and parallel cases."""
    a, b, c, d = (np.asarray(v, dtype=float) for v in (a,b,c,d))
    u, v = b-a, d-c

    def point_gap(point, start, step):
        length2 = step @ step
        t = np.clip((point-start) @ step / length2, 0, 1) if length2 else 0.
        return np.linalg.norm(point-start-t*step)

    best = min(point_gap(a,c,v), point_gap(b,c,v), point_gap(c,a,u), point_gap(d,a,u))
    (s,t), _, rank, _ = np.linalg.lstsq(np.column_stack((u,-v)), c-a, rcond=None)
    if rank == 2 and 0 <= s <= 1 and 0 <= t <= 1:
        best = min(best, np.linalg.norm(a+s*u-c-t*v))
    return float(best)


def capsule_gaps(elbow, wrist, table_z, drop, radii=(34., 15., 13., 10.)):
    """Assumed capsule radii for base post, upper link, forearm and tool.
    Shared-joint neighbours and post attachment to the table are excluded.
    Tool ends at Ztcp - drop including its rounded end.
    """
    base, upper, fore, tool = radii
    if not np.isfinite([*elbow, *wrist, table_z, drop, *radii]).all() or min(radii) <= 0 or drop < tool:
        raise ValueError("Invalid capsule dimensions")
    origin = np.zeros(3)
    foot = np.array([0., 0., table_z])
    tip = np.asarray(wrist) - [0., 0., drop-tool]
    return dict(self_mm=segment_distance(foot,origin,elbow,wrist)-base-fore,
                tool_mm=min(segment_distance(foot,origin,wrist,tip)-base-tool,
                            segment_distance(origin,elbow,wrist,tip)-upper-tool),
                link_table_mm=min(min(0.,elbow[2])-upper,min(elbow[2],wrist[2])-fore)-table_z,
                tool_table_mm=wrist[2]-drop-table_z)


def inspect_path(points, *, workspace, joint_limits, coupled=None, table_z=-138., drop=76., max_step=2.):
    """Check each supplied Cartesian sample and step. Unknown coupling stays unknown."""
    xyz = np.asarray(points, dtype=float)
    bounds, limits = np.asarray(workspace, float), np.asarray(joint_limits, float)
    if (xyz.ndim != 2 or xyz.shape[1] != 3 or len(xyz) < 2 or not np.isfinite(xyz).all()
            or bounds.shape != (3,2) or limits.shape != (4,2)
            or any(not np.isfinite(m).all() or np.any(m[:,0] >= m[:,1]) for m in (bounds,limits))
            or not np.isfinite(max_step) or max_step <= 0):
        raise ValueError("Invalid simulation path or limits")
    if coupled is not None and (np.shape(coupled) != (2,) or not np.isfinite(coupled).all()
                                or coupled[0] >= coupled[1]):
        raise ValueError("Invalid simulation coupling")
    hits, minima = {}, {}
    for i,p in enumerate(xyz):
        if i and math.dist(p, xyz[i-1]) > max_step + 1e-9:
            hits.setdefault("step", i)
        if np.any(p < bounds[:,0]) or np.any(p > bounds[:,1]):
            hits.setdefault("workspace", i)
        try:
            q = inverse_kinematics((*p,0.), (135,147,0,0), MAPPING,-1)
        except RuntimeError:
            hits.setdefault("ik", i)
            continue
        if np.any(q < limits[:,0]) or np.any(q > limits[:,1]):
            hits.setdefault("joint_limit", i)
        if coupled is not None and not coupled[0] <= q[1]-q[2] <= coupled[1]:
            hits.setdefault("coupling", i)
        elbow, wrist, _ = linkage(q)
        for k,gap in capsule_gaps(elbow,wrist,table_z,drop).items():
            minima[k] = min(minima.get(k, math.inf), float(gap))
            if gap <= 0:
                hits.setdefault(k,i)
    return dict(source="SIMULATION", geometry="assumed_capsules", samples=len(xyz),
                coupling_checked=coupled is not None, first_violation=hits, min_gap_mm=minima,
                mesh_collision="NOT TESTED", continuous_collision="NOT TESTED")
