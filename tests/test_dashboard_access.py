"""Exercise HTTP and WebSocket handlers without network or hardware access."""
from http.client import HTTPResponse
from io import BytesIO
import json
import struct
import time
from types import SimpleNamespace

import numpy as np
import pytest
from wsproto import ConnectionType, WSConnection
from wsproto.events import AcceptConnection, CloseConnection, Request
import yaml

from deploy import lan_direct
from deploy.lan_direct import controller_entry
from dobot_vision import __main__ as web
from dobot_vision.auth import DashboardAuth, password_hash
from dobot_vision import cycle as cycle_module
from dobot_vision.cycle import Cycle
from dobot_vision.lan import DirectAccess
from dobot_vision.magician import Magician, packet
from dobot_vision.station import Station
from test_pipeline import frame, station_settings, vision_settings


HTTPS = "https://jetson-dobot:8443"
HTTP = "http://jetson-dobot:8080"
LOOPBACK = "http://127.0.0.1:8080"
TAILNET = "http://100.100.100.11:8080"
PASSWORD = "dashboard-test-password"


class Connection:
    def __init__(self, data, incoming=(), on_receive=None):
        self.input = BytesIO(data)
        self.output = BytesIO()
        self.incoming = iter(incoming)
        self.on_receive = on_receive

    def makefile(self, _mode, *_args):
        return self.input

    def settimeout(self, _timeout):
        pass

    def sendall(self, data):
        self.output.write(data)

    def recv(self, _count):
        if self.on_receive:
            self.on_receive()
        return next(self.incoming, b"")

    def response(self):
        response = HTTPResponse(SimpleNamespace(makefile=lambda *_: BytesIO(self.output.getvalue())))
        response.begin()
        return response


@pytest.fixture
def dashboard(monkeypatch, tmp_path, request):
    mode = getattr(request, "param", "")
    direct = None
    if mode == "direct":
        direct = DirectAccess(["127.0.0.1", "172.30.10.120/29"], ["172.30.10.126", "100.100.100.12"])
    elif mode == "all_ipv4":
        direct = DirectAccess(["127.0.0.1/32", "0.0.0.0/0"])
    monkeypatch.setattr(web, "DashboardServer", lambda address, handler, tls: SimpleNamespace(
        handle=handler, server_port=address[1]))
    image = frame()
    image.received = time.monotonic()
    camera = SimpleNamespace(settings={"max_age_s": .4}, rgb=image, rgbd=image, error="",
                             fresh=lambda image: image is not None,
                             metrics={"optical_frame": "test", "resolution": [160, 120]})
    cycle = Cycle(camera, vision_settings(), None, "Missing verified motion profile", monitor_only=not direct,
                  direct=direct)
    cycle.colors_file = tmp_path / "colors.json"
    salt = bytes(16)
    digest = password_hash(PASSWORD, salt).hex()
    auth = DashboardAuth({role: {"role": role, "salt": salt.hex(), "hash": digest} for role in web.ROLES})
    draft = tmp_path / "draft.yaml"
    config = {"auth": auth, "https_origins": (HTTPS,), "draft_path": draft}
    public = web.web_server("172.30.10.101", 8080, cycle, direct=direct, **config)
    secure = web.web_server("172.30.10.101", 8443, cycle, tls=True, **config)
    tailnet = web.web_server("100.100.100.11", 8080, cycle, direct=direct, viewer_only=True, **config) if direct else None

    def invoke(path, payload=None, *, base=HTTPS, origin=None, headers=None, peer="172.30.10.123"):
        method = "GET" if payload is None else "POST"
        body = b"" if payload is None else json.dumps(payload).encode()
        host = base.split("://")[1]
        fields = {"Host": host, "Origin": origin or base, "Content-Type": "application/json",
                  "Content-Length": str(len(body)), **(headers or {})}
        request = f"{method} {path} HTTP/1.1\r\n" + "".join(
            f"{name}: {value}\r\n" for name, value in fields.items()) + "\r\n"
        connection = Connection(request.encode("latin1") + body)
        server = secure if base == HTTPS else tailnet if base == TAILNET else public
        server.handle(connection, (peer, 42000), server)
        return connection.response()

    def login(role):
        response = invoke("/api/login", {"username": role, "password": PASSWORD})
        assert response.status == 200
        cookie = response.headers["Set-Cookie"]
        assert all(flag in cookie for flag in ("Secure", "HttpOnly", "SameSite=Strict", "Path=/", "__Host-"))
        return {"Cookie": cookie.split(";")[0], "X-CSRF-Token": json.load(response)["csrf"]}

    return SimpleNamespace(call=invoke, login=login, auth=auth, cycle=cycle, draft=draft,
                           secure=secure, public=public, tailnet=tailnet, direct=direct)


def test_lan_dashboard_roles_and_api(dashboard):
    call, cycle = dashboard.call, dashboard.cycle
    for base in (HTTP, LOOPBACK, "http://172.30.10.101:8080"):
        page = call("/", base=base).read().decode("utf-8")
        assert '<html lang="th">' in page
        assert '<a id="secure-login" hidden>เข้าสู่ระบบผ่าน HTTPS</a>' in page
        status = json.load(call("/api/status", base=base))
        assert status["access"]["role"] == "viewer"
        assert status["access"]["https_url"] == HTTPS
        assert status["phase"] == "IDLE" and status["monitor_only"] and not status["motion_active"]
        assert not status["arm_connected"] and cycle.commands.empty()
    assert call("/api/login", {}, base=HTTP).status == 403
    assert call("/api/login", {}, origin="https://other.example").status == 403
    assert call("/api/command", {"command": "track", "confirmed": True}).status == 401
    viewer = dashboard.login("viewer")
    assert call("/api/command", {"command": "connect"}, headers=viewer).status == 403
    assert call("/commissioning-draft.yaml", headers=viewer).status == 403
    operator = dashboard.login("operator")
    assert json.load(call("/api/session", headers=operator))["role"] == "operator"
    assert call("/api/command", {"command": "connect"}, headers={"Cookie": operator["Cookie"]}).status == 403
    assert call("/api/command", {"command": "connect"}, origin=HTTP, headers=operator).status == 403
    assert call("/api/command", {"command": "connect"}, base=HTTP, headers=operator).status == 403
    for name in web.MOTION_ROLE_COMMANDS:
        assert call("/api/command", {"command": name, "confirmed": True}, headers=operator).status == 403
    motion = dashboard.login("motion_operator")
    for name in web.MOTION_STARTS:
        result = call("/api/command", {"command": name, "confirmed": True}, headers=motion)
        assert result.status == 409 and "Motion Disabled" in json.load(result)["message"]
    cycle.monitor_only = False
    assert "confirmation" in json.load(call("/api/command", {"command": "track"}, headers=motion))["message"]
    result = call("/api/command", {"command": "track", "confirmed": True}, headers=motion)
    assert result.status == 409 and "Missing verified motion profile" in json.load(result)["message"]
    assert cycle.commands.empty()
    assert call("/api/logout", {}, headers=operator).status == 200
    assert call("/api/command", {"command": "connect"}, headers=operator).status == 401


def test_non_motion_commissioning_in_monitor_only(dashboard):
    call, cycle = dashboard.call, dashboard.cycle
    operator = dashboard.login("operator")
    for command, expected in (("connect", "connect"), ("disconnect", "disconnect"),
                              ("test-connection", "test-serial"), ("read-tcp", "connect"),
                              ("read-joints", "connect"), ("read-alarms", "connect"), ("red", "color"),
                              ("camera-auto", "camera-auto"), ("save-camera", "save-camera"),
                              ("capture-observation", "capture-observation")):
        assert call("/api/command", {"command": command}, headers=operator).status == 200
        assert cycle.commands.get_nowait()[0] == expected
    cycle.phase = "FAULT"
    cycle.reason = "Station interlock is open or feedback is invalid"
    captured = call("/api/teach-frame", {}, headers=operator)
    assert captured.status == 200 and captured.read().startswith(b"\xff\xd8")
    selection = {"command": "teach-color", "stamp": captured.headers["X-Frame-Stamp"],
                 "name": "LAN Red", "x": .5, "y": .5}
    second = dashboard.login("motion_operator")
    assert call("/api/command", selection, headers=second).status == 409
    assert cycle.commands.empty()
    assert call("/api/command", selection, headers=operator).status == 200
    cycle.teach_color(cycle.commands.get_nowait()[1])
    current = frame(captured=time.monotonic())
    cycle.observation = (current, np.array([1, 1]))
    assert call("/api/command", {"command": "save-color"}, headers=operator).status == 200
    assert cycle.commands.get_nowait()[0] == "save-color"
    cycle.save_color()
    assert call("/api/command", {"command": "select-taught-color", "name": "LAN Red"},
                headers=operator).status == 200
    assert cycle.commands.get_nowait() == ("saved-color", "LAN Red")
    assert cycle.phase == "FAULT" and cycle.arm is None
    cycle.phase = "IDLE"
    cycle.pose_candidate = [150, 0, 30, 0]
    bounds = [[100, 180], [-20, 20], [0, 80]]
    assert call("/api/commissioning-draft", {"workspace": [[1, 0]] * 3}, headers=operator).status == 400
    assert call("/api/commissioning-draft", {"workspace": bounds, "motion": {"verified": True}},
                headers=operator).status == 200
    draft = yaml.safe_load(call("/commissioning-draft.yaml", headers=operator).read())
    assert draft["motion"]["workspace_mm"] == bounds
    assert draft["motion"]["observe_pose_mm_deg"] == cycle.pose_candidate
    assert draft["motion"]["verified"] is False and draft["vision"]["lab_verified"] is False
    assert dashboard.draft.stat().st_mode & 0o777 == 0o600
    assert cycle.station is None and cycle.arm is None and cycle.monitor_only


def websocket(dashboard, *, base=HTTPS, origin=HTTPS, cookie=None, incoming=None, on_receive=None,
              peer="172.30.10.123"):
    client = WSConnection(ConnectionType.CLIENT)
    headers = [(b"origin", origin.encode())]
    if cookie:
        headers.append((b"cookie", cookie.encode()))
    request = client.send(Request(host=base.split("://")[1], target="/ws/status", extra_headers=headers))
    connection = Connection(request, incoming(client) if incoming else (), on_receive)
    server = dashboard.secure if base == HTTPS else dashboard.tailnet if base == TAILNET else dashboard.public
    server.handle(connection, (peer, 42000), server)
    data = connection.output.getvalue()
    if data.startswith(b"HTTP/1.0"):
        return connection.response().status
    client.receive_data(data)
    return list(client.events())


def test_websocket_origin_session_and_read_only(dashboard):
    assert websocket(dashboard, origin="https://other.example") == 403
    assert websocket(dashboard, base="http://other.example:8080", origin="http://other.example:8080") == 421
    events = websocket(dashboard, base=HTTP, origin=HTTP)
    assert isinstance(events[0], AcceptConnection)
    assert json.loads(events[1].data)["access"]["role"] == "viewer"
    operator = dashboard.login("operator")
    cookie = operator["Cookie"]
    events = websocket(dashboard, cookie=cookie,
                       incoming=lambda client: [bytes([0x81, 0x82, 0, 0, 0, 0]) + b"{}"])
    assert json.loads(events[1].data)["access"]["role"] == "operator"
    assert "csrf" not in json.loads(events[1].data)["access"]
    assert isinstance(events[-1], CloseConnection) and events[-1].code == 1008
    token = cookie.split("=", 1)[1]
    events = websocket(dashboard, cookie=cookie, incoming=lambda _: [b"\x89\x80\0\0\0\0"],
                       on_receive=lambda: dashboard.auth.logout(token))
    assert isinstance(events[-1], CloseConnection) and events[-1].reason == "Session expired"
    assert websocket(dashboard, cookie=cookie) == 401
    assert "Max-Age=0" in dashboard.call("/api/session", headers=operator).headers["Set-Cookie"]
    assert dashboard.cycle.commands.empty()


@pytest.mark.parametrize("dashboard", ["direct"], indirect=True)
def test_direct_viewer_access(dashboard, caplog):
    caplog.set_level("INFO")
    dashboard.direct.mode = "operation"
    for base, peer in [(HTTP, "172.30.10.126"), (TAILNET, "100.100.100.12")]:
        assert dashboard.call("/", base=base, peer=peer).status == 200
        session = dashboard.call("/api/session", base=base, peer=peer)
        info = json.load(session)
        assert info["read_only"] and info["mode"] == "monitor"
        cookie = session.headers["Set-Cookie"].split(";")[0]
        headers = {"Cookie": cookie, "X-CSRF-Token": info["csrf"]}
        for command in ["start", "stop", "connect"]:
            response = dashboard.call("/api/command", {"command": command}, base=base, peer=peer, headers=headers)
            assert response.status == 403 and json.load(response)["message"] == "Dashboard access is read-only"
        assert dashboard.call("/system-logs.txt", base=base, peer=peer, headers=headers).status == 403
        events = websocket(dashboard, base=base, origin=base, cookie=cookie, peer=peer)
        assert isinstance(events[0], AcceptConnection)
        assert json.loads(events[1].data)["access"]["read_only"]
    assert dashboard.call("/", base=TAILNET, peer="172.30.10.123",
                          headers={"X-Forwarded-For": "100.100.100.12"}).status == 403
    assert "client_ip=172.30.10.123 method='GET' http_status=403" in caplog.text
    assert "Client address is outside the station control network" in caplog.text
    assert "client_ip=100.100.100.12 method='GET' http_status=101" in caplog.text
    assert dashboard.cycle.commands.empty()


def test_session_timeout_and_login_rate_limit(dashboard):
    operator = dashboard.login("operator")
    token = operator["Cookie"].split("=", 1)[1]
    dashboard.auth.session(token).expires = time.monotonic() - 1
    assert dashboard.call("/api/command", {"command": "connect"}, headers=operator).status == 401
    for _ in range(7):
        assert dashboard.call("/api/login", {"username": "operator", "password": "bad"}).status == 401
    assert dashboard.call("/api/login", {"username": "operator", "password": PASSWORD}).status == 429


def test_connect_readback_sends_no_motion(dashboard, monkeypatch):
    cycle = dashboard.cycle
    sent = []
    replies = {10: struct.pack("<8f", 150, 0, 20, 0, 0, 45, 0, 0), 20: bytes(16),
               60: struct.pack("<3f", 60, 0, -7), 62: bytes(2), 2: bytes([3, 7, 0]), 1: b"Dobot", 0: b"serial-test"}

    class SerialWire:
        port = "/dev/serial/by-id/test"
        baudrate = 115200
        pending = b""

        @property
        def in_waiting(self):
            return len(self.pending)

        def write(self, message):
            command, control = message[3:5]
            assert control == 0 and message[2] == 2
            sent.append(command)
            self.pending = packet(command, 0, replies[command])
            return len(message)

        def read(self, count):
            data, self.pending = self.pending[:count], self.pending[count:]
            return data

    def driver(port, *, read_only):
        assert port == SerialWire.port and read_only
        adapter = Magician.__new__(Magician)
        adapter.read_only = read_only
        adapter.io = SerialWire()
        adapter.identity = None
        adapter.buffer = bytearray()
        adapter.serial_settings = lambda: {"port": port}
        return adapter

    monkeypatch.setattr(cycle_module, "serial_device", lambda _: SerialWire.port)
    cycle.driver = driver
    operator = dashboard.login("operator")
    assert dashboard.call("/api/command", {"command": "connect"}, headers=operator).status == 200
    assert cycle.commands.get_nowait() == ("connect", None)
    cycle.connect()
    state = cycle.status()
    assert state["robot_health"] == "READY" and state["physical_safety"] == "NOT READY"
    assert not state["tracking_ready"] and not state["grasp_ready"]
    assert sent == [10, 10, 20, 62, 2, 1, 0, 60, 10]
    assert cycle.tool_bias_mm == [60, 0, -7]
    assert cycle.robot["tcp"] == [150, 0, 20, 0] and not cycle.robot["alarm_active"]
    assert cycle.robot["joints"] == [0, 45, 0, 0]
    assert cycle.phase == "IDLE" and cycle.arm is None


def direct_session(dashboard, peer="172.30.10.123"):
    response = dashboard.call("/api/session", base=HTTP, peer=peer)
    assert response.status == 200
    cookie = response.headers["Set-Cookie"].split(";")[0]
    assert cookie.startswith("dobot_lan_session=")
    info = json.load(response)
    assert info["direct"] and info["authenticated"] and "role" not in info
    return {"Cookie": cookie, "X-CSRF-Token": info["csrf"]}


@pytest.mark.parametrize("dashboard", ["all_ipv4"], indirect=True)
def test_all_ipv4_clients_can_send_commands(dashboard):
    for peer in ("192.168.50.7", "100.64.1.3", "203.0.113.27"):
        headers = direct_session(dashboard, peer)
        response = dashboard.call("/api/command", {"command": "connect"}, base=HTTP, peer=peer, headers=headers)
        assert response.status == 200
        assert dashboard.cycle.commands.get_nowait() == ("connect", None)


def test_release_checks_software_without_requiring_vision_or_motion(monkeypatch, capsys):
    state = {"source_sha256": "deployed", "software_ready": True, "phase": "IDLE",
             "motion_active": False, "operating_mode": "commissioning", "access": {"direct": True},
             "configuration_mode": "fixed_station", "monitor_only": False, "stop_unconfirmed": False,
             "vision_ready": False, "station_verified": False, "tracking_ready": False, "grasp_ready": False}
    inventory = {"counts": {}, "datasheet": 1, "pending": {}}
    routes = {
        "/api/status": state,
        "/api/session": {"direct": True, "authenticated": True},
        "/api/commissioning-reference": {"name": "preset", "installation": {"station": {"robot_model": "Dobot"}},
                                        "parameters": {"max_reach_mm": {"source_version": "D240730"}},
                                        "inventory": inventory, "station_name": "Dobot"},
        "/api/commissioning-draft": {"motion": {"verified": False}},
    }
    base = "http://127.0.0.1:8080"

    def open_url(url, timeout):
        path = url.removeprefix(base)
        if path == "/":
            return BytesIO((lan_direct.ROOT / "dobot_vision/dashboard.html").read_bytes())
        return BytesIO(json.dumps(routes[path]).encode())

    ticks = iter(range(30))
    monkeypatch.setattr(lan_direct, "build_opener", lambda *args: SimpleNamespace(open=open_url))
    monkeypatch.setattr(lan_direct, "time", SimpleNamespace(monotonic=lambda: next(ticks), sleep=lambda _: None))
    monkeypatch.setattr(lan_direct, "source_version", lambda: "deployed")
    assert lan_direct.verify(8080) == 0
    output = capsys.readouterr().out
    assert '"software_ready": true' in output and '"tracking_ready": false' in output
    state["motion_active"] = True
    with pytest.raises(RuntimeError, match="Unexpected startup state"):
        lan_direct.verify(8080)


def test_enroll_only_the_private_lan_controller():
    bind = "172.30.10.101"
    assert controller_entry(bind, None, "172.30.10.123 42000 172.30.10.101 22") == "172.30.10.123/32"
    assert controller_entry(bind, "172.30.10.124", "") == "172.30.10.124/32"
    with pytest.raises(ValueError):
        controller_entry(bind, None, "172.30.10.123 42000 100.71.66.81 22")
    with pytest.raises(ValueError):
        controller_entry(bind, None, "100.118.56.5 42000 172.30.10.101 22")


def test_draft_uses_configured_values_and_keeps_explicit_overrides():
    active = {"motion": {"velocity_mm_s": 10, "part_mass_g": 2, "table_clearance_mm": 7, "verified": True}}
    previous = {"motion": {"velocity_mm_s": None, "part_mass_g": 0, "verified": False}}
    assert web.configured_motion(active, previous) == {
        "velocity_mm_s": 10, "part_mass_g": 0, "table_clearance_mm": 7, "verified": False}
    payload = {"payload_parts": {"camera_and_mount_weight_g": 2, "object_weight_g": 2}}
    parts, masses = web.draft_payload(payload, previous)
    assert masses == {"part_mass_g": 2}
    assert parts == payload["payload_parts"]


@pytest.mark.parametrize("dashboard", ["direct"], indirect=True)
def test_direct_lan_commissioning(dashboard, monkeypatch):
    call, cycle = dashboard.call, dashboard.cycle
    assert call("/", base=HTTP).status == 200
    status = json.load(call("/api/status", base=HTTP))
    assert status["operating_mode"] == "commissioning"
    assert status["phase"] == "IDLE" and not status["motion_active"] and not status["arm_connected"]
    assert call("/api/session", base=HTTP, peer="172.30.10.129").status == 403
    assert call("/api/session", base=HTTP, peer="172.30.10.129",
                headers={"X-Forwarded-For": "172.30.10.123"}).status == 403
    assert call("/api/login", {}, base=HTTP).status == 404
    assert call("/api/logout", {}, base=HTTP).status == 404
    session = direct_session(dashboard)
    assert call("/api/commissioning-reference", base=HTTP).status == 401
    reference = json.load(call("/api/commissioning-reference", base=HTTP, headers=session))
    assert reference["suggestions"]["velocity_mm_s"] == 10
    assert reference["approved_workspace"] is None and not reference["model_match"]
    preview = call("/api/workspace-preview", {"measurements": {}}, base=HTTP, headers=session)
    assert preview.status == 200 and json.load(preview)["calculated_tcp"] is None
    assert call("/acceptance-report.md", base=HTTP).status == 401
    report = call("/acceptance-report.md", base=HTTP, headers=session)
    assert report.status == 200 and report.headers["Content-Disposition"].endswith('activation-acceptance.md"')
    assert call("/station-profile.yaml", base=HTTP, headers=session).status == 404
    monkeypatch.setattr(web.subprocess, "run",
                        lambda *_args, **_kwargs: SimpleNamespace(returncode=0, stdout=b"test journal\n"))
    assert call("/system-logs.txt", base=HTTP).status == 401
    assert call("/system-logs.txt", base=HTTP, headers=session).read() == b"test journal\n"
    for cmd in ("connect", "disconnect", "test-connection", "read-tcp", "read-joints", "read-alarms", "red",
                "camera-auto", "save-camera", "capture-observation"):
        response = call("/api/command", {"command": cmd}, base=HTTP, headers=session)
        assert response.status == 200
        cycle.commands.get_nowait()
    assert call("/api/command", {"command": "connect"}, base=HTTP, origin="http://another.test",
                headers=session).status == 403
    assert call("/api/command", {"command": "connect"}, base=HTTP,
                headers={"Cookie": session["Cookie"]}).status == 403
    assert call("/api/command", {"command": "connect"}, base=HTTP, headers=session, peer="172.30.10.124").status == 401
    assert call("/api/command", {"command": "stop"}, base=HTTP, origin="http://another.test").status == 403
    assert call("/api/command", {"command": "stop"}, base=HTTP, peer="172.30.10.129").status == 403
    captured = call("/api/teach-frame", {}, base=HTTP, headers=session)
    assert captured.status == 200
    selection = {"command": "teach-color", "stamp": captured.headers["X-Frame-Stamp"],
                 "name": "Direct Red", "x": .5, "y": .5}
    assert call("/api/command", selection, base=HTTP, headers=session).status == 200
    teach = cycle.commands.get_nowait()[1]
    previous = cycle.lab_source
    cycle.teach_color(teach)
    cancel = call("/api/command", {"command": "cancel-teach-color"}, base=HTTP, headers=session)
    assert cancel.status == 200
    name, owner = cycle.commands.get_nowait()
    assert name == "cancel-teach"
    cycle.cancel_teach("another browser")
    assert cycle.lab_source == "Taught Direct Red preview"
    cycle.cancel_teach(owner)
    assert cycle.lab_source == previous
    cycle.teach_color(teach)
    status = json.load(call("/api/status", base=HTTP))
    assert status["save_color_blocker"] and status["station_color_available"]
    assert call("/api/command", {"command": "save-color"}, base=HTTP, headers=session).status == 409
    assert cycle.commands.empty()
    cycle.observation = (frame(captured=time.monotonic()), np.array([1, 1]))
    assert not json.load(call("/api/status", base=HTTP))["save_color_blocker"]
    assert call("/api/command", {"command": "save-color"}, base=HTTP, headers=session).status == 200
    assert cycle.commands.get_nowait()[0] == "save-color"
    cycle.save_color()
    selected = call("/api/command", {"command": "select-taught-color", "name": "Direct Red"},
                    base=HTTP, headers=session)
    assert selected.status == 200
    assert cycle.commands.get_nowait() == ("saved-color", "Direct Red")
    live_image, cycle.camera.rgb = cycle.camera.rgb, None
    try:
        assert call("/api/command", {"command": "sample-red"}, base=HTTP, headers=session).status == 409
        assert cycle.commands.empty()
        with pytest.raises(RuntimeError, match="Fresh RGB"):
            cycle.select_color("sample")
        assert cycle.taught_name == "Direct Red"
    finally:
        cycle.camera.rgb = live_image
    assert call("/api/commissioning-draft", {"workspace": [[100, 200], [-40, 40], [0, 100]]},
                base=HTTP, headers=session).status == 200
    draft = yaml.safe_load(call("/commissioning-draft.yaml", base=HTTP, headers=session).read())
    assert draft["motion"]["verified"] is False and draft["vision"]["lab_verified"] is False
    assert draft["vision"]["lab"] == cycle.settings["lab"]
    measurements = {"joint_limits_deg": [[-40, 40], [0, 80], [-10, 80], [-60, 60]],
                    "jacobian_probe_mm": 3}
    response = call("/api/commissioning-draft", {"measurements": measurements}, base=HTTP, headers=session)
    assert response.status == 200
    saved = json.load(call("/api/commissioning-draft", base=HTTP, headers=session))
    assert saved["motion"]["jacobian_probe_mm"] == 3
    assert saved["motion"]["workspace_mm"] == [[100, 200], [-40, 40], [0, 100]]
    assert saved["motion"]["verified"] is False and cycle.station is None
    assert call("/api/commissioning-draft", {"measurements": {"stop_verified": True}},
                base=HTTP, headers=session).status == 400
    assert call("/api/commissioning-draft", {"measurements": {"feedback_path": "/tmp/browser-feedback.json"}},
                base=HTTP, headers=session).status == 400
    assert call("/api/command", {"command": "operation"}, base=HTTP, headers=session).status == 400
    assert call("/api/command", {"command": "track", "confirmed": True}, base=HTTP, headers=session).status == 409
    assert websocket(dashboard, base=HTTP, origin=HTTP) == 401
    events = websocket(dashboard, base=HTTP, origin=HTTP, cookie=session["Cookie"])
    assert isinstance(events[0], AcceptConnection)
    assert json.loads(events[1].data)["access"]["mode"] == "commissioning"
    assert websocket(dashboard, base=HTTP, origin="http://another.test", cookie=session["Cookie"]) == 403
    dashboard.direct.select_mode("monitor", cycle)
    assert call("/api/command", {"command": "connect"}, base=HTTP, headers=session).status == 409
    assert call("/api/command", {"command": "stop"}, base=HTTP).status == 200
    assert cycle.cancel.is_set()


@pytest.mark.parametrize("dashboard", ["direct"], indirect=True)
def test_direct_local_authorization_controllers_and_ownership(dashboard, tmp_path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor

    direct, cycle, call = dashboard.direct, dashboard.cycle, dashboard.call
    first = direct_session(dashboard)
    second = direct_session(dashboard, "172.30.10.124")
    with pytest.raises(RuntimeError, match="Missing verified"):
        direct.select_mode("operation", cycle)
    values = station_settings(tmp_path)
    values.update(stop_verified=True, jacobian_probe_mm=3, tracking_axes_verified=True,
                  image_jacobian_px_per_mm=[[-2, .5], [.3, 2.5]], image_jacobian_resolution=[160, 120],
                  image_jacobian_radius_mm=3, hand_eye_verified=False, tracking_verified=True,
                  approach_verified=True, safe_z_mm=120)
    station = Station(values)
    cycle.configure_controller(station)
    cycle.station_error = ""
    cycle.settings["lab_verified"] = True
    cycle.camera.metrics["optical_frame"] = "test"
    cycle.serial_reader = object()
    cycle.robot = {"connected": True, "alarm_active": False, "suction": False, "tcp": station.observe.tolist(),
                   "joints": station.inverse(station.observe).tolist()}
    cycle.robot_updated = time.monotonic()
    cycle.vision_snapshot = (cycle.camera.rgb, {"target_id": 1, "color_stable": True, "camera_xyz": [1, 2, 3]})
    cycle.write_station = lambda _: []
    with pytest.raises(RuntimeError, match="Interlock"):
        direct.select_mode("operation", cycle)
    cycle.monitor_only = True
    with pytest.raises(RuntimeError, match="MONITOR_ONLY"):
        direct.select_mode("operation", cycle)
    cycle.monitor_only = False
    station.feedback = lambda: False

    cycle.pose_candidate = station.observe.tolist()
    result = call("/api/command", {"command": "approve-observation", "confirmed": True},
                  base=HTTP, headers=first)
    assert result.status == 200
    assert cycle.commands.get_nowait() == ("approve-observation", ("review", direct.revision))
    assert direct.mode == "commissioning" and direct.owner is None
    blocked = call("/api/command", {"command": "auto-jacobian", "confirmed": True},
                   base=HTTP, headers=first)
    assert blocked.status == 409 and cycle.commands.empty()
    cycle.pose_candidate = None

    # Test the production Unix command dispatcher with the console check stubbed.
    monkeypatch.setattr(web, "LocalConsole", lambda: SimpleNamespace(permitted=lambda conn: conn.local))
    monkeypatch.setattr(web, "UnixStreamServer", lambda _, handler: handler)
    endpoint = tmp_path / "control.sock"
    endpoint.touch()
    handler = web.control_server(endpoint, cycle)

    def console_command(command, local):
        response = BytesIO()
        request = SimpleNamespace(local=local, settimeout=lambda _: None,
                                  makefile=lambda *_: BytesIO(command.encode() + b"\n"),
                                  sendall=response.write)
        handler(request, None, None)
        return json.loads(response.getvalue())

    assert console_command("operation", False)["accepted"] is False
    assert console_command("operation", True)["accepted"] is True
    assert console_command("track", True)["accepted"] is False

    def act(name, session=first, peer="172.30.10.123", confirmed=True):
        return call("/api/command", {"command": name, "confirmed": confirmed},
                    base=HTTP, headers=session, peer=peer)

    assert act("track", confirmed=False).status == 409 and direct.owner is None
    assert act("start").status == 409 and direct.owner is None  # Missing verified hand-eye.
    with ThreadPoolExecutor(2) as pool:
        a = pool.submit(act, "auto-jacobian")
        b = pool.submit(act, "auto-jacobian", second, "172.30.10.124")
        assert sorted((a.result().status, b.result().status)) == [200, 409]
    (command, (mode, grant)) = cycle.commands.get_nowait()
    assert command == "motion" and mode == "jacobian" and direct.allows_grant(grant)
    owner_headers, owner_peer = (first, "172.30.10.123") if a.result().status == 200 else (second, "172.30.10.124")
    other_headers, other_peer = (second, "172.30.10.124") if a.result().status == 200 else (first, "172.30.10.123")
    assert act("track", other_headers, other_peer).status == 409
    assert act("track", owner_headers, owner_peer).status == 200  # Color tracking needs no hand-eye.
    assert cycle.commands.get_nowait()[1][0] == "track"
    station.values["hand_eye_verified"] = True
    assert act("start", owner_headers, owner_peer).status == 200
    assert cycle.commands.get_nowait()[1][0] == "grab"
    station.feedback = lambda: (_ for _ in ()).throw(RuntimeError("Station interlock is open"))
    assert act("track", owner_headers, owner_peer).status == 409
    assert act("stop", other_headers, other_peer).status == 200 and cycle.cancel.is_set()
    assert not console_command("operation", True)["accepted"]
    assert console_command("commissioning", True)["accepted"]
    assert not direct.allows_grant(grant) and direct.owner is None
    with pytest.raises(RuntimeError, match="authorization changed"):
        cycle.start("track", grant)
    assert cycle.arm is None


@pytest.mark.parametrize("dashboard", ["direct"], indirect=True)
def test_station_autofill_before_save_and_stale_browser_protection(dashboard):
    session = direct_session(dashboard)
    endpoint = "/api/commissioning-draft"
    before = json.load(dashboard.call(endpoint, base=HTTP, headers=session))
    assert before["station_name"] == "Dobot Magician AI Vision" and before["revision"] is None
    assert before["motion"]["velocity_mm_s"] == 10 and not dashboard.draft.exists()
    assert dashboard.cycle.commands.empty()
    saved = dashboard.call(endpoint, {"revision": None, "station_name": "Open table A"}, base=HTTP, headers=session)
    assert saved.status == 200
    snapshot = dashboard.draft.read_bytes()
    draft = yaml.safe_load(snapshot)
    assert draft["station_name"] == "Open table A" and draft["payload"]["known_additional_load_g"] is None
    assert draft["station_information"]["network"]["dashboard_port"] == 8080
    assert draft["motion"]["verified"] is False and draft["motion"]["workspace_mm"] is None
    assert dashboard.call(endpoint, {"revision": None, "station_name": "stale"}, base=HTTP, headers=session).status == 409
    assert dashboard.draft.read_bytes() == snapshot and dashboard.cycle.station is None
    assert dashboard.cycle.commands.empty()



@pytest.mark.parametrize("dashboard", ["direct"], indirect=True)
def test_verified_datum_autosave(dashboard, monkeypatch):
    endpoint = "/api/commissioning-draft"
    headers = direct_session(dashboard)

    def save(body):
        return dashboard.call(endpoint, body, base=HTTP, headers=headers)

    revision = json.load(save({"station_name": "Measured station", "measurements": {"assembly_drop_mm": 12}}))["revision"]
    request = {"revision": revision, "save_verified_datum": True}
    before = dashboard.draft.read_bytes()
    assert save(request).status == 409
    assert dashboard.draft.read_bytes() == before

    cycle = dashboard.cycle
    status = cycle.status()
    bias = [60., 0., -7.]
    monkeypatch.setattr(cycle, "status", lambda: {**status, "robot_feedback_fresh": True, "tool_bias_mm": bias})
    for joints in ([5, 20, 25, 2], [10, 30, 40, 4], [15, 40, 30, 1]):
        yaw, shoulder, forearm, _ = np.radians(joints)
        radial = 135*np.sin(shoulder) + 147*np.cos(forearm) + bias[0]
        height = 135*np.cos(shoulder) - 147*np.sin(forearm) + bias[2] + .25
        cycle.frame_records += ({"tcp": [radial*np.cos(yaw), radial*np.sin(yaw), height, joints[0]+joints[3]],
                                 "joints": joints, "received_at_s": time.time()},)
    monkeypatch.setattr("dobot_vision.reference.model_reference",
                        lambda *a, **kw: {"parameters": {}, "sha256": "test-model", "feedback_matches": True})
    assert save(request).status == 200
    assert save(request).status == 409
    stored = yaml.safe_load(dashboard.draft.read_bytes())
    assert stored["verified_table_datum"]["table_z_mm"] == pytest.approx(-137.75)
    assert stored["motion"]["shoulder_above_mount_mm"] == 138
    assert stored["motion"]["measured_table_z_mm"] is None
    assert stored["motion"]["assembly_drop_mm"] == 12 and stored["station_name"] == "Measured station"
    assert not stored["motion"]["verified"] and cycle.station is None and cycle.commands.empty()
    details = json.load(dashboard.call("/api/commissioning-reference", base=HTTP, headers=headers))
    assert not details["datum_save_needed"]
    assert details["frame_records"] == list(cycle.frame_records)
    cycle.frame_records = ()
    assert save({"revision": details["revision"]}).status == 200
    reread = yaml.safe_load(dashboard.draft.read_bytes())
    assert reread["verified_table_datum"] == stored["verified_table_datum"]
    assert not reread["table_geometry"]["coordinate_frame_verified"]



@pytest.mark.parametrize("dashboard", ["direct"], indirect=True)
def test_automatic_setup_reads_on_worker_and_only_saves_draft(dashboard, monkeypatch):
    from threading import Thread

    cycle = dashboard.cycle
    headers = direct_session(dashboard)
    route = "/api/automatic-setup"
    def setup(body):
        return dashboard.call(route, body, base=HTTP, headers=headers)

    ports = []
    pose, joints = [150., 0., 40., 0.], [0., 30., 10., 0.]
    device = {"connected": True, "device_serial": "station", "firmware": "3.7",
              "tcp": pose, "joints": joints, "alarm_bits": "00" * 16, "alarm_active": False, "suction": False}
    def driver(port, *, read_only):
        assert read_only
        ports.append(port)
        return SimpleNamespace(acquire_readback=lambda callback: None, status=lambda: device,
                               tool_bias=lambda: [60., 0., -7.], sample=lambda: (np.array(pose), np.array(joints)),
                               serial_settings=lambda: {}, last_exchange={}, close=lambda: None)
    cycle.driver = driver
    monkeypatch.setattr(cycle_module, "serial_device", lambda _: "/dev/serial/by-id/test")
    assert setup({"revision": None, "motion": {"verified": True}}).status == 400
    dashboard.direct.select_mode("monitor", cycle)
    assert setup({"revision": None}).status == 409 and not ports
    dashboard.direct.select_mode("commissioning", cycle)
    worker = Thread(target=cycle.run)
    worker.start()
    try:
        first = setup({"revision": None})
        assert first.status == 200
        result = json.load(first)
        assert "feedback_path" in result["pending"]["device"] and "feedback_path" not in result["measurements_pending"]
        draft = yaml.safe_load(dashboard.draft.read_bytes())
        assert draft["observations"]["current_tcp_mm_deg"] == pose
        assert draft["observations"]["current_joints_deg"] == joints
        assert draft["observations"]["tool_bias_mm"] == [60., 0., -7.]
        assert draft["observations"]["robot_serial"] == "station"
        assert draft["station_information"]["station"]["configuration_mode"] == "fixed_station"
        assert draft["motion"]["verified"] is False and cycle.station is None
        assert not draft["table_geometry"]["coordinate_frame_verified"]
        assert setup({"revision": None}).status == 409
        captured = dashboard.call("/api/commissioning-draft", {"revision":result["revision"], "capture_observation":True},
                                  base=HTTP, headers=headers)
        assert captured.status == 200
        draft = yaml.safe_load(dashboard.draft.read_bytes())
        assert draft["motion"]["observe_pose_mm_deg"] == pose and not draft["motion"]["verified"]
        assert draft["observations"]["observation_candidate_joints_deg"] == joints
        assert setup({"revision": json.load(captured)["revision"]}).status == 200
        assert ports == ["/dev/serial/by-id/test"] and cycle.phase == "IDLE" and cycle.arm is None
    finally:
        cycle.shutdown.set()
        worker.join(timeout=3)
    assert not worker.is_alive()


@pytest.mark.parametrize("dashboard", ["direct"], indirect=True)
def test_calibration_preview_simulation_and_evidence(dashboard):
    headers = direct_session(dashboard)
    def call(route, body=None):
        return dashboard.call("/api/"+route, body, base=HTTP, headers=headers)

    cycle = dashboard.cycle
    assert json.load(call("calibration-simulation"))["source"] == "SIMULATION"
    assert not cycle.frame_records and not cycle.commands.qsize() and not dashboard.draft.exists()
    initial = json.load(call("commissioning-draft", {"measurements":{"tool_mass_g":250,"assembly_drop_mm":76,
                                                                    "measured_table_z_mm":-138}}))
    before = dashboard.draft.read_bytes()
    assert call("command", {"command":"auto-calibrate","confirmed":True,"plan_token":"invalid"}).status == 409
    assert cycle.commands.empty()
    plan = json.load(call("commissioning-reference"))["calibration_plan"]
    assert plan["blockers"] and not plan["poses"] and "token" not in plan
    request = {"revision":initial["revision"],"save_calibration":True}
    assert call("commissioning-draft", {**request,"records":[]}).status == 400
    assert call("commissioning-draft", request).status == 400
    cycle.robot = dict(connected=True, device_serial="fixture",firmware="test",alarm_active=False,
                       alarm_bits="00"*16, suction=False, tcp=[147.,0.,135.,0.], joints=[0.,0.,0.,0.])
    cycle.robot_updated = time.monotonic()
    cycle.tool_bias_mm = [0.,0.,0.]
    cycle.frame_records = (dict(cycle.robot,source="GetPose",motion_completion="STATIONARY_READBACK",
                                received_at_s=time.time(),tool_bias_mm=cycle.tool_bias_mm),)
    response = call("commissioning-draft", request)
    assert response.status == 200, response.read()
    assert call("commissioning-draft", request).status == 409
    draft = yaml.safe_load(dashboard.draft.read_bytes())
    saved = draft.pop("calibration_evidence")
    assert saved["records"] == list(cycle.frame_records) and saved["evidence"]["status"] == "NEED_STATIONARY_POSES"
    assert draft == yaml.safe_load(before)
    assert next(dashboard.draft.parent.glob("draft.yaml.*.bak")).read_bytes() == before
    assert call("commissioning-draft", {"revision":json.load(response)["revision"]}).status == 200
    assert yaml.safe_load(dashboard.draft.read_bytes())["calibration_evidence"] == saved
