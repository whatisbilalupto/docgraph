"""Pure-stdlib lightweight cron expression matcher for DocGraph automations."""

from __future__ import annotations

from datetime import datetime, timezone

from docgraph.automations.models import AutomationConfig
from docgraph.automations.store import AutomationStore

_CRON_ALIASES: dict[str, str] = {
    "@yearly": "0 0 1 1 *",
    "@annually": "0 0 1 1 *",
    "@monthly": "0 0 1 * *",
    "@weekly": "0 0 * * 0",
    "@daily": "0 0 * * *",
    "@midnight": "0 0 * * *",
    "@hourly": "0 * * * *",
}


def _parse_int(token: str, min_val: int, max_val: int, *, is_dow: bool = False) -> int:
    try:
        val = int(token)
    except ValueError as exc:
        raise ValueError(f"Invalid cron value '{token}'.") from exc
    if is_dow and val == 7:
        return 7
    if val < min_val or val > max_val:
        raise ValueError(f"Cron value {val} out of bounds [{min_val}, {max_val}].")
    return val


def _expand_field(field: str, min_val: int, max_val: int, *, is_dow: bool = False) -> set[int]:
    """Expand a single 5-field cron token into its set of matching integers."""
    raw = field.strip()
    if not raw:
        raise ValueError("Empty cron field.")

    values: set[int] = set()
    for part in raw.split(","):
        token = part.strip()
        if not token:
            raise ValueError(f"Empty item in cron field '{field}'.")

        step = 1
        base = token
        if "/" in token:
            pieces = token.split("/")
            if len(pieces) != 2:
                raise ValueError(f"Invalid step syntax in cron field '{token}'.")
            base, step_str = pieces[0].strip(), pieces[1].strip()
            try:
                step = int(step_str)
            except ValueError as exc:
                raise ValueError(f"Invalid cron step '{step_str}'.") from exc
            if step <= 0:
                raise ValueError(f"Cron step must be > 0, got {step}.")

        if base == "*":
            start, end = min_val, max_val
        elif "-" in base:
            bounds = base.split("-")
            if len(bounds) != 2:
                raise ValueError(f"Invalid range syntax in cron field '{base}'.")
            start = _parse_int(bounds[0].strip(), min_val, max_val, is_dow=is_dow)
            end = _parse_int(bounds[1].strip(), min_val, max_val, is_dow=is_dow)
            if start > end:
                raise ValueError(f"Cron range start {start} > end {end} in '{base}'.")
        else:
            single = _parse_int(base, min_val, max_val, is_dow=is_dow)
            if "/" in token:
                start, end = single, max_val
            else:
                values.add(0 if (is_dow and single == 7) else single)
                continue

        for n in range(start, end + 1, step):
            values.add(0 if (is_dow and n == 7) else n)

    return values


def matches_cron(expr: str, dt: datetime) -> bool:
    """Return True if datetime `dt` matches the 5-field cron expression `expr`.

    Supports `*`, `*/n`, single numbers, comma-separated lists, ranges (`a-b`),
    stepped ranges (`a-b/n`), and common `@daily`/`@hourly`/`@weekly` aliases.
    Day-of-week treats both `0` and `7` as Sunday.
    """
    cleaned = (expr or "").strip()
    if not cleaned:
        raise ValueError("Cron expression cannot be empty.")

    aliased = _CRON_ALIASES.get(cleaned.lower(), cleaned)
    fields = aliased.split()
    if len(fields) != 5:
        raise ValueError(
            f"Expected 5-field cron expression (minute hour dom month dow), got {len(fields)} fields: '{expr}'."
        )

    min_f, hour_f, dom_f, mon_f, dow_f = fields

    minutes = _expand_field(min_f, 0, 59)
    hours = _expand_field(hour_f, 0, 23)
    doms = _expand_field(dom_f, 1, 31)
    months = _expand_field(mon_f, 1, 12)
    dows = _expand_field(dow_f, 0, 6, is_dow=True)

    # Convert Python weekday (Mon=0..Sun=6) to cron day-of-week (Sun=0..Sat=6).
    cron_dow = (dt.weekday() + 1) % 7

    if dt.minute not in minutes or dt.hour not in hours or dt.month not in months:
        return False

    dom_is_wildcard = dom_f == "*"
    dow_is_wildcard = dow_f == "*"
    dom_match = dt.day in doms
    dow_match = cron_dow in dows

    if not dom_is_wildcard and not dow_is_wildcard:
        return dom_match or dow_match
    return dom_match and dow_match


def _already_ran_this_minute(last_run_at: str, now: datetime) -> bool:
    if not last_run_at:
        return False
    try:
        parsed = datetime.fromisoformat(last_run_at.replace("Z", "+00:00"))
    except ValueError:
        return False
    if now.tzinfo is not None and parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    elif now.tzinfo is None and parsed.tzinfo is not None:
        parsed = parsed.astimezone(timezone.utc).replace(tzinfo=None)
    return (
        parsed.year == now.year
        and parsed.month == now.month
        and parsed.day == now.day
        and parsed.hour == now.hour
        and parsed.minute == now.minute
    )


def get_due_automations(
    store: AutomationStore,
    now: datetime | None = None,
) -> list[AutomationConfig]:
    """Return enabled cron automations whose schedule matches `now` and haven't run this minute."""
    ref = now if now is not None else datetime.now(timezone.utc)
    due: list[AutomationConfig] = []
    for automation in store.list_automations(enabled_only=True, trigger_type="cron"):
        schedule = automation.schedule.strip()
        if not schedule:
            continue
        try:
            if not matches_cron(schedule, ref):
                continue
        except ValueError:
            continue
        if _already_ran_this_minute(automation.last_run_at, ref):
            continue
        due.append(automation)
    return due
