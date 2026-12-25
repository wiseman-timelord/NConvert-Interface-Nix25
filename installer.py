# script: installer.py
"""
NConvert-Interface Installer (NixOS / Linux edition)
Handles all installation requirements for NConvert-Interface application
"""
import os
import sys
import subprocess
import platform
import zipfile
import tarfile
import shutil
import urllib.request
import urllib.error
from pathlib import Path
import tempfile
import time
import json
import re
import configparser

# Global Constants
NCONVERT_URLS = {  # Download URLs for NConvert (Linux builds)
    'x64': 'https://download.xnview.com/NConvert-linux64.tgz',  # current release
    'x32': 'https://download.xnview.com/NConvert-linux.tgz'     # legacy 32-bit build
}

# Base application packages (direct dependencies only — NOT Gradio transitive deps)
# Gradio pulls in its own dependency tree; pinning those causes version conflicts
INSTALL_PACKAGES_BASE = [
    "psutil>=5.9.0",
    "pandas>=2.0.0",
    "numpy>=1.24.0,<2",
    "pillow>=10.0.0",
]

# Gradio version for NixOS / Linux (Qt6 WebEngine provides a modern Chromium)
GRADIO_LINUX = "gradio==5.49.1"

# PyQt6 packages — Qt6 wheels run on Linux x86_64 (Python 3.10–3.12)
INSTALL_PACKAGES_PYQT6 = [
    "PyQt6>=6.5.0",
    "PyQt6-WebEngine>=6.5.0",
]

# Critical packages for verification (subset of installed packages)
CRITICAL_PACKAGES_BASE = ['gradio', 'psutil']

PACKAGE_IMPORT_MAP = {  # Map package names to import names for verification
    'gradio': 'gradio',
    'psutil': 'psutil',
    'PyQt6-WebEngine': 'PyQt6.QtWebEngineWidgets',
}

MIN_PYTHON_VERSION = (3, 10)  # Minimum required Python version (Gradio 5.x needs 3.10+)
MAX_PYTHON_VERSION = (3, 12)  # Maximum (numpy<2 pin has no 3.13 wheels)
SEPARATOR_LENGTH = 79
HEADER_CHAR = "="
SEPARATOR_CHAR = "-"
MAX_RETRIES = 4           # slightly more forgiving
RETRY_DELAY = 4           # give server/network more time to recover

# NixOS: map a missing shared library prefix to candidate nixpkgs attributes.
# All matching prefixes are collected (longest first), and a directory only
# counts if it really contains the missing file — mesa alone does NOT provide
# libgbm.so.1 on NixOS 25.11 (it uses the separate 'libgbm' package).
NIX_LIB_PACKAGES = {
    # nconvert binary (libstdc++ etc.)
    'libstdc++': ['stdenv.cc.cc.lib'],
    'libgcc_s': ['stdenv.cc.cc.lib'],
    'libc.so': ['glibc'],
    'libm.so': ['glibc'],
    # PyQt6-Qt6 wheels — X11 / GL / Chromium runtime libraries
    'libXinerama': ['xorg.libXinerama'],
    'libXScrnSaver': ['xorg.libXScrnSaver'],
    'libXss': ['xorg.libXScrnSaver'],
    'libXcomposite': ['xorg.libXcomposite'],
    'libXcursor': ['xorg.libXcursor'],
    'libXdamage': ['xorg.libXdamage'],
    'libXrender': ['xorg.libXrender'],
    'libXrandr': ['xorg.libXrandr'],
    'libXfixes': ['xorg.libXfixes'],
    'libXtst': ['xorg.libXtst'],
    'libXext': ['xorg.libXext'],
    'libX11': ['xorg.libX11'],
    'libXi': ['xorg.libXi'],
    'libICE': ['xorg.libICE'],
    'libSM': ['xorg.libSM'],
    'libxkbfile': ['xorg.libxkbfile', 'libxkbfile'],
    'libxshmfence': ['xorg.libxshmfence', 'libxshmfence'],
    # nixpkgs 25.11: top-level libxcb-* attrs (xorg.xcbutil* are dashless aliases)
    'libxcb-cursor': ['libxcb-cursor', 'xorg.xcbutilcursor'],
    'libxcb-icccm': ['libxcb-wm', 'xorg.xcbutilwm'],
    'libxcb-image': ['libxcb-image', 'xorg.xcbutilimage'],
    'libxcb-keysyms': ['libxcb-keysyms', 'xorg.xcbutilkeysyms'],
    'libxcb-render-util': ['libxcb-render-util', 'xorg.xcbutilrenderutil'],
    'libxcb-util': ['libxcb-util', 'xorg.xcbutil'],
    'libxcb': ['xorg.libxcb'],
    'libxkbcommon': ['libxkbcommon'],
    'libGL': ['libGL'],
    'libEGL': ['libglvnd', 'libGL'],
    'libgbm': ['libgbm', 'mesa'],
    'libdrm': ['libdrm'],
    # fontconfig has a separate lib output on 25.11 (out only holds the config)
    'libfontconfig': ['fontconfig.lib', 'fontconfig'],
    'libfreetype': ['freetype'],
    'libexpat': ['expat'],
    'libdbus': ['dbus.lib'],
    # glib's library is in the out output; request it explicitly so a
    # 'bin'-defaulted resolution cannot satisfy the file check
    'libglib': ['glib.out', 'glib'],
    # gthread is loaded by Qt6Core/Qt6Gui — normally covered by glib.out's
    # directory, but map it by name so the repair loop can resolve it too
    'libgthread': ['glib.out', 'glib'],
    # PyQt6-Qt6 6.12 wheel chain (verified against the real 6.12.1/6.140.1
    # wheels): libQt6Core.so.6 links zstd directly, libQt6Network.so.6 links
    # brotli and gssapi. Output layouts verified on nixos-25.11: zstd's libs
    # are in 'out' (default output is 'bin'!), brotli's and krb5's are in a
    # dedicated 'lib' output — hence the explicit .out/.lib requests.
    'libzstd': ['zstd.out', 'zstd'],
    'libbrotlidec': ['brotli.lib', 'brotli'],
    'libbrotlicommon': ['brotli.lib', 'brotli'],
    'libgssapi_krb5': ['krb5.lib', 'krb5'],
    'libnssutil': ['nss'],
    'libnss3': ['nss'],
    'libsmime': ['nss'],
    'libnspr4': ['nspr'],
    'libasound': ['alsa-lib'],
    'libz.so': ['zlib'],
    # systemdLibs = systemd built libs-only (libudev.so.1, libsystemd.so.0)
    'libudev': ['systemdLibs', 'systemd', 'libudev-zero'],
    'libwayland': ['wayland'],
}

# NixOS: system libraries the PyQt6-Qt6 wheels need (import chain of
# Qt6WebEngineCore plus the xcb/wayland platform plugins), resolved up front
# in as few nix invocations as possible (all binary-cache hits)
QT_NIX_LIBS = [
    'stdenv.cc.cc.lib', 'xorg.libX11', 'xorg.libXext', 'xorg.libXrender',
    'xorg.libXtst', 'xorg.libXi', 'xorg.libXrandr', 'xorg.libXcomposite',
    'xorg.libXdamage', 'xorg.libXfixes', 'xorg.libXcursor', 'xorg.libXinerama',
    'xorg.libXScrnSaver', 'xorg.libICE', 'xorg.libSM', 'xorg.libxcb',
    'xorg.libxkbfile', 'xorg.libxshmfence',
    'libxkbcommon', 'libGL', 'libglvnd', 'libdrm', 'mesa', 'libgbm',
    'fontconfig.lib', 'freetype', 'expat', 'glib.out', 'dbus.lib', 'nspr',
    'nss',
    'alsa-lib', 'zlib', 'wayland', 'systemdLibs',
    'libxcb-cursor', 'libxcb-wm', 'libxcb-util', 'libxcb-image',
    'libxcb-keysyms', 'libxcb-render-util',
    # Qt 6.12 wheels: Qt6Core/Qt6Network dependencies (see NIX_LIB_PACKAGES)
    'zstd.out', 'brotli.lib', 'krb5.lib',
]

# Default settings for persistent.json
DEFAULT_SESSION = {
    "last_folder": str(Path(__file__).parent.resolve() / "temp"),
    "last_from": "PSPIMAGE",
    "last_to": "JPEG",
    "last_delete": False,
    "beep_on_complete": False
}

class NConvertInstaller:
    def __init__(self):
        self.script_dir = Path(__file__).parent.absolute()
        self.data_dir = self.script_dir / "data"
        self.nconvert_dir = self.data_dir / "NConvert"
        self.nconvert_bin = self.nconvert_dir / "nconvert"
        self.session_file = self.data_dir / "persistent.json"
        self.constants_file = self.data_dir / "constants.ini"
        self.workspace_dir = self.script_dir / "temp"
        self.venv_dir = self.script_dir / "VENV"
        self.venv_python = self.venv_dir / "bin" / "python"

        # Detect OS and build conditional package/verification lists
        self.os_version = self._detect_os_version()
        self.is_nixos = self.os_version == 'nixos'
        self.pyqt6_supported = self.os_version in ('nixos', 'linux')
        self.gradio_version = GRADIO_LINUX
        self.pyqt_packages = INSTALL_PACKAGES_PYQT6 if self.pyqt6_supported else []
        self.critical_packages = self._build_critical_packages()

        # NixOS library resolution state (caches + failure memory so the repair
        # loops never spin on the same unresolvable library)
        self._nix_attr_cache = {}   # attr -> printed /nix/store paths
        self._nix_attr_errors = {}  # attr -> first stderr lines of a failed nix call
        self._qt_repair_diag = []   # lines describing why the Qt repair failed
        self._failed_components = []  # (component, reason) for the error report
        self._unresolved_libs = set()

    @staticmethod
    def _detect_os_version():
        """Detect OS for compatibility decisions: nixos, linux or other."""
        if platform.system() != 'Linux':
            return 'other'
        try:
            if Path('/etc/NIXOS').exists() or Path('/run/current-system').exists():
                return 'nixos'
            release = Path('/etc/os-release').read_text(encoding='utf-8')
            if 'ID=nixos' in release or 'NAME="NixOS"' in release:
                return 'nixos'
        except Exception:
            pass
        return 'linux'

    def _os_display_name(self):
        """Pretty OS name for install logs, e.g. 'NixOS 25.11 (nixos)'."""
        try:
            for line in Path('/etc/os-release').read_text(encoding='utf-8').splitlines():
                if line.startswith('PRETTY_NAME='):
                    pretty = line.split('=', 1)[1].strip().strip('"')
                    return f"{pretty} ({self.os_version})"
        except Exception:
            pass
        return self.os_version

    def _check_supported_os(self):
        """This build targets NixOS / Linux only."""
        if self.os_version not in ('nixos', 'linux'):
            self.print_status(
                f"Unsupported OS: {platform.system()} — this build targets NixOS/Linux",
                success=False
            )
            return False
        return True

    def _build_critical_packages(self):
        """Build the verification list: base + Qt WebEngine."""
        packages = list(CRITICAL_PACKAGES_BASE)
        if self.pyqt6_supported:
            packages.append('PyQt6-WebEngine')
        return packages

    def clear_screen(self):
        os.system('clear')

    def print_header(self, title, char=None, length=None):
        char = char or HEADER_CHAR
        length = length or SEPARATOR_LENGTH
        separator = char * length
        print(f"{separator}")
        print(f"    {title}")
        print(f"{separator}\n")

    def print_separator(self, char=None, length=None):
        char = char or SEPARATOR_CHAR
        length = length or SEPARATOR_LENGTH
        print(char * length)

    def print_status(self, message, success=True):
        symbol = "✓" if success else "✗"
        print(f"{symbol} {message}")

    def check_python_version(self):
        current_version = sys.version_info[:2]
        if current_version < MIN_PYTHON_VERSION or current_version > MAX_PYTHON_VERSION:
            self.print_status(
                f"Python {MIN_PYTHON_VERSION[0]}.{MIN_PYTHON_VERSION[1]}"
                f"-{MAX_PYTHON_VERSION[0]}.{MAX_PYTHON_VERSION[1]} required, "
                f"found {current_version[0]}.{current_version[1]}",
                success=False
            )
            print("  (NixOS: install python312 — e.g. environment.systemPackages = [ python312 ];)")
            return False
        self.print_status(f"Python {current_version[0]}.{current_version[1]} detected")
        return True

    def detect_architecture(self):
        """Auto-detect system architecture and return 'x64' or 'x32'."""
        machine = platform.machine().lower()
        architecture = platform.architecture()[0]

        if machine in ['amd64', 'x86_64'] or architecture == '64bit':
            detected = 'x64'
        elif machine in ['i386', 'i686', 'x86'] or architecture == '32bit':
            detected = 'x32'
        else:
            detected = 'x64'  # default assumption

        arch_label = "64-bit" if detected == 'x64' else "32-bit"
        print(f"Detected architecture: {arch_label} ({detected}) "
              f"[machine={machine}, platform.architecture={architecture}]")
        return detected

    def create_workspace(self):
        try:
            self.workspace_dir.mkdir(exist_ok=True)
            self.print_status(f"Workspace directory ready: {self.workspace_dir}")
            return True
        except Exception as e:
            self.print_status(f"Failed to create workspace directory: {e}", success=False)
            return False

    def create_venv(self):
        """Create a virtual environment at ./VENV/ using system Python."""
        if self.venv_python.exists():
            self.print_status("Virtual environment already exists at ./VENV/")
            return True

        print(f"Creating virtual environment at ./VENV/...")
        print(f"  Using system Python: {sys.executable}")
        try:
            result = subprocess.run(
                [sys.executable, '-m', 'venv', str(self.venv_dir)],
                capture_output=True, text=True
            )
            if result.returncode != 0:
                self.print_status("Failed to create virtual environment", success=False)
                if result.stderr:
                    print(result.stderr.strip())
                return False

            if not self.venv_python.exists():
                self.print_status("venv created but bin/python not found inside", success=False)
                return False

            self.print_status("Virtual environment created at ./VENV/")
            return True
        except Exception as e:
            self.print_status(f"Failed to create virtual environment: {e}", success=False)
            return False

    def purge_venv(self):
        """Remove the entire ./VENV/ directory for a clean install."""
        if self.venv_dir.exists():
            print(f"Purging virtual environment: {self.venv_dir}")
            try:
                shutil.rmtree(self.venv_dir)
                self.print_status("Virtual environment removed")
            except Exception as e:
                self.print_status(f"Failed to remove virtual environment: {e}", success=False)
                return False
        else:
            print("Virtual environment does not exist, nothing to purge.")
        return True

    def download_file(self, url, destination):
        retry_count = 0
        local_size = 0

        if destination.exists():
            local_size = destination.stat().st_size
            if local_size > 0:
                print(f"Found partial download ({local_size / (1024*1024):.1f} MB) → will attempt to resume")
            else:
                # empty leftover file from a failed attempt — start fresh
                destination.unlink(missing_ok=True)
                local_size = 0

        while retry_count < MAX_RETRIES:
            try:
                req = urllib.request.Request(url)
                if local_size > 0:
                    req.add_header("Range", f"bytes={local_size}-")

                attempt_type = "Resuming" if local_size > 0 else "Starting"
                print(f"\nDownload attempt {retry_count + 1}/{MAX_RETRIES} - {attempt_type} download...")

                with urllib.request.urlopen(req, timeout=30) as response:
                    total_size = int(response.getheader('Content-Length', 0)) + local_size
                    mode = 'ab' if local_size > 0 else 'wb'

                    with open(destination, mode) as f:
                        downloaded_bytes = local_size
                        while True:
                            chunk = response.read(8192)
                            if not chunk:
                                break
                            f.write(chunk)
                            downloaded_bytes += len(chunk)

                            if total_size > 0:
                                percent = (downloaded_bytes * 100) // total_size
                                mb_downloaded = downloaded_bytes / (1024 * 1024)
                                print(f"\rProgress: {percent:3d}%  ({mb_downloaded:6.1f}/{total_size/(1024*1024):.1f} MB)", end='')
                            else:
                                print(f"\rDownloaded: {downloaded_bytes/(1024*1024):.1f} MB", end='')

                    print()  # final newline

                    # Final size check
                    final_size = destination.stat().st_size
                    if total_size > 0 and final_size != total_size:
                        print(f"\nIncomplete download detected ({final_size} / {total_size} bytes)")
                        raise ConnectionError("Download incomplete")

                    print("Download completed successfully ✓")
                    return True

            except Exception as e:
                print(f"\nDownload failed: {str(e)}")
                retry_count += 1

                if retry_count < MAX_RETRIES:
                    # Do NOT delete partial file when retrying - we want to resume
                    print(f"Retrying in {RETRY_DELAY} seconds... (attempt {retry_count + 1}/{MAX_RETRIES})")
                    time.sleep(RETRY_DELAY)
                    # Update local_size for next resume attempt
                    if destination.exists():
                        local_size = destination.stat().st_size
                else:
                    # Only on final failure do we clean up
                    print("Maximum retries reached. Cleaning up partial file...")
                    destination.unlink(missing_ok=True)
                    return False

        return False

    def extract_archive(self, archive_path, extract_to):
        """Extract the NConvert archive (.tgz on Linux, .zip kept as fallback)."""
        try:
            print(f"Extracting: {archive_path.name}")
            if archive_path.name.lower().endswith(('.tgz', '.tar.gz', '.tar')):
                with tarfile.open(archive_path, 'r:*') as tar_ref:
                    try:
                        tar_ref.extractall(extract_to, filter='data')
                    except TypeError:  # Python < 3.11.4 has no filter= kwarg
                        tar_ref.extractall(extract_to)
            else:
                with zipfile.ZipFile(archive_path, 'r') as zip_ref:
                    if zip_ref.testzip() is not None:
                        self.print_status("Corrupted ZIP file", success=False)
                        return False
                    zip_ref.extractall(extract_to)
            self.print_status("Extraction completed")
            return True
        except Exception as e:
            self.print_status(f"Extraction error: {e}", success=False)
            return False

    def move_nconvert_files(self, source_dir):
        """Move NConvert files into ./data/NConvert/"""
        # Archives ship a top-level NConvert/ folder; fall back to a flat layout
        nconvert_extracted = source_dir / "NConvert"
        if not nconvert_extracted.exists():
            nconvert_extracted = source_dir
        if not (nconvert_extracted / "nconvert").exists():
            self.print_status("nconvert binary not found in extracted files", success=False)
            return False
        try:
            # Ensure target directory exists
            self.nconvert_dir.mkdir(parents=True, exist_ok=True)

            moved_count = 0
            for item in nconvert_extracted.iterdir():
                destination = self.nconvert_dir / item.name
                if destination.exists():
                    if destination.is_file():
                        destination.unlink()
                    else:
                        shutil.rmtree(destination)
                shutil.move(str(item), str(destination))
                moved_count += 1
                print(f"Moved: {item.name}")
            if (source_dir / "NConvert").exists():
                (source_dir / "NConvert").rmdir()
            # Linux: the binary must carry the executable bit
            self.nconvert_bin.chmod(0o755)
            self.print_status(f"Moved {moved_count} items to ./data/NConvert/")
            return True
        except Exception as e:
            self.print_status(f"Error moving files: {e}", success=False)
            return False

    # ─── NixOS ELF Support ──────────────────────────────────────────────────────
    # NixOS has no /lib64/ld-linux-x86-64.so.2 and no global library path, so a
    # prebuilt foreign binary (nconvert) will not run until its ELF interpreter
    # and rpath are pointed at the Nix store. This is done with patchelf.

    def _run_cmd(self, cmd, timeout=120):
        """Run a command, return (returncode, stdout, stderr). Never raises."""
        try:
            result = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
            return result.returncode, result.stdout, result.stderr
        except subprocess.TimeoutExpired:
            return 124, '', f'Command timed out: {" ".join(cmd[:4])}'
        except Exception as e:
            return 1, '', str(e)

    def _get_patchelf_runner(self):
        """Return a callable f(args) -> (rc, stdout, stderr) that runs patchelf.

        Search order: patchelf on PATH, then patchelf from nixpkgs
        (downloaded on first use).
        """
        runners = []
        exe = shutil.which('patchelf')
        if exe:
            runners.append(('patchelf (PATH)', lambda args: self._run_cmd([exe] + args)))
        if not exe:
            for store_path in self._nix_attr_store_paths('patchelf'):
                nix_exe = os.path.join(store_path, 'bin', 'patchelf')
                if os.path.exists(nix_exe):
                    runners.append(('patchelf from nixpkgs',
                                    lambda args, p=nix_exe: self._run_cmd([p] + args)))
                    break
        for label, runner in runners:
            rc, out, _ = runner(['--version'])
            if rc == 0 and 'patchelf' in (out or '').lower():
                if 'PATH' not in label:
                    print(f"  Using patchelf via {label}")
                return runner
        return None

    def _get_dynamic_linker(self, patchelf):
        """ELF interpreter path of a known-good host binary (NixOS: sys.executable)."""
        for host in (sys.executable, '/run/current-system/sw/bin/sh', '/bin/sh', '/usr/bin/env'):
            if not host or not Path(host).exists():
                continue
            rc, out, _ = patchelf(['--print-interpreter', host])
            lines = (out or '').strip().splitlines()
            linker = lines[0].strip() if lines else ''
            if rc == 0 and linker and Path(linker).exists():
                print(f"  Dynamic linker: {linker}")
                return linker
        return None

    def _try_run_nconvert(self, lib_dirs=None):
        """Run nconvert once. Returns (ran_ok, output).

        "No Python exception" is not enough: NixOS answers a foreign binary
        with a stub loader that starts fine, prints a refusal and exits 127.
        """
        env = dict(os.environ)
        env.pop('LD_LIBRARY_PATH', None)  # the launcher runs it without one
        if lib_dirs:
            env['LD_LIBRARY_PATH'] = ':'.join(lib_dirs)
        try:
            r = subprocess.run([str(self.nconvert_bin)], capture_output=True,
                               text=True, errors='replace', env=env, timeout=20)
        except Exception as e:
            return False, str(e)
        out = (r.stderr or '') + (r.stdout or '')
        failed = (r.returncode < 0 or r.returncode in (126, 127)
                  or 'Could not start dynamically linked executable' in out
                  or 'cannot open shared object file' in out)
        return not failed, out

    def nconvert_smoke_test(self):
        """True if the nconvert binary actually executes."""
        return self._try_run_nconvert()[0]

    def _patch_nconvert_plugins(self, patchelf, linker):
        """Give nconvert's codec plugins an rpath for libraries they miss.

        Plugins are loaded at run time and do not inherit the executable's
        rpath, so a format can fail while nconvert itself runs. Problems here
        are reported but do not fail the install.
        """
        host = self._lib_dirs_from_host_binaries()
        for plugin in sorted(self.nconvert_dir.rglob('*.so*')):
            if not plugin.is_file() or plugin.is_symlink():
                continue
            _, out, _ = self._run_cmd(['ldd', str(plugin)], timeout=30)
            missing = [l.split('=>')[0].strip() for l in (out or '').splitlines()
                       if '=>' in l and 'not found' in l]
            if not missing:
                continue
            dirs = [str(Path(linker).parent), str(plugin.parent),
                    str(self.nconvert_dir)]
            for lib in missing:
                if any((Path(d) / lib).exists() for d in dirs):
                    continue
                found = host.get(lib) or self._nix_resolve_lib_dir(
                    lib, self._nix_candidate_attrs(lib)
                    or self._nix_fallback_attrs(lib))
                if found:
                    dirs.append(found)
                else:
                    print(f"  ! Plugin {plugin.name}: {lib} not found "
                          f"(that format may not work)")
            rc, _, err = patchelf(['--set-rpath', ':'.join(dict.fromkeys(dirs)),
                                   str(plugin)])
            if rc == 0:
                print(f"  Plugin patched: {plugin.name}")
            else:
                print(f"  ! Could not patch {plugin.name}: {(err or '').strip()[:120]}")

    def _lib_dirs_from_host_binaries(self):
        """Map library name → lib dir by resolving ldd on python + VENV binaries."""
        lib_dirs = {}
        candidates = []
        for host in (sys.executable, self.venv_python):
            if host and Path(host).exists():
                candidates.append(Path(host))
        if self.venv_dir.exists():
            # numpy/pillow wheels link libstdc++/libz — their resolved paths reveal
            # the matching nix store lib dirs
            candidates.extend(sorted(self.venv_dir.rglob('*.so'))[:400])
        seen = set()
        for binary in candidates:
            if str(binary) in seen or not binary.is_file():
                continue
            seen.add(str(binary))
            rc, out, _ = self._run_cmd(['ldd', str(binary)], timeout=30)
            for line in (out or '').splitlines():
                if '=>' not in line:
                    continue
                name = line.split('=>', 1)[0].strip()
                path = line.split('=>', 1)[1].strip().split(' (')[0].strip()
                if name and path.startswith('/') and Path(path).exists():
                    lib_dirs.setdefault(name, str(Path(path).parent))
        return lib_dirs

    def _nix_candidate_attrs(self, lib_name):
        """All nixpkgs attribute candidates for a missing library.

        Every map prefix that matches is collected, longest prefix first, so
        e.g. libxcb-render-util.so.0 prefers xcb-util-renderutil over libxcb.
        """
        matches = [(prefix, attrs) for prefix, attrs in NIX_LIB_PACKAGES.items()
                   if lib_name.startswith(prefix)]
        matches.sort(key=lambda kv: len(kv[0]), reverse=True)
        attrs = []
        for _, candidates in matches:
            for attr in candidates:
                if attr not in attrs:
                    attrs.append(attr)
        return attrs

    @staticmethod
    def _nix_fallback_attrs(lib_name):
        """Heuristic nixpkgs candidates for an unmapped library name.

        'libfoo.so.1' → ['foo']: simple package names often match the soname
        base (zstd, brotli, wayland...). Wrong guesses are harmless — every
        candidate is file-verified and a failed nix invocation is recorded
        with its stderr — so this is a cheap last resort before giving up.
        """
        base = lib_name[3:] if lib_name.startswith('lib') else lib_name
        base = base.split('.so', 1)[0].replace('_', '-')
        if not base or not base[0].isalpha():
            return []
        return [base]

    def _nix_attr_store_paths(self, attr):
        """Store paths printed by 'nix build' for one attribute (cached).

        A failed nix invocation records the first lines of its stderr in
        self._nix_attr_errors so the error report can show WHY an attribute
        could not be resolved (evaluation error, build failure, timeout).
        """
        if attr in self._nix_attr_cache:
            return self._nix_attr_cache[attr]
        # <nixpkgs> first: it matches the installed system. The flake registry
        # name 'nixpkgs' can point at unstable, whose libraries may need a
        # newer glibc than this system has.
        cmds = [
            ['nix-build', '<nixpkgs>', '-A', attr, '--no-out-link'],
            ['nix', 'build', f'nixpkgs#{attr}', '--no-link', '--print-out-paths'],
        ]
        paths = []
        for cmd in cmds:
            if not shutil.which(cmd[0]):
                continue
            rc, out, err = self._run_cmd(cmd, timeout=900)
            if rc == 0:
                paths = [line.strip() for line in (out or '').splitlines()
                         if line.strip().startswith('/nix/store')]
                if paths:
                    break
            elif err:
                first = [l for l in err.splitlines() if l.strip()][:2]
                self._nix_attr_errors[attr] = ' | '.join(first)[:200]
        self._nix_attr_cache[attr] = paths
        return paths

    def _nix_bulk_lib_dirs(self, attrs, lib_dirs):
        """Add the lib dirs of many nixpkgs attributes to lib_dirs.

        Fault-tolerant bulk resolve: one nix invocation for the whole batch,
        but a single broken attribute (renamed/moved in some nixpkgs release)
        would fail the entire command — so on failure the list is split into
        halves until the offender is isolated. The bottom of the recursion
        goes through _nix_attr_store_paths (cached, nix-build fallback).
        Returns the number of directories added.
        """
        if not attrs:
            return 0
        added = 0

        def add_paths(paths):
            nonlocal added
            for store_path in paths:
                for sub in ('lib', 'lib64'):
                    d = os.path.join(store_path, sub)
                    if os.path.isdir(d) and d not in lib_dirs:
                        lib_dirs.append(d)
                        added += 1

        if len(attrs) > 1 and shutil.which('nix-build'):
            cmd = ['nix-build', '<nixpkgs>', '--no-out-link']
            for a in attrs:
                cmd += ['-A', a]
            rc, out, _ = self._run_cmd(cmd, timeout=1800)
            if rc == 0:
                add_paths([line.strip() for line in (out or '').splitlines()
                           if line.strip().startswith('/nix/store')])
                return added
            # one bad attr fails the whole batch — split it off
            mid = len(attrs) // 2
            added += self._nix_bulk_lib_dirs(attrs[:mid], lib_dirs)
            added += self._nix_bulk_lib_dirs(attrs[mid:], lib_dirs)
            return added
        # single attr (or no nix-build): cached per-attr resolution
        for attr in attrs:
            add_paths(self._nix_attr_store_paths(attr))
        return added

    def _nix_resolve_lib_dir(self, lib_name, attrs):
        """First candidate dir that REALLY contains lib_name.

        File-verified (symlinks are followed, dangling ones fail), which is
        what makes wrong guesses harmless: mesa without libgbm.so.1 is
        rejected and the next candidate is tried.
        """
        for attr in attrs:
            for store_path in self._nix_attr_store_paths(attr):
                for sub in ('lib', 'lib64'):
                    lib_dir = Path(store_path) / sub
                    if (lib_dir / lib_name).exists():
                        return str(lib_dir)
        return None

    def _resolve_lib_loop(self, lib_dirs, run_test, host_lib_dirs=None, max_attempts=30):
        """Drive run_test() until it succeeds, resolving each missing library
        into lib_dirs (nix store dirs, verified). Returns True on success.

        run_test() -> (ok, err_text). Never spins: a library that cannot be
        resolved (or already has its dir in lib_dirs) is remembered in
        _unresolved_libs and the loop stops with a diagnostic.
        """
        for _ in range(max_attempts):
            ok, err = run_test()
            if ok:
                return True
            lib = self._find_missing_lib_name(err)
            if not lib:
                last_line = ''
                for line in (err or '').splitlines():
                    if line.strip():
                        last_line = line.strip()
                print(f"  ! No missing-library error — stopping ({last_line[:100]})")
                return False
            if lib in self._unresolved_libs:
                print(f"  ! {lib} could not be resolved earlier — stopping")
                return False
            # free wins first: libs already resolvable from the venv itself
            lib_dir = (host_lib_dirs or {}).get(lib)
            if lib_dir and lib_dir not in lib_dirs and (Path(lib_dir) / lib).exists():
                print(f"  {lib} → {lib_dir} (from VENV)")
                lib_dirs.append(lib_dir)
                continue
            attrs = self._nix_candidate_attrs(lib)
            if not attrs:
                # no table prefix matches — try a name derived from the soname
                # itself before declaring the library unresolvable
                attrs = self._nix_fallback_attrs(lib)
                if attrs:
                    print(f"  (no mapping for {lib} — trying heuristic attr "
                          f"'{attrs[0]}')")
                    lib_dir = self._nix_resolve_lib_dir(lib, attrs)
                    if lib_dir:
                        print(f"  {lib} → {lib_dir} (heuristic)")
                        if lib_dir in lib_dirs:
                            print(f"  ! {lib} is still missing with {lib_dir} — stopping")
                            self._unresolved_libs.add(lib)
                            self._qt_repair_diag.append(
                                f"{lib}: present in {lib_dir} but still not loaded")
                            return False
                        lib_dirs.append(lib_dir)
                        continue
                    # heuristic failed too — fall through to the diagnostics
                    print(f"  ! {lib} not found via heuristic: {', '.join(attrs)}")
                    self._unresolved_libs.add(lib)
                    reason = f"{lib}: no nixpkgs attribute mapping (heuristic " \
                             f"attr '{attrs[0]}' did not resolve to the file)"
                    for attr in attrs:
                        nix_err = self._nix_attr_errors.get(attr)
                        if nix_err:
                            reason += f"  [{attr}: {nix_err}]"
                    self._qt_repair_diag.append(reason)
                    return False
                self._unresolved_libs.add(lib)
                self._qt_repair_diag.append(
                    f"{lib}: no nixpkgs attribute mapping and no heuristic "
                    f"attribute name could be derived")
                print(f"  ! No nixpkgs mapping for {lib}")
                return False
            lib_dir = self._nix_resolve_lib_dir(lib, attrs)
            if lib_dir is None:
                print(f"  ! {lib} not found in nixpkgs: {', '.join(attrs)}")
                self._unresolved_libs.add(lib)
                # keep the reason for the install error report
                reason = f"{lib}: not found via {', '.join(attrs)}"
                for attr in attrs:
                    nix_err = self._nix_attr_errors.get(attr)
                    if nix_err:
                        reason += f"  [{attr}: {nix_err}]"
                self._qt_repair_diag.append(reason)
                return False
            if lib_dir in lib_dirs:
                print(f"  ! {lib} is still missing with {lib_dir} — stopping")
                self._unresolved_libs.add(lib)
                self._qt_repair_diag.append(
                    f"{lib}: present in {lib_dir} but still not loaded")
                return False
            print(f"  {lib} → {lib_dir}")
            lib_dirs.append(lib_dir)
        print("  ! Too many missing libraries — stopping")
        return False

    def _find_missing_lib_name(self, err_text):
        """Extract a missing shared library name from a loader/ImportError.

        Handles these shapes:
          prog: error while loading shared libraries: libfoo.so.1: cannot open ...
          libXtst.so.6: cannot open shared object file ...
          ImportError: libXtst.so.6: cannot open shared object file ...
        """
        match = re.search(
            r"(lib[^\s:'\"/]*\.so[^\s:'\"]*): cannot open shared object file",
            err_text or '')
        return match.group(1) if match else None

    def _update_constants(self, **kv):
        """Merge extra values into data/constants.ini (e.g. qt_lib_path)."""
        try:
            cfg = configparser.ConfigParser()
            cfg.read(self.constants_file, encoding="utf-8")
            if not cfg.has_section("system"):
                cfg["system"] = {}
            for key, value in kv.items():
                cfg["system"][key] = value
            with open(self.constants_file, "w", encoding="utf-8") as f:
                cfg.write(f)
            return True
        except Exception as e:
            self.print_status(f"Could not update constants.ini: {e}", success=False)
            return False

    def _fix_qt_webengine_nixos(self):
        """NixOS: the PyQt6-Qt6 wheels link against system X/GL libraries that
        are not on a default NixOS library path. Resolve them from nixpkgs and
        store the resulting library path in constants.ini (qt_lib_path), which
        the launcher loads before importing Qt. Returns the path or None."""
        if not shutil.which('nix'):
            print("  (nix not available — cannot auto-resolve Qt system libraries)")
            return None

        venv_py = str(self.venv_python)
        lib_dirs = []

        def env_with(extra_platform=None):
            env = dict(os.environ)
            if lib_dirs:
                extra = ':'.join(lib_dirs)
                if env.get('LD_LIBRARY_PATH'):
                    env['LD_LIBRARY_PATH'] = extra + ':' + env['LD_LIBRARY_PATH']
                else:
                    env['LD_LIBRARY_PATH'] = extra
            if extra_platform:
                env['QT_QPA_PLATFORM'] = extra_platform
            return env

        def run_import():
            try:
                r = subprocess.run(
                    [venv_py, '-c', 'import PyQt6.QtWebEngineWidgets; print("OK")'],
                    capture_output=True, text=True, env=env_with(), timeout=120)
                return r.returncode == 0, (r.stderr or '') + (r.stdout or '')
            except Exception as e:
                return False, str(e)

        # Phase 1: upfront bulk resolve in as few nix invocations as possible
        print("  Resolving Qt system libraries via nix (one-time, cached)...")
        bulk_dirs = self._nix_bulk_lib_dirs(QT_NIX_LIBS, lib_dirs)
        print(f"  Library dirs resolved up front: {bulk_dirs}")

        # Phase 2: import chain — resolve each missing lib (file-verified)
        if not self._resolve_lib_loop(lib_dirs, run_import,
                                      host_lib_dirs=self._lib_dirs_from_host_binaries()):
            return None
        lib_path = ':'.join(dict.fromkeys(lib_dirs))
        self._update_constants(qt_lib_path=lib_path)
        print(f"  Qt import chain repaired — qt_lib_path stored in constants.ini "
              f"({len(dict.fromkeys(lib_dirs))} dirs)")

        # Phase 3: GUI probe — the xcb/wayland platform plugins are dlopen'd
        # when a QApplication is created, and their deps are resolved then.
        # Qt reports those failures with its own diagnostics (e.g. "xcb-cursor0
        # or libxcb-cursor0 is needed"), NOT loader errors, so the known plugin
        # dependencies are added up front instead of discovered by parsing.
        print("  Adding platform plugin dependencies (xcb/wayland)...")
        plugin_attrs = [
            'libxcb-cursor', 'libxcb-wm', 'libxcb-util', 'libxcb-image',
            'libxcb-keysyms', 'libxcb-render-util', 'xorg.libxcb',
            'libxkbcommon', 'wayland', 'xorg.libX11',
        ]
        plugin_dirs = 0
        for attr in plugin_attrs:
            for store_path in self._nix_attr_store_paths(attr):
                for sub in ('lib', 'lib64'):
                    d = os.path.join(store_path, sub)
                    if os.path.isdir(d) and d not in lib_dirs:
                        lib_dirs.append(d)
                        plugin_dirs += 1
        print(f"  Plugin dependency dirs added: {plugin_dirs}")

        # The probe itself runs in a subprocess so a failure cannot kill the
        # installer; missing libs are still parsed from any loader output.
        probe_code = ('from PyQt6.QtGui import QGuiApplication; '
                      'app = QGuiApplication(["probe"]); '
                      'print("PLATFORM:" + app.platformName())')

        def make_run_probe(platform=None):
            def run_probe():
                try:
                    r = subprocess.run([venv_py, '-c', probe_code],
                                       capture_output=True, text=True,
                                       env=env_with(extra_platform=platform),
                                       timeout=90)
                    return r.returncode == 0, (r.stderr or '') + (r.stdout or '')
                except Exception as e:
                    return False, str(e)
            return run_probe

        probe_ok = self._resolve_lib_loop(lib_dirs, make_run_probe(), max_attempts=15)
        if not probe_ok:
            # Wayland plugin trouble? retry once with QT_QPA_PLATFORM=xcb
            print("  Retrying GUI probe with QT_QPA_PLATFORM=xcb ...")
            probe_ok = self._resolve_lib_loop(lib_dirs, make_run_probe('xcb'),
                                              max_attempts=15)
        # Phase 4: the wheel ships QtWebEngineProcess (the Chromium helper
        # the browser spawns) as a prebuilt ELF with the generic
        # /lib64/ld-linux-x86-64.so.2 interpreter. NixOS replaces that path
        # with a stub that refuses to run foreign binaries (nix.dev stub-ld),
        # so an unpatched helper makes the whole process die with a zygote
        # CHECK / SIGTRAP the moment the browser opens — patch it like the
        # nconvert binary (interpreter + rpath), on every success path.
        print("  Patching Qt helper executables (QtWebEngineProcess)...")
        if not self._patch_qt_libexec_binaries(lib_dirs):
            return None
        # probe phase may have added plugin deps — persist the final path
        lib_path = ':'.join(dict.fromkeys(lib_dirs))
        if probe_ok:
            print("  GUI probe OK — the Qt browser will work in a graphical session")
            if lib_path:
                self._update_constants(qt_lib_path=lib_path)
            return lib_path or None
        has_display = bool(os.environ.get('DISPLAY') or
                           os.environ.get('WAYLAND_DISPLAY'))
        if not has_display:
            # headless install (e.g. SSH): the GUI cannot be probed here —
            # the import chain above was verified, and the launcher verifies
            # the platform plugin again when it actually starts
            print("  GUI probe not possible in this headless session (no DISPLAY) —")
            print("  the launcher verifies the Qt platform again at startup")
            if lib_path:
                self._update_constants(qt_lib_path=lib_path)
            return lib_path or None
        # a display exists but Qt still cannot start — that is a broken
        # install, not something to paper over
        print("  ✗ GUI probe failed with a display present — Qt cannot start")
        self._qt_repair_diag.append(
            "Qt platform plugins could not be initialized even though a display "
            "is present (DISPLAY/WAYLAND_DISPLAY is set)")
        return None

    def _qt_libexec_dir(self):
        """.../site-packages/PyQt6/Qt6/libexec inside the VENV (or None)."""
        matches = sorted(self.venv_dir.glob(
            'lib/python*/site-packages/PyQt6/Qt6/libexec'))
        return matches[0] if matches else None

    def _patch_qt_libexec_binaries(self, lib_dirs):
        """NixOS: patch every prebuilt helper executable in Qt6/libexec.

        QtWebEngineProcess carries the generic /lib64/ld-linux-x86-64.so.2
        interpreter; on NixOS that path is a stub (nix.dev/permalink/stub-ld)
        that refuses to exec foreign binaries. The interpreter is pointed at
        the Nix dynamic linker and the resolved store lib dirs are added to
        the rpath (keeping the wheel's own $ORIGIN/../lib), exactly like the
        nconvert binary. Ends with an execution smoke test — anything less
        would only move the crash from the install to the first browser
        window. Returns True on success, records diagnostics otherwise.
        """
        libexec_dir = self._qt_libexec_dir()
        if libexec_dir is None:
            print("  ! PyQt6 Qt6/libexec not found in the VENV")
            self._qt_repair_diag.append(
                "PyQt6/Qt6/libexec not found in the VENV — cannot patch "
                "QtWebEngineProcess")
            return False
        patchelf = self._get_patchelf_runner()
        if patchelf is None:
            print("  ! patchelf not available for the Qt helper executables")
            self._qt_repair_diag.append(
                "patchelf not found — install it with:  "
                "nix profile install nixpkgs#patchelf")
            return False
        linker = self._get_dynamic_linker(patchelf)
        if not linker:
            print("  ! Could not locate the Nix dynamic linker")
            self._qt_repair_diag.append(
                "could not locate the Nix dynamic linker for the Qt helper "
                "executables")
            return False
        patched = []
        for binary in sorted(libexec_dir.iterdir()):
            if not binary.is_file():
                continue
            rc, out, _ = patchelf(['--print-interpreter', str(binary)])
            lines = (out or '').strip().splitlines()
            interp = lines[0].strip() if lines else ''
            if not interp:
                continue  # not an executable ELF (qt.conf, ...)
            # the wheel's own $ORIGIN entries first, then the linker dir and
            # every resolved store dir. Store paths from earlier runs are
            # dropped: they may belong to an older system generation
            _, rp, _ = patchelf(['--print-rpath', str(binary)])
            existing = (rp or '').strip().splitlines()
            own = [p for p in (existing[0].split(':') if existing else [])
                   if p.startswith('$ORIGIN')]
            parts = own + \
                [str(Path(linker).parent)] + list(lib_dirs)
            seen = set()
            rpath = ':'.join(p for p in parts
                             if p and not (p in seen or seen.add(p)))
            rc, out, err = patchelf([
                '--set-interpreter', linker,
                '--set-rpath', rpath,
                str(binary)])
            if rc != 0:
                msg = (err or out or '').strip()
                print(f"  ! patchelf failed on {binary.name}: {msg[:150]}")
                self._qt_repair_diag.append(
                    f"patchelf failed on {binary.name}: {msg[:200]}")
                return False
            patched.append(binary.name)
        if patched:
            print(f"  Qt helper executables patched: {', '.join(patched)}")
        else:
            print("  (no ELF executables found in libexec — nothing to patch)")
        proc = libexec_dir / 'QtWebEngineProcess'
        if proc.exists() and not self._smoke_run_qtwebengine_process(proc, lib_dirs):
            return False
        return True

    def _smoke_run_qtwebengine_process(self, proc, lib_dirs):
        """True if the patched QtWebEngineProcess actually starts.

        A loader failure here (NixOS stub message, or any 'cannot open
        shared object file') means the helper would die the moment the
        browser opens — fail the install instead of the first page load.
        """
        env = dict(os.environ)
        extra = ':'.join(lib_dirs)
        if extra:
            env['LD_LIBRARY_PATH'] = extra + (
                ':' + env['LD_LIBRARY_PATH'] if env.get('LD_LIBRARY_PATH') else '')
        try:
            r = subprocess.run([str(proc)], capture_output=True, text=True,
                               env=env, timeout=30)
            output = (r.stdout or '') + (r.stderr or '')
        except subprocess.TimeoutExpired:
            # still running after 30s — the exec itself worked
            print("  QtWebEngineProcess smoke test: started (running >30s)")
            return True
        except Exception as e:
            print(f"  ! QtWebEngineProcess could not be executed: {e}")
            self._qt_repair_diag.append(
                f"QtWebEngineProcess could not be executed: {e}")
            return False
        bad = ('Could not start dynamically linked executable' in output
               or 'cannot open shared object file' in output)
        if bad:
            tail = output.strip().splitlines()
            tail = tail[-1][:180] if tail else ''
            print(f"  ! QtWebEngineProcess still fails to load: {tail}")
            self._qt_repair_diag.append(
                f"QtWebEngineProcess does not start after patching: {tail}")
            return False
        print(f"  QtWebEngineProcess smoke test: started (exit {r.returncode})")
        return True

    def fix_nconvert_nixos(self):
        """NixOS: point the prebuilt nconvert ELF at the Nix store (patchelf)."""
        if not self.is_nixos:
            return False
        print("\nNixOS detected: nconvert is a prebuilt binary, patching it for the Nix store...")
        patchelf = self._get_patchelf_runner()
        if patchelf is None:
            self.print_status(
                "patchelf not found — install it with:  nix profile install nixpkgs#patchelf",
                success=False
            )
            return False
        linker = self._get_dynamic_linker(patchelf)
        if not linker:
            self.print_status("Could not locate the Nix dynamic linker", success=False)
            return False

        # Interpreter + the loader's own lib dir (covers libc/libm)
        rc, out, err = patchelf([
            '--set-interpreter', linker,
            '--set-rpath', str(Path(linker).parent),
            str(self.nconvert_bin)
        ])
        if rc != 0:
            self.print_status(f"patchelf failed: {(err or out or '').strip()}", success=False)
            return False
        self.print_status("ELF interpreter set to the Nix dynamic linker")

        # Resolve missing libraries, trying each new dir via LD_LIBRARY_PATH,
        # then bake the result into the rpath
        rpath_dirs = [str(Path(linker).parent)]
        if not self._try_run_nconvert()[0]:
            if not self._resolve_lib_loop(
                    rpath_dirs, lambda: self._try_run_nconvert(rpath_dirs),
                    host_lib_dirs=self._lib_dirs_from_host_binaries(),
                    max_attempts=10):
                return False
            rc, out, err = patchelf(
                ['--set-rpath', ':'.join(dict.fromkeys(rpath_dirs)), str(self.nconvert_bin)])
            if rc != 0:
                self.print_status(f"patchelf failed: {(err or out or '').strip()}", success=False)
                return False
        ok, output = self._try_run_nconvert()
        if not ok:
            self.print_status(f"nconvert still fails: {output.strip()[:300]}", success=False)
            return False
        self.print_status("nconvert runs after patching")
        self._patch_nconvert_plugins(patchelf, linker)
        return True

    def install_nconvert(self):
        if self.nconvert_bin.exists():
            # Already installed — make sure it is still runnable (perm loss / nix GC)
            try:
                self.nconvert_bin.chmod(0o755)
            except Exception:
                pass
            if self.nconvert_smoke_test():
                self.print_status("nconvert already exists at ./data/NConvert/")
                return True
            if self.fix_nconvert_nixos():
                self.print_status("Existing nconvert binary re-patched for NixOS")
                return True
            self.print_status("nconvert found but it does not execute", success=False)
            return False

        print("NConvert not found, attempting download...")
        architecture = self.detect_architecture()
        if architecture not in NCONVERT_URLS:
            self.print_status(
                f"No NConvert build available for this architecture ({architecture})",
                success=False
            )
            return False
        url = NCONVERT_URLS[architecture]
        arch_label = "64-bit" if architecture == 'x64' else "32-bit"
        print(f"Downloading NConvert {arch_label} from: {url}")

        # Better naming for temp file (easier to recognize when debugging)
        with tempfile.NamedTemporaryFile(suffix='.tgz', prefix='nconvert-', delete=False) as tmp:
            archive_path = Path(tmp.name)

        success = self.download_file(url, archive_path)

        if not success:
            archive_path.unlink(missing_ok=True)
            return False

        with tempfile.TemporaryDirectory() as temp_dir:
            temp_path = Path(temp_dir)
            if not self.extract_archive(archive_path, temp_path):
                archive_path.unlink(missing_ok=True)
                return False
            if not self.move_nconvert_files(temp_path):
                archive_path.unlink(missing_ok=True)
                return False

        archive_path.unlink(missing_ok=True)

        if not self.nconvert_smoke_test() and self.is_nixos:
            if not self.fix_nconvert_nixos():
                self.print_status("nconvert could not be made runnable on NixOS", success=False)
                return False

        if self.nconvert_smoke_test():
            self.print_status("NConvert installation completed")
            return True
        else:
            self.print_status("nconvert not runnable after installation", success=False)
            return False

    def install_python_packages(self):
        """Install all packages into the ./VENV/ virtual environment.

        Installs in 3 stages to avoid dependency conflicts:
          1. Base direct dependencies (psutil, pandas, numpy, pillow)
          2. Gradio (pip resolves its own dep tree)
          3. PyQt6 + WebEngine (built-in browser)
        """
        venv_py = str(self.venv_python)
        gradio_label = self.gradio_version.split("==")[1]
        qt_label = "PyQt6/Qt6" if self.pyqt6_supported else "no"

        print(f"\nDetected: {self._os_display_name()}")
        print(f"  Gradio {gradio_label}, {qt_label} WebEngine")
        print(f"  Target: {venv_py}")

        # ── Stage 0: Upgrade pip ──
        print("\nUpgrading pip inside virtual environment...")
        result = subprocess.run(
            [venv_py, '-m', 'pip', 'install', '--upgrade', 'pip', 'setuptools'],
            capture_output=True, text=True
        )
        if result.returncode == 0:
            self.print_status("pip and setuptools upgraded in VENV")
        else:
            self.print_status("Failed to upgrade pip/setuptools in VENV", success=False)
            if result.stderr:
                print(result.stderr.strip())
            return False

        # ── Stage 1: Base direct dependencies ──
        print("\nInstalling base application packages...")
        with tempfile.NamedTemporaryFile(mode='w', delete=False, suffix='.txt') as req_file:
            req_file.write("\n".join(INSTALL_PACKAGES_BASE))
            req_file_path = Path(req_file.name)
        try:
            result = subprocess.run(
                [venv_py, '-m', 'pip', 'install', '-r', str(req_file_path)],
                capture_output=True, text=True
            )
            if result.returncode == 0:
                self.print_status("Base packages installed")
            else:
                self.print_status("Failed to install base packages", success=False)
                if result.stderr:
                    print(result.stderr.strip())
                return False
        finally:
            req_file_path.unlink(missing_ok=True)

        # ── Stage 2: Gradio ──
        print(f"\nInstalling Gradio {gradio_label}...")
        result = subprocess.run(
            [venv_py, '-m', 'pip', 'install', self.gradio_version],
            capture_output=True, text=True
        )
        if result.returncode == 0:
            self.print_status(f"Gradio {gradio_label} installed")
        else:
            self.print_status(f"Failed to install Gradio {gradio_label}", success=False)
            if result.stderr:
                print(result.stderr.strip())
            return False

        # ── Stage 3: PyQt6 + WebEngine (built-in browser) ──
        if self.pyqt_packages:
            print(f"\nInstalling {qt_label} WebEngine (built-in browser)...")
            for pkg in self.pyqt_packages:
                result = subprocess.run(
                    [venv_py, '-m', 'pip', 'install', pkg],
                    capture_output=True, text=True
                )
                if result.returncode == 0:
                    self.print_status(f"{pkg.split('>=')[0]} installed")
                else:
                    self.print_status(f"Failed to install {pkg}", success=False)
                    if result.stderr:
                        print(result.stderr.strip())
                    return False

        self.print_status("All application packages installed successfully")
        return True

    def create_default_session_file(self):
        try:
            self.data_dir.mkdir(exist_ok=True)
            if self.session_file.exists():
                self.print_status("Existing settings kept: data/persistent.json")
                return True
            self.session_file.write_text(
                json.dumps(DEFAULT_SESSION, indent=2),
                encoding="utf-8"
            )
            self.print_status(f"Default persistent config created: data/persistent.json")
            return True
        except Exception as e:
            self.print_status(f"Could not create persistent config: {e}", success=False)
            return False

    def create_constants_ini(self):
        """Write detected system constants to data/constants.ini.

        Values stored:
          [system]
          os_version      – nixos | linux | other
          python_version  – e.g. 3.12
          working_directory – absolute path to the script directory
        """
        try:
            self.data_dir.mkdir(exist_ok=True)
            cfg = configparser.ConfigParser()
            # preserve keys written by an earlier repair (e.g. qt_lib_path):
            # rewriting the file from scratch would wipe the stored nix
            # library path on every refresh, before the Qt repair runs
            cfg.read(self.constants_file, encoding="utf-8")
            cfg["system"] = cfg["system"] if "system" in cfg else {}
            cfg["system"]["os_version"] = self.os_version
            cfg["system"]["python_version"] = (
                f"{sys.version_info.major}.{sys.version_info.minor}")
            cfg["system"]["working_directory"] = str(self.script_dir)
            with open(self.constants_file, "w", encoding="utf-8") as f:
                cfg.write(f)
            self.print_status(f"System constants written: data/constants.ini")
            return True
        except Exception as e:
            self.print_status(f"Could not create constants.ini: {e}", success=False)
            return False

    def verify_installation(self):
        print("\nVerifying critical components...")
        self._failed_components = []

        ran, output = self._try_run_nconvert()
        if ran:
            self.print_status("nconvert runs")
        else:
            self.print_status("nconvert missing or does not run", success=False)
            self._failed_components.append(
                ("nconvert binary", output.strip()[:300] or "did not execute"))

        if not self.venv_python.exists():
            self.print_status("VENV python not found — venv may be corrupted", success=False)
            self._failed_components.append(
                ("VENV python", "not found — the virtual environment may be corrupted"))
            return False

        venv_py = str(self.venv_python)
        qt_ok = True
        for package_name in self.critical_packages:
            import_name = PACKAGE_IMPORT_MAP.get(package_name, package_name.replace('-', '_'))
            try:
                subprocess.run(
                    [venv_py, '-c', f'import {import_name}; print("{import_name} OK")'],
                    capture_output=True, text=True, timeout=120, check=True
                )
                self.print_status(f"{package_name} available")
            except Exception as e:
                if package_name == 'PyQt6-WebEngine':
                    # The wheels need system X/GL libraries that a default
                    # NixOS does not expose — the nix repair below fixes it;
                    # if it cannot, the install FAILS (no browser fallback).
                    qt_ok = False
                    self.print_status(
                        f"{package_name} import failed — system libraries missing",
                        success=False
                    )
                else:
                    self.print_status(f"{package_name} verification failed: {str(e)}", success=False)
                    self._failed_components.append(
                        (package_name, f"import failed: {e}"))

        # NixOS: always run the repair, even if the import worked (e.g. through
        # an LD_LIBRARY_PATH in this shell): QtWebEngineProcess still needs
        # patching and the launcher needs qt_lib_path
        if self.is_nixos or not qt_ok:
            if self.is_nixos:
                lib_path = self._fix_qt_webengine_nixos()
                if lib_path:
                    self.print_status(
                        "PyQt6-WebEngine available (NixOS library path stored in constants.ini)")
                else:
                    self._failed_components.append(
                        ("PyQt6-WebEngine (Qt browser)",
                         "import failed and the nix library repair could not complete it"))
            else:
                self._failed_components.append(
                    ("PyQt6-WebEngine (Qt browser)",
                     "import failed — missing system libraries "
                     "(no automatic repair outside NixOS)"))

        if self._failed_components:
            # no partial success: a failed critical component fails the install
            return False
        self.print_status("All critical components verified successfully")
        return True

    def print_installation_error_report(self):
        """Final error report for a failed install (all components critical)."""
        print("\n" + "=" * SEPARATOR_LENGTH)
        print("✗ INSTALLATION FAILED — ERROR REPORT")
        print("=" * SEPARATOR_LENGTH)
        for i, (component, reason) in enumerate(self._failed_components, 1):
            print(f"\n  Failed component {i}: {component}")
            print(f"  Reason: {reason}")
        if self._qt_repair_diag:
            print("\n  Qt library repair diagnostics:")
            for line in self._qt_repair_diag:
                print(f"    - {line}")
        print("\n  All critical components are required — the installation stops")
        print("  here and the launcher will NOT fall back to a system browser.")
        print("  Fix the issue above (the [attr: ...] notes quote the exact nix")
        print("  error message) and run this installer again.")

    # ─── Clean Install ──────────────────────────────────────────────────────────

    def purge_data_directory(self):
        """Remove the entire ./data/ directory for a clean install."""
        if self.data_dir.exists():
            print(f"Purging data directory: {self.data_dir}")
            try:
                shutil.rmtree(self.data_dir)
                self.print_status("Data directory removed")
            except Exception as e:
                self.print_status(f"Failed to remove data directory: {e}", success=False)
                return False
        else:
            print("Data directory does not exist, nothing to purge.")

        # Also remove workspace temp directory
        if self.workspace_dir.exists():
            print(f"Purging workspace directory: {self.workspace_dir}")
            try:
                shutil.rmtree(self.workspace_dir)
                self.print_status("Workspace directory removed")
            except Exception as e:
                self.print_status(f"Failed to remove workspace directory: {e}", success=False)
                return False

        return True

    def uninstall_python_packages(self):
        """Remove the virtual environment for a clean slate (replaces per-package uninstall)."""
        print("\nRemoving virtual environment for clean reinstall...")
        return self.purge_venv()

    # ─── Installation Flows ─────────────────────────────────────────────────────

    def run_regular_install(self):
        """Regular Install / Refresh: install or update everything in-place."""
        self.clear_screen()
        self.print_header("NConvert-Interface — Regular Install / Refresh")

        if not self._check_supported_os():
            return False

        if not self.check_python_version():
            return False

        if not self.create_workspace():
            return False

        if not self.install_nconvert():
            return False

        if not self.create_venv():
            return False

        if not self.install_python_packages():
            return False

        if not self.create_default_session_file():
            return False

        if not self.create_constants_ini():
            return False

        success = self.verify_installation()

        print("\n" + "=" * SEPARATOR_LENGTH)
        if success:
            print("✓ Installation completed successfully!")
            print("\nYou can now run NConvert-Interface-NixOS.sh")
        else:
            self.print_installation_error_report()
            print("\n✗ Regular install FAILED — nothing was reported as successful")

        return success

    def run_clean_install(self):
        """Clean Install: purge everything in ./data/, ./temp/, and ./VENV/, then reinstall."""
        self.clear_screen()
        self.print_header("NConvert-Interface — Clean Install")

        if not self._check_supported_os():
            return False

        if not self.check_python_version():
            return False

        print()

        # Purge phase
        self.print_header("Phase 1: Purge", char="-")
        if not self.purge_data_directory():
            return False
        if not self.uninstall_python_packages():
            return False

        # Install phase
        self.print_header("Phase 2: Fresh Install", char="-")
        if not self.create_workspace():
            return False

        if not self.install_nconvert():
            return False

        if not self.create_venv():
            return False

        if not self.install_python_packages():
            return False

        if not self.create_default_session_file():
            return False

        if not self.create_constants_ini():
            return False

        success = self.verify_installation()

        print("\n" + "=" * SEPARATOR_LENGTH)
        if success:
            print("✓ Clean installation completed successfully!")
            print("\nYou can now run NConvert-Interface-NixOS.sh")
        else:
            self.print_installation_error_report()
            print("\n✗ Clean install FAILED — nothing was reported as successful")

        return success

    # ─── Installer Menu ─────────────────────────────────────────────────────────

    def show_menu(self):
        """Display the installer menu and return the user's choice."""
        self.clear_screen()
        self.print_header("NConvert-Interface Installer")
        print()
        print()
        print()
        print()
        print()
        print()
        print()
        print()
        print("     1. Regular Install / Refresh")
        print("        Install or update all components in-place.")
        print()
        print("     2. Clean Install")
        print("        Purge ./data/, ./temp/, and ./VENV/, then reinstall fresh.")
        print()
        print()
        print()
        print()
        print()
        print()
        print()
        print()
        self.print_separator()

        while True:
            choice = input("Selection; Menu Options = 1-2, Exit Installer = X: ").strip()
            if choice in ("1", "2") or choice.upper() == "X":
                return choice.upper()
            else:
                print("Invalid option. Please try again.")


def main():
    installer = NConvertInstaller()
    try:
        choice = installer.show_menu()

        if choice == "1":
            success = installer.run_regular_install()
        elif choice == "2":
            success = installer.run_clean_install()
        elif choice == "X":
            print("\nExiting installer.")
            sys.exit(0)
        else:
            success = False

        print("\nPress Enter to exit...")
        input()
        sys.exit(0 if success else 1)
    except KeyboardInterrupt:
        print("\n\nInstallation cancelled by user")
        sys.exit(1)
    except Exception as e:
        print("Unexpected error during installation:")
        print(str(e))
        print("\nPress Enter to exit...")
        input()
        sys.exit(1)

if __name__ == "__main__":
    main()
