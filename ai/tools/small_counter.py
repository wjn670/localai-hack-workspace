#!/usr/bin/env python3
"""The evidence counter only for small vehicles and small lamps; big ones keep today's alert.

    python ai/tools/small_counter.py

tune_counter.py showed the counter cuts false alarms 3x but delays and drops real vehicles. Most
junk is small and far (glints, traffic lights, tail lights); a close emergency vehicle is big.
So a vehicle at least big_w of the frame wide, or with a lamp of at least big_area of its
analysed region, skips the counter. Same rule and honest check as tune_counter.py.
"""
from __future__ import annotations

import itertools
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from ai.tools.tune_counter import GROUPS, MAX_DROP, best, load, measure, show, shown, total  # noqa: E402

GRID = {"big_w": (0.1, 0.15, 0.25, 0.4, 9), "big_area": (0.1, 0.2, 9), "on": (0.4, 0.8, 1.2, 1.6),
        "off": (0.1, 0.3), "drain": (0.25, 0.5, 1.0), "fill_big": (1.5,), "fill_small": (0.5, 1.0),
        "big_lamp": (0.1,), "red": (0.5, 1.0)}  # 9 = never skips


def main() -> int:
    clips = load()
    settings = [dict(zip(GRID, v)) for v in itertools.product(*GRID.values())]
    print("%d clips, %d settings" % (len(clips), len(settings)), flush=True)
    today = [measure(c, None) for c in clips]
    table = [[measure(c, shown(c, p)) for c in clips] for p in settings]
    print("\n%-28s %7s %10s %12s %9s %6s   %s" % ("", "caught", "wrong car", "false alarm/h", "precision", "F1",
                                                 "marked vehicles nearly lost"))
    show("today", total(today))
    order = sorted(range(len(clips)), key=lambda i: (-len(clips[i]["real"]), clips[i]["name"]))
    groups = [order[g::GROUPS] for g in range(GROUPS)]
    for strict, title in ((False, "no marked vehicle lost"), (True, "+ caught within 5 points")):
        n = best(table, today, list(range(len(clips))), strict)
        if n is None:
            print("%-28s no setting obeys the rule" % title)
            continue
        show(title, total(table[n]))
        unseen = []
        for group in groups:
            m = best(table, today, [i for i in range(len(clips)) if i not in group], strict)
            unseen += [(today if m is None else table[m])[i] for i in group]
        show("  same, on unseen clips", total(unseen))
        print("  settings: %s" % settings[n])
    return 0


if __name__ == "__main__":
    sys.exit(main())
