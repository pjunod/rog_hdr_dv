#!/usr/bin/env python3
"""Lend one display output to a player through a DRM lease, then give it back.

    dv-hdmi-lease run --connector HDMI-A-1 -- mpv --vo=gpu-next \
        --gpu-context=drm --drm-lease-fd={lease_fd} movie.mkv
    dv-hdmi-lease restore
    dv-hdmi-lease status

GNOME's compositor (Mutter 48 or newer) leases a connector only while the
applied monitor configuration marks it for lease and leaves it out of the
desktop. It does not put the previous configuration back when the lease ends.
`run` therefore:

1. restores a configuration left by an earlier run that could not restore it
   (killed, or its restore failed);
2. saves the current configuration to $XDG_RUNTIME_DIR/dv-hdmi/restore.json;
3. applies a temporary configuration with the connector for lease and the
   rest of the desktop unchanged (the connector must not be the only monitor);
4. requests the lease over wp_drm_lease_device_v1 and starts the command with
   the lease descriptor ({lease_fd} in its arguments, DV_HDMI_LEASE_FD in its
   environment). The command is the only holder of the descriptor, and on
   Linux it receives SIGTERM if the helper dies, because the compositor
   revokes the lease when the helper's Wayland connection closes;
5. when the command exits, is killed, or the compositor ends the lease
   (cable unplugged, VT switch, configuration change), stops the command,
   ends the lease, and applies the saved configuration again (without
   monitors that are gone) while its own configuration is still in place;
   a newer configuration from the compositor or the user is kept. Then it
   removes the saved file. With --reset-command, a short second lease runs
   that command first, such as dv-hdmi-reset to clear the InfoFrame, format
   and depth the driver would otherwise keep applying under the desktop. When
   it cannot run (the display is gone, or a newer configuration is in place),
   it is kept and runs as soon as a run or restore finds the display.

If the helper itself is killed, the saved file remains and the next `run` or
`restore` applies it (and runs the reset command). A restore that fails keeps
the file and exits 75; after three refusals the file is dropped.

Exit status of `run`: the command's own status (128 + signal when it was
killed), 64 usage, 69 lease or configuration unavailable (nothing changed, or
changed and restored), 75 restore failed (saved file kept).
"""
import argparse
import array
import errno
import fcntl
import json
import os
import select
import shlex
import signal
import socket
import struct
import subprocess
import sys
import time

EX_USAGE = 64
EX_UNAVAILABLE = 69
EX_TEMPFAIL = 75

APPLY_TEMPORARY = 1


# --------------------------------------------------------------------------
# Wayland wire protocol: only what a drm-lease client needs.

DISPLAY_ID = 1

# (interface, opcode) -> event signature. u uint, i int, s string, o object,
# n new_id, h fd.
EVENTS = {
    "wl_display": ["ous", "u"],                 # error, delete_id
    "wl_registry": ["usu", "u"],                # global, global_remove
    "wl_callback": ["u"],                       # done
    "wp_drm_lease_device_v1": ["h", "n", "", ""],      # drm_fd, connector, done, released
    "wp_drm_lease_connector_v1": ["s", "s", "u", "", ""],  # name, description, connector_id, done, withdrawn
    "wp_drm_lease_request_v1": [],
    "wp_drm_lease_v1": ["h", ""],               # lease_fd, finished
}
NEW_ID_INTERFACE = {("wp_drm_lease_device_v1", 1): "wp_drm_lease_connector_v1"}


class WaylandError(Exception):
    pass


def pack_string(text):
    raw = text.encode() + b"\0"
    return struct.pack("=I", len(raw)) + raw + b"\0" * (-len(raw) % 4)


def pack_args(sig, args):
    out = b""
    fds = []
    for kind, value in zip(sig, args):
        if kind in "uon":
            out += struct.pack("=I", value)
        elif kind == "i":
            out += struct.pack("=i", value)
        elif kind == "s":
            out += pack_string(value)
        elif kind == "h":
            fds.append(value)
        else:
            raise ValueError(kind)
    return out, fds


def unpack_args(sig, body, fds):
    args = []
    pos = 0
    for kind in sig:
        if kind in "uon":
            args.append(struct.unpack_from("=I", body, pos)[0])
            pos += 4
        elif kind == "i":
            args.append(struct.unpack_from("=i", body, pos)[0])
            pos += 4
        elif kind == "s":
            size = struct.unpack_from("=I", body, pos)[0]
            pos += 4
            args.append(body[pos:pos + size - 1].decode(errors="replace") if size else None)
            pos += size + (-size % 4)
        elif kind == "h":
            if not fds:
                raise WaylandError("event announced a descriptor that did not arrive")
            args.append(fds.pop(0))
        else:
            raise ValueError(kind)
    return args


class Connection:
    """A blocking Wayland client connection with an explicit event queue."""

    def __init__(self, sock):
        self.sock = sock
        self.objects = {DISPLAY_ID: "wl_display"}
        self.next_id = 2
        self.buffer = b""
        self.fds = []
        self.queue = []

    @classmethod
    def connect(cls, environ=os.environ):
        name = environ.get("WAYLAND_DISPLAY") or "wayland-0"
        if not name.startswith("/"):
            runtime = environ.get("XDG_RUNTIME_DIR")
            if not runtime:
                raise WaylandError("XDG_RUNTIME_DIR is not set")
            name = os.path.join(runtime, name)
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            sock.connect(name)
        except OSError as exc:
            sock.close()
            raise WaylandError(f"cannot connect to {name}: {exc.strerror}") from exc
        return cls(sock)

    def fileno(self):
        return self.sock.fileno()

    def new_id(self, interface):
        oid = self.next_id
        self.next_id += 1
        self.objects[oid] = interface
        return oid

    def send(self, oid, opcode, sig, *args):
        body, fds = pack_args(sig, args)
        header = struct.pack("=II", oid, ((8 + len(body)) << 16) | opcode)
        ancillary = []
        if fds:
            ancillary = [(socket.SOL_SOCKET, socket.SCM_RIGHTS, array.array("i", fds))]
        self.sock.sendmsg([header + body], ancillary)

    def read(self, timeout):
        """Read once from the socket; False on timeout."""
        ready, _, _ = select.select([self.sock], [], [], timeout)
        if not ready:
            return False
        fdsize = array.array("i").itemsize
        data, ancillary, _, _ = self.sock.recvmsg(65536, socket.CMSG_SPACE(28 * fdsize))
        for level, kind, payload in ancillary:
            if level == socket.SOL_SOCKET and kind == socket.SCM_RIGHTS:
                got = array.array("i")
                got.frombytes(payload[:len(payload) - len(payload) % fdsize])
                self.fds.extend(got)
        if not data:
            raise WaylandError("the compositor closed the connection")
        self.buffer += data
        while len(self.buffer) >= 8:
            oid, word = struct.unpack_from("=II", self.buffer)
            size, opcode = word >> 16, word & 0xffff
            if size < 8 or len(self.buffer) < size:
                break
            body, self.buffer = self.buffer[8:size], self.buffer[size:]
            self.dispatch(oid, opcode, body)
        return True

    def dispatch(self, oid, opcode, body):
        interface = self.objects.get(oid)
        if interface is None:
            return  # an object we destroyed; its pending events are dropped
        sigs = EVENTS[interface]
        if opcode >= len(sigs):
            raise WaylandError(f"{interface}: unknown event {opcode}")
        args = unpack_args(sigs[opcode], body, self.fds)
        target = NEW_ID_INTERFACE.get((interface, opcode))
        if target:
            for kind, value in zip(sigs[opcode], args):
                if kind == "n":
                    self.objects[value] = target
        if interface == "wl_display" and opcode == 0:
            raise WaylandError(f"protocol error {args[1]} on object {args[0]}: {args[2]}")
        if interface == "wl_display" and opcode == 1:
            self.objects.pop(args[0], None)
            return
        self.queue.append((oid, interface, opcode, args))

    def roundtrip(self, timeout=5.0):
        callback = self.new_id("wl_callback")
        self.send(DISPLAY_ID, 0, "n", callback)
        deadline = time.monotonic() + timeout
        while True:
            for event in self.queue:
                if event[0] == callback:
                    self.queue.remove(event)
                    return
            left = deadline - time.monotonic()
            if left <= 0 or not self.read(left):
                raise WaylandError("the compositor did not answer")

    def take(self):
        events, self.queue = self.queue, []
        return events

    def close(self):
        for fd in self.fds:
            os.close(fd)
        self.fds = []
        self.sock.close()


class LeaseUnavailable(Exception):
    pass


def lease_devices(conn, timeout=5.0):
    """Bind every lease device; return {device_id: {"connectors": {...}}}."""
    registry = conn.new_id("wl_registry")
    conn.send(DISPLAY_ID, 1, "n", registry)
    conn.roundtrip(timeout)
    devices = {}
    for oid, interface, opcode, args in conn.take():
        if oid == registry and opcode == 0 and args[1] == "wp_drm_lease_device_v1":
            device = conn.new_id("wp_drm_lease_device_v1")
            conn.send(registry, 0, "usun", args[0], args[1], 1, device)
            devices[device] = {"connectors": {}, "done": False}
    if not devices:
        raise LeaseUnavailable("the compositor offers no DRM lease device")
    deadline = time.monotonic() + timeout
    while not all(d["done"] for d in devices.values()):
        conn.roundtrip(max(0.1, deadline - time.monotonic()))
        apply_device_events(conn, devices)
        if time.monotonic() > deadline:
            break
    return devices


def apply_device_events(conn, devices, keep=()):
    connectors = {cid: d for d in devices.values() for cid in d["connectors"]}
    leftover = []
    for event in conn.take():
        oid, interface, opcode, args = event
        if interface == "wp_drm_lease_device_v1" and oid in devices:
            if opcode == 0:
                os.close(args[0])  # a non-master descriptor we do not need
            elif opcode == 1:
                devices[oid]["connectors"][args[0]] = {"name": None, "id": None}
                connectors[args[0]] = devices[oid]
            elif opcode == 2:
                devices[oid]["done"] = True
        elif interface == "wp_drm_lease_connector_v1" and oid in connectors:
            entry = connectors[oid]["connectors"][oid]
            if opcode == 0:
                entry["name"] = args[0]
            elif opcode == 2:
                entry["id"] = args[0]
            elif opcode == 4:
                connectors[oid]["connectors"].pop(oid, None)
                conn.send(oid, 0, "")
                conn.objects.pop(oid, None)
        elif interface in keep:
            leftover.append(event)
    conn.queue = leftover + conn.queue


def find_connector(devices, name):
    for device, info in devices.items():
        for cid, entry in info["connectors"].items():
            if entry["name"] == name:
                return device, cid
    return None


def request_lease(conn, name, timeout=5.0):
    """Lease the named connector; return (lease_id, fd)."""
    deadline = time.monotonic() + timeout
    devices = lease_devices(conn, timeout)
    found = find_connector(devices, name)
    while not found and time.monotonic() < deadline:
        # Mutter announces a connector shortly after the configuration that
        # marks it for lease is applied.
        conn.read(min(0.25, max(0.0, deadline - time.monotonic())))
        apply_device_events(conn, devices)
        found = find_connector(devices, name)
    if not found:
        offered = sorted(e["name"] for d in devices.values() for e in d["connectors"].values() if e["name"])
        raise LeaseUnavailable(f"{name} is not offered for lease (offered: {', '.join(offered) or 'none'})")
    device, connector = found
    request = conn.new_id("wp_drm_lease_request_v1")
    conn.send(device, 0, "n", request)
    conn.send(request, 0, "o", connector)
    lease = conn.new_id("wp_drm_lease_v1")
    conn.send(request, 1, "n", lease)
    conn.objects.pop(request, None)  # submit destroys the request
    while True:
        events = conn.take()
        for i, (oid, interface, opcode, args) in enumerate(events):
            if oid != lease:
                continue
            if opcode == 0:
                # A finished in the same read still reaches wait().
                conn.queue = events[i + 1:] + conn.queue
                return lease, args[0]
            raise LeaseUnavailable(f"the compositor refused to lease {name}")
        left = deadline - time.monotonic()
        if left <= 0 or not conn.read(left):
            raise LeaseUnavailable(f"no answer to the lease request for {name}")


def lease_finished(conn, lease):
    finished = False
    keep = []
    for event in conn.take():
        if event[0] == lease and event[2] == 1:
            finished = True
        elif event[1] == "wp_drm_lease_v1":
            keep.append(event)
    conn.queue = keep
    return finished


def end_lease(conn, lease):
    try:
        conn.send(lease, 0, "")
        conn.objects.pop(lease, None)
        conn.roundtrip(2.0)
    except (OSError, WaylandError):
        pass


# --------------------------------------------------------------------------
# Mutter monitor configuration.

class ConfigError(Exception):
    pass


class MutterDisplayConfig:
    """org.gnome.Mutter.DisplayConfig on the session bus."""

    def __init__(self):
        from gi.repository import Gio, GLib  # noqa: PLC0415 (only on the target)
        self.GLib = GLib
        self.proxy = Gio.DBusProxy.new_for_bus_sync(
            Gio.BusType.SESSION, Gio.DBusProxyFlags.NONE, None,
            "org.gnome.Mutter.DisplayConfig", "/org/gnome/Mutter/DisplayConfig",
            "org.gnome.Mutter.DisplayConfig", None)

    def get_current_state(self):
        return self.proxy.call_sync("GetCurrentState", None, 0, -1, None).unpack()

    def apply(self, serial, logical_monitors, properties):
        GLib = self.GLib
        props = {}
        if "monitors-for-lease" in properties:
            props["monitors-for-lease"] = GLib.Variant("a(ssss)", properties["monitors-for-lease"])
        if "layout-mode" in properties:
            props["layout-mode"] = GLib.Variant("u", properties["layout-mode"])
        logical = [(x, y, scale, transform, primary,
                    [(e[0], e[1], {k: GLib.Variant(MONITOR_PROPERTIES[k], v)
                                   for k, v in (e[2] if len(e) > 2 else {}).items()})
                     for e in monitors])
                   for x, y, scale, transform, primary, monitors in logical_monitors]
        args = GLib.Variant("(uua(iiduba(ssa{sv}))a{sv})",
                            (serial, APPLY_TEMPORARY, logical, props))
        try:
            self.proxy.call_sync("ApplyMonitorsConfig", args, 0, -1, None)
        except GLib.Error as exc:
            raise ConfigError(exc.message) from exc


# Per-monitor settings Mutter resets to defaults when ApplyMonitorsConfig
# omits them: the property GetCurrentState reports -> the one Apply takes,
# and its D-Bus type.
STATE_TO_APPLY = {"color-mode": "color-mode", "rgb-range": "rgb-range",
                  "is-underscanning": "underscanning"}
MONITOR_PROPERTIES = {"color-mode": "u", "rgb-range": "u", "underscanning": "b"}
LAYOUT_PHYSICAL = 2


def describe(state):
    """Split a GetCurrentState answer into monitors and the desktop layout.

    Layout entries are [x, y, scale, transform, primary, [[connector, mode,
    settings], ...]]; settings keep each monitor's colour mode, RGB range and
    underscanning, which Apply would otherwise reset."""
    serial, monitors, logical_monitors, properties = state
    present = {}
    for spec, modes, props in monitors:
        current = next((m for m in modes if m[6].get("is-current")), None)
        preferred = next((m for m in modes if m[6].get("is-preferred")), None)
        mode = current or preferred
        settings = {STATE_TO_APPLY[k]: (bool(v) if MONITOR_PROPERTIES[STATE_TO_APPLY[k]] == "b" else int(v))
                    for k, v in props.items() if k in STATE_TO_APPLY}
        present[spec[0]] = {"spec": list(spec), "mode": mode[0] if mode else None,
                            "size": [mode[1], mode[2]] if mode else [0, 0],
                            "settings": settings, "for_lease": bool(props.get("is-for-lease"))}
    layout = []
    for x, y, scale, transform, primary, specs, _props in logical_monitors:
        entries = [[s[0], present[s[0]]["mode"], present[s[0]]["settings"]]
                   for s in specs if s[0] in present]
        if entries:
            layout.append([x, y, scale, transform, bool(primary), entries])
    props = {}
    if properties.get("supports-changing-layout-mode") and "layout-mode" in properties:
        props["layout-mode"] = int(properties["layout-mode"])
    geometry = {"layout-mode": int(properties.get("layout-mode", LAYOUT_PHYSICAL)),
                "sizes": {name: m["size"] for name, m in present.items()}}
    return serial, present, layout, props, geometry


def rect(lm, geometry):
    """A logical monitor's rectangle, as Mutter lays it out."""
    x, y, scale, transform, _primary, entries = lm
    w, h = geometry["sizes"].get(entries[0][0], [0, 0])
    if transform % 2:  # 90 and 270 degrees, flipped or not
        w, h = h, w
    if geometry["layout-mode"] != LAYOUT_PHYSICAL:
        w, h = round(w / scale), round(h / scale)
    return x, y, x + w, y + h


def adjacent(a, b):
    ax0, ay0, ax1, ay1 = a
    bx0, by0, bx1, by1 = b
    overlap_y = min(ay1, by1) - max(ay0, by0) > 0
    overlap_x = min(ax1, bx1) - max(ax0, bx0) > 0
    return ((ax1 == bx0 or bx1 == ax0) and overlap_y) or ((ay1 == by0 or by1 == ay0) and overlap_x)


def settle(kept, geometry):
    """Mutter's rules for a layout: the smallest x and y are 0, one monitor is
    primary, and the monitors form one connected group through shared edges.
    Returns the layout, or None when they do not."""
    if not kept:
        return kept
    dx = min(lm[0] for lm in kept)
    dy = min(lm[1] for lm in kept)
    for lm in kept:
        lm[0] -= dx
        lm[1] -= dy
    if not any(lm[4] for lm in kept):
        kept[0][4] = True
    return kept if connected([rect(lm, geometry) for lm in kept]) else None


def connected(rects):
    """Every rectangle reachable from the first through shared edges, as
    Mutter's is_connected_to_all requires."""
    seen, todo = {0}, [0]
    while todo:
        i = todo.pop()
        for j, other in enumerate(rects):
            if j not in seen and adjacent(rects[i], other):
                seen.add(j)
                todo.append(j)
    return len(seen) == len(rects)


def without(layout, keep):
    kept = []
    for x, y, scale, transform, primary, entries in layout:
        entries = [list(e) for e in entries if keep(e[0])]
        if entries:
            kept.append([x, y, scale, transform, primary, entries])
    return kept


def lease_layout(layout, connector, geometry):
    """The desktop without the connector, as Mutter accepts it."""
    kept = without(layout, lambda c: c != connector)
    if not kept:
        raise ConfigError(f"{connector} is the only desktop monitor; it cannot be lent")
    settled = settle(kept, geometry)
    if settled is None:
        raise ConfigError(f"without {connector} the other monitors do not touch; "
                          "move it to an edge of the desktop in Settings")
    return settled


def restorable_layout(layout, present, geometry):
    """The saved desktop without monitors that are no longer connected, or
    None when those that remain no longer touch."""
    return settle(without(layout, lambda c: c in present), geometry)


# --------------------------------------------------------------------------
# Saved state and the run.

def state_dir(environ=os.environ):
    runtime = environ.get("XDG_RUNTIME_DIR")
    if not runtime:
        raise ConfigError("XDG_RUNTIME_DIR is not set")
    path = os.path.join(runtime, "dv-hdmi")
    os.makedirs(path, mode=0o700, exist_ok=True)
    return path


class Lock:
    """One run or restore at a time; held for a run's whole life."""

    def __init__(self, directory):
        self.fd = os.open(os.path.join(directory, "lock"), os.O_RDWR | os.O_CREAT | os.O_CLOEXEC, 0o600)

    def acquire(self, wait):
        try:
            fcntl.flock(self.fd, fcntl.LOCK_EX | (0 if wait else fcntl.LOCK_NB))
            return True
        except OSError as exc:
            if exc.errno in (errno.EWOULDBLOCK, errno.EAGAIN):
                return False
            raise


def save_state(directory, record):
    path = os.path.join(directory, "restore.json")
    tmp = path + ".tmp"
    with open(tmp, "w") as out:
        json.dump(record, out)
        out.flush()
        os.fsync(out.fileno())
    os.replace(tmp, path)


def load_state(directory):
    try:
        with open(os.path.join(directory, "restore.json")) as source:
            return json.load(source)
    except FileNotFoundError:
        return None


def drop_state(directory):
    try:
        os.unlink(os.path.join(directory, "restore.json"))
    except FileNotFoundError:
        pass


RESTORE_ATTEMPTS = 3


def restore(display, directory, log, connect=None):
    """Apply a saved configuration; True when nothing is left to restore.

    Only while the configuration this helper applied is still in place (the
    connector marked for lease). Once the compositor or the user has applied
    another one (Settings, a hotplug, an unplug), that newer configuration
    stands and the saved one is dropped. Before restoring, a saved reset
    command runs on a short second lease of the connector (see
    dv_hdmi_reset.c). A configuration Mutter refuses three times is dropped.

    A reset that could not run stays saved without a layout, because the
    driver would apply the player's output settings to the desktop for as long
    as it is loaded: see pending_reset()."""
    record = load_state(directory)
    if record is None:
        return True
    if record.get("layout") is None:
        return pending_reset(display, directory, log, connect, record)
    owed = bool(record.get("reset_command")) and connect is not None
    newer = False
    try:
        serial, present, _layout, _props, geometry = describe(display.get_current_state())
        tv = present.get(record["connector"])
        if tv is None or not tv["for_lease"]:
            newer = True
            log("dv-hdmi-lease: the monitor configuration changed since the lease began; keeping the new one")
        else:
            if owed:
                owed = not reset(connect, record["connector"], record["reset_command"], log)
                serial = display.get_current_state()[0]
            saved = record["layout"]
            names = {e[0] for lm in saved for e in lm[5]}
            if names <= set(present):
                # Mutter accepted this layout before the lease; the leased
                # monitor's current mode would misstate its size now.
                layout = saved
            else:
                sizes = dict(geometry["sizes"], **record.get("sizes", {}))
                layout = restorable_layout(saved, present, dict(geometry, sizes=sizes))
            if layout is None:
                log("dv-hdmi-lease: the saved monitors that remain do not touch; "
                    "leaving the configuration to the compositor")
            elif layout:
                display.apply(serial, layout, record.get("properties", {}))
            else:
                log("dv-hdmi-lease: no saved monitor is connected; leaving the configuration to the compositor")
    except Exception as exc:  # noqa: BLE001 (any failure keeps the saved file)
        record["failures"] = record.get("failures", 0) + 1
        if record["failures"] >= RESTORE_ATTEMPTS:
            drop_state(directory)
            log(f"dv-hdmi-lease: restore failed {record['failures']} times ({exc}); "
                "giving up, set the monitors in Settings")
        else:
            save_state(directory, record)
            log(f"dv-hdmi-lease: restore failed, configuration kept for the next start: {exc}")
        return False
    if not owed:
        drop_state(directory)
        log("dv-hdmi-lease: monitor configuration restored")
        return True
    record = {"version": 2, "connector": record["connector"], "layout": None,
              "reset_command": record["reset_command"],
              "resets_failed": record.get("resets_failed", 0) + (0 if newer else 1)}
    if record["resets_failed"] >= RESTORE_ATTEMPTS:
        drop_state(directory)
        log(f"dv-hdmi-lease: the reset of {record['connector']} failed {record['resets_failed']} times; giving up. "
            "If the display shows wrong colours or nothing, restart the computer")
        return True
    save_state(directory, record)
    if newer:
        # Nothing has tried the reset yet: do it now if the display is here.
        return pending_reset(display, directory, log, connect, record)
    log(f"dv-hdmi-lease: the reset of {record['connector']} is still to do; the next start tries again")
    return True


def pending_reset(display, directory, log, connect, record):
    """Run a reset an earlier restore could not, under today's configuration.

    The connector is lent for a moment and the current configuration put back,
    through the same saved file as a run, so an interruption is recovered like
    one. An unplugged display, or one that cannot be lent, keeps the reset for
    a later start. True unless putting the configuration back failed."""
    connector = record["connector"]
    if connect is None:
        return True
    try:
        serial, present, layout, props, geometry = describe(display.get_current_state())
        if connector not in present:
            log(f"dv-hdmi-lease: {connector} is not connected; its reset waits for the next start with it")
            return True
        leased = lease_layout(layout, connector, geometry)
        save_state(directory, dict(record, layout=layout, properties=props, sizes=geometry["sizes"]))
        display.apply(serial, leased, dict(props, **{"monitors-for-lease": [tuple(present[connector]["spec"])]}))
    except Exception as exc:  # noqa: BLE001 (nothing was applied: keep only the reset)
        save_state(directory, record)
        log(f"dv-hdmi-lease: the reset of {connector} waits: {exc}")
        return True
    return restore(display, directory, log, connect)


def reset(connect, connector, command, log, timeout=10.0):
    """Run command with a fresh lease of the connector; True on success."""
    try:
        conn = connect()
    except WaylandError as exc:
        log(f"dv-hdmi-lease: reset skipped: {exc}")
        return False
    lease = None
    try:
        lease, fd = request_lease(conn, connector, timeout)
        argv = [a.replace("{lease_fd}", str(fd)) for a in command]
        try:
            done = subprocess.run(argv, pass_fds=(fd,), timeout=timeout,
                                  env=dict(os.environ, DV_HDMI_LEASE_FD=str(fd)))
        finally:
            os.close(fd)
        if done.returncode:
            log(f"dv-hdmi-lease: reset command exited {done.returncode}")
        return done.returncode == 0
    except (LeaseUnavailable, WaylandError, OSError, subprocess.SubprocessError) as exc:
        log(f"dv-hdmi-lease: reset failed: {exc}")
        return False
    finally:
        if lease is not None:
            end_lease(conn, lease)
        conn.close()


class Stop(Exception):
    pass


STOP_SIGNALS = (signal.SIGTERM, signal.SIGINT, signal.SIGHUP)


def child_setup(mask):
    """In the forked command: restore the signal mask and, on Linux, ask for
    SIGTERM when the helper dies, because the compositor revokes the lease
    as soon as the helper's Wayland connection closes. Everything that loads
    code is done here, in the parent, before the fork."""
    parent = os.getpid()
    prctl = None
    if sys.platform.startswith("linux"):
        import ctypes  # noqa: PLC0415
        prctl = ctypes.CDLL(None, use_errno=True).prctl

    def setup():
        signal.pthread_sigmask(signal.SIG_SETMASK, mask)
        if prctl is not None:
            prctl(1, signal.SIGTERM, 0, 0, 0)  # PR_SET_PDEATHSIG
            if os.getppid() != parent:
                os._exit(128 + signal.SIGTERM)  # the helper is already gone
    return setup


def run(args, display, connect=Connection.connect, log=lambda m: print(m, file=sys.stderr)):
    directory = state_dir()
    lock = Lock(directory)
    if not lock.acquire(wait=False):
        log("dv-hdmi-lease: another run holds the output")
        return EX_UNAVAILABLE
    if not restore(display, directory, log, connect):
        return EX_TEMPFAIL

    serial, present, layout, props, geometry = describe(display.get_current_state())
    tv = present.get(args.connector)
    if tv is None:
        log(f"dv-hdmi-lease: {args.connector} is not connected")
        return EX_UNAVAILABLE
    try:
        leased = lease_layout(layout, args.connector, geometry)
    except ConfigError as exc:
        log(f"dv-hdmi-lease: {exc}")
        return EX_UNAVAILABLE

    # A reset still owed from an earlier run (its display was away) is this
    # run's to do as well, and stays owed if this run changes nothing.
    pending = load_state(directory)
    reset_command = shlex.split(args.reset_command) if args.reset_command else None
    if pending is not None and pending["connector"] == args.connector:
        reset_command = reset_command or pending["reset_command"]
    save_state(directory, {"version": 2, "connector": args.connector, "pid": os.getpid(),
                           "layout": layout, "properties": props, "sizes": geometry["sizes"],
                           "reset_command": reset_command})
    status = EX_UNAVAILABLE
    stop = {"signal": None, "armed": True}

    def on_signal(signo, _frame):
        # Only the first signal interrupts; later ones arrive while stopping.
        if stop["signal"] is None:
            stop["signal"] = signo
        if stop["armed"]:
            stop["armed"] = False
            raise Stop()

    previous = {s: signal.signal(s, on_signal) for s in STOP_SIGNALS}
    conn = None
    lease = None
    child = None
    applied = False
    try:
        display.apply(serial, leased, dict(props, **{"monitors-for-lease": [tuple(tv["spec"])]}))
        applied = True
        conn = connect()
        lease, fd = request_lease(conn, args.connector, args.timeout)
        command = [a.replace("{lease_fd}", str(fd)) for a in args.command]
        env = dict(os.environ, DV_HDMI_LEASE_FD=str(fd))
        # No signal may land between fork and recording the child.
        mask = signal.pthread_sigmask(signal.SIG_BLOCK, STOP_SIGNALS)
        try:
            child = subprocess.Popen(command, pass_fds=(fd,), env=env, preexec_fn=child_setup(mask))
        finally:
            os.close(fd)
            signal.pthread_sigmask(signal.SIG_SETMASK, mask)
        status = wait(child, conn, lease, log)
    except Stop:
        log(f"dv-hdmi-lease: stopped by signal {stop['signal']}")
        status = 128 + stop["signal"]
    except (LeaseUnavailable, WaylandError, ConfigError, OSError) as exc:
        log(f"dv-hdmi-lease: {exc}")
    finally:
        stop["armed"] = False
        if child is not None and child.returncode is None:
            status = stop_child(child, signal.SIGTERM)
        if conn is not None:
            if lease is not None:
                end_lease(conn, lease)  # before the configuration changes
            conn.close()
        if not applied:
            # Mutter refused the lease configuration; nothing changed.
            drop_state(directory) if pending is None else save_state(directory, pending)
        elif not restore(display, directory, log, connect):
            status = EX_TEMPFAIL
        # Only now: until here a further signal must not interrupt the restore.
        for signo, handler in previous.items():
            signal.signal(signo, handler)
    return status


def exit_status(code):
    return 128 - code if code < 0 else code


def stop_child(child, signo, grace=3.0):
    if child.poll() is None:
        child.send_signal(signo)
        try:
            child.wait(grace)
        except subprocess.TimeoutExpired:
            child.kill()
            child.wait()
    return exit_status(child.returncode)


def wait(child, conn, lease, log):
    while True:
        if lease_finished(conn, lease):
            log("dv-hdmi-lease: the compositor ended the lease; stopping the command")
            return stop_child(child, signal.SIGTERM)
        code = child.poll()
        if code is not None:
            return exit_status(code)
        try:
            conn.read(0.2)
        except WaylandError as exc:
            log(f"dv-hdmi-lease: {exc}; stopping the command")
            return stop_child(child, signal.SIGTERM)


def status(display, connect=Connection.connect):
    report = {"saved_configuration": False, "lease_devices": []}
    try:
        record = load_state(state_dir()) or {}
        report["saved_configuration"] = record.get("layout") is not None
        report["reset_pending"] = bool(record.get("reset_command"))
    except ConfigError:
        pass
    try:
        conn = connect()
        try:
            for info in lease_devices(conn).values():
                report["lease_devices"].append(sorted(
                    e["name"] for e in info["connectors"].values() if e["name"]))
        finally:
            conn.close()
    except (LeaseUnavailable, WaylandError) as exc:
        report["lease_error"] = str(exc)
    if display is not None:
        try:
            _serial, present, layout, _props, _geometry = describe(display.get_current_state())
            desktop = {e[0] for lm in layout for e in lm[5]}
            report["monitors"] = {name: {"desktop": name in desktop, "for_lease": m["for_lease"]}
                                  for name, m in sorted(present.items())}
        except Exception as exc:  # noqa: BLE001
            report["display_config_error"] = str(exc)
    print(json.dumps(report, sort_keys=True))
    return 0


def main(argv=None, display=None, connect=Connection.connect):
    parser = argparse.ArgumentParser(prog="dv-hdmi-lease", description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="action", required=True)
    p_run = sub.add_parser("run", help="lease a connector to a command, then restore the desktop")
    p_run.add_argument("--connector", required=True, help="DRM connector name, such as HDMI-A-1")
    p_run.add_argument("--timeout", type=float, default=5.0, help="seconds to wait for the lease")
    p_run.add_argument("--reset-command", metavar="CMD",
                       help="command run with a second lease after the player ({lease_fd} is replaced), "
                            "such as 'dv-hdmi-reset {lease_fd}' to clear the player's output settings")
    p_run.add_argument("command", nargs=argparse.REMAINDER)
    sub.add_parser("restore", help="apply a configuration an earlier run left saved")
    sub.add_parser("status", help="print lease devices, connectors and saved state as JSON")
    args = parser.parse_args(argv)
    if args.action == "run":
        if args.command[:1] == ["--"]:
            args.command = args.command[1:]
        if not args.command:
            parser.print_usage(sys.stderr)
            return EX_USAGE
    try:
        if display is None and args.action != "status":
            display = MutterDisplayConfig()
        elif display is None:
            try:
                display = MutterDisplayConfig()
            except Exception:  # noqa: BLE001 (status reports what it can)
                display = None
        if args.action == "run":
            return run(args, display, connect)
        if args.action == "restore":
            directory = state_dir()
            lock = Lock(directory)
            if not lock.acquire(wait=False):
                return 0  # a live run owns the saved configuration
            return 0 if restore(display, directory, lambda m: print(m, file=sys.stderr), connect) else EX_TEMPFAIL
        return status(display, connect)
    except ConfigError as exc:
        print(f"dv-hdmi-lease: {exc}", file=sys.stderr)
        return EX_UNAVAILABLE
    except Stop:
        return 128 + signal.SIGTERM


if __name__ == "__main__":
    sys.exit(main())
