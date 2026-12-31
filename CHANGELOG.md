# Changelog

## 2.4.0

- Follow the Mac’s light or dark appearance in the compact menu bar panel and Drink Log. Live readings preserve focus and expanded history.
- Adjust the active target one degree at a time and see the mug’s confirmation. Heating stays off until you select a temperature.
- Choose an automatic, icon-only or custom menu bar layout for each mug. Preview the selected fields before saving.
- Open a native Settings window with ⌘, for display name, units, notifications, capacity, presets and schedules.
- Add an app icon and shorten pairing with clearer scan, retry and keyboard controls.
- Check GitHub for stable releases on demand. Downloads and installation stay manual.
- Test the Mac windows and live WebKit updates with sample data. Verify the icon inside both disk images.

## 2.3.4

- Keep one drink and its original pour time when the mug confirms a pour the app already detected. Leave previously saved drinks unchanged.
- Test both event orders, clocked and relative records, restarts and separate refills.
- Run the test suite, native macOS build, signature check and launcher self-test on GitHub for pushes to main and pull requests.

## 2.3.3

- Show Standby consistently in the menu bar, mug picker, live readings and CLI. The mug sends zero for this state. Reserve Unknown for missing readings.

## 2.3.2

- Refresh the visible panel once a second and reuse unchanged content. Read only the fields needed for each mug in the picker.
- Load recent readings and cups at startup. Open the complete archive on demand for Drink Log. The SQLite format is unchanged.
- Buffer packet writes, avoid repeated scans of long drinks and report failed capture writes in the panel.
- Separate native views from menu logic. Add a release check and a benchmark that verifies equivalent output against 2.3.1.
- Remove device identifiers from the connection guide and exclude local captures and history from Git.

## 2.3.1

- Prevent duplicate live controllers while allowing CLI clients and simulators. Migrate existing login items to the verified launcher at native startup.
- Stage and verify the native executable, app imports and signing before switching bundles. Remove the legacy shell fallback.
- Cache advertised hardware models by device, discover renamed mugs by service, and skip unavailable name operations.
- Interrupt scans at handoff, restore expired sessions without waiting for a UI callback, and disconnect on transport errors.
- Limit stalled-charge warnings to sustained empty-mug observations below 95%.

## 2.3.0

- Try five simulated mugs or replay 24 hours in 30 seconds in isolated temporary storage.
- Identify, archive, restore and replace mugs while keeping each device’s history separate.
- Edit presets, overnight schedules, alert thresholds and capacity in a native macOS form. Detect capacity from model data where available.
- Verify temperature and LED changes by reading the mug. Add CLI confirmation, connection diagnostics and last known battery and contact time.

## 2.2.0

- Add and monitor multiple mugs concurrently. Keep the primary mug’s history in place and give each additional mug independent settings and storage.
- Switch between mugs from a shared panel. Show live fill level, temperature, battery and per-mug trends. Adjust alerts, units and schedules independently.
- Introduce --list-mugs and --mug for control and reporting. Require explicit targeting for multi-mug control commands. Make find_mug.py read-only.

## 2.1.0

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
