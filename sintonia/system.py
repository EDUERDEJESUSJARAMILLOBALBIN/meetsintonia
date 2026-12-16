"""Lo que cambia entre macOS, Linux y Windows: dónde viven los datos y cómo se abre lo que el panel no dibuja."""
import os
import platform
import secrets
import shutil
import subprocess
import sys
import webbrowser
from pathlib import Path


NAME = 'windows' if sys.platform == 'win32' else 'macos' if sys.platform == 'darwin' else 'linux'
ARCH = 'arm64' if platform.machine().lower() in ('arm64', 'aarch64') else 'x64'
# Con ruta completa: por su nombre, Windows lo buscaría antes en la carpeta desde la que se abrió el panel.
POWERSHELL = str(Path(os.environ.get('SystemRoot') or 'C:/Windows') / 'System32/WindowsPowerShell/v1.0/powershell.exe')
PROMPT = 'Selecciona la carpeta de contexto de Meet Sintonía'


def support_folder(name=NAME, home=None, environ=None):
    """Carpeta de datos de Meet Sintonía: sesiones, modelos de transcripción y ajustes."""
    home = Path(home or Path.home())
    environ = os.environ if environ is None else environ
    if name == 'macos':
        return home / 'Library/Application Support/Sintonia'
    if name == 'windows':
        # Local y no Roaming: los modelos pesan cientos de megas y no deben viajar con el perfil.
        return Path(environ.get('LOCALAPPDATA') or home / 'AppData/Local') / 'Sintonia'
    return Path(environ.get('XDG_DATA_HOME') or home / '.local/share') / 'Sintonia'


SUPPORT = support_folder()


def install_folders(name=NAME, home=None, environ=None):
    """Carpetas donde los instaladores dejan los programas y que pueden faltar en el PATH del panel."""
    home = Path(home or Path.home())
    environ = os.environ if environ is None else environ
    if name == 'windows':
        local = Path(environ.get('LOCALAPPDATA') or home / 'AppData/Local')
        return (home / '.local/bin', local / 'Programs/OpenAI/Codex/bin', local / 'agy/bin',
                local / 'Microsoft/WinGet/Links', home / '.opencode/bin')
    return (home / '.local/bin', home / '.opencode/bin', Path('/opt/homebrew/bin'), Path('/usr/local/bin'),
            Path('/home/linuxbrew/.linuxbrew/bin'))


def find_program(program, name=NAME, which=shutil.which, folders=None):
    """Ruta de un programa instalado, o None.

    En Windows solo vale un `.exe`: un atajo `.cmd` o `.bat` pasa por `cmd.exe`, que volvería a interpretar el
    texto de la pregunta como parte de la orden. Con un `.exe` los argumentos llegan tal cual.
    """
    file = f'{program}.exe' if name == 'windows' else program
    found = which(file)
    # En Windows la búsqueda empieza por la carpeta desde la que se abrió el panel: ahí puede haber un programa ajeno.
    if found and os.path.isabs(found):
        return found
    folders = install_folders(name) if folders is None else folders
    return next((str(folder / file) for folder in folders if (folder / file).is_file()), None)


def open_url(url):
    """Abre una página en el navegador predeterminado."""
    return webbrowser.open(url)


def choose_folder(name=NAME, run=subprocess.run, which=shutil.which):
    """Muestra el selector de carpetas del sistema y devuelve la ruta elegida ('' si se canceló).

    Lanza OSError si el sistema no ofrece un selector: el panel pide entonces escribir la ruta.
    """
    if name == 'macos':
        script = ('try\n'
                  f'POSIX path of (choose folder with prompt "{PROMPT}")\n'
                  'on error number -128\n'
                  'return ""\n'
                  'end try')
        return run(['/usr/bin/osascript', '-e', script], capture_output=True, text=True, timeout=120,
                   check=True).stdout.strip()
    if name == 'windows':
        script = ('Add-Type -AssemblyName System.Windows.Forms; '
                  '[Console]::OutputEncoding = [System.Text.Encoding]::UTF8; '
                  '$dialog = New-Object System.Windows.Forms.FolderBrowserDialog; '
                  f"$dialog.Description = '{PROMPT}'; "
                  "if ($dialog.ShowDialog() -eq 'OK') { $dialog.SelectedPath }")
        return run([POWERSHELL, '-NoProfile', '-STA', '-Command', script], capture_output=True, text=True,
                   encoding='utf-8', timeout=120, check=True).stdout.strip()
    for program, arguments in (('zenity', ['--file-selection', '--directory', f'--title={PROMPT}']),
                               ('kdialog', ['--getexistingdirectory', str(Path.home()), '--title', PROMPT])):
        executable = which(program)
        if executable:
            # Los dos devuelven 1 al cancelar: no es un error.
            return run([executable, *arguments], capture_output=True, text=True, timeout=120).stdout.strip()
    raise OSError('Este sistema no tiene un selector de carpetas (zenity o kdialog).')


# Emuladores de terminal habituales en Linux y cómo recibe cada uno la orden a ejecutar.
TERMINALS = (('x-terminal-emulator', ['-e']), ('gnome-terminal', ['--']), ('konsole', ['-e']),
             ('xfce4-terminal', ['-x']), ('kitty', []), ('alacritty', ['-e']), ('xterm', ['-e']))


def terminal_command(script, name=NAME, which=shutil.which):
    """Orden que abre una ventana de terminal y ejecuta en ella el guion indicado (macOS y Linux)."""
    if name == 'macos':
        # macOS abre los archivos .command en Terminal sin pedir permiso de automatización.
        return ['/usr/bin/open', str(script)]
    for program, prefix in TERMINALS:
        executable = which(program)
        if executable:
            return [executable, *prefix, str(script)]
    raise OSError('No se encontró un emulador de terminal.')


def open_terminal(target, workspace=None, name=NAME):
    """Abre una terminal y vuelve sin esperar a que la persona la cierre.

    En macOS y Linux `target` es el guion a ejecutar. En Windows es la orden completa del agente, que arranca en
    una consola nueva sin pasar por ningún intérprete: los argumentos llegan al programa tal cual.
    """
    if name == 'windows':
        subprocess.Popen(target, cwd=workspace, creationflags=subprocess.CREATE_NEW_CONSOLE)
    elif name == 'macos':
        subprocess.run(terminal_command(target, name), check=True, capture_output=True, timeout=15)
    else:
        # Varios emuladores no vuelven hasta que se cierra la ventana: se dejan en su propia sesión.
        subprocess.Popen(terminal_command(target, name), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True)


def access_key(folder=None):
    """Clave que el panel pide en cada llamada: la crea una vez y la guarda solo para tu usuario.

    Es siempre la misma para que el navegador que ya la tiene siga entrando después de reiniciar el panel.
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
    with open(os.open(file, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), 'w') as handle:
        handle.write(key)
    file.chmod(0o600)
    return key
