"""Ghost Chat — окно-чат с Claude поверх всех окон, которого не видно на демонстрации экрана.

Связь с Claude — claude_link.ClaudeSession (движок Claude Code из десктоп-приложения, вход по подписке).
Запуск: ярлык «Ghost Chat» (без консоли) или start-debug.bat (с консолью, видно ошибки).
"""
from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import json
import logging
import os
import sys
import threading
import time
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
LOG_PATH = APP_DIR / "ghost-chat.log"
SETTINGS_PATH = APP_DIR / "settings.json"

try:
    if LOG_PATH.exists() and LOG_PATH.stat().st_size > 1_000_000:
        LOG_PATH.unlink()
except OSError:
    pass
logging.basicConfig(filename=str(LOG_PATH), encoding="utf-8", level=logging.INFO,
                    format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("ghost")


def _excepthook(etype, value, tb):
    log.critical("uncaught exception", exc_info=(etype, value, tb))
    if sys.stderr is not None:
        sys.__excepthook__(etype, value, tb)


sys.excepthook = _excepthook

from PySide6.QtCore import QEvent, QObject, QPoint, QRectF, Qt, QTimer, Signal  # noqa: E402
from PySide6.QtGui import (QColor, QFont, QGuiApplication, QKeySequence, QPainter,  # noqa: E402
                           QPainterPath, QPalette, QShortcut, QTextCharFormat, QTextCursor,
                           QTextFormat)
from PySide6.QtNetwork import QLocalServer, QLocalSocket  # noqa: E402
from PySide6.QtWidgets import (QApplication, QHBoxLayout, QLabel, QPlainTextEdit,  # noqa: E402
                               QPushButton, QSizeGrip, QSizePolicy, QSlider, QTextBrowser,
                               QToolButton, QVBoxLayout, QWidget)

from claude_link import (EFFORTS, MODELS, AuthChecker, ClaudeSession, find_claude,  # noqa: E402
                         load_prompt, open_login_console)

MODEL_LABEL = dict(MODELS)
EFFORT_LABEL = dict(EFFORTS)

DEFAULTS = {
    "x": None, "y": None, "w": 460, "h": 560,
    "opacity": 0.95,          # прозрачность всего окна (ползунок)
    "bg_alpha": 0.86,         # плотность тёмного фона панели
    "font_size": 10.5,
    "model": "sonnet",
    "effort": "low",
    "hotkey_toggle": "ctrl+alt+space",
    "hotkey_clickthrough": "ctrl+alt+x",
    "claude_exe": "",
}


def load_settings() -> dict:
    s = dict(DEFAULTS)
    try:
        s.update(json.loads(SETTINGS_PATH.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        pass
    if s["model"] not in MODEL_LABEL:
        s["model"] = DEFAULTS["model"]
    if s["effort"] not in EFFORT_LABEL:
        s["effort"] = DEFAULTS["effort"]
    return s


def save_settings(s: dict) -> None:
    try:
        SETTINGS_PATH.write_text(json.dumps(s, ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError:
        log.exception("save settings")


# ---------------------------------------------------------------- WinAPI

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

WDA_EXCLUDEFROMCAPTURE = 0x11
GWL_EXSTYLE = -20
WS_EX_TRANSPARENT = 0x00000020
WS_EX_LAYERED = 0x00080000
WM_HOTKEY = 0x0312
WM_QUIT = 0x0012
MOD_ALT, MOD_CONTROL, MOD_SHIFT, MOD_WIN, MOD_NOREPEAT = 0x1, 0x2, 0x4, 0x8, 0x4000

user32.SetWindowDisplayAffinity.argtypes = [wt.HWND, wt.DWORD]
user32.SetWindowDisplayAffinity.restype = wt.BOOL
user32.GetWindowDisplayAffinity.argtypes = [wt.HWND, ctypes.POINTER(wt.DWORD)]
user32.GetWindowDisplayAffinity.restype = wt.BOOL
_GetWindowLong = getattr(user32, "GetWindowLongPtrW", None) or user32.GetWindowLongW
_SetWindowLong = getattr(user32, "SetWindowLongPtrW", None) or user32.SetWindowLongW
_GetWindowLong.argtypes = [wt.HWND, ctypes.c_int]
_GetWindowLong.restype = ctypes.c_ssize_t
_SetWindowLong.argtypes = [wt.HWND, ctypes.c_int, ctypes.c_ssize_t]
_SetWindowLong.restype = ctypes.c_ssize_t
user32.SetForegroundWindow.argtypes = [wt.HWND]
user32.RegisterHotKey.argtypes = [wt.HWND, ctypes.c_int, wt.UINT, wt.UINT]
user32.RegisterHotKey.restype = wt.BOOL
user32.UnregisterHotKey.argtypes = [wt.HWND, ctypes.c_int]
user32.PeekMessageW.argtypes = [ctypes.POINTER(wt.MSG), wt.HWND, wt.UINT, wt.UINT, wt.UINT]
user32.GetMessageW.argtypes = [ctypes.POINTER(wt.MSG), wt.HWND, wt.UINT, wt.UINT]
user32.GetMessageW.restype = ctypes.c_int
user32.PostThreadMessageW.argtypes = [wt.DWORD, wt.UINT, wt.WPARAM, wt.LPARAM]
kernel32.GetCurrentThreadId.restype = wt.DWORD


def get_affinity(hwnd: int) -> int:
    v = wt.DWORD(0)
    user32.GetWindowDisplayAffinity(hwnd, ctypes.byref(v))
    return v.value


def exclude_from_capture(hwnd: int) -> bool:
    """Скрыть окно от захвата экрана (Zoom, Teams, Meet, Discord, OBS, скриншоты)."""
    if get_affinity(hwnd) != WDA_EXCLUDEFROMCAPTURE:
        user32.SetWindowDisplayAffinity(hwnd, WDA_EXCLUDEFROMCAPTURE)
    return get_affinity(hwnd) == WDA_EXCLUDEFROMCAPTURE


_VK = {"space": 0x20, "enter": 0x0D, "tab": 0x09, "esc": 0x1B, "escape": 0x1B, "`": 0xC0, "backquote": 0xC0,
       "up": 0x26, "down": 0x28, "left": 0x25, "right": 0x27, "insert": 0x2D, "delete": 0x2E, "home": 0x24,
       "end": 0x23, "pageup": 0x21, "pagedown": 0x22, "-": 0xBD, "=": 0xBB, "[": 0xDB, "]": 0xDD,
       ";": 0xBA, "'": 0xDE, ",": 0xBC, ".": 0xBE, "/": 0xBF, "\\": 0xDC}


def parse_hotkey(spec: str) -> tuple[int, int] | None:
    mods, vk = 0, None
    for part in spec.lower().replace(" ", "").split("+"):
        if part in ("ctrl", "control"):
            mods |= MOD_CONTROL
        elif part == "alt":
            mods |= MOD_ALT
        elif part == "shift":
            mods |= MOD_SHIFT
        elif part in ("win", "meta"):
            mods |= MOD_WIN
        elif len(part) == 1 and part.isascii() and part.isalnum():
            vk = ord(part.upper())
        elif part.startswith("f") and part[1:].isdigit() and 1 <= int(part[1:]) <= 24:
            vk = 0x6F + int(part[1:])
        elif part in _VK:
            vk = _VK[part]
    return (mods, vk) if vk else None


def pretty_hotkey(spec: str) -> str:
    return "+".join(p.capitalize() for p in spec.replace(" ", "").split("+"))


class HotkeyThread(threading.Thread):
    """Глобальные горячие клавиши (работают, когда окно не в фокусе)."""

    def __init__(self, bindings: dict[int, str], callback):
        super().__init__(daemon=True, name="hotkeys")
        self.bindings = bindings
        self.callback = callback
        self.failed: list[str] = []
        self.ready = threading.Event()
        self.tid = 0

    def run(self) -> None:
        self.tid = kernel32.GetCurrentThreadId()
        msg = wt.MSG()
        user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 0)  # создать очередь сообщений потока
        for hid, spec in self.bindings.items():
            parsed = parse_hotkey(spec)
            if not parsed or not user32.RegisterHotKey(None, hid, parsed[0] | MOD_NOREPEAT, parsed[1]):
                self.failed.append(spec)
        self.ready.set()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if msg.message == WM_HOTKEY:
                try:
                    self.callback(int(msg.wParam))
                except Exception:
                    log.exception("hotkey callback")
        for hid in self.bindings:
            user32.UnregisterHotKey(None, hid)

    def stop(self) -> None:
        if self.tid:
            user32.PostThreadMessageW(self.tid, WM_QUIT, 0, 0)


class CaptureGuard(QObject):
    """Скрывает от захвата каждое окно программы ещё до его первого показа (на случай всплывающих окон)."""

    def eventFilter(self, obj, ev):
        if ev.type() == QEvent.Type.Show and isinstance(obj, QWidget) and obj.isWindow():
            try:
                exclude_from_capture(int(obj.winId()))
            except Exception:
                log.exception("capture guard")
        return False


class Bridge(QObject):
    hotkey = Signal(int)


HK_TOGGLE, HK_CLICK = 1, 2


# ---------------------------------------------------------------- виджеты

class Header(QWidget):
    """Верхняя полоса: за неё окно перетаскивается."""

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            wh = self.window().windowHandle()
            if wh is not None and wh.startSystemMove():
                e.accept()
                return
        super().mousePressEvent(e)


class InputBox(QPlainTextEdit):
    submitted = Signal(str)
    recall = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu)
        self.verticalScrollBar().setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu)
        self.setTabChangesFocus(True)
        self.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth)
        self.document().contentsChanged.connect(self.fit)
        self.fit()

    def keyPressEvent(self, e):
        key, mods = e.key(), e.modifiers()
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and not (mods & Qt.KeyboardModifier.ShiftModifier):
            text = self.toPlainText().strip()
            if text:
                self.submitted.emit(text)
            return
        if key == Qt.Key.Key_Up and not self.toPlainText():
            self.recall.emit()
            return
        super().keyPressEvent(e)

    def fit(self) -> None:
        lines = int(self.document().documentLayout().documentSize().height()) or 1
        lines = max(1, min(6, lines))
        h = lines * self.fontMetrics().lineSpacing() + 2 * int(self.document().documentMargin()) + 12
        if self.height() != h:
            self.setFixedHeight(h)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.fit()


class Overlay(QWidget):
    def __init__(self, settings: dict):
        super().__init__(None, Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
                         | Qt.WindowType.Tool)
        self.s = settings
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setWindowTitle("Ghost Chat")
        self.setMinimumSize(320, 220)

        self.turns: list[list[str]] = []     # [вопрос, ответ]
        self.sent: list[str] = []
        self.capture_ok = False
        self.click_through = False
        self._t_send = 0.0
        self._t_first: float | None = None
        self._thinking = False
        self._model_id = ""
        self._login_polls = 0

        self._build_ui()
        self._apply_style()
        self._restore_geometry()
        self.setWindowOpacity(self.s["opacity"])

        self.render_timer = QTimer(self, singleShot=True, interval=40)
        self.render_timer.timeout.connect(self.render)
        self.tick = QTimer(self, interval=100)
        self.tick.timeout.connect(self._busy_status)
        self.save_timer = QTimer(self, singleShot=True, interval=600)
        self.save_timer.timeout.connect(lambda: save_settings(self.s))
        self.guard_timer = QTimer(self, interval=4000)
        self.guard_timer.timeout.connect(self._ensure_capture_exclusion)
        self.guard_timer.start()
        self.login_timer = QTimer(self, interval=3000)
        self.login_timer.timeout.connect(self._poll_login)

        self.session = ClaudeSession(load_prompt(), self.s["model"], self.s["effort"],
                                     self.s.get("claude_exe") or "", self)
        self.session.ready.connect(self._on_ready)
        self.session.delta.connect(self._on_delta)
        self.session.thinking.connect(self._on_thinking)
        self.session.finished.connect(self._on_finished)
        self.session.notice.connect(self._set_status)
        self.session.reset.connect(self._on_reset)
        self.session.need_login.connect(self._on_need_login)
        self.session.failed.connect(self._on_failed)
        self.auth = AuthChecker(self)
        self.auth.done.connect(self._on_auth)

        self.bridge = Bridge(self)
        self.bridge.hotkey.connect(self._on_hotkey)
        self.hotkeys = HotkeyThread({HK_TOGGLE: self.s["hotkey_toggle"],
                                     HK_CLICK: self.s["hotkey_clickthrough"]}, self.bridge.hotkey.emit)
        self.hotkeys.start()
        self.hotkeys.ready.wait(1.0)

        self._shortcuts()
        self._refresh_header()
        self.render()
        self._idle_status()
        if self.hotkeys.failed:
            self._set_status("⚠ занята горячая клавиша: " + ", ".join(pretty_hotkey(x) for x in self.hotkeys.failed))
        QTimer.singleShot(0, self._warm_up)

    # ----- интерфейс

    def _tool(self, text: str, slot) -> QToolButton:
        b = QToolButton()
        b.setText(text)
        b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        b.clicked.connect(slot)
        return b

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(12, 8, 12, 6)
        root.setSpacing(6)

        self.header = Header(self)
        h = QHBoxLayout(self.header)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(2)
        self.dot = QLabel("●")
        title = QLabel("Claude")
        title.setObjectName("title")
        self.model_btn = self._tool("", self._cycle_model)
        self.effort_btn = self._tool("", self._cycle_effort)
        self.opacity_slider = QSlider(Qt.Orientation.Horizontal)
        self.opacity_slider.setRange(25, 100)
        self.opacity_slider.setFixedWidth(70)
        self.opacity_slider.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.opacity_slider.setValue(int(round(self.s["opacity"] * 100)))
        self.opacity_slider.valueChanged.connect(self._set_opacity)
        for wdg in (self.dot, title, self.model_btn, self.effort_btn):
            h.addWidget(wdg)
        h.addStretch(1)
        h.addWidget(QLabel("◐"))
        h.addWidget(self.opacity_slider)
        for text, slot in (("⟲", self.new_chat), ("⧉", self.copy_answer), ("—", self.hide), ("✕", self.quit_app)):
            h.addWidget(self._tool(text, slot))
        root.addWidget(self.header)

        self.view = QTextBrowser()
        self.view.setOpenExternalLinks(True)
        self.view.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self.view.setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu)
        self.view.verticalScrollBar().setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu)
        self.view.horizontalScrollBar().setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu)
        self.view.document().setDocumentMargin(2)
        pal = self.view.palette()
        pal.setColor(QPalette.ColorRole.Link, QColor("#e8a87c"))
        self.view.setPalette(pal)
        root.addWidget(self.view, 1)

        self.input = InputBox()
        self.input.setPlaceholderText("Спроси Claude…   Enter — отправить, Shift+Enter — новая строка")
        self.input.submitted.connect(self._submit)
        self.input.recall.connect(self._recall)
        root.addWidget(self.input)

        foot = QHBoxLayout()
        foot.setContentsMargins(0, 0, 0, 0)
        foot.setSpacing(6)
        self.status = QLabel()
        self.status.setObjectName("status")
        self.status.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.login_btn = QPushButton("Войти")
        self.login_btn.setObjectName("login")
        self.login_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.login_btn.clicked.connect(self._login)
        self.login_btn.hide()
        foot.addWidget(self.status, 1)
        foot.addWidget(self.login_btn)
        foot.addWidget(QSizeGrip(self), 0, Qt.AlignmentFlag.AlignBottom | Qt.AlignmentFlag.AlignRight)
        root.addLayout(foot)
        self._apply_font()

    def _apply_style(self) -> None:
        self.setStyleSheet("""
            QWidget { color: #e8e8ea; }
            QTextBrowser { background: transparent; border: none;
                           selection-background-color: rgba(217,119,87,120); }
            QPlainTextEdit { background: rgba(255,255,255,16); border: 1px solid rgba(255,255,255,34);
                             border-radius: 8px; padding: 2px 4px;
                             selection-background-color: rgba(217,119,87,120); }
            QPlainTextEdit:focus { border: 1px solid rgba(217,119,87,170); }
            QToolButton { background: transparent; border: none; border-radius: 6px;
                          padding: 1px 6px; color: #b9b9c0; }
            QToolButton:hover { background: rgba(255,255,255,24); color: #ffffff; }
            QLabel#title { color: #e08a63; font-weight: 600; padding-right: 4px; }
            QLabel#status { color: #9a9aa3; }
            QPushButton#login { background: #d97757; color: white; border: none; border-radius: 6px;
                                padding: 2px 12px; }
            QSlider::groove:horizontal { height: 4px; background: rgba(255,255,255,45); border-radius: 2px; }
            QSlider::handle:horizontal { width: 12px; margin: -5px 0; border-radius: 6px; background: #d97757; }
            QScrollBar:vertical { background: transparent; width: 8px; margin: 2px 0; }
            QScrollBar::handle:vertical { background: rgba(255,255,255,50); border-radius: 3px; min-height: 30px; }
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
            QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: transparent; }
        """)

    def _apply_font(self) -> None:
        f = QFont("Segoe UI")
        f.setPointSizeF(float(self.s["font_size"]))
        self.view.setFont(f)
        self.input.setFont(f)
        self.input.fit()

    def _shortcuts(self) -> None:
        def sc(keys: str, slot):
            QShortcut(QKeySequence(keys), self, activated=slot)

        sc("Esc", self._escape)
        sc("Ctrl+N", self.new_chat)
        sc("Ctrl+Shift+C", self.copy_answer)
        sc("Ctrl+M", self._cycle_model)
        for k in ("Ctrl+=", "Ctrl++", "Ctrl+Shift+="):
            sc(k, lambda: self._zoom(+0.5))
        sc("Ctrl+-", lambda: self._zoom(-0.5))
        sc("Ctrl+]", lambda: self.opacity_slider.setValue(self.opacity_slider.value() + 5))
        sc("Ctrl+[", lambda: self.opacity_slider.setValue(self.opacity_slider.value() - 5))

    def _refresh_header(self) -> None:
        self.model_btn.setText(MODEL_LABEL[self.s["model"]] + " ›")
        self.effort_btn.setText(EFFORT_LABEL[self.s["effort"]] + " ›")
        self._update_dot()

    def _update_dot(self) -> None:
        color = "#5aa9ff" if self.click_through else ("#4cd07d" if self.capture_ok else "#ff5555")
        self.dot.setStyleSheet(f"color: {color}; padding-right: 2px;")

    def _help_md(self) -> str:
        t = pretty_hotkey(self.s["hotkey_toggle"])
        c = pretty_hotkey(self.s["hotkey_clickthrough"])
        return (
            "**Ghost Chat** — этого окна не видно на демонстрации экрана.\n\n"
            "- **Enter** — отправить, **Shift+Enter** — новая строка, **↑** — прошлый вопрос\n"
            "- **Esc** — остановить ответ; если ответа нет — скрыть окно\n"
            f"- **{t}** — показать / скрыть (из любой программы)\n"
            f"- **{c}** — клики сквозь окно (вкл/выкл)\n"
            "- **Ctrl+N** — новый чат, **Ctrl+Shift+C** — копировать ответ\n"
            "- **Ctrl+M** — сменить модель, **Ctrl+=** / **Ctrl+-** — шрифт, "
            "**Ctrl+]** / **Ctrl+[** — прозрачность\n\n"
            "Точка слева вверху: зелёная — окно скрыто от захвата, красная — видно, "
            "синяя — включены клики сквозь окно."
        )

    # ----- отрисовка

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        path = QPainterPath()
        path.addRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 12, 12)
        alpha = max(12, min(255, int(255 * float(self.s.get("bg_alpha", 0.86)))))
        p.fillPath(path, QColor(18, 18, 22, alpha))
        p.setPen(QColor(255, 255, 255, 30))
        p.drawPath(path)

    def render(self, to_bottom: bool = False) -> None:
        sb = self.view.verticalScrollBar()
        stick = to_bottom or sb.value() >= sb.maximum() - 8
        old = sb.value()
        if not self.turns:
            self.view.setMarkdown(self._help_md())
            return
        parts = []
        for q, a in self.turns[-40:]:
            block = ""
            if q:
                block = "\n".join(("> " + ln) if ln.strip() else ">" for ln in q.splitlines()) + "\n\n"
            block += a if a.strip() else "…"
            parts.append(block)
        self.view.setMarkdown("\n\n---\n\n".join(parts))
        self._tint_questions()
        if stick:
            sb.setValue(sb.maximum())
            QTimer.singleShot(0, lambda: sb.setValue(sb.maximum()))
        else:
            sb.setValue(old)

    def _tint_questions(self) -> None:
        """Вопросы (цитаты) — приглушённым цветом, чтобы отличались от ответов."""
        doc = self.view.document()
        fmt = QTextCharFormat()
        fmt.setForeground(QColor("#9fb3c8"))
        cur = QTextCursor(doc)
        block = doc.begin()
        while block.isValid():
            if block.blockFormat().intProperty(QTextFormat.Property.BlockQuoteLevel) > 0 and block.length() > 1:
                cur.setPosition(block.position())
                cur.setPosition(block.position() + block.length() - 1, QTextCursor.MoveMode.KeepAnchor)
                cur.mergeCharFormat(fmt)
            block = block.next()

    # ----- статус

    def _set_status(self, text: str) -> None:
        self.status.setText(text)

    def _idle_status(self) -> None:
        model = self._model_id or MODEL_LABEL[self.s["model"]]
        self._set_status(f"готов · {model} · {EFFORT_LABEL[self.s['effort']]}")

    def _busy_status(self) -> None:
        if not self.session.busy:
            return
        el = time.perf_counter() - self._t_send
        if self._t_first is None:
            self._set_status(("думает… " if self._thinking else "ждёт ответа… ") + f"{el:.1f} с")
        else:
            self._set_status(f"пишет… {el:.1f} с · первое слово через {self._t_first:.1f} с")

    # ----- чат

    def _warm_up(self) -> None:
        self.session.start()
        self.auth.check(find_claude(self.s.get("claude_exe") or ""))

    def _submit(self, text: str) -> None:
        if self.session.busy:
            self._set_status("ещё отвечает… (Esc — остановить)")
            return
        self.input.clear()
        self.sent.append(text)
        self.turns.append([text, ""])
        self._t_send = time.perf_counter()
        self._t_first = None
        self._thinking = False
        if not self.session.send(text):
            self.turns[-1][1] = "⚠ не удалось отправить: движок не запустился"
            self.render(to_bottom=True)
            return
        self.tick.start()
        self._busy_status()
        self.render(to_bottom=True)

    def _recall(self) -> None:
        if self.sent:
            self.input.setPlainText(self.sent[-1])
            self.input.moveCursor(QTextCursor.MoveOperation.End)

    def _escape(self) -> None:
        if self.session.busy:
            self.session.interrupt()
            self._set_status("останавливаю…")
        else:
            self.hide()

    def new_chat(self) -> None:
        self.tick.stop()
        self.turns.clear()
        self.session.restart()
        self.render()
        self._set_status("новый чат")
        self.input.setFocus()

    def copy_answer(self) -> None:
        for q, a in reversed(self.turns):
            if q and a.strip():
                QGuiApplication.clipboard().setText(a.strip())
                self._set_status("ответ скопирован")
                return
        self._set_status("нечего копировать")

    def _cycle_model(self) -> None:
        keys = [k for k, _ in MODELS]
        model = keys[(keys.index(self.s["model"]) + 1) % len(keys)]
        self.s["model"] = model
        self._model_id = ""
        self._save()
        self._refresh_header()
        self.session.set_model(model)
        self._set_status(f"модель: {MODEL_LABEL[model]}")

    def _cycle_effort(self) -> None:
        keys = [k for k, _ in EFFORTS]
        effort = keys[(keys.index(self.s["effort"]) + 1) % len(keys)]
        self.s["effort"] = effort
        self._save()
        self._refresh_header()
        self.session.set_effort(effort)

    def _zoom(self, step: float) -> None:
        self.s["font_size"] = max(8.0, min(22.0, float(self.s["font_size"]) + step))
        self._apply_font()
        self._save()

    def _set_opacity(self, value: int) -> None:
        self.s["opacity"] = value / 100
        self.setWindowOpacity(value / 100)
        self._save()

    # ----- сигналы сессии

    def _on_ready(self, model_id: str) -> None:
        self._model_id = model_id

    def _on_delta(self, text: str) -> None:
        if not self.turns:
            return
        if self._t_first is None:
            self._t_first = time.perf_counter() - self._t_send
        self.turns[-1][1] += text
        if not self.render_timer.isActive():
            self.render_timer.start()

    def _on_thinking(self) -> None:
        self._thinking = True

    def _on_finished(self, info: dict) -> None:
        self.tick.stop()
        need_login = self.login_btn.isVisible()
        if self.turns:
            if info.get("error") and not self.turns[-1][1].strip():
                self.turns[-1][1] = f"⚠ {info['error']}"
            if info.get("stopped"):
                self.turns[-1][1] += "\n\n*(остановлено)*"
            if not info.get("ok") and need_login:
                self.turns[-1][1] += "\n\n**Нужно один раз войти в аккаунт Claude: нажми «Войти» внизу окна.**"
        total = info.get("total") or 0.0
        ttft = info.get("ttft")
        if info.get("stopped"):
            self._set_status(f"■ остановлено · {total:.1f} с")
        elif info.get("ok"):
            first = f"первое слово через {ttft:.1f} с · " if ttft is not None else ""
            self._set_status(f"✓ {first}всего {total:.1f} с")
        elif need_login:
            self._set_status("нужно войти в аккаунт Claude → «Войти»")
        else:
            self._set_status("⚠ ошибка — текст ошибки в окне ответа")
        self.render()

    def _on_reset(self, reason: str) -> None:
        self.tick.stop()
        if self.turns:
            self.turns.append(["", f"*— {reason} —*"])
        self.render(to_bottom=True)
        self._set_status(reason)

    def _on_failed(self, msg: str) -> None:
        log.warning("session: %s", msg)
        self.turns.append(["", f"⚠ {msg}"])
        self.render(to_bottom=True)
        self._set_status("⚠ " + msg)

    def _on_need_login(self) -> None:
        self.login_btn.show()
        self._set_status("нужно один раз войти в аккаунт Claude → «Войти»")

    def _on_auth(self, st) -> None:
        if not isinstance(st, dict):
            return
        if st.get("loggedIn"):
            self.login_btn.hide()
            if self._login_polls:
                self._login_polls = 0
                self.login_timer.stop()
                self.session.restart()
                self._set_status("вход выполнен ✓")
        elif not self._login_polls:
            self._on_need_login()

    def _login(self) -> None:
        open_login_console()
        self._login_polls = 1
        self.login_timer.start()
        self._set_status("открыл вход — войди в браузере, окно само поймёт, когда готово")

    def _poll_login(self) -> None:
        self._login_polls += 1
        if self._login_polls > 60:  # ~3 минуты
            self.login_timer.stop()
            self._login_polls = 0
            return
        self.auth.check(find_claude(self.s.get("claude_exe") or ""))

    # ----- окно, невидимость, горячие клавиши

    def _ensure_capture_exclusion(self) -> None:
        try:
            self.capture_ok = exclude_from_capture(int(self.winId()))
        except Exception:
            log.exception("capture exclusion")
            self.capture_ok = False
        self._update_dot()

    def showEvent(self, e):
        super().showEvent(e)
        self._ensure_capture_exclusion()
        if not self.capture_ok:
            self._set_status("⚠ окно ВИДНО в захвате экрана (Windows не дала скрыть)")

    def _on_hotkey(self, hid: int) -> None:
        if hid == HK_TOGGLE:
            if self.isVisible() and self.isActiveWindow():
                self.hide()
            else:
                self.show_and_focus()
        elif hid == HK_CLICK:
            self.set_click_through(not self.click_through)

    def show_and_focus(self) -> None:
        self.show()
        self.raise_()
        self.activateWindow()
        try:
            user32.SetForegroundWindow(int(self.winId()))
        except Exception:
            pass
        self.input.setFocus()

    def set_click_through(self, on: bool) -> None:
        hwnd = int(self.winId())
        ex = _GetWindowLong(hwnd, GWL_EXSTYLE)
        ex = (ex | WS_EX_TRANSPARENT | WS_EX_LAYERED) if on else (ex & ~WS_EX_TRANSPARENT)
        _SetWindowLong(hwnd, GWL_EXSTYLE, ex)
        self.click_through = on
        self._update_dot()
        key = pretty_hotkey(self.s["hotkey_clickthrough"])
        self._set_status(f"клики сквозь окно: ВКЛ ({key} — выключить)" if on else "клики сквозь окно: выкл")

    def _restore_geometry(self) -> None:
        w, h = int(self.s.get("w") or 460), int(self.s.get("h") or 560)
        x, y = self.s.get("x"), self.s.get("y")
        screen = None
        if x is not None and y is not None:
            screen = QGuiApplication.screenAt(QPoint(int(x) + 40, int(y) + 12))
        if screen is None:
            avail = QGuiApplication.primaryScreen().availableGeometry()
            x, y = avail.right() - w - 24, avail.top() + 24
        self.setGeometry(int(x), int(y), w, h)

    def _store_geometry(self) -> None:
        g = self.geometry()
        self.s.update(x=g.x(), y=g.y(), w=g.width(), h=g.height())

    def _save(self) -> None:
        self.save_timer.start()

    def moveEvent(self, e):
        super().moveEvent(e)
        self._store_geometry()
        self._save()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._store_geometry()
        self._save()

    def closeEvent(self, e):
        e.accept()
        self.quit_app()

    def quit_app(self) -> None:
        self._store_geometry()
        save_settings(self.s)
        self.session.shutdown()
        self.hotkeys.stop()
        QApplication.quit()


# ---------------------------------------------------------------- запуск

SERVER_NAME = "ghost-chat-" + (os.environ.get("USERNAME") or "user")


def notify_running_instance() -> bool:
    """Если программа уже запущена — показать её окно и выйти."""
    sock = QLocalSocket()
    sock.connectToServer(SERVER_NAME)
    if not sock.waitForConnected(300):
        return False
    sock.write(b"show")
    sock.flush()
    sock.waitForBytesWritten(300)
    sock.disconnectFromServer()
    return True


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName("Ghost Chat")
    app.setQuitOnLastWindowClosed(False)
    app.setFont(QFont("Segoe UI", 10))
    if notify_running_instance():
        return 0
    guard = CaptureGuard(app)
    app.installEventFilter(guard)

    win = Overlay(load_settings())

    server = QLocalServer(app)
    QLocalServer.removeServer(SERVER_NAME)

    def on_ipc():
        while server.hasPendingConnections():
            conn = server.nextPendingConnection()
            conn.disconnected.connect(conn.deleteLater)
        win.show_and_focus()

    if server.listen(SERVER_NAME):
        server.newConnection.connect(on_ipc)

    win.show_and_focus()
    log.info("started; capture exclusion=%s", win.capture_ok)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
