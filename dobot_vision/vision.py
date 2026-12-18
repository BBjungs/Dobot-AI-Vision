"""Color tracking and metric geometry in the color optical frame."""
from collections import deque
from dataclasses import dataclass
import math

import cv2
import numpy as np


def image_brightness(bgr):
    light = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    mean, p95 = float(np.mean(light)), float(np.percentile(light, 95))
    dark = float(np.mean(light <= 12))
    bright = float(np.mean(light >= 245))
    return {"mean": round(mean, 2), "p95": round(p95, 2),
            "luma_histogram": np.bincount(light.ravel(), minlength=256).tolist(),
            "underexposed_ratio": dark, "overexposed_ratio": bright,
            "warning": ("RGB image is underexposed" if dark >= .75 else
                        "RGB image is overexposed" if bright >= .75 else "")}


def teach_lab(bgr, x, y):
    """Sample a small patch around the selected object pixel, in OpenCV LAB units."""
    rows, columns = bgr.shape[:2]
    px, py = min(int(x * columns), columns - 1), min(int(y * rows), rows - 1)
    patch = bgr[max(0, py - 6):py + 7, max(0, px - 6):px + 7]
    if image_brightness(patch)["warning"]:
        raise ValueError("The selected patch needs usable lighting before teaching")
    lab = cv2.cvtColor(patch, cv2.COLOR_BGR2LAB).reshape(-1, 3).astype(float)
    center = np.median(lab, axis=0)
    distance = np.linalg.norm(lab[:, 1:] - center[1:], axis=1)
    selected = lab[distance <= max(8, np.percentile(distance, 70))]
    if len(selected) < 20:
        raise ValueError("Choose a point well inside the object")
    low, high = np.percentile(selected, (5, 95), axis=0)
    margin = np.array([18, 10, 10])
    return [np.clip(low - margin, 0, 255).astype(int).tolist(),
            np.clip(high + margin, 0, 255).astype(int).tolist()]


@dataclass(frozen=True)
class Target:
    x: float
    y: float
    contour: np.ndarray


@dataclass(frozen=True)
class DepthSample:
    roi: tuple[int, int, int, int]
    valid_fraction: float
    surface_span_mm: float | None
    depth_mm: float | None


class Tracker:
    def __init__(self, settings):
        self.settings = settings
        self.previous = None
        self.kernel = np.ones((3, 3), np.uint8)

    def detect(self, bgr):
        bounds = self.settings["lab"]
        if bounds is None:
            return None
        lab = cv2.cvtColor(cv2.GaussianBlur(bgr, (5, 5), 0), cv2.COLOR_BGR2LAB)
        mask = cv2.inRange(lab, tuple(bounds[0]), tuple(bounds[1]))
        mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, self.kernel)
        contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        candidates = []
        for contour in contours:
            moments = cv2.moments(contour)
            area = moments["m00"]
            if self.settings["area_px"][0] <= area <= self.settings["area_px"][1]:
                candidates.append(Target(moments["m10"] / area, moments["m01"] / area, contour))
        previous = self.previous
        if previous is not None:
            def distance(target):
                return math.hypot(target.x - previous.x, target.y - previous.y)
            candidates = [target for target in candidates if distance(target) <= self.settings["association_px"]]
            self.previous = min(candidates, key=distance, default=None)
        else:
            self.previous = min(candidates, key=lambda target: target.x, default=None)
        return self.previous


class PID:
    def __init__(self, gains, limit):
        self.kp, self.ki, self.kd = np.asarray(gains, dtype=float).T
        self.limit = limit
        self.reset()

    def reset(self):
        self.previous = None
        self.integral = np.zeros(2)

    def step(self, error, stamp):
        derivative = np.zeros(2)
        if self.previous is not None:
            last, last_stamp = self.previous
            dt = stamp - last_stamp
            if 0 < dt <= 1:
                self.integral = np.clip(self.integral + error * dt, -1, 1)
                derivative = (error - last) / dt
            else:
                self.integral.fill(0)
        self.previous = (error, stamp)
        return np.clip(self.kp * error + self.ki * self.integral + self.kd * derivative,
                       -self.limit, self.limit)


def tracking_step(pid, target, shape, stamp, deadband, axes=(1, 1)):
    half_image = np.asarray([shape[1], shape[0]]) / 2
    error = (np.asarray([target.x, target.y]) - half_image) * axes
    if np.all(np.abs(error) <= deadband):
        pid.reset()
        return error, np.zeros(2), True
    return error, pid.step(error / half_image, stamp), False


def cartesian_correction(output, axes, step):
    delta = axes @ output
    length = np.linalg.norm(delta)
    if length < 1.0:
        return np.zeros(3)
    return delta * min(1, step / length)


def fit_image_jacobian(samples):
    """Fit pixel X/Y per measured base X/Y millimeter and validate a second pass."""
    if len(samples) != 8:
        raise ValueError("Two sets of four signed probe measurements are required")
    travel = np.array([s["delta_tcp_mm"] for s in samples], dtype=float)
    pixels = np.array([s["delta_pixel"] for s in samples], dtype=float)
    if travel.shape != (8, 3) or pixels.shape != (8, 2):
        raise ValueError("Each probe requires XYZ travel and XY pixel displacement")
    if not np.isfinite(travel).all() or not np.isfinite(pixels).all():
        raise ValueError("Probe measurements contain invalid values")
    xy = travel[:, :2]
    lengths = np.linalg.norm(xy, axis=1)
    for index, (axis, sign) in enumerate(((0, 1), (0, -1), (1, 1), (1, -1)) * 2):
        if (sign * xy[index, axis] < 1 or abs(xy[index, 1 - axis]) > .2 * lengths[index]
                or abs(travel[index, 2]) > .2 * lengths[index]):
            raise ValueError("Measured TCP probe did not follow the requested signed axis")
    shifts = np.linalg.norm(pixels, axis=1)
    if np.min(shifts) < 3:
        raise ValueError("At least one measured pixel shift was too small to identify its direction")
    matrix = np.linalg.lstsq(xy[:4], pixels[:4], rcond=None)[0].T
    if np.linalg.matrix_rank(matrix) != 2 or np.linalg.cond(matrix) > 10:
        raise ValueError("Measured pixel axes are poorly conditioned")
    errors = np.linalg.norm(xy @ matrix.T - pixels, axis=1)
    if np.any(errors > np.maximum(2, .20 * shifts)):
        raise ValueError("Signed probe response did not repeat within tolerance")
    return matrix, float(np.max(errors))


class Stability:
    def __init__(self, duration, pixels, depth_span, max_gap):
        self.duration = duration
        self.pixels = pixels
        self.depth_span = depth_span
        self.max_gap = max_gap
        self.samples = deque()

    def reset(self):
        self.samples.clear()

    def update(self, stamp, x, y, depth):
        if self.samples and not 0 < stamp - self.samples[-1][0] <= self.max_gap:
            self.reset()
        self.samples.append((stamp, x, y, depth))
        while len(self.samples) > 1 and stamp - self.samples[1][0] >= self.duration:
            self.samples.popleft()
        _, xs, ys, depths = np.asarray(self.samples).T
        if np.hypot(np.ptp(xs), np.ptp(ys)) > self.pixels or np.ptp(depths) > self.depth_span:
            self.reset()
            self.samples.append((stamp, x, y, depth))
        return len(self.samples) >= 3 and stamp - self.samples[0][0] >= self.duration


def sample_depth(depth_mm, target, settings):
    x, y = round(target.x), round(target.y)
    h, w = depth_mm.shape
    size = settings.get("depth_roi_size_px") or 2 * settings["depth_roi_px"] + 1
    radius = size // 2
    x0, y0 = max(0, x - radius), max(0, y - radius)
    x1, y1 = min(x - radius + size, w), min(y - radius + size, h)
    roi = x0, y0, x1 - x0, y1 - y0
    patch = depth_mm[y0:y1, x0:x1]
    if patch.size == 0:
        return DepthSample(roi, 0, None, None)
    mask = np.zeros(patch.shape, np.uint8)
    cv2.drawContours(mask, [target.contour - np.array([x0, y0], np.int32)], 0, 1, cv2.FILLED)
    low, high = settings["depth_range_mm"]
    selected = patch[(mask != 0) & np.isfinite(patch) & (patch >= low) & (patch <= high)]
    fraction = selected.size / max(1, np.count_nonzero(mask))
    if selected.size < 5 or fraction < settings["depth_valid_fraction"]:
        return DepthSample(roi, fraction, None, None)
    p10, p90 = np.percentile(selected, (10, 90))
    span = float(p90 - p10)
    depth = float(np.median(selected)) if span <= settings["depth_surface_span_mm"] else None
    return DepthSample(roi, fraction, span, depth)


def measure_depth(depth_mm, target, settings):
    return sample_depth(depth_mm, target, settings).depth_mm


def deproject(target, depth_mm, k, d, model):
    pixel = np.array([[[target.x, target.y]]])
    if model in ("plumb_bob", "rational_polynomial") or not np.any(d):
        x, y = cv2.undistortPoints(pixel, k, d if len(d) else None)[0, 0]
    elif model == "equidistant" and len(d) == 4:
        x, y = cv2.fisheye.undistortPoints(pixel, k, d)[0, 0]
    else:
        raise ValueError(f"Unsupported camera distortion model {model}")
    return depth_mm * np.array([x, y, 1.0])


def to_robot(camera_xyz, pose, tool_from_camera):
    x, y, z, rotation = pose
    c, s = math.cos(math.radians(rotation)), math.sin(math.radians(rotation))
    base_from_tool = np.array([[c, -s, 0, x], [s, c, 0, y], [0, 0, 1, z], [0, 0, 0, 1]])
    return (base_from_tool @ tool_from_camera @ np.r_[camera_xyz, 1])[:3]
