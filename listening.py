from pathlib import Path

from PySide6.QtCore import Qt, QSignalBlocker, QSize
from PySide6.QtWidgets import (QComboBox, QFileDialog, QFrame, QHBoxLayout, QListWidget,
                               QPushButton, QSizePolicy, QSlider, QStyle, QVBoxLayout, QWidget)

from appearance import label
from lyrics import TimedText


def stamp(ms):
    mins, sec = divmod(max(0, int(ms)) // 1000, 60)
    return f"{mins}:{sec:02d}"


def card():
    box = QFrame(objectName="card")
    layout = QVBoxLayout(box)
    layout.setContentsMargins(16, 13, 16, 13)
    layout.setSpacing(8)
    return box, layout


def tool_button(owner, text, icon, action):
    button = QPushButton()
    button.setToolTip(text)
    button.setAccessibleName(text)
    button.setIcon(owner.style().standardIcon(icon))
    button.setFixedSize(42, 34)
    button.setIconSize(QSize(18, 18))
    button.clicked.connect(action)
    return button


class Listening(QWidget):
    def __init__(self, engine, stage, parent=None):
        super().__init__(parent)
        self.engine = engine
        self.stage = stage
        self.cues = TimedText()
        self.cue_key = None
        self.cue_overrides = {}
        self.cue_error = ""
        self.display_tracks = ()
        self.last_mode = ""
        self.user_seeking = False
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 4, 0, 0)
        layout.setSpacing(14)
        left = QVBoxLayout()
        left.setSpacing(8)
        room_header = QHBoxLayout()
        self.scene = QComboBox()
        self.scene.setAccessibleName("听歌场景")
        self.scene.addItem("海湾听歌位", "harbor")
        self.scene.addItem("大肥鱼的起居室", "room")
        room_header.addWidget(self.scene)
        room_header.addStretch()
        left.addLayout(room_header)
        self.stage.setMinimumHeight(200)
        left.addWidget(self.stage, 1)
        actions = QHBoxLayout()
        self.reactions = {}
        for command, name in (("hello", "打招呼"), ("snack", "喂小鱼干"), ("cheer", "一起打拍子")):
            button = QPushButton(name)
            button.clicked.connect(lambda checked=False, c=command: self.stage.react(c))
            actions.addWidget(button)
            self.reactions[command] = button
        self.game_button = QPushButton("开始寻音符")
        self.game_button.setToolTip("在起居室找齐三枚音符")
        self.game_button.hide()
        actions.addWidget(self.game_button)
        self.melody_button = QPushButton("听小曲", objectName="primary")
        self.melody_button.setMinimumWidth(80)  # Keep the score still when the label changes.
        self.melody_button.setToolTip("用本局找到的三个音演奏一段小曲，再点一次停止")
        self.melody_button.hide()
        actions.addWidget(self.melody_button)
        self.game_status = label(name="small", wrap=True)
        self.game_status.setAccessibleName("房间漫游进度")
        self.game_status.hide()
        actions.addWidget(self.game_status, 1)
        actions.addStretch()
        self.walk_play = QPushButton("播放音乐")
        self.walk_play.clicked.connect(engine.toggle)
        self.walk_next = tool_button(self, "下一首", QStyle.SP_MediaSkipForward, engine.next)
        for button in (self.walk_play, self.walk_next):
            button.hide()
            actions.addWidget(button)
        left.addLayout(actions)

        player, controls = card()
        self.player_card = player
        self.title = label(name="song")
        self.title.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.meta = label(name="small")
        self.meta.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        controls.addWidget(self.title)
        controls.addWidget(self.meta)
        self.cue = label(name="caption")
        self.cue.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        controls.addWidget(self.cue)
        time_row = QHBoxLayout()
        self.now = label("0:00", "small")
        self.end = label("0:00", "small")
        self.bar = QSlider(Qt.Horizontal)
        self.bar.setAccessibleName("播放进度")
        self.bar.sliderPressed.connect(self.start_seek)
        self.bar.sliderReleased.connect(self.release_seek)
        self.bar.valueChanged.connect(self.progress_input)
        time_row.addWidget(self.now)
        time_row.addWidget(self.bar, 1)
        time_row.addWidget(self.end)
        controls.addLayout(time_row)
        row = QHBoxLayout()
        self.prev = tool_button(self, "上一首", QStyle.SP_MediaSkipBackward, engine.previous)
        self.play = QPushButton("播放", objectName="primary")
        self.play.setMinimumWidth(77)
        self.play.clicked.connect(engine.toggle)
        self.next = tool_button(self, "下一首", QStyle.SP_MediaSkipForward, engine.next)
        row.addWidget(self.prev)
        row.addWidget(self.play)
        row.addWidget(self.next)
        row.addStretch()
        row.addWidget(label("音量", "small"))
        self.volume = QSlider(Qt.Horizontal)
        self.volume.setAccessibleName("本地播放音量")
        self.volume.setRange(0, 100)
        self.volume.setFixedWidth(87)
        self.volume.valueChanged.connect(engine.set_volume)
        row.addWidget(self.volume)
        controls.addLayout(row)
        left.addWidget(player)
        layout.addLayout(left, 7)

        side, side_stack = card()
        self.library_card = side
        side.setMinimumWidth(240)
        side.setMaximumWidth(340)
        side_stack.addWidget(label("音乐来源", "h2"))
        self.mode = QComboBox()
        self.mode.setAccessibleName("音乐来源")
        self.mode.addItem("同听室播放器", "local")
        self.mode.addItem("跟随 Windows 正在播放", "system")
        self.mode.currentIndexChanged.connect(lambda: engine.set_mode(self.mode.currentData()))
        side_stack.addWidget(self.mode)
        self.hint = label(name="muted", wrap=True)
        side_stack.addWidget(self.hint)
        rule = QFrame(objectName="rule")
        side_stack.addWidget(rule)
        self.queue_title = label("播放列表", "h2")
        side_stack.addWidget(self.queue_title)
        self.queue = QListWidget()
        self.queue.setAccessibleName("播放列表，双击或按回车播放")
        self.queue.itemActivated.connect(lambda item: engine.select(self.queue.row(item)))
        side_stack.addWidget(self.queue, 1)
        self.import_btn = QPushButton("＋  加入本地歌曲")
        self.import_btn.clicked.connect(self.add_files)
        side_stack.addWidget(self.import_btn)
        self.lrc_btn = QPushButton("为当前曲载入 LRC")
        self.lrc_btn.clicked.connect(self.choose_cues)
        side_stack.addWidget(self.lrc_btn)
        self.message = label(name="small", wrap=True)
        side_stack.addWidget(self.message)
        side_stack.addSpacing(3)
        side_stack.addWidget(label("本次留声签", "h2"))
        self.moments = QComboBox()
        self.moments.setAccessibleName("本次留声签")
        self.moments.setPlaceholderText("记下喜欢的这一刻")
        self.moments.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        side_stack.addWidget(self.moments)
        mark_controls = QHBoxLayout()
        self.save_moment = QPushButton("记下此刻")
        self.recall = QPushButton("回到这里")
        mark_controls.addWidget(self.save_moment)
        mark_controls.addWidget(self.recall)
        side_stack.addLayout(mark_controls)
        self.book_status = label("记下歌曲、进度和场景。关闭后清空。", "small", True)
        side_stack.addWidget(self.book_status)
        layout.addWidget(side, 3)
        engine.changed.connect(self.sync)
        self.sync()

    def add_files(self):
        paths, _ = QFileDialog.getOpenFileNames(self, "选本机歌曲", "", "音频 (*.wav *.mp3 *.flac *.m4a *.aac *.ogg *.opus *.wma);;所有文件 (*)")
        if paths:
            self.engine.add_files(paths)

    def choose_cues(self):
        path, _ = QFileDialog.getOpenFileName(self, "选这一首的时间轴", "", "LRC 时间轴 (*.lrc);;所有文件 (*)")
        if path and self.cue_key:
            try:
                new = TimedText.read(path)
            except (OSError, ValueError) as err:
                self.cue_error = f"时间轴读取失败 · {err}"
            else:
                self.cue_overrides[self.cue_key] = new
                self.cues = new
                self.cue_error = ""
            self.sync()

    def start_seek(self):
        self.user_seeking = True

    def release_seek(self):
        self.user_seeking = False
        self.engine.seek(self.bar.value())

    def progress_input(self, value):
        if self.user_seeking:
            self.now.setText(stamp(value))
        elif self.bar.isEnabled():
            self.engine.seek(value)

    def load_cues(self, key):
        if self.cue_key == key:
            return
        self.cue_key = key
        self.cue_error = ""
        self.cues = self.cue_overrides.get(key, TimedText())
        if not key or key in self.cue_overrides:
            return
        sidecar = Path(key).with_suffix(".lrc")
        if sidecar.is_file():
            try:
                self.cues = TimedText.read(sidecar)
            except (ValueError, OSError):
                self.cue_error = "同名 LRC 无法读取，可手动选择时间轴。"

    def sync(self):
        m = self.engine
        local = m.mode == "local"
        with QSignalBlocker(self.mode):
            self.mode.setCurrentIndex(0 if local else 1)
        if self.last_mode != m.mode:
            self.last_mode = m.mode
            self.hint.setText("双击曲目就能一起听。你也可以把自己的歌加入列表。" if local else
                              "在其他播放器放一首歌。大肥鱼跟随它报出的歌名和播放状态。")
        self.load_cues(str(m.current_path or "") if local else "")
        title = m.title or ("选择一首歌" if local else "等音乐响起来")
        self.title.setText(title)
        self.title.setToolTip(title)
        self.meta.setText("  ·  ".join(str(x) for x in (m.artist, m.source_label) if x))
        self.play.setText("暂停" if m.playing else "播放")
        self.play.setEnabled(m.transport_supported)
        self.walk_play.setText("暂停音乐" if m.playing else "播放音乐")
        self.walk_play.setToolTip(title)
        self.walk_play.setEnabled(m.transport_supported)
        self.walk_next.setEnabled(m.can_next)
        self.prev.setEnabled(m.can_previous)
        self.next.setEnabled(m.can_next)
        self.bar.setEnabled(m.can_seek and m.duration_ms > 0)
        if not self.user_seeking:
            with QSignalBlocker(self.bar):
                self.bar.setRange(0, max(0, m.duration_ms))
                self.bar.setValue(max(0, m.position_ms))
            self.now.setText(stamp(m.position_ms))
        self.end.setText(stamp(m.duration_ms) if m.duration_ms else "—")
        self.volume.setEnabled(local)
        with QSignalBlocker(self.volume):
            self.volume.setValue(m.volume)
        self.lrc_btn.setEnabled(bool(self.cue_key))
        self.save_moment.setEnabled(local and m.timeline_known and bool(self.cue_key))
        entries = tuple(m.tracks)
        if entries != self.display_tracks:
            self.queue.clear()
            self.queue.addItems(entries)
            for i in range(self.queue.count()):
                self.queue.item(i).setSizeHint(QSize(1, 32))
            self.display_tracks = entries
        self.queue.setEnabled(local)
        if local and self.queue.currentRow() != m.index and self.queue.property("lastIndex") != m.index:
            self.queue.setCurrentRow(m.index)
        self.queue.setProperty("lastIndex", m.index if local else -1)
        self.queue_title.setText(f"播放列表  ·  {len(entries)}")
        self.message.setText(m.error or self.cue_error or ("同名 .lrc 会随本地曲目一起打开。" if local else "切回同听室播放器，可继续本地歌单。"))
        line = self.cues.at(m.position_ms)
        if not line:
            line = "等待下一行…" if self.cues.entries else ("可载入这首歌的同步歌词" if local else "系统播放器提供媒体状态")
        self.cue.setText(line)
        self.cue.setToolTip(line)
        self.stage.set_music(m.playing, title, m.energy if local else 0., m.mode)
