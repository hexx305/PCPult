"""One Telegram PC Panel credential per Windows user on this computer."""
TARGET = "TelegramPCPanel/DefaultBot"


def read_token():
    import pywintypes
    import win32cred

    try:
        record = win32cred.CredRead(TARGET, win32cred.CRED_TYPE_GENERIC, 0)
    except pywintypes.error as exc:
        if exc.winerror == 1168:  # ERROR_NOT_FOUND
            return None
        raise OSError("Не удалось прочитать запись пульта в Диспетчере учётных данных Windows.") from None
    try:
        blob = record["CredentialBlob"]
        if isinstance(blob, str):
            return blob
        # CredWrite takes Unicode. CredRead returns the exact Windows WCHAR bytes.
        return blob.decode("utf-16-le") if b"\0" in blob else blob.decode("ascii")
    except (UnicodeError, AttributeError, KeyError):
        raise ValueError("Сохранённая запись пульта повреждена.") from None


def write_token(token, username):
    import pywintypes
    import win32cred

    try:
        win32cred.CredWrite({
            "Type": win32cred.CRED_TYPE_GENERIC,
            "TargetName": TARGET,
            "UserName": "@" + username,
            "CredentialBlob": token,
            "Persist": win32cred.CRED_PERSIST_LOCAL_MACHINE,
        }, 0)
    except (pywintypes.error, TypeError, ValueError):
        raise OSError("Windows не удалось сохранить токен в Диспетчере учётных данных.") from None
