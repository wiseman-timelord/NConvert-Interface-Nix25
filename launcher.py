# Script: launcher.py - NConvert-Interface
# Compatible with Python 3.10–3.12 and NixOS 25.11 / Linux
# NixOS/Linux: Gradio 5.49.1 + PyQt6 WebEngine (built-in browser, no fallback)
# ─── Early Init: Read constants.ini & set Qt env BEFORE any Qt imports ─────────
import os
import sys
import configparser

# Read system constants written by the installer
_ini_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "constants.ini")
_config = configparser.ConfigParser()
_config.read(_ini_path, encoding="utf-8")

OS_VERSION = _config.get("system", "os_version", fallback="unknown")
PYTHON_VERSION = _config.get("system", "python_version", fallback="unknown")
WORKING_DIRECTORY = _config.get("system", "working_directory",
                                fallback=os.path.dirname(os.path.abspath(__file__)))

# ─── QtWebEngine GPU Workaround ────────────────────────────────────────────────
# Only ever needed on old Windows (win7/8/8.1) where GPU/OpenGL support is
# limited. On NixOS/Linux the GPU pipeline is left at its default — forcing
# software mode there causes GLES3 context creation errors in Chromium.

# ─── NixOS Qt Library Path (must be set BEFORE process start) ─────────────────
# The dynamic linker reads LD_LIBRARY_PATH once, at process startup, so it
# cannot be set in-process for the Qt imports below. When this script is run
# directly, re-exec it with the installer's qt_lib_path in the environment;
# when imported, the caller is expected to have started with it set.
_qt_libs = _config.get("system", "qt_lib_path", fallback="").strip()
if __name__ == "__main__" and _qt_libs and _qt_libs not in os.environ.get("LD_LIBRARY_PATH", ""):
    _existing = os.environ.get("LD_LIBRARY_PATH", "")
    os.environ["LD_LIBRARY_PATH"] = _qt_libs + (os.pathsep + _existing if _existing else "")
    os.environ["NCI_ORIG_LD_LIBRARY_PATH"] = _existing
    print("Qt library path loaded from data/constants.ini — restarting with it...")
    os.execv(sys.executable,
             [sys.executable, "-u", os.path.abspath(__file__)] + sys.argv[1:])

# ─── Remaining Imports ─────────────────────────────────────────────────────────
print("Starting Imports...")
import time
import gradio as gr
GRADIO_MAJOR = int(gr.__version__.split('.')[0])
from threading import Timer, Thread
import subprocess
import asyncio
import psutil
import socket
from pathlib import Path
import shutil
import json
import platform
import ctypes
import signal
import atexit

# tkinter is optional on NixOS (needs python3Full / tk) — Browse falls back to
# zenity / kdialog, and the folder path can always be typed into the UI textbox
try:
    from tkinter import filedialog
    TKINTER_AVAILABLE = True
except Exception:
    filedialog = None
    TKINTER_AVAILABLE = False

# winsound is Windows-only — Linux uses the terminal bell
try:
    import winsound
except ImportError:
    winsound = None
print("..Imports Completed.")
print("Initializing Program...")
# ─── Global References ──────────────────────────────────────────────────────────
global_demo = None
_shutdown_requested = False
# ─── OS / Path info from constants.ini ──────────────────────────────────────────
print(f"Detected OS: {OS_VERSION}")
print(f"Python: {PYTHON_VERSION}")
print(f"Working Dir: {WORKING_DIRECTORY}")
# ─── Paths & Globals ────────────────────────────────────────────────────────────
workspace_path = os.path.join(WORKING_DIRECTORY, "temp")
DATA_DIR = Path(WORKING_DIRECTORY) / "data"
SETTINGS_FILE = DATA_DIR / "persistent.json"
nconvert_binary = "nconvert.exe" if os.name == "nt" else "nconvert"
nconvert_path = str(DATA_DIR / "NConvert" / nconvert_binary)
allowed_formats = ["JPEG", "PNG", "BMP", "GIF", "TIFF", "AVIF", "WEBP", "ICO", "PSD", "PSPIMAGE"]

# Session defaults
_session = {
    "last_folder": workspace_path,
    "last_from": "PSPIMAGE",
    "last_to": "JPEG",
    "last_delete": False,
    "beep_on_complete": False
}

# Load last session if exists
if SETTINGS_FILE.exists():
    try:
        with SETTINGS_FILE.open("r", encoding="utf-8") as f:
            data = json.load(f)
            candidate = Path(data.get("last_folder", "."))
            if candidate.exists() and candidate.is_dir():
                _session["last_folder"] = str(candidate.resolve())
            _session["last_from"] = data.get("last_from", _session["last_from"])
            _session["last_to"] = data.get("last_to", _session["last_to"])
            _session["last_delete"] = data.get("last_delete", _session["last_delete"])
            _session["beep_on_complete"] = data.get("beep_on_complete", _session["beep_on_complete"])
            print("./data/persistent.json loaded")
    except Exception:
        pass

folder_location = _session["last_folder"]
format_from = _session["last_from"]
format_to = _session["last_to"]
delete_files_after = _session["last_delete"]
beep_on_complete = _session["beep_on_complete"]

# Processing tracking
files_process_done = 0
files_process_total = 0
print("..Initialization Complete.\n")
# ─── Helpers ────────────────────────────────────────────────────────────────────
def child_env():
    """Environment for external programs (nconvert, zenity, kdialog).

    The Qt library path is only for this Python process; system programs that
    inherit it can load mismatched libraries and fail.
    """
    env = os.environ.copy()
    original = env.pop("NCI_ORIG_LD_LIBRARY_PATH", None)
    if original is not None:
        if original:
            env["LD_LIBRARY_PATH"] = original
        else:
            env.pop("LD_LIBRARY_PATH", None)
    return env

def save_last_session():
    try:
        DATA_DIR.mkdir(exist_ok=True)
        SETTINGS_FILE.write_text(
            json.dumps({
                "last_folder": str(Path(folder_location).resolve()),
                "last_from": format_from.upper(),
                "last_to": format_to.upper(),
                "last_delete": bool(delete_files_after),
                "beep_on_complete": bool(beep_on_complete)
            }, indent=2),
            encoding="utf-8"
        )
        print("./data/persistent.json saved")
    except Exception as e:
        print(f"Error saving session: {str(e)}")

def set_folder_location(new_location):
    global folder_location
    if new_location and os.path.exists(new_location):
        folder_location = new_location

def set_beep(value):
    global beep_on_complete
    beep_on_complete = bool(value)

def set_delete_files_after(value):
    global delete_files_after
    delete_files_after = bool(value)

def set_format_from(new_format):
    global format_from
    if new_format:
        format_from = new_format.upper()

def set_format_to(new_format):
    global format_to
    if new_format:
        format_to = new_format.upper()

def find_files_to_convert():
    if not os.path.exists(folder_location):
        return []
    files = []
    ext = f".{format_from.lower()}"
    for root, _, filenames in os.walk(folder_location):
        for fn in filenames:
            if fn.lower().endswith(ext):
                files.append(os.path.join(root, fn))
    return files
# ─── ROBUST EXIT HANDLING ───────────────────────────────────────────────────────
def terminate_process_tree(pid=None):
    """Kill all child processes recursively."""
    if pid is None:
        pid = os.getpid()
    try:
        parent = psutil.Process(pid)
        children = parent.children(recursive=True)
        for child in children:
            try:
                child.terminate()
            except:
                pass
        _, alive = psutil.wait_procs(children, timeout=3)
        for child in alive:
            try:
                child.kill()
            except:
                pass
    except:
        pass

def force_exit_windows():
    """Force exit using Windows API for older Windows versions."""
    try:
        # Use ExitProcess API for clean exit on Windows
        ctypes.windll.kernel32.ExitProcess(0)
    except:
        pass

def graceful_shutdown(exit_code=0):
    """
    Robust cross-platform shutdown handler.
    Works on NixOS/Linux and Windows with multiple fallback strategies.
    exit_code: 0 for a normal Ctrl+C shutdown, non-zero when the launcher
    aborts because the Qt browser could not start.
    """
    global _shutdown_requested, global_demo
    if _shutdown_requested:
        return  # Prevent double execution
    _shutdown_requested = True

    print("\n" + "= "*50)
    print("INITIATING SHUTDOWN SEQUENCE...")
    print("= "*50)

    # Step 1: Save session data
    try:
        save_last_session()
        print("✓ Session saved")
    except Exception as e:
        print(f"! Session save warning: {e}")

    # Step 2: Signal shutdown to prevent new operations
    print("✓ Shutdown flag set")

    # Step 3: Close Gradio interface (async-safe method)
    if global_demo is not None:
        try:
            # Method 1: Try to close the server directly
            if hasattr(global_demo, 'server') and global_demo.server:
                try:
                    global_demo.server.should_exit = True
                    global_demo.server.force_exit = True
                    print("✓ Server exit signaled")
                except:
                    pass

            # Method 2: Close the blocks interface
            try:
                global_demo.close()
                print("✓ Interface closed")
            except Exception as e:
                print(f"! Interface close warning: {e}")

        except Exception as e:
            print(f"! Gradio cleanup warning: {e}")

    # Step 4: Small delay for cleanup
    time.sleep(0.3)

    # Step 5: Terminate child processes
    terminate_process_tree()
    print("✓ Child processes cleaned")

    # Step 6: OS-specific exit strategy
    print("Executing exit...")

    # Strategy A: Windows-specific force exit (most reliable on Win 7/8)
    if os.name == 'nt':
        try:
            force_exit_windows()
        except:
            pass

    # Strategy B: Standard sys.exit (works on most modern systems)
    try:
        sys.exit(exit_code)
    except:
        pass

    # Strategy C: os._exit (harsh but effective)
    try:
        os._exit(exit_code)
    except:
        pass

    # Strategy D: Last resort - kill self
    try:
        os.kill(os.getpid(), signal.SIGTERM)
    except:
        pass

    # Should never reach here, but just in case
    while True:
        time.sleep(1)

# Register cleanup on normal exit
atexit.register(save_last_session)
# ─── Main Conversion (ASYNC STREAMING) ──────────────────────────────────────────
def start_conversion():
    """
    Generator function for async streaming conversion log.
    Yields progress after each file instead of returning at the end.
    Also yields a short status line for the bottom status bar.
    """
    global files_process_done, files_process_total

    if _shutdown_requested:
        yield "Error: Shutdown in progress.", "Shutdown in progress"
        return

    if not os.path.exists(folder_location):
        yield "Error: Invalid folder location.", "Error: Invalid folder"
        return

    files = find_files_to_convert()
    if not files:
        msg = f"No .{format_from.lower()} files found in selected folder."
        yield msg, msg
        return

    files_process_done = 0
    files_process_total = len(files)
    newly_converted = []
    log = [f"Processing {files_process_total} file(s)...\n"]

    # Yield initial status
    yield "\n".join(log), f"Starting conversion of {files_process_total} file(s)..."

    for i, infile in enumerate(files, 1):
        if _shutdown_requested:
            log.append("\n! Shutdown requested, stopping...")
            yield "\n".join(log), "Shutdown requested — stopping"
            break

        outfile = os.path.splitext(infile)[0] + f".{format_to.lower()}"
        infile_abs = os.path.abspath(infile)
        outfile_abs = os.path.abspath(outfile)
        working_dir = os.path.dirname(nconvert_path)

        cmd = [
            nconvert_path,
            "-out", format_to.lower(),
            "-overwrite",
            "-o", outfile_abs,
            infile_abs
        ]

        filename_display = os.path.basename(infile)
        try:
            result = subprocess.run(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                shell=False,
                errors="replace",
                env=child_env(),
                cwd=working_dir,
                timeout=30
            )
            if result.returncode == 0:
                files_process_done += 1
                newly_converted.append(outfile_abs)
                log.append(f"✓ {filename_display} - {format_from.lower()} → {format_to.lower()}")
            else:
                err = (result.stderr.strip() or result.stdout.strip()[-300:]
                       or f"exit code {result.returncode}")
                log.append(f"✗ {filename_display} - FAILED ({err})")
        except subprocess.TimeoutExpired:
            log.append(f"⚠ {filename_display} - TIMEOUT")
        except Exception as e:
            log.append(f"✗ {filename_display} - ERROR: {str(e)}")

        # YIELD AFTER EACH FILE for real-time updates
        progress_info = f"\n[{i}/{files_process_total}] Processing..."
        status_line = f"[{i}/{files_process_total}] {filename_display}"
        yield "\n".join(log) + progress_info, status_line

    # Delete originals if requested
    if delete_files_after and not _shutdown_requested:
        deleted_count = 0
        converted_set = set(newly_converted)
        for orig in files:
            if _shutdown_requested:
                break
            expected = os.path.splitext(orig)[0] + f".{format_to.lower()}"
            # same format in and out: the "original" IS the converted file
            same_file = os.path.exists(expected) and os.path.samefile(orig, expected)
            if os.path.abspath(expected) in converted_set and not same_file:
                try:
                    os.remove(orig)
                    deleted_count += 1
                except Exception as e:
                    log.append(f"Failed to delete {os.path.basename(orig)}: {e}")
        if deleted_count:
            log.append(f"\nDeleted {deleted_count} original file(s)")
            yield "\n".join(log), f"Deleted {deleted_count} original(s)"

    # Summary
    failed = files_process_total - files_process_done
    log.append("\n" + "─" * 40)
    log.append("CONVERSION SUMMARY")
    log.append(f"Total files:      {files_process_total}")
    log.append(f"Successfully:     {files_process_done}")
    log.append(f"Failed:           {failed}")
    log.append("─" * 40)

    if failed == 0 and files_process_done > 0:
        log.insert(1, "All files converted successfully ✓\n")

    # Beep on completion
    if beep_on_complete and files_process_done > 0 and not _shutdown_requested:
        def delayed_beep():
            time.sleep(0.5)
            if os.name == 'nt' and winsound is not None:
                winsound.Beep(1000, 800)
            else:
                print("\a")  # terminal bell on Linux
        Thread(target=delayed_beep, daemon=True).start()

    final_status = f"Done — {files_process_done} ok, {failed} failed"
    yield "\n".join(log), final_status  # FINAL YIELD
# ─── UI ─────────────────────────────────────────────────────────────────────────
def create_interface():
    css = """
    button, .gr-button {
        min-height: 48px !important;
        font-size: 1.05rem !important;
        padding: 0.4rem 0.8rem !important;
    }
    /* Double-height Exit button */
    #exit-btn, #exit-btn button {
        min-height: 96px !important;
        height: 96px !important;
        font-size: 1.25rem !important;
    }
    .gr-row {
        margin-bottom: 0.6rem;
    }
    /* Make the status bar compact */
    #status-bar textarea {
        min-height: 2.2rem !important;
        max-height: 2.2rem !important;
        resize: none !important;
    }
    """
    with gr.Blocks(title="NConvert-Interface", css=css) as demo:
        gr.Markdown("# NConvert-Interface — Image Converter")

        # ─── Main two-column layout ───────────────────────────────────────────
        with gr.Row():
            # LEFT COLUMN — controls
            with gr.Column(scale=1):
                # Row 1: Convert From / Convert To
                with gr.Row():
                    from_dd = gr.Dropdown(
                        choices=allowed_formats,
                        value=format_from,
                        label="Convert From",
                        scale=1
                    )
                    to_dd = gr.Dropdown(
                        choices=allowed_formats,
                        value=format_to,
                        label="Convert To",
                        scale=1
                    )

                # Row 2: Folder Location
                folder_txt = gr.Textbox(
                    label="Folder Location",
                    value=folder_location,
                    placeholder="Select or type folder path...",
                    scale=1
                )

                # Row 3: Delete / Beep toggles (own row)
                with gr.Row():
                    delete_cb = gr.Checkbox(
                        label="Delete originals after",
                        value=delete_files_after,
                        scale=1
                    )
                    beep_cb = gr.Checkbox(
                        label="Beep on completion",
                        value=beep_on_complete,
                        scale=1
                    )

                # Row 4: Browse (left) + Start Conversion (right)
                with gr.Row():
                    browse_btn = gr.Button("Browse", scale=1)
                    convert_btn = gr.Button("Start Conversion", variant="primary", scale=1)

            # RIGHT COLUMN — log only
            with gr.Column(scale=1):
                result_box = gr.Textbox(
                    label="Conversion Log",
                    lines=30,
                    max_lines=30,
                    interactive=False,
                    show_copy_button=True
                )

        # ─── Bottom bar: Status (left/centre) + Exit (far right, double height) ─
        with gr.Row():
            status_box = gr.Textbox(
                label="Status",
                value="Ready",
                interactive=False,
                scale=5,
                elem_id="status-bar"
            )
            exit_btn = gr.Button(
                "Exit",
                variant="stop",
                scale=1,
                elem_id="exit-btn"
            )

        # ─── Event Handlers ─────────────────────────────────────────────────────

        def pick_folder_dialog():
            """Native folder picker: tkinter → zenity → kdialog → None."""
            initial = folder_location if os.path.isdir(folder_location or "") \
                else os.path.expanduser("~")
            if TKINTER_AVAILABLE:
                try:
                    import tkinter as tk
                    root = tk.Tk()
                    root.withdraw()
                    root.attributes("-topmost", True)
                    selection = filedialog.askdirectory(initialdir=initial)
                    root.destroy()
                    if selection:
                        return selection
                except Exception:
                    pass
            for cmd in (
                ["zenity", "--file-selection", "--directory",
                 "--filename", initial.rstrip("/") + "/"],
                ["kdialog", "--getexistingdirectory", initial],
            ):
                if not shutil.which(cmd[0]):
                    continue
                try:
                    result = subprocess.run(
                        cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                        env=child_env()
                    )
                    if result.returncode == 0 and result.stdout.strip():
                        return result.stdout.strip()
                except Exception:
                    pass
            return None

        def browse_folder():
            new_folder = pick_folder_dialog()
            if new_folder:
                set_folder_location(new_folder)
                return os.path.abspath(new_folder), "", "Folder selected"
            if TKINTER_AVAILABLE or shutil.which("zenity") or shutil.which("kdialog"):
                return folder_location, "", "Browse cancelled"
            return folder_location, "", "No folder dialog found — type path"

        def change_folder(new_location):
            set_folder_location(new_location)
            return new_location, "", "Folder updated"

        def handle_exit():
            # Run exit in separate thread to avoid blocking Gradio event loop
            exit_thread = Thread(target=graceful_shutdown, daemon=True)
            exit_thread.start()
            # Return immediately to satisfy Gradio's request
            return "Shutting down... The window will close automatically.", "Shutting down..."

        # ─── Bindings ───────────────────────────────────────────────────────────

        browse_btn.click(
            browse_folder,
            outputs=[folder_txt, result_box, status_box]
        )

        folder_txt.change(
            change_folder,
            inputs=folder_txt,
            outputs=[folder_txt, result_box, status_box]
        )

        from_dd.change(set_format_from, inputs=from_dd)
        to_dd.change(set_format_to, inputs=to_dd)
        delete_cb.change(set_delete_files_after, inputs=delete_cb)
        beep_cb.change(set_beep, inputs=beep_cb)

        convert_btn.click(
            fn=start_conversion,
            outputs=[result_box, status_box],
            show_progress=True  # Shows Gradio's built-in progress indicator
        )

        exit_btn.click(
            fn=handle_exit,
            outputs=[result_box, status_box]
        )

    # Enable queue for async streaming support
    # Gradio 3.x: concurrency_count, Gradio 5.x: default_concurrency_limit
    if GRADIO_MAJOR >= 5:
        demo.queue(max_size=10, default_concurrency_limit=1)
    else:
        demo.queue(max_size=10, concurrency_count=1)

    return demo
# ─── Built-in Qt Browser ───────────────────────────────────────────────────────
def _qt_platform_probe():
    """Check that Qt can initialize a platform plugin (xcb/wayland).

    Runs QGuiApplication in a SUBPROCESS on purpose: a missing/broken
    platform plugin makes Qt call qFatal, which aborts the whole process —
    the probe takes the hit instead of the launcher. Returns True if the
    plugin loaded (it may still fail later if there is no display).
    """
    code = ('from PyQt6.QtGui import QGuiApplication; '
            'app = QGuiApplication(["probe"]); print(app.platformName())')
    try:
        r = subprocess.run([sys.executable, "-c", code],
                           capture_output=True, text=True, timeout=60)
        return r.returncode == 0
    except Exception:
        return False


def _elf_interpreter(path):
    """PT_INTERP string of an ELF executable ('' when not an ELF / no PT_INTERP).

    Reads the program headers directly (no external tools): the launcher
    needs to know whether QtWebEngineProcess was pointed at the Nix dynamic
    linker by the installer, WITHOUT executing the binary.
    """
    try:
        with open(path, 'rb') as f:
            ident = f.read(16)
            if len(ident) < 16 or ident[:4] != b'\x7fELF':
                return ''
            if ident[4] != 2 or ident[5] != 1:  # not ELF64 / not little-endian
                return ''
            f.seek(0x20)                       # e_phoff (u64)
            e_phoff = int.from_bytes(f.read(8), 'little')
            f.seek(0x36)                       # e_phentsize (u16), e_phnum (u16)
            e_phentsize = int.from_bytes(f.read(2), 'little')
            e_phnum = int.from_bytes(f.read(2), 'little')
            if not (0 < e_phnum < 256 and e_phentsize >= 56):
                return ''
            for i in range(e_phnum):
                base = e_phoff + i * e_phentsize
                f.seek(base)
                p_type = int.from_bytes(f.read(4), 'little')
                if p_type != 3:                 # PT_INTERP
                    continue
                f.seek(base + 8)                # p_offset (u64)
                p_offset = int.from_bytes(f.read(8), 'little')
                f.seek(p_offset)
                raw = f.read(512)
                return raw.split(b'\x00', 1)[0].decode('ascii', 'replace')
    except OSError:
        pass
    return ''


def _qt_webengine_process_path():
    """Path of the VENV's QtWebEngineProcess (None when not installed)."""
    candidates = sorted(Path(sys.prefix).glob(
        'lib/python*/site-packages/PyQt6/Qt6/libexec/QtWebEngineProcess'))
    return candidates[0] if candidates else None


def launch_qt_browser(url, title="NConvert-Interface"):
    """
    Launch an embedded Qt WebEngine browser window pointing at the Gradio UI.

    NixOS/Linux: PyQt6 WebEngine (modern Chromium) + Gradio 5.x.
    Returns False if Qt WebEngine cannot start — the launcher then aborts
    with an error report (there is no system-browser fallback).
    """
    # NixOS: qt_lib_path was applied before process start (see the re-exec at
    # the top of this file — the linker only reads LD_LIBRARY_PATH at startup);
    # this check is a safety net for direct/embedded use
    qt_libs = _config.get("system", "qt_lib_path", fallback="").strip()
    if qt_libs and qt_libs not in os.environ.get("LD_LIBRARY_PATH", ""):
        existing = os.environ.get("LD_LIBRARY_PATH", "")
        os.environ["LD_LIBRARY_PATH"] = qt_libs + (os.pathsep + existing if existing else "")
        print("Qt library path loaded from data/constants.ini")

    # ── Try PyQt6 first, then PyQt5 ──
    QT_VERSION = None
    try:
        from PyQt6.QtWidgets import QApplication, QMainWindow, QVBoxLayout, QWidget
        from PyQt6.QtWebEngineWidgets import QWebEngineView
        from PyQt6.QtWebEngineCore import QWebEngineSettings
        from PyQt6.QtCore import QUrl, QTimer
        QT_VERSION = 6
        print("Qt browser: using PyQt6")

        # ── NixOS: QtWebEngineProcess pre-flight ──
        # The wheel's helper executable carries the generic
        # /lib64/ld-linux-x86-64.so.2 interpreter, which on NixOS is a stub
        # that refuses to run foreign binaries (nix.dev/permalink/stub-ld) —
        # the browser then dies with a zygote CHECK / SIGTRAP, killing this
        # whole process. The installer patches the interpreter (Phase 4 of
        # the Qt repair); if the file is still unpatched (e.g. the VENV was
        # refreshed by hand), stop HERE with a clear report instead of the
        # crash. There is no browser fallback.
        proc = _qt_webengine_process_path() if OS_VERSION == 'nixos' else None
        if proc and proc.exists():
            interp = _elf_interpreter(proc)
            if interp and not interp.startswith('/nix/store/'):
                print("! QtWebEngineProcess is not patched for NixOS:")
                print(f"    interpreter: {interp}")
                print("    An unpatched helper hits the NixOS loader stub and")
                print("    crashes the browser with SIGTRAP.")
                print("    → run the installer again (menu 1, Regular Install /")
                print("      Refresh) so it can patch the Qt helper executables.")
                return False
    except ImportError:
        try:
            from PyQt5.QtWidgets import QApplication, QMainWindow, QVBoxLayout, QWidget
            from PyQt5.QtWebEngineWidgets import QWebEngineView, QWebEngineSettings
            from PyQt5.QtCore import QUrl, QTimer
            QT_VERSION = 5
            print("Qt browser: using PyQt5")
        except ImportError:
            print("! PyQt6 WebEngine is not importable — the Qt browser cannot start.")
            return False

    # ── Platform-plugin pre-flight (PyQt6 only) ──
    # A QApplication creation with a broken/missing platform plugin aborts the
    # whole process (qFatal), so probe it in a subprocess first. On Wayland
    # sessions whose wayland plugin cannot load, retry once via XWayland (xcb).
    if QT_VERSION == 6:
        if not _qt_platform_probe():
            os.environ["QT_QPA_PLATFORM"] = "xcb"
            if not _qt_platform_probe():
                print("Qt platform plugin could not be initialized "
                      "(no display or missing system libraries).")
                return False
            print("Qt platform: using xcb (via XWayland)")

    # Prevent conflicts: create QApplication only if one doesn't exist
    app = QApplication.instance()
    if app is None:
        app = QApplication(sys.argv)

    # ── Compatibility helper for WebEngine settings attributes ──
    def _setting_attr(name):
        """Resolve a QWebEngineSettings attribute by name across Qt5/Qt6."""
        if QT_VERSION == 6:
            return getattr(QWebEngineSettings.WebAttribute, name)
        else:
            return getattr(QWebEngineSettings, name)

    class GradioBrowser(QMainWindow):
        def __init__(self, url, title):
            super().__init__()
            self.setWindowTitle(title)
            self.resize(1280, 900)
            self.setMinimumSize(800, 600)

            # Central widget & layout
            central = QWidget()
            self.setCentralWidget(central)
            layout = QVBoxLayout(central)
            layout.setContentsMargins(0, 0, 0, 0)

            # WebEngine view
            self.browser = QWebEngineView()
            layout.addWidget(self.browser)

            # Configure web settings (works on both Qt5 and Qt6)
            settings = self.browser.settings()
            settings.setAttribute(_setting_attr("JavascriptEnabled"), True)
            settings.setAttribute(_setting_attr("LocalStorageEnabled"), True)
            settings.setAttribute(_setting_attr("ScrollAnimatorEnabled"), True)
            settings.setAttribute(_setting_attr("PluginsEnabled"), True)

            # Load the Gradio URL
            self.browser.setUrl(QUrl(url))

            # Update window title from page title
            self.browser.titleChanged.connect(self._on_title_changed)

        def _on_title_changed(self, page_title):
            if page_title:
                self.setWindowTitle(f"{page_title} — NConvert-Interface")

        def closeEvent(self, event):
            """When the Qt window is closed, trigger the graceful shutdown."""
            print("Browser window closed — initiating shutdown...")
            event.accept()
            # Schedule shutdown slightly after the window closes
            QTimer.singleShot(200, self._do_shutdown)

        def _do_shutdown(self):
            QApplication.instance().quit()
            # Trigger the Gradio + process shutdown in a thread
            Thread(target=graceful_shutdown, daemon=True).start()

    window = GradioBrowser(url, title)
    window.show()

    # A Python signal handler cannot run while the C++ event loop blocks in
    # app.exec(); a short QTimer re-enters the interpreter regularly so a
    # pending SIGINT/SIGTERM is delivered within ~200 ms instead of being
    # deferred until the window is closed.
    def _signal_wakeup():
        if _shutdown_requested:
            QApplication.instance().quit()

    wakeup_timer = QTimer()
    wakeup_timer.setInterval(200)
    wakeup_timer.timeout.connect(_signal_wakeup)
    wakeup_timer.start()

    # Run the Qt event loop (blocks until window is closed)
    # app.exec() works on both PyQt5 5.15+ and PyQt6
    app.exec()
    return True
# ─── Launcher ───────────────────────────────────────────────────────────────────
def find_free_port(start=7860, attempts=12):
    for p in range(start, start + attempts):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            if s.connect_ex(("127.0.0.1", p)) != 0:
                return p
    return None

def close_old_gradio(port):
    for proc in psutil.process_iter(['pid', 'name', 'cmdline']):
        try:
            cmd = ' '.join(proc.info['cmdline'] or [])
            if 'gradio' in cmd.lower() and f"port {port}" in cmd:
                proc.terminate()
        except:
            pass

def launch():
    global global_demo
    if sys.version_info < (3, 10):
        print("Python 3.10 or newer required")
        sys.exit(1)

    port = find_free_port()
    if not port:
        print("No free port found in range 7860–7871")
        sys.exit(1)

    close_old_gradio(port)

    gradio_url = f"http://localhost:{port}"
    print(f"Launching interface on {gradio_url}")
    print(f"OS Version: {OS_VERSION}")
    print(f"Gradio: {gr.__version__}")

    demo = create_interface()
    global_demo = demo

    # Setup signal handlers for clean exit on Ctrl+C / SIGTERM
    def signal_handler(sig, frame):
        print("\nSignal received, shutting down...")
        graceful_shutdown()

    try:
        signal.signal(signal.SIGINT, signal_handler)
        signal.signal(signal.SIGTERM, signal_handler)
    except (ValueError, OSError, AttributeError):
        pass  # not in main thread, or unsupported on this platform

    # prevent_thread_lock makes launch() return once the server is accepting
    # connections, so the browser never loads before the server is ready
    demo.launch(
        server_name="127.0.0.1",
        server_port=port,
        share=False,
        inbrowser=False,
        quiet=False,
        prevent_thread_lock=True
    )

    # Launch the built-in Qt browser on the main thread (Qt requires main
    # thread). The Qt browser is a critical component: if it cannot start,
    # the launcher aborts with an error report — there is NO fallback to a
    # system browser.
    qt_started = False
    try:
        qt_started = launch_qt_browser(gradio_url, title="NConvert-Interface")
    except Exception as e:
        print(f"! Qt WebEngine browser failed: {e}")

    if not qt_started:
        print()
        print("=" * 60)
        print("✗ LAUNCH FAILED — ERROR REPORT")
        print("=" * 60)
        print("  The built-in Qt WebEngine browser could not start.")
        print("  Common causes:")
        print("    - system libraries missing → re-run the installer (menu 1,")
        print("      Regular Install / Refresh) so the nix library repair")
        print("      resolves them and stores qt_lib_path in data/constants.ini")
        print("    - no display in this session → run from a graphical terminal")
        print("    - a broken Qt platform plugin (see the messages above)")
        print("  NConvert-Interface does NOT fall back to a system browser.")
        print("  The Gradio server is being shut down now.")
        print("=" * 60)
        graceful_shutdown(1)
        time.sleep(1.5)  # backstop in case the shutdown sequence returns
        sys.exit(1)

if __name__ == "__main__":
    if os.name == 'nt':
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    launch()
