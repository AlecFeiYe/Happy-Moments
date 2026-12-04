"""Create the optional Windows launcher icon using only built-in components."""

from pathlib import Path
import subprocess
import sys


def create_shortcut():
    if sys.platform != "win32":
        return
    folder = Path(__file__).resolve().parent

    def quoted(value):
        return "'" + str(value).replace("'", "''") + "'"

    command = "\n".join([
        "$ErrorActionPreference = 'Stop'",
        "$shell = New-Object -ComObject WScript.Shell",
        f"$shortcut = $shell.CreateShortcut({quoted(folder / '幸福日记.lnk')})",
        f"$shortcut.TargetPath = {quoted(folder / 'run.bat')}",
        f"$shortcut.WorkingDirectory = {quoted(folder)}",
        f"$shortcut.IconLocation = {quoted(str(folder / 'static' / 'app-sunrise-bright.ico') + ',0')}",
        "$shortcut.Description = '幸福日记'",
        "$shortcut.WindowStyle = 7",
        "$shortcut.Save()",
    ])
    subprocess.run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", command],
        check=True, capture_output=True, timeout=20,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )


if __name__ == "__main__":
    try:
        create_shortcut()
    except (OSError, subprocess.SubprocessError) as error:
        print(f"Optional shortcut could not be created: {error}")
        print("You can still use run.bat to start the application.")
