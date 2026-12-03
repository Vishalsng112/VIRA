"""Explainable insight reports (API v2).

The v1 endpoints return one aggregate window. This module adds the v2 contract:
daily/weekly periods, current-vs-previous comparisons, trends, and
recommendations whose evidence points at an aggregate metric and a date range.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from vira.devices.core import store as device_store
from vira.devices.insights.aggregate import aggregate_events
from vira.devices.insights.rollup import list_daily
from vira.devices.insights.service import load_events
from vira.devices.insights import store as insight_store

_MAX_DAYS = 90
_DAILY_METRICS = (
    "app_ms", "screen_ms", "unlocks", "focus_ms", "distraction_ms",
    "focus_sessions", "focus_score",
)
_COMPARISON_METRICS = (
    "app_ms", "screen_ms", "unlocks", "focus_ms", "focus_sessions", "focus_score",
)


def _window(days: int):
    days = min(max(int(days), 1), _MAX_DAYS)
    today = datetime.now(timezone.utc).date()
    start = today - timedelta(days=days - 1)
    previous_end = start - timedelta(days=1)
    previous_start = previous_end - timedelta(days=days - 1)
    return days, start, today, previous_start, previous_end


def _day(event: Dict[str, Any]) -> str:
    return str(event.get("occurred_at") or "")[:10]


def _in_window(event: Dict[str, Any], start, end) -> bool:
    day = _day(event)
    return bool(day) and start.isoformat() <= day <= end.isoformat()


def _fill_daily(rows: List[Dict[str, Any]], device_id: str, start, end) -> List[Dict[str, Any]]:
    by_day = {row.get("date"): row for row in rows}
    filled: List[Dict[str, Any]] = []
    day = start
    while day <= end:
        key = day.isoformat()
        row = by_day.get(key) or {}
        focus_ms = int(row.get("focus_ms", 0))
        distraction_ms = int(row.get("distraction_ms", 0))
        total_focus = focus_ms + distraction_ms
        item = {
            "date": key,
            "app_ms": int(row.get("app_ms", 0)),
            "screen_ms": int(row.get("screen_ms", 0)),
            "unlocks": int(row.get("unlocks", 0)),
            "focus_ms": focus_ms,
            "distraction_ms": distraction_ms,
            "focus_sessions": int(row.get("focus_sessions", 0)),
            "focus_score": round(focus_ms / total_focus * 100) if total_focus else 0,
            "aggregate_row": {
                "source": "insight_daily",
                "device_id": device_id,
                "day": key,
            },
        }
        filled.append(item)
        day += timedelta(days=1)
    return filled


def _comparison(current: int, previous: int, previous_available: bool) -> Dict[str, Any]:
    delta = int(current) - int(previous)
    if not previous_available:
        percent = None
    elif previous:
        percent = round(delta / previous * 100, 1)
    else:
        percent = None if delta == 0 else 100.0
    return {
        "current": int(current),
        "previous": int(previous),
        "delta": delta,
        "delta_percent": percent,
        "direction": "up" if delta > 0 else "down" if delta < 0 else "flat",
        "previous_available": previous_available,
    }


def _comparisons(current: Dict[str, Any], previous: Dict[str, Any],
                 previous_available: bool) -> Dict[str, Any]:
    current_totals = current.get("totals") or {}
    previous_totals = previous.get("totals") or {}
    return {
        metric: _comparison(
            current_totals.get(metric, 0), previous_totals.get(metric, 0),
            previous_available,
        )
        for metric in _COMPARISON_METRICS
    }


def _daily_rows(daily: List[Dict[str, Any]], metric: str) -> List[Dict[str, Any]]:
    return [
        {
            "date": row["date"],
            "source": "insight_daily",
            "device_id": row["aggregate_row"]["device_id"],
            "metric": metric,
            "value": row.get(metric, 0),
        }
        for row in daily
    ]


def _recommendations(*, device_id: str, days: int, start, end,
                     current: Dict[str, Any], previous: Dict[str, Any],
                     comparisons: Dict[str, Any], daily: List[Dict[str, Any]],
                     include_apps: bool) -> List[Dict[str, Any]]:
    totals = current.get("totals") or {}
    focus = current.get("focus") or {}
    health = current.get("health") or {}
    battery = current.get("battery") or {}
    categories = current.get("categories") or []
    recommendations: List[Dict[str, Any]] = []

    def add(identifier: str, kind: str, severity: str, title: str, detail: str,
            aggregate: str, value: Any, unit: str,
            *, metric: Optional[str] = None,
            comparison: Optional[Dict[str, Any]] = None) -> None:
        rows = _daily_rows(daily, metric) if metric else [
            {
                "date": row["date"],
                "source": "insight_daily",
                "device_id": device_id,
                "metric": aggregate,
                "value": row.get(aggregate.split(".")[-1], 0),
            }
            for row in daily
        ]
        evidence = {
            "source": "insight_daily",
            "device_id": device_id,
            "aggregate": aggregate,
            "value": value,
            "unit": unit,
            "date_from": start.isoformat(),
            "date_to": end.isoformat(),
            "rows": rows,
        }
        if comparison is not None:
            evidence["comparison"] = comparison
        recommendations.append({
            "id": identifier,
            "kind": kind,
            "severity": severity,
            "title": title,
            "detail": detail,
            "evidence": evidence,
        })

    score = int(focus.get("score", 0))
    if score and score < 50:
        add(
            "focus_score_low", "focus", "warning",
            "Protect a focus block",
            f"Focus score was {score}% for the last {days} day(s).",
            "focus.score", score, "percent", metric="focus_score",
        )

    for category_row in categories:
        category = category_row.get("category", "other")
        share = (
            round(category_row["foreground_ms"] / totals["app_ms"] * 100)
            if totals.get("app_ms") else 0
        )
        if category in {"social", "games", "entertainment"} and share >= 30:
            add(
                "category_dominates", "balance", "info",
                f"{category.title()} took significant app time",
                f"{category} was {share}% of app time in this window.",
                f"categories.{category}.foreground_ms",
                int(category_row["foreground_ms"]), "ms", metric="app_ms",
            )
            break

    storage = health.get("storage_percent")
    warnings = health.get("warnings") or []
    if (isinstance(storage, (int, float)) and storage >= 90) or warnings:
        value = storage if isinstance(storage, (int, float)) else warnings[0]
        add(
            "device_health", "health", "warning",
            "Device needs attention",
            "; ".join(warnings[:2]) or f"Storage is {storage}% full.",
            "health.storage_percent" if isinstance(storage, (int, float))
            else "health.warnings",
            value, "percent" if isinstance(storage, (int, float)) else "text",
        )

    level = battery.get("level_percent")
    if isinstance(level, (int, float)) and level <= 20 and not battery.get("charging"):
        add(
            "battery_low", "battery", "warning",
            "Charge before the next session",
            f"Battery was {level}% and not charging at the last report.",
            "battery.level_percent", level, "percent",
        )

    screen = comparisons.get("screen_ms") or {}
    if screen.get("previous_available") and (screen.get("delta_percent") or 0) >= 20:
        add(
            "screen_time_up", "trend", "info",
            "Screen time is trending up",
            f"Screen time rose by {screen['delta_percent']}% versus the previous {days} day(s).",
            "totals.screen_ms", screen.get("current"), "ms",
            comparison=screen,
        )

    if days >= 7 and int(totals.get("focus_sessions", 0)) == 0:
        add(
            "no_focus_sessions", "focus", "info",
            "Start a focus session",
            "No focus sessions were recorded in this window.",
            "totals.focus_sessions", 0, "sessions",
        )

    if include_apps and current.get("top_apps"):
        top = current["top_apps"][0]
        if top.get("foreground_ms", 0) > 0:
            add(
                "top_app", "usage", "info",
                f"Most used app: {top['label']}",
                f"{top['label']} had {top['foreground_ms'] // 60000} min of foreground time.",
                "top_apps.0.foreground_ms", int(top["foreground_ms"]), "ms",
                metric="app_ms",
            )
    return recommendations


def build_summary(device_id: str, days: int = 7,
                  include_apps: bool = True,
                  user_id: Optional[int] = None) -> Dict[str, Any]:
    """Build an explainable daily/weekly insight report for one device."""
    days, start, end, previous_start, previous_end = _window(days)
    _, events = load_events(device_id, days * 2)
    current_events = [event for event in events if _in_window(event, start, end)]
    previous_events = [
        event for event in events if _in_window(event, previous_start, previous_end)
    ]
    current = aggregate_events(current_events, days, include_apps=include_apps)
    previous = aggregate_events(previous_events, days, include_apps=include_apps)
    previous_available = bool(previous_events)
    daily = _fill_daily(current.get("daily") or [], device_id, start, end)
    comparisons = _comparisons(current, previous, previous_available)
    recommendations = _recommendations(
        device_id=device_id, days=days, start=start, end=end,
        current=current, previous=previous, comparisons=comparisons,
        daily=daily, include_apps=include_apps,
    )
    goals: List[Dict[str, Any]] = []
    if user_id is not None:
        muted = insight_store.muted_recommendations(user_id, device_id)
        recommendations = [
            item for item in recommendations if item["id"] not in muted
        ]
        goals = insight_store.list_goals(user_id, device_id)

    goal_progress = []
    achieved_focus_minutes = int((current.get("totals") or {}).get(
        "focus_session_seconds", 0)) // 60
    for goal in goals:
        target = goal.get("target_minutes")
        if goal.get("kind") == "focus" and target:
            goal_progress.append({
                "goal_id": goal["id"],
                "kind": "focus",
                "target_minutes": int(target),
                "achieved_minutes": achieved_focus_minutes,
                "progress": round(min(1.0, achieved_focus_minutes / int(target)), 3),
                "date_from": start.isoformat(),
                "date_to": end.isoformat(),
            })
    period = "day" if days == 1 else "week" if days == 7 else "month" if days == 30 else f"{days}d"
    return {
        "version": 2,
        "device_id": device_id,
        "period": period,
        "include_apps": include_apps,
        "range": {
            "from": start.isoformat(),
            "to": end.isoformat(),
            "days": days,
            "previous_from": previous_start.isoformat(),
            "previous_to": previous_end.isoformat(),
        },
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "summary": current.get("summary", ""),
        "totals": current.get("totals", {}),
        "top_apps": current.get("top_apps", []) if include_apps else [],
        "categories": current.get("categories", []),
        "focus": current.get("focus", {}),
        "battery": current.get("battery"),
        "health": current.get("health", {}),
        "daily": daily,
        "comparisons": comparisons,
        "trends": {
            "daily": daily,
            "comparisons": comparisons,
            "previous": {
                "range": {
                    "from": previous_start.isoformat(),
                    "to": previous_end.isoformat(),
                    "days": days,
                },
                "totals": previous.get("totals", {}),
                "available": previous_available,
            },
        },
        "recommendations": recommendations,
        "goals": goals,
        "goal_progress": goal_progress,
        "explanations": {
            "sources": ["device_events", "insight_daily"],
            "metrics": sorted(_DAILY_METRICS),
        },
    }


def build_trends(device_id: str, days: int = 14) -> Dict[str, Any]:
    report = build_summary(device_id, days)
    return {
        "version": 2,
        "device_id": device_id,
        "range": report["range"],
        "generated_at": report["generated_at"],
        "daily": report["daily"],
        "comparisons": report["comparisons"],
        "previous": report["trends"]["previous"],
    }


def build_fleet(days: int = 7, include_apps: bool = False) -> Dict[str, Any]:
    """Admin fleet summary built from daily aggregate rows."""
    days = min(max(int(days), 1), _MAX_DAYS)
    health = device_store.health_summary()
    devices = []
    for item in health.get("devices", [])[:200]:
        rows = list_daily(item["id"], days)
        totals = {
            "app_ms": sum(int(row.get("app_ms", 0)) for row in rows),
            "screen_ms": sum(int(row.get("screen_ms", 0)) for row in rows),
            "unlocks": sum(int(row.get("unlocks", 0)) for row in rows),
            "focus_ms": sum(int(row.get("focus_ms", 0)) for row in rows),
            "focus_sessions": sum(int(row.get("focus_sessions", 0)) for row in rows),
        }
        warnings = sorted({warning for row in rows for warning in (row.get("warnings") or [])})
        devices.append({
            **item,
            "days": days,
            "has_data": bool(rows),
            "totals": totals,
            "warnings": warnings,
            "aggregate_rows": [
                {"source": "insight_daily", "day": row.get("day")} for row in rows
            ],
        })
    return {
        "version": 2,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "days": days,
        "include_apps": include_apps,
        "by_status": health.get("by_status", {}),
        "devices": devices,
    }
