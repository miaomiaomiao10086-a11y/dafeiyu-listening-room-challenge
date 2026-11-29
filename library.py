import json
from pathlib import Path

from PySide6.QtCore import QProcess, Qt, QUrl
from PySide6.QtGui import QDesktopServices, QPixmap
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QListWidget, QListWidgetItem,
                               QPushButton, QVBoxLayout, QWidget)

from appearance import label
from paths import ROOT, local_directory


FISH_WORKS = ("fish", "harness", "live", "interior", "daily", "studio", "costumes", "mobile")


def load_catalog():
    source = json.loads((ROOT / "catalog.json").read_text(encoding="utf-8-sig"))
    records = [row for row in source if row["id"] in FISH_WORKS]
    indexed = {row["id"]: row for row in records}
    if len(records) != len(indexed) or set(indexed) != set(FISH_WORKS):
        raise ValueError("大肥鱼作品馆缺少条目或编号重复")
    return [indexed[key] for key in FISH_WORKS]


def local_entries():
    file = local_directory() / "local-entries.json"
    try:
        entries = json.loads(file.read_text(encoding="utf-8-sig"))
        if isinstance(entries, dict):
            return {key: value for key, value in entries.items()
                    if key in FISH_WORKS and isinstance(value, str) and value}
    except (OSError, ValueError):
        pass
    return {}


class Library(QWidget):
    def __init__(self, records, parent=None):
        super().__init__(parent)
        self.records = [record for record in records if record["id"] in FISH_WORKS]
        self.entries = local_entries()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 6, 0, 0)
        layout.addWidget(label("大肥鱼作品馆", "h1"))
        split = QHBoxLayout()
        split.setSpacing(16)
        layout.addLayout(split, 1)
        self.list = QListWidget()
        self.list.setAccessibleName("大肥鱼的八份作品档案")
        self.list.setMinimumWidth(224)
        self.list.setMaximumWidth(355)
        split.addWidget(self.list, 2)
        card = QFrame(objectName="card")
        view = QVBoxLayout(card)
        view.setContentsMargins(24, 16, 24, 20)
        view.setSpacing(8)
        self.art = label()
        self.art.setAlignment(Qt.AlignCenter)
        self.art.setMinimumHeight(100)
        view.addWidget(self.art, 1)
        self.era, self.name = label(name="eyebrow"), label(name="h1")
        self.short, self.description = label(wrap=True), label(name="muted", wrap=True)
        self.origin = label(name="small", wrap=True)
        for widget in (self.era, self.name, self.short, self.description, self.origin):
            view.addWidget(widget)
        row = QHBoxLayout()
        self.open = QPushButton("打开原项目位置", objectName="primary")
        self.open.setToolTip("在文件管理器中查看这份作品的本机原工程")
        self.open.clicked.connect(self.open_folder)
        self.room_link = QPushButton("打开本机原房间")
        self.room_link.setToolTip("访问大肥鱼原版房间的本机地址，需原房间已启动")
        self.room_link.clicked.connect(lambda: QDesktopServices.openUrl(QUrl("http://127.0.0.1:18700/live")))
        row.addWidget(self.open)
        row.addWidget(self.room_link)
        row.addStretch()
        view.addLayout(row)
        self.feedback = label(name="small", wrap=True)
        view.addWidget(self.feedback)
        split.addWidget(card, 3)
        self.original = QPixmap()
        for record in self.records:
            item = QListWidgetItem(record["name"])
            item.setToolTip(record["short"])
            self.list.addItem(item)
        self.list.currentRowChanged.connect(self.display)
        self.list.setCurrentRow(0)

    def display(self, index):
        if not 0 <= index < len(self.records):
            return
        r = self.records[index]
        self.name.setText(r["name"])
        self.era.setText("   /   ".join(v for v in (r["era"], r["kind"]) if v))
        self.short.setText(r["short"])
        self.description.setText(r["description"])
        self.origin.setText("来源  ·  " + r["origin"])
        self.original = QPixmap(str(ROOT / r["image"])) if r.get("image") else QPixmap()
        self.resize_art()
        path = self.entries.get(r["id"])
        self.location = Path(path) if path else None
        available = bool(self.location and self.location.exists())
        self.open.setEnabled(available)
        live = r["id"] == "live" and available
        self.room_link.setVisible(live)
        self.feedback.setText("先启动原房间服务，再点“打开本机原房间”。" if live
                              else ("" if available else "这台电脑尚未关联原项目位置。"))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "original"):
            self.resize_art()

    def resize_art(self):
        if self.original.isNull():
            self.art.setText("项目档案")
            return
        height = max(95, min(280, self.height() - 300))
        self.art.setPixmap(self.original.scaled(max(125, self.width() // 2 - 75), height,
                                                Qt.KeepAspectRatio, Qt.SmoothTransformation))

    def open_folder(self):
        if self.location and self.location.exists():
            if self.location.is_file() and QProcess.startDetached("explorer.exe", ["/select," + str(self.location)])[0]:
                return
            folder = self.location if self.location.is_dir() else self.location.parent
            if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder))):
                self.feedback.setText("资源管理器未能打开这个位置。")

