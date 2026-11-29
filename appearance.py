from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QLabel


PAPER = "#f6f4ec"
INK = "#183e39"
GREEN = "#1d6a59"


def label(value="", name="", wrap=False):
    widget = QLabel(value)
    widget.setTextFormat(Qt.PlainText)
    widget.setObjectName(name)
    widget.setWordWrap(wrap)
    return widget


def record_icon():
    image = QPixmap(68, 68)
    image.fill(Qt.transparent)
    p = QPainter(image)
    p.setRenderHint(QPainter.Antialiasing)
    p.setBrush(QColor(INK))
    p.setPen(Qt.NoPen)
    p.drawRoundedRect(1, 1, 66, 66, 20, 20)
    p.setPen(QPen(QColor("#bcd5b8"), 2))
    for radius in (22, 15):
        p.drawArc(34-radius, 34-radius, 2*radius, 2*radius, 30*16, 243*16)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor("#ffa66e"))
    p.drawEllipse(28, 28, 12, 12)
    p.end()
    return QIcon(image)


def style(app):
    app.setFont(QFont("Microsoft YaHei UI", 10))
    app.setWindowIcon(record_icon())
    app.setStyleSheet("""
      QMainWindow, QWidget#page, QDialog#lyricBook, QDialog#postcardDialog {
          background: #f5f3eb; color: #1f4039; }
      QDialog#lyricBook QCheckBox { color: #203e39; }
      QLabel { color: #203e39; }
      QLabel#brand { font-size: 25px; font-weight: 700; }
      QLabel#h1 { font-size: 25px; font-weight: 700; }
      QLabel#h2 { font-size: 17px; font-weight: 650; }
      QLabel#song { font-size: 20px; font-weight: 700; }
      QLabel#muted { color: #51695f; font-size: 13px; }
      QLabel#small { color: #536b62; font-size: 12px; }
      QLabel#eyebrow { color: #347362; font-size: 12px; font-weight: 650; }
      QLabel#caption { background: #e7ede0; color: #285849; padding: 7px 12px; border-radius: 9px; }
      QFrame#card { background: #fffdf6; border: 1px solid #d5dace; border-radius: 15px; }
      QFrame#rule { background: #d4d9cc; border: none; max-height: 1px; }
      QPushButton, QComboBox { background: #fffdf6; color: #204c40; border: 1px solid #c7cfc2;
          border-radius: 9px; padding: 6px 12px; min-height: 21px; }
      QPushButton:hover, QComboBox:hover { background: #e5ece0; }
      QToolButton { color: #204c40; background: transparent; border: 0; padding: 2px; }
      QToolButton:disabled { color: #738476; }
      QToolButton:hover:enabled { background: #e5ece0; border-radius: 4px; }
      QPushButton:focus, QComboBox:focus, QListWidget:focus { border: 2px solid #54856a; }
      QPushButton:pressed { background: #d6e4d4; }
      QPushButton#primary, QPushButton:checked { background: #225d4d; color: #ffffff; border: 1px solid #225d4d; }
      QPushButton#primary:hover { background: #164c3d; }
      QPushButton:disabled, QComboBox:disabled { color: #758278; background: #eeefe6; border-color: #dddfd6; }
      QListWidget { background: #fffdf6; border: 1px solid #d5dace; border-radius: 9px; padding: 4px; outline: 0; }
      QListWidget::item { padding: 8px 7px; border-radius: 6px; color: #234438; }
      QListWidget::item:selected { background: #dbe9d7; color: #164a3a; }
      QListWidget::item:hover:!selected { background: #f0f1e8; }
      QSlider::groove:horizontal { height: 4px; background: #cdd5c6; border-radius: 2px; }
      QSlider::sub-page:horizontal { background: #367962; border-radius: 2px; }
      QSlider::handle:horizontal { background: #245c4c; width: 13px; margin: -5px 0; border-radius: 6px; }
      QScrollArea { border: none; background: transparent; }
      QToolTip { color: white; background: #23483f; padding: 4px; }
    """)
