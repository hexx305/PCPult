"""Start the Windows bot under its own process name for per-app VPN rules."""
import filecmp
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile


def main():
    root = Path(__file__).resolve().parent
    scripts = Path(sys.executable).parent
    runtime = Path(sys.base_prefix)
    source = runtime / "python.exe"  # The interpreter itself, not the venv redirector.
    target = scripts / "PCPanel.exe"
    if not target.is_file() or not filecmp.cmp(source, target, shallow=False):
        with tempfile.NamedTemporaryFile(dir=scripts, suffix=".tmp", delete=False) as tmp:
            staging = Path(tmp.name)
        try:
            shutil.copyfile(source, staging)
            os.replace(staging, target)
        finally:
            staging.unlink(missing_ok=True)

    env = os.environ.copy()
    env.pop("__PYVENV_LAUNCHER__", None)
    env["PATH"] = str(runtime) + os.pathsep + env.get("PATH", "")
    subprocess.Popen([str(target), str(root / "desktop.py")], env=env,
                     creationflags=subprocess.CREATE_NO_WINDOW, close_fds=True,
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        pass
    except OSError as exc:
        print(f"Не удалось запустить PCPanel.exe. Закройте старое окно бота и повторите запуск. {exc}")
        sys.exit(1)
