"""Native settings form and validation, shared across all mug models."""
from math import isfinite
from scheduler import parse_hhmm
from settings import c_to_f, f_to_c


def validate(presets, schedule, capacity, battery, minutes, use_f):
    def number(text, low, high, name):
        if not text.isdecimal() or not low <= int(text) <= high:
            raise ValueError(f"{name} must be a whole number from {low} to {high}.")
        return int(text)

    def temp(field):
        try:
            value = float(field)
        except ValueError:
            value = float("nan")
        if not use_f:
            value = c_to_f(value)
        if not isfinite(value) or not 119.9 <= value <= 145.1:
            raise ValueError("Enter 120–145 °F." if use_f else "Enter 48.9–62.8 °C.")
        return round(value)

    result = {}
    for label, degrees in presets:
        if not label and not degrees:
            continue
        if not label or label.casefold() in {x.casefold() for x in result}:
            raise ValueError("Give each preset a unique name.")
        result[label] = temp(degrees)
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
        rules.append(dict(label=label,start=a.strftime("%H:%M"),end=b.strftime("%H:%M"),temp_f=temp(degrees)))
    return dict(presets_f=result, schedule=rules,
                capacity_ml=number(capacity, 50, 2000, "Capacity") if capacity else None,
                low_battery_percent=number(battery, 1, 100, "Battery threshold"),
                notify_left_behind_min=number(minutes, 1, 1440, "Untouched minutes"))


def edit(profile):
    from AppKit import NSAlert, NSAlertFirstButtonReturn, NSView, NSTextField, NSScrollView, NSMakeRect, NSFont, NSMakePoint
    cfg = profile.config
    use_f = cfg["temperature_unit"]=="F"
    unit = "°F" if use_f else "°C"
    def degrees(f):
        return str(f) if use_f else f"{f_to_c(float(f)):.1f}"

    preset_rows = [(k, degrees(v)) for k,v in cfg["presets_f"].items()] + [("", "")]*2
    schedule_rows = [(r.get("label","Rule"),r["start"],r["end"],degrees(r["temp_f"]))
                     for r in cfg["schedule"]] + [("", "", "", "")]*2
    height = 32*(len(preset_rows)+len(schedule_rows)+6)+12
    view = NSView.alloc().initWithFrame_(NSMakeRect(0,0,448,height))
    scroll = NSScrollView.alloc().initWithFrame_(NSMakeRect(0,0,474,min(380,height)))
    scroll.setHasVerticalScroller_(True)
    scroll.setDocumentView_(view)
    y = height - 32
    fields = []
    def field(x, w, value, name):
        item = NSTextField.alloc().initWithFrame_(NSMakeRect(x,y,w,24))
        item.setStringValue_(str(value))
        item.setAccessibilityLabel_(name)
        view.addSubview_(item)
        if fields:
            fields[-1].setNextKeyView_(item)
        fields.append(item)
        return item
    def label(x,w,text):
        item = NSTextField.labelWithString_(text)
        item.setFont_(NSFont.boldSystemFontOfSize_(12))
        item.setFrame_(NSMakeRect(x,y,w,22))
        view.addSubview_(item)

    label(4,212,"Temperature presets")
    label(346,92,unit)
    y -= 32
    presets = []
    for i,(name,value) in enumerate(preset_rows,1):
        presets.append((field(4,332,name,f"Preset {i}"),field(346,92,value,f"Preset {i} {unit}")))
        y -= 32
    for x,w,text in [(4,146,"Schedule"),(164,84,"From"),(255,84,"Until"),(346,92,unit)]:
        label(x,w,text)
    y -= 32
    schedule = []
    for i,row in enumerate(schedule_rows,1):
        schedule.append([field(x,w,v,f"Schedule {i} {name}") for (x,w,name),v in
                         zip([(4,150,"name"),(164,81,"from"),(255,81,"until"),(346,92,unit)],row)])
        y -= 32
    y -= 8
    extra = []
    for text, key in [("Capacity in ml (blank for automatic)", "capacity_ml"),
                      ("Low battery threshold (%)","low_battery_percent"),
                      ("Untouched drink reminder (minutes)","notify_left_behind_min")]:
        label(4,336,text)
        extra.append(field(346,92,cfg[key] or "",text))
        y -= 32
    alert = NSAlert.alloc().init()
    alert.setMessageText_(f"{profile.label} · Settings")
    alert.setInformativeText_("Use 24-hour times. Clear an entire row to remove it. Temperatures are saved to the nearest °F.")
    alert.addButtonWithTitle_("Save")
    alert.addButtonWithTitle_("Cancel")
    alert.setAccessoryView_(scroll)
    alert.window().setInitialFirstResponder_(fields[0])
    view.scrollPoint_(NSMakePoint(0,max(0,height-380)))
    def values(row):
        return [str(x.stringValue()).strip() for x in row]
    while alert.runModal() == NSAlertFirstButtonReturn:
        try:
            return validate(list(map(values,presets)),list(map(values,schedule)),*values(extra),use_f)
        except ValueError as exc:
            alert.setInformativeText_(str(exc))
    return None
