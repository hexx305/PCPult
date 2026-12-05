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
from urllib.parse import urlencode
from urllib.request import urlopen

import windows_pc as pc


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
    [("Приложения", "apps")],
    [("Громкость", "volume"), ("Яркость", "light")],
    [("Bluetooth", "bluetooth"), ("Питание", "power")],
    [("Подсказки", "help")],
]
BACK = [("‹ В меню", "home")]
HEADINGS = {"apps": "Приложения", "volume": "Громкость", "light": "Яркость",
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


class Panel:
    def __init__(self, api, owner_file, apps):
        self.api = api
        self.owner_file = owner_file
        self.owner = int(owner_file.read_text()) if owner_file.exists() else None
        self.apps = apps
        self.pin = ""
        self.pin_expires = 0
        self.buttons = {}
        self.active_id = None
        self.expires = 0

    def pairing_code(self):
        if self.owner is None and time.monotonic() >= self.pin_expires:
            self.pin = secrets.token_hex(7)
            self.pin_expires = time.monotonic() + 600
            print(f"Для привязки отправьте своему боту:  /pair {self.pin}", flush=True)

    def send(self, chat, text):
        return self.api.call("sendMessage", chat_id=chat, text=text)

    def show(self, section, message_id=None, note="", change=None):
        rows = []
        if section == "home":
            description = "Выберите, чем управлять."
            rows = HOME
        elif section == "help":
            description = ("Кнопка «‹ В меню» возвращает на главный экран. Команда /start открывает новую панель.\n\n"
                           "Команды работают, пока ПК включён, подключён к интернету и окно бота открыто.")
            rows = [[("Настроить VPN в Happ", "happ")]]
        elif section == "happ":
            description = happ_guide()
        elif section == "apps":
            description = "Нажмите название для запуска на ПК."
            entries = [(name, f"app/{i}") for i, (name, _) in enumerate(self.apps)]
            rows = [entries[i:i+2] for i in range(0, len(entries), 2)]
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
                self.pin = ""
                print("Аккаунт привязан.", flush=True)
                self.show("home", note="Подключено к ПК.")
            elif command.startswith(("/start", "/pair")):
                self.send(sender, "Для подключения скопируйте актуальную команду /pair из окна программы на ПК.")
        elif sender == self.owner:
            self.show({"/help": "help", "/happ": "happ"}.get(command, "home"))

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


def run():
    if sys.platform != "win32":
        raise ValueError("Для запуска нужна Windows 10 или 11 x64.")
    import msvcrt
    apps = pc.applications()
    print("ПУЛЬТ ПК  ·  Telegram\nЗакройте окно или нажмите Ctrl+C для остановки.")
    print(f"Процесс для списка VPN в Happ (PID {os.getpid()}):\n{process_path()}", flush=True)
    api = Telegram(getpass.getpass("Токен от @BotFather (ввод скрыт): ").strip())
    print("Проверяю токен через api.telegram.org…", flush=True)
    me = api.startup_call("getMe")
    folder = Path(os.environ["LOCALAPPDATA"]) / "TelegramPCPanel" / str(me["id"])
    folder.mkdir(parents=True, exist_ok=True)
    with (folder / "running.lock").open("a+b") as lock:
        lock.seek(0)
        try:
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            raise ValueError("Этот бот уже открыт на ПК. Используйте первое окно.") from None
        panel = Panel(api, folder / "owner.txt", apps)
        print("Токен принят. Подключаю получение команд…", flush=True)
        api.startup_call("deleteWebhook", drop_pending_updates=True)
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
