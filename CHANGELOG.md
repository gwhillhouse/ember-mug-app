# Changelog

## Unreleased · 2.1.0

- Check the saved mug among macOS connections before scanning. Report the connection phase in status.json.
- Import existing readings and drinks into SQLite, restore open drinks and save checkpoints on a background worker.
- Reuse drink snapshots, coalesce redraws and group packets. Queue CLI commands individually and rotate diagnostic captures.
- Split the app into UI, Bluetooth, tracking, storage, scheduling and CLI modules. Add regression tests and a benchmark against the earlier tracker.

### Fixed
- **The mug is now paired on macOS.** Before, the mug connected but macOS never stored a pairing, so it only reconnected while in pairing mode. macOS pairs when a protected value is read (the app does this on connect) and then asks the user to confirm with a "Connection Request" dialog, but only shows it to a signed app bundle registered as a regular app. The bundle now has a native launcher that runs Python in its own process and is no longer marked `LSUIElement` (the app still hides its Dock icon in code).
- Once the mug is paired, macOS keeps its own connection to it and the mug stops advertising, so a scan can't see it. The app now also looks among the devices macOS already holds connected, and attaches to the mug there.

### Changed
- `build_app.sh` needs the Xcode Command Line Tools to build the native launcher; without them it falls back to the old bash launcher.

## 2.0.0 — 2026-09-15

A rewrite of the app around push updates, with onboarding, an instrument-panel popover, and the mug's own drink log.

### Added
- **Setup window** on first launch and under *Set Up Mug…*: pairing steps, a live scan listing every Ember device in range with signal strength, °F/°C choice, optional rename.
- **Instrument panel popover** on left-click: gauges for drink temperature (with the target tick), level and battery; state and ready-in estimate; today's totals; one-tap presets with the current one marked; the current drink's temperature trace; recent cups. Right-click (or Control-click) opens the settings menu.
- **Drink log** (`drinklog.py`): decodes the mug's on-device statistics stream (`fc540013`, documented in `docs/statistics-stream.md`) and merges it with the app's own readings into `drinks.jsonl`, `daily.json` and a full-page report. Cups poured while the Mac was away are recorded on the next connect.
- **Hand off to phone**: release the mug for N minutes so the Ember app can take it, then reconnect automatically (`--handoff`, `--takeback`).
- **Ready-in estimate** while heating, a temperature-history window, and readings logged to `history.jsonl`.
- **Time-of-day schedule** (opt-in) applied when the mug is refilled from empty.
- **Mug Info** (name, model, serial, firmware, address) and rename from the menu.
- **CLI and Raycast**: `--status [--brief]`, `--set-temp`, `--heating-off`, `--led`, `--refresh`, `--setup`, `--panel`, `--handoff`, `--takeback`, `--version`; `raycast/ember-mug.sh` script command.
- **Battery temperature** under *Mug Info*, read from the battery characteristic (charging pauses while the pack is hot, which is why a full mug charges slowly).
- Docs: `docs/how-it-works.md` (GATT layout, firmware, connection model) and `docs/statistics-stream.md` (the decoded log format).

### Changed
- Built on `python-ember-mug`: the mug pushes changes instead of the app polling; a full refresh runs once a minute as a safety net.
- Reconnects on its own with backoff when the mug sleeps, and tells "connected to another device" apart from "not reachable".
- Menu bar icon is the system cup symbol (SF Symbol) instead of an emoji; configurable via `menu_icon`.
- LED colour chosen here is remembered and re-applied if the phone app changes it.
- `build_app.sh` launches Python detached instead of `exec`ing it (on recent macOS the status item otherwise never draws) and hides the Dock icon by activation policy.

### Fixed
- Schedule no longer lowers the target on connect or when the mug goes to standby; it only applies on a refill from empty.
- Popover content sized to the screen, labels and ticks readable (≥ 6:1 contrast), real buttons with focus rings, status shown in words as well as colour.

## 1.0.0

Initial release: menu bar temperature and battery, presets, LED colour, notifications.
