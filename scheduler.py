from __future__ import annotations
from datetime import datetime, time as dtime
from typing import Optional, Any

def parse_hhmm(value: str) -> Optional[dtime]:
    try:
        hh, mm = value.split(":")
        return dtime(int(hh), int(mm))
    except (ValueError, AttributeError):
        return None


def schedule_rule_for(config: dict[str, Any], now: Optional[datetime] = None) -> Optional[dict[str, Any]]:
    """Return the schedule rule covering `now`, if any (rules may wrap past midnight)."""
    now = now or datetime.now()
    t = now.time()
    for rule in config.get("schedule", []):
        start, end = parse_hhmm(rule.get("start", "")), parse_hhmm(rule.get("end", ""))
        if not start or not end or "temp_f" not in rule:
            continue
        inside = start <= t < end if start <= end else (t >= start or t < end)
        if inside:
            return rule
    return None
