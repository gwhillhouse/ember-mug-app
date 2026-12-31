"""Manual release checks. Never run on startup or open a URL from release metadata."""
import json
import re
from urllib.request import Request, urlopen

from settings import __version__

RELEASES = "https://github.com/gwhillhouse/ember-mug-app/releases/latest"
API = "https://api.github.com/repos/gwhillhouse/ember-mug-app/releases/latest"


def newer_release(data, installed=__version__):
    tag = data.get("tag_name") if isinstance(data, dict) else None
    if not isinstance(tag, str) or not re.fullmatch(r"v[0-9]{1,6}\.[0-9]{1,6}\.[0-9]{1,6}", tag):
        raise ValueError("Invalid release tag")
    if data.get("draft") or data.get("prerelease"):
        raise ValueError("Expected a stable release")

    def version(value):
        return tuple(int(x) for x in value.split("."))

    return tag[1:] if version(tag[1:]) > version(installed) else None


def check():
    request = Request(API, headers={"User-Agent": "Ember-Mug/" + __version__,
                                    "Accept": "application/vnd.github+json"})
    with urlopen(request, timeout=8) as response:
        return newer_release(json.loads(response.read(512 * 1024)))
