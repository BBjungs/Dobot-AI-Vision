"""Read the installed interlock input and publish a short-lived hardware permit."""
import ctypes as C
import json
import logging
import os
from pathlib import Path
import re
import signal
import stat
from threading import Event
import time

from .auth import atomic_write


SETTING = "DOBOT_VISION_INTERLOCK_GPIO"
POLL_INTERVAL_S = .05
PROVIDER = "libgpiod-input"


def configured_input(environment=None):
    environment = os.environ if environment is None else environment
    setting = environment.get(SETTING)
    if not setting:
        return None
    match = re.fullmatch(r"(/dev/gpiochip[0-9]+):([0-9]{1,5}):(high|low)", setting)
    runtime = Path(environment.get("RUNTIME_DIRECTORY", ""))
    if not match or not runtime.is_absolute():
        raise ValueError(f"{SETTING} requires /dev/gpiochipN:offset:high|low and a systemd runtime directory")
    chip, offset, active = match.groups()
    return chip, int(offset), active, runtime / f"interlock-{Path(chip).name}-{int(offset)}-{active}.json"


def live_feedback_path(max_age):
    """Resolve only a recent hardware publication from the configured input."""
    try:
        configured = configured_input()
        if configured is None or not 0 < max_age <= .5:
            return None
        chip, offset, active, path = configured
        with os.fdopen(os.open(path, os.O_RDONLY | os.O_NONBLOCK), "rb") as reader:
            metadata = os.fstat(reader.fileno())
            if not stat.S_ISREG(metadata.st_mode):
                return None
            raw = reader.read(1025)
        if len(raw) > 1024:
            return None
        state = json.loads(raw)
        if (0 <= time.time() - metadata.st_mtime <= max_age and isinstance(state, dict)
                and state.get("provider") == PROVIDER and state.get("gpio") == [chip, offset, active]
                and type(state.get("permit")) is bool and "error" not in state):
            return str(path)
    except (OSError, ValueError, TypeError):
        pass
    return None


class GPIOInput:
    """libgpiod v1 ABI supported by libgpiod.so.2 on the target Jetson."""

    def __init__(self, path, offset):
        library = C.CDLL("libgpiod.so.2", use_errno=True)
        for name, result, args in (
            ("gpiod_chip_open", C.c_void_p, (C.c_char_p,)),
            ("gpiod_chip_close", None, (C.c_void_p,)),
            ("gpiod_chip_get_line", C.c_void_p, (C.c_void_p, C.c_uint)),
            ("gpiod_line_request_input", C.c_int, (C.c_void_p, C.c_char_p)),
            ("gpiod_line_get_value", C.c_int, (C.c_void_p,)),
        ):
            symbol = getattr(library, name)
            symbol.restype, symbol.argtypes = result, args
        self.library = library
        self.chip = library.gpiod_chip_open(os.fsencode(path))
        if not self.chip:
            raise OSError(C.get_errno(), f"Unable to open {path}")
        try:
            self.line = library.gpiod_chip_get_line(self.chip, offset)
            if not self.line or library.gpiod_line_request_input(self.line, b"dobot-safety-interlock") != 0:
                raise OSError(C.get_errno(), f"Unable to request {path} line {offset} as input")
        except BaseException:
            self.close()
            raise

    def read(self):
        level = self.library.gpiod_line_get_value(self.line)
        if level not in (0, 1):
            raise OSError(C.get_errno(), "Unable to read the physical interlock input")
        return level

    def close(self):
        self.library.gpiod_chip_close(self.chip)


def publish_once(path, gpio, read):
    """Write permit only after a valid hardware read and revoke it on read failure."""
    state = {"provider": PROVIDER, "gpio": list(gpio)}
    try:
        started = time.monotonic()
        level = read()
        if type(level) is not int or level not in (0, 1):
            raise OSError("Invalid interlock input level")
        if time.monotonic() - started > POLL_INTERVAL_S:
            raise OSError("Interlock GPIO read exceeded the polling interval")
        state["level"] = level
        state["permit"] = level == (1 if gpio[2] == "high" else 0)
    except OSError as error:
        state.update(permit=False, error=str(error))
    atomic_write(path, json.dumps(state))
    return "error" not in state


def main():
    logging.basicConfig(level=logging.INFO)
    configured = configured_input()
    if configured is None:
        raise SystemExit(f"No operator-confirmed {SETTING} mapping")
    chip, offset, active, path = configured
    stop = Event()
    for signum in (signal.SIGINT, signal.SIGTERM):
        signal.signal(signum, lambda *_: stop.set())
    path.unlink(missing_ok=True)
    gpio = None
    try:
        while not stop.is_set():
            try:
                if gpio is None:
                    gpio = GPIOInput(chip, offset)
                if not publish_once(path, (chip, offset, active), gpio.read):
                    gpio.close()
                    gpio = None
            except OSError as error:
                path.unlink(missing_ok=True)
                logging.warning("Interlock input unavailable: %s", error)
            stop.wait(POLL_INTERVAL_S if gpio is not None else .5)
    finally:
        path.unlink(missing_ok=True)
        if gpio is not None:
            gpio.close()


if __name__ == "__main__":
    main()
