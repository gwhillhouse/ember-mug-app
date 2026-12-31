"""Format the real status item and its settings preview with the same rules."""
from settings import c_to_f

OPTIONS = (
    ("icon", "Icon"), ("name", "Mug name"),
    ("current", "Current temperature"), ("target", "Target temperature"),
    ("state", "Heating or cooling"), ("battery", "Battery"),
    ("level", "Fill level"), ("eta", "Time to target"),
)
DEFAULT = ("icon", "current", "state")
ARROWS = {"heating": "▲", "cooling": "▼", "target_temperature": "✓"}


def selection(fields):
    """None preserves the original automatic display, including multi-mug names."""
    if isinstance(fields, list):
        return [key for key, _ in OPTIONS if key in fields] or None
    return None


def format_item(fields, icon, label, use_f, reading, *, multiple=False, simulated=False):
    selected = selection(fields)
    keys = selected or DEFAULT
    symbol = "icon" in keys and not icon
    parts = []
    if simulated:
        parts.append("Demo")
    if "icon" in keys and icon:
        parts.append(icon)
    if "name" in keys or (selected is None and multiple):
        parts.append(label[:12])
    if keys == ["icon"]:
        return symbol, " ".join(parts)
    if not reading.get("connected"):
        parts.append(reading.get("offline") or "Offline")
        return symbol, " ".join(parts)

    def degrees(c):
        return f"{c_to_f(c):.0f}°F" if use_f else f"{c:.1f}°C"

    state = reading.get("liquid_state")
    idle = state in ("empty", "standby", "filling")
    text = []
    current, target = reading.get("current_c"), reading.get("target_c")
    if "current" in keys:
        if idle:
            text.append(reading.get("liquid_state_label") or state.title())
        elif current is not None:
            text.append(degrees(current))
    if "target" in keys and target is not None:
        goal = degrees(target) if target else "Off"
        if text and not idle:
            text[-1] += " → " + goal
        else:
            text.append("Target " + goal)
    if "state" in keys:
        if "current" not in keys:
            text.append(reading.get("liquid_state_label") or "Connected")
        elif text and state in ARROWS:
            text[-1] += " " + ARROWS[state]
    battery = reading.get("battery_percent")
    if "battery" in keys and battery is not None:
        text.append(f"{battery:.0f}%" + (" ⚡︎" if reading.get("charging") else ""))
    level = reading.get("liquid_level_percent")
    if "level" in keys and level is not None:
        text.append(f"{level:.0f}% full")
    eta = reading.get("eta_seconds")
    if "eta" in keys and eta and eta > 0 and state in ("heating", "cooling"):
        text.append(f"~{max(1, round(eta / 60))} min")
    if text:
        parts.append(" · ".join(text))
    elif not parts and not symbol:
        parts.append(reading.get("liquid_state_label") or "Connected")
    return symbol, " ".join(parts)
