"""Da Fei Yu's song dedication in the listening room and on the desktop."""
from typing import NamedTuple

from PySide6.QtCore import QObject, Qt, QSignalBlocker
from PySide6.QtWidgets import QLabel, QPushButton, QSlider


class Beat(NamedTuple):
    speaker: int
    words: str
    gesture: str


def dedication(cast, title, position_ms):
    if not cast or not title:
        return ()
    name = title if len(title) <= 24 else title[:23] + "…"
    if position_ms is None:
        note = "歌名我记住啦。耳机分你一边。"
    else:
        minutes, seconds = divmod(max(0, int(position_ms)) // 1000, 60)
        note = f"看一眼唱盘，现在是 {minutes}:{seconds:02d}。"
    return (Beat(0, f"这首《{name}》，点给你。", "front"),
            Beat(0, note, "side"), Beat(0, "好啦，陪我把这首听完吧。", "front"))


def current_song(engine):
    title = (engine.title or "").strip()
    if engine.mode == "local":
        return title if engine.current_path else ""
    if engine.system_available and title != "等待系统播放器":
        return title
    return ""


class PerformanceTools(QObject):
    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.stage = window.stage
        self.floating = window.floating
        self.engine = window.engine
        self.track = self.track_key()
        self.button = QPushButton("给我点一首")
        self.button.setObjectName("dedication")
        self.button.setToolTip("让大肥鱼把当前这首歌点给你。再点一次收起点歌单。")
        anchor = window.room.reactions["cheer"]
        row = self._find_layout(window.room.layout(), anchor)
        if row is not None:
            row.insertWidget(row.indexOf(anchor) + 1, self.button)
        self.button.clicked.connect(self.toggle)
        self.menu_action = self.floating._menu.addAction("给我点一首")
        self.menu_action.triggered.connect(self.toggle)
        self.stage.setToolTip("轻点互动，左右拖动旋转模型。方向键每次转 15°，Home 回到正面。")
        header = self._find_layout(window.room.layout(), window.room.scene)
        self.yaw_label = QLabel("模型视角")
        self.yaw_slider = QSlider(Qt.Orientation.Horizontal)
        self.yaw_slider.setAccessibleName("模型视角")
        self.yaw_slider.setRange(0, 359)
        self.yaw_slider.setPageStep(15)
        self.yaw_slider.setFixedWidth(100)
        self.yaw_slider.setToolTip("旋转大肥鱼，查看整圈模型")
        self.yaw_label.setBuddy(self.yaw_slider)
        self.yaw_value = QLabel("0°")
        self.yaw_value.setMinimumWidth(34)
        self.yaw_reset = QPushButton("正面")
        self.yaw_reset.setAccessibleName("回到模型正面")
        self.yaw_reset.clicked.connect(lambda: self.stage.set_view_yaw(0))
        if header is not None:
            for control in (self.yaw_label, self.yaw_slider, self.yaw_value, self.yaw_reset):
                header.addWidget(control)
        self.yaw_slider.valueChanged.connect(self.stage.set_view_yaw)
        self.stage.viewYawChanged.connect(self.floating.set_view_yaw)
        self.floating.viewYawChanged.connect(self.stage.set_view_yaw)
        self.stage.viewYawChanged.connect(self.sync_angle)
        self.stage.performanceChanged.connect(lambda: self.mirror(self.stage, self.floating))
        self.floating.performanceChanged.connect(lambda: self.mirror(self.floating, self.stage))
        self.engine.changed.connect(self.on_music)
        self.refresh()

    @staticmethod
    def _find_layout(layout, widget):
        if layout.indexOf(widget) >= 0:
            return layout
        for i in range(layout.count()):
            child = layout.itemAt(i).layout()
            if child is not None:
                found = PerformanceTools._find_layout(child, widget)
                if found is not None:
                    return found
        return None

    def sync_angle(self, yaw):
        degrees = round(yaw) % 360
        with QSignalBlocker(self.yaw_slider):
            self.yaw_slider.setValue(degrees)
        self.yaw_value.setText(f"{degrees}°")

    def track_key(self):
        return (self.engine.mode, str(self.engine.current_path or ""), current_song(self.engine))

    def on_music(self):
        track = self.track_key()
        if track != self.track:
            self.track = track
            if self.stage.performance == "dedication":
                self.stage.stop_performance()
        self.refresh()

    def mirror(self, source, peer):
        peer.copy_performance(source)
        self.refresh()

    def refresh(self):
        running = self.stage.performance == "dedication"
        text = "收起点歌单" if running else "给我点一首"
        self.button.setText(text)
        self.menu_action.setText(text)
        available = bool(current_song(self.engine)) and bool(self.stage.cast)
        self.button.setEnabled(running or available)
        self.menu_action.setEnabled(running or available)

    def toggle(self):
        if self.stage.performance == "dedication":
            self.stage.stop_performance()
            return
        engine = self.engine
        position = engine.position_ms if engine.timeline_known else None
        beats = dedication(self.stage.cast, current_song(engine), position)
        if beats:
            self.stage.start_performance("dedication", beats)


def install_performance_tools(window):
    """Install once and return the controller, safe to call during window setup."""
    controller = getattr(window, "_performance_tools", None)
    if controller is None:
        controller = PerformanceTools(window)
        window._performance_tools = controller
    return controller
