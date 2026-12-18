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
EXTERNAL_SETTING = "DOBOT_VISION_INTERLOCK_FILE"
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


class PhysicalSafetyProvider:
    """Read an independent contact publisher. A path is never an approval."""

    def __init__(self, path):
        self.path = Path(path)

    def read(self, max_age, *, environment=None):
        if type(max_age) not in (float, int) or not 0 < max_age <= .5:
            raise RuntimeError("Station feedback is stale or has an invalid age limit")
        environment = os.environ if environment is None else environment
        gpio = configured_input(environment)
        external = environment.get(EXTERNAL_SETTING)
        if external and (gpio or Path(external) != self.path):
            raise RuntimeError("Physical safety provider differs from station configuration")
        if gpio and gpio[-1] != self.path:
            raise RuntimeError("GPIO feedback path differs from station configuration")
        with os.fdopen(os.open(self.path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW), "rb") as source:
            metadata = os.fstat(source.fileno())
            if not stat.S_ISREG(metadata.st_mode):
                raise RuntimeError("Invalid station feedback source")
            raw = source.read(1025)
        if len(raw) > 1024:
            raise RuntimeError("Station feedback exceeds the size limit")
        state = json.loads(raw)
        if not 0 <= time.time() - metadata.st_mtime <= max_age:
            raise RuntimeError("Station feedback is stale")
        if not isinstance(state, dict) or type(state.get("permit")) is not bool or "error" in state:
            raise RuntimeError("Station interlock is open or feedback is invalid")
        if gpio or state.get("provider") == PROVIDER or self.path.name.startswith("interlock-gpiochip"):
            if (not gpio or state.get("provider") != PROVIDER or state.get("gpio") != list(gpio[:3])
                    or type(state.get("level")) is not int or state["level"] not in (0, 1)
                    or state["permit"] != (state["level"] == int(gpio[2] == "high"))):
                raise RuntimeError("Invalid GPIO feedback identity or level")
        return state

    def require_closed(self, max_age):
        state = self.read(max_age)
        if not state["permit"]:
            raise RuntimeError("Station interlock is open or feedback is invalid")
        return state


def live_feedback_path(max_age):
    """Discover a configured publication for a draft, including an open contact."""
    try:
        gpio = configured_input()
        path = gpio[-1] if gpio else Path(os.environ.get(EXTERNAL_SETTING, ""))
        if path.is_absolute():
            PhysicalSafetyProvider(path).read(max_age)
            return str(path)
    except (OSError, ValueError, TypeError, RuntimeError):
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
