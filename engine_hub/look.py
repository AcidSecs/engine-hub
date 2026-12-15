"""Metal Cockpit look for Engine Hub: textured metal plates with Phillips screws, glowing text,
3D buttons, picture icons and the title font. Pure Qt, reusable by any PySide6 program.
Pictures live in assets/icons, assets/tiles and assets/fonts."""
import os
import sys
import plat

from PySide6.QtCore import Qt, QRectF, QPointF
from PySide6.QtGui import (QColor, QPainter, QPainterPath, QPixmap, QBrush, QRadialGradient, QLinearGradient,
                           QPen, QFontDatabase, QFont)
from PySide6.QtWidgets import QFrame, QLabel, QGraphicsDropShadowEffect, QPushButton, QTabBar

ASSETS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets")

# which metal each skin is made of (file names in assets/tiles, with _d for dark skins and _l for light ones)
MATERIAL = {"Deep Current": "diamond", "Ember Core": "hex", "Bore-ealis": "brushed", "Neon Tensor": "carbon",
            "Golden Token": "knurl", "Cherry Kernel": "quilt", "Void Pipeline": "perf", "Quiet Quanta": "grain",
            "Glacier Cache": "brushed", "Paper Tiger": "linen"}

_pix = {}
_font = {"family": None}


def _load(path):
    if path not in _pix:
        pm = QPixmap(path)
        _pix[path] = pm if not pm.isNull() else None
    return _pix[path]


def icon_pixmap(name, size, ratio=None):
    """A picture from assets/icons scaled to fit size x size (keeps the shape), or None if missing."""
    pm = _load(os.path.join(ASSETS, "icons", name + ".png"))
    if pm is None:
        return None
    dpr = ratio or 1.0
    px = int(size * dpr)
    out = pm.scaled(px, px, Qt.KeepAspectRatio, Qt.SmoothTransformation)
    out.setDevicePixelRatio(dpr)
    return out


def os_icon_name():
    return "os_windows" if sys.platform.startswith("win") else ("os_mac" if sys.platform == "darwin" else "os_linux")


def kind_icon(kind, size):
    """Picture for a hw_icon kind (gpu, vram, cpu, os, engine, model), or None to use the old drawing."""
    name = {"gpu": "gpu_both", "vram": "vram", "cpu": "cpu", "engine": "engine", "model": "model",
            "os": os_icon_name()}.get(kind)
    return icon_pixmap(name, size) if name else None


def gpu_picture(size, tp, pp, enabled=True):
    """Graphics-card picture: tensor = green, pipeline = orange, both = split, neither = grey."""
    name = "gpu_both" if (tp and pp) else "gpu_tensor" if tp else "gpu_pipeline" if pp else "gpu_neither"
    pm = icon_pixmap(name, int(size * 1.9))
    if pm is None:
        return None
    if not enabled:
        out = QPixmap(pm.size()); out.fill(Qt.transparent)
        p = QPainter(out); p.setOpacity(0.35); p.drawPixmap(0, 0, pm); p.end()
        return out
    return pm


_ui = {"done": False}


def use_same_font_everywhere():
    """Linux and macOS: use the bundled Fira Sans as the program font so the window looks like the Windows one.
    Windows keeps its own system font, so nothing changes there. Safe to call more than once."""
    if plat.IS_WIN or _ui["done"]:
        return
    _ui["done"] = True
    from PySide6.QtGui import QFont, QFontDatabase
    from PySide6.QtWidgets import QApplication
    fam = None
    for w in ("Regular", "Medium", "SemiBold", "Bold"):
        fid = QFontDatabase.addApplicationFont(os.path.join(ASSETS, "fonts", "FiraSans-%s.ttf" % w))
        if fid >= 0 and not fam:
            fam = (QFontDatabase.applicationFontFamilies(fid) or [None])[0]
    app = QApplication.instance()
    if app and fam:
        f = QFont(fam); f.setPointSizeF(9.5)
        app.setFont(f)


def title_family():
    """Registers the bundled Fira Sans Black Italic title font once and returns its family name."""
    if _font["family"] is None:
        fid = QFontDatabase.addApplicationFont(os.path.join(ASSETS, "fonts", "FiraSans-BlackItalic.ttf"))
        fams = QFontDatabase.applicationFontFamilies(fid) if fid >= 0 else []
        _font["family"] = fams[0] if fams else "Bahnschrift SemiBold"
    return _font["family"]


def tile(skin, light):
    kind = MATERIAL.get(skin, "diamond")
    return _load(os.path.join(ASSETS, "tiles", f"{kind}_{'l' if light else 'd'}.png"))


def draw_screw(p, cx, cy, light=False, turn=0.0, r=6.5):
    p.save(); p.setRenderHint(QPainter.Antialiasing)
    g = QRadialGradient(QPointF(cx - r * .35, cy - r * .4), r * 1.5)
    g.setColorAt(0.0, QColor("#f2f5fa")); g.setColorAt(0.45, QColor("#9aa6b8")); g.setColorAt(1.0, QColor("#38414f"))
    p.setPen(QPen(QColor(5, 7, 11, 230), 1.0)); p.setBrush(QBrush(g)); p.drawEllipse(QPointF(cx, cy), r, r)
    p.translate(cx, cy); p.rotate(turn)
    pen = QPen(QColor(15, 19, 26, 235), r * .30); pen.setCapStyle(Qt.RoundCap); p.setPen(pen)
    k = r * .58
    p.drawLine(QPointF(-k, 0), QPointF(k, 0)); p.drawLine(QPointF(0, -k), QPointF(0, k))
    p.restore()


class Plate(QFrame):
    """A big card made of textured metal with four Phillips screws in the corners."""
    TURNS = (20.0, -35.0, 62.0, 8.0)

    def __init__(self, skin="Deep Current", light=False):
        super().__init__()
        self.setObjectName("card"); self.skin = skin; self.light = light

    def set_skin(self, skin, light):
        self.skin = skin; self.light = light; self.update()

    def paintEvent(self, ev):
        super().paintEvent(ev)
        p = QPainter(self); p.setRenderHint(QPainter.Antialiasing)
        path = QPainterPath(); path.addRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), 11, 11)
        t = tile(self.skin, self.light)
        if t is not None:
            p.save(); p.setClipPath(path); p.drawTiledPixmap(self.rect(), t); p.restore()
        w, h = self.width(), self.height(); m = 12
        for (x, y), turn in zip(((m, m), (w - m, m), (m, h - m), (w - m, h - m)), self.TURNS):
            draw_screw(p, x, y, self.light, turn)
        p.end()


def glow(widget, color="#ffffff", blur=14, alpha=110):
    """Soft light halo behind the text of a label."""
    if widget.graphicsEffect() is not None:
        return
    fx = QGraphicsDropShadowEffect(widget)
    c = QColor(color); c.setAlpha(alpha)
    fx.setColor(c); fx.setBlurRadius(blur); fx.setOffset(0, 0)
    widget.setGraphicsEffect(fx)


def apply_glow(root, light):
    """Puts the halo behind every plain text label in the window (not on light skins, where it would smear)."""
    if light:
        return
    for lab in root.findChildren(QLabel):
        if lab.pixmap() is not None and not lab.pixmap().isNull():
            continue
        if lab.property("noglow") or not lab.text():
            continue
        glow(lab, "#cfe6ff", 16, 170)


def style_tabs(tabbar, light):
    if not light and tabbar.graphicsEffect() is None:
        glow(tabbar, "#ffffff", 14, 120)


def _hex(c):
    return QColor(c).name()


def extra_qss(C, zoom=1.0):
    """3D buttons, glowing tabs and metal inputs, added after the base style sheet."""
    acc = QColor(C.ACCENT); btn = QColor(C.BTN); light = bool(getattr(C, "IS_LIGHT", False))
    top = btn.lighter(135 if not light else 104).name(); bot = btn.darker(118).name()
    edge = btn.darker(220 if not light else 150).name()
    ptop = acc.lighter(125).name(); pbot = acc.darker(125).name(); pedge = acc.darker(210).name()
    ptxt = "#ffffff" if light or acc.lightness() < 120 else "#1a1206"
    a = acc; glow_c = f"rgba({a.red()},{a.green()},{a.blue()},"
    sel_bg = (f"qradialgradient(cx:.5,cy:.62,radius:.85,fx:.5,fy:.62,stop:0 {glow_c}95),stop:.55 {glow_c}30),stop:1 {glow_c}0))")
    tabtxt = C.TEXT
    return f"""
QPushButton {{ background:qlineargradient(x1:0,y1:0,x2:0,y2:1,stop:0 {top},stop:1 {bot});
  border:1px solid {C.BORDER2}; border-bottom:4px solid {edge}; border-radius:9px; padding:8px 16px 6px 16px; }}
QPushButton:hover:!disabled {{ background:qlineargradient(x1:0,y1:0,x2:0,y2:1,stop:0 {btn.lighter(160).name()},stop:1 {btn.lighter(118).name()}); }}
QPushButton:pressed {{ border-bottom:1px solid {edge}; padding:11px 16px 5px 16px; }}
QPushButton:checked {{ background:qlineargradient(x1:0,y1:0,x2:0,y2:1,stop:0 {C.BTNH},stop:1 {btn.darker(115).name()}); border:1px solid {C.GREEN}; border-bottom:4px solid {C.GREEN}; }}
QPushButton:disabled {{ border-bottom:3px solid {C.BORDER}; }}
QPushButton#primary {{ background:qlineargradient(x1:0,y1:0,x2:0,y2:1,stop:0 {ptop},stop:.5 {C.ACCENT},stop:1 {pbot});
  color:{ptxt}; border:1px solid {pedge}; border-bottom:4px solid {pedge}; font-weight:700; }}
QPushButton#primary:hover:!disabled {{ background:qlineargradient(x1:0,y1:0,x2:0,y2:1,stop:0 {acc.lighter(145).name()},stop:1 {acc.lighter(110).name()}); }}
QPushButton#small, QPushButton#zoom {{ padding:5px 10px 3px 10px; border-bottom:3px solid {edge}; }}
QScrollArea {{ background:transparent; border:none; }}
QScrollArea > QWidget > QWidget {{ background:transparent; }}
QTabBar::tab {{ color:{tabtxt}; font-weight:600; padding:9px 18px; border-bottom:2px solid transparent; background:transparent; }}
QTabBar::tab:hover {{ border-bottom:2px solid {C.BORDER2}; }}
QTabBar::tab:selected {{ color:{C.ACCENT}; font-weight:700; border-bottom:2px solid {C.ACCENT}; background:{sel_bg}; }}
QTabBar::tab:disabled {{ color:{C.DIM}; font-weight:600; }}
QLineEdit, QComboBox, QSpinBox, QPlainTextEdit {{ border:1px solid {C.BORDER2}; border-top:2px solid {QColor(C.INPUT).darker(160).name()}; border-radius:7px; }}
"""

