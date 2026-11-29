import sys

from PySide6.QtCore import QSettings, Qt
from PySide6.QtGui import QShortcut, QKeySequence
from PySide6.QtWidgets import (QApplication, QFrame, QHBoxLayout, QMainWindow, QPushButton,
                               QStackedWidget, QVBoxLayout, QWidget)

from appearance import label, record_icon, style
from desk_controls import DesktopControls
from library import Library, load_catalog
from lyric_reader import install_lyric_reader
from keepsakes import Keepsakes
from listening import Listening
from music import MusicEngine
from paths import ROOT
from performance_tools import install_performance_tools
from postcards import Postcards
from queue_tools import install_queue_tools
from stage import FloatingPet, Stage


class Window(QMainWindow):
    def __init__(self, engine=None, settings=None):
        super().__init__()
        self.setWindowTitle("大肥鱼同听室 · 建模版")
        self.setMinimumSize(820, 590)
        self.resize(1060, 710)
        self.catalog = load_catalog()
        self.records = {r["id"]: r for r in self.catalog}
        self.engine = engine or MusicEngine(self)
        self.prefs = settings if settings is not None else QSettings("FishListeningRoom", "DafeiyuSolo")
        self.floating = FloatingPet(ROOT)
        self.floating.restoreRequested.connect(self.restore_room)
        self.floating.toggleRequested.connect(self.engine.toggle)
        self.engine.changed.connect(self.sync_float)
        self.closing = False
        base = QWidget(objectName="page")
        self.setCentralWidget(base)
        layout = QVBoxLayout(base)
        layout.setContentsMargins(22, 16, 22, 16)
        layout.setSpacing(11)
        self.header = QHBoxLayout()
        mark = label()
        mark.setPixmap(record_icon().pixmap(43, 43))
        self.header.addWidget(mark)
        self.header.addSpacing(4)
        self.header.addWidget(label("大肥鱼同听室", "brand"))
        self.header.addStretch()
        self.nav = []
        for index, title in enumerate(("同听室", "大肥鱼作品馆")):
            button = QPushButton(title)
            button.setCheckable(True)
            button.clicked.connect(lambda checked=False, i=index: self.navigate(i))
            self.header.addWidget(button)
            self.nav.append(button)
        self.float_btn = QPushButton("放到桌面")
        self.float_btn.setToolTip("缩成透明浮宠；双击播放或暂停，右键返回同听室")
        self.float_btn.clicked.connect(self.float_out)
        self.header.addWidget(self.float_btn)
        layout.addLayout(self.header)
        rule = QFrame(objectName="rule")
        rule.setFrameShape(QFrame.HLine)
        layout.addWidget(rule)
        self.pages = QStackedWidget()
        layout.addWidget(self.pages, 1)
        self.stage = Stage(ROOT)
        self.room = Listening(self.engine, self.stage)
        self.queue_tools = install_queue_tools(self.room)
        self.library = Library(self.catalog)
        self.keepsakes = Keepsakes(self)
        self.pages.addWidget(self.room)
        self.pages.addWidget(self.library)
        self.room.scene.currentIndexChanged.connect(self.set_scene)
        self.stage.set_cast(self.records["fish"])
        self.floating.set_cast(self.records["fish"])
        self.room.scene.setCurrentIndex(max(0, self.room.scene.findData(self.prefs.value("scene", "harbor", type=str))))
        self.set_scene()
        self.engine.set_volume(self.prefs.value("volume", 55, type=int))
        self.file_shortcut = QShortcut(QKeySequence("Ctrl+O"), self)
        self.file_shortcut.activated.connect(self.room.add_files)
        install_lyric_reader(self)
        self.performance = install_performance_tools(self)
        self.stage.set_view_yaw(self.prefs.value("model/yaw", 0, type=int))
        self.desktop = DesktopControls(self)
        self.postcards = Postcards(self)
        self.card_button = QPushButton("明信片")
        self.card_button.setToolTip("为当前歌曲制作同听明信片，或打开以前保存的一张")
        self.card_button.clicked.connect(self.postcards.present)
        self.header.insertWidget(self.header.indexOf(self.float_btn), self.card_button)
        self.navigate(0)

    def navigate(self, index):
        self.pages.setCurrentIndex(index)
        for i, button in enumerate(self.nav):
            button.setChecked(i == index)

    def set_scene(self):
        scene = self.room.scene.currentData()
        self.stage.set_scene(scene)
        self.floating.set_scene(scene)

    def sync_float(self):
        if self.floating.isVisible():
            m = self.engine
            self.floating.set_music(m.playing, m.title, m.energy, m.mode)

    def float_out(self):
        self.floating.show()
        self.sync_float()
        self.hide()

    def restore_room(self):
        if self.closing:
            return
        self.showNormal()
        self.navigate(0)
        self.raise_()
        self.activateWindow()
        self.floating.hide()

    def closeEvent(self, event):
        self.closing = True
        self.desktop.save_preferences()
        self.prefs.setValue("model/yaw", round(self.stage.view_yaw) % 360)
        self.prefs.setValue("scene", self.room.scene.currentData())
        self.prefs.setValue("volume", self.engine.volume)
        self.prefs.sync()
        self.floating.hide()
        self.keepsakes.waiter.stop()
        self.engine.close()
        super().closeEvent(event)


def main():
    app = QApplication(sys.argv)
    style(app)
    window = Window()
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
