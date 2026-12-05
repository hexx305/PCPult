"""Operations available from the panel. Arguments come from local configuration."""
import asyncio
import json
import os
import subprocess
from pathlib import Path


class DeviceError(Exception):
    pass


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
    return apps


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
