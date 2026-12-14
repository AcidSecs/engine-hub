"""Small drawn widgets for the Engine Hub window: GPU cards with colour coding, legend, back-end chips,
memory sticks, the VRAM plan bars and a fold-out section. Colours are read from core at draw time so skins work."""
from PySide6.QtCore import Qt, QRectF, QPointF, QSize
from PySide6.QtGui import QColor, QPixmap, QPainter, QPen, QPainterPath, QPolygonF, QFont, QBrush
from PySide6.QtWidgets import (QWidget, QHBoxLayout, QVBoxLayout, QLabel, QFrame, QPushButton, QGridLayout, QSizePolicy)
import core as C


def gpu_chip(size, tp, pp, enabled=True):
    """A graphics-card picture. Fill colour: tensor = mint, pipeline = amber, both = a diagonal split of both,
    neither = grey. Same colours in every skin so the legend always matches."""
    import look
    _pm = look.gpu_picture(size, tp, pp, enabled)
    if _pm is not None:
        return _pm
    w = int(size * 1.5); h = size
    pm = QPixmap(w, h); pm.fill(Qt.transparent)
    p = QPainter(pm); p.setRenderHint(QPainter.Antialiasing)
    body = QPainterPath(); body.addRoundedRect(QRectF(1.5, h * .12, w - 3, h * .70), 4, 4)
    p.setPen(Qt.NoPen)
    if not enabled:
        p.setBrush(QColor("#3a4256")); p.drawPath(body)
    elif tp and pp:
        p.save(); p.setClipPath(body)
        p.setBrush(QColor(C.TP_COLOR)); p.drawRect(QRectF(0, 0, w, h))
        tri = QPolygonF([QPointF(w * .62, 0), QPointF(w, 0), QPointF(w, h), QPointF(w * .38, h)])
        p.setBrush(QColor(C.PP_COLOR)); p.drawPolygon(tri)
        p.restore()
    else:
        col = C.TP_COLOR if tp else (C.PP_COLOR if pp else C.NO_COLOR)
        p.setBrush(QColor(col)); p.drawPath(body)
    # fans and bracket drawn dark over the colour so the shape reads on any skin
    p.setPen(QPen(QColor(0, 0, 0, 150), max(size / 22.0, 1.2))); p.setBrush(QColor(0, 0, 0, 55))
    for cx in (.30, .70):
        p.drawEllipse(QPointF(w * cx, h * .47), h * .20, h * .20)
    p.setPen(QPen(QColor(0, 0, 0, 150), max(size / 14.0, 1.6))); p.drawLine(QPointF(w * .10, h * .90), QPointF(w * .50, h * .90))
    p.setPen(QPen(QColor(255, 255, 255, 120), 1)); p.setBrush(Qt.NoBrush); p.drawPath(body)
    p.end()
    return pm


def swatch(tp, pp, size=14):
    pm = QPixmap(size, size); pm.fill(Qt.transparent)
    p = QPainter(pm); p.setRenderHint(QPainter.Antialiasing); p.setPen(Qt.NoPen)
    path = QPainterPath(); path.addRoundedRect(QRectF(0, 0, size, size), 3, 3); p.setClipPath(path)
    if tp and pp:
        p.setBrush(QColor(C.TP_COLOR)); p.drawRect(QRectF(0, 0, size, size))
        p.setBrush(QColor(C.PP_COLOR)); p.drawPolygon(QPolygonF([QPointF(size * .62, 0), QPointF(size, 0), QPointF(size, size), QPointF(size * .38, size)]))
    else:
        p.setBrush(QColor(C.TP_COLOR if tp else (C.PP_COLOR if pp else C.NO_COLOR))); p.drawRect(QRectF(0, 0, size, size))
    p.end()
    return pm


ROW_H = 30


class GpuNumbered(QWidget):
    """Section 'GPUs': one row per card with its picture, number and name.
    With mode='vram' the same rows show the memory of each card and a total underneath."""
    def __init__(self, mode="gpu"):
        super().__init__(); self.mode = mode
        self.v = QVBoxLayout(self); self.v.setContentsMargins(0, 0, 0, 0); self.v.setSpacing(2)
        self.holder = QVBoxLayout(); self.v.addLayout(self.holder); self.v.addStretch()
        self.show_text("Detecting...")

    def _clear(self):
        while self.holder.count():
            it = self.holder.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
            elif it.layout():
                while it.layout().count():
                    x = it.layout().takeAt(0)
                    if x.widget():
                        x.widget().deleteLater()

    def show_text(self, text):
        self._clear()
        lab = QLabel(text); lab.setStyleSheet("font-size:14px;font-weight:600"); lab.setWordWrap(True)
        self.holder.addWidget(lab)

    def fill(self, gpus, caps):
        self._clear()
        total = 0.0
        if not gpus:
            self.show_text("No graphics card found"); return
        for i, g in enumerate(gpus):
            row = QHBoxLayout(); row.setSpacing(8); row.setContentsMargins(0, 0, 0, 0)
            tp, pp = caps[i] if i < len(caps) else (False, False)
            has = bool(g.get("total_gb"))
            if self.mode == "gpu":
                ic = QLabel(); ic.setPixmap(gpu_chip(20, tp, pp, enabled=has)); ic.setFixedSize(32, ROW_H)
                n = QLabel(f"{g['n']}"); n.setStyleSheet(f"color:{C.ACCENT};font-weight:700;font-size:14px"); n.setFixedWidth(14)
                nm = QLabel(g["name"]); nm.setStyleSheet(f"font-size:13px;font-weight:600;color:{C.TEXT if has else C.DIM}")
                nm.setToolTip(g["name"] + (" (no memory figures available)" if not has else ""))
                row.addWidget(ic); row.addWidget(n); row.addWidget(nm, 1)
            else:
                n = QLabel(f"{g['n']}"); n.setStyleSheet(f"color:{C.ACCENT};font-weight:700;font-size:14px"); n.setFixedWidth(14)
                if has:
                    t = QLabel(f"{g['total_gb']:.1f} GB"); total += g["total_gb"]
                    t.setStyleSheet("font-size:13px;font-weight:600")
                    f = QLabel(f"{g['free_gb']:.1f} free"); f.setStyleSheet(f"color:{C.DIM};font-size:11px")
                else:
                    t = QLabel("shared"); t.setStyleSheet(f"color:{C.DIM};font-size:13px"); f = QLabel("")
                row.addWidget(n); row.addWidget(t); row.addWidget(f); row.addStretch()
            wrap = QWidget(); wrap.setFixedHeight(ROW_H); wrap.setLayout(row)
            self.holder.addWidget(wrap)
        if self.mode == "vram":
            line = QFrame(); line.setFrameShape(QFrame.HLine); line.setStyleSheet(f"color:{C.LINE}"); self.holder.addWidget(line)
            tl = QLabel(f"Total  <b>{total:.1f} GB</b>"); tl.setStyleSheet("font-size:14px"); self.holder.addWidget(tl)


class Legend(QWidget):
    def __init__(self):
        super().__init__()
        h = QHBoxLayout(self); h.setContentsMargins(0, 0, 0, 0); h.setSpacing(6)
        for tp, pp, text in ((True, False, "Tensor parallelism"), (False, True, "Pipeline parallelism"),
                             (True, True, "Both"), (False, False, "Neither")):
            s = QLabel(); s.setPixmap(swatch(tp, pp)); s.setFixedSize(14, 14)
            t = QLabel(text); t.setStyleSheet(f"color:{C.DIM};font-size:11px")
            h.addWidget(s); h.addWidget(t); h.addSpacing(8)
        h.addStretch()
        self.setToolTip("Each graphics card in the list is painted with these colours so you can see at a glance what it can do. "
                        "Tensor parallelism needs two or more identical cards. Pipeline parallelism needs two or more cards of any kind.")


class AccelChips(QWidget):
    """CUDA, ROCm, oneAPI, Vulkan, MUSA, CANN. Lit with the card numbers when found, dim when not."""
    NAMES = {"CUDA": "NVIDIA CUDA", "ROCm": "AMD ROCm / HIP", "oneAPI": "Intel oneAPI", "Vulkan": "Vulkan (any maker)",
             "MUSA": "Moore Threads MUSA", "CANN": "Huawei Ascend CANN"}

    def __init__(self):
        super().__init__()
        self.h = QHBoxLayout(self); self.h.setContentsMargins(0, 0, 0, 0); self.h.setSpacing(6)

    def fill(self, accel):
        while self.h.count():
            it = self.h.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
        for k in ("CUDA", "ROCm", "oneAPI", "Vulkan", "MUSA", "CANN"):
            nums = (accel or {}).get(k, [])
            lab = QLabel((f"{k}  " + " ".join(f"#{n}" for n in nums)) if nums else k)
            if nums:
                lab.setStyleSheet(f"color:{C.TEXT};background:{C.SEL};border:1px solid {C.ACCENT};border-radius:10px;padding:2px 10px;font-size:12px;font-weight:600")
                lab.setToolTip(f"{self.NAMES[k]} is available on GPU " + ", ".join(str(n) for n in nums) + ".")
            else:
                lab.setStyleSheet(f"color:{C.DIM};background:transparent;border:1px dashed {C.BORDER2};border-radius:10px;padding:2px 10px;font-size:12px")
                lab.setToolTip(f"{self.NAMES[k]}: not found on this PC.")
            self.h.addWidget(lab)
        self.h.addStretch()


class Fold(QWidget):
    """A section with a title button that opens and closes the text under it."""
    def __init__(self, title, text=""):
        super().__init__(); self.title = title
        v = QVBoxLayout(self); v.setContentsMargins(0, 0, 0, 0); v.setSpacing(4)
        self.btn = QPushButton(); self.btn.setObjectName("fold"); self.btn.setCheckable(True); self.btn.toggled.connect(self._t)
        self.body = QLabel(text); self.body.setWordWrap(True); self.body.setTextFormat(Qt.RichText)
        self.body.setStyleSheet(f"background:{C.INNER};border:1px solid {C.BORDER};border-radius:8px;padding:10px")
        self.body.setVisible(False)
        v.addWidget(self.btn); v.addWidget(self.body); self._t(False)

    def _t(self, on):
        self.btn.setText(("▾  " if on else "▸  ") + self.title); self.body.setVisible(on)

    def set_text(self, text):
        self.body.setText(text)


def shrinkable(w):
    """Lets every label inside w get narrower than its text (the window fits instead of scrolling)."""
    from PySide6.QtWidgets import QSizePolicy
    for lab in w.findChildren(QLabel):
        lab.setMinimumWidth(0)
        lab.setSizePolicy(QSizePolicy.Ignored, lab.sizePolicy().verticalPolicy())


class Dimms(QWidget):
    """One small card per memory stick: slot, size, type and speed, maker, channel."""
    def __init__(self):
        super().__init__()
        self.h = QHBoxLayout(self); self.h.setContentsMargins(0, 0, 0, 0); self.h.setSpacing(8)

    def fill(self, mods):
        while self.h.count():
            it = self.h.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
        if not mods:
            l = QLabel("Memory sticks could not be read."); l.setStyleSheet(f"color:{C.DIM};font-size:12px"); self.h.addWidget(l); return
        for i, m in enumerate(mods):
            f = QFrame(); f.setObjectName("cell"); lay = QVBoxLayout(f); lay.setContentsMargins(8, 4, 8, 4); lay.setSpacing(0)
            t = QLabel(f"{m['gb']} GB {m['type']}-{m['speed']}" if m["type"] else f"{m['gb']} GB {m['speed']} MT/s")
            t.setStyleSheet("font-size:12px;font-weight:700")
            ch = f"Channel {m['channel']}" if m["channel"] else m["slot"]
            s = QLabel(f"{m['maker']} · {m['kind']} · {ch}"); s.setStyleSheet(f"color:{C.DIM};font-size:11px")
            lay.addWidget(t); lay.addWidget(s)
            f.setToolTip(f"Stick {i + 1}: {m['slot']}\n{m['gb']} GB {m['type']} {m['kind']} at {m['speed']} MT/s\n"
                         f"Maker: {m['maker']}\nPart number: {m['part'] or 'not reported'}\nChannel: {m['channel'] or 'not reported'}")
            shrinkable(f); f.setMinimumWidth(0); self.h.addWidget(f, 1)


class Budget(QWidget):
    """The VRAM plan: one bar per card split into other programs, model, context, runtime and free."""
    def __init__(self):
        super().__init__(); self.plan = None; self.setMinimumHeight(120)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.MinimumExpanding)

    def set_plan(self, plan):
        self.plan = plan
        n = len(plan["rows"]) if plan else 0
        self.setMinimumHeight(max(70 + 62 * n, 120)); self.update()

    PARTS = (("other", "Other programs", "#e0674a"), ("model", "Model weights", "#3fa0ff"),
             ("ctx", "Context (conversation memory)", "#a46bff"), ("runtime", "Engine overhead", "#ffb347"),
             ("free", "Free", "#2f3b57"))

    def paintEvent(self, ev):
        p = QPainter(self); p.setRenderHint(QPainter.Antialiasing)
        w = self.width(); y = 0
        f = QFont(self.font()); f.setPixelSize(12); p.setFont(f)
        # legend
        x = 0
        for key, text, col in self.PARTS:
            p.setBrush(QColor(col)); p.setPen(Qt.NoPen); p.drawRoundedRect(QRectF(x, 4, 12, 12), 3, 3)
            p.setPen(QColor(C.DIM)); tw = p.fontMetrics().horizontalAdvance(text)
            p.drawText(int(x + 17), 15, text); x += 17 + tw + 16
        y = 28
        if not self.plan or not self.plan["rows"]:
            p.setPen(QColor(C.DIM)); p.drawText(0, y + 20, "No graphics card with memory numbers found."); return
        for r in self.plan["rows"]:
            p.setPen(QColor(C.TEXT)); p.drawText(0, y + 12, f"GPU {r['n']}  {r['name']}" + (f"   ·   {r['run_label']}" if r.get("run_label") else ""))
            p.setPen(QColor(C.DIM))
            free = r["free"]
            p.drawText(0, y + 28, f"{r['total']:.1f} GB total   ·   {r.get('other_label', 'other programs')} {r['other']:.1f}   ·   model {r['model']:.1f}   ·   "
                                  f"context {r['ctx']:.1f}   ·   overhead {r['runtime']:.1f}   ·   {free:.1f} free")
            bx, bw, bh = 0, w - 2, 14; by = y + 34
            p.setPen(Qt.NoPen); p.setBrush(QColor("#2f3b57")); p.drawRoundedRect(QRectF(bx, by, bw, bh), 5, 5)
            cx = 0.0
            for key, _t, col in self.PARTS[:4]:
                seg = r[key] / r["total"] * bw if r["total"] else 0
                if seg > 0.5:
                    p.setBrush(QColor(col)); p.drawRect(QRectF(cx, by, seg, bh))
                cx += seg
            y += 62
        p.end()
