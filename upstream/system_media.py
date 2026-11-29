"""Windows media session bridge. Only an explicit command may control a player."""
from __future__ import annotations

import asyncio
import ctypes
from pathlib import Path
import queue
import sys
import threading

from .deskpet_timeline import _timeline_snapshot


def _is_self(source):
    name = str(source or "").strip().lower().replace("/", "\\").rsplit("\\",1)[-1]
    return name in {
        "sdu.whalelisteningroom", "大肥鱼同听室", "大肥鱼同听室.exe",
        "python", "pythonw", "python.exe", "pythonw.exe", Path(sys.executable).name.lower(),
    }


class WindowsSessions:
    """Owned by one worker thread, including WinRT objects and the event loop."""

    def __init__(self, *, only_source=None):
        if sys.platform != "win32":
            raise RuntimeError("系统播放器联动需要 Windows。")
        try:
            from winsdk.windows.media.control import (
                GlobalSystemMediaTransportControlsSessionManager as Manager,
                GlobalSystemMediaTransportControlsSessionPlaybackStatus as Status,
            )
        except ImportError as exc:
            raise RuntimeError("当前 Python 环境缺少 Windows 媒体组件 winsdk。") from exc
        self.manager_type = Manager
        self.status_type = Status
        self.only_source = only_source
        self.manager = None
        self.com = ctypes.windll.ole32.CoInitializeEx(None, 0) in (0,1)
        self.loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self.loop)

    def close(self):
        self.manager = None
        self.loop.close()
        asyncio.set_event_loop(None)
        if self.com:
            ctypes.windll.ole32.CoUninitialize()

    def _await(self, operation):
        return self.loop.run_until_complete(asyncio.wait_for(operation, timeout=3))

    def _session(self):
        if self.manager is None:
            self.manager = self._await(self.manager_type.request_async())
        if self.only_source:
            return next((s for s in self.manager.get_sessions()
                         if s.source_app_user_model_id == self.only_source), None)
        current = self.manager.get_current_session()
        if current and not _is_self(current.source_app_user_model_id):
            return current
        return next((s for s in self.manager.get_sessions()
                     if not _is_self(s.source_app_user_model_id)), None)

    def snapshot(self):
        session = self._session()
        if session is None:
            return {}
        media = self._await(session.try_get_media_properties_async())
        info = session.get_playback_info()
        controls = getattr(info, "controls", None)
        playing = bool(info and info.playback_status == self.status_type.PLAYING)
        try:
            timeline = session.get_timeline_properties()
        except Exception:
            timeline = None
        state = _timeline_snapshot(timeline, playing, getattr(info, "playback_rate", None))
        stable = bool(info and info.playback_status in (self.status_type.PLAYING, self.status_type.PAUSED))
        timeline_known = bool(stable and state["media_timeline_known"])
        return {
            "source": session.source_app_user_model_id or "",
            "title": media.title or "系统播放器", "artist": media.artist or "",
            "playing": playing, "duration_ms": state["media_duration_ms"] or 0,
            "position_ms": (state["media_position_ms"] or 0) if timeline_known else 0,
            "timeline_known": timeline_known, "rate": state["media_playback_rate"],
            "sampled_at": state["media_sampled_at"],
            "toggle": bool(getattr(controls, "is_play_pause_toggle_enabled", False) or
                           getattr(controls, "is_pause_enabled" if playing else "is_play_enabled", False)),
            "next": bool(getattr(controls, "is_next_enabled", False)),
            "previous": bool(getattr(controls, "is_previous_enabled", False)),
            "seek": timeline_known and bool(getattr(controls, "is_playback_position_enabled", False)),
        }

    def action(self, name, value, expected_source):
        session = self._session()
        if not session or not expected_source or session.source_app_user_model_id != expected_source:
            raise RuntimeError("播放器已切换，请再试一次。")
        info = session.get_playback_info()
        controls = getattr(info, "controls", None)
        if name == "toggle":
            if getattr(controls, "is_play_pause_toggle_enabled", False):
                result = self._await(session.try_toggle_play_pause_async())
            elif info and info.playback_status == self.status_type.PLAYING:
                result = self._await(session.try_pause_async())
            else:
                result = self._await(session.try_play_async())
        elif name == "seek":
            start = session.get_timeline_properties().start_time.total_seconds()*1000
            result = self._await(session.try_change_playback_position_async(round((start + value)*10000)))
        elif name == "next":
            result = self._await(session.try_skip_next_async())
        elif name == "previous":
            result = self._await(session.try_skip_previous_async())
        else:
            raise ValueError("未知的播放操作")
        if not result:
            raise RuntimeError("当前播放器没有接受这次操作。")


class SessionWorker(threading.Thread):
    def __init__(self, publish, factory=WindowsSessions):
        super().__init__(name="ListeningRoomMedia", daemon=True)
        self.publish = publish
        self.factory = factory
        self.jobs = queue.Queue()
        self.epoch = 0
        self.stopped = threading.Event()

    def submit(self, epoch, action="poll", value=0, source=""):
        self.jobs.put((epoch, action, value, source))

    def stop(self):
        self.stopped.set()
        self.jobs.put(None)

    def run(self):
        backend = None
        try:
            while not self.stopped.is_set():
                job = self.jobs.get()
                if job is None:
                    break
                epoch, action, value, source = job
                if epoch != self.epoch:
                    continue
                state, message = {}, ""
                try:
                    if backend is None:
                        backend = self.factory()
                    if action != "poll":
                        backend.action(action, value, source)
                    state = backend.snapshot()
                except RuntimeError as exc:
                    # Only our own fixed messages may reach the UI.
                    message = str(exc) if type(exc) is RuntimeError and str(exc) in {
                        "系统播放器联动需要 Windows。","当前 Python 环境缺少 Windows 媒体组件 winsdk。",
                        "播放器已切换，请再试一次。","当前播放器没有接受这次操作。",
                    } else "暂时无法读取 Windows 播放器。"
                except Exception:
                    message = "暂时无法读取 Windows 播放器。"
                if not self.stopped.is_set() and epoch == self.epoch:
                    self.publish(epoch, action, state, message)
        finally:
            if backend is not None:
                backend.close()
