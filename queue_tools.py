"""Compact local queue controls for the existing listening room."""
from pathlib import Path

from PySide6.QtCore import QEvent, QObject, QSignalBlocker, Qt
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import QAbstractItemView, QComboBox, QHBoxLayout, QToolButton

from music import SUFFIXES


MODES = (
    ("顺序播放", "sequence", "按歌单顺序播放，最后一首结束后停下。"),
    ("单曲循环", "repeat_one", "当前歌曲结束后从头再听。手动切歌会换到下一首。"),
    ("本首后停", "stop_after_track", "播完当前歌曲后停下，由你决定接着听哪一首。"),
)


class QueueTools(QObject):
    def __init__(self, room):
        super().__init__(room)
        self.room = room
        self.engine = room.engine
        self.queue = room.queue
        self._last_paths = None
        self._last_mode = None
        stack = room.queue.parentWidget().layout()

        title_index = stack.indexOf(room.queue_title)
        stack.removeWidget(room.queue_title)
        title_row = QHBoxLayout()
        title_row.setSpacing(3)
        title_row.addWidget(room.queue_title, 1)
        self.up = self._button("↑", "上移所选歌曲（Alt+↑）", lambda: self.move(-1))
        self.down = self._button("↓", "下移所选歌曲（Alt+↓）", lambda: self.move(1))
        self.remove = self._button("移出", "移出所选歌曲（Delete）", self.remove_selection)
        for button in (self.up,self.down,self.remove):
            title_row.addWidget(button)
        stack.insertLayout(title_index,title_row)

        add_index = stack.indexOf(room.import_btn)
        stack.removeWidget(room.import_btn)
        add_row = QHBoxLayout()
        add_row.setSpacing(5)
        room.import_btn.setText("＋ 加歌")
        room.import_btn.setAccessibleName("加入本地歌曲")
        room.import_btn.setToolTip("选择本地歌曲，并播放第一首。也可把文件拖入歌单。")
        add_row.addWidget(room.import_btn,1)
        self.mode = QComboBox()
        self.mode.setAccessibleName("本地歌曲播放方式")
        for title, key, detail in MODES:
            self.mode.addItem(title,key)
            self.mode.setItemData(self.mode.count()-1,detail,Qt.ItemDataRole.ToolTipRole)
        self.mode.currentIndexChanged.connect(self.change_mode)
        add_row.addWidget(self.mode)
        stack.insertLayout(add_index,add_row)

        self.queue.setDragDropMode(QAbstractItemView.DragDropMode.DropOnly)
        self.queue.setDropIndicatorShown(False)
        self.queue.setAccessibleName("播放列表。双击或回车播放；支持拖入本地音频、上移、下移和移出。")
        self.queue.setToolTip("从资源管理器将音频文件拖到此处，可一次加入多首。")
        for surface in (room,self.queue,self.queue.viewport()):
            surface.setAcceptDrops(True)
            surface.installEventFilter(self)
        for sequence, operation in (("Alt+Up",lambda: self.move(-1)),("Alt+Down",lambda: self.move(1)),
                                    ("Delete",self.remove_selection)):
            shortcut = QShortcut(QKeySequence(sequence),self.queue)
            shortcut.setContext(Qt.ShortcutContext.WidgetShortcut)
            shortcut.activated.connect(operation)
        self.queue.currentRowChanged.connect(self.sync_buttons)
        self.engine.changed.connect(self.sync)
        self.sync()

    def _button(self, text, title, operation):
        button = QToolButton(self.room)
        button.setText(text)
        button.setAccessibleName(title)
        button.setToolTip(title)
        button.setAutoRaise(True)
        button.setFixedHeight(28)
        button.setMinimumWidth(26)
        button.clicked.connect(operation)
        return button

    def change_mode(self, index):
        self.engine.set_playback_mode(self.mode.itemData(index))

    def move(self, offset):
        index = self.queue.currentRow()
        target = index+offset
        if self.engine.mode == "local" and 0 <= index < self.queue.count() and 0 <= target < self.queue.count():
            self.engine.move_track(index,target)
            self.queue.setCurrentRow(target)

    def remove_selection(self):
        index = self.queue.currentRow()
        if index >= 0 and self.engine.mode == "local":
            self.engine.remove_track(index)
            self.queue.setCurrentRow(min(index,self.queue.count()-1))

    def sync_buttons(self, *ignored):
        row = self.queue.currentRow()
        local = self.engine.mode == "local"
        self.up.setEnabled(local and row > 0)
        self.down.setEnabled(local and 0 <= row < self.queue.count()-1)
        self.remove.setEnabled(local and row >= 0)
        self.mode.setEnabled(local)

    def sync(self):
        paths = self.engine.track_paths
        if paths != self._last_paths:
            for row,path in enumerate(paths):
                item = self.queue.item(row)
                if item:
                    item.setToolTip(str(path))
            self._last_paths = paths
        if self.mode.currentData() != self.engine.playback_mode:
            with QSignalBlocker(self.mode):
                self.mode.setCurrentIndex(self.mode.findData(self.engine.playback_mode))
        self.mode.setToolTip(self.mode.currentData(Qt.ItemDataRole.ToolTipRole))
        if self.engine.mode != self._last_mode:
            self._last_mode = self.engine.mode
            if self.engine.mode == "local":
                self.room.hint.setText("从资源管理器拖入歌曲可加入歌单，双击曲目播放。")
        self.sync_buttons()

    def eventFilter(self, watched, event):
        if event.type() not in (QEvent.Type.DragEnter,QEvent.Type.DragMove,QEvent.Type.Drop):
            return super().eventFilter(watched,event)
        if self.engine.mode != "local" or not event.possibleActions() & Qt.DropAction.CopyAction:
            event.ignore()
            return True
        paths = [url.toLocalFile() for url in event.mimeData().urls()
                 if url.isLocalFile() and Path(url.toLocalFile()).suffix.lower() in SUFFIXES]
        if not paths:
            event.ignore()
            return True
        if event.type() == QEvent.Type.Drop:
            self.engine.append_files(paths)
        event.setDropAction(Qt.DropAction.CopyAction)
        event.accept()
        return True


def install_queue_tools(room):
    if not hasattr(room,"queue_tools"):
        room.queue_tools = QueueTools(room)
    return room.queue_tools
