"""Time zones and timestamp formatting for the RX / TX panes and the status-bar clock.

A zone setting is one of:
  "UTC"                    - Coordinated Universal Time (amateur radio standard)
  "System"                 - whatever Windows is set to
  "Asia/Kolkata", ...      - any IANA zone (DST handled automatically; Windows uses the bundled tzdata package)
  "UTC+05:30", "UTC-04:00" - a fixed offset (fallback when tzdata is unavailable)
"""
from __future__ import annotations

import datetime as dt
import re
from functools import lru_cache

TIME_FORMATS = ("HH:MM:SS (24 h)", "hh:mm:ss AM/PM (12 h)", "ISO-8601 date + time", "YYYY-MM-DD HH:MM:SS")

# Popular zones listed first in the picker (then every other IANA zone, sorted by offset).
COMMON_ZONES = ("UTC", "System", "Asia/Kolkata", "Asia/Dhaka", "Asia/Kathmandu", "Asia/Colombo", "Asia/Dubai",
                "Asia/Singapore", "Asia/Tokyo", "Australia/Sydney", "Europe/London", "Europe/Berlin",
                "Africa/Johannesburg", "America/New_York", "America/Chicago", "America/Denver",
                "America/Los_Angeles", "America/Sao_Paulo", "Pacific/Auckland")

_OFFSET_RE = re.compile(r"^UTC([+-])(\d{1,2}):?(\d{2})?$")


def _zoneinfo(name: str):
    try:
        from zoneinfo import ZoneInfo
        return ZoneInfo(name)
    except Exception:  # noqa: BLE001 - unknown zone or no tz database
        return None


def resolve(zone: str):
    """Return a tzinfo (None means system local time)."""
    zone = (zone or "UTC").strip()
    if zone.upper() == "UTC":
        return dt.timezone.utc
    if zone.lower() in ("system", "local"):
        return None
    m = _OFFSET_RE.match(zone.upper())
    if m:
        sign = 1 if m.group(1) == "+" else -1
        delta = dt.timedelta(hours=int(m.group(2)), minutes=int(m.group(3) or 0))
        return dt.timezone(sign * delta, zone.upper())
    return _zoneinfo(zone) or dt.timezone.utc


def localize(zone: str, when: dt.datetime | None = None) -> dt.datetime:
    when = when or dt.datetime.now(dt.timezone.utc)
    if when.tzinfo is None:
        when = when.replace(tzinfo=dt.timezone.utc)
    tz = resolve(zone)
    return when.astimezone(tz) if tz is not None else when.astimezone()


def offset_text(zone: str, when: dt.datetime | None = None) -> str:
    """'UTC+05:30' style offset of the zone right now."""
    off = localize(zone, when).utcoffset() or dt.timedelta(0)
    minutes = int(off.total_seconds() // 60)
    sign = "+" if minutes >= 0 else "-"
    minutes = abs(minutes)
    return f"UTC{sign}{minutes // 60:02d}:{minutes % 60:02d}"


def short_name(zone: str, when: dt.datetime | None = None) -> str:
    """Compact label for the status bar / timestamps, e.g. 'UTC', 'IST', 'UTC+05:30'."""
    if (zone or "UTC").upper() == "UTC":
        return "UTC"
    name = localize(zone, when).tzname() or ""
    if not name or name[0] in "+-" or name.upper().startswith("UTC"):
        return offset_text(zone, when)
    return name


def label(zone: str, when: dt.datetime | None = None) -> str:
    if zone == "UTC":
        return "UTC - Coordinated Universal Time (UTC+00:00)"
    if zone == "System":
        return f"System local time ({offset_text(zone, when)})"
    city = zone.split("/")[-1].replace("_", " ")
    extra = " (India)" if zone == "Asia/Kolkata" else ""
    return f"{city}{extra} - {zone} ({offset_text(zone, when)})"


@lru_cache(maxsize=1)
def all_zones() -> tuple[str, ...]:
    """Common zones first, then every IANA zone sorted by current UTC offset; fixed offsets if no tz database."""
    try:
        from zoneinfo import available_timezones
        names = {z for z in available_timezones() if "/" in z and not z.startswith(("Etc/", "SystemV/", "US/"))}
    except Exception:  # noqa: BLE001
        names = set()
    names = {z for z in names if _zoneinfo(z) is not None}
    if not names:
        fixed = []
        for q in range(-48, 57):     # quarter hours from -12:00 to +14:00
            mins = q * 15
            if mins % 30 and mins not in (345, 525, 765, -570):   # keep real-world :45 zones only
                continue
            sign = "+" if mins >= 0 else "-"
            fixed.append(f"UTC{sign}{abs(mins) // 60:02d}:{abs(mins) % 60:02d}")
        rest = fixed
    else:
        now = dt.datetime.now(dt.timezone.utc)
        rest = sorted(names - set(COMMON_ZONES), key=lambda z: (localize(z, now).utcoffset(), z))
    common = [z for z in COMMON_ZONES if z in ("UTC", "System") or _zoneinfo(z) is not None]
    return tuple(common + list(rest))


def format_timestamp(fmt: str, zone: str = "UTC", when: dt.datetime | None = None, show_zone: bool = True) -> str:
    """Format ``when`` (default: now) in ``zone`` using one of TIME_FORMATS.

    Old (v1.0) format names that included the zone are still understood."""
    legacy = {"UTC ISO-8601": ("ISO-8601 date + time", "UTC"), "UTC HH:MM:SS": ("HH:MM:SS (24 h)", "UTC"),
              "Local 24h": ("HH:MM:SS (24 h)", "System"), "Local 12h": ("hh:mm:ss AM/PM (12 h)", "System")}
    if fmt in legacy:
        fmt, zone = legacy[fmt]
    t = localize(zone, when)
    if fmt.startswith("ISO"):
        return t.isoformat(timespec="seconds").replace("+00:00", "Z")
    if fmt.startswith("hh"):
        body = t.strftime("%I:%M:%S %p")
    elif fmt.startswith("YYYY"):
        body = t.strftime("%Y-%m-%d %H:%M:%S")
    else:
        body = t.strftime("%H:%M:%S")
    if not show_zone:
        return body
    zn = short_name(zone, when)
    return body + ("Z" if zn == "UTC" and not fmt.startswith("hh") else f" {zn}")
