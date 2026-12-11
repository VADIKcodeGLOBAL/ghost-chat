"""Связь с Claude: движок Claude Code из десктоп-приложения Claude, вход по подписке (без API).

Держим один постоянно запущенный claude.exe в скриптовом режиме:
вопросы пишем в stdin строками JSON, ответ читаем из stdout потоком.

Из командной строки:
    python claude_link.py where    - какой claude.exe найден
    python claude_link.py status   - выполнен ли вход
    python claude_link.py login    - войти в аккаунт Claude (один раз)
"""
from __future__ import annotations

import collections
import glob
import json
import logging
import os
import queue
import re
import shutil
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path

from PySide6.QtCore import QObject, QTimer, Signal

log = logging.getLogger("ghost.link")

APP_DIR = Path(__file__).resolve().parent
PROMPT_PATH = APP_DIR / "system_prompt.txt"

CREATE_NO_WINDOW = 0x08000000
CREATE_NEW_CONSOLE = 0x00000010

# (значение для --model, подпись в окне)
MODELS = [("haiku", "Haiku"), ("sonnet", "Sonnet"), ("opus", "Opus"), ("fable", "Fable")]
# (значение для --effort, подпись в окне)
EFFORTS = [("low", "быстро"), ("medium", "средне"), ("high", "глубоко")]

DEFAULT_PROMPT = (
    "Ты — Claude в маленьком окне-подсказке. Отвечай на языке вопроса, сначала итог, "
    "потом коротко объяснение. Без вступлений. Формулы — Unicode-символами, без LaTeX."
)

_LOGIN_HINTS = ("/login", "not logged in", "invalid api key", "authentication", "oauth", "unauthorized", "401")


def load_prompt() -> str:
    try:
        text = PROMPT_PATH.read_text(encoding="utf-8").strip()
        if text:
            return text
    except OSError:
        pass
    return DEFAULT_PROMPT


# ---------------------------------------------------------------- поиск движка

def _version_key(path: str):
    m = re.search(r"claude-code[\\/](\d+(?:\.\d+)*)[\\/]", path)
    ver = tuple(int(x) for x in m.group(1).split(".")) if m else ()
    try:
        mtime = os.path.getmtime(path)
    except OSError:
        mtime = 0.0
    return ver, mtime


def find_claude(override: str = "") -> str | None:
    """Путь к claude.exe: из настроек → движок десктоп-приложения (самая новая версия) → обычная установка."""
    for cand in (override, os.environ.get("GHOST_CLAUDE_EXE", "")):
        if cand and os.path.isfile(cand):
            return cand
    local = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    found = glob.glob(os.path.join(local, "Claude-Data", "claude_*", "claude-code", "*", "*", "claude.exe"))
    if found:
        return max(found, key=_version_key)
    which = shutil.which("claude")
    if which:
        return which
    p = Path.home() / ".local" / "bin" / "claude.exe"
    return str(p) if p.is_file() else None


def clean_env() -> dict:
    """Окружение для движка: без переменных чужой сессии Claude Code, чтобы он брал свой вход по подписке."""
    keep = {"CLAUDE_CODE_GIT_BASH_PATH"}
    env = {k: v for k, v in os.environ.items()
           if k.upper() in keep or not k.upper().startswith(("CLAUDE", "ANTHROPIC"))}
    env["CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC"] = "1"
    env["DISABLE_AUTOUPDATER"] = "1"
    if "CLAUDE_CODE_GIT_BASH_PATH" not in env:
        git = shutil.which("git", path=env.get("PATH"))
        if git:
            bash = Path(git).resolve().parent.parent / "bin" / "bash.exe"
            if bash.is_file():
                env["CLAUDE_CODE_GIT_BASH_PATH"] = str(bash)
    return env


def auth_status(exe: str | None = None, timeout: float = 60) -> dict | None:
    exe = exe or find_claude()
    if not exe:
        return None
    try:
        out = subprocess.run([exe, "auth", "status"], capture_output=True, env=clean_env(), timeout=timeout,
                             cwd=str(APP_DIR), creationflags=CREATE_NO_WINDOW)
    except (OSError, subprocess.TimeoutExpired) as e:
        log.warning("auth status failed: %s", e)
        return None
    text = out.stdout.decode("utf-8", "replace")
    i, j = text.find("{"), text.rfind("}")
    if i < 0 or j < i:
        return None
    try:
        return json.loads(text[i:j + 1])
    except ValueError:
        return None


def open_login_console() -> None:
    """Открыть консоль со входом в аккаунт (login.bat)."""
    subprocess.Popen(["cmd.exe", "/c", str(APP_DIR / "login.bat")], cwd=str(APP_DIR),
                     creationflags=CREATE_NEW_CONSOLE)


class AuthChecker(QObject):
    """Проверка входа в фоне, чтобы не тормозить окно."""
    done = Signal(object)  # dict | None

    def check(self, exe: str | None) -> None:
        threading.Thread(target=lambda: self.done.emit(auth_status(exe)), daemon=True).start()


# ---------------------------------------------------------------- сессия

class ClaudeSession(QObject):
    started = Signal()
    ready = Signal(str)        # полное имя модели из init
    delta = Signal(str)        # кусочек текста ответа
    thinking = Signal()        # модель думает (до текста)
    finished = Signal(dict)    # ok, error, stopped, text, ttft, total
    notice = Signal(str)       # короткое сообщение для строки статуса
    reset = Signal(str)        # контекст разговора сброшен (причина)
    need_login = Signal()
    failed = Signal(str)

    _line = Signal(int, str)
    _exited = Signal(int, int)

    send_initialize = True     # слать ли initialize, как это делает Agent SDK

    def __init__(self, system_prompt: str, model: str = "sonnet", effort: str = "low",
                 exe_override: str = "", parent: QObject | None = None):
        super().__init__(parent)
        self.system_prompt = system_prompt
        self.model = model
        self.effort = effort
        self.exe_override = exe_override
        self.exe: str | None = None
        self.proc: subprocess.Popen | None = None
        self.gen = 0
        self.busy = False
        self.trace = None          # отладка: функция(obj) для каждого события
        self._wq: queue.Queue | None = None
        self._stderr: collections.deque[str] = collections.deque(maxlen=50)
        self._pending: dict[str, str] = {}
        self._turn = 0
        self._t0 = 0.0
        self._ttft: float | None = None
        self._chunks: list[str] = []
        self._msg_streamed = False
        self._stopping = False
        self._stale = False
        self._model_after_turn: str | None = None
        self._line.connect(self._on_line)
        self._exited.connect(self._on_exit)

    # ----- процесс

    def alive(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def _args(self) -> list[str]:
        return [self.exe, "-p",
                "--input-format", "stream-json",
                "--output-format", "stream-json", "--verbose",
                "--include-partial-messages",
                "--model", self.model,
                "--effort", self.effort,
                "--system-prompt", self.system_prompt,
                "--tools", "",
                "--strict-mcp-config",
                "--safe-mode",
                "--disable-slash-commands",
                "--no-session-persistence"]

    def start(self) -> bool:
        if self.alive():
            return True
        self.exe = find_claude(self.exe_override)
        if not self.exe:
            self.failed.emit("не найден claude.exe — движок Claude Code из десктоп-приложения Claude")
            return False
        self.gen += 1
        gen = self.gen
        self._stderr.clear()
        self._pending.clear()
        try:
            proc = subprocess.Popen(self._args(), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                    stderr=subprocess.PIPE, cwd=str(APP_DIR), env=clean_env(),
                                    creationflags=CREATE_NO_WINDOW)
        except OSError as e:
            self.failed.emit(f"не удалось запустить движок: {e}")
            return False
        self.proc = proc
        self._wq = queue.Queue()
        err_thread = threading.Thread(target=self._read_stderr, args=(proc,), daemon=True)
        err_thread.start()
        threading.Thread(target=self._write_loop, args=(proc, self._wq), daemon=True).start()
        threading.Thread(target=self._read_stdout, args=(proc, gen, err_thread), daemon=True).start()
        log.info("engine started gen=%s pid=%s model=%s effort=%s exe=%s",
                 gen, proc.pid, self.model, self.effort, self.exe)
        if self.send_initialize:
            self._control("initialize", {"hooks": None})
        self.started.emit()
        return True

    def _kill(self) -> None:
        proc, self.proc = self.proc, None
        self.gen += 1  # всё, что ещё напечатает старый процесс, игнорируем
        if self._wq is not None:
            self._wq.put(None)
            self._wq = None
        self.busy = False
        self._stopping = False
        self._pending.clear()
        if proc is not None and proc.poll() is None:
            try:
                proc.kill()
            except OSError:
                pass

    def shutdown(self) -> None:
        self._kill()

    def restart(self, reason: str = "") -> None:
        self._kill()
        self.start()
        if reason:
            self.reset.emit(reason)

    # ----- ввод-вывод (потоки)

    def _write(self, obj: dict) -> None:
        if self._wq is not None:
            self._wq.put((json.dumps(obj, ensure_ascii=True) + "\n").encode("ascii"))

    @staticmethod
    def _write_loop(proc: subprocess.Popen, q: queue.Queue) -> None:
        while True:
            data = q.get()
            if data is None:
                return
            try:
                proc.stdin.write(data)
                proc.stdin.flush()
            except (OSError, ValueError):
                return

    def _read_stdout(self, proc: subprocess.Popen, gen: int, err_thread: threading.Thread) -> None:
        try:
            for raw in iter(proc.stdout.readline, b""):
                line = raw.decode("utf-8", "replace").strip()
                if line:
                    self._line.emit(gen, line)
        except (OSError, ValueError):
            pass
        rc = proc.wait()
        err_thread.join(timeout=1.0)
        self._exited.emit(gen, rc)

    def _read_stderr(self, proc: subprocess.Popen) -> None:
        try:
            for raw in iter(proc.stderr.readline, b""):
                line = raw.decode("utf-8", "replace").rstrip()
                if line:
                    self._stderr.append(line)
                    log.info("engine stderr: %s", line[:400])
        except (OSError, ValueError):
            pass

    # ----- команды

    def send(self, text: str) -> bool:
        if self.busy:
            return False
        if self._stale:          # после ошибки входа начинаем с чистого процесса
            self._stale = False
            self._kill()
        if not self.alive() and not self.start():
            return False
        self._turn += 1
        self.busy = True
        self._stopping = False
        self._t0 = time.perf_counter()
        self._ttft = None
        self._chunks = []
        self._msg_streamed = False
        self._write({"type": "user",
                     "message": {"role": "user", "content": [{"type": "text", "text": text}]},
                     "parent_tool_use_id": None, "session_id": "default"})
        return True

    def interrupt(self) -> None:
        if not self.busy or self._stopping:
            return
        self._stopping = True
        self._control("interrupt")
        turn = self._turn
        QTimer.singleShot(1500, lambda: self._force_stop(turn))

    def _force_stop(self, turn: int) -> None:
        if not (self.busy and self._turn == turn):
            return
        log.info("interrupt timed out, restarting engine")
        info = self._turn_info(ok=True, error=None, stopped=True)
        self._kill()
        self.finished.emit(info)
        self.restart("движок перезапущен — контекст разговора сброшен")

    def set_model(self, model: str) -> None:
        if model == self.model:
            return
        self.model = model
        if not self.alive():
            return               # применится при следующем запуске
        if self.busy:
            self._model_after_turn = model
            return
        self._apply_model(model)

    def _apply_model(self, model: str) -> None:
        rid = self._control("set_model", {"model": model})
        QTimer.singleShot(4000, lambda: self._control_timeout(rid))

    def set_effort(self, effort: str) -> None:
        if effort == self.effort:
            return
        self.effort = effort
        if self.alive():
            self.restart("новый чат: глубина ответа изменена")

    def _control(self, subtype: str, extra: dict | None = None) -> str:
        rid = "req_" + uuid.uuid4().hex[:16]
        req = {"subtype": subtype}
        if extra:
            req.update(extra)
        self._pending[rid] = subtype
        self._write({"type": "control_request", "request_id": rid, "request": req})
        return rid

    def _control_timeout(self, rid: str) -> None:
        if self._pending.pop(rid, None) == "set_model":
            log.info("set_model: no reply, restarting")
            self.restart("новый чат: модель сменена")

    # ----- разбор событий (в потоке окна)

    def _on_line(self, gen: int, line: str) -> None:
        if gen != self.gen:
            return
        try:
            obj = json.loads(line)
        except ValueError:
            log.info("engine non-json: %s", line[:300])
            return
        if self.trace:
            self.trace(obj)
        t = obj.get("type")
        if t == "stream_event":
            self._on_stream(obj.get("event") or {})
        elif t == "assistant":
            self._on_assistant(obj.get("message") or {})
        elif t == "result":
            self._on_result(obj)
        elif t == "system" and obj.get("subtype") == "init":
            self.ready.emit(str(obj.get("model") or self.model))
        elif t == "control_response":
            self._on_control_response(obj.get("response") or {})
        elif t == "control_request":   # движок что-то спрашивает у нас — инструментов нет, отказываем
            self._write({"type": "control_response",
                         "response": {"subtype": "error", "request_id": obj.get("request_id"),
                                      "error": "not supported"}})

    def _on_stream(self, ev: dict) -> None:
        et = ev.get("type")
        if et == "message_start":
            self._msg_streamed = False
        elif et == "content_block_start":
            if (ev.get("content_block") or {}).get("type") in ("thinking", "redacted_thinking"):
                self.thinking.emit()
        elif et == "content_block_delta":
            d = ev.get("delta") or {}
            if d.get("type") == "text_delta":
                self._msg_streamed = True
                self._emit_text(d.get("text") or "")
            elif d.get("type") == "thinking_delta":
                self.thinking.emit()

    def _emit_text(self, text: str) -> None:
        if not text or not self.busy:
            return
        if self._ttft is None:
            self._ttft = time.perf_counter() - self._t0
        self._chunks.append(text)
        self.delta.emit(text)

    def _on_assistant(self, msg: dict) -> None:
        if self._msg_streamed:        # текст уже пришёл по кусочкам
            return
        text = "".join(c.get("text", "") for c in (msg.get("content") or [])
                       if isinstance(c, dict) and c.get("type") == "text")
        self._emit_text(text)

    def _on_result(self, obj: dict) -> None:
        if not self.busy:
            return
        is_error = bool(obj.get("is_error")) or obj.get("subtype") not in (None, "success")
        result_text = obj.get("result") if isinstance(obj.get("result"), str) else ""
        if not self._chunks and result_text and not is_error:
            self._emit_text(result_text)
        stopped = self._stopping
        error = None
        if is_error and not stopped:
            error = (result_text or "".join(self._chunks) or str(obj.get("subtype") or "ошибка")).strip()
            if any(h in error.lower() for h in _LOGIN_HINTS):
                self._stale = True
                self.need_login.emit()
        info = self._turn_info(ok=(not is_error) or stopped, error=error, stopped=stopped)
        info["api_ms"] = obj.get("duration_api_ms")
        self.busy = False
        self._stopping = False
        self.finished.emit(info)
        if self._model_after_turn and self.alive():
            model, self._model_after_turn = self._model_after_turn, None
            self._apply_model(model)

    def _turn_info(self, ok: bool, error: str | None, stopped: bool) -> dict:
        return {"ok": ok, "error": error, "stopped": stopped, "text": "".join(self._chunks),
                "ttft": self._ttft, "total": time.perf_counter() - self._t0}

    def _on_control_response(self, resp: dict) -> None:
        kind = self._pending.pop(resp.get("request_id"), None)
        ok = resp.get("subtype") == "success"
        if kind == "set_model":
            if ok:
                self.notice.emit(f"модель: {self.model}")
            else:
                log.info("set_model refused: %s", resp.get("error"))
                self.restart("новый чат: модель сменена")
        elif kind and not ok:
            log.info("control %s refused: %s", kind, resp.get("error"))

    def _on_exit(self, gen: int, rc: int) -> None:
        if gen != self.gen:
            return
        self.proc = None
        if self._wq is not None:
            self._wq.put(None)
            self._wq = None
        self.gen += 1
        tail = "\n".join(list(self._stderr)[-8:]).strip()
        log.warning("engine exited rc=%s", rc)
        if any(h in tail.lower() for h in _LOGIN_HINTS):
            self.need_login.emit()
        msg = f"движок остановился (код {rc})" + (f": {tail[-400:]}" if tail else "")
        if self.busy:
            info = self._turn_info(ok=False, error=msg, stopped=False)
            self.busy = False
            self.finished.emit(info)
        else:
            self.failed.emit(msg)


# ---------------------------------------------------------------- командная строка

def _cli(argv: list[str]) -> int:
    cmd = argv[1] if len(argv) > 1 else "where"
    exe = find_claude()
    if cmd == "where":
        print(exe or "claude.exe не найден")
        return 0 if exe else 1
    if not exe:
        print("Не найден claude.exe. Установлено ли десктоп-приложение Claude?")
        return 1
    if cmd == "status":
        st = auth_status(exe)
        print(json.dumps(st, ensure_ascii=False, indent=2) if st else "движок не ответил")
        return 0
    if cmd == "login":
        print("Движок Claude Code:", exe)
        print("Сейчас откроется браузер. Войди тем же аккаунтом Claude, что и в десктоп-приложении.\n")
        subprocess.call([exe, "auth", "login", "--claudeai"], env=clean_env(), cwd=str(APP_DIR))
        st = auth_status(exe) or {}
        if st.get("loggedIn"):
            print("\nГотово: вход выполнен. Это окно можно закрыть.")
            return 0
        print("\nВход не выполнен. Запусти login.bat ещё раз.")
        return 1
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(_cli(sys.argv))
