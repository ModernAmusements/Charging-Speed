#!/usr/bin/python3
"""
MacBook realtime charging monitor - neon-orange GUI dashboard.

Reads the AppleSmartBattery IOKit node every second and renders a live
dashboard: power (W), voltage (V), current (A), charge level, charge rate,
ETA, adapter negotiation, temperature, battery health and a rolling graph.

Usage
-----
    ./charge.py                    live dashboard, 1 s refresh
    ./charge.py -i 0.5             refresh twice a second
    ./charge.py --target 100       ETA towards 100 % instead of 80 %
    ./charge.py --once             print a single snapshot
    ./charge.py --json             machine readable snapshot
    ./charge.py --plain            no colors, no cursor tricks
    ./charge.py --no-color         keep the live dashboard, drop colors

Press Ctrl-C to quit. Only standard-library Python and `ioreg` are used,
so it runs on a stock macOS install (no pip packages).
"""

import argparse
import json
import os
import plistlib
import re
import shutil
import subprocess
import sys
import time
from collections import deque

# --------------------------------------------------------------------------- #
# ANSI styling: neon-orange GUI palette                                       #
# --------------------------------------------------------------------------- #


def rgb(r, g, b, bg=False):
    return "\x1b[%d;2;%d;%d;%dm" % (48 if bg else 38, r, g, b)


RESET = "\x1b[0m"
BOLD = "\x1b[1m"
DIM = "\x1b[2m"

ACCENT = rgb(255, 122, 24)                  # neon orange
ACCENT_BRIGHT = BOLD + rgb(255, 160, 56)    # hot highlight
ACCENT_SOFT = rgb(255, 188, 128)
ACCENT_DIM = rgb(190, 92, 22)
BORDER = rgb(132, 66, 22)
BORDER_DARK = rgb(92, 48, 18)

TEXT = rgb(236, 236, 242)
MUTED = rgb(142, 148, 160)
TRACK = rgb(68, 72, 84)
RED = rgb(255, 94, 94)
AMBER = rgb(255, 178, 56)
OKGREEN = rgb(96, 220, 130)

DOT_RED = rgb(255, 95, 87)
DOT_YELLOW = rgb(254, 188, 46)
DOT_GREEN = rgb(40, 200, 64)

SPARK_COLORS = [
    rgb(126, 58, 16), rgb(166, 72, 18), rgb(206, 88, 20),
    rgb(238, 104, 22), rgb(255, 122, 24), rgb(255, 148, 46),
    rgb(255, 174, 80), rgb(255, 200, 122),
]

ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")


class Style:
    enabled = True

    @classmethod
    def c(cls, text, *codes):
        if not cls.enabled or not codes:
            return str(text)
        return "".join(codes) + str(text) + RESET


def vlen(text):
    """Visible length of a string that may contain ANSI escape codes."""
    return len(ANSI_RE.sub("", text))


def fit(text, width):
    """Pad (or hard-truncate) a styled string to an exact visible width."""
    n = vlen(text)
    if n <= width:
        return text + " " * (width - n)
    return ANSI_RE.sub("", text)[:width]


# --------------------------------------------------------------------------- #
# Battery reading                                                             #
# --------------------------------------------------------------------------- #


def read_battery():
    """Return the AppleSmartBattery property dictionary."""
    try:
        proc = subprocess.run(
            ["ioreg", "-a", "-r", "-n", "AppleSmartBattery"],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=5,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise RuntimeError("could not run ioreg: %s" % exc)

    if not proc.stdout.strip():
        raise RuntimeError(
            "no AppleSmartBattery found - is this a Mac with a battery?"
        )
    try:
        nodes = plistlib.loads(proc.stdout)
    except Exception as exc:  # malformed plist
        raise RuntimeError("could not parse battery data: %s" % exc)

    if not nodes:
        raise RuntimeError("AppleSmartBattery returned no data")
    return nodes[0]


def _num(mapping, key, default=0):
    value = mapping.get(key, default)
    if isinstance(value, bool):
        return default
    if isinstance(value, (int, float)):
        return value
    return default


def read_snapshot(raw):
    """Turn raw ioreg keys into a normalised snapshot dictionary."""
    snap = {}

    voltage_v = _num(raw, "Voltage") / 1000.0
    current_a = _num(raw, "Amperage", _num(raw, "InstantAmperage")) / 1000.0
    power_w = voltage_v * current_a

    charging = bool(raw.get("IsCharging"))
    plugged = bool(
        raw.get("ExternalConnected", raw.get("AppleRawExternalConnected", False))
    )
    full = bool(raw.get("FullyCharged"))

    # Normalise so positive current/power always means "into the battery".
    if charging and power_w < 0:
        power_w, current_a = -power_w, -current_a
    elif not plugged and power_w > 0:
        power_w, current_a = -power_w, -current_a

    curcap = _num(raw, "CurrentCapacity")
    maxcap = _num(raw, "MaxCapacity")
    rawmax = _num(raw, "AppleRawMaxCapacity") or _num(raw, "NominalChargeCapacity")
    rawcur = _num(raw, "AppleRawCurrentCapacity")
    nominal = _num(raw, "NominalChargeCapacity") or rawmax
    design = _num(raw, "DesignCapacity")

    if maxcap and maxcap <= 100:                 # modern macOS: values in %
        pct = float(curcap)
        remain_mah = float(rawcur or curcap)
        full_mah = float(rawmax or nominal or maxcap)
    elif maxcap:                                 # older macOS: values in mAh
        remain_mah = float(curcap)
        full_mah = float(maxcap)
        pct = 100.0 * remain_mah / full_mah if full_mah else 0.0
    else:
        pct = remain_mah = full_mah = 0.0

    pct = min(100.0, max(0.0, pct))

    temp_c = None
    traw = _num(raw, "Temperature")
    if traw > 100:
        temp_c = traw / 10.0 - 273.15            # deci-Kelvin
        if not -20.0 < temp_c < 120.0:
            temp_c = None

    health = None
    if design and nominal:
        health = min(100.0, 100.0 * nominal / design)

    adapter = raw.get("AdapterDetails") or {}
    adapter_w = _num(adapter, "Watts")
    adapter_v = _num(adapter, "AdapterVoltage") / 1000.0
    adapter_a = _num(adapter, "Current") / 1000.0
    wireless = bool(adapter.get("IsWireless"))

    charger = raw.get("ChargerData") or {}
    telemetry = raw.get("PowerTelemetryData") or {}
    input_w = _num(telemetry, "SystemPowerIn") / 1000.0
    if input_w <= 0.5:                       # not measured / on battery
        input_w = 0.0

    def duration(key):
        value = _num(raw, key)
        return value if 0 < value < 65535 else None

    snap.update(
        voltage_v=voltage_v,
        current_a=current_a,
        power_w=power_w,
        charging=charging,
        plugged=plugged,
        full=full,
        pct=pct,
        remain_mah=remain_mah,
        full_mah=full_mah,
        design_mah=float(design),
        temp_c=temp_c,
        health=health,
        cycles=int(_num(raw, "CycleCount")),
        adapter_w=adapter_w,
        adapter_v=adapter_v,
        adapter_a=adapter_a,
        wireless=wireless,
        input_w=input_w,
        time_remaining=duration("TimeRemaining"),
        time_to_full=duration("AvgTimeToFull") or duration("AverageTimeToFull"),
        charger_voltage_v=_num(charger, "ChargingVoltage") / 1000.0,
        charger_current_a=_num(charger, "ChargingCurrent") / 1000.0,
        not_charging_reason=_num(charger, "NotChargingReason"),
        slow_charging_reason=_num(charger, "SlowChargingReason"),
    )
    return snap


# --------------------------------------------------------------------------- #
# Small helpers                                                               #
# --------------------------------------------------------------------------- #


def bar(fraction, width, color=ACCENT, track=TRACK):
    """Neon gauge: filled blocks over a dark track."""
    fraction = min(1.0, max(0.0, fraction))
    filled = min(width, max(0, int(round(fraction * width))))
    return Style.c("█" * filled, color) + Style.c("░" * (width - filled), track)


SPARK = "▁▂▃▄▅▆▇█"


def sparkline(points, width):
    """Render (t, value) points as a compact gradient block sparkline."""
    values = [abs(v) for _, v in points]
    if not values:
        return " " * width

    if len(values) > width:                      # bucket-average downsample
        step = len(values) / float(width)
        reduced = []
        for i in range(width):
            a = int(i * step)
            b = max(a + 1, int((i + 1) * step))
            chunk = values[a:b]
            reduced.append(sum(chunk) / len(chunk) if chunk else 0.0)
        values = reduced

    peak = max(values)
    if peak < 0.5:
        peak = 0.5
    out = []
    for v in values:
        level = min(len(SPARK) - 1,
                    int(round(v / peak * (len(SPARK) - 1))))
        out.append(Style.c(SPARK[level], SPARK_COLORS[level]))
    return " " * (width - len(values)) + "".join(out)


def human_duration(minutes):
    if minutes is None:
        return "—"
    if minutes < 1:
        return "<1 min"
    if minutes < 60:
        return "%d min" % int(round(minutes))
    hours = int(minutes // 60)
    mins = int(round(minutes % 60))
    if mins == 60:
        hours, mins = hours + 1, 0
    return "%d h %02d min" % (hours, mins)


# --------------------------------------------------------------------------- #
# Neon GUI rendering                                                          #
# --------------------------------------------------------------------------- #


def render(snap, power_hist, session_wh, args, interval):
    term = shutil.get_terminal_size((90, 26))
    width = min(max(term.columns, 40), 90)       # whole window
    content = width - 4                          # inner content width
    two_col = width >= 64

    if two_col:
        gap = 2
        left_w = (content - gap) // 2
        right_w = content - gap - left_w
    else:
        left_w = right_w = content

    cw_full = content - 4                        # text width inside full card
    cw_left = left_w - 4
    cw_right = right_w - 4

    # ---- primitives ------------------------------------------------------
    def outer(text=""):
        return (Style.c("│", BORDER) + " "
                + fit(text, content) + " "
                + Style.c("│", BORDER))

    def between(left, right, span):
        room = span - vlen(left) - vlen(right)
        if room < 1:
            return fit(left + " " + right, span)
        return left + " " * room + right

    def card(title, rows, card_width):
        inner = card_width - 2
        title_s = Style.c(title, ACCENT)
        dashes = inner - 3 - vlen(title_s)
        if dashes < 0:
            title_s = Style.c(ANSI_RE.sub("", title)[:max(1, inner - 3)], ACCENT)
            dashes = max(0, inner - 3 - vlen(title_s))
        out = [Style.c("╭─ ", BORDER) + title_s
               + Style.c(" " + "─" * dashes + "╮", BORDER)]
        for line in rows:
            out.append(Style.c("│", BORDER) + " "
                       + fit(line, card_width - 4) + " "
                       + Style.c("│", BORDER))
        out.append(Style.c("╰" + "─" * (card_width - 2) + "╯", BORDER))
        return out

    def side(left_card, right_card):
        tall = max(len(left_card), len(right_card))
        lw, rw = left_w, right_w
        out = []
        for i in range(tall):
            left = left_card[i] if i < len(left_card) else " " * lw
            right = right_card[i] if i < len(right_card) else " " * rw
            out.append(left + " " * gap + right)
        return out

    def badge(text, fg, bg):
        if not Style.enabled:
            return "[ %s ]" % text
        return "\x1b[48;2;%d;%d;%dm%s%s %s %s" % (
            bg[0], bg[1], bg[2], fg, BOLD, text, RESET)

    # ---- state & derived values -----------------------------------------
    power = snap["power_w"]
    target = int(args.target)

    if snap["full"]:
        status, fg, bg = "FULL", rgb(14, 30, 18), (60, 170, 96)
    elif snap["charging"]:
        status, fg, bg = "CHARGING", rgb(30, 15, 4), (255, 122, 24)
    elif snap["plugged"]:
        status, fg, bg = "PLUGGED", rgb(38, 25, 8), (150, 94, 22)
    else:
        status, fg, bg = "DISCHARGING", rgb(42, 12, 12), (214, 66, 66)

    if snap["charging"]:
        power_word = "into battery"
    elif not snap["plugged"]:
        power_word = "battery draw"
    else:
        power_word = "battery idle"

    rate_mah = None
    rate_pct = None
    if snap["voltage_v"] > 0 and snap["full_mah"]:
        # The raw mAh gauge only refreshes every few minutes, so estimate the
        # instantaneous rate from measured current, smoothed over ~8 samples.
        recent = [v for _, v in list(power_hist)[-8:]]
        avg_power = sum(recent) / len(recent) if recent else power
        rate_mah = avg_power / snap["voltage_v"] * 1000.0 / 60.0
        rate_pct = rate_mah / snap["full_mah"] * 100.0

    eta_min = None
    eta_target = None
    goal = 100.0 if snap["pct"] >= target - 0.5 else float(target)
    if snap["charging"] and rate_pct is not None and rate_pct > 0.02:
        eta_min = (goal - snap["pct"]) / rate_pct
        eta_target = int(goal)
    elif snap["charging"] and snap["time_to_full"]:
        eta_min, eta_target = float(snap["time_to_full"]), 100
    elif not snap["plugged"] and snap["time_remaining"]:
        eta_min = float(snap["time_remaining"])

    # ---- header ----------------------------------------------------------
    dots = (Style.c("● ", DOT_RED)
            + Style.c("● ", DOT_YELLOW)
            + Style.c("● ", DOT_GREEN))
    app = Style.c("MACBOOK POWER MONITOR", BOLD, TEXT)
    heading = dots + "  " + app
    pct_s = Style.c("%.0f%%" % snap["pct"], ACCENT_BRIGHT)
    heading_right = badge(status, fg, bg) + "  " + pct_s

    lines = [
        Style.c("╭" + "─" * (width - 2) + "╮", BORDER),
        outer(between(heading, heading_right, content)),
        Style.c("├" + "─" * (width - 2) + "┤", BORDER_DARK),
    ]

    # ---- battery power card ---------------------------------------------
    if snap["plugged"] and snap["adapter_w"]:
        if cw_full >= 52:
            adapter_txt = "%.0f W adapter" % snap["adapter_w"]
            if snap["adapter_v"] and snap["adapter_a"]:
                adapter_txt += "  ·  %.1f V / %.2f A" % (
                    snap["adapter_v"], snap["adapter_a"])
            if snap["input_w"] > 0.5:
                adapter_txt += "  ·  input %.1f W" % snap["input_w"]
        else:
            adapter_txt = "%.0f W" % snap["adapter_w"]
            if snap["adapter_v"] and snap["adapter_a"]:
                adapter_txt += "  ·  %.1f V · %.2f A" % (
                    snap["adapter_v"], snap["adapter_a"])
            if snap["input_w"] > 0.5:
                adapter_txt += "  ·  in %.1f W" % snap["input_w"]
    elif snap["plugged"]:
        adapter_txt = "adapter connected"
    else:
        adapter_txt = "no adapter connected"
    if snap["plugged"] and not snap["charging"] and not snap["full"]:
        adapter_txt += "  ·  charging paused"

    ref = snap["adapter_w"] if snap["adapter_w"] else 60.0
    session_s = Style.c("session %+.2f Wh" % session_wh, ACCENT_SOFT)
    meta_left = Style.c(adapter_txt, MUTED)
    meta_line = (between(meta_left, session_s, cw_full)
                 if vlen(meta_left) + 1 + vlen(session_s) <= cw_full
                 else meta_left)
    power_card = card("BATTERY POWER", [
        between(Style.c("%+7.1f W" % power, ACCENT_BRIGHT),
                Style.c(power_word, MUTED), cw_full),
        bar(abs(power) / max(ref, 1.0), cw_full),
        meta_line,
    ], content)

    # ---- charge card -----------------------------------------------------
    if eta_min is not None and eta_min > 0:
        eta_txt = human_duration(eta_min)
        if eta_target:
            eta_txt += " → %d%%" % eta_target
        else:
            eta_txt += " left"
        eta_value = Style.c(eta_txt, BOLD, TEXT)
    else:
        eta_value = Style.c("—", MUTED)

    charge_card = card("CHARGE", [
        between(Style.c("%.0f%%" % snap["pct"], ACCENT_BRIGHT),
                Style.c("fully charged" if snap["full"]
                        else "→ %d%% target" % int(goal), MUTED), cw_left),
        bar(snap["pct"] / 100.0, cw_left),
        between(Style.c("ETA", MUTED), eta_value, cw_left),
    ], left_w)

    # ---- electrical card -------------------------------------------------
    if rate_pct is None or abs(rate_pct) < 0.02:
        rate_value = Style.c("—", MUTED)
    else:
        rate_value = Style.c("%+.1f %%/min" % rate_pct, BOLD,
                             ACCENT_BRIGHT if rate_pct > 0 else RED)

    electrical_card = card("ELECTRICAL", [
        between(Style.c("Voltage", MUTED),
                Style.c("%.2f V" % snap["voltage_v"], BOLD, TEXT), cw_right),
        between(Style.c("Current", MUTED),
                Style.c("%+.2f A" % snap["current_a"], BOLD, TEXT), cw_right),
        between(Style.c("Rate", MUTED), rate_value, cw_right),
    ], right_w)

    # ---- battery card ----------------------------------------------------
    temp_value = Style.c("—", MUTED)
    if snap["temp_c"] is not None:
        temp_value = Style.c("%.1f °C" % snap["temp_c"], BOLD,
                             AMBER if snap["temp_c"] >= 40 else TEXT)
    health_value = Style.c("—", MUTED)
    if snap["health"]:
        health_value = Style.c("≈%.0f%%" % snap["health"], BOLD, TEXT)
    cycles_value = Style.c("%d" % snap["cycles"], BOLD, TEXT) if snap["cycles"] else Style.c("—", MUTED)
    capacity_value = Style.c("%.0f / %.0f mAh"
                             % (snap["remain_mah"], snap["full_mah"]), BOLD, TEXT)

    battery_card = card("BATTERY", [
        between(Style.c("Temperature", MUTED), temp_value, cw_left),
        between(Style.c("Health", MUTED), health_value, cw_left),
        between(Style.c("Cycles", MUTED), cycles_value, cw_left),
        between(Style.c("Capacity", MUTED), capacity_value, cw_left),
    ], left_w)

    # ---- graph card ------------------------------------------------------
    graph_w = max(8, cw_right)
    magnitudes = [abs(v) for _, v in power_hist]
    peak_w = max(magnitudes) if magnitudes else 0.0
    avg_w = sum(magnitudes) / len(magnitudes) if magnitudes else 0.0

    graph_card = card("POWER · LAST %dS" % int(args.window), [
        sparkline(power_hist, graph_w),
        between(Style.c("now", MUTED),
                Style.c("%+.1f W" % power, ACCENT_BRIGHT), cw_right),
        between(Style.c("peak", MUTED),
                Style.c("%.1f W" % peak_w, BOLD, TEXT), cw_right),
        between(Style.c("average", MUTED),
                Style.c("%.1f W" % avg_w, BOLD, TEXT), cw_right),
    ], right_w)

    # ---- assemble body ---------------------------------------------------
    body = list(power_card)
    if two_col:
        body.append(" " * content)
        body.extend(side(charge_card, electrical_card))
        body.append(" " * content)
        body.extend(side(battery_card, graph_card))
    else:
        for block in (charge_card, electrical_card, battery_card, graph_card):
            body.append(" " * content)
            body.extend(block)

    for line in body:
        lines.append(outer(line))

    # ---- footer ----------------------------------------------------------
    energy_wh = snap["remain_mah"] * snap["voltage_v"] / 1000.0
    session_s = Style.c("session %+.2f Wh" % session_wh, ACCENT_SOFT)
    if content >= 72:
        foot_left = (Style.c("● ", ACCENT)
                     + Style.c("live", TEXT)
                     + Style.c(" · %.1f s refresh · Ctrl-C to quit" % interval, MUTED))
        foot_right = (Style.c("%.1f Wh" % energy_wh, TEXT)
                      + Style.c(" · ", MUTED) + session_s)
    else:
        foot_left = (Style.c("● ", ACCENT) + Style.c("live", TEXT)
                     + Style.c(" · %.1f s" % interval, MUTED))
        foot_right = session_s
    lines.append(outer(between(foot_left, foot_right, content)))
    lines.append(Style.c("╰" + "─" * (width - 2) + "╯", BORDER))
    return "\n".join(lines)


# --------------------------------------------------------------------------- #
# CLI                                                                          #
# --------------------------------------------------------------------------- #


def parse_args(argv):
    parser = argparse.ArgumentParser(
        description="Live MacBook charging monitor (power, voltage, current, rate).",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument("-i", "--interval", type=float, default=1.0,
                        help="refresh interval in seconds")
    parser.add_argument("-w", "--window", type=float, default=60.0,
                        help="seconds of history for the rolling graph")
    parser.add_argument("-t", "--target", type=float, default=80.0,
                        help="charge level to estimate ETA towards")
    parser.add_argument("--once", action="store_true",
                        help="print one snapshot and exit")
    parser.add_argument("--json", action="store_true",
                        help="print a JSON snapshot and exit")
    parser.add_argument("--plain", action="store_true",
                        help="no colors, no cursor movement")
    parser.add_argument("--no-color", action="store_true",
                        help="disable colors but keep live redraw")
    return parser.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)
    if args.interval < 0.1:
        args.interval = 0.1
    if args.window < 5:
        args.window = 5

    tty = sys.stdout.isatty()
    Style.enabled = tty and not args.plain and not args.no_color \
        and "NO_COLOR" not in os.environ
    live = tty and not args.plain and not args.once and not args.json

    if args.json:
        try:
            print(json.dumps(read_snapshot(read_battery()), indent=2, default=str))
        except RuntimeError as exc:
            sys.stderr.write("error: %s\n" % exc)
            return 1
        return 0

    power_hist = deque()
    session_wh = 0.0
    last = None
    started = time.monotonic()

    if live:
        sys.stdout.write("\x1b[?1049h\x1b[?25l")   # alt screen + hide cursor
        sys.stdout.flush()

    try:
        while True:
            tick = time.monotonic()
            try:
                snap = read_snapshot(read_battery())
            except RuntimeError as exc:
                message = "error: %s" % exc
                if live:
                    sys.stdout.write("\x1b[H\x1b[2J" + message + "\n")
                    sys.stdout.flush()
                    time.sleep(max(args.interval, 1.0))
                    continue
                sys.stderr.write(message + "\n")
                return 1

            # integrate energy between samples
            if last is not None:
                dt = tick - last["t"]
                if 0 < dt <= max(10.0, args.interval * 5):
                    session_wh += (last["power_w"] + snap["power_w"]) / 2.0 * dt / 3600.0
            snap["t"] = tick
            last = snap

            power_hist.append((tick, snap["power_w"]))
            while power_hist and tick - power_hist[0][0] > args.window:
                power_hist.popleft()

            frame = render(snap, power_hist, session_wh, args, args.interval)

            if live:
                sys.stdout.write("\x1b[H" + frame + "\x1b[J")
                sys.stdout.flush()
            else:
                print(frame)

            if args.once:
                break

            elapsed = time.monotonic() - tick
            time.sleep(max(0.02, args.interval - elapsed))
    except KeyboardInterrupt:
        pass
    finally:
        if live:
            sys.stdout.write("\x1b[?25h\x1b[?1049l")   # show cursor + main screen
            sys.stdout.flush()

    if not args.once:
        print("Session energy: %+.2f Wh over %.0f s"
              % (session_wh, time.monotonic() - started))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except BrokenPipeError:
        try:
            sys.stdout.close()
        except Exception:
            pass
        sys.exit(0)
