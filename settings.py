from __future__ import annotations

import fcntl
import json
import logging
import os
import plistlib
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Optional

APP_NAME = "Ember Mug"
__version__ = "2.4.0"
BUNDLE_ID = "com.gwhillhouse.ember-mug"
SCRIPT_DIR = Path(__file__).resolve().parent
CONFIG_PATH = SCRIPT_DIR / "config.json"
LOG_DIR = Path.home() / "Library" / "Logs" / "EmberMug"
LOG_PATH = LOG_DIR / "ember-mug.log"
SUPPORT_DIR = Path.home() / "Library" / "Application Support" / "EmberMug"
STATUS_PATH = SUPPORT_DIR / "status.json"
STATS_CAPTURE_PATH = SUPPORT_DIR / "stats-capture.jsonl"  # raw fc540013 notifications, for reverse engineering
LAUNCH_AGENT_PATH = Path.home() / "Library" / "LaunchAgents" / f"{BUNDLE_ID}.plist"

# Ember's supported heating range (the mug clamps anything outside this).
MIN_TEMP_C, MAX_TEMP_C = 49.0, 63.0
MIN_TEMP_F, MAX_TEMP_F = 120, 145

DEFAULT_PRESETS_F = {"Cold": 120, "Warm": 130, "Hot": 140, "Very Hot": 145}
LEGACY_PRESET_KEYS = {"cold": "Cold", "warm": "Warm", "hot": "Hot", "very_hot": "Very Hot", "max": "Max"}

LED_COLOURS = [
    ("White (Default)", (255, 255, 255)),
    ("Red", (255, 0, 0)),
    ("Orange", (255, 100, 0)),
    ("Yellow", (255, 200, 0)),
    ("Green", (0, 255, 0)),
    ("Cyan", (0, 255, 255)),
    ("Blue", (0, 0, 255)),
    ("Purple", (128, 0, 255)),
    ("Pink", (255, 0, 128)),
]
LED_BY_NAME = {label.split(" ")[0].lower(): rgb for label, rgb in LED_COLOURS}

DEFAULT_CONFIG: dict[str, Any] = {
    "mug_address": "",
    "nickname": "",
    "capacity_ml": None,
    "detected_capacity_ml": None,
    "detected_model": None,
    "temperature_unit": "F",
    "menu_icon": "",  # "" = SF Symbol cup icon; set to text/emoji (e.g. "🫖") to use that instead
    "menu_bar_fields": None,  # Automatic, or a per-mug list of visible items.
    "presets_f": DEFAULT_PRESETS_F,
    "full_refresh_seconds": 60,
    "scan_timeout_seconds": 15,
    "notify_on_perfect": True,
    "notify_low_battery": True,
    "low_battery_percent": 20,
    "notify_left_behind": True,   # nudge when a full mug sits at target, untouched, for notify_left_behind_min
    "notify_left_behind_min": 20,
    "led_colour": None,
    "sync_unit_to_mug": True,
    "auto_schedule": False,
    # Time-of-day targets, applied when the mug is refilled (empty -> filling/heating) if auto_schedule is on.
    "schedule": [
        {"label": "Morning", "start": "05:00", "end": "11:00", "temp_f": 140},
        {"label": "Afternoon", "start": "11:00", "end": "17:00", "temp_f": 135},
        {"label": "Evening", "start": "17:00", "end": "23:00", "temp_f": 130},
    ],
    "history_hours": 12,
}

log = logging.getLogger("ember-mug")


# --------------------------------------------------------------------------- #
# Config / logging / small helpers (no GUI imports here so --status stays light)
# --------------------------------------------------------------------------- #


def setup_logging() -> None:
    from logging.handlers import RotatingFileHandler

    LOG_DIR.mkdir(parents=True, exist_ok=True)
    launcher = LOG_DIR / "launcher.log"
    if launcher.exists() and launcher.stat().st_size >= 1_000_000:
        launcher.replace(LOG_DIR / "launcher.log.1")
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s", "%Y-%m-%d %H:%M:%S")
    handler = RotatingFileHandler(LOG_PATH, maxBytes=1_000_000, backupCount=3)
    handler.setFormatter(fmt)
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    root.addHandler(handler)
    if not os.environ.get("EMBER_MUG_LAUNCHER"):
        root.addHandler(logging.StreamHandler(sys.stdout))
    logging.getLogger("bleak_retry_connector").setLevel(logging.WARNING)


def load_config(path=CONFIG_PATH) -> dict[str, Any]:
    config = json.loads(json.dumps(DEFAULT_CONFIG))  # deep copy
    if path.exists():
        try:
            with open(path) as f:
                user = json.load(f)
        except json.JSONDecodeError as e:
            log.error("config.json is invalid JSON (%s)", e)
            raise ValueError(f"Invalid mug settings in {path}") from e
        config.update({k: v for k, v in user.items() if k in DEFAULT_CONFIG})
        if "default_temp_presets" in user and "presets_f" not in user:  # original config format
            config["presets_f"] = {LEGACY_PRESET_KEYS.get(k, k.title()): v for k, v in user["default_temp_presets"].items()}

    if config["mug_address"] in ("YOUR-MUG-MAC-ADDRESS-HERE", None):
        config["mug_address"] = ""

    presets: dict[str, int] = {}
    for label, value in (config.get("presets_f") or {}).items():
        try:
            presets[str(label)] = max(MIN_TEMP_F, min(MAX_TEMP_F, int(value)))
        except (TypeError, ValueError):
            log.warning("Preset %r is not a number; skipping", label)
    config["presets_f"] = presets or dict(DEFAULT_PRESETS_F)

    if config["temperature_unit"] not in ("F", "C"):
        config["temperature_unit"] = "F"
    if not isinstance(config.get("schedule"), list):
        config["schedule"] = []
    return config


def c_to_f(temp_c: float) -> float:
    return temp_c * 9 / 5 + 32


def f_to_c(temp_f: float) -> float:
    return (temp_f - 32) * 5 / 9


def notify(title: str, message: str) -> None:
    """Post a macOS notification without needing a signed bundle."""
    script = "on run argv\ndisplay notification (item 1 of argv) with title (item 2 of argv)\nend run"
    try:
        subprocess.Popen(["osascript", "-e", script, "--", message, title], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError as e:
        log.warning("Notification failed: %s", e)


def acquire_instance(root):
    """Hold this descriptor until the real app exits. Never unlink the lock inode."""
    root.mkdir(parents=True, exist_ok=True)
    handle = (root / "app.lock").open("a")
    try:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        handle.close()
        return None
    return handle


def _save_login(plist):
    with tempfile.NamedTemporaryFile(dir=LAUNCH_AGENT_PATH.parent, delete=False) as f:
        path = Path(f.name)
        try:
            plistlib.dump(plist, f)
            f.close()
            path.replace(LAUNCH_AGENT_PATH)
        finally:
            path.unlink(missing_ok=True)


def repair_login():
    """Migrate only our existing LaunchAgent. Do not start another app at login repair."""
    launcher = os.environ.get("EMBER_MUG_LAUNCHER")
    if not launcher or not Path(launcher).is_file() or not login_item_installed():
        return False
    try:
        plist = plistlib.loads(LAUNCH_AGENT_PATH.read_bytes())
        if not isinstance(plist, dict) or plist.get("Label") != BUNDLE_ID:
            return False
        if plist.get("ProgramArguments") == [launcher] and "Program" not in plist:
            return False
        plist.pop("Program", None)
        plist["ProgramArguments"] = [launcher]
        _save_login(plist)
        log.info("Repaired Ember launcher path for the next login")
        return True
    except (OSError, ValueError, plistlib.InvalidFileException):
        log.exception("Unable to repair Start at Login")
        return False


def launcher_command() -> list[str]:
    launcher = os.environ.get("EMBER_MUG_LAUNCHER")
    if launcher and Path(launcher).exists():
        return [launcher]
    return [sys.executable, str(SCRIPT_DIR / "ember_mug_app.py")]


def login_item_installed() -> bool:
    return LAUNCH_AGENT_PATH.exists()


def set_login_item(enabled: bool) -> None:
    uid = os.getuid()
    if enabled:
        LAUNCH_AGENT_PATH.parent.mkdir(parents=True, exist_ok=True)
        plist = {
            "Label": BUNDLE_ID,
            "ProgramArguments": launcher_command(),
            "RunAtLoad": True,
            "KeepAlive": False,
            "AbandonProcessGroup": True,
            "ProcessType": "Interactive",
            "StandardOutPath": str(LOG_DIR / "launchagent.log"),
            "StandardErrorPath": str(LOG_DIR / "launchagent.log"),
        }
        _save_login(plist)
        subprocess.run(["launchctl", "bootstrap", f"gui/{uid}", str(LAUNCH_AGENT_PATH)], check=False)
        log.info("Installed login item %s", LAUNCH_AGENT_PATH)
    else:
        subprocess.run(["launchctl", "bootout", f"gui/{uid}/{BUNDLE_ID}"], check=False)
        try:
            LAUNCH_AGENT_PATH.unlink()
        except FileNotFoundError:
            pass
        log.info("Removed login item")


def read_status_file(path=STATUS_PATH) -> Optional[dict[str, Any]]:
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError):
        return None


def stepped_target(target_c, use_f, direction):
    """A single display-unit step from an active target. Zero is a separate action."""
    from math import isfinite
    if (direction not in ("up", "down") or not isinstance(target_c, (int, float))
            or not isfinite(target_c) or not MIN_TEMP_C - .15 <= target_c <= MAX_TEMP_C + .15):
        return None
    delta = 1 if direction == "up" else -1
    if use_f:
        degree = max(MIN_TEMP_F, min(MAX_TEMP_F, round(c_to_f(target_c)) + delta))
        new = f_to_c(degree)
    else:
        new = round(target_c + delta, 1)
    new = max(MIN_TEMP_C, min(MAX_TEMP_C, new))
    if (new - target_c) * delta < .05:
        return None
    return new
