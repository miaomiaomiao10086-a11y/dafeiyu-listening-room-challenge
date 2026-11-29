"""Qt player for the listening room, with an optional Windows media session."""
from __future__ import annotations

from array import array
import ctypes
import math
from pathlib import Path
import sys
import time

from PySide6.QtCore import QObject, QTimer, QUrl, Signal, Slot
from PySide6.QtMultimedia import QAudioFormat, QAudioOutput, QMediaPlayer

from upstream.system_media import SessionWorker, WindowsSessions


BASE = Path(__file__).resolve().parent
DEMO_TITLES = ("潮汐来信", "码头晚班车")
SUFFIXES = {".aac",".aif",".aiff",".alac",".flac",".m4a",".mp3",".ogg",".opus",".wav",".wma"}


def _quiet_decoder():
    """Keep the FFmpeg bundled with Qt from printing private file names and tags."""
    if sys.platform != "win32":
        return
    from PySide6 import __file__ as pyside_file
    root = Path(pyside_file).parent
    # PyInstaller may place the DLL alongside PySide6 rather than inside it.
    dlls = list(root.glob("avutil-*.dll"))
    if getattr(sys, "frozen", False):
        dlls.extend(root.parent.glob("avutil-*.dll"))
    for dll in dlls:
        try:
            library = ctypes.CDLL(str(dll))
            library.av_log_set_level.argtypes = [ctypes.c_int]
            library.av_log_set_level(-8)  # AV_LOG_QUIET
        except (AttributeError, OSError):
            continue


class MusicEngine(QObject):
    changed = Signal()
    _system_ready = Signal(int, str, object, str)

    def __init__(self, parent=None, *, backend_factory=WindowsSessions):
        super().__init__(parent)
        self.mode = "local"
        self.playback_mode = "sequence"
        self.volume = 55
        self.error = ""
        self.energy = 0.0
        self._last_energy = 0.0
        self._files = [(BASE / "audio" / (name+".wav")).resolve() for name in DEMO_TITLES]
        self._files = [path for path in self._files if path.is_file()]
        self._demo_files = set(self._files)
        self._index = -1
        self._system = {}
        self._local_epoch = 0
        self._epoch = 0
        self._worker = None
        self._factory = backend_factory
        self._waiting = False
        self._closed = False
        self._system_notice_until = 0.0
        self.output = QAudioOutput(self)
        self.output.setVolume(self.volume / 100)
        self.player = QMediaPlayer(self)
        self.player.setAudioOutput(self.output)
        _quiet_decoder()
        self.buffer_output = None
        try:
            from PySide6.QtMultimedia import QAudioBufferOutput
        except ImportError:  # Qt before 6.8 still supports playback.
            pass
        else:
            self.buffer_output = QAudioBufferOutput(parent=self)
            self.player.setAudioBufferOutput(self.buffer_output)
            self.buffer_output.audioBufferReceived.connect(self._receive_buffer)
        self.player.positionChanged.connect(self._local_update)
        self.player.durationChanged.connect(self._local_update)
        self.player.playbackStateChanged.connect(self._local_update)
        self.player.mediaStatusChanged.connect(self._status)
        self.player.errorOccurred.connect(self._decoder_error)
        self._system_ready.connect(self._receive_system)
        self._poll_timer = QTimer(self)
        self._poll_timer.setInterval(1000)
        self._poll_timer.timeout.connect(self._poll)
        self._clock_timer = QTimer(self)
        self._clock_timer.setInterval(220)
        self._clock_timer.timeout.connect(self._system_tick)
        if self._files:
            self._load(0, False)
        else:
            self.error = "可通过「导入音乐」选择本机音频。"

    @property
    def tracks(self):
        return [path.stem for path in self._files]

    @property
    def track_paths(self):
        return tuple(self._files)

    @property
    def index(self):
        return self._index if self.mode == "local" else -1

    @property
    def current_path(self):
        return str(self._files[self._index]) if self.mode == "local" and self._index >= 0 else ""

    @property
    def title(self):
        if self.mode == "system":
            return self._system.get("title") or "等待系统播放器"
        return self._files[self._index].stem if self._index >= 0 else "请选择音乐"

    @property
    def artist(self):
        if self.mode == "system":
            return self._system.get("artist", "")
        if self._index >= 0 and self._files[self._index] in self._demo_files:
            return "同听室 · 原创器乐"
        return ""

    @property
    def source_label(self):
        if self.mode == "system":
            return "Windows 系统播放器"
        if self._index >= 0 and self._files[self._index] in self._demo_files:
            return "内置试听"
        return "本地音乐"

    @property
    def playing(self):
        if self.mode == "system":
            return self._system.get("playing", False)
        return self.player.playbackState() == QMediaPlayer.PlaybackState.PlayingState

    @property
    def duration_ms(self):
        if self.mode == "system":
            return self._system.get("duration_ms", 0)
        return max(0, self.player.duration())

    @property
    def position_ms(self):
        if self.mode == "local":
            return max(0, self.player.position())
        if not self.timeline_known:
            return 0
        position = self._system.get("position_ms", 0)
        if self.playing:
            elapsed = time.monotonic() - self._system["sampled_at"]
            position += max(0,elapsed)*1000*self._system.get("rate",1.0)
        return round(min(self.duration_ms,position))

    @property
    def system_available(self):
        return bool(self._system) and self.mode == "system"

    @property
    def timeline_known(self):
        if self.mode == "system":
            return bool(self._system.get("timeline_known",False))
        return self.duration_ms > 0

    def _capable(self, kind):
        return bool(self._system.get(kind)) if self.mode == "system" else self._index >= 0

    @property
    def transport_supported(self):
        return self._capable("toggle")

    @property
    def can_previous(self):
        return self._capable("previous")

    @property
    def can_next(self):
        return self._capable("next")

    @property
    def can_seek(self):
        if self.mode == "system":
            return self._capable("seek")
        return self.timeline_known and self.player.isSeekable()

    def _notify(self, message):
        self.error = message
        self.changed.emit()

    def set_mode(self, mode):
        if mode not in ("local","system") or self._closed or mode == self.mode:
            return
        self._epoch += 1
        self._local_epoch += 1
        self.mode = mode
        self.error = ""
        self.energy = 0
        self._system = {}
        self._system_notice_until = 0
        self._waiting = False
        if self._worker:
            self._worker.epoch = self._epoch
        if mode == "system":
            self.player.pause()
            if self._worker is None:
                self._worker = SessionWorker(self._system_ready.emit,self._factory)
                self._worker.epoch = self._epoch
                self._worker.start()
            self._poll()
            self._poll_timer.start()
            self._clock_timer.start()
        else:
            self._poll_timer.stop()
            self._clock_timer.stop()
        self.changed.emit()

    def _poll(self):
        if self.mode == "system" and not self._waiting and not self._closed:
            self._waiting = True
            self._worker.submit(self._epoch)

    def _system_tick(self):
        if self.playing and self.timeline_known:
            self.changed.emit()

    @Slot(int,str,object,str)
    def _receive_system(self, epoch, action, state, message):
        if self._closed or self.mode != "system" or epoch != self._epoch:
            return
        if action == "poll":
            self._waiting = False
        if not message or action == "poll":
            self._system = state or {}
        if message:
            self.error = message
            self._system_notice_until = time.monotonic()+3
        elif not state:
            self.error = "尚未发现系统播放器。在支持 Windows 媒体控制的播放器中播放一首歌即可连接。"
        elif time.monotonic() >= self._system_notice_until:
            self.error = ""
        self.changed.emit()

    def _dispatch(self, action, value=0):
        if not self._capable(action):
            self._notify("当前没有支持此操作的系统播放器。")
            return
        self._worker.submit(self._epoch,action,value,self._system["source"])

    def _local_update(self, *ignored):
        if self.mode == "local" and not self._closed:
            if not self.playing:
                self.energy = 0
            self.changed.emit()

    def _decoder_error(self, error, message):
        if self.mode == "local" and not self._closed and error != QMediaPlayer.Error.NoError:
            self._notify("音频未能播放，请检查文件是否完整，或换用本机支持的格式。")

    def _status(self, status):
        if self.mode == "local" and not self._closed and status == QMediaPlayer.MediaStatus.EndOfMedia:
            epoch = self._local_epoch

            def advance():
                if (self._closed or self.mode != "local" or self._local_epoch != epoch
                        or self.player.mediaStatus() != QMediaPlayer.MediaStatus.EndOfMedia):
                    return
                if self.playback_mode == "repeat_one":
                    # Qt restarts an ended stream on play(). Seeking the ending
                    # FFmpeg stream here can block the media thread on Windows.
                    self.player.play()
                elif self.playback_mode == "sequence" and self._index + 1 < len(self._files):
                    self._load(self._index + 1, True)

            QTimer.singleShot(0,self,advance)

    def _receive_buffer(self, buffer):
        if self.mode != "local" or self._closed or not self.playing:
            self.energy = 0
            return
        now = time.monotonic()
        if now-self._last_energy < .075:
            return
        self._last_energy = now
        self.energy = 0
        if buffer.isValid() and buffer.sampleCount():
            formats = {
                QAudioFormat.SampleFormat.Float: ("f",1,0),
                QAudioFormat.SampleFormat.Int16: ("h",32768,0),
                QAudioFormat.SampleFormat.Int32: ("i",2147483648,0),
                QAudioFormat.SampleFormat.UInt8: ("B",128,128),
            }
            fmt = formats.get(buffer.format().sampleFormat())
            if fmt:
                kind,scale,shift = fmt
                raw = bytes(buffer.constData())[:buffer.byteCount()]
                values = array(kind,raw)
                samples = values[::max(1,len(values)//512)]
                rms = math.sqrt(sum(((v-shift)/scale)**2 for v in samples)/max(1,len(samples)))
                self.energy = min(1, rms*3.2)
        self.changed.emit()

    def _load(self, index, play):
        self._local_epoch += 1
        self._index = index
        self.error = ""
        self.energy = 0
        url = QUrl.fromLocalFile(str(self._files[index]))
        if self.player.source() != url:
            self.player.setSource(url)
        elif self.player.mediaStatus() != QMediaPlayer.MediaStatus.EndOfMedia:
            self.player.setPosition(0)
        if play:
            self.player.play()
        self.changed.emit()

    def select(self, index):
        if self._closed or not 0 <= index < len(self._files):
            return
        self.set_mode("local")
        self._load(index, True)

    def _append(self, paths):
        if isinstance(paths,(str,Path)):
            paths = [paths]
        first = None
        for name in paths:
            try:
                path = Path(name).resolve()
                supported = path.suffix.lower() in SUFFIXES and path.is_file()
            except (OSError, RuntimeError, TypeError, ValueError):
                continue
            if not supported:
                continue
            if path not in self._files:
                self._files.append(path)
            if first is None:
                first = self._files.index(path)
        if first is None:
            self._notify("没有可导入的音频，请选择 WAV、MP3、FLAC 或其他支持的音频文件。")
        return first

    def add_files(self, paths):
        """Explicitly open music. Bookmarks and the existing file picker use this path."""
        if self._closed:
            return
        first = self._append(paths)
        if first is not None:
            self.select(first)

    def append_files(self, paths):
        """Drop into the queue, leaving the currently playing song alone."""
        if self._closed or self.mode != "local":
            return
        first = self._append(paths)
        if first is None:
            return
        if self._index < 0:
            self._load(first,False)
        else:
            self.error = ""
            self.changed.emit()

    def move_track(self, index, destination):
        if (self._closed or self.mode != "local" or not 0 <= index < len(self._files)
                or not 0 <= destination < len(self._files) or destination == index):
            return
        current = self._files[self._index]
        self._files.insert(destination,self._files.pop(index))
        self._index = self._files.index(current)
        self.changed.emit()

    def remove_track(self, index):
        if self._closed or self.mode != "local" or not 0 <= index < len(self._files):
            return
        was_playing = self.playing
        current = self._files[self._index]
        removed = self._files.pop(index)
        if not self._files:
            self._local_epoch += 1
            self._index = -1
            self.error = ""
            self.energy = 0
            self.player.stop()
            self.player.setSource(QUrl())
            self.changed.emit()
        elif removed == current:
            self._load(min(index,len(self._files)-1),was_playing)
        else:
            self._index = self._files.index(current)
            self.changed.emit()

    def set_playback_mode(self, mode):
        if (self._closed or self.mode != "local" or mode not in ("sequence","repeat_one","stop_after_track")
                or mode == self.playback_mode):
            return
        self._local_epoch += 1
        self.playback_mode = mode
        self.changed.emit()

    def toggle(self):
        if self._closed:
            return
        if self.mode == "system":
            self._dispatch("toggle")
        elif self._index >= 0:
            self._local_epoch += 1
            self.error = ""
            if self.playing:
                self.player.pause()
            else:
                self.player.play()

    def _skip(self, offset):
        if self._closed:
            return
        if self.mode == "system":
            self._dispatch("next" if offset > 0 else "previous")
        elif self._files:
            self.select((self._index+offset)%len(self._files))

    def next(self):
        self._skip(1)

    def previous(self):
        self._skip(-1)

    def seek(self, ms):
        if self._closed or not self.can_seek:
            return
        value = max(0,min(int(ms),self.duration_ms))
        if self.mode == "system":
            self._dispatch("seek",value)
        else:
            self._local_epoch += 1
            self.player.setPosition(value)

    def set_volume(self, value):
        if self.mode == "local" and not self._closed:
            self.volume = max(0,min(100,int(value)))
            self.output.setVolume(self.volume / 100)
            self.changed.emit()

    def close(self):
        if self._closed:
            return
        self._closed = True
        self._epoch += 1
        self._poll_timer.stop()
        self._clock_timer.stop()
        if self._worker:
            self._worker.epoch = self._epoch
            self._worker.stop()
        self.player.stop()
        self.player.setSource(QUrl())
