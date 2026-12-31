"""Native settings form and validation, shared across all mug models."""
from math import isfinite
from scheduler import parse_hhmm
from settings import c_to_f


def temperature_f(field, use_f):
    try:
        value = float(field)
    except ValueError:
        value = float("nan")
    if not use_f:
        value = c_to_f(value)
    if not isfinite(value) or not 119.9 <= value <= 145.1:
        raise ValueError("Enter 120–145 °F." if use_f else "Enter 48.9–62.8 °C.")
    return round(value)


def validate(presets, schedule, capacity, battery, minutes, use_f):
    def number(text, low, high, name):
        if not text.isdecimal() or not low <= int(text) <= high:
            raise ValueError(f"{name} must be a whole number from {low} to {high}.")
        return int(text)

    result = {}
    for label, degrees in presets:
        if not label and not degrees:
            continue
        if not label or label.casefold() in {x.casefold() for x in result}:
            raise ValueError("Give each preset a unique name.")
        result[label] = temperature_f(degrees, use_f)
    if not result:
        raise ValueError("Keep at least one temperature preset.")
    rules, used = [], set()
    for label, start, end, degrees in schedule:
        if not any((label, start, end, degrees)):
            continue
        a,b = parse_hhmm(start), parse_hhmm(end)
        if not label or not a or not b or a == b:
            raise ValueError("Each schedule needs a name and distinct start and end times in 24-hour HH:MM format.")
        left, right = a.hour*60+a.minute, b.hour*60+b.minute
        span = {n % 1440 for n in range(left, right if right>left else right+1440)}
        if used & span:
            raise ValueError("Schedule times overlap. Check overnight rules as well.")
        used.update(span)
        rules.append(dict(label=label,start=a.strftime("%H:%M"),end=b.strftime("%H:%M"),temp_f=temperature_f(degrees, use_f)))
    return dict(presets_f=result, schedule=rules,
                capacity_ml=number(capacity, 50, 2000, "Capacity") if capacity else None,
                low_battery_percent=number(battery, 1, 100, "Battery threshold"),
                notify_left_behind_min=number(minutes, 1, 1440, "Untouched minutes"))


def edit(profile, multiple=False):
    from settings_window import SettingsWindow
    window = SettingsWindow.alloc().initWithProfile_(profile)
    window.multiple = multiple
    window.refreshPreview_(None)
    return window.run()
