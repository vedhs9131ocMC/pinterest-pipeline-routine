"""
scheduler.py — Build randomized posting schedule for N pins per day.

Anti-bot: spread across 3 time slots with ±30min jitter.
"""
from __future__ import annotations

import random
from datetime import date, datetime, time, timedelta, timezone
from typing import NamedTuple

# Slot windows — Eastern Time (Pinterest's largest user base)
SLOT_WINDOWS: list[tuple[time, time]] = [
    (time(9, 0), time(10, 30)),    # Morning discovery
    (time(12, 30), time(14, 0)),   # Lunch browsing
    (time(20, 0), time(22, 0)),    # Evening leisure
]

# Weekend: extend slot 3 to 11 PM
WEEKEND_SLOT_3: tuple[time, time] = (time(20, 0), time(23, 0))


class ScheduledSlot(NamedTuple):
    slot_index: int
    scheduled_at: datetime


def build_schedule(
    target_date: date,
    num_pins: int,
    tz_offset_hours: int = -4,
    seed: int | None = None,
) -> list[ScheduledSlot]:
    """Distribute N pins across 3 slots on target_date with random jitter.

    If num_pins > 3, wraps to fill slots with multiple pins spaced by ~20min each.
    tz_offset_hours: UTC offset for scheduled_at output (Eastern = -4 DST, -5 STD).
    """
    rng = random.Random(seed or target_date.toordinal())
    is_weekend = target_date.isoweekday() in {6, 7}

    slots = list(SLOT_WINDOWS)
    if is_weekend:
        slots[2] = WEEKEND_SLOT_3

    tz = timezone(timedelta(hours=tz_offset_hours))
    scheduled: list[ScheduledSlot] = []

    for i in range(num_pins):
        slot_idx = i % 3
        slot_number_in_window = i // 3  # 0, 1, 2 within same slot
        window_start, window_end = slots[slot_idx]

        # Jitter within window
        start_sec = window_start.hour * 3600 + window_start.minute * 60
        end_sec = window_end.hour * 3600 + window_end.minute * 60
        if slot_number_in_window > 0:
            # Subsequent pins in same slot: shift forward ~20 min
            start_sec += slot_number_in_window * 20 * 60
            start_sec = min(start_sec, end_sec - 300)

        jitter_sec = rng.randint(start_sec, end_sec)
        h, rem = divmod(jitter_sec, 3600)
        m, s = divmod(rem, 60)

        scheduled_at = datetime.combine(target_date, time(h, m, s), tzinfo=tz)
        scheduled.append(ScheduledSlot(slot_index=slot_idx, scheduled_at=scheduled_at))

    return scheduled
