"""Operations available from the panel. Arguments come from local configuration."""
import asyncio
import json
import os
import subprocess
from pathlib import Path

from shortcuts import website


class DeviceError(Exception):
    pass


# Only these locally defined programs may use automatic Windows app discovery.
BUILTINS = {
    "Spotify": ("%APPDATA%/Spotify/Spotify.exe",),
    "Telegram Desktop": ("%APPDATA%/Telegram Desktop/Telegram.exe",),
    "Steam": ("%ProgramFiles(x86)%/Steam/steam.exe", "%ProgramFiles%/Steam/steam.exe"),
}


def applications():
    data = json.loads(Path(__file__).with_name("apps.json").read_text(encoding="utf-8-sig"))
    if not isinstance(data, dict) or not 1 <= len(data) <= 24:
        raise ValueError("В apps.json должно быть от 1 до 24 приложений.")
    apps = []
    for name, value in data.items():
        if not isinstance(name, str) or not 1 <= len(name.strip()) <= 40 or not isinstance(value, str):
            raise ValueError("Проверьте названия и пути в apps.json.")
        path = Path(os.path.expandvars(value))
        if not path.is_absolute() or path.suffix.lower() != ".exe" or path.drive.startswith("\\\\"):
            raise ValueError(f"Укажите полный локальный путь к .exe для «{name}».")
        apps.append((name, path))
    configured = {name.casefold() for name, _ in apps}
    apps.extend((name, None) for name in BUILTINS if name.casefold() not in configured)
    return apps


def launch_builtin(name):
    for candidate in BUILTINS[name]:
        path = Path(os.path.expandvars(candidate))
        if path.is_file():
            launch(path)
            return
    # The Start menu knows both Store apps and desktop apps installed on other drives.
    # The script is constant. The selector comes from BUILTINS, never from chat.
    env = dict(os.environ, PCPANEL_APP=name)
    script = (
        "[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false); "
        "$n=$env:PCPANEL_APP; Get-StartApps | Where-Object { "
        "$_.Name -eq $n -or "
        "($n -eq 'Spotify' -and $_.AppID -like 'SpotifyAB.SpotifyMusic_*!*') -or "
        "($n -eq 'Telegram Desktop' -and ($_.Name -eq 'Telegram' -or "
        "$_.AppID -like 'TelegramMessengerLLP.TelegramDesktop_*!*')) "
        "} | Select-Object -First 1 -ExpandProperty AppID"
    )
    system_root = Path(os.environ["SystemRoot"])
    powershell = system_root / "System32/WindowsPowerShell/v1.0/powershell.exe"
    try:
        result = subprocess.run([str(powershell), "-NoProfile", "-NonInteractive", "-Command", script],
                                capture_output=True, timeout=12, env=env)
        app_id = result.stdout.decode("utf-8-sig").strip()
        if result.returncode == 0 and app_id and "\n" not in app_id:
            launch_start_app(app_id)
            return
    except (OSError, UnicodeError, subprocess.TimeoutExpired):
        pass
    raise DeviceError(f"Не удалось найти или открыть «{name}». Установите приложение или "
                      f"задайте путь к его .exe под именем «{name}» в apps.json.")


def installed_apps():
    system = Path(os.environ["SystemRoot"])
    shell = system / "System32/WindowsPowerShell/v1.0/powershell.exe"
    script = ("[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false); "
              "$ErrorActionPreference='Stop'; "
              "ConvertTo-Json -Compress -InputObject @(Get-StartApps | Select-Object Name, AppID)")
    try:
        result = subprocess.run([str(shell), "-NoProfile", "-NonInteractive", "-Command", script],
                                capture_output=True, timeout=15, check=True)
        items = json.loads(result.stdout.decode("utf-8-sig"))
        return sorted(((item["Name"], item["AppID"]) for item in items
                       if isinstance(item.get("Name"), str) and item["Name"].strip()
                       and isinstance(item.get("AppID"), str) and item["AppID"].strip()),
                      key=lambda pair: pair[0].casefold())
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        raise DeviceError("Windows не вернула список «Пуск». Откройте раздел ещё раз.") from exc


def launch_start_app(app_id):
    explorer = Path(os.environ["SystemRoot"]) / "explorer.exe"
    subprocess.Popen([str(explorer), "shell:AppsFolder\\" + app_id])


def firefox_path():
    import winreg
    key_name = r"Software\Microsoft\Windows\CurrentVersion\App Paths\firefox.exe"
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        for view in (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
            try:
                with winreg.OpenKey(hive, key_name, 0, winreg.KEY_READ | view) as key:
                    value, _ = winreg.QueryValueEx(key, None)
                path = Path(os.path.expandvars(value.strip('"')))
                if path.is_absolute() and path.name.lower() == "firefox.exe" and path.is_file():
                    return path
            except OSError:
                continue
    paths = ("%ProgramFiles%/Mozilla Firefox/firefox.exe", "%ProgramFiles(x86)%/Mozilla Firefox/firefox.exe",
             "%LOCALAPPDATA%/Mozilla Firefox/firefox.exe", "%LOCALAPPDATA%/Microsoft/WindowsApps/firefox.exe")
    for value in paths:
        path = Path(os.path.expandvars(value))
        if path.is_file():
            return path
    raise DeviceError("Firefox не найден на ПК. Установите Firefox и повторите команду.")


def open_website(url):
    address = website(url)
    subprocess.Popen([str(firefox_path()), "-new-tab", address], close_fds=True)


def launch(path):
    if not path.is_file():
        raise DeviceError("Файл приложения не найден. Проверьте путь в apps.json на ПК.")
    subprocess.Popen([str(path)], cwd=path.parent, close_fds=True)


def volume(delta=0):
    from pycaw.pycaw import AudioUtilities
    try:
        device = AudioUtilities.GetSpeakers().EndpointVolume
        if delta:
            target = max(0, min(100, round(device.GetMasterVolumeLevelScalar() * 100) + delta))
            device.SetMasterVolumeLevelScalar(target / 100, None)
        level = round(device.GetMasterVolumeLevelScalar() * 100)
        suffix = " · звук отключён в Windows" if device.GetMute() else ""
        return f"Громкость  {level}%{suffix}"
    except Exception as exc:
        raise DeviceError("Windows не отвечает. Проверьте устройство вывода в параметрах звука.") from exc


def brightness(delta=0):
    import screen_brightness_control as sbc
    try:
        value = sbc.get_brightness(display=0)[0]
        if delta:
            # Leave a readable minimum when the user turns brightness down.
            target = max(5, min(100, value + delta))
            sbc.set_brightness(target, display=0)
            value = sbc.get_brightness(display=0)[0]
        return f"Яркость  {value}%"
    except Exception as exc:
        raise DeviceError("Не удалось прочитать или изменить яркость. Для внешнего монитора проверьте DDC/CI в его меню.") from exc


async def bluetooth(target=None):
    from winrt.windows.devices.radios import Radio, RadioAccessStatus, RadioKind, RadioState
    states = {RadioState.ON: "включён", RadioState.OFF: "выключен", RadioState.DISABLED: "заблокирован"}
    if target is not None:
        access = await Radio.request_access_async()
        if access != RadioAccessStatus.ALLOWED:
            raise DeviceError("Windows запретила управление Bluetooth. Проверьте разрешения и режим «В самолёте».")
    radios = [r for r in await Radio.get_radios_async() if r.kind == RadioKind.BLUETOOTH]
    if not radios:
        raise DeviceError("Windows не нашла Bluetooth-адаптер. Проверьте его в параметрах ПК.")
    radio = radios[0]
    if target is not None:
        desired = RadioState.ON if target else RadioState.OFF
        if radio.state != desired:
            if await radio.set_state_async(desired) != RadioAccessStatus.ALLOWED:
                raise DeviceError("Windows не разрешила переключить адаптер.")
            for _ in range(10):
                if radio.state == desired:
                    break
                await asyncio.sleep(0.2)
            if radio.state != desired:
                raise DeviceError("Windows приняла запрос. Нажмите «Обновить», чтобы проверить состояние.")
    return f"{radio.name} · " + states.get(radio.state, "состояние неизвестно")


def radio_state(target=None):
    try:
        return asyncio.run(asyncio.wait_for(bluetooth(target), timeout=12))
    except DeviceError:
        raise
    except Exception as exc:
        raise DeviceError("Нет ответа от Bluetooth. Проверьте адаптер и разрешения Windows.") from exc


def shutdown():
    executable = Path(os.environ["SystemRoot"]) / "System32" / "shutdown.exe"
    # No /f: applications with unsaved work can ask Windows to wait.
    result = subprocess.run([str(executable), "/s", "/t", "0"], capture_output=True, timeout=10)
    if result.returncode:
        raise DeviceError("Windows отклонила выключение. Проверьте состояние ПК.")
