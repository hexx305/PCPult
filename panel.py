import getpass
import hmac
import html
import json
import os
import re
import secrets
import sys
import subprocess
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import urlopen

import windows_pc as pc


class TelegramError(Exception):
    def __init__(self, code, delay=3):
        super().__init__(f"Telegram · код {code}")
        self.code = code
        self.delay = delay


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
            except (TypeError, ValueError):
                delay = 3
            raise TelegramError(exc.code, delay) from None
        except (URLError, OSError, ValueError):
            raise TelegramError(0) from None


HOME = [
    [("Приложения", "apps")],
    [("Громкость", "volume"), ("Яркость", "light")],
    [("Bluetooth", "bluetooth"), ("Питание", "power")],
    [("Подсказки", "help")],
]
BACK = [("‹ В меню", "home")]
HEADINGS = {"apps": "Приложения", "volume": "Громкость", "light": "Яркость",
            "bluetooth": "Bluetooth", "power": "Питание", "help": "Подсказки",
            "confirm": "Выключить компьютер?", "home": "Пульт ПК"}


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
            self.show("help" if command == "/help" else "home")

    def act(self, action, msg_id):
        if action.startswith("app/"):
            name, path = self.apps[int(action.split("/")[1])]
            try:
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
    api = Telegram(getpass.getpass("Токен от @BotFather (ввод скрыт): ").strip())
    me = api.call("getMe")
    folder = Path(os.environ["LOCALAPPDATA"]) / "TelegramPCPanel" / str(me["id"])
    folder.mkdir(parents=True, exist_ok=True)
    with (folder / "running.lock").open("a+b") as lock:
        lock.seek(0)
        try:
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            raise ValueError("Этот бот уже открыт на ПК. Используйте первое окно.") from None
        panel = Panel(api, folder / "owner.txt", apps)
        api.call("deleteWebhook", drop_pending_updates=True)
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
                if exc.code in (401, 404, 409):
                    raise
                panel.buttons = {}
                print("Нет связи с Telegram. Повторяю подключение. После восстановления отправьте /start.")
                time.sleep(max(exc.delay, 3))


if __name__ == "__main__":
    try:
        run()
    except KeyboardInterrupt:
        print("\nПульт остановлен.")
    except TelegramError as error:
        print({401: "Telegram отклонил токен.", 404: "Проверьте токен.",
               409: "Другой экземпляр уже получает команды. Остановите его."}.get(
                   error.code, "Не удалось подключиться к Telegram. Проверьте интернет и запустите снова."))
        sys.exit(1)
    except (ValueError, OSError, ImportError) as error:
        print(f"Запуск прерван. {error}")
        sys.exit(1)
