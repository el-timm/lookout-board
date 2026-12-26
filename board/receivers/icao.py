"""What an ICAO 24-bit address says about the aircraft, without a lookup.

Every transponder sends a 24-bit address, written as six hex digits. ICAO
gives each country a block (the United States has A00000 to AFFFFF), and
inside the US block the FAA assigns civil addresses by formula from the
registration: N1 is A00001 and the sequence walks the digit and letter
combinations in a fixed order up to N99999 at ADF7C7. So a US civil hex
turns back into its N-number with arithmetic alone. The rest of the US
block (military and some government aircraft) and other countries need a
database; readsb's aircraft.json carries that registration as `r`, and the
receiver manager remembers what it has seen.

The N-number arithmetic is a port of tar1090's registrations.js (n_reg),
which is the reference everybody checks against.
"""

from __future__ import annotations

LIMITED = "ABCDEFGHJKLMNPQRSTUVWXYZ"      # no I, no O
US_CIVIL_FIRST, US_CIVIL_COUNT = 0xA00001, 915399


def _letter(rem: int) -> str:
    return "" if rem == 0 else LIMITED[rem - 1]


def _letters(rem: int) -> str:
    if rem == 0:
        return ""
    rem -= 1
    return LIMITED[rem // 25] + _letter(rem % 25)


def n_number(hex_addr: str | int) -> str | None:
    """The US civil registration for a hex address, or None outside that range."""
    try:
        addr = int(hex_addr, 16) if isinstance(hex_addr, str) else int(hex_addr)
    except (TypeError, ValueError):
        return None
    offset = addr - US_CIVIL_FIRST
    if offset < 0 or offset >= US_CIVIL_COUNT:
        return None
    reg = "N" + str(offset // 101711 + 1)
    offset %= 101711
    if offset <= 600:
        return reg + _letters(offset)
    offset -= 601
    reg += str(offset // 10111)
    offset %= 10111
    if offset <= 600:
        return reg + _letters(offset)
    offset -= 601
    reg += str(offset // 951)
    offset %= 951
    if offset <= 600:
        return reg + _letters(offset)
    offset -= 601
    reg += str(offset // 35)
    offset %= 35
    if offset <= 24:
        return reg + _letter(offset)
    return reg + str(offset - 25)


def is_us(hex_addr: str) -> bool:
    try:
        return 0xA00000 <= int(hex_addr, 16) <= 0xAFFFFF
    except (TypeError, ValueError):
        return False
