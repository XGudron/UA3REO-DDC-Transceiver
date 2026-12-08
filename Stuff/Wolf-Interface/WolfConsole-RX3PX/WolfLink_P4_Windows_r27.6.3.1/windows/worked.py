"""Look up completed digital contacts by UTC date, band, mode and callsign."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone, date
from calendar import monthrange
from pathlib import Path
import io
from logbook import BANDS, _records

DIGITAL = {
    "FT2",
    "FT4",
    "FT8",
    "OLIVIA",
    "SSTV",
    "RTTY",
    "PSK",
    "PSK31",
    "PSK63",
    "PSK125",
    "MFSK",
    "JT65",
    "JT9",
    "JS8",
    "Q65",
    "MSK144",
}


def band_of(hz):
    return next((band.upper() for lo, hi, band in BANDS if lo <= hz <= hi), "")


def utc_day(stamp):
    return datetime.fromtimestamp(stamp, timezone.utc).strftime("%Y%m%d")


def contact_key(fields):
    if fields.get("QSO_COMPLETE", "Y").upper() not in ("", "Y"):
        return None
    call = fields.get("CALL", "").strip().upper()
    band = fields.get("BAND", "").strip().upper()
    if not band:
        try:
            band = band_of(round(float(fields.get("FREQ", "")) * 1e6))
        except (ValueError, OverflowError):
            return None
    mode = (fields.get("SUBMODE") or fields.get("MODE", "")).strip().upper()
    return (fields.get("QSO_DATE", ""), band, mode, call) if call and band and mode else None


def repeat_months(prefs):
    try:
        value = int(prefs.value('ft_repeat_months', 0))
    except (ValueError, TypeError):
        return 0
    return value if value in (1, 6, 12) else 0


def first_day(day, months=0):
    """Inclusive UTC calendar interval; clamp to the last day of shorter months."""
    today = datetime.strptime(day, '%Y%m%d').date()
    year, month = divmod(today.year * 12 + today.month - 1 - months, 12)
    month += 1
    return date(year, month, min(today.day, monthrange(year, month)[1])).strftime('%Y%m%d')


def keys_in(source, day, since=None):
    result = set()
    for entry in _records(source, "",identity=False,fields_filter={"CALL","BAND","FREQ","MODE","SUBMODE","QSO_DATE","QSO_COMPLETE"}):
        key = contact_key(entry)
        if key and (since or day) <= key[0] <= day and len(key[0]) == 8 and key[0].isdigit():
            try: datetime.strptime(key[0], "%Y%m%d")
            except ValueError: continue
            result.add(key)
    return result


def read_day(path, day, since=None):
    try:
        with Path(path).open(encoding="utf-8", errors="surrogateescape", newline="") as f:
            return keys_in(f, day, since)
    except FileNotFoundError:
        return set()


class DailyIndex:
    def __init__(self):
        self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="ADIF")
        self.future = self.key = None

    def load(self, path, day, since=None):
        path = Path(path).expanduser()
        try:
            s = path.stat()
            version = (s.st_ino, s.st_size, s.st_mtime_ns)
        except FileNotFoundError:
            return set()
        key = (path, day, since, version)
        if key != self.key:
            if self.future:
                self.future.cancel()
            self.key = key
            self.future = self.pool.submit(read_day, path, day, since)
        if not self.future.done():
            return None
        try:
            return self.future.result()
        except OSError:
            self.key = None
            raise

    def close(self):
        self.pool.shutdown(wait=False, cancel_futures=True)


def queued_keys(entries, day, since=None):
    return keys_in(io.StringIO("".join(entries)), day, since) if entries else set()
