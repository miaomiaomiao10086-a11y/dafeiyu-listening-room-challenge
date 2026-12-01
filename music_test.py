"""Music integration checks. The session fixture never controls other apps."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace
import unittest
import wave

from PySide6.QtCore import QCoreApplication

from music import BASE, DEMO_TITLES, MusicEngine
from upstream.deskpet_timeline import _timeline_snapshot
from upstream.system_media import WindowsSessions, _is_self


class TestPlayer:
    def __init__(self):
        self.actions = []
        self.available = False
        self.playing = False
        self.position = 8000
        self.closed = False

    def close(self):
        self.closed = True

    def snapshot(self):
        if not self.available:
            return {}
        return dict(title="Fixture", artist="", source="example", position_ms=self.position,
                    duration_ms=35000, timeline_known=True, sampled_at=time.monotonic(),
                    playing=self.playing, rate=1, next=True, previous=False, toggle=True, seek=True)

    def action(self, name, value, expected_source):
        if expected_source != "example":
            raise ValueError
        self.actions.append(name)
        if name == "toggle":
            self.playing = not self.playing
        if name == "seek":
            self.position = value


class MusicTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QCoreApplication.instance() or QCoreApplication(["music-test"])

    def setUp(self):
        self.backend = TestPlayer()
        self.music = MusicEngine(backend_factory=lambda: self.backend)
        self.music.output.setMuted(True)

    def tearDown(self):
        self.music.close()
        self.pump(.08)

    def pump(self, seconds):
        end = time.monotonic()+seconds
        while time.monotonic() < end:
            self.app.processEvents()
            time.sleep(.008)

    def until(self, predicate, seconds=5):
        deadline = time.monotonic()+seconds
        while time.monotonic() < deadline:
            self.app.processEvents()
            if predicate():
                return
            time.sleep(.012)
        self.fail("Timed out waiting for media state")

    def test_local_decoder_energy_and_transport(self):
        music = self.music
        self.assertEqual(len(music.tracks),2)
        self.assertFalse(music.playing)
        self.until(lambda: music.can_seek)
        self.assertTrue(47000 < music.duration_ms < 60000)
        music.toggle()
        self.until(lambda: music.position_ms > 250 and music.energy > .015)
        music.toggle()
        self.until(lambda: not music.playing)
        paused = music.position_ms
        self.pump(.25)
        self.assertLess(abs(music.position_ms-paused), 50)
        self.assertEqual(music.energy,0)
        music.seek(12500)
        self.until(lambda: abs(music.position_ms-12500)<500)
        music.set_volume(34)
        self.assertEqual(music.volume,34)
        music.next()
        self.until(lambda: music.playing and music.index==1 and 45000 < music.duration_ms < 50000)
        music.previous()
        self.until(lambda: music.index==0 and music.playing)
        self.until(lambda: music.duration_ms > 50000)
        music.seek(music.duration_ms-650)
        self.until(lambda: music.index==1 and music.playing)

    def test_import_and_duplicate(self):
        with tempfile.TemporaryDirectory() as tmp:
            sample = Path(tmp)/"导入验证.wav"
            shutil.copyfile(self.music.current_path,sample)
            self.music.add_files([sample, sample, Path(tmp)/"missing.wav"])
            self.until(lambda: self.music.playing and self.music.duration_ms>0)
            self.assertEqual(self.music.current_path,str(sample.resolve()))
            self.assertEqual(len(self.music.tracks),3)
            self.music.add_files([sample])
            self.assertEqual(len(self.music.tracks),3)
            self.music.add_files([Path(tmp)/"missing.wav"])
            self.assertTrue(self.music.error)
            self.music.select(0)
            self.until(lambda: "潮汐" in self.music.title and self.music.duration_ms>0)

    def test_system_modes_and_isolation(self):
        music = self.music
        music.toggle()
        self.until(lambda: music.playing)
        music.set_mode("system")
        self.until(lambda: "尚未发现" in music.error)
        self.assertFalse(music.playing)
        self.assertFalse(music.transport_supported)
        self.assertEqual(music.current_path,"")
        music.toggle()
        self.assertEqual(self.backend.actions,[])
        self.backend.available = True
        self.until(lambda: music.transport_supported and music.can_seek)
        self.assertTrue(music.can_next)
        self.assertFalse(music.can_previous)
        music.previous()
        self.assertEqual(self.backend.actions,[])
        music.toggle()
        self.until(lambda: music.playing and music.position_ms>=8000)
        music.seek(22500)
        self.until(lambda: music.position_ms>=22500)
        music.next()
        self.until(lambda: self.backend.actions == ["toggle","seek","next"])
        self.assertEqual(music.energy,0)
        music.set_volume(1)
        self.assertEqual(music.volume,55)
        music.set_mode("local")
        self.assertFalse(music.playing)
        self.assertTrue(music.current_path)
        self.assertEqual(self.backend.actions,["toggle","seek","next"])
        music.close()
        self.until(lambda: self.backend.closed)

    def test_reference_media_clock_and_identity(self):
        now = datetime(2026,11,24,tzinfo=timezone.utc)
        timeline = SimpleNamespace(start_time=timedelta(0),end_time=timedelta(seconds=50),
            position=timedelta(seconds=10),last_updated_time=now-timedelta(seconds=2))
        snap = _timeline_snapshot(timeline,True,1.5,now=now,sampled_at=123)
        self.assertEqual(snap["media_position_ms"],13000)
        self.assertFalse(_timeline_snapshot(None,False)["media_timeline_known"])
        self.assertTrue(_is_self("SDU.WhaleListeningRoom"))
        self.assertTrue(_is_self(r"C:\Python\pythonw.exe"))
        self.assertFalse(_is_self("Example.External"))
        for title in DEMO_TITLES:
            path = BASE / "audio" / (title + ".wav")
            with wave.open(str(path),"rb") as wav:
                self.assertEqual(wav.getnchannels(),2)
                self.assertTrue(45 <= wav.getnframes()/wav.getframerate() <= 70)

    def test_pickup_tones_are_distinct_short_effects(self):
        sounds = []
        for index in range(1, 4):
            with wave.open(str(BASE / "audio" / f"note-{index}.wav"), "rb") as wav:
                self.assertEqual((wav.getnchannels(), wav.getsampwidth()), (1, 2))
                self.assertAlmostEqual(wav.getnframes() / wav.getframerate(), 0.46, places=2)
                sounds.append(wav.readframes(wav.getnframes()))
        self.assertEqual(len(set(sounds)), 3)

    def test_windows_adapter_with_controlled_projection(self):
        """Exercise WinRT capability and target selection without sending system commands."""
        controls = SimpleNamespace(is_play_enabled=True,is_pause_enabled=True,
            is_play_pause_toggle_enabled=False,is_next_enabled=True,is_previous_enabled=False,
            is_playback_position_enabled=True)
        info = SimpleNamespace(controls=controls,playback_status=1,playback_rate=1)
        epoch = datetime.now(timezone.utc)
        timeline = SimpleNamespace(start_time=timedelta(seconds=5),end_time=timedelta(seconds=37),
            position=timedelta(seconds=11),last_updated_time=epoch)
        operations = []
        external = SimpleNamespace(source_app_user_model_id="example-external",
            get_playback_info=lambda: info, get_timeline_properties=lambda: timeline,
            try_get_media_properties_async=lambda: SimpleNamespace(title="fixture",artist=""),
            try_change_playback_position_async=lambda ticks: operations.append(("seek",ticks)) or True,
            try_play_async=lambda: operations.append(("play",0)) or True)
        own = SimpleNamespace(source_app_user_model_id="SDU.WhaleListeningRoom")
        service = WindowsSessions.__new__(WindowsSessions)
        service._await = lambda value: value
        service.only_source = None
        service.status_type = SimpleNamespace(PAUSED=1,PLAYING=2,STOPPED=3)
        service.manager = SimpleNamespace(get_current_session=lambda: own,
                                          get_sessions=lambda: (own,external))
        state = service.snapshot()
        self.assertEqual(state["position_ms"],6000)
        self.assertEqual(state["duration_ms"],32000)
        self.assertTrue(state["seek"] and state["toggle"] and state["next"])
        self.assertFalse(state["previous"])
        with self.assertRaises(RuntimeError):
            service.action("toggle",0,"other-previous-app")
        service.action("toggle",0,"example-external")
        service.action("seek",12000,"example-external")
        self.assertEqual(operations,[("play",0),("seek",170000000)])
        service.manager.get_sessions = lambda: (own,)
        self.assertEqual(service.snapshot(),{})


def read_only_probe():
    """Report capability only. Never print actual player identities or titles."""
    backend = WindowsSessions()
    try:
        snapshot = backend.snapshot()
        print("Windows media manager available. External session present:", bool(snapshot))
    finally:
        backend.close()


def publish_test_track(app_id, title):
    """Start an isolated native, muted WinRT player with a unique known identity."""
    import ctypes
    from winsdk.windows.foundation import Uri
    from winsdk.windows.media import (
        MediaPlaybackStatus, MediaPlaybackType, SystemMediaTransportControlsTimelineProperties,
    )
    from winsdk.windows.media.core import MediaSource
    from winsdk.windows.media.playback import MediaPlayer

    if ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(app_id) != 0:
        raise RuntimeError("could not declare test identity")
    native = MediaPlayer()
    try:
        native.is_muted = True
        native.volume = 0
        native.command_manager.is_enabled = False
        smtc = native.system_media_transport_controls
        smtc.is_enabled = True
        smtc.is_play_enabled = True
        smtc.is_pause_enabled = True
        native.source = MediaSource.create_from_uri(Uri((BASE/"audio"/"潮汐来信.wav").as_uri()))
        native.play()
        updater = smtc.display_updater
        updater.type = MediaPlaybackType.MUSIC
        updater.music_properties.title = title
        updater.music_properties.artist = "同听室自测"
        updater.update()
        smtc.playback_status = MediaPlaybackStatus.PLAYING
        timeline = SystemMediaTransportControlsTimelineProperties()
        timeline.start_time = timedelta()
        timeline.end_time = timedelta(seconds=51)
        timeline.min_seek_time = timedelta()
        timeline.max_seek_time = timeline.end_time
        timeline.position = timedelta(seconds=2)
        smtc.update_timeline_properties(timeline)
        # The parent requests normal shutdown through this private stdin channel.
        print("fixture ready", flush=True)
        sys.stdin.readline()
        updater.clear_all()
        updater.update()
        smtc.is_enabled = False
    finally:
        native.close()


def verify_own_system_player(executable=None):
    """Read ONLY the named synthetic session, never issue a transport command."""
    import uuid
    tag = uuid.uuid4().hex[:12]
    app_id = "ListeningRoom.Fixture." + tag
    title = "试听回环-" + tag
    app = QCoreApplication(["music-loopback"])
    process = subprocess.Popen(
        [sys.executable,"-B",__file__,"--publish-test-track",app_id,title],
        stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
    engine = None
    try:
        if executable:
            with tempfile.TemporaryDirectory() as directory:
                report = Path(directory)/"packaged-probe.json"
                run = subprocess.run([str(executable),"--portable-system-check",tag,str(report)],timeout=20)
                if run.returncode or not report.exists() or '"owned_session":true' not in report.read_text():
                    raise RuntimeError("The portable program did not verify the unique muted fixture.")
                print("Packaged EXE verified the native synthetic session, including metadata and timeline.")
                return
        engine = MusicEngine(backend_factory=lambda: WindowsSessions(only_source=app_id))
        engine.output.setMuted(True)
        engine.set_mode("system")
        deadline = time.monotonic()+10
        while time.monotonic() < deadline:
            app.processEvents()
            if (engine.system_available and engine.title == title and engine.playing
                    and engine.timeline_known and engine.duration_ms == 51000 and engine.position_ms >= 1900):
                print("Unique muted Windows session observed with matching title, playing state, duration and position.")
                return
            if process.poll() is not None:
                raise RuntimeError("isolated native player exited: "+process.stderr.read()[-1200:])
            time.sleep(.02)
        raise RuntimeError("Windows did not expose the isolated player's declared app ID.")
    finally:
        if engine:
            engine.close()
        if process.poll() is None:
            try:
                process.communicate(input="stop\n",timeout=3)
            except subprocess.TimeoutExpired:
                process.kill()
                process.communicate()


if __name__ == "__main__":
    if "--publish-test-track" in sys.argv:
        publish_test_track(sys.argv[2],sys.argv[3])
    elif "--packaged-loopback" in sys.argv:
        verify_own_system_player(Path(sys.argv[2]).resolve())
    elif "--isolated-loopback" in sys.argv:
        verify_own_system_player()
    elif "--read-only-probe" in sys.argv:
        read_only_probe()
    else:
        unittest.main()
