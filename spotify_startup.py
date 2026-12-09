"""Synchronize IoX profile installation and node registration."""
import logging
import threading
from copy import deepcopy

import udi_interface

LOGGER = udi_interface.LOGGER


class ProfileCompletionHandler(logging.Handler):
    def __init__(self, event):
        super().__init__(level=logging.INFO)
        self.event = event

    def emit(self, record):
        if record.getMessage() == "Profile installation finished":
            self.event.set()


class StartupSync:
    def __init__(self, poly):
        self.poly = poly
        self._lock = threading.Lock()
        self._pending = {}
        self.poly.subscribe(self.poly.ADDNODEDONE, self._node_added)

    def install_profile(self, timeout=30):
        event = threading.Event()
        handler = ProfileCompletionHandler(event)
        logger = logging.getLogger("udi_interface.interface")
        previous_level = logger.level
        logger.addHandler(handler)
        if logger.getEffectiveLevel() > logging.INFO:
            logger.setLevel(logging.INFO)
        try:
            self.poly.updateProfile()
            if not event.wait(timeout):
                raise TimeoutError("Timed out waiting for profile installation")
            LOGGER.info("Spotify Connect profile acknowledged")
        finally:
            logger.removeHandler(handler)
            logger.setLevel(previous_level)
            handler.close()

    def _node_added(self, result):
        if not isinstance(result, dict):
            return
        address = result.get("address")
        with self._lock:
            pending = self._pending.get(address)
            if pending is not None:
                pending["result"] = result
                pending["event"].set()

    def add_node(self, node, timeout=30):
        event = threading.Event()
        pending = {"event": event, "result": None}
        with self._lock:
            self._pending[node.address] = pending
        try:
            self.poly.addNode(node)
            if not event.wait(timeout):
                raise TimeoutError(f"Node registration timed out: {node.address}")
            result = pending["result"]
            if result.get("success") is False:
                raise RuntimeError(f"Node registration failed: {node.address}")
            node.drivers = deepcopy(type(node).drivers)
            LOGGER.info("Node registration acknowledged: %s (%s)", node.name, node.address)
            return node
        finally:
            with self._lock:
                self._pending.pop(node.address, None)

    def close(self):
        self.poly.unsubscribe(self.poly.ADDNODEDONE, self._node_added)
