# MacBook Charge Monitor

A realtime terminal dashboard that shows exactly what your MacBook battery is
doing: power in watts, voltage, current, charge level, charge speed, ETA,
temperature and battery health — styled as a neon-orange GUI.

No packages, no daemons, no permissions. It reads the battery straight from
`ioreg` and redraws once per second.

**GitHub:** <https://github.com/ModernAmusements/Charging-Speed>

```
╭──────────────────────────────────────────────────────────────────────────────╮
│ ● ● ●   MACBOOK POWER MONITOR                              [ CHARGING ]  51% │
├──────────────────────────────────────────────────────────────────────────────┤
│ ╭─ BATTERY POWER ──────────────────────────────────────────────────────────╮ │
│ │   +62.0 W                                                   into battery │ │
│ │ ████████████████████████████████████████████████████████░░░░░░░░░░░░░░░░ │ │
│ │ 78 W adapter  ·  20.0 V / 3.92 A  ·  input 71.4 W       session +0.20 Wh │ │
│ ╰──────────────────────────────────────────────────────────────────────────╯ │
│                                                                              │
│ ╭─ CHARGE ──────────────────────────╮  ╭─ ELECTRICAL ──────────────────────╮ │
│ │ 51%                  → 80% target │  │ Voltage                   12.06 V │ │
│ │ ███████████████████░░░░░░░░░░░░░░ │  │ Current                   +5.14 A │ │
│ │ ETA             1 h 38 min → 80%  │  │ Rate                   +1.3 %/min │ │
│ ╰───────────────────────────────────╯  ╰───────────────────────────────────╯ │
│                                                                              │
│ ╭─ BATTERY ─────────────────────────╮  ╭─ POWER · LAST 60S ────────────────╮ │
│ │ Temperature               35.0 °C │  │ ▁▂▃▄▅▆▇█████▇▆▅▄▃▂▁▂▃▄▅▆▇█        │ │
│ │ Health                       ≈80% │  │ now                       +62.0 W │ │
│ │ Cycles                        714 │  │ peak                       62.4 W │ │
│ │ Capacity          3288 / 6709 mAh │  │ average                    61.8 W │ │
│ ╰───────────────────────────────────╯  ╰───────────────────────────────────╯ │
│ ● live · 1.0 s refresh · Ctrl-C to quit           39.6 Wh · session +0.20 Wh │
╰──────────────────────────────────────────────────────────────────────────────╯
```

Colors (neon orange borders, gauge, badge and sparkline) appear in a real
terminal; the block above is the plain-text fallback.

## Features

- **Live power** into or out of the battery, in watts, with a gauge.
- **Voltage and current** measured at the battery.
- **Charge level**, target progress, **rate in %/min** and **ETA**.
- **Adapter negotiation** (rated watts, negotiated voltage/current) plus the
  measured adapter input power.
- **Temperature, cycle count, health, capacity and remaining energy.**
- **Rolling 60-second sparkline** of battery power.
- **Session energy** integrated while the dashboard is open.
- Two-column GUI layout on normal terminals, stacked layout on narrow ones.
- Works when charging, discharging, full, or plugged in but paused.

## Requirements

- macOS on a Mac with a battery (Apple Silicon or Intel).
- Python 3.8+ at `/usr/bin/python3` (comes with the Xcode command line tools
  and is present on every stock macOS install).
- A truecolor terminal is recommended: iTerm2, Ghostty, WezTerm, Kitty,
  VS Code's terminal, or a recent Terminal.app.

There are **no third-party dependencies** and nothing to `pip install`.

## Quick start

```bash
cd ~/Desktop/Charging-Speed
./charge.py
```

Or double-click **Charge Monitor.command** in Finder.

Press `Ctrl-C` to quit. The script restores your terminal and prints the
session's net energy.

### Install a `charge` command

```bash
make install            # symlinks into ~/.local/bin/charge
charge                  # run from anywhere
```

Make sure `~/.local/bin` is on your `PATH` (macOS does not add it by default):

```bash
echo 'export PATH="$HOME/.local/bin:$PATH"' >> ~/.zshrc
```

Remove it again with `make uninstall`.

## Usage

```
usage: charge.py [-h] [-i INTERVAL] [-w WINDOW] [-t TARGET]
                 [--once] [--json] [--plain] [--no-color]
```

| Option | Description |
| --- | --- |
| `-i`, `--interval SEC` | Refresh interval in seconds. Default `1.0`. |
| `-w`, `--window SEC` | History shown in the sparkline. Default `60`. |
| `-t`, `--target PCT` | Charge level used for the ETA. Default `80`. |
| `--once` | Print one snapshot and exit. |
| `--json` | Print the snapshot as JSON and exit (handy for scripts). |
| `--plain` | No colors and no cursor tricks; frames scroll instead. |
| `--no-color` | Keep the live dashboard but drop colors. |

Examples:

```bash
./charge.py -i 0.5                 # twice a second
./charge.py --target 100           # ETA towards a full charge
./charge.py --once                 # quick check
./charge.py --json | jq .power_w   # scriptable
NO_COLOR=1 ./charge.py             # respects the NO_COLOR convention
```

## How it works

`charge.py` runs `ioreg -a -r -n AppleSmartBattery` and parses the XML plist,
which gives correctly signed values (the text form prints currents as huge
unsigned numbers). From those keys it derives:

- **Power** = `Voltage (mV) × Amperage (mA) / 10⁶`.
- **Sign** is normalised so positive always means current into the battery.
- **Charge rate** comes from the measured current, averaged over the last few
  samples (the raw mAh gauge only refreshes every few minutes).
- **ETA** = remaining percentage towards the target divided by the rate.
- **Adapter input** uses `PowerTelemetryData.SystemPowerIn`.
- **Session energy** integrates power over time with the trapezoid rule.

## Troubleshooting

**`error: no AppleSmartBattery found`**
You are on a desktop Mac (Mac mini / Mac Studio / Mac Pro) or a VM without a
battery. This tool only works on MacBooks.

**`ImportError ... pyexpat` / `Symbol not found: _XML_SetAllocTrackerActivationThreshold`**
Your Homebrew Python is broken, not this script. The shebang uses
`/usr/bin/python3` on purpose. Run `make run` or invoke
`/usr/bin/python3 charge.py` explicitly.

**Colors look wrong or print escape codes**
Your terminal does not support 24-bit color. Use `--no-color`, or switch to
iTerm2 / Ghostty / WezTerm / VS Code's terminal.

**Rate shows `—`**
The rate needs a couple of seconds of current samples. It also stays at zero
when macOS is plugged in but deliberately holding the charge (optimized
battery charging, a charge limit, or thermal protection). The status badge and
the “charging paused” note tell you when that is happening.

**Battery info looks empty**
Check that the data source works: `ioreg -rn AppleSmartBattery | head`.
If that returns nothing, macOS is not exposing the battery node.

## Development

```bash
make check     # byte-compile the script
make test      # run the unittest suite
make once      # one dashboard frame
make json      # JSON snapshot
```

The tests are standard-library `unittest`; no pytest required.

## Project layout

```
Charging-Speed/
├── charge.py                  # the monitor (single-file, stdlib only)
├── Charge Monitor.command     # double-click launcher for Finder
├── AGENTS.md                  # project context for AI coding agents
├── .opencode/
│   └── agents/
│       └── charge-monitor.md  # repo-specific OpenCode subagent
├── Makefile                   # run / test / install shortcuts
├── README.md
├── LICENSE
├── requirements.txt           # intentionally empty (no dependencies)
├── .gitignore
└── tests/
    └── test_charge.py         # unit tests for parsing and rendering
```

## AI agent context

This repository ships context for coding agents:

- `AGENTS.md` — architecture, data/rendering invariants, and workflows.
- `.opencode/agents/charge-monitor.md` — a repo-specific OpenCode subagent for
  maintaining and extending the monitor.

OpenCode discovers the agent automatically; no restart is needed. In a session
opened in this repository, ask the primary agent to use it, for example:

> Use the charge-monitor subagent to add a discharge-power warning threshold.

The agent is registered as `charge-monitor` with `mode: subagent`.

## License

MIT — see [LICENSE](LICENSE).
