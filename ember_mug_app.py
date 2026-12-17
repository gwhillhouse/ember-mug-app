#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = [
#     "rumps>=0.4.0",
#     "python-ember-mug>=1.2.1",
#     "pyobjc-framework-WebKit>=10",
# ]
# ///

"""
Ember Mug Menu Bar App - macOS control for Ember smart mugs.

Built on python-ember-mug, so the mug pushes changes to us (temperature,
battery, liquid state) instead of us hammering it with reads every few seconds.

Run the menu bar app:      python ember_mug_app.py
Read status from scripts:  python ember_mug_app.py --status
Control from scripts:      python ember_mug_app.py --set-temp 140 | --led red | --heating-off

https://github.com/gwhillhouse/ember-mug-app
"""

from cli import cli
import sys

if __name__ == "__main__":
    sys.exit(cli(sys.argv[1:]))
