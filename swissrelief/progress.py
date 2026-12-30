"""Fortschritt und Zeiten."""
import re
import sys
import time


_start = time.monotonic()


_log = []                                   # (Phase, Schritt, Zeitpunkt)


def restart_clock():
    global _start
    _start = time.monotonic()


def step(text):
    """Arbeitsschritt mit verstrichener Zeit (min:s) melden."""
    m, sec = divmod(int(time.monotonic() - _start), 60)
    print(f"[{m:02d}:{sec:02d}] {text}", flush=True)
    _log.append((_start, text, time.monotonic()))


def summary():
    """Dauer je Schritt, über alle Kacheln addiert."""
    now, total = time.monotonic(), {}
    for k, (phase, text, begin) in enumerate(_log):
        follows = k + 1 < len(_log) and _log[k + 1][0] == phase
        end = _log[k + 1][2] if follows else (_log[k + 1][0] if k + 1 < len(_log) else now)
        name = re.sub(r"^Kachel \d+/\d+: ", "", text)
        total[name] = total.get(name, 0) + end - begin
    print("\nZeiten:")
    for name, seconds in total.items():
        print(f"  {seconds:8.1f} s  {name}")
    print(f"  {sum(total.values()):8.1f} s  Total")
    _log.clear()


def counter(text, done=False):
    """Laufende Zeile überschreiben, nur in einem echten Terminal."""
    if sys.stdout.isatty():
        print(f"\r        {text}   ", end="\n" if done else "", flush=True)
