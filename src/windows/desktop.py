"""Token Monitor desktop window (token-monitor.exe): pairs this PC with the Toss Front and shows the link.

One header line holds the symbol, the title, the overall state and the window buttons; the body is white
rounded sheets on the grey page, with TDS colours like the Front's dashboard. Pairing lists the Fronts
found on the local network and takes the six-digit code in six cells. Network and agent work runs on
background threads, so the window never stalls. The logic is shared with the command line through control.py.

  token-monitor.exe                 open the window
  token-monitor.exe --uninstall     open it with the removal question (Windows Settings > Apps)
  token-monitor.exe --preview DIR   render both pages with sample data to DIR and exit (no network)
"""

from __future__ import annotations

import ctypes
import os
import sys
import threading
from ctypes import wintypes
from pathlib import Path

if not getattr(sys, "frozen", False):
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # python -I leaves the script's folder off sys.path

from PySide6.QtCore import QEvent, QObject, QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (QColor, QFont, QFontDatabase, QFontMetrics, QGuiApplication, QKeySequence, QPainter, QPen,
                           QPixmap, QPolygonF)
from PySide6.QtWidgets import (QApplication, QButtonGroup, QCheckBox, QDialog, QFrame, QHBoxLayout, QLabel,
                               QLineEdit, QPushButton, QScrollArea, QSizePolicy, QStackedWidget, QVBoxLayout, QWidget)

import icon
import pairing
import agent
import control

INK, BODY, SUB, FAINT = "#f4f5f7", "#dce0e7", "#b3bac6", "#a2acbb"
BLUE, BLUE_SOFT, RED, LINE = "#529bff", "#1b3554", "#ff8593", "#3c424d"
HEADER = 66

STYLE = """
QWidget {font-family:"Pretendard";font-size:15px;font-weight:400;color:#f4f5f7;}
QWidget#root {background:#101013;}
QLabel {background:transparent;}
QFrame#sheet {background:#1e2027;border:0;border-radius:18px;}
QScrollArea, QWidget#fronts {background:#1e2027;border:0;}
QScrollBar:vertical {background:transparent;width:10px;}
QScrollBar::handle:vertical {background:#444b59;border-radius:3px;min-height:28px;margin:0 0 0 4px;}
QScrollBar::handle:vertical:hover {background:#a2acbb;}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {height:0;}
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {background:transparent;}
QFrame#rule {background:#444b59;border:0;}
QPushButton {min-height:22px;padding:9px 15px;border:0;border-radius:11px;background:#2b2f38;color:#dce0e7;
    font-weight:600;outline:none;}
QPushButton:hover {background:#3c424d;}
QPushButton:pressed {background:#444b59;}
QPushButton:disabled {background:#2b2f38;color:#919baa;}
QPushButton#primary {background:#2469d7;color:#ffffff;}
QPushButton#primary:hover {background:#2b73dc;}
QPushButton#primary:pressed {background:#195cc3;}
QPushButton#primary:disabled {background:#263950;color:#9caec6;}
QPushButton#minor {background:#1b3554;color:#8fc4ff;}
QPushButton#minor:hover {background:#284665;}
QPushButton#minor:pressed {background:#31567d;}
QPushButton#minor:disabled {background:#2b2f38;color:#919baa;}
QPushButton#danger {background:#46242d;color:#ff93a0;}
QPushButton#danger:hover {background:#572b36;}
QPushButton#danger:pressed {background:#68333d;}
QPushButton#destructive {background:#bd3547;color:#ffffff;}
QPushButton#destructive:hover {background:#ae2f42;}
QPushButton#destructive:pressed {background:#d22030;}
QPushButton#windowTool,QPushButton#closeTool,QPushButton#frontRow {background:transparent;padding:0;min-height:0;
    border-radius:10px;}
QPushButton#windowTool:hover {background:#3c424d;}
QPushButton#windowTool:pressed {background:#444b59;}
QPushButton#closeTool:hover {background:#bd3547;}
QPushButton#closeTool:pressed {background:#d22030;}
QPushButton:focus {background:#444b59;}
QPushButton#primary:focus {background:#195cc3;}
QPushButton#minor:focus {background:#31567d;}
QPushButton#danger:focus {background:#68333d;}
QPushButton#destructive:focus {background:#d22030;}
QLineEdit {border:0;border-radius:11px;padding:9px 12px;background:#2b2f38;color:#f4f5f7;font-weight:500;
    selection-background-color:#2469d7;selection-color:#ffffff;}
QLineEdit:focus {background:#1b3554;}
QToolTip {background:#343a45;color:#ffffff;border:0;padding:6px 9px;}
"""

PILL = {  # background, text, dot
    "ok": ("#12342c", "#56e7aa", "#24ce92"),
    "warn": ("#432f18", "#ffc478", "#ffaf45"),
    "bad": ("#46242d", "#ff93a0", "#ff8593"),
    "busy": ("#1b3554", "#8fc4ff", "#529bff"),
    "idle": ("#2b2f38", "#c4ccd9", "#919baa"),
}


def pen(color: str, width: float = 1.6) -> QPen:
    return QPen(QColor(color), width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)


def label(text: str, size: int = 15, color: str = INK, weight: int = 400, wrap: bool = False) -> QLabel:
    item = QLabel(text)
    item.setTextFormat(Qt.TextFormat.PlainText)     # names and errors come from the network: never rich text
    item.setStyleSheet(f"font-size:{size}px;color:{color};font-weight:{weight};")
    item.setWordWrap(wrap)
    return item


def button(text: str, slot, kind: str | None = None) -> QPushButton:
    item = QPushButton(text)
    if kind:
        item.setObjectName(kind)
    item.setCursor(Qt.CursorShape.PointingHandCursor)
    item.setFocusPolicy(Qt.FocusPolicy.TabFocus)    # the focus style then marks keyboard focus only
    item.setAutoDefault(False)
    item.clicked.connect(slot)
    return item


def sheet(spacing: int = 12) -> tuple[QFrame, QVBoxLayout]:
    frame = QFrame()
    frame.setObjectName("sheet")
    layout = QVBoxLayout(frame)
    layout.setContentsMargins(22, 20, 22, 20)
    layout.setSpacing(spacing)
    return frame, layout


def step(number: str, title: str) -> QWidget:
    row = QWidget()
    line = QHBoxLayout(row)
    line.setContentsMargins(0, 0, 0, 0)
    line.setSpacing(9)
    badge = QLabel(number)
    badge.setFixedSize(24, 24)
    badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
    badge.setStyleSheet(f"background:{BLUE_SOFT};color:#8fc4ff;border-radius:12px;font-size:13px;font-weight:700;")
    line.addWidget(badge)
    line.addWidget(label(title, 17, INK, 700))
    line.addStretch()
    return row


def symbol(kind: str, size: int, ratio: float) -> QPixmap:
    """The Front device for the status sheet, or a warning mark for dialogs."""
    pix = QPixmap(round(size * ratio), round(size * ratio))
    pix.setDevicePixelRatio(ratio)
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.scale(size / 48, size / 48)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor("#46242d" if kind == "warning" else "#2b2f38"))
    p.drawRoundedRect(QRectF(0, 0, 48, 48), 15, 15)
    if kind == "warning":
        p.setPen(pen(RED, 2.4))
        p.drawLine(QPointF(24, 15), QPointF(24, 27))
        p.drawPoint(QPointF(24, 33))
    else:
        p.setPen(pen("#c4ccd9", 2))
        p.setBrush(QColor("#ffffff"))
        p.drawRoundedRect(QRectF(15, 9, 18, 30), 4, 4)
        p.setPen(pen(icon.CLAUDE, 3))
        p.drawLine(QPointF(20, 18), QPointF(28, 18))
        p.setPen(pen(icon.CODEX, 3))
        p.drawLine(QPointF(20, 24), QPointF(24, 24))
    p.end()
    return pix


class Pill(QWidget):
    """A state in a tinted capsule with a dot, as the Front shows its connection badge."""

    def __init__(self):
        super().__init__()
        self.state, self.text = "idle", ""
        self.setStyleSheet("font-size:13px;font-weight:600;")
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)

    def set(self, state: str, text: str) -> None:
        self.state, self.text = state, text
        self.setAccessibleName(text)
        self.updateGeometry()
        self.update()

    def sizeHint(self) -> QSize:
        return QSize(QFontMetrics(self.font()).horizontalAdvance(self.text) + 36, 30)

    def paintEvent(self, event):
        fill, text, dot = PILL[self.state]
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(fill))
        p.drawRoundedRect(QRectF(self.rect()), 15, 15)
        p.setBrush(QColor(dot))
        p.drawEllipse(QPointF(15, self.height() / 2), 4, 4)
        p.setPen(QColor(text))
        p.setFont(self.font())
        p.drawText(self.rect().adjusted(25, 0, 0, 0), Qt.AlignmentFlag.AlignVCenter, self.text)
        p.end()


class Check(QCheckBox):
    def __init__(self, title: str):
        super().__init__(title)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.setAccessibleName(title)
        self.setMinimumHeight(38)

    def sizeHint(self) -> QSize:
        return QSize(self.fontMetrics().horizontalAdvance(self.text()) + 46, 38)

    def hitButton(self, point) -> bool:
        return self.rect().contains(point)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        active = self.isEnabled()
        if active and (self.underMouse() or self.hasFocus()):
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(BLUE_SOFT if self.hasFocus() else "#2b2f38"))
            p.drawRoundedRect(QRectF(self.rect()), 10, 10)
        x, y = 8.0, (self.height() - 20) / 2
        if self.isChecked():
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(BLUE if active else "#919baa"))
            p.drawRoundedRect(QRectF(x, y, 20, 20), 6, 6)
            p.setPen(pen("#ffffff", 2.2))
            p.drawPolyline(QPolygonF([QPointF(x + 5, y + 10), QPointF(x + 8.6, y + 13.7), QPointF(x + 15.5, y + 6.4)]))
        else:
            p.setBrush(QColor("#1e2027" if active else "#2b2f38"))
            p.setPen(pen(BLUE if active and self.underMouse() else "#919baa", 1.6))
            p.drawRoundedRect(QRectF(x + 1, y + 1, 18, 18), 5, 5)
        p.setPen(QColor(BODY if active else "#919baa"))
        p.setFont(self.font())
        p.drawText(self.rect().adjusted(37, 0, -3, 0), Qt.AlignmentFlag.AlignVCenter, self.text())
        p.end()


class WindowButton(QPushButton):
    def __init__(self, owner: QWidget, mode: str):
        super().__init__()
        self.owner, self.mode = owner, mode
        self.setObjectName("closeTool" if mode == "close" else "windowTool")
        self.setFixedSize(38, 36)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAutoDefault(False)
        title = "닫기" if mode == "close" else "최소화"
        self.setToolTip(title)
        self.setAccessibleName(title)
        self.clicked.connect(owner.close if mode == "close" else owner.showMinimized)

    def paintEvent(self, event):
        super().paintEvent(event)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.translate(self.width() / 2, self.height() / 2)
        p.setPen(pen("#ffffff" if self.mode == "close" and self.underMouse() else "#c4ccd9", 1.6))
        if self.mode == "close":
            p.drawLine(-5, -5, 5, 5)
            p.drawLine(-5, 5, 5, -5)
        else:
            p.drawLine(-6, 0, 6, 0)
        p.end()


class FrontRow(QPushButton):
    """One Front found on the network: radio mark, device name, address and pairing state."""

    def __init__(self, front: dict):
        super().__init__()
        self.front = front
        self.setObjectName("frontRow")
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        state = "연결 코드 표시 중" if front.get("pairing") else "다른 PC와 연결됨" if front.get("paired") else ""
        self.detail = front["host"] + (f" · {state}" if state else "")
        self.setAccessibleName(f"{front.get('name') or 'Front'} {self.detail}")

    # The style sheet's min-height would undo setFixedHeight, so the height comes from the size hints.
    def sizeHint(self) -> QSize:
        return QSize(200, 62)

    def minimumSizeHint(self) -> QSize:
        return QSize(120, 62)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self.isChecked() or self.underMouse():
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(BLUE_SOFT if self.isChecked() else "#2a2e36"))
            p.drawRoundedRect(QRectF(self.rect()), 12, 12)
        center = QPointF(22, self.height() / 2)
        if self.isChecked():
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(BLUE))
            p.drawEllipse(center, 10, 10)
            p.setBrush(QColor("#ffffff"))
            p.drawEllipse(center, 4, 4)
        else:
            p.setPen(pen("#919baa", 1.6))
            p.setBrush(QColor("#ffffff"))
            p.drawEllipse(center, 9, 9)
        font = QFont(self.font())
        font.setPixelSize(16)
        font.setWeight(QFont.Weight.DemiBold)
        p.setFont(font)
        p.setPen(QColor(INK))
        p.drawText(QRectF(44, 9, self.width() - 52, 24), Qt.AlignmentFlag.AlignVCenter, self.front.get("name") or "Front")
        font.setPixelSize(13)
        font.setWeight(QFont.Weight.Normal)
        p.setFont(font)
        p.setPen(QColor(SUB))
        p.drawText(QRectF(44, 32, self.width() - 52, 20), Qt.AlignmentFlag.AlignVCenter, self.detail)
        p.end()


class CodeInput(QWidget):
    """Six cells for the pairing code; digits, Backspace, paste and Enter."""

    changed = Signal(str)
    submitted = Signal()
    CELL, HEIGHT, GAP, MIDDLE = 48, 60, 8, 14

    def __init__(self):
        super().__init__()
        self.value, self.error = "", False
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_InputMethodEnabled, False)
        self.setCursor(Qt.CursorShape.IBeamCursor)
        self.setAccessibleName("연결 코드 6자리")
        self.setFixedSize(6 * self.CELL + 4 * self.GAP + self.MIDDLE, self.HEIGHT)

    def set_value(self, value: str) -> None:
        self.value = "".join(ch for ch in value if ch.isdigit())[:6]
        self.error = False
        self.update()
        self.changed.emit(self.value)

    def set_error(self, on: bool) -> None:
        self.error = on
        self.update()

    def keyPressEvent(self, event):
        key, text = event.key(), event.text()
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.submitted.emit()
        elif key == Qt.Key.Key_Backspace:
            self.set_value(self.value[:-1])
        elif key in (Qt.Key.Key_Delete, Qt.Key.Key_Escape):
            self.set_value("")
        elif event.matches(QKeySequence.StandardKey.Paste):
            self.set_value(self.value + QGuiApplication.clipboard().text())
        elif text.isdigit():
            self.set_value(self.value + text)
        else:
            super().keyPressEvent(event)

    def mousePressEvent(self, event):
        self.setFocus(Qt.FocusReason.MouseFocusReason)

    def focusInEvent(self, event):
        super().focusInEvent(event)
        self.update()

    def focusOutEvent(self, event):
        super().focusOutEvent(event)
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        font = QFont(self.font())
        font.setPixelSize(28)
        font.setWeight(QFont.Weight.Bold)
        p.setFont(font)
        current = min(len(self.value), 5)
        for i in range(6):
            x = i * (self.CELL + self.GAP) + (self.MIDDLE - self.GAP if i >= 3 else 0)
            cell = QRectF(x + 1, 1, self.CELL - 2, self.HEIGHT - 2)
            active = self.hasFocus() and i == current
            p.setBrush(QColor("#46242d" if self.error else BLUE_SOFT if active else "#2b2f38"))
            p.setPen(pen(RED if self.error and active else BLUE, 2) if active else Qt.PenStyle.NoPen)
            p.drawRoundedRect(cell, 12, 12)
            if i < len(self.value):
                p.setPen(QColor(RED if self.error else INK))
                p.drawText(cell, Qt.AlignmentFlag.AlignCenter, self.value[i])
            elif active:
                p.setPen(pen(BLUE, 2))
                p.drawLine(QPointF(cell.center().x(), 18), QPointF(cell.center().x(), self.HEIGHT - 18))
        p.end()


class Scrim(QWidget):
    """Dims the window behind a dialog."""

    def __init__(self, host: QWidget):
        super().__init__(host)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setGeometry(host.rect())
        host.installEventFilter(self)

    def eventFilter(self, host, event):
        if event.type() == QEvent.Type.Resize:
            self.setGeometry(host.rect())
        return False

    def paintEvent(self, event):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(0, 0, 0, 143))
        p.end()


class Dialog(QDialog):
    """A rounded modal sheet over a dimmed window. buttons: (text, object name, accepts)."""

    def __init__(self, owner: QWidget, title: str, body: str, buttons, warning: bool = False):
        super().__init__(owner, Qt.WindowType.Dialog | Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setStyleSheet(STYLE)
        self.setWindowTitle(title)
        self.setFixedWidth(420)
        self._scrim = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(26, 24, 26, 22)
        layout.setSpacing(10)
        if warning:
            mark = QLabel()
            mark.setPixmap(symbol("warning", 44, self.devicePixelRatioF()))
            layout.addWidget(mark)
        layout.addWidget(label(title, 19, INK, 700, wrap=True))
        layout.addWidget(label(body, 14, SUB, wrap=True))
        layout.addSpacing(8)
        row = QHBoxLayout()
        row.setSpacing(8)
        row.addStretch()
        first = None
        for text, kind, accepts in buttons:
            item = button(text, self.accept if accepts else self.reject, kind)
            item.setMinimumWidth(84)
            row.addWidget(item)
            first = first or item
        layout.addLayout(row)
        if first:
            first.setFocus()                        # the first button (cancel) is the default

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#242731"))
        p.drawRoundedRect(QRectF(self.rect()), 20, 20)
        p.end()

    def showEvent(self, event):
        super().showEvent(event)
        host = self.parentWidget()
        if host and host.isVisible():
            self._scrim = Scrim(host)
            self._scrim.show()
            center = host.frameGeometry().center()
            self.move(center.x() - self.width() // 2, center.y() - self.height() // 2)

    def hideEvent(self, event):
        if self._scrim:
            self._scrim.deleteLater()
            self._scrim = None
        super().hideEvent(event)


class Relay(QObject):
    done = Signal(object)


class Window(QWidget):
    """A borderless window that Windows still treats as a normal one: shadow, rounded corners and a thin border
    on Windows 11, Alt+Space and taskbar minimize. The client area covers the whole window, so no frame shows
    between the edge and the content (with a native frame left in place, a 1 px unpainted strip showed on the
    left, right and bottom). The body draws one header with its own buttons; the size is fixed."""

    def __init__(self):
        super().__init__(None, Qt.WindowType.Window | Qt.WindowType.FramelessWindowHint)
        self._press = None
        self._framed = False

    def nativeEvent(self, event_type, message):
        if sys.platform == "win32":
            msg = wintypes.MSG.from_address(int(message))
            if msg.message == 0x0083 and msg.wParam:    # WM_NCCALCSIZE: no frame, the client area is the window
                return True, 0
            if msg.message == 0x0084:                   # WM_NCHITTEST: all client; the header drag is ours
                return True, 1
        return super().nativeEvent(event_type, message)

    def showEvent(self, event):
        super().showEvent(event)
        if sys.platform != "win32" or self._framed or QApplication.platformName() != "windows":
            return
        self._framed = True
        hwnd = ctypes.c_void_p(int(self.winId()))
        user, dwm = ctypes.windll.user32, ctypes.windll.dwmapi
        # WS_CAPTION brings the DWM shadow and rounding, WS_SYSMENU | WS_MINIMIZEBOX Alt+Space and taskbar
        # minimize. WM_NCCALCSIZE above keeps the caption itself out of sight.
        user.SetWindowLongW(hwnd, -16, user.GetWindowLongW(hwnd, -16) | 0x00C00000 | 0x00080000 | 0x00020000)
        margins = (ctypes.c_int * 4)(1, 1, 1, 1)        # a frame of 1 px reaching into the client keeps the shadow
        dwm.DwmExtendFrameIntoClientArea(hwnd, margins)
        if sys.getwindowsversion().build >= 22000:
            # DWMWA_WINDOW_CORNER_PREFERENCE = round; DWMWA_BORDER_COLOR = #3c424d instead of the dark default
            for attribute, value in ((33, 2), (34, 0x004D423C)):
                setting = ctypes.c_int(value)
                dwm.DwmSetWindowAttribute(hwnd, attribute, ctypes.byref(setting), ctypes.sizeof(setting))
        # SWP_NOSIZE | SWP_NOMOVE | SWP_NOZORDER | SWP_NOACTIVATE | SWP_FRAMECHANGED: apply the new frame now
        user.SetWindowPos(hwnd, None, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0004 | 0x0010 | 0x0020)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and event.position().y() < HEADER:
            self._press = event.position().toPoint()
            event.accept()
        else:
            super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self._press is not None and event.buttons() & Qt.MouseButton.LeftButton:
            if (event.position().toPoint() - self._press).manhattanLength() >= QApplication.startDragDistance():
                self._press = None
                self.windowHandle().startSystemMove()
        else:
            super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        self._press = None
        super().mouseReleaseEvent(event)


class Monitor(Window):
    compare_requested = Signal(object)

    def __init__(self, offline: bool = False, uninstall: bool = False):
        super().__init__()
        self.compare_requested.connect(self.compare_certificates)
        self.offline, self.for_uninstall = offline, uninstall
        self.relays: set[Relay] = set()
        self.fronts: list[FrontRow] = []
        self.refreshing = False
        self.setObjectName("root")
        self.setWindowTitle(control.APP_NAME)
        self.setWindowIcon(icon.window_icon())
        self.setStyleSheet(STYLE)
        self.setFixedSize(880, 520)

        root = QVBoxLayout(self)
        root.setContentsMargins(22, 13, 22, 20)
        root.setSpacing(12)
        top = QHBoxLayout()
        top.setSpacing(10)
        logo = QLabel()
        ratio = self.devicePixelRatioF()
        mark = QPixmap.fromImage(icon.render(round(30 * ratio)))
        mark.setDevicePixelRatio(ratio)
        logo.setPixmap(mark)
        top.addWidget(logo)
        top.addWidget(label(control.APP_NAME, 21, INK, 700))
        version = label(agent.VERSION, 13, FAINT, 600)
        version.setContentsMargins(0, 5, 0, 0)
        top.addWidget(version)
        top.addStretch()
        self.pill = Pill()
        top.addWidget(self.pill)
        rule = QFrame()
        rule.setObjectName("rule")
        rule.setFixedSize(1, 22)
        top.addSpacing(4)
        top.addWidget(rule)
        top.addWidget(WindowButton(self, "min"))
        top.addWidget(WindowButton(self, "close"))
        header = QWidget()                              # presses here fall through to Window: drag to move
        header.setFixedHeight(HEADER - root.contentsMargins().top())
        header.setLayout(top)
        root.addWidget(header)

        self.stack = QStackedWidget()
        self.stack.addWidget(self.build_setup())
        self.stack.addWidget(self.build_status())
        root.addWidget(self.stack, 1)

        self.timer = QTimer(self)
        self.timer.setInterval(4000)
        self.timer.timeout.connect(self.refresh)
        if not offline:
            QTimer.singleShot(0, self.start)

    # ----- background work

    def run(self, job, then) -> None:
        relay = Relay(self)
        self.relays.add(relay)

        def deliver(result):
            self.relays.discard(relay)
            relay.deleteLater()
            then(result)

        relay.done.connect(deliver)

        def work():
            try:
                result = job()
            except Exception as err:                # shown in the window instead of a crash
                result = err
            relay.done.emit(result)

        threading.Thread(target=work, daemon=True).start()

    def start(self) -> None:
        if self.for_uninstall:
            self.uninstall()
        elif control.paired_front():
            self.show_status_page(first=True)
        else:
            self.show_setup_page()

    # ----- pairing page

    def build_setup(self) -> QWidget:
        page = QWidget()
        col = QVBoxLayout(page)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(14)
        intro = QHBoxLayout()
        texts = QVBoxLayout()
        texts.setSpacing(3)
        texts.addWidget(label("Toss Front와 연결", 22, INK, 700))
        texts.addWidget(label("Front의 연결 코드를 열고 두 기기에서 인증서를 확인하세요.", 14, SUB))
        intro.addLayout(texts, 1)
        self.back_button = button("돌아가기", lambda: self.show_status_page())
        intro.addWidget(self.back_button, 0, Qt.AlignmentFlag.AlignBottom)
        col.addLayout(intro)

        row = QHBoxLayout()
        row.setSpacing(14)
        left, area = sheet(10)
        head = QHBoxLayout()
        head.addWidget(step("1", "Front 선택"), 1)
        self.search_button = button("다시 찾기", self.search, "minor")
        head.addWidget(self.search_button)
        area.addLayout(head)
        self.front_group = QButtonGroup(self)
        self.front_group.setExclusive(True)
        self.front_group.buttonToggled.connect(lambda *_: self.update_connect())
        self.front_list = QScrollArea()
        self.front_list.setWidgetResizable(True)
        self.front_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        rows = QWidget()
        rows.setObjectName("fronts")
        self.front_box = QVBoxLayout(rows)
        self.front_box.setContentsMargins(0, 0, 0, 0)
        self.front_box.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.front_box.setSpacing(4)
        self.front_note = label("", 14, SUB, wrap=True)
        self.front_box.addWidget(self.front_note)
        self.front_list.setWidget(rows)
        area.addWidget(self.front_list, 1)
        manual = QHBoxLayout()
        manual.setSpacing(8)
        self.manual = QLineEdit()
        self.manual.setPlaceholderText("IP 주소로 찾기 (예: 192.168.1.10)")
        self.manual.setAccessibleName("Front IP 주소")
        self.manual.returnPressed.connect(self.find_address)
        manual.addWidget(self.manual, 1)
        manual.addWidget(button("찾기", self.find_address))
        area.addLayout(manual)

        right, area = sheet(10)
        area.addWidget(step("2", "연결 코드"))
        area.addWidget(label("6자리를 입력한 뒤 두 화면의 인증번호를 대조하세요.", 14, SUB, wrap=True))
        area.addSpacing(6)
        self.code = CodeInput()
        self.code.changed.connect(lambda *_: self.update_connect())
        self.code.submitted.connect(self.pair)
        area.addWidget(self.code, 0, Qt.AlignmentFlag.AlignHCenter)
        self.code_error = label("", 13, RED, 600, wrap=True)
        self.code_error.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        area.addWidget(self.code_error)
        self.use_statusline = Check("Claude Code 상태줄 설정 (Claude 한도 표시에 필요)")
        self.use_autostart = Check("Windows 로그인 시 자동 실행")
        self.use_autostart.setChecked(True)
        area.addWidget(self.use_statusline)
        area.addWidget(self.use_autostart)
        area.addStretch()
        self.pair_button = button("연결", self.pair, "primary")
        self.pair_button.setMinimumHeight(46)
        area.addWidget(self.pair_button)

        row.addWidget(left, 1)
        row.addWidget(right, 1)
        col.addLayout(row, 1)
        return page

    def show_setup_page(self) -> None:
        self.timer.stop()
        self.stack.setCurrentIndex(0)
        paired = not self.offline and bool(control.paired_front())
        self.back_button.setVisible(paired)
        self.pill.set("idle", "다시 연결" if paired else "연결 전")
        state = "none" if self.offline else control.current_statusline()
        self.use_statusline.setEnabled(state != "unknown")
        self.use_statusline.setChecked(state in ("none", "ours"))
        self.use_statusline.setToolTip({"other": "다른 상태줄이 설정돼 있습니다. 선택하면 바꾸고 원래 설정은 백업합니다.",
                                        "unknown": "Claude Code 설정 파일을 읽지 못했습니다."}.get(state, ""))
        self.use_autostart.setChecked(not paired or control.startup_registered())
        self.code.set_value("")
        self.code_error.setText("")
        self.code.setFocus()
        if not self.offline:
            self.search()

    def show_fronts(self, fronts: list[dict], *, manual: bool = False) -> None:
        for row in self.fronts:
            self.front_group.removeButton(row)
            self.front_box.removeWidget(row)
            row.hide()
            row.deleteLater()
        self.fronts = []
        # Keep the selected device visible even when the list needs scrolling.
        if not manual:
            fronts = sorted(fronts, key=lambda front: not front.get("pairing"))
        for front in fronts:
            row = FrontRow(front)
            self.front_group.addButton(row)
            self.front_box.insertWidget(len(self.fronts), row)
            self.fronts.append(row)
        self.front_list.verticalScrollBar().setValue(0)
        if self.fronts:
            self.fronts[0].setChecked(True)
            self.front_note.setText("")
        else:
            self.front_note.setText("Front를 찾지 못했습니다. 두 기기의 Wi-Fi를 확인하고 Front에서 ‘Agentic AI 실시간 사용량’을 "
                                    "여세요. 다시 찾거나 Front의 IP 주소를 입력하세요.")
        self.update_connect()

    def search(self) -> None:
        self.search_button.setEnabled(False)
        self.search_button.setText("찾는 중…")
        if not self.fronts:
            self.front_note.setText("같은 Wi-Fi에서 Front를 찾는 중입니다…")

        def done(result):
            self.search_button.setEnabled(True)
            self.search_button.setText("다시 찾기")
            self.show_fronts([] if isinstance(result, Exception) else result)

        self.run(pairing.discover, done)

    def find_address(self) -> None:
        address = self.manual.text().strip()
        if not address:
            return

        def done(result):
            if isinstance(result, dict):
                known = [r.front for r in self.fronts if r.front["host"] != result["host"]]
                self.show_fronts([result] + known, manual=True)
                self.manual.clear()
            else:
                self.front_note.setText(f"{address}에서 Front가 응답하지 않습니다.")

        self.run(lambda: pairing.hello(address, timeout=2.0), done)

    def selected_front(self) -> dict | None:
        row = self.front_group.checkedButton()
        return row.front if row else None

    def update_connect(self) -> None:
        self.pair_button.setEnabled(self.selected_front() is not None and len(self.code.value) == 6)

    def compare_certificates(self, question) -> None:
        check, finished, result = question
        parts = check.split()
        formatted = " ".join(parts[:4]) + "\n" + " ".join(parts[4:])
        ask = Dialog(self, "두 기기의 인증번호를 확인하세요",
                     formatted + "\n\nFront와 두 줄이 모두 일치할 때만 양쪽에서 승인하세요. 90초 후 취소됩니다.",
                     [("취소", "minor", False), ("일치함", "primary", True)])
        timer = QTimer(ask)
        timer.setSingleShot(True)
        timer.timeout.connect(ask.reject)
        timer.start(90000)
        result.append(ask.exec() == QDialog.DialogCode.Accepted)
        finished.set()

    def verify_peer(self, check: str) -> bool:
        finished, result = threading.Event(), []
        self.compare_requested.emit((check, finished, result))
        return finished.wait(95) and result[0]

    def pair(self) -> None:
        front = self.selected_front()
        if not front or len(self.code.value) != 6 or not self.pair_button.isEnabled():
            return
        code, statusline, autostart = self.code.value, self.use_statusline.isChecked(), self.use_autostart.isChecked()
        # Keep the selected device and code fixed while this request is in flight.
        setup_page = self.stack.currentWidget()
        setup_page.setEnabled(False)
        self.pair_button.setText("연결 중…")
        self.code_error.setText("")

        def job():
            key = pairing.pair(front["host"], code, confirm=self.verify_peer)
            control.finish_pairing(front, key, autostart)
            if statusline and control.current_statusline() != "ours":
                control.apply_statusline(True)
            return front

        def done(result):
            setup_page.setEnabled(True)
            self.pair_button.setText("연결")
            if isinstance(result, Exception):
                self.code_error.setText(str(result))
                self.code.set_error(True)
                self.code.setFocus()
                self.update_connect()
                return
            self.show_status_page(notice=f"{result.get('name') or 'Front'}와 연결했습니다. Front 화면에 곧 사용량이 표시됩니다.")

        self.run(job, done)

    # ----- status page

    def build_status(self) -> QWidget:
        page = QWidget()
        col = QVBoxLayout(page)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(14)

        front, area = sheet()
        row = QHBoxLayout()
        row.setSpacing(16)
        device = QLabel()
        device.setPixmap(symbol("front", 52, self.devicePixelRatioF()))
        row.addWidget(device)
        texts = QVBoxLayout()
        texts.setSpacing(2)
        self.front_name = label("", 22, INK, 700)
        self.front_detail = label("", 14, SUB)
        texts.addWidget(self.front_name)
        texts.addWidget(self.front_detail)
        row.addLayout(texts, 1)
        self.front_pill = Pill()
        row.addWidget(self.front_pill)
        row.addSpacing(6)
        row.addWidget(button("다시 연결", self.show_setup_page, "minor"))
        area.addLayout(row)
        self.notice = label("", 14, "#56e7aa", 600, wrap=True)
        self.notice.hide()
        area.addWidget(self.notice)
        col.addWidget(front)

        pair = QHBoxLayout()
        pair.setSpacing(14)
        agent_sheet, area = sheet(8)
        head = QHBoxLayout()
        head.addWidget(label("에이전트", 17, INK, 700), 1)
        self.agent_pill = Pill()
        head.addWidget(self.agent_pill)
        area.addLayout(head)
        self.agent_detail = label("", 14, SUB, wrap=True)
        area.addWidget(self.agent_detail)
        area.addStretch()
        self.autostart = Check("Windows 로그인 시 자동 실행")
        self.autostart.clicked.connect(self.set_autostart)
        area.addWidget(self.autostart)
        self.restart_button = button("에이전트 다시 시작", self.restart)
        area.addWidget(self.restart_button)

        line, area = sheet(8)
        head = QHBoxLayout()
        head.addWidget(label("Claude Code 상태줄", 17, INK, 700), 1)
        self.line_pill = Pill()
        head.addWidget(self.line_pill)
        area.addLayout(head)
        self.line_detail = label("", 14, SUB, wrap=True)
        area.addWidget(self.line_detail)
        area.addStretch()
        self.line_button = button("설정", self.toggle_statusline, "minor")
        area.addWidget(self.line_button)
        pair.addWidget(agent_sheet, 1)
        pair.addWidget(line, 1)
        col.addLayout(pair, 1)

        bottom = QHBoxLayout()
        bottom.setSpacing(8)
        bottom.addWidget(button("제거", self.uninstall, "danger"))
        bottom.addWidget(button("기록 폴더 열기", self.open_folder))
        bottom.addStretch()
        bottom.addWidget(label("창을 닫아도 에이전트는 백그라운드에서 계속 실행됩니다.", 13, FAINT))
        col.addLayout(bottom)
        return page

    def show_status_page(self, notice: str = "", first: bool = False) -> None:
        self.stack.setCurrentIndex(1)
        clear_focus()
        cfg = control.paired_front()
        self.front_name.setText(cfg.get("frontName") or "Front")
        self.front_detail.setText(control.front_host(cfg))
        self.front_pill.set("busy", "확인 중")
        self.pill.set("busy", "확인 중")
        self.notice.setText(notice)
        self.notice.setVisible(bool(notice))
        if notice:
            QTimer.singleShot(10000, self.notice.hide)
        if first and not control.agent_running():
            self.run(control.restart_agent, lambda _: self.refresh())    # opened the window: make sure it runs
        else:
            self.refresh()
        self.timer.start()

    def refresh(self) -> None:
        if self.refreshing or self.stack.currentIndex() != 1:
            return
        self.refreshing = True

        def job():
            cfg = control.paired_front()
            host = control.front_host(cfg)
            return {"name": cfg.get("frontName") or "Front", "host": host,
                    "reply": pairing.hello(host, timeout=2, credentials=cfg["credentials"]) if host else None,
                    "running": control.agent_running(), "link": control.link_state(),
                    "line": control.current_statusline(), "autostart": control.startup_registered()}

        def done(result):
            self.refreshing = False
            if not isinstance(result, Exception):
                self.apply_status(result)

        self.run(job, done)

    def apply_status(self, s: dict) -> None:
        self.front_name.setText(s["name"])
        reached, since = s["link"]
        if s["reply"]:
            self.front_pill.set("ok", "응답함")
            self.front_detail.setText(f"{s['host']} · TLS 1.3 상호 인증 · Front {s['reply'].get('version', '')}".rstrip())
        else:
            self.front_pill.set("bad", "응답 없음")
            self.front_detail.setText(f"{s['host']} · Front 앱이 켜져 있고 같은 Wi-Fi에 있는지 확인하세요.")
        if not s["running"]:
            self.agent_pill.set("bad", "꺼져 있음")
            self.agent_detail.setText("에이전트가 실행되고 있지 않습니다. 다시 시작하세요.")
        else:
            self.agent_pill.set("ok", "실행 중")
            self.agent_detail.setText(
                f"{since}부터 Front로 정상 전송하고 있습니다." if reached else
                f"{since}부터 전송하지 못하고 있습니다. Front IP가 바뀌었다면 1분 뒤 자동으로 다시 찾습니다." if reached is False else
                "Claude Code와 Codex 사용 기록을 읽어 Front로 보냅니다.")
        self.autostart.setChecked(s["autostart"])
        line = s["line"]
        self.line_pill.set(*{"ours": ("ok", "설정됨"), "none": ("idle", "설정 안 됨"),
                             "other": ("warn", "다른 프로그램")}.get(line, ("warn", "확인 불가")))
        self.line_detail.setText({
            "ours": "Claude Code가 응답할 때마다 Claude 요금제 한도를 넘겨받습니다.",
            "none": "설정하면 Front의 Claude 카드에 5시간·주간 한도가 표시됩니다.",
            "other": "다른 상태줄이 설정돼 있습니다. 바꾸면 원래 설정은 백업됩니다.",
        }.get(line, "Claude Code 설정 파일(settings.json)을 읽지 못했습니다."))
        self.line_button.setText("해제" if line == "ours" else "설정")
        self.line_button.setObjectName("" if line == "ours" else "minor")
        self.line_button.style().unpolish(self.line_button)   # the style sheet keys on the object name
        self.line_button.style().polish(self.line_button)
        self.line_button.setEnabled(line != "unknown")
        if not s["running"]:
            self.pill.set("bad", "에이전트 꺼짐")
        elif not s["reply"]:
            self.pill.set("warn", "Front 응답 없음")
        elif reached is False:
            self.pill.set("warn", "전송 실패")
        else:
            self.pill.set("ok", "실시간 전송 중")

    def restart(self) -> None:
        self.restart_button.setEnabled(False)

        def done(_):
            self.restart_button.setEnabled(True)
            self.refresh()

        self.run(control.restart_agent, done)

    def set_autostart(self, checked: bool) -> None:
        (control.register_startup if checked else control.unregister_startup)()
        self.refresh()

    def toggle_statusline(self) -> None:
        line = control.current_statusline()
        if line == "other":
            ask = Dialog(self, "Claude Code 상태줄을 바꿀까요?",
                         "지금 다른 프로그램이 상태줄을 쓰고 있습니다. Token Monitor로 바꾸고, 원래 설정은 "
                         "settings.json.tokenmonitor.bak에 백업합니다.", [("취소", None, False), ("바꾸기", "primary", True)])
            if ask.exec() != QDialog.DialogCode.Accepted:
                return
        try:
            control.apply_statusline(line != "ours")
        except (OSError, ValueError) as err:
            Dialog(self, "상태줄을 바꾸지 못했습니다", str(err), [("확인", "primary", True)]).exec()
        self.refresh()

    def open_folder(self) -> None:
        folder = agent.data_dir()
        folder.mkdir(parents=True, exist_ok=True)
        os.startfile(folder)

    def uninstall(self) -> None:
        ask = Dialog(self, "Token Monitor를 제거할까요?",
                     "에이전트와 자동 실행, Token Monitor가 설정한 Claude Code 상태줄, 연결 정보와 기록을 지웁니다. "
                     "Front의 앱은 Front에서 직접 삭제하세요.",
                     [("취소", None, False), ("제거", "destructive", True)], warning=True)
        if ask.exec() != QDialog.DialogCode.Accepted:
            if self.for_uninstall:
                self.close()
            return
        self.timer.stop()
        self.pill.set("busy", "제거 중")

        def done(result):
            if isinstance(result, Exception):
                Dialog(self, "제거하지 못했습니다", str(result), [("확인", "primary", True)]).exec()
                return
            Dialog(self, "제거했습니다", "이 창을 닫으면 프로그램 폴더도 지웁니다.", [("닫기", "primary", True)]).exec()
            control.schedule_folder_removal(keep_data=False)
            QApplication.quit()

        self.run(lambda: control.remove_installation(keep_data=False), done)


def clear_focus() -> None:
    """Hiding the focused code input hands focus to the next button, which would show the keyboard focus style."""
    focused = QApplication.focusWidget()
    if focused:
        focused.clearFocus()


def resource_dir() -> Path:
    return Path(getattr(sys, "_MEIPASS", "")) if control.FROZEN else Path(__file__).resolve().parents[2] / "assets"


def preview(folder: Path) -> int:
    """Both pages with sample data, for the README and for checking the layout without a Front."""
    window = Monitor(offline=True)
    window.show_setup_page()
    front = {"host": "192.168.1.10", "name": "Toss Front"}
    window.show_fronts([{**front, "pairing": True}])
    window.code.set_value("123456")
    window.show()
    QApplication.processEvents()
    folder.mkdir(parents=True, exist_ok=True)
    window.grab().save(str(folder / "desktop-setup.png"))
    window.stack.setCurrentIndex(1)
    clear_focus()
    window.apply_status({**front, "reply": {"version": agent.VERSION},
                         "running": True, "link": (True, "20:46"), "line": "ours", "autostart": True})
    window.notice.setText(f"{front['name']}와 연결했습니다. Front 화면에 곧 사용량이 표시됩니다.")
    window.notice.show()
    QApplication.processEvents()
    window.grab().save(str(folder / "desktop-status.png"))
    ask = Dialog(window, "Token Monitor를 제거할까요?", "에이전트와 자동 실행, Token Monitor가 설정한 Claude Code 상태줄, "
                 "연결 정보와 기록을 지웁니다. Front의 앱은 Front에서 직접 삭제하세요.",
                 [("취소", None, False), ("제거", "destructive", True)], warning=True)
    ask.show()
    QApplication.processEvents()
    shot = window.grab()                            # the dimmed window with the dialog painted where it sits
    p = QPainter(shot)
    p.drawPixmap(ask.geometry().topLeft() - window.geometry().topLeft(), ask.grab())
    p.end()
    shot.save(str(folder / "desktop-uninstall.png"))
    ask.close()
    for name in ("desktop-setup.png", "desktop-status.png", "desktop-uninstall.png"):
        print(folder / name)
    return 0


def main() -> int:
    if sys.platform == "win32":
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("JaeBinary.TokenMonitor")
    app = QApplication(sys.argv)
    fonts = resource_dir() / "fonts"
    for font in sorted(fonts.glob("Pretendard-*.ttf")):
        QFontDatabase.addApplicationFont(str(font))
    app.setFont(QFont("Pretendard", 11))
    app.setWindowIcon(icon.window_icon())
    if "--preview" in sys.argv:
        return preview(Path(sys.argv[sys.argv.index("--preview") + 1]))
    window = Monitor(uninstall="--uninstall" in sys.argv)
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
