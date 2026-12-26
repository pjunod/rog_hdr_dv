"""Stand-ins for Mutter's DisplayConfig and its drm-lease Wayland global.

FileDisplayConfig keeps the monitor state in a JSON file so a helper running
in another process (and killed there) and the fake compositor here share it.
It enforces Mutter's rules the helper depends on: a matching serial, every
connector present, a for-lease monitor left out of the desktop, one primary
monitor, a layout whose smallest x and y are 0 and whose monitors form one
connected group, no current mode for a monitor out of the desktop, and
per-monitor colour mode, RGB range and underscanning reset to their defaults
when Apply omits them. Modes are named WxH@R and laid out physically.

FakeCompositor serves wp_drm_lease_device_v1 on a real Unix socket. Its wire
encoding is written separately from the helper's, from the protocol XML. It
offers only connectors the current configuration marks for lease, as Mutter
does, and can end a lease on demand (cable unplug, VT switch).
"""
import array
import json
import os
import socket
import struct
import threading
import time

from dv_hdmi_lease import ConfigError


DEFAULTS = {"color-mode": 0, "rgb-range": 0, "underscanning": False}
STATE_NAMES = {"color-mode": "color-mode", "rgb-range": "rgb-range", "underscanning": "is-underscanning"}


def mode_size(mode):
    w, rest = mode.split("x")
    return int(w), int(rest.split("@")[0])


def rects_touch(a, b):
    ax0, ay0, ax1, ay1 = a
    bx0, by0, bx1, by1 = b
    return (((ax1 == bx0 or bx1 == ax0) and min(ay1, by1) > max(ay0, by0)) or
            ((ay1 == by0 or by1 == ay0) and min(ax1, bx1) > max(ax0, bx0)))


class FileDisplayConfig:
    def __init__(self, path):
        self.path = path

    @staticmethod
    def create(path, monitors, layout, settings=None):
        """monitors: {connector: [mode_id, ...]} (first mode current);
        layout: [[x, y, primary, [connector, ...]], ...]; settings:
        {connector: {"color-mode": u, "rgb-range": u, "underscanning": b}}."""
        state = {"serial": 1, "fail_apply": False, "applied": [],
                 "monitors": {c: {"modes": modes, "current": modes[0],
                                  "settings": dict(DEFAULTS, **(settings or {}).get(c, {}))}
                              for c, modes in monitors.items()},
                 "layout": [[x, y, 1.0, 0, primary, [[c, monitors[c][0]] for c in conns]]
                            for x, y, primary, conns in layout],
                 "for_lease": []}
        with open(path, "w") as out:
            json.dump(state, out)
        return FileDisplayConfig(path)

    def read(self):
        with open(self.path) as source:
            return json.load(source)

    def write(self, state):
        tmp = self.path + ".tmp"
        with open(tmp, "w") as out:
            json.dump(state, out)
        os.replace(tmp, self.path)

    def unplug(self, connector):
        state = self.read()
        state["monitors"].pop(connector, None)
        state["for_lease"] = [c for c in state["for_lease"] if c != connector]
        for lm in state["layout"]:
            lm[5] = [e for e in lm[5] if e[0] != connector]
        state["layout"] = [lm for lm in state["layout"] if lm[5]]
        state["serial"] += 1
        self.write(state)

    def get_current_state(self):
        state = self.read()
        monitors = []
        for conn, info in state["monitors"].items():
            # A monitor out of the desktop (for lease) has no current mode.
            enabled = any(e[0] == conn for lm in state["layout"] for e in lm[5])
            modes = [(m, *mode_size(m), 60.0, 1.0, [1.0], {"is-current": enabled and m == info["current"],
                                                            "is-preferred": m == info["modes"][0]})
                     for m in info["modes"]]
            props = {STATE_NAMES[k]: v for k, v in info["settings"].items()}
            props["is-for-lease"] = conn in state["for_lease"] and not state.get("hide_lease")
            monitors.append(((conn, "VND", conn + "-product", "serial-" + conn), modes, props))
        logical = [(x, y, scale, transform, primary,
                    [(c, "VND", c + "-product", "serial-" + c) for c, _ in entries], {})
                   for x, y, scale, transform, primary, entries in state["layout"]]
        return (state["serial"], monitors, logical, {})

    def apply(self, serial, logical_monitors, properties):
        state = self.read()
        if state["fail_apply"]:
            raise ConfigError("apply refused (test)")  # as MutterDisplayConfig does
        if serial != state["serial"]:
            raise RuntimeError("stale serial")
        lease = [spec[0] for spec in properties.get("monitors-for-lease", [])]
        used = [e[0] for lm in logical_monitors for e in lm[5]]
        for conn in used + lease:
            if conn not in state["monitors"]:
                raise RuntimeError(f"{conn} is not connected")
        if set(lease) & set(used):
            raise RuntimeError("monitors for lease must be disabled")
        if sum(1 for lm in logical_monitors if lm[4]) != 1:
            raise RuntimeError("exactly one primary monitor")
        for conn, mode in ((e[0], e[1]) for lm in logical_monitors for e in lm[5]):
            if mode not in state["monitors"][conn]["modes"]:
                raise RuntimeError(f"{conn} has no mode {mode}")
        if logical_monitors and (min(lm[0] for lm in logical_monitors) != 0 or
                                 min(lm[1] for lm in logical_monitors) != 0):
            raise RuntimeError("Logical monitors positions are offset")
        rects = []
        for lm in logical_monitors:
            w, h = mode_size(lm[5][0][1])
            rects.append((lm[0], lm[1], lm[0] + w, lm[1] + h))
        seen, todo = {0}, [0]
        while rects and todo:
            i = todo.pop()
            for j, other in enumerate(rects):
                if j not in seen and rects_touch(rects[i], other):
                    seen.add(j)
                    todo.append(j)
        if len(seen) != len(rects) and rects:
            raise RuntimeError("Logical monitors not adjacent")
        for lm in logical_monitors:
            for e in lm[5]:
                given = e[2] if len(e) > 2 else {}
                unknown = set(given) - set(DEFAULTS)
                if unknown:
                    raise RuntimeError(f"unknown monitor properties {unknown}")
                state["monitors"][e[0]]["settings"] = dict(DEFAULTS, **given)
                state["monitors"][e[0]]["current"] = e[1]
        state["layout"] = [list(lm[:5]) + [[[e[0], e[1]] for e in lm[5]]] for lm in logical_monitors]
        state["for_lease"] = lease
        state["serial"] += 1
        state["applied"].append({"layout": state["layout"], "for_lease": lease})
        answer_lost = state.pop("answer_lost", False)
        self.write(state)
        time.sleep(state.get("slow_apply", 0))  # applied, not yet answered
        if answer_lost:
            raise ConfigError("Timeout was reached (test)")


def _string(text):
    raw = text.encode() + b"\0"
    return struct.pack("<I", len(raw)) + raw + b"\0" * ((4 - len(raw) % 4) % 4)


class FakeCompositor:
    DEVICE_NAME = 9

    def __init__(self, socket_path, display):
        self.display = display
        self.server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.server.bind(socket_path)
        self.server.listen(4)
        self.lock = threading.Lock()
        self.clients = []
        self.leases = {}        # (client, lease id) -> connector
        self.granted = []
        self.ended = []
        self.refuse = False
        self.revoke_at_once = False   # send finished in the same write as lease_fd
        self.thread = threading.Thread(target=self.serve, daemon=True)
        self.thread.start()

    def close(self):
        self.server.close()
        with self.lock:
            for client in self.clients:
                client.close()

    def serve(self):
        while True:
            try:
                client, _ = self.server.accept()
            except OSError:
                return
            with self.lock:
                self.clients.append(client)
            threading.Thread(target=self.handle, args=(client,), daemon=True).start()

    def send(self, client, oid, opcode, body=b"", fd=None):
        msg = struct.pack("<II", oid, ((8 + len(body)) << 16) | opcode) + body
        anc = [(socket.SOL_SOCKET, socket.SCM_RIGHTS, array.array("i", [fd]))] if fd is not None else []
        with self.lock:
            client.sendmsg([msg], anc)

    def finish(self, connector):
        """End every lease of the connector, as Mutter does on unplug or VT switch."""
        for (client, lease), conn in list(self.leases.items()):
            if conn == connector:
                del self.leases[(client, lease)]
                self.ended.append(conn)
                try:
                    self.send(client, lease, 1)
                except OSError:
                    pass

    def handle(self, client):
        objects = {1: "display"}
        connectors = {}
        next_server_id = 0xff000000
        buf = b""
        while True:
            try:
                data = client.recv(4096)
            except OSError:
                data = b""
            if not data:
                for key in [k for k in self.leases if k[0] is client]:
                    self.ended.append(self.leases.pop(key))
                return
            buf += data
            while len(buf) >= 8:
                oid, word = struct.unpack_from("<II", buf)
                size, op = word >> 16, word & 0xffff
                if len(buf) < size:
                    break
                body, buf = buf[8:size], buf[size:]
                kind = objects.get(oid)
                if kind == "display" and op == 0:      # sync
                    cb = struct.unpack("<I", body)[0]
                    self.send(client, cb, 0, struct.pack("<I", 0))
                    self.send(client, 1, 1, struct.pack("<I", cb))
                elif kind == "display" and op == 1:    # get_registry
                    reg = struct.unpack("<I", body)[0]
                    objects[reg] = "registry"
                    self.send(client, reg, 0, struct.pack("<I", 1) + _string("wl_compositor") + struct.pack("<I", 6))
                    self.send(client, reg, 0, struct.pack("<I", self.DEVICE_NAME)
                              + _string("wp_drm_lease_device_v1") + struct.pack("<I", 1))
                elif kind == "registry" and op == 0:   # bind(name, interface, version, id)
                    name = struct.unpack_from("<I", body)[0]
                    length = struct.unpack_from("<I", body, 4)[0]
                    pos = 8 + length + (4 - length % 4) % 4
                    _version, new = struct.unpack_from("<II", body, pos)
                    assert name == self.DEVICE_NAME
                    objects[new] = "device"
                    null = os.open(os.devnull, os.O_RDONLY)
                    self.send(client, new, 0, fd=null)
                    os.close(null)
                    for conn in self.display.read()["for_lease"]:
                        cid = next_server_id
                        next_server_id += 1
                        objects[cid] = "connector"
                        connectors[cid] = conn
                        self.send(client, new, 1, struct.pack("<I", cid))
                        self.send(client, cid, 0, _string(conn))
                        self.send(client, cid, 1, _string("fake " + conn))
                        self.send(client, cid, 2, struct.pack("<I", 40 + len(connectors)))
                        self.send(client, cid, 3)
                    self.send(client, new, 2)
                elif kind == "device" and op == 0:     # create_lease_request
                    objects[struct.unpack("<I", body)[0]] = ["request", None]
                elif isinstance(kind, list) and op == 0:  # request_connector
                    kind[1] = connectors[struct.unpack("<I", body)[0]]
                elif isinstance(kind, list) and op == 1:  # submit
                    lease = struct.unpack("<I", body)[0]
                    objects[lease] = "lease"
                    conn = kind[1]
                    objects.pop(oid)
                    if self.refuse or conn not in self.display.read()["for_lease"]:
                        self.send(client, lease, 1)
                    else:
                        r, w = os.pipe()
                        self.leases[(client, lease)] = conn
                        self.granted.append(conn)
                        if self.revoke_at_once:
                            del self.leases[(client, lease)]
                            self.ended.append(conn)
                            msg = struct.pack("<II", lease, (8 << 16) | 0) + struct.pack("<II", lease, (8 << 16) | 1)
                            with self.lock:
                                client.sendmsg([msg], [(socket.SOL_SOCKET, socket.SCM_RIGHTS, array.array("i", [r]))])
                        else:
                            self.send(client, lease, 0, fd=r)
                        os.close(r)
                        os.close(w)
                elif kind == "lease" and op == 0:      # destroy
                    if (client, oid) in self.leases:
                        self.ended.append(self.leases.pop((client, oid)))
                    objects.pop(oid)
