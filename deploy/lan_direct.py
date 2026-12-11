"""Install LAN Direct on the Jetson and verify disarmed startup and dashboard readiness."""
import argparse
from http.cookiejar import CookieJar
from ipaddress import IPv4Address
import json
import os
from pathlib import Path
import socket
import subprocess
import time
from urllib.error import URLError
from urllib.request import HTTPCookieProcessor, ProxyHandler, build_opener

import yaml

from dobot_vision.__main__ import source_version
from dobot_vision.auth import atomic_write
from dobot_vision.lan import DirectAccess


ROOT = Path(__file__).resolve().parents[1]
UNIT = "dobot-vision.service"


def controller_entry(bind, verified_ip, ssh_connection):
    if IPv4Address(bind).is_loopback:
        raise ValueError("Configure the station's private LAN bind address before deploying.")
    DirectAccess([f"{bind}/32"])
    if verified_ip is None:
        connection = ssh_connection.split()
        if len(connection) != 4 or connection[2] != bind:
            raise ValueError(f"Use an authorized SSH connection directly to {bind}, "
                             "or pass --verified-lan-ip with the controller's verified LAN address.")
        verified_ip = connection[0]
    peer = IPv4Address(verified_ip)
    if peer.is_loopback or str(peer) == bind:
        raise ValueError("The controller must have its own private LAN address.")
    entry = f"{peer}/32"
    DirectAccess([entry])
    return entry


def verify(port):
    base = f"http://127.0.0.1:{port}"
    opener = build_opener(ProxyHandler({}), HTTPCookieProcessor(CookieJar()))

    def request(path):
        with opener.open(base + path, timeout=2) as response:
            return json.load(response)

    expected = source_version()
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        try:
            state = request("/api/status")
        except (URLError, OSError):
            time.sleep(.5)
            continue
        if state.get("source_sha256") == expected:
            break
        time.sleep(.5)
    else:
        raise RuntimeError("The dashboard did not report the deployed source SHA-256.")

    if (state.get("software_ready") is not True or not state["access"].get("direct")
            or state["operating_mode"] != "commissioning"
            or state["phase"] != "IDLE" or state["motion_active"] or state.get("configuration_mode") != "fixed_station"
            or state["monitor_only"] or state["stop_unconfirmed"]):
        raise RuntimeError("Unexpected startup state. Check the effective unit, drop-ins, and dashboard.env.")
    print(f"Runtime SHA-256 {expected}, LAN Direct in Commissioning / IDLE / disarmed", flush=True)

    session = request("/api/session")
    if not session.get("direct") or not session.get("authenticated"):
        raise RuntimeError("LAN Direct did not create a browser session automatically.")

    reference = request("/api/commissioning-reference")
    print("Commissioning preset:", reference["name"],
          reference["installation"]["station"]["robot_model"], flush=True)

    def idle_status():
        state = request("/api/status")
        if (state["phase"] != "IDLE" or state["motion_active"]
                or state["operating_mode"] != "commissioning" or state["stop_unconfirmed"]):
            raise RuntimeError("Station left disarmed Commissioning during verification.")
        return state

    # The release checks the running service in Commissioning Mode. Device
    # readback and motion approval are separate operator workflows.
    deadline = time.monotonic() + 5
    while not state["vision_ready"] and time.monotonic() < deadline:
        time.sleep(.25)
        state = idle_status()

    live_reference = request("/api/commissioning-reference")
    inventory = live_reference["inventory"]
    if (live_reference["parameters"]["max_reach_mm"]["source_version"] != "D240730"
            or inventory["datasheet"] <= 0 or request("/api/commissioning-draft")["motion"]["verified"]):
        raise RuntimeError("Runtime does not serve the source-tagged unverified commissioning preset")
    print("Station configuration:", live_reference["station_name"],
          json.dumps({k: inventory[k] for k in ("counts", "datasheet", "pending")}),
          flush=True)
    with opener.open(base + "/", timeout=3) as response:
        if response.read() != (ROOT / "dobot_vision/dashboard.html").read_bytes():
            raise RuntimeError("Runtime dashboard differs from the workspace.")
    vision_ready = False
    if state["vision_ready"]:
        try:
            with opener.open(base + "/frame.jpg", timeout=3) as response:
                vision_ready = (response.headers.get_content_type() == "image/jpeg"
                                and response.read(2) == b"\xff\xd8")
        except (URLError, OSError):
            pass
    state = idle_status()
    readiness = {
        "software_ready": state["software_ready"],
        "vision_ready": vision_ready and state["vision_ready"],
        "station_verified": state["station_verified"],
        "tracking_ready": state["tracking_ready"],
        "grasp_ready": state["grasp_ready"],
    }
    print("Runtime readiness:", json.dumps(readiness), flush=True)
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--station-safe", action="store_true", required=True,
                        help="Confirm the arm is stationary, the area is clear, no part is held, "
                             "and the emergency stop is available.")
    parser.add_argument("--verified-lan-ip", help="Use a LAN client IP already verified by the operator.")
    args = parser.parse_args()

    profile = ROOT / "config/station.local.yaml"
    if not profile.is_file():
        profile = ROOT / "config/station.yaml"
    try:
        config = yaml.safe_load(profile.read_text())
        web = config["web"]
        entry = controller_entry(web["bind"], args.verified_lan_ip, os.environ.get("SSH_CONNECTION", ""))
        entries = web.get("lan_allowlist", [])
        if not isinstance(entries, list) or any(not isinstance(item, str) for item in entries):
            raise ValueError("web.lan_allowlist must be a list of addresses or CIDRs.")
        DirectAccess(["127.0.0.1/32", *entries, entry])
    except (KeyError, OSError, TypeError, ValueError, yaml.YAMLError) as error:
        parser.error(str(error))

    try:
        subprocess.run(["systemctl", "--user", "show-environment"], check=True, stdout=subprocess.DEVNULL)
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            probe.bind((web["bind"], 0))
        user_config = Path(os.environ.get("XDG_CONFIG_HOME") or (Path.home() / ".config"))
        unit_dir = user_config / "systemd/user"
        unit_dir.mkdir(parents=True, exist_ok=True)
        subprocess.run(["install", "-m", "0644", str(ROOT / "deploy" / UNIT), str(unit_dir / UNIT)], check=True)
        if web.get("access") != "lan_direct" or entry not in entries:
            web["access"] = "lan_direct"
            web["lan_allowlist"] = list(dict.fromkeys([*entries, entry]))
            atomic_write(profile, yaml.safe_dump(config, sort_keys=False, allow_unicode=True))
        subprocess.run(["systemctl", "--user", "daemon-reload"], check=True)
        subprocess.run(["systemctl", "--user", "restart", UNIT], check=True)
        print(f"Controller allowlisted in {profile}: {entry}", flush=True)
        print(f"Open http://{web['bind']}:{web['port']} on the controller to verify the LAN path.", flush=True)
        return verify(web["port"])
    except (OSError, RuntimeError, subprocess.CalledProcessError) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    raise SystemExit(main())
