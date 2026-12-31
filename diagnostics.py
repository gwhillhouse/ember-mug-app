"""Troubleshooting reports exclude names, addresses, serial numbers, packets and drink logs."""

from settings import __version__


def explain(error, refused=False):
    reason = getattr(getattr(error, "reason", None), "name", "")
    text = str(error).lower()
    if reason.startswith("DENIED") or any(x in text for x in ("access is denied", "not authorized", "restricted")):
        return "permission", "Check Ember Mug access in System Settings → Privacy & Security → Bluetooth."
    if reason == "POWERED_OFF" or "turned off" in text or "powered off" in text:
        return "radio_off", "Turn Bluetooth on in System Settings."
    if reason in ("NO_BLUETOOTH", "NO_BLE_CENTRAL_ROLE") or "unsupported" in text:
        return "unsupported", "No supported Bluetooth adapter found."
    if refused:
        return "connection_failed", "Mug found but connection failed. Check whether a phone is using it."
    if isinstance(error, TimeoutError):
        return "timeout", "Bluetooth timed out. Bring the mug closer and retry."
    if "disconnected" in text:
        return "disconnected", "Connection lost. Wake the mug or check its charge."
    return "unavailable", "Mug unavailable. Wake it, check its range, or disconnect your phone."


def report(snapshot):
    # Package discovery is only needed when the user requests diagnostics.
    import platform
    from importlib.metadata import PackageNotFoundError, version

    packages = {}
    for package in ("bleak", "python-ember-mug", "rumps"):
        try:
            packages[package] = version(package)
        except PackageNotFoundError:
            packages[package] = "unavailable"
    return {"version": __version__, "macOS": platform.mac_ver()[0], "python": platform.python_version(),
            "packages": packages, **{key: snapshot.get(key) for key in (
                "phase", "connected", "simulation", "issue", "attempts", "last_seen",
                "last_battery", "model_source", "coaster_status", "capacity_ml", "capacity_source", "write_error", "command_state")}}
