"""Controls that travel with the transparent pet on the Windows desktop."""
from PySide6.QtCore import QEvent, QObject, QPoint, Qt, QSignalBlocker
from PySide6.QtGui import QActionGroup, QGuiApplication, QKeySequence, QShortcut
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QPushButton, QSizePolicy,
                               QSlider, QStyle, QVBoxLayout)

from appearance import label
from listening import stamp, tool_button


SIZES = {"小": (220, 148), "中": (285, 188), "大": (365, 242)}


def fit_top_left(point, width, height, area):
    return QPoint(min(max(point.x(), area.left()), max(area.left(), area.right()-width+1)),
                  min(max(point.y(), area.top()), max(area.top(), area.bottom()-height+1)))


class DesktopControls(QObject):
    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.pet = window.floating
        self.engine = window.engine
        self.prefs = window.prefs
        self.desired = self.prefs.value("desktop/controls", True, type=bool)
        self.scale = self.prefs.value("desktop/scale", "中", type=str)
        if self.scale not in SIZES:
            self.scale = "中"
        self.used = False
        self.scrubbing = False
        self.panel = QFrame(self.pet, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
        self.panel.setObjectName("card")
        self.panel.setWindowTitle("大肥鱼 · 桌角播放器")
        self.panel.setAccessibleName("桌角播放器")
        self.escape = QShortcut(QKeySequence("Esc"), self.panel)
        self.escape.activated.connect(window.restore_room)
        layout = QVBoxLayout(self.panel)
        layout.setContentsMargins(12, 7, 12, 8)
        layout.setSpacing(3)
        head = QHBoxLayout()
        self.title = label(name="h2")
        self.title.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        head.addWidget(self.title, 1)
        self.fold = QPushButton("收起")
        self.fold.setToolTip("右键浮宠可重新展开桌角播放器")
        self.fold.clicked.connect(lambda: self.show_controls(False))
        head.addWidget(self.fold)
        layout.addLayout(head)
        timing = QHBoxLayout()
        self.elapsed = label("0:00", "small")
        timing.addWidget(self.elapsed)
        self.seek = QSlider(Qt.Horizontal)
        self.seek.setAccessibleName("桌角播放进度")
        self.seek.sliderPressed.connect(lambda: setattr(self, "scrubbing", True))
        self.seek.sliderReleased.connect(self.seek_done)
        self.seek.valueChanged.connect(self.seek_input)
        timing.addWidget(self.seek, 1)
        layout.addLayout(timing)
        row = QHBoxLayout()
        self.prev = tool_button(self.panel, "上一首", QStyle.SP_MediaSkipBackward, self.engine.previous)
        self.play = QPushButton("播放", objectName="primary")
        self.play.clicked.connect(self.engine.toggle)
        self.next = tool_button(self.panel, "下一首", QStyle.SP_MediaSkipForward, self.engine.next)
        self.mark = QPushButton("记下此刻")
        self.mark.clicked.connect(self.save_mark)
        for widget in (self.prev, self.play, self.next, self.mark):
            row.addWidget(widget)
        layout.addLayout(row)
        self.panel.resize(308, self.panel.sizeHint().height())
        self.menu = self.pet._menu
        self.menu.addSeparator()
        self.panel_action = self.menu.addAction("显示桌角播放器")
        self.panel_action.setCheckable(True)
        self.panel_action.setChecked(self.desired)
        self.panel_action.triggered.connect(self.show_controls)
        scale_menu = self.menu.addMenu("浮宠大小")
        scale_group = QActionGroup(scale_menu)
        self.scale_actions = {}
        for size in SIZES:
            action = scale_menu.addAction(size)
            scale_group.addAction(action)
            action.setCheckable(True)
            action.setChecked(size == self.scale)
            action.triggered.connect(lambda checked=False, val=size: self.set_size(val))
            self.scale_actions[size] = action
        self.pet.resize(*SIZES[self.scale])
        last = self.prefs.value("desktop/position")
        if isinstance(last, QPoint):
            screen = QGuiApplication.screenAt(last) or self.pet.screen()
            if screen:
                self.pet.move(fit_top_left(last, self.pet.width(), self.pet.height(), screen.availableGeometry()))
        self.pet.installEventFilter(self)
        self.engine.changed.connect(self.sync)

    def eventFilter(self, obj, event):
        kind = event.type()
        if obj is self.pet:
            if kind == QEvent.Show:
                self.used = True
                self.show_controls(self.desired)
            elif kind == QEvent.Hide:
                self.panel.hide()
            elif kind in (QEvent.Move, QEvent.Resize) and self.panel.isVisible():
                self.place()
        return super().eventFilter(obj, event)

    def place(self):
        bounds = self.pet.frameGeometry()
        screen = QGuiApplication.screenAt(bounds.center()) or self.pet.screen()
        if screen is None:
            return
        area = screen.availableGeometry()
        y = bounds.top() - self.panel.height() - 4
        if y < area.top():
            y = bounds.bottom() + 5
        point = QPoint(bounds.center().x() - self.panel.width()//2, y)
        self.panel.move(fit_top_left(point, self.panel.width(), self.panel.height(), area))

    def show_controls(self, show):
        self.desired = bool(show)
        self.panel_action.setChecked(self.desired)
        if self.desired and self.pet.isVisible():
            self.place()
            self.panel.show()
            self.sync()
        else:
            self.panel.hide()

    def set_size(self, size):
        anchor = self.pet.frameGeometry().bottomRight()
        self.scale = size
        self.pet.resize(*SIZES[size])
        screen = QGuiApplication.screenAt(anchor) or self.pet.screen()
        if screen:
            new_pos = anchor-QPoint(self.pet.width()-1, self.pet.height()-1)
            self.pet.move(fit_top_left(new_pos, self.pet.width(), self.pet.height(), screen.availableGeometry()))
        self.place()

    def save_mark(self):
        self.window.keepsakes.save()
        self.mark.setText("已记下")

    def seek_input(self, value):
        if self.scrubbing:
            self.elapsed.setText(stamp(value))
        elif self.seek.isEnabled():
            self.engine.seek(value)

    def seek_done(self):
        self.scrubbing = False
        self.engine.seek(self.seek.value())

    def sync(self):
        if not self.panel.isVisible():
            return
        m = self.engine
        if self.title.toolTip() != m.title:
            self.mark.setText("记下此刻")
        self.title.setText(self.title.fontMetrics().elidedText(m.title, Qt.ElideRight, max(140,self.title.width())))
        self.title.setToolTip(m.title)
        self.play.setText("暂停" if m.playing else "播放")
        self.play.setEnabled(m.transport_supported)
        self.prev.setEnabled(m.can_previous)
        self.next.setEnabled(m.can_next)
        self.mark.setEnabled(m.mode == "local" and bool(m.current_path) and m.timeline_known)
        self.seek.setEnabled(m.can_seek and m.duration_ms > 0)
        if not self.scrubbing:
            self.elapsed.setText(stamp(m.position_ms))
            with QSignalBlocker(self.seek):
                self.seek.setRange(0, max(0, m.duration_ms))
                self.seek.setValue(m.position_ms)

    def save_preferences(self):
        if self.used:
            self.prefs.setValue("desktop/position", self.pet.pos())
            self.prefs.setValue("desktop/scale", self.scale)
            self.prefs.setValue("desktop/controls", self.desired)
        self.panel.hide()
