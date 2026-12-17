from __future__ import annotations

import json
import logging
import os
import plistlib
import subprocess
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any, Optional

APP_NAME = "Ember Mug"
__version__ = "2.1.0"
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
    "temperature_unit": "F",
    "menu_icon": "",  # "" = SF Symbol cup icon; set to text/emoji (e.g. "🫖") to use that instead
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


def load_config() -> dict[str, Any]:
    config = json.loads(json.dumps(DEFAULT_CONFIG))  # deep copy
    if CONFIG_PATH.exists():
        try:
            with open(CONFIG_PATH) as f:
                user = json.load(f)
        except json.JSONDecodeError as e:
            log.error("config.json is invalid JSON (%s); using defaults", e)
            user = {}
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


def save_config(config: dict[str, Any]) -> None:
    try:
        from storage import atomic_json
        atomic_json(CONFIG_PATH, config)
    except OSError as e:
        log.warning("Could not save config.json: %s", e)


def c_to_f(temp_c: float) -> float:
    return temp_c * 9 / 5 + 32


def f_to_c(temp_f: float) -> float:
    return (temp_f - 32) * 5 / 9


def notify(title: str, message: str) -> None:
    """Post a macOS notification without needing a signed bundle."""
    script = 'display notification "{}" with title "{}"'.format(message.replace('"', '\\"'), title.replace('"', '\\"'))
    try:
        subprocess.Popen(["osascript", "-e", script], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError as e:
        log.warning("Notification failed: %s", e)


def launcher_command() -> list[str]:
    launcher = os.environ.get("EMBER_MUG_LAUNCHER")
    if launcher and Path(launcher).exists():
        return [launcher]
    return [sys.executable, str(Path(__file__).resolve())]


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
        with open(LAUNCH_AGENT_PATH, "wb") as f:
            plistlib.dump(plist, f)
        subprocess.run(["launchctl", "bootstrap", f"gui/{uid}", str(LAUNCH_AGENT_PATH)], check=False)
        log.info("Installed login item %s", LAUNCH_AGENT_PATH)
    else:
        subprocess.run(["launchctl", "bootout", f"gui/{uid}/{BUNDLE_ID}"], check=False)
        try:
            LAUNCH_AGENT_PATH.unlink()
        except FileNotFoundError:
            pass
        log.info("Removed login item")


def read_status_file() -> Optional[dict[str, Any]]:
    try:
        with open(STATUS_PATH) as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError):
        return None
