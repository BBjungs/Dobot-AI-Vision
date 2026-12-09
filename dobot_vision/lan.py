"""Direct LAN sessions and station-local authorization for motion."""
from ctypes import CDLL, POINTER, byref, c_char_p, c_int, c_void_p
from dataclasses import dataclass
from ipaddress import IPv4Address, IPv4Network
import logging
import secrets
import socket
import struct
from threading import RLock
import time


MODES = ("monitor", "commissioning", "operation")
PRIVATE_RANGES = tuple(map(IPv4Network, ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "127.0.0.1/32")))
TAILSCALE_RANGE = IPv4Network("100.64.0.0/10")
SESSION_SECONDS = 1800


class LocalConsole:
    """Validate an active, non-remote logind seat using the Unix peer PID."""

    def __init__(self):
        self.systemd = CDLL("libsystemd.so.0")
        self.libc = CDLL("libc.so.6")
        self.libc.free.argtypes = [c_void_p]
        self.systemd.sd_pid_get_session.argtypes = [c_int, POINTER(c_char_p)]
        self.systemd.sd_session_get_seat.argtypes = [c_char_p, POINTER(c_char_p)]
        self.systemd.sd_session_is_active.argtypes = [c_char_p]
        self.systemd.sd_session_is_remote.argtypes = [c_char_p]

    def permitted(self, connection):
        credentials = connection.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3i"))
        pid, _, _ = struct.unpack("3i", credentials)
        session, seat = c_char_p(), c_char_p()
        try:
            return (self.systemd.sd_pid_get_session(pid, byref(session)) >= 0
                    and self.systemd.sd_session_is_remote(session) == 0
                    and self.systemd.sd_session_is_active(session) == 1
                    and self.systemd.sd_session_get_seat(session, byref(seat)) >= 0
                    and bool(seat.value))
        finally:
            self.libc.free(seat)
            self.libc.free(session)


@dataclass
class BrowserSession:
    peer: str
    token: str
    csrf: str
    expires: float
    teach_frame: object = None


class DirectAccess:
    def __init__(self, entries, viewer_entries=()):
        self.networks = tuple(IPv4Network(entry, strict=True) for entry in entries)
        if not self.networks or any(network.prefixlen != 0 and
                                    not any(network.subnet_of(private) for private in PRIVATE_RANGES)
                                    for network in self.networks):
            raise ValueError("LAN Direct requires private IPv4 addresses or subnets, or 0.0.0.0/0 for all IPv4")
        self.viewer_networks = tuple(IPv4Network(entry, strict=True) for entry in viewer_entries)
        if any(network.prefixlen != 32 or not any(
                network.subnet_of(allowed) for allowed in (*PRIVATE_RANGES, TAILSCALE_RANGE))
               for network in self.viewer_networks):
            raise ValueError("web.viewer_allowlist requires individual private LAN or Tailscale IPv4 addresses")
        self.sessions = {}
        self.lock = RLock()
        self.mode = "commissioning"
        self.owner = None
        self.revision = 0

    def permits(self, peer, *, viewer_only=False):
        return self.permits_viewer(peer) or (not viewer_only and self.permits_control(peer))

    def permits_viewer(self, peer):
        return self._matches(peer, self.viewer_networks)

    def permits_control(self, peer):
        return not self.permits_viewer(peer) and self._matches(peer, self.networks)

    @staticmethod
    def _matches(peer, networks):
        try:
            address = IPv4Address(peer)
        except ValueError:
            return False
        return any(address in network for network in networks)

    def session(self, token, peer, *, create=False):
        now = time.monotonic()
        with self.lock:
            session = self.sessions.get(token)
            if session and session.peer == peer and (session.expires > now or self.owner == token):
                session.expires = now + SESSION_SECONDS
                if session.teach_frame and now - session.teach_frame.received > 60:
                    session.teach_frame = None
                return session
            if not create:
                return None
            self.sessions = {key: item for key, item in self.sessions.items()
                             if item.expires > now or key == self.owner}
            if len(self.sessions) >= 128:
                return None
            token = secrets.token_urlsafe(32)
            session = BrowserSession(peer, token, secrets.token_urlsafe(32), now + SESSION_SECONDS)
            self.sessions[token] = session
            return session

    def status(self, session):
        with self.lock:
            return {"mode": self.mode, "owner": ("available" if self.owner is None else
                    "self" if session and self.owner == session.token else "other")}

    def motion_blocker(self):
        with self.lock:
            return "" if self.mode == "operation" else "Operation Mode requires authorization at the station console"

    def select_mode(self, mode, cycle):
        with self.lock:
            if mode == "operation":
                if cycle.monitor_only:
                    raise RuntimeError("Motion Disabled (DOBOT_VISION_MONITOR_ONLY)")
                if (cycle.phase != "IDLE" or cycle.arm is not None or cycle.cancel.is_set()
                        or cycle.shutdown.is_set() or cycle.stop_unconfirmed or not cycle.commands.empty()):
                    raise RuntimeError("Station must be idle and disarmed before selecting Operation Mode")
                if cycle.station is None:
                    raise RuntimeError(cycle.station_error or "Station Not Verified")
                if cycle.station.values.get("stop_verified") is not True:
                    raise RuntimeError("Verify the physical stop and motion stop behavior")
                try:
                    if cycle.station.feedback():
                        raise RuntimeError("Vacuum feedback is active")
                except (OSError, ValueError, RuntimeError) as error:
                    raise RuntimeError(f"Safety Interlock Not Ready: {error}") from error
            elif self.mode == "operation":
                cycle.cancel.set()
            self.mode = mode
            self.revision += 1
            self.owner = None
            logging.info("Station console selected %s mode", mode)

    def submit_motion(self, session, action):
        with self.lock:
            if not self.permits_control(session.peer):
                raise RuntimeError("Dashboard access is read-only")
            if reason := self.motion_blocker():
                raise RuntimeError(reason)
            if self.owner is not None and self.owner != session.token:
                raise RuntimeError("Motion control is held by another dashboard session")
            previous = self.owner
            self.owner = session.token
            accepted = False
            try:
                result = action((self.revision, session.token))
                accepted = result.get("accepted") is True
                return result
            finally:
                if not accepted:
                    self.owner = previous

    def allows_grant(self, grant):
        with self.lock:
            return (self.mode == "operation" and self.owner is not None
                    and grant == (self.revision, self.owner))

    def release_motion(self, session, cycle):
        with self.lock:
            if self.owner != session.token:
                raise RuntimeError("This dashboard does not hold motion control")
            if cycle.phase not in ("IDLE", "FAULT") or cycle.arm is not None or not cycle.commands.empty():
                raise RuntimeError("Stop motion and wait for the pending command before releasing control")
            self.revision += 1
            self.owner = None
