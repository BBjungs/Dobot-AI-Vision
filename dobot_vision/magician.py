"""Dobot Magician V1.1.5 serial adapter. Only the cycle worker owns the port."""
import fcntl
import math
from pathlib import Path
import struct
import termios
import time

import numpy as np
import serial


HEADER = b"\xaa\xaa"
READ_STATUS = {0, 1, 2, 10, 20, 60, 62}


class ProtocolError(RuntimeError):
    pass


def serial_device(configured=None):
    if configured:
        path = Path(configured)
        if path.parent != Path("/dev/serial/by-id") or not path.exists():
            raise RuntimeError("Configured Dobot USB serial device is missing")
        return str(path)
    candidates = sorted(path for path in Path("/dev/serial/by-id").glob("usb-Silicon_Labs_CP210*")
                        if path.exists())
    if len(candidates) != 1:
        raise RuntimeError("Dobot USB serial identity is ambiguous or missing")
    return str(candidates[0])


def packet(command, control, payload):
    body = bytes((command, control)) + payload
    return HEADER + bytes((len(body),)) + body + bytes((-sum(body) & 255,))


class Magician:
    def __init__(self, port, *, read_only=False):
        self.read_only = read_only
        self.io = serial.Serial(port=None, baudrate=115200, timeout=0.025,
                                write_timeout=0.1, bytesize=serial.EIGHTBITS,
                                parity=serial.PARITY_NONE, stopbits=serial.STOPBITS_ONE,
                                xonxoff=False, rtscts=False, dsrdtr=False, exclusive=True)
        self.io.port = port
        self.io.dtr = self.io.rts = False
        try:
            self.io.open()
            fcntl.ioctl(self.io.fileno(), termios.TIOCEXCL)
            self.io.reset_input_buffer()
        except BaseException:
            self.io.close()
            raise
        self.buffer = bytearray()
        self.last_exchange = None
        self.identity = None

    def serial_settings(self):
        return {"port": self.io.port, "baud": self.io.baudrate, "data_bits": self.io.bytesize,
                "parity": self.io.parity, "stop_bits": self.io.stopbits, "read_timeout_s": self.io.timeout,
                "write_timeout_s": self.io.write_timeout, "dtr": self.io.dtr, "rts": self.io.rts,
                "xonxoff": self.io.xonxoff, "rtscts": self.io.rtscts, "dsrdtr": self.io.dsrdtr}

    def close(self):
        try:
            fcntl.ioctl(self.io.fileno(), termios.TIOCNXCL)
        finally:
            self.io.close()

    def exchange(self, command, control=0, payload=b"", size=None, *, timeout=0.26):
        if self.read_only and (command not in READ_STATUS or control or payload):
            raise RuntimeError("Dobot status connection only accepts read-only commands")
        request = packet(command, control, payload)
        started = time.monotonic()
        rx = bytearray()
        checksum = None
        issue = None
        written = 0

        def record(outcome, detail=""):
            self.last_exchange = {"command_id": command, "control": control, "tx_hex": request.hex(" "),
                                  "tx_count": written, "rx_hex": rx.hex(" "), "rx_count": len(rx),
                                  "elapsed_ms": round((time.monotonic() - started) * 1000, 2),
                                  "checksum_ok": checksum, "result": outcome, "detail": detail}

        try:
            written = self.io.write(request)
            if written != len(request):
                raise OSError("Incomplete write")
        except (OSError, serial.SerialException) as error:
            record("tx_error", str(error))
            raise ProtocolError(f"Dobot command {command} could not be written: {error}") from error
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                chunk = self.io.read(min(max(self.io.in_waiting, 1), 256))
            except (OSError, serial.SerialException) as error:
                record("rx_error", str(error))
                raise ProtocolError(f"Dobot serial read failed: {error}") from error
            if len(rx) < 4096:
                rx.extend(chunk)
            self.buffer.extend(chunk)
            while len(self.buffer) >= 3:
                start = self.buffer.find(HEADER)
                if start < 0:
                    del self.buffer[:-1]
                    break
                del self.buffer[:start]
                if len(self.buffer) < 3:
                    break
                length = self.buffer[2]
                if length < 2:
                    del self.buffer[0]
                    continue
                if len(self.buffer) < length + 4:
                    break
                body = self.buffer[3:4 + length]
                if sum(body) & 255:
                    checksum = False
                    issue = "checksum_error"
                    del self.buffer[0]
                    continue
                checksum = True
                del self.buffer[:length + 4]
                if body[0] != command or body[1] & 3 != control:
                    issue = "unexpected_response"
                    continue
                result = bytes(body[2:-1])
                if size is not None and len(result) != size:
                    record("parser_error", f"Expected {size} payload bytes, received {len(result)}")
                    raise ProtocolError(f"Dobot command {command} returned an invalid response length")
                record("ok")
                return result
        outcome = issue or ("invalid_packet" if rx else "no_rx")
        record(outcome, "No valid matching reply before timeout")
        raise ProtocolError(f"Dobot command {command} timed out ({outcome})")

    def sample(self):
        sample = np.asarray(struct.unpack("<8f", self.exchange(10, size=32)))
        if not np.isfinite(sample).all():
            self.last_exchange.update(result="parser_error", detail="Non-finite Cartesian or joint value")
            raise ProtocolError("Invalid Dobot pose")
        return sample[:4], sample[4:]

    def acquire_readback(self, attempt_callback=None):
        """Allow the USB/controller link to settle after exclusive open."""
        if not self.read_only:
            raise RuntimeError("Readback acquisition requires a read-only serial connection")
        until = time.monotonic() + 9
        retry = 0
        while True:
            try:
                pose = self.sample()
            except ProtocolError:
                if attempt_callback:
                    attempt_callback(retry, None)
                if self.last_exchange["result"] != "no_rx" or time.monotonic() >= until:
                    raise
                time.sleep(.08)
                retry += 1
            else:
                if attempt_callback:
                    attempt_callback(retry, pose)
                return pose

    def version(self):
        payload = self.exchange(2)
        if len(payload) not in (3, 14):
            self.last_exchange.update(result="parser_error", detail=f"Unexpected version length: {len(payload)}")
            raise ProtocolError("Dobot returned an unrecognized firmware version format")
        # The Magician at this station appends eleven bytes to the documented version triplet.
        if len(payload) > 3:
            self.last_exchange["version_extension_hex"] = payload[3:].hex(" ")
        return ".".join(map(str, payload[:3]))

    def name(self):
        return self.exchange(1).split(b"\0", 1)[0].decode("ascii", errors="replace")

    def device_serial(self):
        return self.exchange(0).split(b"\0", 1)[0].decode("ascii", errors="replace")

    def alarms(self):
        bits = self.exchange(20, size=16)
        if any(bits):
            raise RuntimeError(f"Dobot alarms {bits.hex()}")

    def tool_bias(self):
        values = struct.unpack("<3f", self.exchange(60, size=12))
        if not all(math.isfinite(value) for value in values):
            raise ProtocolError("Dobot returned an invalid tool bias")
        return list(values)

    def status(self):
        pose, joints = self.sample()
        alarms = self.exchange(20, size=16)
        suction = self.exchange(62, size=2)
        if self.identity is None:
            self.identity = {}
            for label, read in (("firmware", self.version), ("device_name", self.name),
                                ("device_serial", self.device_serial)):
                try:
                    self.identity[label] = read()
                except ProtocolError:
                    self.identity[label] = None
        return {"connected": True, "port": self.io.port, "baud": self.io.baudrate, **self.identity,
                "tcp": pose.tolist(), "joints": joints.tolist(), "alarm_bits": alarms.hex(),
                "alarm_active": any(alarms), "suction": bool(suction[1])}

    def stop(self):
        self.exchange(242, 1, size=0)
        self.exchange(245, 1, size=0)

    def prepare(self, station, check):
        self.stop()
        check()
        speed = struct.pack("<4f", station.velocity, 1.0, station.acceleration, 1.0)
        ratio = struct.pack("<2f", *station.ptp_ratios)
        for command, payload in ((81, speed), (83, ratio)):
            self.exchange(command, 1, payload, size=0)
            actual = self.exchange(command, size=len(payload))
            if actual != payload:
                raise RuntimeError("Dobot did not accept the commissioned motion parameters")
        check()
        self.exchange(240, 1, size=0)

    def suction(self, enabled):
        state = bytes((int(enabled), int(enabled)))
        self.exchange(62, 1, state, size=0)
        if self.exchange(62, size=2) != state:
            raise RuntimeError("Dobot did not accept the suction command")

    def require_suction_off(self):
        if self.exchange(62, size=2)[1] != 0:
            raise RuntimeError("Dobot suction is still active. Inspect the tool before starting.")

    def verified_pose(self, station):
        self.alarms()
        pose, joints = self.sample()
        station.check_pose(pose)
        station.check_joints(joints)
        if np.max(np.abs(station.inverse(pose) - joints)) > station.kinematic_tolerance:
            raise RuntimeError("Dobot actual joints disagree with the commissioned model")
        return pose

    def move(self, station, target, check):
        start = self.verified_pose(station)
        station.check_segment(start, target, check)
        if station.model_guard and math.dist(start, self.verified_pose(station)) > .15:
            raise RuntimeError("Robot pose changed during path verification")
        check()
        command = struct.pack("<B4f", 2, *target)  # MOVL_XYZ
        index, = struct.unpack("<Q", self.exchange(84, 3, command, size=8))
        deadline = time.monotonic() + station.timeout
        while time.monotonic() < deadline:
            check()
            current, = struct.unpack("<Q", self.exchange(246, size=8))
            pose = self.verified_pose(station)
            if current == index and math.dist(pose[:3], target[:3]) <= 0.8 and abs(pose[3] - target[3]) <= 0.2:
                return
            time.sleep(0.025)
        raise RuntimeError("Dobot did not complete the segment within the station limit")
