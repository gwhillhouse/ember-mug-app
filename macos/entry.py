"""Entrypoint for the self-contained Mac download. Keep the signed app read-only."""
import json
import os
from pathlib import Path
import sys

import settings
from storage import atomic_json


def import_primary(root, source):
    """Copy settings for the bound mug only. Never move or rewrite the source."""
    destination = root / "config.json"
    if destination.exists():
        return
    address = json.loads((root / "primary-address.json").read_text())
    if not isinstance(address, str) or not address.strip():
        raise ValueError("The original mug address is missing.")
    config = settings.load_config(source) if source else {"mug_address": address}
    if str(config["mug_address"]).casefold() != address.casefold():
        raise ValueError("Choose the config.json for the mug that owns this history.")
    atomic_json(destination, config)


def first_launch(root):
    if (root / "config.json").exists() or not (root / "primary-address.json").exists():
        return True
    from AppKit import (NSAlert, NSAlertFirstButtonReturn, NSAlertSecondButtonReturn,
                        NSApplication, NSModalResponseOK, NSOpenPanel)

    NSApplication.sharedApplication().activateIgnoringOtherApps_(True)
    while True:
        alert = NSAlert.alloc().init()
        alert.setMessageText_("Keep your Ember Mug settings")
        alert.setInformativeText_(
            "Your mug and drink history are already here. To keep your presets and preferences, "
            "choose config.json from your old Ember Mug project. You can also start with default settings."
        )
        for title in ("Import Settings…", "Use Defaults", "Quit"):
            alert.addButtonWithTitle_(title)
        choice = alert.runModal()
        source = None
        if choice == NSAlertFirstButtonReturn:
            panel = NSOpenPanel.openPanel()
            panel.setMessage_("Choose config.json in your previous Ember Mug project.")
            panel.setAllowsMultipleSelection_(False)
            panel.setAllowedFileTypes_(["json"])
            if panel.runModal() != NSModalResponseOK:
                continue
            source = Path(panel.URL().path())
        elif choice != NSAlertSecondButtonReturn:
            return False
        try:
            import_primary(root, source)
            return True
        except (OSError, ValueError, TypeError, AttributeError) as error:
            problem = NSAlert.alloc().init()
            problem.setMessageText_("Couldn’t import settings")
            problem.setInformativeText_(str(error))
            problem.runModal()


def main(args):
    # Set these before profiles and menu bind their default paths.
    settings.CONFIG_PATH = settings.SUPPORT_DIR / "config.json"
    os.environ["EMBER_MUG_LAUNCHER"] = sys.executable
    from cli import cli

    # The source app starts a simulator as "python script.py --simulate".
    # The packaged executable is already the app.
    if args[:1] == [str(settings.SCRIPT_DIR / "ember_mug_app.py")]:
        args = args[1:]
    if args == ["--self-test"]:
        import menu
        import sqlite3
        from bleak.backends.corebluetooth import client, scanner
        from simulator import simulated_profiles
        from tempfile import TemporaryDirectory

        if not menu.HAVE_WEBKIT or settings.launcher_command() != [sys.executable]:
            raise RuntimeError("Missing WebKit or incorrect launcher")
        if menu.CONFIG_PATH != settings.SUPPORT_DIR / "config.json":
            raise RuntimeError("Incorrect settings location")
        with TemporaryDirectory() as tmp:
            if len(simulated_profiles(Path(tmp), 2).items) != 2:
                raise RuntimeError("Simulator failed")
        print("Ember Mug", settings.__version__, "self-test passed")
        return 0
    if not args:
        handle = settings.acquire_instance(settings.SUPPORT_DIR)
        if handle is None:
            return 0
        with handle:
            if first_launch(settings.SUPPORT_DIR):
                from menu import run_app
                run_app()
        return 0
    return cli(args)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
