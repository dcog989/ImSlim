# ImSlim

A Linux image compressor / converter for all common image formats. Lossless or lossy, individually or in batch, GUI or instant processing.

![screen-1](assets/screen-1.webp)
![screen-2](assets/screen-2.webp)

## Features

- compress common image formats (PNG, JPEG, GIF, WebP, AVIF, JXL, SVG) lossless or lossy.
- BMP + TIFF are always encoded to WebP.
- animated GIFs and PNGs are always compressed losslessly; animated WebP is flattened to its first frame.
- convert any input format to any supported output format.
- optionally strip metadata (EXIF/XMP/JUMBF), reset file attributes.
- save output next to the original, to a custom folder, or backup->overwrite originals.
- optionally write the results into an `imslim-<timestamp>-<pid>` directory.
- overwriting keeps the filename; when the output format changes (or BMP/TIFF are re-encoded to WebP), the result is written beside the original, which is left in place.
- skip files whose compressed result would be larger.
- recurse directories for batch compression.
- three-column window: queue, options, and a live original/processed comparison.
- right-click a queued file for Copy Path and Properties (dimensions, byte size, EXIF, timestamps).
- drop files or folders on the window, or paste copied files or an image with `Ctrl+V`.
- ImSlimNow: process files straight from a file manager, without the main window.
- configurable compression timeout, log level and log rotation.
- follows the system light/dark theme; UI strings are translatable.

## Install

[Download the latest release](https://github.com/dcog989/ImSlim/releases/latest), move it to a permanent location (e.g. `~/Applications`), then make the AppImage executable and run it:

```sh
chmod +x ImSlim-*-linux-x86_64.AppImage
./ImSlim-*-linux-x86_64.AppImage
```

On first launch the AppImage adds ImSlim to application menu, installs its icon and registers itself as a handler for the supported image types.

## Command line

```sh
imslim [FILES...]        # queue the given files and folders, then open the window
imslim --now FILES...    # process them immediately, without the main window
imslim --help            # usage
imslim --version         # version
```

Paths are handed to an already running ImSlim; without arguments the main window opens. Unknown options are rejected; put `--` before a filename that starts with `-`. ImSlimNow takes no single-instance lock, so it runs alongside the GUI and exits with `0` on success, `1` when some files failed and `2` on a usage or environment error.

---

## Technical

ImSlim is built with Python / PySide6. The compression libraries are built from source and statically linked:

- [gifsicle](https://www.lcdf.org/gifsicle/)
- [Jpegli](https://github.com/google/jpegli) (`cjpegli`/`djpegli`)
- [libavif](https://github.com/AOMediaCodec/libavif) (`avifenc`/`avifdec`)
- [libjxl](https://github.com/libjxl/libjxl) (`cjxl`/`djxl`)
- [libwebp](https://developers.google.com/speed/webp) (`cwebp`)
- [mozjpeg](https://github.com/mozilla/mozjpeg) (`jpegtran`)
- [oxipng](https://github.com/shssoichiro/oxipng)
- [pngquant](https://pngquant.org)
- [svgo](https://github.com/svg/svgo)

The AppImage and wheel carry these binaries, so no system tools are needed at runtime. Logs are written to `~/.local/state/ImSlim/imslim.log` (rotating); ImSlimNow writes `imslim-now.log` beside it so the two processes never rotate the same file.

### Development

Requires Python 3.14+, [`uv`](https://docs.astral.sh/uv/); C/C++ toolchain (CMake, Ninja, pkg-config, curl, git) for the bundled tools; `scripts/build_tools.sh` installs what the distro package manager (apt/pacman) provides and downloads a pinned Node for `svgo`. Translations need GNU gettext.

```sh
git clone https://github.com/dcog989/ImSlim
cd ImSlim
just init           # uv sync
just tools          # build src/imslim/bin/linux-x86_64/
just run
```

```sh
just build          # build the wheel + sdist
just check          # runs ruff check + ruff format check + basedpyright + pytest
just clean          # remove all build artifacts
just distclean      # remove build tools - expensive!
just fix            # auto fix lint issues and format
just init           # runs uv sync, installs deps
just install        # symlink the venv into ~/.local/bin and add desktop entries
just package        # build the Linux AppImage
just run            # runs the app
just tools          # runs build script for image libraries
just translations   # extract strings and rebuild translation catalogs
just uninstall      # remove the desktop entries, icon and AppImage
just update-tools   # update and build tools to latest versions
just update         # refresh dependency lockfile to newest versions
```

```sh
just init                             # refresh this project's Python deps (uv sync)
uv tool upgrade --all                 # global uv-installed tools
```

UI strings are wrapped in `_()` from `imslim._i18n`, which loads gettext catalogs from `src/imslim/locale/`. Add a language with `./scripts/translations.sh init <lang>`, edit its `.po`, then
`just translations` to regenerate the template and compile the `.mo` files (requires GNU gettext). Untranslated builds fall back to English.

> [!NOTE]
> `just install`: symlinks the editable project venv (`.venv/bin/imslim`) into `~/.local/bin`, registers the app as a handler for supported image types and directories, and refreshes the desktop menu cache with whatever tool the distro provides (`kbuildsycoca` on KDE, `update-desktop-database` on freedesktop-based DEs). It runs `kbuildsycoca6`/`kbuildsycoca5` or `update-desktop-database` when present, so it works across KDE, GNOME, XFCE, and others. Code changes take effect immediately; no reinstall and no separate environment.

---

## License

[GNU General Public License v3.0](LICENSE)
