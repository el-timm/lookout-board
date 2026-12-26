"""Which RTL-SDR dongles are plugged in, by USB serial.

An antenna is passive metal: no software can see it or tell a VHF whip from
a UHF one. What the board can see is the dongle, so everything in the
receivers section is keyed on the dongle's USB serial. librtlsdr is loaded
through ctypes (no pip dependency, the same shared library readsb and
AIS-catcher link against) and asked only for the USB string descriptors,
which does not open the tuner, so the scan is safe to run every few seconds
while a decoder owns the device.

Dongles commonly ship with the same serial, 00000001. The scan reports such
duplicates so the manager can refuse to guess which is which; the fix is
`scripts/label-dongles.sh`, run once per dongle.
"""

from __future__ import annotations

import ctypes
import ctypes.util
import logging
import sys
from dataclasses import dataclass, field

log = logging.getLogger(__name__)

LIBRARY_CANDIDATES = (
    ctypes.util.find_library("rtlsdr"),
    "/opt/homebrew/lib/librtlsdr.dylib",
    "/usr/local/lib/librtlsdr.dylib",
    "librtlsdr.so.2",
    "librtlsdr.so.0",
)
INSTALL_HINT = "brew install librtlsdr" if sys.platform == "darwin" else "sudo apt install rtl-sdr"


@dataclass
class Device:
    index: int
    serial: str
    name: str
    manufacturer: str = ""
    product: str = ""


@dataclass
class Scan:
    devices: list[Device] = field(default_factory=list)
    duplicates: list[str] = field(default_factory=list)
    library_found: bool = False
    hint: str = INSTALL_HINT
    path: str | None = None

    def by_serial(self, serial: str) -> list[Device]:
        return [d for d in self.devices if d.serial == serial]


_lib = None
_lib_path: str | None = None
_lib_tried = False


def _load():
    """The librtlsdr handle, loaded once; None when no candidate loads."""
    global _lib, _lib_path, _lib_tried
    if _lib_tried:
        return _lib
    _lib_tried = True
    for cand in LIBRARY_CANDIDATES:
        if not cand:
            continue
        try:
            lib = ctypes.CDLL(cand)
        except OSError:
            continue
        try:
            lib.rtlsdr_get_device_count.restype = ctypes.c_uint32
            lib.rtlsdr_get_device_count.argtypes = []
            lib.rtlsdr_get_device_name.restype = ctypes.c_char_p
            lib.rtlsdr_get_device_name.argtypes = [ctypes.c_uint32]
            lib.rtlsdr_get_device_usb_strings.restype = ctypes.c_int
            lib.rtlsdr_get_device_usb_strings.argtypes = [ctypes.c_uint32, ctypes.c_char_p, ctypes.c_char_p, ctypes.c_char_p]
        except AttributeError as e:
            log.warning("%s is not a usable librtlsdr: %s", cand, e)
            continue
        _lib, _lib_path = lib, cand
        return lib
    return None


def enumerate() -> Scan:
    """Every RTL-SDR the host can see right now. Never raises."""
    lib = _load()
    if lib is None:
        return Scan(library_found=False)
    scan = Scan(library_found=True, path=_lib_path)
    try:
        count = int(lib.rtlsdr_get_device_count())
    except Exception as e:           # a broken library must not take the board down
        log.warning("rtlsdr_get_device_count failed: %s", e)
        return scan
    for i in range(count):
        manufact, product, serial = (ctypes.create_string_buffer(256) for _ in range(3))
        name = ""
        try:
            raw = lib.rtlsdr_get_device_name(i)
            name = (raw or b"").decode(errors="replace")
            rc = lib.rtlsdr_get_device_usb_strings(i, manufact, product, serial)
        except Exception as e:
            log.warning("rtlsdr usb strings for device %d failed: %s", i, e)
            rc = -1
        dev = Device(index=i, name=name or "RTL-SDR",
                     serial=serial.value.decode(errors="replace").strip() if rc == 0 else "",
                     manufacturer=manufact.value.decode(errors="replace").strip() if rc == 0 else "",
                     product=product.value.decode(errors="replace").strip() if rc == 0 else "")
        if not dev.serial:
            dev.serial = f"?{i}"          # unreadable descriptor (permissions, mid-replug); never matches a config entry
        scan.devices.append(dev)
    seen: dict[str, int] = {}
    for d in scan.devices:
        seen[d.serial] = seen.get(d.serial, 0) + 1
    scan.duplicates = sorted(s for s, n in seen.items() if n > 1 and not s.startswith("?"))
    return scan


def main() -> None:
    scan = enumerate()
    if not scan.library_found:
        print(f"librtlsdr not found: {scan.hint}")
        return
    print(f"librtlsdr: {scan.path}")
    if not scan.devices:
        print("No RTL-SDR dongles found.")
        return
    print(f"{'index':>5}  {'serial':<12} {'product':<24} name")
    for d in scan.devices:
        print(f"{d.index:>5}  {d.serial:<12} {d.product:<24} {d.name}")
    if scan.duplicates:
        print(f"\nDuplicate serials: {', '.join(scan.duplicates)}. Run scripts/label-dongles.sh with one dongle plugged in at a time.")


if __name__ == "__main__":
    main()
