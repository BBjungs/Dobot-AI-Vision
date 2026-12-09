"""Run with the ROS Jazzy environment sourced and a free local DDS domain."""
import contextlib
from html.parser import HTMLParser
import json
import os
import socket
import ssl
import subprocess
import sys
import time
from urllib.error import HTTPError
import urllib.request

import numpy as np
import pytest
import rclpy
from cv_bridge import CvBridge
from rclpy.qos import qos_profile_sensor_data
from sensor_msgs.msg import CameraInfo, Image
from wsproto import ConnectionType, WSConnection
from wsproto.events import AcceptConnection, Request, TextMessage

from dobot_vision.auth import atomic_write, password_hash
import yaml


def wait_for(predicate, seconds=8):
    until = time.monotonic() + seconds
    while time.monotonic() < until:
        result = predicate()
        if result:
            return result
        time.sleep(.08)
    raise AssertionError("Timed out waiting for integration result")


class DashboardMarkup(HTMLParser):
    def __init__(self):
        super().__init__()
        self.components = {}
        self.routes = {}

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if "id" in attrs:
            self.components[attrs["id"]] = (tag, attrs)
        if tag == "a" and "data-page" in attrs:
            self.routes[attrs["data-page"]] = attrs.get("href")


@pytest.mark.parametrize("direct", [True, False], ids=["lan-direct", "https-accounts"])
def test_ros_camera_to_web_idle_and_start_rejected(tmp_path, monkeypatch, direct):
    monkeypatch.setenv("DOBOT_VISION_WEB_ACCESS", "lan_direct" if direct else "authenticated")
    monkeypatch.setenv("ROS_DOMAIN_ID", "147")
    monkeypatch.setenv("ROS_AUTOMATIC_DISCOVERY_RANGE", "LOCALHOST")
    with socket.socket() as port_socket:
        port_socket.bind(("127.0.0.1", 0))
        port = port_socket.getsockname()[1]
        with socket.socket() as tls_socket:
            tls_socket.bind(("127.0.0.1", 0))
            tls_port = tls_socket.getsockname()[1]
    base = f"http://127.0.0.1:{port}"
    control_url, tls_context = base, None
    if not direct:
        control_url = f"https://127.0.0.1:{tls_port}"
        cert, key = tmp_path / "cert.pem", tmp_path / "key.pem"
        subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
                        "-subj", "/CN=127.0.0.1", "-addext", "subjectAltName=IP:127.0.0.1",
                        "-keyout", str(key), "-out", str(cert)], check=True, capture_output=True)
        tls_context = ssl.create_default_context(cafile=str(cert))
        accounts = tmp_path / "accounts.json"
        salt = bytes(16)
        password = "integration-test-password"
        atomic_write(accounts, json.dumps({"operator": {"role": "operator", "salt": salt.hex(),
                                                         "hash": password_hash(password, salt).hex()}}))
        for name, value in {"TLS_CERT": cert, "TLS_KEY": key, "ACCOUNTS": accounts,
                            "HTTPS_PORT": tls_port, "HTTPS_ORIGINS": control_url, "MONITOR_ONLY": 1}.items():
            monkeypatch.setenv("DOBOT_VISION_" + name, str(value))
    config = yaml.safe_load(open("config/station.yaml"))
    # Exercise startup discovery without opening a physical robot on the release host.
    config["motion"] = {"verified": False, "port": "/dev/serial/by-id/missing-integration-device"}
    config["camera"]["max_age_s"] = 1.0
    config["vision"]["lab"] = [[100, 175, 170], [170, 240, 230]]
    profile = tmp_path / "station.yaml"
    profile.write_text(yaml.safe_dump(config))
    control = tmp_path / "control.sock"
    command = [sys.executable, "-m", "dobot_vision", "serve", "--socket", str(control),
               "--config", str(profile), "--bind", "127.0.0.1", "--port", str(port)]
    def fetch(path):
        with urllib.request.urlopen(base + path, timeout=2) as response:
            return response.read()

    def request(path, body=None, headers=None):
        message = urllib.request.Request(control_url + path, data=None if body is None else json.dumps(body).encode(),
                                         headers={"Content-Type": "application/json", "Origin": control_url,
                                                  **(headers or {})})
        return urllib.request.urlopen(message, context=tls_context, timeout=3)

    process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    rclpy.init()
    publisher = rclpy.create_node("dobot_test_camera")
    names = config["camera"]
    rgb = publisher.create_publisher(Image, names["color"], qos_profile_sensor_data)
    depth = publisher.create_publisher(Image, names["depth"], qos_profile_sensor_data)
    camera_info = publisher.create_publisher(CameraInfo, names["info"], qos_profile_sensor_data)
    try:
        wait_for(control.exists)
        dashboard = fetch("/")
        markup = DashboardMarkup()
        markup.feed(dashboard.decode("utf-8"))
        assert b"<title>Dobot AI Vision Studio</title>" in dashboard
        assert markup.routes == {"control": "#control", "setup": "#setup", "diagnostics": "#diagnostics"}
        for component in ("page-control", "page-setup", "page-diagnostics",
                          *(f"setup-{step}" for step in range(1, 6))):
            assert markup.components[component][0] == "section"
        for component in ("stop", "connect"):
            tag, attributes = markup.components[component]
            assert tag == "button" and "disabled" in attributes
        assert markup.components["phase"][1]["role"] == "status"
        assert "connect-state" in markup.components
        credentials = None if direct else {"username": "operator", "password": password}
        with request("/api/session" if direct else "/api/login", credentials) as response:
            operator = {"Cookie": response.headers["Set-Cookie"].split(";")[0],
                        "X-CSRF-Token": json.load(response)["csrf"]}
        ws_headers = [(b"origin", base.encode())]
        if direct:
            ws_headers.append((b"cookie", operator["Cookie"].encode()))
        with socket.create_connection(("127.0.0.1", port), timeout=3) as ws_socket:
            ws = WSConnection(ConnectionType.CLIENT)
            ws_socket.sendall(ws.send(Request(host=f"127.0.0.1:{port}", target="/ws/status",
                                         extra_headers=ws_headers)))
            upgraded = False
            status = None
            while status is None:
                data = ws_socket.recv(8192)
                assert data
                ws.receive_data(data)
                for event in ws.events():
                    if isinstance(event, AcceptConnection):
                        upgraded = True
                    elif isinstance(event, TextMessage):
                        status = json.loads(event.data)
            assert upgraded and status["phase"] == "IDLE"
            assert not status["arm_connected"] and len(status["source_sha256"]) == 64
            assert status["operating_mode"] == ("commissioning" if direct else None)

        def command(name, origin):
            return urllib.request.Request(base + "/api/command", json.dumps({"command": name}).encode(),
                                          {"Content-Type": "application/json", "Origin": origin})

        with pytest.raises(HTTPError) as denied:
            urllib.request.urlopen(command("red", "http://example.test"), timeout=2)
        assert denied.value.code == 403
        with pytest.raises(HTTPError) as insecure:
            urllib.request.urlopen(command("red", base), timeout=2)
        assert insecure.value.code == (401 if direct else 403)
        for name in ("track", "auto-jacobian", "approve-observation", "save-jacobian"):
            with pytest.raises(HTTPError) as forbidden:
                request("/api/command", {"command": name, "confirmed": True}, operator)
            assert forbidden.value.code == (409 if direct else 403)
        with request("/api/command", {"command": "red"}, operator) as response:
            assert json.load(response)["accepted"] is True
        wait_for(lambda: all(pub.get_subscription_count() > 0 for pub in (rgb, depth, camera_info)))
        bridge = CvBridge()
        bgr = np.zeros((120, 160, 3), np.uint8)
        bgr[45:76, 65:96] = (0, 0, 255)

        def publish(depth_frame, offset=0, present=True):
            stamp = publisher.get_clock().now().to_msg()
            image = np.roll(bgr, offset, axis=1) if present else np.zeros_like(bgr)
            color = bridge.cv2_to_imgmsg(image, "bgr8")
            color.header.stamp, color.header.frame_id = stamp, "optical"
            metric = bridge.cv2_to_imgmsg(np.full((120, 160), 325, np.uint16), "16UC1")
            metric.header.stamp, metric.header.frame_id = stamp, depth_frame
            info = CameraInfo(width=160, height=120, distortion_model="plumb_bob",
                              k=[100., 0., 80., 0., 100., 60., 0., 0., 1.])
            info.header.stamp, info.header.frame_id = stamp, "optical"
            rgb.publish(color)
            depth.publish(metric)
            camera_info.publish(info)
            time.sleep(.1)
            return json.loads(fetch("/api/status"))

        wait_for(lambda: "not registered" in publish("wrong")["camera_error"])
        state = wait_for(lambda: (result if (result := publish("optical"))["rgbd"] else None))
        assert state["phase"] == "IDLE" and state["arm_connected"] is False
        def jpeg_available():
            result = publish("optical")
            if result["target_px"] is None or result["depth_mm"] != 325:
                return False
            try:
                return all(fetch(path).startswith(b"\xff\xd8") for path in ("/frame.jpg", "/depth.jpg"))
            except HTTPError as error:
                if error.code != 404:
                    raise
                return False

        wait_for(jpeg_available)
        stable = wait_for(lambda: (result if (result := publish("optical"))["target_stable"] else None))
        assert stable["target_lock"] == "Locked"
        assert stable["vision_frame_stamp_ns"] is not None
        assert stable["camera_xyz"][2] == stable["depth_sample"]["depth_mm"]
        assert stable["depth_sample"]["roi"][2:] == [10, 10]
        assert stable["depth_sample"]["valid_fraction"] == 1.0
        assert stable["camera_metrics"]["depth_fps"] > 0
        assert stable["camera_metrics"]["depth_mm_per_unit"] == 1
        first_id = stable["target_id"]
        assert first_id is not None
        assert stable["tracking_preview"]["output"] == [0, 0]
        moved = wait_for(lambda: (result if (result := publish("optical", offset=24))["pixel_error"]
                                  and result["pixel_error"][0] > 15 else None))
        assert moved["target_id"] == first_id
        assert moved["tracking_preview"]["output"][0] > 0
        assert moved["tracking_preview"]["cartesian_mm"] is None
        lost = wait_for(lambda: (result if (result := publish("optical", present=False))["target_lock"] == "Lost" else None))
        assert lost["target_id"] is None
        assert lost["target_lost"] is True
        assert lost["tracking_preview"]["output"] is None
        assert lost["camera_xyz"] is None
        wait_for(lambda: publish("optical")["target_id"])
        with request("/commissioning-draft.yaml", headers=operator) as response:
            draft = yaml.safe_load(response)
        assert draft["motion"]["camera_frame"] == "optical"
        assert draft["motion"]["verified"] is False
        assert draft["motion"]["observe_pose_mm_deg"] is None
        assert draft["vision"]["lab_verified"] is False
        observed = draft["observations"]
        assert observed["camera_connected"] and observed["rgbd_synchronized"]
        assert observed["camera_metrics"]["resolution"] == [160, 120]
        assert observed["camera_metrics"]["depth_mm_per_unit"] == 1
        assert observed["camera_metrics"]["intrinsics"][0][0] == 100
        assert observed["current_tcp_mm_deg"] is None
        with request("/api/teach-frame", {}, operator) as response:
            stamp = response.headers["X-Frame-Stamp"]
        teach = {"command": "teach-color", "name": "Red", "stamp": stamp, "x": .5, "y": .5}
        with request("/api/command", teach, operator) as response:
            assert json.load(response)["accepted"] is True
        wait_for(lambda: publish("optical")["lab_source"] == "Taught Red preview")
        with socket.socket(socket.AF_UNIX) as client:
            client.connect(str(control))
            client.sendall(b"start\n")
            with client.makefile() as answer:
                assert json.load(answer)["accepted"] is False
        wait_for(lambda: not json.loads(fetch("/api/status"))["rgbd"])
    finally:
        publisher.destroy_node()
        rclpy.try_shutdown()
        process.terminate()
        with contextlib.suppress(subprocess.TimeoutExpired):
            output, _ = process.communicate(timeout=5)
        if process.poll() is None:
            process.kill()
            output, _ = process.communicate()
        assert process.returncode == 0, output
