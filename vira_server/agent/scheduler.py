"""Minimal cron matching for the agent schedule engine."""

from __future__ import annotations

from datetime import datetime


def cron_matches(cron: str, moment: datetime) -> bool:
    fields = (cron or "").split()
    if len(fields) != 5:
        return False
    minute, hour, day, month, weekday = fields
    values = (
        moment.minute,
        moment.hour,
        moment.day,
        moment.month,
        (moment.weekday() + 1) % 7,
    )
    return all(
        _field_matches(field, value)
        for field, value in zip(
            (minute, hour, day, month, weekday),
            values,
        )
    )


def _field_matches(field: str, value: int) -> bool:
    for part in field.split(","):
        part = part.strip()
        if not part:
            continue
        if part == "*":
            return True
        if part.startswith("*/"):
            try:
                step = int(part[2:])
            except ValueError:
                continue
            if step > 0 and value % step == 0:
                return True
            continue
        if "-" in part:
            start, _, end = part.partition("-")
            try:
                if int(start) <= value <= int(end):
                    return True
            except ValueError:
                continue
            continue
        try:
            if int(part) == value:
                return True
        except ValueError:
            continue
    return False
