"""Short-lived listening bookmarks that restore a song and a listening spot."""
from dataclasses import dataclass

from PySide6.QtCore import QTimer
from PySide6.QtMultimedia import QMediaPlayer


@dataclass(frozen=True)
class Moment:
    path: str
    title: str
    position: int
    scene: str
    yaw: int = 0


class Keepsakes:
    def __init__(self, window):
        self.window = window
        self.room = window.room
        self.engine = window.engine
        self.moments = []
        self.pending = None
        self.attempts = 0
        self.waiter = QTimer(window, interval=45)
        self.waiter.timeout.connect(self.finish_seek)
        self.room.save_moment.clicked.connect(self.save)
        self.room.recall.clicked.connect(self.recall)
        self.room.moments.currentIndexChanged.connect(self.update_button)
        self.update_button()

    def update_button(self):
        self.room.recall.setEnabled(self.room.moments.currentIndex() >= 0)

    def save(self):
        m = self.engine
        if m.mode != "local" or not m.current_path or not m.timeline_known:
            return
        stage = self.window.floating if self.window.floating.isVisible() else self.window.stage
        stage.repaint()
        mark = Moment(m.current_path, m.title, int(m.position_ms), self.room.scene.currentData(),
                      round(stage.display_yaw) % 360)
        if len(self.moments) >= 20:
            self.moments.pop(0)
            self.room.moments.removeItem(0)
        self.moments.append(mark)
        minutes, secs = divmod(mark.position // 1000, 60)
        text = f"{minutes}:{secs:02d}  ·  {mark.title}  ·  {self.room.scene.currentText()}"
        self.room.moments.addItem(text)
        self.room.moments.setCurrentIndex(len(self.moments)-1)
        self.room.moments.setToolTip(text)

    def recall(self):
        i = self.room.moments.currentIndex()
        if not 0 <= i < len(self.moments):
            return
        mark = self.moments[i]
        self.restore(mark)

    def restore(self, mark):
        m = self.engine
        if m.current_path != mark.path:
            m.add_files([mark.path])
        if m.current_path != mark.path:
            self.room.book_status.setText("这首歌已经移走，暂时无法回放。")
            return False
        self.window.stage.set_exploring(False)
        self.room.scene.setCurrentIndex(max(0, self.room.scene.findData(mark.scene)))
        self.window.stage.set_view_yaw(mark.yaw)
        if not m.playing:
            m.toggle()
        self.window.navigate(0)
        self.pending = mark
        self.attempts = 0
        self.waiter.start()
        self.finish_seek()
        return True

    def finish_seek(self):
        mark, m = self.pending, self.engine
        ready = m.player.mediaStatus() in (QMediaPlayer.LoadedMedia, QMediaPlayer.BufferedMedia,
                                           QMediaPlayer.BufferingMedia)
        if mark and mark.path == m.current_path and m.can_seek and ready:
            m.seek(mark.position)
            self.room.book_status.setText("已回到当时的歌曲、进度、场景和模型视角。")
        elif mark and mark.path == m.current_path and self.attempts < 90:
            self.attempts += 1
            return
        else:
            self.room.book_status.setText("这次未能定位到记下的时间。")
        self.waiter.stop()
        self.pending = None
