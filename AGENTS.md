# AGENTS.md

Project context for AI coding agents working in this repository.

## What this is

**Charging-Speed** is a zero-dependency macOS CLI that renders a live,
neon-orange terminal dashboard for MacBook battery and charging data. It reads
the `AppleSmartBattery` IOKit node through `ioreg` and redraws once per second.

- Repository: <https://github.com/ModernAmusements/Charging-Speed>
- Entry point: `charge.py` — single file, standard library only.
- Runtime: `/usr/bin/python3` (3.8+). The local Homebrew Python can be broken
  (`pyexpat` symbol error), so do not rely on `env python3`.
- Platform: macOS on a Mac with a battery. Desktop Macs expose no battery node.

## Commands

| Command | Purpose |
| --- | --- |
| `./charge.py` | Live dashboard, 1 s refresh. |
| `./charge.py --once` | One snapshot; safe for tests and screenshots. |
| `./charge.py --json` | Machine-readable snapshot. |
| `make check` | Byte-compile `charge.py`. |
| `make test` | Run the `unittest` suite in `tests/`. |
| `make run` | Run with `/usr/bin/python3`. |
| `make install` | Symlink `charge` into `~/.local/bin`. |

## Architecture (`charge.py`)

- `read_battery()` — runs `ioreg -a -r -n AppleSmartBattery`, parses the XML
  plist, returns the property dictionary.
- `read_snapshot(raw)` — normalizes raw IOKit keys into one snapshot dict with
  derived voltage/current/power/percent/rate/ETA inputs.
- `render(snapshot, power_hist, session_wh, args, interval)` — builds the ANSI
  frame: header, power card, charge/electrical cards, battery/graph cards,
  footer.
- `main()` — sampling loop, session-energy integration, alt-screen and cursor
  handling, `--json` / `--once` / `--plain` modes.
- Helpers: `bar`, `sparkline`, `human_duration`, `vlen`, `fit`, and `Style`
  (the neon-orange palette and ANSI wrapper).

## Data invariants — do not regress

1. Call `ioreg` with `-a` (XML plist). The text form prints signed currents as
   huge unsigned 64-bit numbers.
2. **Sign convention:** positive `power_w` / `current_a` always means current
   *into* the battery. `read_snapshot` flips reversed signs using `IsCharging`
   and `ExternalConnected`.
3. Units: `Voltage` mV → V, `Amperage` mA → A, `Temperature` deci-Kelvin → °C
   (`/10 - 273.15`).
4. Capacity: modern macOS reports `MaxCapacity <= 100` as percentages; older
   Intel machines report mAh. Keep both branches.
5. Charge **rate** comes from measured current, smoothed over the last few
   samples. Do not compute it from the raw mAh gauge: that counter refreshes
   only every few minutes.
6. Adapter **input** power is `PowerTelemetryData.SystemPowerIn`; the adapter's
   rating and negotiation are in `AdapterDetails`.
7. Session energy integrates power with the trapezoid rule and ignores huge
   `dt` gaps (sleep/suspend).
8. ETA targets `--target` (default 80%) and switches to 100% once the battery is
   at or above the target.

## Rendering invariants

- Every row must keep an exact visible width. Use `vlen()` and `fit()`; never
  call `len()` on ANSI-styled strings.
- Cards use rounded box-drawing borders. Two-column layout when
  `width >= 64`, single-column stacked layout below that.
- Palette: neon orange `rgb(255,122,24)`, true color. `--no-color`, `--plain`
  and `NO_COLOR` must all still render correctly.
- Rendering must not crash in any state: charging, discharging, full, plugged
  but paused, or no adapter.
- The live loop restores the alternate screen and cursor on Ctrl-C through
  `try/finally`.

## Testing

- `make test` runs 13+ stdlib `unittest` cases. Add tests for parsing changes
  and every new charging state.
- Tests force `COLUMNS` for deterministic widths and disable color with
  `Style.enabled = False`.
- Before finishing a UI change, run `COLUMNS=56 ./charge.py --once`,
  `COLUMNS=80 ./charge.py --once`, and `COLUMNS=100 ./charge.py --once`, and
  inspect alignment and truncation.

## Contribution rules

- **Standard library only.** No pip packages, no virtualenv requirement.
- Keep macOS-specific behavior documented in the README troubleshooting
  section.
- Preserve the single-file entry point; keep logic in functions that can be
  tested without a battery.
- Update `README.md` whenever user-facing flags or output change.
- Do not commit or push unless explicitly asked.
