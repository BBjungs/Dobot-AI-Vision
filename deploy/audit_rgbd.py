"""Collect real ROS RGB-D pairs and compare the unannotated color feed with the UI."""
import argparse
import json
import time
from pathlib import Path

import cv2
from cv_bridge import CvBridge
from message_filters import ApproximateTimeSynchronizer, Subscriber
import numpy as np
import rclpy
from rclpy.qos import qos_profile_sensor_data
from sensor_msgs.msg import CameraInfo, Image

from dobot_vision.camera import timestamp
from dobot_vision.vision import image_brightness


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--pairs", type=int, default=300)
    args = parser.parse_args()
    rclpy.init()
    node = rclpy.create_node("rgbd_hardware_audit")
    bridge = CvBridge()
    topics = ("/camera/color/image_raw", "/camera/depth/image_raw", "/camera/color/camera_info")
    subscribers = [Subscriber(node, kind, topic, qos_profile=qos_profile_sensor_data)
                   for kind, topic in zip((Image, Image, CameraInfo), topics)]
    counts = [0, 0, 0]
    timestamps = [[], [], []]
    publishers = set()

    def received(index, msg):
        counts[index] += 1
        timestamps[index].append(timestamp(msg))

    for i, sub in enumerate(subscribers):
        sub.registerCallback(lambda msg, index=i: received(index, msg))
    pairs = []
    consistency = set()
    rejected = 0
    image = None
    started = time.monotonic()
    sync = ApproximateTimeSynchronizer(subscribers, 8, .045)

    def synchronized(color, depth, info):
        nonlocal rejected, image
        width, height = color.width, color.height
        frame = color.header.frame_id
        if (len(pairs) >= args.pairs or depth.encoding not in ("16UC1", "32FC1") or
                not frame or any(m.header.frame_id != frame or (m.width, m.height) != (width, height)
                                 for m in (depth, info)) or
                not np.isfinite(info.k).all() or min(info.k[0], info.k[4]) <= 0):
            rejected += 1
            return
        raw = bridge.imgmsg_to_cv2(depth, "passthrough")
        invalid = 1 - np.count_nonzero(np.isfinite(raw) & (raw > 0)) / raw.size
        if not pairs or (len(pairs) + 1) % 25 == 0:
            image = bridge.imgmsg_to_cv2(color, "bgr8")
            brightness = {**image_brightness(image), "rgb_means": image[:, :, ::-1].mean(axis=(0, 1)).tolist()}
        else:
            brightness = None
        consistency.add((width, height, frame, color.encoding, depth.encoding, tuple(info.k),
                         tuple(info.d), info.distortion_model))
        pairs.append({"stamp_ns": timestamp(color), "delta_ms": abs(timestamp(color) - timestamp(depth)) / 1e6,
                      "info_delta_ms": abs(timestamp(color) - timestamp(info)) / 1e6,
                      "invalid_depth": invalid, "brightness": brightness})

    sync.registerCallback(synchronized)
    try:
        while len(pairs) < args.pairs and time.monotonic() - started < 95:
            rclpy.spin_once(node, timeout_sec=.25)
            if len(pairs) % 40 == 0:
                for topic in topics:
                    publishers.update((topic, p.node_namespace, p.node_name)
                                      for p in node.get_publishers_info_by_topic(topic))
        elapsed = time.monotonic() - started
        args.output.mkdir(parents=True, exist_ok=True)
        for topic in topics:
            publishers.update((topic, p.node_namespace, p.node_name)
                              for p in node.get_publishers_info_by_topic(topic))
        audit = {"pairs": len(pairs), "rejected": rejected, "duration_s": elapsed,
                 "received": dict(zip(topics, counts)),
                 "observed_unmatched": dict(zip(topics, (count - len(pairs) for count in counts))),
                 "cadence_gaps_over_50ms": dict(zip(topics, (int(np.count_nonzero(np.diff(stamps) > 50_000_000))
                                                          for stamps in timestamps))),
                 "publishers": sorted(publishers), "camera_profiles": sorted(consistency),
                 "brightness_samples": [p["brightness"] for p in pairs if p["brightness"]]}
        if pairs:
            for key in ("delta_ms", "invalid_depth", "info_delta_ms"):
                audit[key] = dict(zip(("median", "p95", "max"),
                                      np.percentile([p[key] for p in pairs], [50, 95, 100]).tolist()))
            audit["paired_fps"] = (len(pairs) - 1) * 1e9 / (pairs[-1]["stamp_ns"] - pairs[0]["stamp_ns"]) if len(pairs) > 1 else None
        if image is not None:
            cv2.imwrite(str(args.output / "rgb-ros.jpg"), image)
        (args.output / "rgbd-pairs.json").write_text(json.dumps(pairs, indent=2) + "\n")
        (args.output / "rgbd-summary.json").write_text(json.dumps(audit, indent=2) + "\n")
        print(json.dumps({key: value for key, value in audit.items() if key != "brightness_samples"}, indent=2))
        return int(len(pairs) < args.pairs)
    finally:
        node.destroy_node()
        rclpy.shutdown()


if __name__ == "__main__":
    raise SystemExit(main())
