"""Stable local mug identities. The original mug keeps the legacy paths."""
from dataclasses import dataclass, field
from threading import Lock
from pathlib import Path
import hashlib
from copy import deepcopy
import json

from settings import SUPPORT_DIR, CONFIG_PATH, load_config, log
from storage import atomic_json


def identity(address):
    return hashlib.sha256(address.strip().casefold().encode()).hexdigest()[:16]


@dataclass(frozen=True)
class Profile:
    key: str
    root: Path
    path: Path
    address: str
    config: dict
    _save_lock: Lock = field(default_factory=Lock, compare=False, repr=False)

    @property
    def label(self):
        return self.config.get("nickname", "").strip() or f"Mug {self.address[-4:].upper()}"

    @property
    def capacity(self):
        for key in ("capacity_ml", "detected_capacity_ml"):
            value = self.config.get(key)
            if isinstance(value, int) and 50 <= value <= 2000:
                return value
        return 414

    def save(self):
        if self.config["mug_address"].casefold() != self.address.casefold():
            raise ValueError("A mug profile cannot be assigned to a different device.")
        with self._save_lock:
            atomic_json(self.path, dict(self.config))


class Profiles:
    def __init__(self, root=SUPPORT_DIR, primary=CONFIG_PATH):
        self.root, self.primary = root, primary
        self.simulated = False
        self.transports = {}
        self.items = {}
        self.archived = {}
        self.binding = root / "primary-address.json"
        config = load_config(primary)
        address = config["mug_address"]
        if self.binding.exists():
            bound = json.loads(self.binding.read_text())
            if address.casefold() != bound.casefold():
                raise ValueError("Restore the original mug_address in config.json before using this history.")
        if address:
            self.items["primary"] = Profile("primary", root, primary, address, config)
        for path in sorted((root / "mugs").glob("*/config.json")):
            try:
                cfg = load_config(path)
                addr = cfg["mug_address"]
                key = identity(addr)
                if not addr or key != path.parent.name or self.contains(addr):
                    raise ValueError("address does not match profile")
                self.items[key] = Profile(key, path.parent, path, addr, cfg)
            except (ValueError, OSError, TypeError, AttributeError) as exc:
                log.error("Skipping %s: %s", path, exc)

        for key, item in list(self.items.items()):
            if (item.root / "archived.json").exists():
                self.archived[key] = self.items.pop(key)

    def archive(self, key):
        item = self.items[key]
        atomic_json(item.root / "archived.json", {"address":item.address})
        self.archived[key] = self.items.pop(key)

    def restore(self, key):
        item = self.archived[key]
        (item.root / "archived.json").unlink()
        self.items[key] = self.archived.pop(key)
        return item

    def bind_primary(self):
        if "primary" in self.items and not self.binding.exists():
            atomic_json(self.binding, self.items["primary"].address)

    def contains(self, address):
        return any(p.address.casefold() == address.casefold() for p in (*self.items.values(), *self.archived.values()))

    def add(self, address, name, unit, *, replace=None, detected_model=None):
        address = address.strip()
        if not address or self.contains(address):
            raise ValueError("That mug is already registered or has no Bluetooth address.")
        if "primary" not in self.items and "primary" not in self.archived:
            key, root, path = "primary", self.root, self.primary
        else:
            key = identity(address)
            root = self.root / "mugs" / key
            path = root / "config.json"
            if path.exists():
                raise ValueError("A profile already exists. Check its settings before reconnecting.")
        cfg = load_config(path)
        if replace:
            if replace not in self.items:
                raise ValueError("That mug is no longer active.")
            previous = self.items[replace]
            cfg.update(deepcopy(previous.config))
            cfg.update(capacity_ml=None, detected_capacity_ml=None)
            name = name or previous.label
        cfg.update(detected_model=detected_model, mug_address=address, nickname=name.strip()[:32], temperature_unit=unit)
        profile = Profile(key, root, path, address, cfg)
        profile.save()
        self.items[key] = profile
        self.bind_primary()
        if replace:
            self.archive(replace)
        return profile

    def resolve(self, selector=None, *, include_archived=False):
        choices = {**self.archived, **self.items} if include_archived else self.items
        if not selector:
            selector = "primary"
        if selector in choices:
            return choices[selector]
        matches = [p for p in choices.values() if p.label.casefold() == selector.casefold()]
        if len(matches) != 1:
            raise ValueError("Unknown or ambiguous mug. Use --list-mugs and select a mug ID.")
        return matches[0]
