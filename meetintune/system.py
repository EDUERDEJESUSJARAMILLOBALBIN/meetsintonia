"""What changes between macOS, Linux and Windows: where the data lives and how to open what the panel does not draw."""
import os
import platform
import secrets
import shutil
import subprocess
import sys
import webbrowser
from pathlib import Path

from .i18n import N_, t


NAME = 'windows' if sys.platform == 'win32' else 'macos' if sys.platform == 'darwin' else 'linux'
ARCH = 'arm64' if platform.machine().lower() in ('arm64', 'aarch64') else 'x64'
# With the full path: by its name, Windows would look for it first in the folder the panel was opened from.
POWERSHELL = str(Path(os.environ.get('SystemRoot') or 'C:/Windows') / 'System32/WindowsPowerShell/v1.0/powershell.exe')
PROMPT = N_('Select the context folder for Meet in Tune')


def powershell_environment(environ=None):
    """The environment for Windows PowerShell 5.1 without the module path of PowerShell 7.

    Started from PowerShell 7, the panel inherits its PSModulePath, and 5.1 then loads the modules of 7 and fails on
    commands as basic as Add-Type, Expand-Archive or Get-FileHash. Without the variable, 5.1 uses its own.
    """
    environ = dict(os.environ if environ is None else environ)
    for key in [key for key in environ if key.upper() == 'PSMODULEPATH']:
        del environ[key]
    return environ


PREVIOUS = 'Sintonia'  # The data folder before the project was renamed.


def support_folder(name=NAME, home=None, environ=None):
    """Data folder of Meet in Tune: sessions, transcription models and settings.

    Whoever already has the folder with the previous name keeps using it: their sessions and models stay where they are.
    """
    home = Path(home or Path.home())
    environ = os.environ if environ is None else environ
    if name == 'macos':
        base = home / 'Library/Application Support'
    elif name == 'windows':
        # Local and not Roaming: the models weigh hundreds of megabytes and must not travel with the profile.
        base = Path(environ.get('LOCALAPPDATA') or home / 'AppData/Local')
    else:
        base = Path(environ.get('XDG_DATA_HOME') or home / '.local/share')
    return base / PREVIOUS if (base / PREVIOUS).is_dir() else base / 'MeetInTune'


SUPPORT = support_folder()


def install_folders(name=NAME, home=None, environ=None):
    """Folders where installers leave the programs and that may be missing from the PATH of the panel."""
    home = Path(home or Path.home())
    environ = os.environ if environ is None else environ
    if name == 'windows':
        local = Path(environ.get('LOCALAPPDATA') or home / 'AppData/Local')
        return (home / '.local/bin', local / 'Programs/OpenAI/Codex/bin', local / 'agy/bin',
                local / 'Microsoft/WinGet/Links', Path(environ.get('ProgramFiles') or 'C:/Program Files') / 'WinGet/Links',
                home / '.opencode/bin')
    return (home / '.local/bin', home / '.opencode/bin', Path('/opt/homebrew/bin'), Path('/usr/local/bin'),
            Path('/home/linuxbrew/.linuxbrew/bin'))


def saved_path(name=NAME, read=None):
    """Folders of the PATH that Windows keeps in the registry, absolute ones only.

    An installer that adds its folder there (an MSI such as the one of Copilot, winget, Codex) changes only the PATH
    of the terminals opened afterwards, not that of the panel. Reading it again finds the program without restarting.
    """
    if name != 'windows':
        return ()
    if read is None:
        read = read_registry_path
    folders = []
    for value in read():
        for entry in os.path.expandvars(value or '').split(';'):
            entry = entry.strip().strip('"')
            if entry and os.path.isabs(entry):
                folders.append(Path(entry))
    return tuple(folders)


def read_registry_path():
    """The PATH of the user and that of the computer, as the registry holds them."""
    try:
        import winreg
    except ImportError:
        return []
    values = []
    for root, key in ((winreg.HKEY_CURRENT_USER, 'Environment'),
                      (winreg.HKEY_LOCAL_MACHINE, r'SYSTEM\CurrentControlSet\Control\Session Manager\Environment')):
        try:
            with winreg.OpenKey(root, key) as opened:
                values.append(str(winreg.QueryValueEx(opened, 'Path')[0]))
        except OSError:
            continue
    return values


def find_program(program, name=NAME, which=shutil.which, folders=None):
    """Path of an installed program, or None.

    On Windows only an `.exe` counts: a `.cmd` or `.bat` shim goes through `cmd.exe`, which would interpret the
    text of the question again as part of the command. With an `.exe` the arguments arrive as they are.
    """
    file = f'{program}.exe' if name == 'windows' else program
    found = which(file)
    # On Windows the search starts in the folder the panel was opened from: someone else's program may be there.
    if found and os.path.isabs(found):
        return found
    folders = (*install_folders(name), *saved_path(name)) if folders is None else folders
    return next((str(folder / file) for folder in folders if (folder / file).is_file()), None)


def open_url(url):
    """Opens a page in the default browser."""
    return webbrowser.open(url)


def choose_folder(name=NAME, run=subprocess.run, which=shutil.which):
    """Shows the folder picker of the system and returns the chosen path ('' if it was cancelled).

    Raises OSError if the system offers no picker: the panel then asks to type the path.
    """
    prompt = t(PROMPT)
    if name == 'macos':
        script = ('try\n'
                  f'POSIX path of (choose folder with prompt "{prompt}")\n'
                  'on error number -128\n'
                  'return ""\n'
                  'end try')
        return run(['/usr/bin/osascript', '-e', script], capture_output=True, text=True, timeout=120,
                   check=True).stdout.strip()
    if name == 'windows':
        script = ('Add-Type -AssemblyName System.Windows.Forms; '
                  '[Console]::OutputEncoding = [System.Text.Encoding]::UTF8; '
                  '$dialog = New-Object System.Windows.Forms.FolderBrowserDialog; '
                  f"$dialog.Description = '{prompt}'; "
                  "if ($dialog.ShowDialog() -eq 'OK') { $dialog.SelectedPath }")
        return run([POWERSHELL, '-NoProfile', '-STA', '-Command', script], capture_output=True, text=True,
                   encoding='utf-8', timeout=120, check=True, env=powershell_environment()).stdout.strip()
    for program, arguments in (('zenity', ['--file-selection', '--directory', f'--title={prompt}']),
                               ('kdialog', ['--getexistingdirectory', str(Path.home()), '--title', prompt])):
        executable = which(program)
        if executable:
            # Both return 1 on cancel: it is not an error.
            return run([executable, *arguments], capture_output=True, text=True, timeout=120).stdout.strip()
    # Nobody reads this one: the server answers with its own message.
    raise OSError('This system has no folder picker (zenity or kdialog).')


# Common terminal emulators on Linux and how each one takes the command to run.
TERMINALS = (('x-terminal-emulator', ['-e']), ('gnome-terminal', ['--']), ('konsole', ['-e']),
             ('xfce4-terminal', ['-x']), ('kitty', []), ('alacritty', ['-e']), ('xterm', ['-e']))


def terminal_command(script, name=NAME, which=shutil.which):
    """Command that opens a terminal window and runs the given script in it (macOS and Linux)."""
    if name == 'macos':
        # macOS opens .command files in Terminal without asking for automation permission.
        return ['/usr/bin/open', str(script)]
    for program, prefix in TERMINALS:
        executable = which(program)
        if executable:
            return [executable, *prefix, str(script)]
    raise OSError('No terminal emulator was found.')


def open_terminal(target, workspace=None, name=NAME):
    """Opens a terminal and returns without waiting for the person to close it.

    On macOS and Linux `target` is the script to run. On Windows it is the full command of the agent, which starts
    in a new console without going through any shell: the arguments reach the program as they are.
    """
    if name == 'windows':
        subprocess.Popen(target, cwd=workspace, creationflags=subprocess.CREATE_NEW_CONSOLE)
    elif name == 'macos':
        subprocess.run(terminal_command(target, name), check=True, capture_output=True, timeout=15)
    else:
        # Several emulators do not return until the window closes: they are left in their own session.
        subprocess.Popen(terminal_command(target, name), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True)


def access_key(folder=None):
    """Key the panel asks for on every call: it is created once and stored for your user only.

    It is always the same so the browser that already has it keeps getting in after the panel restarts.
    """
    folder = SUPPORT if folder is None else folder
    file = folder / 'access-key'
    try:
        key = file.read_text().strip()
        if len(key) >= 32:
            return key
    except OSError:
        pass
    key = secrets.token_urlsafe(32)
    folder.mkdir(parents=True, exist_ok=True)
    if folder == SUPPORT:
        folder.chmod(0o700)  # It will hold the key and the questions of the meetings: closed from the first start.
    with open(os.open(file, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), 'w') as handle:
        handle.write(key)
    file.chmod(0o600)
    return key
