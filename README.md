# NConvert-Interface-Nix25
Status: Working - Recently converted to NixOS 25. This is NConvert-Interface, the second generation of the interface.

### DESCRIPTION:
A Python GUI for batch converting images between formats, including less common ones such as `.pspimage`, powered by the [NConvert](https://www.xnview.com/en/nconvert/) command line tool. Choose a source folder, an input format and an output format. Conversion runs recursively through subfolders, and each result is written beside its source, so you can aim it at a whole pictures folder and keep its structure.

### FEATURES:
- Formats: JPEG, JPG, PNG, BMP, GIF, TIFF, TIF, AVIF, WEBP, ICO, PSD and PSPIMAGE.
- Choosing JPEG or JPG as input finds both `.jpeg` and `.jpg`; TIFF or TIF finds both `.tiff` and `.tif`.
- JPEG ↔ JPG and TIFF ↔ TIF rename the files without re-encoding (they are copied instead if "Delete originals after" is off).
- Optional deletion of originals, only for files that converted successfully.
- Gradio interface in its own Qt WebEngine window, with live progress.

### Preview:
- The Video Demonstration on YouTube (for v1.40 of Windows version)...
<br>[![NConvert-Batch on YouTube](./media/wisetime_youtube.jpg)](https://www.youtube.com/watch?v=kzSG1_gc_LE)

- The NConvert-Interface main program display (for v1.40 of Windows version)...
![Alternative text](https://github.com/wiseman-timelord/NConvertBatch/blob/main/media/gradio_interface.jpg)

### REQUIREMENTS:
- NixOS 25.11 on x86_64.
- Python 3.12 on PATH (3.10 and 3.11 are also accepted). Add `python312` to `environment.systemPackages`, or run `nix-shell -p python312`.
- A `<nixpkgs>` entry in `NIX_PATH` is preferred, so that libraries match your system.
- Internet access during installation.

### USAGE:
1. Extract the zip into a folder, and open a terminal there.
2. Run `bash NConvert-Interface-NixOS.sh` as your normal user (not root).
3. Choose `2. Install Requirements`, then `1. Regular Install / Refresh`.
4. Back at the main menu, choose `1. Run NConvert-Interface`.

**Warning:** `Clean Install` deletes `./data/`, `./VENV/` and `./temp/`, including any images you have put in `./temp/`.

**Note:** If a converted file would have the same name as an existing one, it is overwritten. The exception is renaming between JPEG/JPG or TIFF/TIF, which adds `_2`, `_3` and so on. Back up important images before using "Delete originals after".

### STRUCTURE:
- Pre-install...
```
./NConvert-Interface-NixOS.sh   (bash menu, producing options to install or launch).
./launcher.py                   (the main program).
./installer.py                  (the installer, run first).
./README.md                     (this file).
```
- Post-install, additionally...
```
./data/NConvert/                (NConvert binary and its plugins).
./data/persistent.json          (your saved settings).
./data/constants.ini            (system details and Qt library path).
./VENV/                         (Python virtual environment).
./temp/                         (default workspace folder).
```

### NIXOS NOTES:
- The installer patches NConvert, its plugins and the Qt WebEngine helper with `patchelf`, so they run from the Nix store. Missing libraries are fetched from nixpkgs.
- After a system upgrade or `nix-collect-garbage`, run `Regular Install / Refresh` again, as the patched paths may no longer exist.
- The "Browse" button uses tkinter, zenity or kdialog. You can always type the folder path instead.
- If the window is blank or reports sandbox errors, try `export QTWEBENGINE_DISABLE_SANDBOX=1` before launching. This turns off a browser security feature, so use it only if needed.
- PSPIMAGE as an *output* format has not yet been tested; test on a copy first.

### CREDITS:
- Thanks to DeepSeek, GPT, Claude, Grok, Qwen and GLM, for assistance in programming.
- Thanks to [XnView Software](https://www.xnview.com/en/) for creating and hosting [NConvert](https://www.xnview.com/en/nconvert/), the binary behind my frontend.
- NConvert-Interface-NixOS is the NixOS port of NConvert-Interface, which is the Windows version of [NConvert-Bash](https://github.com/wiseman-timelord/NConvert-Bash).

### DEVELOPMENT:
- New Project, this is placeholder section.
  
### DISCLAIMER:
This software is subject to the terms in License.Txt, covering usage, distribution, and modifications. For full details on your rights and obligations, refer to License.Txt.
NConvert is not made by Wiseman-Timelord, only the, Gradio Interface and Batch Launcher/Installer, is; Terms and Conditions, for NConvert still apply.

