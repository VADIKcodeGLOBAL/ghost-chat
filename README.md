<div align="center">

# 👻 Ghost Chat

**A tiny always-on-top Claude chat window that doesn't show up when you share your screen.**

![Windows](https://img.shields.io/badge/Windows-10%202004%2B%20%7C%2011-0078D6?logo=windows&logoColor=white)
![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)
![Qt](https://img.shields.io/badge/PySide6-Qt%206-41CD52?logo=qt&logoColor=white)
![No API key](https://img.shields.io/badge/API%20key-not%20needed-D97757)

[English](#english) · [Русский](#русский)

</div>

---

## English

Ghost Chat is a compact, semi-transparent window for asking Claude while you share your screen
on a call, in a presentation or on a stream. You see the window; your viewers don't.

**No API key needed.** The window talks to Claude through the Claude Code engine built into the Claude desktop app,
using your Claude subscription.

> The interface and the default system prompt are in Russian. Claude answers in the language of your question.

### ✨ Features

- 🫥 **Hidden from screen capture.** Zoom, Teams, Google Meet, Discord, OBS and screenshots show what's underneath the window.
- 📌 **Always on top.** No taskbar button, not in Alt+Tab.
- 🌫️ **Adjustable transparency** with a slider (25–100%) on a dark, semi-transparent panel.
- ⚡ **Streaming answers.** The status line shows the time to the first word and the total time.
- 🧠 **Haiku, Sonnet, Opus and Fable models**, plus three answer depths: fast, medium and deep.
- 🖱️ **Click-through mode.** The window stays on screen while your mouse works with the app underneath.
- ⌨️ **Global hotkeys** show or hide the window from any app.
- 🔒 **Chats aren't saved.** The engine runs with `--no-session-persistence`, and the window keeps the conversation in memory only.

### 📋 Requirements

| | |
|---|---|
| System | Windows 10 version 2004 or later, or Windows 11 |
| Claude | the [Claude desktop app](https://claude.ai/download) and a Claude subscription |
| Python | 3.10 or later |

### 🚀 Installation

```powershell
git clone <repository-url> ghost-chat
cd ghost-chat
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
```

**Sign in (once).** Run `login.bat` and sign in in the browser with the same Claude account you use in the desktop app.
If you skip this, the window shows a **«Войти»** (Sign in) button.

### ▶️ Running

```powershell
.venv\Scripts\pythonw.exe overlay.py
```

`pythonw` starts the window without a console. A desktop shortcut is the easiest way:

1. Right-click the desktop → **New → Shortcut**.
2. Target: `<folder>\.venv\Scripts\pythonw.exe overlay.py`.
3. In the shortcut's properties, set **Start in** to the project folder.

If the window doesn't appear, run `start-debug.bat`. It starts the app with a console window so you can see errors.
Starting the app a second time doesn't open another window: it brings up the one that's already running.

### ⌨️ Controls

| Keys | Action |
|---|---|
| <kbd>Ctrl</kbd>+<kbd>Alt</kbd>+<kbd>Space</kbd> | show / hide the window (from any app) |
| <kbd>Ctrl</kbd>+<kbd>Alt</kbd>+<kbd>X</kbd> | click-through on / off (from any app) |
| <kbd>Enter</kbd> | send the question |
| <kbd>Shift</kbd>+<kbd>Enter</kbd> | new line |
| <kbd>↑</kbd> in an empty input | insert the previous question |
| <kbd>Esc</kbd> | stop the answer; if there's no answer in progress, hide the window |
| <kbd>Ctrl</kbd>+<kbd>N</kbd> | new chat |
| <kbd>Ctrl</kbd>+<kbd>Shift</kbd>+<kbd>C</kbd> | copy the last answer |
| <kbd>Ctrl</kbd>+<kbd>M</kbd> | switch model |
| <kbd>Ctrl</kbd>+<kbd>=</kbd> / <kbd>Ctrl</kbd>+<kbd>-</kbd> | larger / smaller font |
| <kbd>Ctrl</kbd>+<kbd>]</kbd> / <kbd>Ctrl</kbd>+<kbd>[</kbd> | less / more transparency |

Drag the window by its top bar; resize it from the bottom-right corner.

**The dot in the top-left corner** shows the state:
🟢 hidden from capture · 🔴 visible in capture · 🔵 click-through is on.

### ⚙️ Settings

`settings.json` is created on the first run. Position, size, transparency and model are remembered automatically.
You can edit the other keys by hand while the app is closed.

| Key | Default | Meaning |
|---|---|---|
| `opacity` | `0.95` | opacity of the whole window (0.25–1) |
| `bg_alpha` | `0.86` | density of the dark panel background (0–1) |
| `font_size` | `10.5` | font size |
| `model` | `"sonnet"` | `haiku`, `sonnet`, `opus` or `fable` |
| `effort` | `"low"` | answer depth: `low`, `medium` or `high` |
| `hotkey_toggle` | `"ctrl+alt+space"` | show / hide hotkey |
| `hotkey_clickthrough` | `"ctrl+alt+x"` | click-through hotkey |
| `claude_exe` | `""` | custom path to `claude.exe`, if it isn't found automatically |

**The system prompt** is in `system_prompt.txt`. It tells Claude how to answer: language, length and how to write formulas.
Changes take effect after you restart the app.

### 🔧 How it works

```mermaid
flowchart LR
    U([You]) -- question --> W[Ghost Chat window]
    W -- JSON line to stdin --> E["claude.exe<br/>(Claude Code from the desktop app)"]
    E -- answer in chunks from stdout --> W
    E <--> C[(Claude<br/>subscription)]
```

- **Hiding the window.** The window gets `SetWindowDisplayAffinity(WDA_EXCLUDEFROMCAPTURE)`, a Windows feature that
  excludes a window from screen capture. The `Tool` window style keeps it off the taskbar and out of Alt+Tab.
- **Talking to Claude.** One `claude.exe` process keeps running in the background in print mode:
  `-p --input-format stream-json --output-format stream-json --include-partial-messages`.
  Each question goes to the process as a JSON line, and the answer comes back in chunks that appear in the window right away.
- **Why it's fast.** The process is started in advance, so no question waits for startup. Tools, MCP servers and plugins
  are turned off (`--tools ""`, `--strict-mcp-config`, `--safe-mode`), and the system prompt is short.
  Answer depth defaults to low (`--effort low`).
- **Finding the engine.** First the path from `settings.json`, then the newest version
  in `%LOCALAPPDATA%\Claude-Data\claude_*\claude-code\`, then `claude` on `PATH`. After a desktop app update,
  the new version is picked up automatically.

### ⚠️ Limitations

- The window is hidden only from screen-capture software. A camera pointed at the monitor will see it.
- The mouse cursor is visible in the stream when it's over the window.
- Requests count against your Claude subscription limits, which are shared with the desktop app.
- Windows only.

### 🩺 Troubleshooting

| Problem | What to do |
|---|---|
| The answer says "Not logged in · Please run /login" | click «Войти» in the window or run `login.bat` |
| The dot is red | Windows refused to hide the window: you need Windows 10 2004 or later |
| The status says «занята горячая клавиша» (hotkey is taken) | another app uses that combination: change it in `settings.json` |
| «не найден claude.exe» (claude.exe not found) | install the Claude desktop app or set `claude_exe` |
| The window doesn't start | run `start-debug.bat` to see the error, and check `ghost-chat.log` |

### 📁 Files

| File | Contents |
|---|---|
| `overlay.py` | the window: interface, capture hiding, hotkeys |
| `claude_link.py` | the link to the Claude Code engine |
| `system_prompt.txt` | the system prompt |
| `login.bat` | one-time sign-in to your Claude account |
| `start-debug.bat` | start with a console for debugging |
| `requirements.txt` | Python dependencies |

---

## Русский

**Маленькое окно-чат с Claude поверх всех окон, которого не видно на демонстрации экрана.**

Ghost Chat — компактное полупрозрачное окно, через которое можно спросить Claude, пока ты показываешь экран
на созвоне, презентации или стриме. Ты видишь окно, а зрители трансляции — нет.

**Без API-ключа.** Окно говорит с Claude через движок Claude Code, встроенный в десктоп-приложение Claude,
и твою подписку Claude.

### ✨ Возможности

- 🫥 **Не видно в захвате экрана.** Zoom, Teams, Google Meet, Discord, OBS и скриншоты показывают то, что под окном.
- 📌 **Всегда поверх окон.** Окна нет на панели задач и в Alt+Tab.
- 🌫️ **Прозрачность** регулируется ползунком (25–100 %), панель тёмная и полупрозрачная.
- ⚡ **Ответ появляется сразу, по словам.** В строке статуса видно время до первого слова и общее время ответа.
- 🧠 **Модели Haiku, Sonnet, Opus, Fable** и три уровня глубины ответа: быстро, средне, глубоко.
- 🖱️ **Клики сквозь окно.** Окно остаётся на экране, а мышь работает с программой под ним.
- ⌨️ **Глобальные горячие клавиши**: показать или скрыть окно из любой программы.
- 🔒 **Чаты не сохраняются:** движок запускается с `--no-session-persistence`, а окно хранит переписку только в памяти.

### 📋 Что нужно

| | |
|---|---|
| Система | Windows 10 версии 2004 и новее или Windows 11 |
| Claude | установленное [десктоп-приложение Claude](https://claude.ai/download) и подписка Claude |
| Python | 3.10 и новее |

### 🚀 Установка

```powershell
git clone <адрес-репозитория> ghost-chat
cd ghost-chat
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
```

**Вход в аккаунт (один раз).** Запусти `login.bat` и войди в браузере тем же аккаунтом Claude, что и в десктоп-приложении.
Если забыть про вход, окно само покажет кнопку **«Войти»**.

### ▶️ Запуск

```powershell
.venv\Scripts\pythonw.exe overlay.py
```

`pythonw` запускает окно без консоли. Удобнее всего сделать ярлык:

1. Правый клик на рабочем столе → **Создать → Ярлык**.
2. Объект: `<папка>\.venv\Scripts\pythonw.exe overlay.py`.
3. В свойствах ярлыка в поле **«Рабочая папка»** укажи папку проекта.

Если окно не появилось, запусти `start-debug.bat`: он открывает программу с консолью и показывает ошибки.
Повторный запуск не создаёт второе окно, а показывает уже открытое.

### ⌨️ Управление

| Клавиши | Действие |
|---|---|
| <kbd>Ctrl</kbd>+<kbd>Alt</kbd>+<kbd>Space</kbd> | показать / скрыть окно (из любой программы) |
| <kbd>Ctrl</kbd>+<kbd>Alt</kbd>+<kbd>X</kbd> | клики сквозь окно: вкл / выкл (из любой программы) |
| <kbd>Enter</kbd> | отправить вопрос |
| <kbd>Shift</kbd>+<kbd>Enter</kbd> | новая строка |
| <kbd>↑</kbd> в пустом поле | вставить прошлый вопрос |
| <kbd>Esc</kbd> | остановить ответ; если ответа нет — скрыть окно |
| <kbd>Ctrl</kbd>+<kbd>N</kbd> | новый чат |
| <kbd>Ctrl</kbd>+<kbd>Shift</kbd>+<kbd>C</kbd> | скопировать последний ответ |
| <kbd>Ctrl</kbd>+<kbd>M</kbd> | сменить модель |
| <kbd>Ctrl</kbd>+<kbd>=</kbd> / <kbd>Ctrl</kbd>+<kbd>-</kbd> | крупнее / мельче шрифт |
| <kbd>Ctrl</kbd>+<kbd>]</kbd> / <kbd>Ctrl</kbd>+<kbd>[</kbd> | меньше / больше прозрачности |

Окно перетаскивается за верхнюю полосу, размер меняется за правый нижний угол.

**Точка в левом верхнем углу** показывает состояние:
🟢 окно скрыто от захвата · 🔴 окно видно в захвате · 🔵 включены клики сквозь окно.

### ⚙️ Настройки

Файл `settings.json` создаётся сам при первом запуске. Позиция, размер, прозрачность и модель запоминаются автоматически.
Остальное можно поменять вручную, пока программа закрыта.

| Ключ | По умолчанию | Что это |
|---|---|---|
| `opacity` | `0.95` | прозрачность всего окна (0.25–1) |
| `bg_alpha` | `0.86` | плотность тёмного фона панели (0–1) |
| `font_size` | `10.5` | размер шрифта |
| `model` | `"sonnet"` | `haiku`, `sonnet`, `opus` или `fable` |
| `effort` | `"low"` | глубина ответа: `low`, `medium` или `high` |
| `hotkey_toggle` | `"ctrl+alt+space"` | клавиши «показать / скрыть» |
| `hotkey_clickthrough` | `"ctrl+alt+x"` | клавиши «клики сквозь окно» |
| `claude_exe` | `""` | свой путь к `claude.exe`, если его не удалось найти автоматически |

**Системный промпт** лежит в `system_prompt.txt`: как Claude должен отвечать (язык, длина, формат формул).
Изменения применяются после перезапуска программы.

### 🔧 Как это работает

```mermaid
flowchart LR
    U([Ты]) -- вопрос --> W[Окно Ghost Chat]
    W -- строка JSON в stdin --> E["claude.exe<br/>(Claude Code из десктоп-приложения)"]
    E -- ответ по кусочкам из stdout --> W
    E <--> C[(Claude<br/>по подписке)]
```

- **Скрытие окна.** Окну задаётся `SetWindowDisplayAffinity(WDA_EXCLUDEFROMCAPTURE)`. Это функция Windows, которая
  исключает окно из захвата экрана. Стиль окна `Tool` убирает его с панели задач и из Alt+Tab.
- **Связь с Claude.** В фоне постоянно работает один процесс `claude.exe` в скриптовом режиме:
  `-p --input-format stream-json --output-format stream-json --include-partial-messages`.
  Вопрос уходит в процесс строкой JSON, ответ возвращается по кусочкам и сразу появляется в окне.
- **Почему быстро.** Процесс запущен заранее, поэтому на каждый вопрос не тратится время на старт. Инструменты, MCP-серверы и
  плагины выключены (`--tools ""`, `--strict-mcp-config`, `--safe-mode`), а системный промпт короткий.
  По умолчанию глубина ответа низкая (`--effort low`).
- **Поиск движка.** Сначала путь из `settings.json`. Потом самая новая версия
  в `%LOCALAPPDATA%\Claude-Data\claude_*\claude-code\`. Потом `claude` в `PATH`. После обновления десктоп-приложения
  новая версия находится сама.

### ⚠️ Ограничения

- Окно скрыто только от программ захвата экрана. Камера, направленная на монитор, его увидит.
- Курсор мыши над окном в трансляции виден.
- Запросы расходуют лимиты твоей подписки Claude (общие с десктоп-приложением).
- Только Windows.

### 🩺 Если что-то не так

| Проблема | Что сделать |
|---|---|
| В ответе «Not logged in · Please run /login» | нажми «Войти» в окне или запусти `login.bat` |
| Точка красная | Windows не дала скрыть окно: нужна Windows 10 2004+ |
| «Занята горячая клавиша» в статусе | другая программа уже использует это сочетание: поменяй его в `settings.json` |
| «Не найден claude.exe» | установи десктоп-приложение Claude или укажи путь в `claude_exe` |
| Окно не запускается | запусти `start-debug.bat` и посмотри ошибку, а также `ghost-chat.log` |

### 📁 Файлы

| Файл | Что внутри |
|---|---|
| `overlay.py` | окно: интерфейс, скрытие от захвата, горячие клавиши |
| `claude_link.py` | связь с движком Claude Code |
| `system_prompt.txt` | системный промпт |
| `login.bat` | разовый вход в аккаунт Claude |
| `start-debug.bat` | запуск с консолью для отладки |
| `requirements.txt` | зависимости Python |
