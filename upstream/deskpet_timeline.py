"""Windows media timeline helper from DeskPet Windows 0.3.31.

Extracted without functional changes from deskpet_win/services.py.
Distributed under GPL-3.0. Attribution and adaptation details are in 音乐来源.md.
"""
from __future__ import annotations

from datetime import datetime, timezone
import math
import time
from typing import Any

def _timeline_snapshot(timeline: Any, playing: bool, rate: Any = None, *,
                       now: datetime | None = None,
                       sampled_at: float | None = None) -> dict[str, Any]:
    """Anchor SMTC's UTC LastUpdatedTime to the UI's monotonic clock.

    Position is *not* necessarily current when read. Microsoft defines it as
    the position at LastUpdatedTime. Each poll supplies a fresh anchor so seek,
    pause, track changes and rate changes replace the previous UI estimate.
    Missing/invalid timeline properties never create a pretend zero position.
    """
    state = {
        "media_position_ms": None, "media_duration_ms": None,
        "media_timeline_known": False,
        "media_sampled_at": time.monotonic() if sampled_at is None else sampled_at,
        "media_playback_rate": 1.0, "media_timeline_error": "",
    }
    try:
        playback_rate = 1.0 if rate is None else float(rate)
        if (not math.isfinite(playback_rate) or not 0 <= playback_rate <= 16 or
                (playing and playback_rate == 0)):
            raise ValueError("播放器未提供有效的播放速度")
        state["media_playback_rate"] = playback_rate
        if timeline is None:
            raise ValueError("播放器未提供播放时间线")
        start = timeline.start_time.total_seconds() * 1000
        end = timeline.end_time.total_seconds() * 1000
        duration = end - start
        if not math.isfinite(duration) or not 0 < duration <= 7 * 86400000:
            raise ValueError("播放器未提供有效的媒体时长")
        state["media_duration_ms"] = round(duration)
        position = timeline.position.total_seconds() * 1000 - start
        if not math.isfinite(position) or not 0 <= position <= duration + 1000:
            raise ValueError("播放器未提供有效的播放位置")
        updated = timeline.last_updated_time
        if not isinstance(updated, datetime) or updated.year < 1970:
            raise ValueError("播放器未提供时间线更新时间")
        # WinRT DateTime is UTC; some Python projections return a naive datetime.
        if updated.tzinfo is None:
            updated = updated.replace(tzinfo=timezone.utc)
        current = now or datetime.now(timezone.utc)
        if current.tzinfo is None:
            current = current.replace(tzinfo=timezone.utc)
        age = (current - updated).total_seconds()
        if age < -5 or (playing and age > duration / 1000 + 60):
            raise ValueError("播放器时间线已过期或系统时钟不一致")
        if playing:
            position += max(0.0, age) * 1000 * playback_rate
        state["media_position_ms"] = round(max(0, min(duration, position)))
        state["media_timeline_known"] = True
    except (AttributeError, TypeError, ValueError, OverflowError) as error:
        state["media_timeline_error"] = str(error) or "播放器时间线不可用"
    return state
