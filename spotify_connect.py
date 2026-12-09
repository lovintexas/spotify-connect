#!/usr/bin/env python3
"""IoX Spotify Connect controller for a separately managed Soloist player.

No Spotify credentials or audio sockets are accessed by this plugin.
"""
import json
import os
import subprocess
import threading
import time
from pathlib import Path

import udi_interface
from spotify_startup import StartupSync

LOGGER = udi_interface.LOGGER
VERSION = "0.1.0"

# Can be overridden through plugin custom parameters.
DEFAULT_SOLOIST = "/home/admin/spotify-soloist/runtime/soloist"
DEFAULT_LOADER = "/home/admin/spotify-soloist/runtime/lib/ld-linux-x86-64.so.2"
DEFAULT_LIBDIR = "/home/admin/spotify-soloist/runtime/lib"
DEFAULT_WS = "127.0.0.1:8771"


def value_at(data, *path):
    for key in path:
        if not isinstance(data, dict):
            return None
        data = data.get(key)
    return data


class SoloistClient:
    def __init__(self):
        self.binary = DEFAULT_SOLOIST
        self.loader = DEFAULT_LOADER
        self.libdir = DEFAULT_LIBDIR
        self.ws = DEFAULT_WS

    def configure(self, params):
        self.binary = str(params.get("soloist_binary") or DEFAULT_SOLOIST)
        self.loader = str(params.get("soloist_loader") or DEFAULT_LOADER)
        self.libdir = str(params.get("soloist_libdir") or DEFAULT_LIBDIR)
        self.ws = str(params.get("soloist_ws") or DEFAULT_WS)
        # Avoid accidentally connecting to a non-local service.
        if not (self.ws.startswith("127.0.0.1:") or self.ws.startswith("localhost:")):
            raise ValueError("soloist_ws must use localhost or 127.0.0.1")

    def call(self, *args, timeout=4):
        binary = Path(self.binary)
        loader = Path(self.loader)
        if not binary.is_file() or not loader.is_file():
            raise FileNotFoundError("Soloist binary or Linux loader missing; see README")
        cmd = [str(loader), "--library-path", self.libdir,
               str(binary), "ctl", *[str(x) for x in args], "--ws", self.ws]
        # No shell and no access to Soloist credential directories.
        result = subprocess.run(cmd, capture_output=True, text=True,
                                timeout=timeout, check=False,
                                env={**os.environ, "HOME": "/tmp"})
        if result.returncode:
            raise RuntimeError((result.stderr or result.stdout).strip()[:400]
                               or f"Soloist exited {result.returncode}")
        return result.stdout

    def now(self):
        return json.loads(self.call("now", "--json"))


class SpotifyController(udi_interface.Node):
    id = "spotifyctrl"
    drivers = [
        {"driver": "ST", "value": 0, "uom": 2},      # Soloist reachable: 0/1
        {"driver": "GV1", "value": 0, "uom": 25},     # playback: stopped=0, paused=1, playing=2
        {"driver": "GV2", "value": 0, "uom": 51},     # volume %
        {"driver": "GV3", "value": 0, "uom": 2},      # active: 0/1
        {"driver": "GV4", "value": 0, "uom": 2},      # shuffle: 0/1
        {"driver": "GV5", "value": 0, "uom": 25},     # repeat: off=0, context=1, track=2
        {"driver": "GV6", "value": 0, "uom": 45},     # position seconds
        {"driver": "GV7", "value": 0, "uom": 45},     # duration seconds
    ]

    def __init__(self, poly):
        super().__init__(poly, "controller", "spotifyctrl", "Spotify Connect")
        self.poly = poly
        self.client = SoloistClient()
        self.lock = threading.RLock()
        self.last_metadata = {}
        self._last_error = None
        self._last_log = 0

    def configure(self, params):
        with self.lock:
            self.client.configure(params or {})

    def _driver(self, key, value):
        self.setDriver(key, value, report=True)

    def poll(self, *_):
        with self.lock:
            try:
                data = self.client.now()
                status = str(data.get("status") or "").lower()
                playback = 2 if status == "playing" else 1 if status == "paused" else 0
                item = data.get("item") or {}
                options = data.get("options") or {}
                repeat = {"off": 0, "context": 1, "track": 2}.get(options.get("repeat"), 0)
                pos_ms = value_at(data, "position", "position_ms") or 0
                duration_ms = value_at(item, "playback", "duration_ms") or 0
                self._driver("ST", 1)
                self._driver("GV1", playback)
                self._driver("GV2", max(0, min(100, int(data.get("volume") or 0))))
                self._driver("GV3", int(bool(data.get("is_active"))))
                self._driver("GV4", int(bool(options.get("shuffle"))))
                self._driver("GV5", repeat)
                self._driver("GV6", int(pos_ms) // 1000)
                self._driver("GV7", int(duration_ms) // 1000)
                artists = []
                for creator in item.get("creators") or []:
                    name = value_at(creator, "entity", "decorations", "identity", "name")
                    if name:
                        artists.append(name)
                self.last_metadata = {
                    "title": value_at(item, "decorations", "identity", "name") or "",
                    "artist": ", ".join(artists),
                    "album": value_at(item, "parent", "entity", "decorations", "identity", "name") or "",
                    "context": value_at(data, "context", "decorations", "identity", "name") or "",
                    "track_uri": item.get("uri") or "",
                    "status": status,
                }
                self._last_error = None
            except Exception as exc:
                self._driver("ST", 0)
                self._driver("GV1", 0)
                now = time.monotonic()
                if str(exc) != self._last_error or now - self._last_log > 60:
                    LOGGER.warning("Soloist unavailable: %s", exc)
                    self._last_error = str(exc)
                    self._last_log = now

    def _command(self, *args):
        with self.lock:
            try:
                self.client.call(*args)
            except Exception:
                LOGGER.exception("Soloist command failed: %s", args[0])
            self.poll()

    def play(self, command): self._command("play")
    def pause(self, command): self._command("pause")
    def next(self, command): self._command("next")
    def previous(self, command): self._command("prev")
    def activate(self, command): self._command("activate")
    def deactivate(self, command): self._command("deactivate")

    def volume(self, command):
        self._command("volume", max(0, min(100, int(command.get("value", 0)))))

    def seek(self, command):
        self._command("seek", max(0, int(command.get("value", 0))) * 1000)

    def shuffle(self, command):
        self._command("shuffle", "on" if int(command.get("value", 0)) else "off")

    def repeat(self, command):
        mode = {0: "off", 1: "context", 2: "track"}.get(int(command.get("value", 0)), "off")
        self._command("repeat", mode)

    commands = {
        "PLAY": play, "PAUSE": pause, "NEXT": next, "PREV": previous,
        "ACTIVATE": activate, "DEACTIVATE": deactivate,
        "VOLUME": volume, "SEEK": seek, "SHUFFLE": shuffle, "REPEAT": repeat,
        "QUERY": poll,
    }


def main():
    poly = None
    startup = None
    controller = None
    config_ready = threading.Event()
    pending_params = {}

    def on_params(params):
        nonlocal pending_params
        pending_params = dict(params or {})
        if controller is not None:
            try:
                controller.configure(pending_params)
            except Exception:
                LOGGER.exception("Invalid Spotify Connect configuration")

    def on_config_done():
        config_ready.set()

    def on_stop():
        if poly is not None:
            poly.stop()

    def on_poll(pollflag):
        if controller is not None:
            controller.poll()

    try:
        poly = udi_interface.Interface([])
        poly.start(VERSION)
        poly.subscribe(poly.CUSTOMPARAMS, on_params)
        poly.subscribe(poly.CONFIGDONE, on_config_done)
        poly.subscribe(poly.STOP, on_stop)
        poly.subscribe(poly.POLL, on_poll)
        poly.ready()
        if not config_ready.wait(30):
            raise TimeoutError("Initial plugin configuration timed out")
        startup = StartupSync(poly)
        startup.install_profile()
        controller = SpotifyController(poly)
        controller.configure(pending_params)
        startup.add_node(controller)
        controller.poll()
        poly.runForever()
    except (KeyboardInterrupt, SystemExit):
        pass
    except Exception:
        LOGGER.exception("Spotify Connect startup failed")
    finally:
        if startup is not None:
            startup.close()


if __name__ == "__main__":
    main()
