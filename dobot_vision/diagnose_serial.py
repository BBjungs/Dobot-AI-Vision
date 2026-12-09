"""Read-only Magician commissioning probe. Run with the backend serial disconnected."""
import argparse
import json
import statistics
import subprocess
import time

from .magician import Magician, ProtocolError, serial_device


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port")
    parser.add_argument("--duration", type=float, default=30, help="Seconds of continuous GetPose polling")
    args = parser.parse_args()
    if args.duration < 0:
        parser.error("--duration cannot be negative")

    def emit(**row):
        print(json.dumps(row, allow_nan=False), flush=True)

    try:
        port = serial_device(args.port)
        ownership = subprocess.run(["fuser", port], capture_output=True, check=False, text=True)
        if ownership.returncode != 1 or ownership.stdout.strip():
            raise RuntimeError(f"Cannot establish exclusive access to {port}: {ownership.stdout.strip()}")
        arm = Magician(port, read_only=True)
    except (OSError, RuntimeError) as error:
        emit(event="open", result="open_error", detail=str(error))
        return 2

    def test(label, read, retry_count=0):
        try:
            value = read()
            if label == "GetPose":
                tcp, joints = value
                value = {"tcp_xyz_mm_r_deg": tcp.tolist(), "joints_deg": joints.tolist()}
            elif isinstance(value, bytes):
                value = value.hex(" ")
        except ProtocolError:
            value = None
        row = arm.last_exchange.copy()
        emit(event="request", name=label, retry_count=retry_count, value=value, **row)
        return row

    try:
        emit(event="open", result="ok", serial=arm.serial_settings())
        def settling(retry, value):
            tcp = value[0].tolist() if value is not None else None
            emit(event="link_acquisition", retry_count=retry, tcp_xyz_mm_r_deg=tcp, **arm.last_exchange)
        try:
            arm.acquire_readback(settling)
        except ProtocolError as error:
            emit(event="link_acquisition_failed", detail=str(error))
        commands = (("DeviceName", arm.name), ("DeviceSerial", arm.device_serial),
                    ("FirmwareVersion", arm.version), ("GetPose", arm.sample),
                    ("AlarmStatus", lambda: arm.exchange(20, size=16)),
                    ("SuctionStatus", lambda: arm.exchange(62, size=2)))
        for label, read in commands:
            if test(label, read)["result"] != "ok":
                test(label, read, 1)
        started = time.monotonic()
        deadline = started + args.duration
        outcomes = []
        while time.monotonic() < deadline:
            timestamp = time.monotonic()
            outcomes.append(test("GetPose", arm.sample))
            time.sleep(max(0, .2 - (time.monotonic() - timestamp)))
        latencies = [row["elapsed_ms"] for row in outcomes if row["result"] == "ok"]
        emit(event="tcp_summary", duration_s=round(time.monotonic() - started, 2),
             requests=len(outcomes), valid_responses=len(latencies),
             success_rate=len(latencies) / len(outcomes) if outcomes else None,
             average_latency_ms=statistics.mean(latencies) if latencies else None,
             no_rx=sum(row["result"] == "no_rx" for row in outcomes),
             timeouts=sum(row["result"] in ("no_rx", "invalid_packet", "checksum_error", "unexpected_response")
                          for row in outcomes),
             invalid=sum(row["result"] in ("invalid_packet", "checksum_error", "parser_error", "unexpected_response")
                         for row in outcomes))
        return int(not latencies)
    finally:
        arm.close()


if __name__ == "__main__":
    raise SystemExit(main())
