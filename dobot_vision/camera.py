"""ROS subscriptions for Orbbec color, registered depth, and color CameraInfo."""
from collections import deque
from dataclasses import dataclass
import time

from cv_bridge import CvBridge
from message_filters import ApproximateTimeSynchronizer, Subscriber
import numpy as np
from rclpy.node import Node
from rclpy.qos import qos_profile_sensor_data
from sensor_msgs.msg import CameraInfo, Image

from .camera_controls import CameraControls
from .vision import image_brightness

@dataclass(frozen=True)
class Frame:
    bgr: np.ndarray
    received: float
    captured: float
    stamp: int
    depth_mm: np.ndarray | None = None
    k: np.ndarray | None = None
    d: np.ndarray | None = None
    model: str = ""
    optical_frame: str = ""
    rgb_depth_skew_ms: float | None = None


def timestamp(message):
    value = message.header.stamp
    return value.sec * 1_000_000_000 + value.nanosec


class Camera(Node):
    ros_subscription = True

    def __init__(self, settings):
        super().__init__("dobot_vision")
        self.settings = settings
        self.bridge = CvBridge()
        self.rgb = self.rgbd = None
        self.latest_info = None
        self.metrics = {}
        self.brightness = {}
        self.last_brightness = 0.0
        self.color_stamps = deque(maxlen=61)
        self.depth_stamps = deque(maxlen=61)
        self.pair_stamps = deque(maxlen=61)
        self.error = "Waiting for RGB-D and CameraInfo"
        self.color = Subscriber(self, Image, settings["color"], qos_profile=qos_profile_sensor_data)
        self.depth = Subscriber(self, Image, settings["depth"], qos_profile=qos_profile_sensor_data)
        self.info = Subscriber(self, CameraInfo, settings["info"], qos_profile=qos_profile_sensor_data)
        self.color.registerCallback(self.preview)
        self.depth.registerCallback(self.note_depth)
        self.info.registerCallback(self.note_info)
        self.sync = ApproximateTimeSynchronizer([self.color, self.depth, self.info], 8,
                                                settings["sync_slop_s"])
        self.sync.registerCallback(self.synchronized)
        self.controls = CameraControls(self, settings["color"])

    def timing(self, message):
        received = time.monotonic()
        stamp = timestamp(message)
        age = (self.get_clock().now().nanoseconds - stamp) / 1e9
        if not -0.015 <= age <= self.settings["max_age_s"] or stamp <= 0:
            raise ValueError("Camera timestamps are stale or outside the host clock")
        return received, received - age, stamp

    def preview(self, color):
        try:
            received, captured, stamp = self.timing(color)
            bgr = self.bridge.imgmsg_to_cv2(color, "bgr8")
            self.rgb = Frame(bgr, received, captured, stamp, optical_frame=color.header.frame_id)
            self.color_stamps.append(stamp)
            if received - self.last_brightness > .3:
                sample = bgr[::2, ::2]
                self.brightness = {**image_brightness(sample), "encoding": color.encoding,
                                   "processing_encoding": "bgr8",
                                   "rgb_means": sample[:, :, ::-1].mean(axis=(0, 1)).round(2).tolist(),
                                   "sample_stamp_ns": str(stamp)}
                self.last_brightness = received
        except Exception as error:
            self.error = str(error)

    def note_depth(self, depth):
        self.depth_stamps.append(timestamp(depth))

    def note_info(self, message):
        self.latest_info = message

    @staticmethod
    def intrinsic_arrays(info):
        k = np.asarray(info.k).reshape(3, 3)
        distortion = np.asarray(info.d)
        if not np.isfinite(k).all() or not np.isfinite(distortion).all() or min(k[0, 0], k[1, 1]) <= 0:
            raise ValueError("CameraInfo is uncalibrated")
        return k, distortion

    def color_calibration(self, rgb):
        info = self.latest_info
        if (not self.fresh(rgb) or info is None or not rgb.optical_frame or info.header.frame_id != rgb.optical_frame
                or (info.height, info.width) != rgb.bgr.shape[:2]):
            return {}
        try:
            self.timing(info)
            k, distortion = self.intrinsic_arrays(info)
        except ValueError:
            return {}
        return {"intrinsics": k.tolist(), "distortion": distortion.tolist(), "distortion_model": info.distortion_model}

    def synchronized(self, color, depth, info):
        try:
            received, _, stamp = self.timing(color)
            captured = min(self.timing(message)[1] for message in (color, depth, info))
            frame = color.header.frame_id
            if not frame or frame != depth.header.frame_id or frame != info.header.frame_id:
                raise ValueError("Depth is not registered to the color optical frame")
            if (color.width, color.height) != (depth.width, depth.height) or (
                    color.width, color.height) != (info.width, info.height):
                raise ValueError("Registered RGB-D and CameraInfo dimensions differ")
            k, distortion = self.intrinsic_arrays(info)
            if depth.encoding not in ("16UC1", "32FC1"):
                raise ValueError(f"Unsupported depth encoding {depth.encoding}")
            metric = self.bridge.imgmsg_to_cv2(depth, "passthrough").astype(np.float32)
            if depth.encoding == "32FC1":
                metric *= 1000
            bgr = self.rgb.bgr if self.rgb is not None and self.rgb.stamp == stamp else (
                self.bridge.imgmsg_to_cv2(color, "bgr8"))
            skew_ms = abs(stamp - timestamp(depth)) / 1e6
            self.rgbd = Frame(bgr, received, captured, stamp, metric, k, distortion,
                              info.distortion_model, frame, skew_ms)
            self.pair_stamps.append(stamp)
            valid = np.isfinite(metric) & (metric > 0)
            self.metrics = {"resolution": [color.width, color.height], "optical_frame": frame,
                            "depth_encoding": depth.encoding,
                            "depth_mm_per_unit": 1000 if depth.encoding == "32FC1" else 1,
                            "invalid_depth_ratio": 1 - np.count_nonzero(valid) / metric.size,
                            "rgb_depth_delta_ms": skew_ms, "registered_depth_frame": depth.header.frame_id,
                            "info_delta_ms": abs(stamp - timestamp(info)) / 1e6,
                            "color_fps": self.rate(self.color_stamps),
                            "depth_fps": self.rate(self.depth_stamps),
                            "rgbd_fps": self.rate(self.pair_stamps),
                            "frame_stamp_ns": str(stamp),
                            "intrinsics": k.tolist(), "distortion": distortion.tolist(),
                            "distortion_model": info.distortion_model}
            self.error = ""
        except Exception as error:
            self.rgbd = None
            self.error = str(error)

    def fresh(self, frame):
        return frame is not None and time.monotonic() - frame.captured <= self.settings["max_age_s"]

    @staticmethod
    def rate(stamps):
        if len(stamps) < 2 or stamps[-1] <= stamps[0]:
            return None
        return round(1e9 * (len(stamps) - 1) / (stamps[-1] - stamps[0]), 2)
