<img src="docs/images/app-icon.png" width="88" alt="Graphite mug with a red indicator light">

# Ember Mug for Mac

A small macOS menu bar app that shows what your Ember mug is doing and lets you control it — no phone required.

![macOS](https://img.shields.io/badge/macOS-12%2B-blue)
![License](https://img.shields.io/badge/license-MIT-green)
[![Mac checks](https://github.com/gwhillhouse/ember-mug-app/actions/workflows/macos.yml/badge.svg)](https://github.com/gwhillhouse/ember-mug-app/actions/workflows/macos.yml)

## Download for Mac

**[Apple Silicon (M series)](https://github.com/gwhillhouse/ember-mug-app/releases/latest/download/Ember-Mug-Apple-Silicon.dmg)** · **[Intel](https://github.com/gwhillhouse/ember-mug-app/releases/latest/download/Ember-Mug-Intel.dmg)** · [Release notes and checksums](https://github.com/gwhillhouse/ember-mug-app/releases/latest)

Check **Apple menu → About This Mac** if you're unsure. Choose Apple Silicon for an Apple M chip, or Intel for an Intel processor. Both downloads include Python and all required libraries.

1. Quit any running copy of Ember Mug. Open the downloaded disk image and drag **Ember Mug** to **Applications**.
2. Eject the disk image. Open **Ember Mug** from Applications and allow Bluetooth access. Look for the cup in the menu bar.
3. For a new mug, disconnect it from your phone, hold the mug's button until the light pulses blue, then choose **Scan for Mugs → Save & Connect**. Accept the Mac's connection request.

**First launch.** These builds are ad-hoc signed and have not been notarized by Apple. If macOS cannot verify the developer, check the download source and read [Apple’s guidance](https://support.apple.com/en-us/102445). Only if you trust the download, use **System Settings → Privacy & Security → Open Anyway** for this app.

**Upgrading.** Replace the previous app in the same Applications folder. If you built it from source, choose **Import Settings** on first launch and select the old project's `config.json` to keep your presets. The app copies matching settings and keeps your drink history in place. **Use Defaults** keeps the mug and history with fresh preferences. Subsequent updates reuse the saved settings.

Prefer to build it yourself? See [Install from source](#install-from-source).

## What changed in 2.4.0

Click the menu bar cup for a smaller panel that follows the Mac’s appearance. Adjust an active target with **−** and **+**, or choose a preset to start heating. The mug confirms the setting. Expand **Temperature & recent cups** to see the trace and your last five cups.

Press **⌘,** with the panel open or right-click the cup and choose **Settings…**. The native window has separate **General**, **Menu Bar**, **Presets** and **Schedule** tabs for the selected mug. The new app icon and shorter setup window make first launch easier to follow.

Right-click the cup and choose **Check for Updates…** to compare your version with the latest stable GitHub release. This sends a request to GitHub with the installed version. No mug identifiers, settings or drink records are included. You choose whether to open the release page and download an installer.

### Choose what appears in the menu bar

Open **Settings → Menu Bar** for the selected mug. **Automatic** shows the temperature and heating direction, or a state such as Empty. It adds a name when several mugs are connected to the app. **Icon only** saves space. **Custom** lets you mix the icon, mug name, current temperature, target, heating state, battery, fill level and estimated time to target. Use text or an emoji in place of the cup if you like.

The preview uses sample readings and changes as you edit. Choose **Save** to apply the layout to this mug. Hover over the menu bar item to see its name and status even in icon-only mode.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/menu-bar-dark.png">
  <img src="docs/images/menu-bar-light.png" width="476" alt="Sample Mac layouts from icon only to current and target temperature with battery">
</picture>

## What changed in 2.3.4

Drink Log now keeps one entry when the app detects a pour and the mug confirms it a few seconds later. The entry keeps the original pour time, even if the app restarts before confirmation. Existing history stays unchanged.

## What changed in 2.3.3

The menu bar, live panel and CLI now show **Standby** when the mug reports that state. This update includes the 2.3.2 performance improvements.

## Performance in 2.3.2

The open panel checks for new mug readings every second. It reuses the previous page when the readings, settings and history are unchanged. At startup, each mug loads a week of history and enough older entries for its last chart and five most recent cups. **Drink Log** still opens the entire archive. Upgrading from 2.3.1 requires no database conversion.

## Reliability and startup

The downloaded app can test its embedded runtime without initiating pairing. For an installation in Applications, run `"/Applications/Ember Mug.app/Contents/MacOS/Ember Mug" --self-test` in Terminal. A source build uses `"$HOME/Applications/Ember Mug.app/Contents/MacOS/ember-launcher" --self-test` instead.

The real app takes one per-user lock. CLI requests and temporary simulators remain independent. A native launch repairs obsolete paths in an existing Ember login item for the next login. Start at Login stays off if you previously left it off.

The app caches a model identified from Bluetooth manufacturer data for that mug. A replacement starts with its own identity. Devices without a name characteristic still support a local display name. Mug 3 compatibility requires a library that understands the model, plus physical validation.

A stalled-charge warning requires an empty mug on its coaster, below 95%, with no increase for 20 observed minutes. Disconnects, a data gap over 150 seconds, a refill or a battery increase reset the timer. The status field `charging` retains its original meaning of coaster contact for existing scripts. Use `coaster_status` for the human-readable state.

## Try the simulator

Right-click the cup and choose **Simulator → Try Five Mugs**. A second menu item marked **Demo** runs in a separate process. Select a mug to pour, take a sip, empty it, change its charge or drop the connection. Choose **Reject next target** and set a different temperature to check the failure message. **Reconnect** clears a simulated outage.

**Simulator → Replay a Day in 30 Seconds** plays the preceding 24 hours across five different mug sizes. Expect four drinks per mug, split between today and yesterday according to local time. The replay ends at 100%. Choose Quit on the Demo menu to discard the temporary profiles and histories. Demo sessions skip Bluetooth discovery, system drink notifications and login setup. Your regular app can keep running alongside them.

```bash
python ember_mug_app.py --simulate
python ember_mug_app.py --simulate 2
python ember_mug_app.py --replay-day
```

The optional count accepts 1–20. Simulation uses generated readings and the normal app controllers, persistence workers and drink tracker. It cannot verify hardware pairing, radio performance or model-specific Bluetooth behaviour.

## Managing a mug

- **Flash LED** identifies the selected mug with two blue and amber cycles, then restores its prior colour. Check the label and device suffix before changing settings.
- **Mug settings → Open Settings…** opens the macOS editor. Fill empty rows to add entries or clear a whole row to remove it. Overnight rules are supported. Overlapping rules are rejected. Temperatures are stored to the nearest °F. Set the battery threshold and untouched reminder in the same editor.
- The app remembers the last known model capacity. If unknown, it estimates 414 ml. Enter a capacity in ml to override this, or clear the field for automatic sizing. Completed drinks retain their recorded estimates.
- **Archive mug** disconnects it and retains its history. Right-click the cup and open **Archived Mugs** to view the log or restore the device.
- **Replace mug** pairs another device, copies preferences and archives the old one. The new mug starts a separate history and detects its own capacity. Use its new ID in scripts. Archived IDs remain available for reports.
- **Diagnostics** opens a local JSON report with connection state, retry count, last contact and battery, capacity, software versions and write status. It omits names, addresses, serial numbers and drinks. A phone connection is only a possible explanation when the mug refuses a connection.
- Temperature, heating-off and LED commands check the device reading after the write. Add `--wait` to return success only on confirmation. A timeout means the result is unknown.

```bash
python ember_mug_app.py --mug Desk --identify --wait
python ember_mug_app.py --mug Desk --set-temp 135F --wait
python ember_mug_app.py --mug Desk --diagnostics
```

## Multiple mugs

Click the cup, choose **Add mug**, and put the new mug into pairing mode. Scan, pick the device, choose a unit and enter a local name like Desk or Kitchen. Save and approve the macOS connection request. Existing mugs stay connected. If two devices look alike, check the address suffix or pair one at a time.

Select a mug at the top of the panel to see its fill level, temperature, presets, battery and drink log. The menu bar follows your selection. **Mug settings** controls units, alerts and automatic schedules. Right-click the menu bar icon and open a mug’s submenu for LED colour, custom temperature, the settings editor, history and phone handoff. Changing a display name keeps the same history. Renaming the device itself is a separate action under Mug Info.

The first mug keeps the original config.json and the existing data in ~/Library/Application Support/EmberMug. Extra mugs start with independent defaults and store their own config.json, SQLite database, exports, packet capture, status and command queue under mugs/<id>/ in that folder. Keep the original config.json when upgrading. Do not edit mug_address to swap devices. Historical readings from versions that shared a single database cannot be separated retroactively.

Each mug runs an independent Bluetooth loop and persistence worker. Handing one mug to a phone or losing its connection does not pause the others. Start at Login and the menu bar icon are shared. Multi-mug behaviour was tested with simulated transports. Verify simultaneous connections with your hardware.

It also decodes the mug's undocumented on-device drink log (the `fc540013` statistics stream), so every cup is recorded even when the Mac wasn't listening. As far as I know this is the first public write-up of that format: `docs/statistics-stream.md`.

## What it does

- **Live status in the menu bar** — temperature with a heating ▲ / cooling ▼ / ready ✓ hint, or `Empty` when there's nothing in it.
- **Push updates, not polling** — built on [python-ember-mug](https://github.com/sopelj/python-ember-mug), so the mug tells the app when something changes. A full refresh runs once a minute as a safety net.
- **Reconnects on its own** — when the mug goes to sleep (empty, off the coaster) the app backs off and re-scans until it's back. No need to relaunch.
- **Liquid state and level**, battery + charging, target and current temperature, LED colour.
- **Temperature presets** (configurable), custom temperature, and "Heating Off".
- **LED colour** that survives the phone app fighting you: the colour you pick here is saved and re-applied if something else changes it.
- **Notifications** when your drink reaches the target temperature and when the battery is low.
- **Start at Login** toggle in the menu — no digging through System Settings.
- **°F / °C** toggle, optionally pushed to the mug so the Ember phone app shows the same unit.
- **Setup window** on first launch (and under *Add Mug…*): pairing instructions, a live scan that lists unregistered mugs with signal strength, unit choice, and an optional local name.
- **Ready in ~N min** estimate while heating, from the last few minutes of readings; a **Temperature History** graph window; readings logged to `~/Library/Application Support/EmberMug/ember.sqlite3`.
- **Time-of-day schedule**: e.g. 140°F mornings, 130°F evenings, applied automatically when you refill (opt-in).
- **Click the icon for an instrument panel** (popover): a fill indicator, today's numbers, presets, the current drink's trace. Right-click for the menu.
- **CLI / Raycast**: `--status` prints JSON (or `--brief` one-liner) from the running app; `--set-temp`, `--led`, `--heating-off` send commands to it. A ready-made Raycast script command lives in `raycast/`.

## Requirements for source builds

- macOS 12 or newer, Apple Silicon or Intel (developed and tested on macOS 26 / Apple Silicon; reports from other versions welcome)
- Python 3.11+ (3.14 tested)
- Xcode Command Line Tools (`xcode-select --install`) to build the app bundle: `build_app.sh` compiles a small native launcher, which macOS needs before it will let the app pair with the mug (see [Pairing on macOS](#pairing-on-macos))
- An Ember Mug / Mug 2 / Cup / Tumbler / Travel Mug that has been set up once in the Ember phone app

## Install from source

```bash
git clone https://github.com/gwhillhouse/ember-mug-app.git
cd ember-mug-app

# 1. Dependencies (uv: https://docs.astral.sh/uv/)
uv venv && uv pip install -r requirements.txt

# 2. Build the app bundle and launch it
./build_app.sh --launch
```

A cup icon appears in your menu bar and, on first launch, an **Add Ember Mug** window walks you through the rest: turn off Bluetooth on your phone (the mug only talks to one device at a time), put the mug in pairing mode (hold the button on the bottom 5–7 s until the LED pulses blue), click **Scan**, pick your mug, choose °F or °C, optionally name it, and **Save & Connect**. The first time the app connects, macOS shows a **"Connection Request from: Ember…"** dialog: click **Connect** (see [Pairing on macOS](#pairing-on-macos)). You can rerun the setup any time from *Add Mug…*.

Turn on **Start at Login** from the menu if you want it always there. macOS asks once for Bluetooth access on behalf of Ember Mug.

To run without the bundle (handy while hacking on it):

```bash
uv run ember_mug_app.py
```

## Configuration

The downloaded app keeps its primary settings in `~/Library/Application Support/EmberMug/config.json`. Source builds use `config.json` beside the script. See [config.example.json](config.example.json) for the available settings.

| Key | Default | Meaning |
|---|---|---|
| `mug_address` | `""` | Bluetooth address (a UUID on macOS). Set by Add Mug. Keep this value unchanged. |
| `capacity_ml` | `null` | Manual size in ml. Leave blank in the editor for automatic detection. |
| `nickname` | `""` | Display name on this Mac. |
| `temperature_unit` | `"F"` | `"F"` or `"C"`; also switchable from the menu. |
| `menu_bar_fields` | `null` | Automatic. Custom layouts use a list containing any of `icon`, `name`, `current`, `target`, `state`, `battery`, `level`, `eta`. |
| `menu_icon` | `""` | Blank = system cup icon (SF Symbol). Set text/emoji (e.g. `"🫖"`) to use that instead. |
| `presets_f` | Cold 120 … Very Hot 145 | Label → °F for the Set Temperature menu (120–145 °F is the mug's range). |
| `full_refresh_seconds` | `60` | How often to re-read everything, in addition to push events. |
| `scan_timeout_seconds` | `15` | How long each scan waits before backing off. |
| `notify_on_perfect` | `true` | Notification when the drink hits the target. |
| `notify_low_battery` | `true` | Notification when battery ≤ `low_battery_percent` and not charging. |
| `led_colour` | `null` | Saved LED colour `[r, g, b]`; set from the menu. |
| `sync_unit_to_mug` | `true` | Also set the mug's own display unit (what the Ember phone app shows) to match. |
| `auto_schedule` | `false` | Apply the matching `schedule` rule each time the mug goes from empty to filled. Never changes a drink already in progress. |
| `schedule` | Morning/Afternoon/Evening | List of `{label, start, end, temp_f}`; `end` may wrap past midnight. Shown under *Schedule*. |
| `history_hours` | `12` | How much history the graph keeps in memory. |

## Sharing the mug with your phone

An Ember mug accepts **one** Bluetooth connection at a time, and the Ember phone app reconnects aggressively whenever it can see the mug. So the Mac and the phone can't both be connected; they take turns:

- **Hand Off to Phone (30 min)** in the menu (or `--handoff [minutes]`) drops the Mac's connection and stops reconnecting, so the phone app can grab the mug. The menu bar shows `on phone`; the app reconnects by itself when the time is up, or immediately via **Take Mug Back Now** / `--takeback`.
- Going the other way, the phone has to let go first: on the iPhone, Settings → Bluetooth → ⓘ next to the mug → **Disconnect** (or turn Bluetooth off, or walk out of range). The Mac retries with up to 60 seconds between attempts. While the phone holds the mug, the status line says *connected to another device* rather than *not reachable*.
- If the mug lives on your desk, the natural rhythm is: Mac holds it at the desk; when you walk away with it, the phone picks it up; when you come back, it stays with the phone until the phone drops it.

## Upgrading from 2.0 to 2.1 or later

Quit the previous app before running the new app or drink report. Back up `~/Library/Application Support/EmberMug/` first. The first run imports history.jsonl, drinks.jsonl and any unfinished current-drink.json into SQLite in one transaction. The original JSONL files stay unchanged. A failed import rolls back. Correct the reported record and retry. Keep using the new version once migrated. The old app cannot read new SQLite data, and the importer does not merge later edits to the old files.

The app checkpoints the current drink and continues exporting current-drink.json and daily.json. Diagnostic packets rotate at 8 MB with three backups. Rotation leaves the SQLite history intact. The main log retains three 1 MB backups. The launcher log rotates on startup at 1 MB.

## Development

For a hardware check, pair two mugs, flash one and confirm the other stays unchanged. Change a target and check the device reading. Disconnect one and verify the other keeps reporting. Restore the connection and check the last-seen display and both drink histories. Verify schedule editing and archived log access after relaunch.


- `menu.py` coordinates mug controllers, `views.py` owns native windows and the popover, `dashboard.py` builds HTML, `settings_window.py` presents the settings editor, and `cli.py` handles commands.
- `mug_ble.py` handles connection state and events. `scheduler.py` resolves time windows.
- `runtime.py` serializes background writes and coalesces redraws. `tracker.py` decodes drink records, `history.py` handles graph samples and `storage.py` owns SQLite, exports and the command queue.

Run `./scripts/check-release.sh` on macOS to test a temporary build, the launcher and its signature. The check uses a temporary home directory. Your installed app and data stay in place.

On a Mac with a desktop session, run `PYTHONPATH=. python scripts/check-interface.py /tmp/ember-preview` to test native windows, unit conversion, setup retries and live updates. It writes interface previews using only simulated readings.

### Packaging a release

From **Actions → Mac downloads → Run workflow**, choose `main` and enter an existing release tag such as `v2.4.0`. The workflow uses the packaging scripts from `main` and the app code from the tag. It builds and mounts both disk images, checks their signatures, tests the embedded runtimes and then attaches both images and `SHA256SUMS.txt` to the release. Existing assets are never overwritten.

### Developer ID and notarization

The Mac downloads workflow produces **ad-hoc signed** builds. To rehearse a release without credentials, run **Actions → macOS → Run workflow** and enter the tag in the optional release field. It checks both downloads, repackages them in temporary storage and discards the results. This check never contacts Apple's notary service.

For distribution with Developer ID, use a trusted Mac with Python 3.11+, Apple's command line tools, a [Developer ID Application identity](https://developer.apple.com/help/account/certificates/create-developer-id-certificates) and its private key. Keep the identity and notary credentials in Keychain. Download both disk images and the checksum list from the same trusted build. Check the release tag and digests before signing.

```bash
gh release download v2.4.0 --dir dist/input-2.4.0 -p 'Ember-Mug-*.dmg' -p SHA256SUMS.txt
python3 macos/notarize.py 2.4.0 dist/input-2.4.0 --check

# One-time interactive setup. Follow Apple's credential prompts.
xcrun notarytool store-credentials ember-notary

# Replace YOUR_TEAM_ID with the team that issued the certificate.
python3 macos/notarize.py 2.4.0 dist/input-2.4.0 --team YOUR_TEAM_ID
```

The final command signs the embedded libraries, Python framework, app and disk images. It submits each disk image to Apple, prints the decision log, staples accepted tickets and checks Gatekeeper. Only after both pass does it save the results and new checksums in `dist/input-2.4.0/notarized-2.4.0/`. Test both on clean Macs before publishing. The command leaves the original downloads and GitHub release intact. See [Apple's distribution guide](https://developer.apple.com/documentation/xcode/packaging-mac-software-for-distribution).

### Comparing releases

Use a trusted 2.3.1 checkout and a backup containing `history.jsonl`, `drinks.jsonl`, `stats-capture.jsonl` and, if available, `current-drink.json`. From the app's Python environment, run the following command.

```bash
python benchmark_release.py --baseline /path/to/2.3.1 --source /path/to/legacy-backup --runs 9
```

This runs both versions in separate processes on temporary data. It checks matching dashboard HTML, briefing, full drink records and packet replay before reporting median times. Panel timings cover Python rendering with five simulated mugs. They exclude WebKit painting, radio latency and physical controls.

For comparison with the original JSON tracker, use `python benchmark.py /path/to/old/drinklog.py --source /path/to/legacy-backup --replay 3`. This benchmark also requires an unfinished drink in the backup.

## Drink log

The mug keeps its own log of every drink (pour, target changes, set-downs, a level/temperature sample every 10 minutes, a battery snapshot) and hands it to the first Bluetooth client that asks; this app is that client, so drinks poured while the Mac was away still get recorded when you sit back down. `drinklog.py` decodes it (format in `docs/statistics-stream.md`), merges in the app's own second-by-second readings while connected, and keeps:

- `~/Library/Application Support/EmberMug/ember.sqlite3` — one row per drink (pour time, target, time to target, set-downs, level start→end, ml consumed, abandoned or not);
- `daily.json` — today's summary (cups, ml, first/last pour, averages), for briefings and scripts;
- `status.json` gains a `today` block.

**Left-click the menu bar icon** for the instrument panel: live temperature, fill level and battery, state and ETA, today's totals, one-tap presets, the current drink's temperature trace, and recent cups. **Right-click** (or ctrl-click) for the settings menu, which also shows *Today: 2 cups · 12 oz · poured 11:07*; **Drink Log…** there opens the full page (`drink-log.html`) with every drink and the raw record tape. `python drinklog.py --html out.html` builds the same page; `--from-capture` rebuilds drinks from the retained packet capture for validation.

## Scripts, Raycast, and other agents

Use `--list-mugs` to see IDs. With multiple mugs, specify `--mug` for control commands. Use the stable ID if two mugs have the same display name. Status and reports default to the original mug. Raycast defaults to `primary` and accepts the EMBER_MUG_ID environment variable.

```bash
python ember_mug_app.py --list-mugs
python ember_mug_app.py --mug Kitchen --status --brief
python ember_mug_app.py --mug primary --set-temp 140F
python drinklog.py --mug Kitchen --briefing
```

The examples below assume a single mug. While the app is running it keeps `~/Library/Application Support/EmberMug/status.json` current, and consumes timestamped files in `commands/` in order. Commands expire after 60 seconds. The old `command.json` is still accepted. The script exposes both:

```bash
python ember_mug_app.py --status            # JSON: temps, battery, liquid state, ETA, serial, firmware…
python ember_mug_app.py --status --brief    # "137°F → 140°F · Heating, ready in ~3 min · battery 78%"
python ember_mug_app.py --set-temp 140      # in the app's unit; or 60C / 140F
python ember_mug_app.py --heating-off
python ember_mug_app.py --led blue          # names from the LED menu, or #rrggbb; "off" = white
python ember_mug_app.py --setup             # open the setup window
python ember_mug_app.py --panel             # open the instrument panel (same as clicking the icon)
python ember_mug_app.py --handoff 20        # release the mug to your phone for 20 min
python ember_mug_app.py --takeback          # reconnect now
```

Exit code is 0 when connected, 1 when the app is up but the mug isn't, 2 when the app isn't running. `raycast/ember-mug.sh` is a Raycast Script Command that shows the brief status inline and takes an optional temperature argument; add the `raycast` folder as a Script Directory in Raycast.

## Troubleshooting

**Menu shows "Mug not reachable — retrying"**
The mug is asleep, out of range, or connected to your phone. Lift it, set it on the coaster, or turn off Bluetooth on the phone. The app keeps retrying (5 s → 60 s backoff); **Reconnect** in the menu forces an immediate attempt.

**It never finds the mug**
Open *Add Mug…* and click **Scan**: it lists unregistered mugs with signal strength. If nothing shows, the mug isn't paired with this Mac or your phone still has it. `uv run find_mug.py` does the same from a terminal.

**Solid red LED on the mug**
Low battery. The mug refuses Bluetooth connections in this state; put it on the coaster and wait a few minutes. (Flashing yellow means you held the button into reset mode, 8–10 s; pairing is 5–7 s, blue.)

**Pairing on macOS**
macOS has no "pair" call. It pairs with a Bluetooth LE device when an app reads a protected value from it, and then asks you to confirm with a *"Connection Request from: Ember…"* dialog. The mug only replies to that request for 30 s, so click **Connect** promptly; once it is paired macOS remembers the mug and the app reconnects without pairing mode.

macOS only shows that dialog to a signed app bundle that is registered as a regular app. That is why `build_app.sh` builds a native launcher that runs Python inside the app's own process, and why the bundle is not marked `LSUIElement` (the app hides its Dock icon itself, in code). Use the native app bundle for first pairing. The installer stops if it cannot verify the native launcher.

To pair again (new mug, or you chose *Forget This Device* in Bluetooth settings), put the mug in pairing mode and start the app. The mug has to be out of pairing mode (tap its button) for *Forget This Device* to stick.

**Bluetooth permission**
macOS will ask once for Bluetooth access on behalf of Ember Mug (the app bundle). If you denied it: System Settings → Privacy & Security → Bluetooth.

**Logs**
`~/Library/Logs/EmberMug/ember-mug.log` (also **Open Log** in the menu). The launcher's own output is in `launcher.log` next to it.

## How it works

`ember_mug_app.py` runs a [rumps](https://github.com/jaredks/rumps) menu bar app on the main thread and one BLE `asyncio` loop per mug on separate background threads. python-ember-mug handles the Ember GATT protocol, subscribes to the mug's push-event characteristic, and fires a callback when anything changes; the app marshals those updates onto the main thread and redraws the menu. `build_app.sh` wraps the script in a minimal `.app` whose executable is a small native launcher (`launcher/ember_launcher.c`) that runs Python inside the app's own process, so macOS treats the app as the Bluetooth client and can ask you to confirm pairing. The app hides itself from the Dock by setting the accessory activation policy in code.

## Tested with

Ember Mug 2 (14 oz), firmware 406, hardware 10. The GATT layout is the same across Ember's mugs, cups, tumblers and travel mugs per python-ember-mug, but the drink-log decoder has only been validated against this mug. If yours differs, include the model, firmware version and the output of `--diagnostics` when reporting a problem. Keep raw Bluetooth dumps, history and configuration files private.

## License and disclaimer

MIT — see `LICENSE`.

This is an independent project. It is not affiliated with, endorsed by, or supported by Ember Technologies, Inc. "Ember" is their trademark and is used here only to say which mugs the app works with. The app talks to the mug over the same Bluetooth interface any paired device uses; it does not modify the mug, its firmware, or its settings beyond the temperature, LED, name and unit controls the mug exposes.
