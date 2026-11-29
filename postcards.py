"""A listening moment saved as an ordinary PNG, with an optional local return trip."""
from dataclasses import asdict, dataclass, replace
import hashlib
import json
from pathlib import Path
import re

from PySide6.QtCore import QIODevice, QPoint, QRect, QRectF, QSaveFile, Qt
from PySide6.QtGui import (QColor, QFont, QFontMetrics, QImage, QImageReader, QImageWriter,
                          QPainter, QPainterPath, QPen, QPixmap, QRegion)
from PySide6.QtWidgets import (QDialog, QFileDialog, QHBoxLayout, QLabel, QPushButton,
                               QSizePolicy, QVBoxLayout, QWidget)

from appearance import label
from keepsakes import Moment
from listening import stamp
from music import BASE, DEMO_TITLES, SUFFIXES
from paths import ROOT


CARD_KEY = "DafeiyuSoloMomentV1"
LEGACY_KEY = "ListeningRoomMomentV1"
SCENES = {"harbor": "海湾听歌位", "room": "大肥鱼的起居室"}
BLOCK = 128 * 1024


def fingerprint(path):
    """A bounded local match for relocation, using the file length and both ends."""
    path = Path(path)
    size = path.stat().st_size
    digest = hashlib.sha256(str(size).encode("ascii"))
    with path.open("rb") as stream:
        digest.update(stream.read(BLOCK))
        if size > BLOCK:
            stream.seek(max(BLOCK, size-BLOCK))
            digest.update(stream.read(BLOCK))
    return digest.hexdigest()


@dataclass(frozen=True)
class Card:
    title: str
    audio: str
    position: int
    scene: str
    yaw: int = 0

    @classmethod
    def capture(cls, window):
        m = window.engine
        if m.mode != "local" or not m.current_path or not m.timeline_known:
            raise ValueError("请先在同听室载入一首本地歌曲，再取景。")
        path = Path(m.current_path)
        demos = [(BASE / "audio" / (name+".wav")).resolve() for name in DEMO_TITLES]
        if path.resolve() in demos:
            reference = "demo/" + str(demos.index(path.resolve()))
        else:
            reference = "match/" + fingerprint(path)
        return cls(m.title[:120], reference, max(0, int(m.position_ms)),
                   window.room.scene.currentData(), round(window.stage.display_yaw) % 360)

    @classmethod
    def decode(cls, data, *, legacy=False):
        if not data or len(data) > 2048:
            raise ValueError("这张图片没有同听室的回听信息。")
        try:
            fields = json.loads(data)
        except ValueError:
            raise ValueError("卡片里的回听信息无法读取。") from None
        if legacy:
            if not isinstance(fields, dict) or fields.get("partner") != "":
                raise ValueError("这张旧卡片未记录大肥鱼独处的场景。请选择单宠版或旧版独处明信片。")
            fields.pop("partner")
        try:
            card = cls(**fields)
        except TypeError:
            raise ValueError("卡片里的回听信息无法读取。") from None
        valid = (isinstance(card.title, str) and 0 < len(card.title) <= 120
                 and isinstance(card.audio, str)
                 and re.fullmatch(r"demo/[01]|match/[a-f0-9]{64}", card.audio)
                 and type(card.position) is int and 0 <= card.position <= 2**31-1
                 and type(card.yaw) is int and 0 <= card.yaw < 360
                 and isinstance(card.scene, str) and card.scene in SCENES)
        if not valid:
            raise ValueError("回听信息不完整，无法还原这张卡片。")
        return card


def draw_card(window, card):
    art = QImage(1100, 766, QImage.Format_RGB32)
    art.fill(QColor("#f6f2e6"))
    p = QPainter(art)
    p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
    def write(rect, value, size, bold=False, color="#1e493d", align=Qt.AlignLeft):
        f = QFont("Microsoft YaHei UI")
        f.setPixelSize(size)
        f.setBold(bold)
        p.setFont(f)
        p.setPen(QColor(color))
        short = QFontMetrics(f).elidedText(value, Qt.ElideRight, rect.width())
        p.drawText(rect, align | Qt.AlignVCenter, short)
    write(QRect(49, 18, 550, 60), "大肥鱼的同听明信片", 30, True)
    write(QRect(608, 23, 440, 50), SCENES[card.scene], 21, align=Qt.AlignRight)
    bounds = QRectF(45, 90, 1010, 478)
    clip = QPainterPath()
    clip.addRoundedRect(bounds, 21, 21)
    p.save()
    p.setClipPath(clip)
    stage = window.stage
    # Paint the actual widget at print resolution, including its current poses and speech.
    if stage.width() and stage.height():
        p.fillRect(bounds, QColor("#e2d7bf"))
        scale = min(bounds.width()/stage.width(), bounds.height()/stage.height())
        p.translate(bounds.center().x()-stage.width()*scale/2,
                    bounds.center().y()-stage.height()*scale/2)
        p.scale(scale, scale)
        stage.render(p, QPoint(), QRegion(), QWidget.RenderFlag.DrawChildren)
    p.restore()
    write(QRect(51, 582, 880, 42), "和大肥鱼一起听", 22)
    write(QRect(49, 631, 735, 73), card.title, 46, True)
    p.setPen(QPen(QColor("#a6b49e"), 2))
    p.drawLine(837, 605, 837, 703)
    write(QRect(852, 603, 192, 42), "听到这里", 18, align=Qt.AlignRight)
    write(QRect(850, 642, 196, 64), stamp(card.position), 40, True, align=Qt.AlignRight)
    p.end()
    card = replace(card, yaw=round(stage.display_yaw) % 360)
    art.setText(CARD_KEY, json.dumps(asdict(card), ensure_ascii=False, separators=(",", ":")))
    return card, art


def write_card(path, image):
    store = QSaveFile(str(path))
    if not store.open(QIODevice.WriteOnly):
        raise OSError(store.errorString())
    writer = QImageWriter(store, b"png")
    if not writer.write(image):
        store.cancelWriting()
        raise OSError(writer.errorString())
    if not store.commit():
        raise OSError(store.errorString())


def read_card(path):
    if Path(path).stat().st_size > 24 * 1024 * 1024:
        raise ValueError("这张图片超过 24 MB。")
    reader = QImageReader(str(path), b"png")
    size = reader.size()
    if not size.isValid() or size.width() > 5000 or size.height() > 5000 or size.width()*size.height() > 12000000:
        raise ValueError("请选择同听室导出的 PNG 明信片。")
    data = reader.text(CARD_KEY)
    card = Card.decode(data) if data else Card.decode(reader.text(LEGACY_KEY), legacy=True)
    image = reader.read()
    if image.isNull():
        raise ValueError("图片没有完整读出。")
    return card, image


class Postcards(QDialog):
    def __init__(self, window):
        super().__init__(window)
        self.setObjectName("postcardDialog")
        self.window = window
        self.card = None
        self.image = QImage()
        self.setWindowTitle("大肥鱼 · 同听明信片")
        self.resize(670, 545)
        self.setMinimumSize(460, 330)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 12, 16, 14)
        self.preview = QLabel(alignment=Qt.AlignCenter)
        self.preview.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Ignored)
        layout.addWidget(self.preview, 1)
        self.status = label(name="small", wrap=True)
        preview_actions = QHBoxLayout()
        preview_actions.addWidget(self.status, 1)
        self.sample_button = QPushButton("打开示例")
        self.sample_button.setToolTip("预览大肥鱼的海湾明信片，体验从卡片回听《潮汐来信》")
        self.sample_button.clicked.connect(self.open_sample)
        preview_actions.addWidget(self.sample_button)
        layout.addLayout(preview_actions)
        row = QHBoxLayout()
        self.capture_button = QPushButton("此刻取景")
        self.load_button = QPushButton("打开明信片")
        self.recall_button = QPushButton("回到这一刻")
        self.export_button = QPushButton("保存 PNG", objectName="primary")
        self.capture_button.clicked.connect(self.capture)
        self.load_button.clicked.connect(self.open_file)
        self.recall_button.clicked.connect(self.recall)
        self.export_button.clicked.connect(self.export)
        for button in (self.capture_button, self.load_button, self.recall_button, self.export_button):
            row.addWidget(button)
        layout.addLayout(row)
        self.controls()

    def present(self):
        if not self.isVisible():
            self.capture()
        self.show()
        self.raise_()
        self.activateWindow()

    def capture(self):
        try:
            card, image = draw_card(self.window, Card.capture(self.window))
        except (OSError, ValueError) as error:
            self.status.setText(str(error))
            return
        self.card, self.image = card, image
        self.status.setText("这张 PNG 带有歌名、进度、场景和模型视角。外部音频只保存匹配指纹。")
        self.controls()

    def load(self, path):
        try:
            card, image = read_card(path)
        except (OSError, ValueError) as error:
            self.status.setText(str(error))
            return False
        self.card, self.image = card, image
        self.status.setText("已打开。内置曲可以直接回听，自己的歌可在这台电脑上重新选择。")
        self.controls()
        return True

    def open_file(self):
        path, _ = QFileDialog.getOpenFileName(self, "打开同听明信片", "", "同听明信片 (*.png)")
        if path:
            self.load(path)

    def open_sample(self):
        if self.load(ROOT / "大肥鱼的海湾明信片.png"):
            self.status.setText("点「回到这一刻」，和大肥鱼在海湾从 00:12 接着听《潮汐来信》。")

    def export(self):
        path, _ = QFileDialog.getSaveFileName(self, "保存同听明信片", "同听明信片.png", "PNG 图片 (*.png)")
        if path and self.card:
            if not path.lower().endswith(".png"):
                path += ".png"
            try:
                write_card(path, self.image)
            except OSError as error:
                self.status.setText(str(error))
            else:
                self.status.setText("明信片已保存。可以用图片查看器看，也可以下次在同听室打开。")

    def recall(self, checked=False, *, file=None):
        card = self.card
        if not card:
            return False
        if card.audio.startswith("demo/"):
            path = BASE / "audio" / (DEMO_TITLES[int(card.audio[-1])]+".wav")
        else:
            stamp_id = card.audio.split("/", 1)[1]
            current = self.window.engine.current_path
            path = None
            if file is None:
                # Check only the active track and same-title tracks already in this session.
                candidates = [p for p in self.window.engine.track_paths if Path(p).stem[:120] == card.title]
                if current:
                    candidates.insert(0, current)
                for candidate in dict.fromkeys(map(str, candidates)):
                    try:
                        if fingerprint(candidate) == stamp_id:
                            path = Path(candidate)
                            break
                    except OSError:
                        continue
            if path is None:
                if file is None:
                    file, _ = QFileDialog.getOpenFileName(self, "为这张明信片选原来那首歌", "",
                                                         "音频文件 ("+" ".join("*"+s for s in sorted(SUFFIXES))+")")
                if not file:
                    return False
                path = Path(file)
                try:
                    if not path.is_file() or path.suffix.lower() not in SUFFIXES or fingerprint(path) != stamp_id:
                        raise ValueError("所选音频与卡片记录不匹配，请重新选原文件。")
                except (OSError, ValueError) as error:
                    self.status.setText(str(error))
                    return False
        if not path.is_file():
            self.status.setText("找不到这首歌。")
            return False
        mark = Moment(str(path.resolve()),card.title,card.position,card.scene,card.yaw)
        if self.window.keepsakes.restore(mark):
            self.accept()
            return True
        self.status.setText("这首歌暂时无法载入。")
        return False

    def controls(self):
        self.export_button.setEnabled(self.card is not None)
        self.recall_button.setEnabled(self.card is not None)
        self.resize_preview()

    def resize_preview(self):
        if not self.image.isNull() and self.preview.width() > 0 and self.preview.height() > 0:
            self.preview.setPixmap(QPixmap.fromImage(self.image).scaled(self.preview.size(), Qt.KeepAspectRatio,
                                                                        Qt.SmoothTransformation))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.resize_preview()
