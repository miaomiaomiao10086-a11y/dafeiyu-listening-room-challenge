"""A local, non-modal lyric book that follows the listening room's player."""
from PySide6.QtCore import QAbstractListModel, QEvent, QModelIndex, Qt
from PySide6.QtGui import QBrush, QColor, QFont
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QDialog, QHBoxLayout, QLabel,
                               QListView, QPushButton, QVBoxLayout, QWidget)

from lyrics import TimedText


def timestamp(ms):
    minutes, remainder = divmod(ms, 60000)
    return f"{minutes}:{remainder // 1000:02d}"


class CueModel(QAbstractListModel):
    def __init__(self, parent):
        super().__init__(parent)
        self.cues = TimedText()
        self.active = -1

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.cues.entries)

    def data(self, index, role):
        if not index.isValid() or not 0 <= index.row() < self.rowCount():
            return None
        ms, words = self.cues.entries[index.row()]
        if role == Qt.ItemDataRole.DisplayRole:
            return f"{timestamp(ms)}     {words or '间奏'}"
        if role == Qt.ItemDataRole.ToolTipRole:
            return f"从 {timestamp(ms)} 播放" + (f"   {words}" if words else "")
        if index.row() == self.active:
            if role == Qt.ItemDataRole.BackgroundRole:
                return QBrush(QColor("#dcece0"))
            if role == Qt.ItemDataRole.ForegroundRole:
                return QBrush(QColor("#145340"))
            if role == Qt.ItemDataRole.FontRole:
                font = QFont()
                font.setBold(True)
                return font
        return None

    def set_cues(self, cues):
        self.beginResetModel()
        self.cues = cues
        self.active = -1
        self.endResetModel()

    def highlight(self, row):
        if row == self.active:
            return False
        previous, self.active = self.active, row
        for n in (previous, row):
            if n >= 0:
                idx = self.index(n)
                self.dataChanged.emit(idx, idx, [Qt.BackgroundRole, Qt.ForegroundRole, Qt.FontRole])
        return True


class LyricReader(QDialog):
    def __init__(self, window):
        super().__init__(window)
        self.setObjectName("lyricBook")
        self.setWindowTitle("同步歌词本")
        self.setMinimumSize(280, 230)
        self.resize(480, 445)
        self.setModal(False)
        self.engine = window.engine
        self.room = window.room
        self.key = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 12)
        self.title = QLabel(objectName="song")
        self.title.setTextFormat(Qt.PlainText)
        self.title.setWordWrap(True)
        layout.addWidget(self.title)
        self.status = QLabel(objectName="small")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.lines = QListView()
        self.lines.setAccessibleName("同步歌词，单击或按回车从该行播放")
        self.lines.setSelectionMode(QAbstractItemView.NoSelection)
        self.lines.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.lines.setWordWrap(True)
        self.lines.setTextElideMode(Qt.ElideNone)
        self.lines.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.lines.setStyleSheet("QListView {background:#fffdf6; color:#234438; border:1px solid #d5dace;"
                                 "border-radius:8px;} QListView::item {padding:7px 5px;}")
        self.model = CueModel(self)
        self.lines.setModel(self.model)
        self.lines.clicked.connect(self.play_row)
        self.lines.installEventFilter(self)
        layout.addWidget(self.lines, 1)
        actions = QHBoxLayout()
        self.follow = QCheckBox("跟随当前行")
        self.follow.setChecked(True)
        self.follow.toggled.connect(self.scroll_to_current)
        self.import_button = QPushButton("载入 LRC")
        self.import_button.clicked.connect(self.import_file)
        close = QPushButton("关闭")
        close.clicked.connect(self.hide)
        for button in (self.import_button, close):
            button.setAutoDefault(False)
        actions.addWidget(self.follow)
        actions.addStretch()
        actions.addWidget(self.import_button)
        actions.addWidget(close)
        layout.addLayout(actions)

        cue = self.room.cue
        old_layout = cue.parentWidget().layout()
        row = QWidget(cue.parentWidget())
        row_layout = QHBoxLayout(row)
        row_layout.setContentsMargins(0, 0, 0, 0)
        row_layout.setSpacing(6)
        old_item = old_layout.replaceWidget(cue, row)
        del old_item
        row_layout.addWidget(cue, 1)
        self.open_button = QPushButton("歌词本")
        self.open_button.setAccessibleName("打开同步歌词本")
        self.open_button.clicked.connect(self.show_reader)
        row_layout.addWidget(self.open_button)
        cue.setCursor(Qt.PointingHandCursor)
        cue.installEventFilter(self)
        # Existing "载入 LRC" validates the new file and stores it per song.
        self.room.lrc_btn.clicked.connect(self.sync)
        self.engine.changed.connect(self.sync)

    def eventFilter(self, widget, event):
        if widget is self.room.cue and event.type() == QEvent.Type.MouseButtonRelease:
            if event.button() == Qt.LeftButton and widget.rect().contains(event.position().toPoint()):
                self.show_reader()
                return True
        if widget is self.lines and event.type() == QEvent.Type.KeyPress:
            if event.key() in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space):
                self.play_row(self.lines.currentIndex())
                return True
        return super().eventFilter(widget, event)

    def show_reader(self):
        self.show()
        self.sync()
        self.scroll_to_current()
        self.raise_()
        self.activateWindow()

    def scroll_to_current(self, *_):
        if self.follow.isChecked() and self.model.active >= 0:
            self.lines.scrollTo(self.model.index(self.model.active), QAbstractItemView.PositionAtCenter)

    def import_file(self):
        self.room.choose_cues()
        self.sync()

    def sync(self, *_):
        if not self.isVisible():
            return
        engine, room = self.engine, self.room
        local = engine.mode == "local"
        key = (engine.mode, room.cue_key, room.cues)
        if key != self.key:
            self.key = key
            self.model.set_cues(room.cues if local else TimedText())
            self.lines.scrollToTop()
        self.title.setText(engine.title if local else "系统播放器")
        self.import_button.setEnabled(local and bool(room.cue_key))
        if not local:
            self.status.setText("系统播放器提供曲名和进度。切换到同听室播放器可阅读本地时间轴。")
        elif room.cue_error:
            self.status.setText(room.cue_error)
        elif not self.model.rowCount():
            self.status.setText("这首歌还没有同步歌词。可以载入 LRC，或在歌曲旁放置同名 .lrc 文件。")
        else:
            self.status.setText("单击一行，或选中后按回车，从那里开始听。")
        active = self.model.cues.index_at(engine.position_ms) if local else -1
        if self.model.highlight(active):
            self.scroll_to_current()

    def play_row(self, index):
        engine = self.engine
        if not index.isValid() or engine.mode != "local" or not engine.can_seek:
            return
        start, _ = self.model.cues.entries[index.row()]
        if start >= engine.duration_ms:
            self.status.setText("这一行超出了音频时长。")
            return
        if not engine.playing:
            engine.toggle()
        engine.seek(start)
        self.sync()


def install_lyric_reader(window):
    if not hasattr(window, "lyric_reader"):
        window.lyric_reader = LyricReader(window)
    return window.lyric_reader
