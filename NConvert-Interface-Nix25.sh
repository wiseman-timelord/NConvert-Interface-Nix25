#!/usr/bin/env bash
# Script: NConvert-Interface-Nix25.sh
# (bash port of NConvert-Interface-Win1011.bat — same menus, prompts and flow)

# Initialization
# (@echo off / setlocal enabledelayedexpansion have no bash equivalent needed)
printf '\033]0;%s\007' "NConvert-Interface"
# (bat: color 80 — terminal colors are left at the user's theme on Linux)
echo "Initialization Complete."
sleep 1
# (bat: mode con cols=80 lines=30 + PowerShell buffer resize — terminal size and
#  scrollback are user-managed on Linux)

# Detect terminal width using tput
if command -v tput >/dev/null 2>&1; then
    TERMINAL_WIDTH="$(tput cols 2>/dev/null || echo 80)"
else
    TERMINAL_WIDTH=80
fi

# Define separator length based on terminal width
SEPARATOR_LENGTH=79
if [ "$TERMINAL_WIDTH" = "80" ]; then SEPARATOR_LENGTH=79; fi

# ─── Functions ─────────────────────────────────────────────────────────────────

# Function to build a separator string of specified length and character
buildSeparator() {
    local target_var="$1" char="$2" line="" i
    for ((i = 0; i < SEPARATOR_LENGTH; i++)); do
        line="${line}${char}"
    done
    printf -v "$target_var" '%s' "$line"
}

# Function to print a header
printHeader() {
    echo "$SEPARATOR_LINE_EQ"
    echo "    $1"
    echo "$SEPARATOR_LINE_EQ"
}

# Function to print a separator for prompts
printSeparator() {
    echo "$SEPARATOR_LINE_DASH"
}

# Function to pause (bat: pause)
pause() {
    read -n 1 -s -r -p "Press any key to continue . . . " || true
    echo
}

# Run NConvert-Interface
run_nconvert() {
    clear 2>/dev/null || true
    printHeader "Run NConvert-Interface-Nix25"
    echo

    # Check VENV exists before trying to activate
    if [ ! -f "./VENV/bin/activate" ]; then
        echo "Error: Virtual environment not found at ./VENV/"
        echo "Please run the installer first (option 2)."
        echo
        pause
        return
    fi

    # Activate the virtual environment
    echo "Activating virtual environment..."
    # shellcheck disable=SC1091
    source ./VENV/bin/activate
    echo "Launching NConvert-Interface-Nix25..."
    echo

    # Run the Python script (now using VENV python)
    python ./launcher.py
    PROGRAM_EXIT=$?

    # Check if program exited with error
    if [ "$PROGRAM_EXIT" -ge 1 ]; then
        echo
        echo "Error: Program failed to run properly."
        echo "Please run the installer option again from the main menu."
    fi

    # Deactivate the virtual environment
    deactivate 2>/dev/null || true

    # REM pause
    return
}

# Run Python installer
run_installer() {
    clear 2>/dev/null || true
    printHeader "Run Installation"
    echo
    echo "Launching Python installer..."
    echo "Using system Python (installer creates VENV internally)"
    echo

    # Check if installer.py exists
    if [ ! -f "./installer.py" ]; then
        echo "Error: installer.py not found in script directory!"
        echo "Please ensure installer.py is present and try again."
        echo
        pause
        return
    fi

    # Run the Python installer with SYSTEM python (not venv)
    # The installer itself creates ./VENV and installs packages into it
    echo "Running installer.py..."
    echo
    "$PY_EXE" ./installer.py

    # Capture installer exit code BEFORE anything else can overwrite it
    INSTALLER_EXIT=$?
    echo

    # Deactivate venv if it was somehow left active
    deactivate 2>/dev/null || true

    # Check installer exit code (using saved value)
    if [ "$INSTALLER_EXIT" -ge 1 ]; then
        echo "Installation encountered errors."
        echo "Please review the output above."
    else
        echo "Installation completed successfully."
    fi

    echo
    pause
    return
}

# Exit block (bat: :end_of_file)
end_of_file() {
    clear 2>/dev/null || true
    printHeader "Exit NConvert-Interface-Nix25"
    echo
    sleep 1
    echo "Exiting NConvert-Interface-Nix25"
    sleep 1
    echo "All processes finished."
    sleep 1
    exit 0
}

# Main menu (bat: :main_menu)
main_menu() {
    clear 2>/dev/null || true
    printHeader "NConvert-Interface-Nix25"
    echo
    echo
    echo
    echo
    echo
    echo
    echo
    echo
    echo
    echo
    echo "     1. Run NConvert-Interface-Nix25"
    echo
    echo "     2. Install Requirements"
    echo
    echo
    echo
    echo
    echo
    echo
    echo
    echo
    echo
    printSeparator
    read -p "Selection; Menu Options = 1-2, Exit NConvert-Interface = X: " choice || { echo; end_of_file; }
    case "${choice^^}" in
        1)  echo "Selected: Run NConvert-Interface-Nix25"
            sleep 1
            run_nconvert
            ;;
        2)  echo "Selected: Install Requirements"
            sleep 1
            run_installer
            ;;
        X)  echo "Selected: Exit NConvert-Interface-Nix25"
            sleep 1
            end_of_file
            ;;
        *)  echo "Invalid option. Please try again."
            pause
            ;;
    esac
}

# ─── Main Logic ────────────────────────────────────────────────────────────────

# Define separator strings
buildSeparator SEPARATOR_LINE_EQ "="
buildSeparator SEPARATOR_LINE_DASH "-"

# DP0 TO SCRIPT BLOCK, DO NOT, MODIFY or MOVE: START
ScriptDirectory="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ScriptDirectory" || exit 1
echo "Dp0'd to Script."
# DP0 TO SCRIPT BLOCK, DO NOT, MODIFY or MOVE: END

# CHECK USER BLOCK
# (bat required admin — on NixOS nothing needs elevated rights, and running
#  as root is actively discouraged, so the gate is inverted: refuse root)
if [ "$(id -u)" -eq 0 ]; then
    echo "Error: Root Not Required!"
    sleep 2
    echo "Run this as your normal NixOS user, not as root."
    sleep 2
    end_of_file
fi
echo "Status: User (admin not required on NixOS)"
sleep 1

# VERIFY PYTHON IS AVAILABLE ON PATH
echo "Checking Python availability..."
PY_EXE=""
PY_VERSION=""
for candidate in python3.12 python3.11 python3.10 python3 python; do
    command -v "$candidate" >/dev/null 2>&1 || continue
    ver="$("$candidate" -c 'import sys; print("%d.%d" % sys.version_info[:2])' 2>/dev/null)" || continue
    case "$ver" in
        3.10|3.11|3.12)
            PY_EXE="$(command -v "$candidate")"
            PY_VERSION="$ver"
            break
            ;;
    esac
done
if [ -z "$PY_EXE" ]; then
    echo "Error: Python 3.10-3.12 not found on PATH."
    echo "Please ensure Python 3.12 is installed and added to your PATH."
    echo "NixOS: add python312 to environment.systemPackages, or run: nix-shell -p python312"
    sleep 3
    end_of_file
fi
echo "Python $("$PY_EXE" --version 2>&1 | cut -d' ' -f2) detected on PATH."
echo

# Main Code Begin
while true; do
    main_menu
done
