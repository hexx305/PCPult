import ctypes
import getpass
import hmac
import html
import json
import os
import re
import secrets
import socket
import ssl
import sys
import subprocess
import time
from http.client import HTTPException
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import urlopen

import token_store
import windows_pc as pc
from shortcuts import Shortcuts, website


class TelegramError(Exception):
    def __init__(self, code, detail, retryable=False, delay=3):
        super().__init__(detail)
        self.code = code
        self.retryable = retryable
        self.delay = delay


def network_error(exc):
    reason = exc.reason if isinstance(exc, URLError) else exc
    if isinstance(reason, ssl.SSLCertVerificationError):
        return TelegramError(0, "[TLS] Не удалось проверить сертификат. Проверьте дату и время Windows. "
                                "Если сеть использует HTTPS-прокси, уточните настройки у администратора.")
    if isinstance(reason, ssl.SSLError):
        return TelegramError(0, "[TLS] Не удалось установить защищённое соединение с Telegram. "
                                "Проверьте параметры прокси и доступ к api.telegram.org с этого ПК.")
    if isinstance(reason, socket.gaierror):
        return TelegramError(0, "[DNS] Не удалось определить адрес Telegram или настроенного прокси. "
                                "Проверьте доступ к api.telegram.org с этого ПК.", True)
    if isinstance(reason, TimeoutError) or getattr(reason, "winerror", None) == 10060:
        return TelegramError(0, "[TIMEOUT] Время ожидания ответа Telegram истекло. "
                                "Откройте https://api.telegram.org в браузере на этом ПК.", True)
    if isinstance(reason, ConnectionRefusedError):
        return TelegramError(0, "[CONNECT] Соединение отклонено. Проверьте параметры сети и прокси Windows.", True)
    if "tunnel connection failed: 407" in str(reason).lower():
        return TelegramError(407, "[HTTP 407] Настроенный прокси требует авторизации. Проверьте его параметры.")
    if isinstance(reason, (ValueError, KeyError, TypeError)):
        return TelegramError(0, "[RESPONSE] Получен неожиданный ответ. Проверьте, требует ли сеть входа в браузере.")
    return TelegramError(0, "[NETWORK] Соединение с Telegram прервано. Проверьте доступ к api.telegram.org "
                            "с этого ПК и настройки прокси Windows.", True)


def http_error(code, delay):
    hints = {
        401: "Telegram отклонил токен. Скопируйте действующий токен этого бота у @BotFather целиком.",
        404: "Метод бота не найден. Проверьте, что вставили действующий токен от @BotFather целиком.",
        403: "Доступ запрещён. Проверьте доступ к API Telegram с этого ПК.",
        407: "Сетевой прокси требует авторизации. Проверьте его параметры.",
        409: "Другой экземпляр уже получает команды. Остановите его.",
        429: "Telegram просит сделать паузу перед следующим запросом.",
    }
    hint = hints.get(code, "Сервер временно недоступен." if code >= 500 else "Запрос отклонён.")
    return TelegramError(code, f"[HTTP {code}] {hint}", code in (408, 429) or 500 <= code < 600, delay)


class Telegram:
    def __init__(self, token):
        if not re.fullmatch(r"[0-9]+:[a-zA-Z0-9_-]{20,}", token):
            raise ValueError("Неверный формат токена. Скопируйте его целиком у @BotFather.")
        self.base = "https://api.telegram.org/bot" + token + "/"

    def call(self, method, **fields):
        form = {k: json.dumps(v, ensure_ascii=False) if isinstance(v, (list, dict, bool)) else v
                for k, v in fields.items()}
        try:
            with urlopen(self.base + method, urlencode(form).encode(), timeout=37) as response:
                return json.load(response)["result"]
        except HTTPError as exc:
            try:
                delay = int(json.load(exc).get("parameters", {}).get("retry_after", 3))
            except (AttributeError, TypeError, ValueError, OSError, HTTPException):
                delay = 3
            finally:
                exc.close()
            raise http_error(exc.code, max(1, delay)) from None
        except (OSError, HTTPException, ValueError, KeyError, TypeError) as exc:
            raise network_error(exc) from None

    def startup_call(self, method, **fields):
        # Only startup operations are retried. Never replay a PC command.
        for attempt in range(1, 4):
            try:
                return self.call(method, **fields)
            except TelegramError as exc:
                if not exc.retryable or attempt == 3:
                    raise
                delay = max(exc.delay, 3 * attempt)
                print(f"{exc} Повтор {attempt + 1}/3 через {delay} с.", flush=True)
                time.sleep(delay)


HOME = [
    [("Приложения", "apps"), ("Сайты · Firefox", "sites")],
    [("Громкость", "volume"), ("Яркость", "light")],
    [("Bluetooth", "bluetooth"), ("Питание", "power")],
    [("Подсказки", "help")],
]
BACK = [("‹ В меню", "home")]
HEADINGS = {"sites": "Сайты · Firefox", "newsite": "Добавить сайт", "choose": "Приложения из «Пуска»",
            "apps": "Приложения", "volume": "Громкость", "light": "Яркость",
            "bluetooth": "Bluetooth", "power": "Питание", "help": "Подсказки",
            "happ": "VPN для бота в Happ", "confirm": "Выключить компьютер?", "home": "Пульт ПК"}


def process_path():
    # sys.executable may point to a venv launcher even when another image owns the socket.
    buffer = ctypes.create_unicode_buffer(32768)
    length = ctypes.windll.kernel32.GetModuleFileNameW(None, buffer, len(buffer))
    return Path(buffer.value) if 0 < length < len(buffer) else Path(sys.executable)


def happ_guide():
    image = process_path()
    return (
        "1. На ПК откройте Happ → Настройки → Настройки прокси для приложений. "
        "Выберите режим, в котором только отмеченные приложения идут через прокси. "
        "Режим «напрямую» выводит отмеченные программы из VPN.\n\n"
        f"2. Нажмите «Добавить» → «Выбрать…» и укажите файл процесса бота:\n{image}\n"
        f"Также можно выбрать {image.name} из списка запущенных процессов. PID сейчас {os.getpid()}.\n\n"
        "3. Сохраните список и переподключите Happ. Оставьте выбранный режим и отправьте /start боту. "
        "Если появилось меню, бот снова на связи. Маршрут можно проверить в журнале подключений Happ."
    )


def menu_page(entries, page, section):
    size = 10
    last = max(0, (len(entries) - 1) // size)
    page = max(0, min(page, last))
    visible = entries[page * size:(page + 1) * size]
    rows = [visible[i:i+2] for i in range(0, len(visible), 2)]
    nav = []
    if page:
        nav.append(("‹ Назад", f"page:{section}:{page-1}"))
    if page < last:
        nav.append(("Далее ›", f"page:{section}:{page+1}"))
    if nav:
        rows.append(nav)
    return rows


class Panel:
    def __init__(self, api, owner_file, apps):
        self.api = api
        self.owner_file = owner_file
        self.owner = int(owner_file.read_text()) if owner_file.exists() else None
        self.shortcuts = None
        if self.owner is not None:
            self.load_shortcuts()
        self.candidates = []
        self.section = None
        self.apps = apps
        self.pin = ""
        self.pin_expires = 0
        self.buttons = {}
        self.active_id = None
        self.expires = 0

    def load_shortcuts(self):
        path = self.owner_file.with_name(f"shortcuts-{self.owner}.json")
        self.shortcuts = Shortcuts(path)

    def pairing_code(self):
        if self.owner is None and time.monotonic() >= self.pin_expires:
            self.pin = secrets.token_hex(7)
            self.pin_expires = time.monotonic() + 600
            print(f"Для привязки отправьте своему боту:  /pair {self.pin}", flush=True)

    def send(self, chat, text):
        return self.api.call("sendMessage", chat_id=chat, text=text)

    def show(self, section, message_id=None, note="", change=None, page=0):
        rows = []
        if section == "home":
            description = "Выберите, чем управлять."
            rows = HOME
        elif section == "help":
            description = ("Кнопка «‹ В меню» возвращает на главный экран. Команда /start открывает новую панель.\n\n"
                           "Команды работают, пока ПК включён, подключён к интернету и окно бота открыто.")
            description += "\n\n/open https://www.mozilla.org — открыть ссылку в Firefox. " \
                           "/addsite — сохранить сайт. /addapp — выбрать приложение."
            rows = [[("Настроить VPN в Happ", "happ")]]
        elif section == "happ":
            description = happ_guide()
        elif section == "apps":
            description = "Нажмите название для запуска на ПК."
            entries = [(name, f"app/{i}") for i, (name, _) in enumerate(self.apps)]
            entries += [(name, f"savedapp:{i}") for i, name in enumerate(self.shortcuts.data["apps"])]
            rows = menu_page(entries, page, section) + [[("＋ Добавить приложение", "discover")]]
        elif section == "choose":
            description = ("Выберите приложение, чтобы добавить его кнопку." if self.candidates
                           else "В меню «Пуск» нет новых приложений для добавления.")
            entries = [(name[:60], f"pick:{i}") for i, (name, _) in enumerate(self.candidates)]
            rows = menu_page(entries, page, section) + [[("‹ В приложения", "apps")]]
        elif section == "sites":
            entries = [(name, f"site:{i}") for i, name in enumerate(self.shortcuts.data["sites"])]
            description = ("Нажмите на сайт, чтобы открыть его в Firefox на ПК." if entries else
                           "Сохраните первый сайт, чтобы открывать его одной кнопкой.")
            description += "\n\nДля разового открытия: /open https://www.mozilla.org"
            rows = menu_page(entries, page, section) + [[("＋ Добавить сайт", "newsite")]]
        elif section == "newsite":
            description = ("Отправьте название и ссылку одним сообщением, например:\n"
                           "Википедия https://ru.wikipedia.org\n\n"
                           "Можно отправить только ссылку. Тогда кнопка получит имя сайта.")
            rows = [[("Отмена", "sites")]]
        elif section in ("volume", "light", "bluetooth"):
            if section == "bluetooth":
                description = "Отключение адаптера разорвёт связь с Bluetooth-мышью и наушниками."
                rows = [[("Включить", "bt/on"), ("Выключить", "bt/off")]]
                operation = lambda: pc.radio_state(change)
            else:
                sound = section == "volume"
                description = ("Устройство вывода Windows по умолчанию." if sound else
                               "Первый управляемый экран. Минимум при регулировке — 5%.")
                rows = [[("−10 п. п.", section + "/down"), ("+10 п. п.", section + "/up")]]
                operation = lambda: (pc.volume if sound else pc.brightness)(change or 0)
            rows.append([("Обновить", section)])
            try:
                status = operation()
            except pc.DeviceError as exc:
                status = str(exc)
            description = status + "\n\n" + description
        elif section == "power":
            description = "Перед выключением сохраните открытые документы."
            rows = [[("Выключить ПК…", "confirm")]]
        else:
            description = "ПК начнёт завершение работы сразу. Подтверждение действует 30 секунд."
            rows = [[("Отмена", "home")], [("Да, выключить ПК", "off")]]
        if section != "home" and section != "confirm":
            rows = rows + [BACK]
        nonce = secrets.token_hex(6)
        buttons = {nonce + ":" + action: action for row in rows for _, action in row}
        markup = {"inline_keyboard": [[{"text": label, "callback_data": nonce + ":" + act}
                                       for label, act in row] for row in rows]}
        content = f"<b>{HEADINGS[section]}</b>\n\n"
        if note:
            content += html.escape(note) + "\n\n"
        content += html.escape(description)
        params = dict(chat_id=self.owner, text=content, parse_mode="HTML", reply_markup=markup)
        self.buttons = {}
        if message_id:
            sent = self.api.call("editMessageText", message_id=message_id, **params)
        else:
            sent = self.api.call("sendMessage", **params)
        self.section = section
        self.active_id = sent["message_id"]
        self.buttons = buttons
        self.expires = time.monotonic() + (30 if section == "confirm" else 900)

    def handle(self, update):
        cb = update.get("callback_query")
        msg = cb.get("message", {}) if cb else update.get("message", {})
        sender = (cb or msg).get("from", {}).get("id")
        chat = msg.get("chat", {})
        if not sender or chat.get("type") != "private" or chat.get("id") != sender:
            return
        if cb:
            action = self.buttons.get(cb.get("data", ""))
            valid = (sender == self.owner and action and msg.get("message_id") == self.active_id
                     and time.monotonic() < self.expires)
            if not valid:
                self.api.call("answerCallbackQuery", callback_query_id=cb["id"],
                              text="Кнопка недоступна. Откройте /start.")
                return
            self.buttons = {}
            self.api.call("answerCallbackQuery", callback_query_id=cb["id"])
            self.act(action, self.active_id)
            return
        command = msg.get("text", "").strip()
        if self.owner is None:
            self.pairing_code()
            parts = command.split()
            if (len(parts) == 2 and parts[0] == "/pair" and parts[1].isascii()
                    and hmac.compare_digest(parts[1], self.pin)):
                temp = self.owner_file.with_suffix(".tmp")
                temp.write_text(str(sender), encoding="ascii")
                os.replace(temp, self.owner_file)
                self.owner = sender
                self.load_shortcuts()
                self.pin = ""
                print("Аккаунт привязан.", flush=True)
                self.show("home", note="Подключено к ПК.")
            elif command.startswith(("/start", "/pair")):
                self.send(sender, "Для подключения скопируйте актуальную команду /pair из окна программы на ПК.")
        elif sender == self.owner:
            self.owner_message(command)

    def owner_message(self, text):
        parts = text.split(maxsplit=1)
        cmd = parts[0] if parts else ""
        if cmd == "/open":
            self.open_site(parts[1] if len(parts) == 2 else "", None)
        elif cmd == "/addapp":
            self.discover(None)
        elif cmd == "/addsite" and len(parts) == 2:
            self.add_site(parts[1])
        elif cmd.startswith("/"):
            sections = {"/help": "help", "/happ": "happ", "/sites": "sites",
                        "/apps": "apps", "/addsite": "newsite"}
            self.show(sections.get(cmd, "home"))
        elif self.section == "newsite" and time.monotonic() < self.expires:
            self.add_site(text)
        else:
            self.show("home")

    def add_site(self, text):
        try:
            fields = text.rsplit(maxsplit=1)
            address = website(fields[-1] if fields else "")
            name = fields[0].strip() if len(fields) == 2 else urlsplit(address).hostname
            if len(name) > 60 or not name.isprintable():
                raise ValueError("Введите название в одну строку длиной до 60 символов.")
            self.shortcuts.add("sites", name, address)
        except ValueError as exc:
            self.show("newsite", note=str(exc))
            return
        except OSError:
            self.show("newsite", note="Не удалось записать список на ПК. Проверьте свободное место.")
            return
        self.show("sites", note=f"Сохранено: {name}", page=(len(self.shortcuts.data["sites"]) - 1) // 10)

    def open_site(self, url, msg_id):
        try:
            pc.open_website(url)
            note = f"Ссылка отправлена в Firefox: {urlsplit(url).hostname}"
        except (ValueError, pc.DeviceError) as exc:
            note = str(exc)
        except OSError:
            note = "Windows не смогла запустить Firefox. Проверьте его установку."
        self.show("sites", msg_id, note)

    def discover(self, msg_id):
        try:
            installed = pc.installed_apps()
        except pc.DeviceError as exc:
            self.show("apps", msg_id, str(exc))
            return
        known_names = {name.casefold() for name, _ in self.apps}
        known_ids = set(self.shortcuts.data["apps"].values())
        self.candidates = [(name, app_id) for name, app_id in installed
                           if name.casefold() not in known_names and app_id not in known_ids]
        self.show("choose", msg_id)

    def pick_app(self, index, msg_id):
        name, app_id = self.candidates[index]
        entries = self.shortcuts.data["apps"]
        existing = {key.casefold() for key in entries}
        label = name
        number = 2
        while label.casefold() in existing:
            label = f"{name} ({number})"
            number += 1
        try:
            self.shortcuts.add("apps", label, app_id)
        except ValueError as exc:
            self.show("apps", msg_id, str(exc))
            return
        except OSError:
            self.show("apps", msg_id, "Не удалось записать список на ПК. Проверьте свободное место.")
            return
        page = (len(self.apps) + len(entries)) // 10
        self.show("apps", msg_id, f"Добавлено: {label}", page=page)

    def act(self, action, msg_id):
        if action.startswith("app/"):
            name, path = self.apps[int(action.split("/")[1])]
            try:
                if path is None:
                    pc.launch_builtin(name)
                else:
                    pc.launch(path)
                note = f"Команда запуска «{name}» отправлена."
            except (OSError, pc.DeviceError) as exc:
                note = str(exc) if isinstance(exc, pc.DeviceError) else "Windows не смогла открыть файл."
            self.show("apps", msg_id, note)
        elif action == "discover":
            self.discover(msg_id)
        elif action.startswith("page:"):
            _, section, page = action.split(":")
            self.show(section, msg_id, page=int(page))
        elif action.startswith("pick:"):
            self.pick_app(int(action.split(":")[1]), msg_id)
        elif action.startswith("site:"):
            address = list(self.shortcuts.data["sites"].values())[int(action.split(":")[1])]
            self.open_site(address, msg_id)
        elif action.startswith("savedapp:"):
            index = int(action.split(":")[1])
            name, app_id = list(self.shortcuts.data["apps"].items())[index]
            try:
                pc.launch_start_app(app_id)
                note = f"Команда запуска «{name}» отправлена."
            except OSError:
                note = "Windows не смогла открыть приложение."
            self.show("apps", msg_id, note, page=(len(self.apps) + index) // 10)
        elif action == "off":
            self.api.call("editMessageText", chat_id=self.owner, message_id=msg_id,
                          text="Выключение подтверждено. Передаю команду Windows.",
                          reply_markup={"inline_keyboard": []})
            try:
                pc.shutdown()
            except (pc.DeviceError, OSError, subprocess.TimeoutExpired):
                self.show("power", msg_id, "Не удалось выключить ПК. Проверьте состояние Windows.")
        elif "/" in action:
            section, direction = action.split("/")
            if section == "bt":
                self.show("bluetooth", msg_id, change=direction == "on")
            else:
                self.show(section, msg_id, change=10 if direction == "up" else -10)
        else:
            self.show(action, msg_id)


def replace_at_start():
    import msvcrt

    print("Сохранённый бот подключится через 7 секунд.\n"
          "[Enter] Подключиться сейчас    [2] Перезаписать токен", flush=True)
    deadline = time.monotonic() + 7
    while time.monotonic() < deadline:
        if msvcrt.kbhit():
            key = msvcrt.getwch()
            if key == "\x03":
                raise KeyboardInterrupt
            if key == "2":
                return True
            if key == "\r":
                break
        time.sleep(0.05)
    return False


def connect_bot():
    try:
        saved = token_store.read_token()
    except (OSError, ValueError, ImportError) as exc:
        print(f"{exc} Можно ввести токен вручную.")
        saved = None

    replacing = bool(saved) and replace_at_start()
    token = None if replacing else saved
    from_store = bool(token)
    while True:
        if not token:
            token = getpass.getpass("Токен от @BotFather (ввод скрыт): ").strip()
        try:
            api = Telegram(token)
            print("Проверяю токен через api.telegram.org…", flush=True)
            me = api.startup_call("getMe")
            break
        except ValueError as exc:
            print(exc)
        except TelegramError as exc:
            if exc.code not in (401, 404):
                raise
            print(exc)
        if from_store:
            print("Введите действующий токен. После проверки можно будет сохранить его.")
        token = None
        from_store = False

    print(f"Токен принят для @{me['username']}.")
    if from_store:
        return api, me, None
    if not replacing:
        while True:
            choice = input("Сохранить токен для следующих запусков? "
                           "[1] Сохранить   [2 или Enter] Только сейчас: ").strip()
            if choice in ("1", "2", ""):
                break
        if choice != "1":
            return api, me, None
    return api, me, token


def run():
    if sys.platform != "win32":
        raise ValueError("Для запуска нужна Windows 10 или 11 x64.")
    import msvcrt
    apps = pc.applications()
    print("ПУЛЬТ ПК  ·  Telegram\nЗакройте окно или нажмите Ctrl+C для остановки.")
    print(f"Процесс для списка VPN в Happ (PID {os.getpid()}):\n{process_path()}", flush=True)
    api, me, token_to_save = connect_bot()
    folder = Path(os.environ["LOCALAPPDATA"]) / "TelegramPCPanel" / str(me["id"])
    folder.mkdir(parents=True, exist_ok=True)
    with (folder / "running.lock").open("a+b") as lock:
        lock.seek(0)
        try:
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            raise ValueError("Этот бот уже открыт на ПК. Используйте первое окно.") from None
        panel = Panel(api, folder / "owner.txt", apps)
        print("Подключаю получение команд…", flush=True)
        api.startup_call("deleteWebhook", drop_pending_updates=True)
        if token_to_save:
            try:
                token_store.write_token(token_to_save, me["username"])
                print("Токен сохранён для следующих запусков.")
            except (OSError, ImportError):
                print("Windows не сохранила токен. Бот продолжит работу в этом сеансе.")
            token_to_save = None
        print(f"Откройте в Telegram: https://t.me/{me['username']}", flush=True)
        offset = 0
        while True:
            panel.pairing_code()
            try:
                updates = api.call("getUpdates", offset=offset, timeout=22,
                                   allowed_updates=["message", "callback_query"])
                for update in updates:
                    offset = update["update_id"] + 1
                    try:
                        panel.handle(update)
                    except TelegramError as exc:
                        if exc.code not in (400, 403):
                            raise
                        print("Ответ в чат не доставлен. Для новой панели отправьте /start.")
            except TelegramError as exc:
                if not exc.retryable:
                    raise
                panel.buttons = {}
                print(f"{exc} Повтор через {max(exc.delay, 3)} с. После восстановления отправьте /start.", flush=True)
                time.sleep(max(exc.delay, 3))


if __name__ == "__main__":
    try:
        run()
    except KeyboardInterrupt:
        print("\nПульт остановлен.")
    except TelegramError as error:
        print(f"Подключение остановлено. {error}")
        sys.exit(1)
    except (ValueError, OSError, ImportError) as error:
        print(f"Запуск прерван. {error}")
        sys.exit(1)
