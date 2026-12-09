"""Operator controls supported by the installed Orbbec ROS wrapper."""
from pathlib import Path
import threading
import time

from std_srvs.srv import SetBool
import yaml

try:
    from orbbec_camera_msgs.srv import GetInt32, GetDeviceInfo
except ImportError:
    GetInt32 = GetDeviceInfo = None


class CameraControls:
    def __init__(self, node, color_topic):
        self.values = {}
        self.errors = {}
        self.pending = {}
        self.auto_requested = threading.Event()
        self.last_poll = 0.0
        config = yaml.safe_load(Path("config/orbbec.yaml").read_text())
        defaults = config["/camera/camera"]["ros__parameters"]
        self.startup_auto = (defaults.get("enable_color_auto_exposure") is True
                             and defaults.get("enable_color_auto_white_balance") is True)
        namespace = color_topic.rsplit("/", 2)[0]
        self.clients = {
            "auto_exposure": node.create_client(SetBool, namespace + "/set_color_auto_exposure"),
            "auto_white_balance": node.create_client(SetBool, namespace + "/set_auto_white_balance"),
        }
        if GetInt32:
            for name, service in (("exposure", "get_color_exposure"), ("gain", "get_color_gain"),
                                  ("white_balance", "get_white_balance"),
                                  ("auto_white_balance_readback", "get_auto_white_balance")):
                self.clients[name] = node.create_client(GetInt32, namespace + "/" + service)
            self.clients["device"] = node.create_client(GetDeviceInfo, namespace + "/get_device_info")
        self.timer = node.create_timer(.25, self.update)

    def update(self):
        now = time.monotonic()
        if self.startup_auto and all(self.clients[name].service_is_ready() for name in
                                     ("auto_exposure", "auto_white_balance")):
            self.startup_auto = False
            self.enable_auto()
        for name, (future, deadline) in tuple(self.pending.items()):
            if not future.done() and now < deadline:
                continue
            del self.pending[name]
            try:
                if not future.done():
                    future.cancel()
                    raise RuntimeError("Camera service timed out")
                result = future.result()
                if not result.success:
                    raise RuntimeError(result.message or "Driver rejected the camera property")
                if name == "device":
                    received = {"model": result.info.name, "firmware": result.info.firmware_version,
                                "serial": result.info.serial_number}
                elif name in ("auto_exposure", "auto_white_balance"):
                    received = True
                else:
                    received = result.data
                self.values[name] = received
                self.errors.pop(name, None)
            except Exception as error:
                self.values.pop(name, None)
                self.errors[name] = str(error)
        if self.auto_requested.is_set() and not any(name in self.pending for name in ("auto_exposure", "auto_white_balance")):
            self.auto_requested.clear()
            for name in ("auto_exposure", "auto_white_balance"):
                self.values.pop(name, None)
                client = self.clients[name]
                if client.service_is_ready():
                    self.pending[name] = client.call_async(SetBool.Request(data=True)), now + 2.5
                else:
                    self.errors[name] = "Camera service is unavailable"
        if now - self.last_poll > 3:
            self.last_poll = now
            for name in ("exposure", "gain", "white_balance", "device", "auto_white_balance_readback"):
                client = self.clients.get(name)
                if client and client.service_is_ready() and name not in self.pending:
                    request = GetDeviceInfo.Request() if name == "device" else GetInt32.Request()
                    self.pending[name] = client.call_async(request), now + 2.5

    def enable_auto(self):
        self.auto_requested.set()

    def status(self):
        return {**self.values, "errors": self.errors.copy(),
                "auto_pending": self.auto_requested.is_set() or
                any(name in self.pending for name in ("auto_exposure", "auto_white_balance"))}

    def save(self, brightness):
        if self.values.get("auto_exposure") is not True or self.values.get("auto_white_balance") is not True:
            raise RuntimeError("Enable auto exposure and white balance and wait for the camera replies first")
        if self.values.get("auto_white_balance_readback") != 1:
            raise RuntimeError("Camera white-balance readback has not confirmed automatic mode")
        if not brightness or brightness["warning"]:
            raise RuntimeError("Check the live image under station lighting before saving camera settings")
        profile = Path("config/orbbec.yaml")
        data = yaml.safe_load(profile.read_text())
        settings = data["/camera/camera"]["ros__parameters"]
        settings["enable_color_auto_exposure"] = True
        settings["enable_color_auto_white_balance"] = True
        temp = profile.with_suffix(".yaml.tmp")
        temp.write_text(yaml.safe_dump(data, sort_keys=False))
        temp.replace(profile)
