# --- just conventions ---------------------------------------------------------------
# - One runner per repo: no Makefile; scripts stay in package.json/Cargo.toml; CI calls `just`, never the tool underneath.
# - Same recipe names everywhere; add a recipe instead of typing the raw tool.
# - Stages exist where the project has them; a missing stage is exempt, lint and format never.
# - `install` is the only `sudo` recipe. Optional: dev, run, package, clean, update, release.
# - check mirrors CI, lockfiles included (`cargo test --locked`, `bun install --frozen-lockfile`); jobs may narrow it to `just lint` / `just test`.
# - Forwarding recipes are one body line, never the script body; cross-directory work lives here, not in a `package.json` script that `cd`s away.
# - Recipes hold only unguessable knowledge: flags, ordering, env vars, install prefixes, tool versions; not a `cargo build` alias.
# - POSIX `sh` unless fish is needed; no secrets, no network in `check`, no system mutation outside `install`.
# - No recipe installs or downloads tools: call them from PATH; CI pins and installs them.
# - CI jobs that lack a tool narrow `check`, never add an install step to a recipe.
# - Hooks pass file lists to `*-staged` and argument recipes.
# - Edit this header in `~/Projects/.scaffold/template/justfile.jinja` first, then the repos.
# --- end just conventions -----------------------------------------------------------

import? 'format.just'

_data_home := env("XDG_DATA_HOME", home_dir() / ".local" / "share")
_groups := env("GROUPS", "")

#----------------------------------------------------------------------
# Verify the repo: lint, format check, tests and workflows.
default: check

#----------------------------------------------------------------------
# Wheel and sdist into dist/.
build: require-tools
    uv build

#----------------------------------------------------------------------
# Print the changelog for a tag (`just changelog v1.2.3`).
changelog at:
    cog changelog --at {{ at }}

#----------------------------------------------------------------------
# Everything CI checks, plus workflow lint.
check: check-release workflows

#----------------------------------------------------------------------
# Lint, format check and tests.
check-release: lint format-check conventions test

#----------------------------------------------------------------------
# Remove build artifacts.
clean:
    rm -rf dist build .ruff_cache .pytest_cache
    find . -name __pycache__ -type d -exec rm -rf {} +

#----------------------------------------------------------------------
# Verify a commit message file, as the commit-msg hook passes it.
commit-check file *args:
    cog verify --file {{ file }} {{ args }}

#----------------------------------------------------------------------
# Verify commit messages in a range (`just commits origin/main..HEAD`).
commits range="origin/main..HEAD":
    cog check {{ range }}

#----------------------------------------------------------------------
# Fail if the conventions header, recipe order or dividers differ.
conventions:
    #!/bin/sh
    set -eu
    head -15 justfile | grep -qx '# --- end just conventions -----------------------------------------------------------' || {
        echo "conventions header missing or moved" >&2
        exit 1
    }
    recipes=$(awk '/^[a-z][a-z0-9-]*( |:)/ { sub(/[ :].*/, ""); if ($0 != "default") print }' justfile)
    printf '%s\n' "$recipes" | LC_ALL=C sort -c || {
        echo "justfile recipes are not sorted" >&2
        exit 1
    }
    [ "$(grep -c '^#----------------------------------------------------------------------$' justfile)" -eq "$(awk '/^[a-z][a-z0-9-]*( |:)/ { sub(/[ :].*/, ""); print }' justfile | wc -l)" ] || {
        echo "every recipe needs one divider" >&2
        exit 1
    }

#----------------------------------------------------------------------
# Also remove the bundled tools, which take minutes to rebuild.
distclean: clean
    rm -rf .build src/imslim/bin

#----------------------------------------------------------------------
# Report which tools the recipes need are missing.
doctor:
    #!/bin/sh
    set -u
    missing=0
    for tool in git cog actionlint zizmor uv typos shfmt taplo yamlfmt; do
        if command -v "$tool" >/dev/null 2>&1; then
            printf 'ok      %s\n' "$tool"
        else
            printf 'MISSING %s\n' "$tool"
            missing=1
        fi
    done
    exit "$missing"

#----------------------------------------------------------------------
# Auto-fix lint issues and rewrite formatting.
fix:
    uv run ruff check --fix
    uv run ruff format .

#----------------------------------------------------------------------
# Rewrite formatting.
format: format-config
    uv run ruff format .

#----------------------------------------------------------------------
# Fail if anything needs formatting.
format-check: format-config-check
    uv run --locked ruff format --check .

#----------------------------------------------------------------------
# Ruff format check over a file list, as the pre-commit hook passes it.
format-check-staged *files:
    uv run ruff format --check {{ files }}

#----------------------------------------------------------------------
# Create or refresh the uv environment.
init:
    uv sync --all-groups

#----------------------------------------------------------------------
# Symlink the editable venv into ~/.local/bin, with desktop entries and icon.
install: require-tools
    #!/usr/bin/env bash
    set -euo pipefail
    uv sync
    data_home={{ _data_home }}
    bin="$HOME/.local/bin/imslim"
    mkdir -p "$HOME/.local/bin"
    ln -sf "$PWD/.venv/bin/imslim" "$bin"
    mkdir -p "$data_home/applications" "$data_home/icons/hicolor/scalable/apps"
    sed "s|^Exec=.*|Exec=\"$bin\" %F|" assets/imslim.desktop | install -Dm644 /dev/stdin "$data_home/applications/imslim.desktop"
    sed "s|^Exec=.*|Exec=\"$bin\" --now %F|" assets/imslim-now.desktop | install -Dm644 /dev/stdin "$data_home/applications/imslim-now.desktop"
    install -Dm644 src/imslim/assets/imslim.svg "$data_home/icons/hicolor/scalable/apps/imslim.svg"
    kbuildsycoca6 2>/dev/null || kbuildsycoca5 2>/dev/null || true
    update-desktop-database "$data_home/applications" 2>/dev/null || true

#----------------------------------------------------------------------
# Ruff lint, types and typos.
lint: types
    typos .
    uv run --locked ruff check .

#----------------------------------------------------------------------
# Ruff lint over a file list, as the pre-commit hook passes it.
lint-staged *files:
    uv run ruff check {{ files }}

#----------------------------------------------------------------------
# typos over a file list, as the pre-commit hook passes it (--force-exclude keeps the _typos.toml exclusions).
lint-typos-staged *files:
    typos --force-exclude {{ files }}

#----------------------------------------------------------------------
# AppImage via scripts/package_linux.sh.
package:
    ./scripts/package_linux.sh

#----------------------------------------------------------------------
# Bump, commit, tag and push the version from conventional commits.
release:
    cog bump --auto

#----------------------------------------------------------------------
# Fail the build when the gitignored bundled tools are missing.
require-tools:
    python3 scripts/check_bundled_tools.py

#----------------------------------------------------------------------
# Run the app.
run:
    uv run imslim

#----------------------------------------------------------------------
# Test suite.
test:
    uv run --locked pytest

#----------------------------------------------------------------------
# Run specific tests (`just test-file tests/test_x.py`).
test-file *files:
    uv run --locked pytest {{ files }}

#----------------------------------------------------------------------
# Build the tools.lock-pinned backends into src/imslim/bin/ (`just tools --no-deps`).
tools *args:
    ./scripts/build_tools.sh {{ args }}

#----------------------------------------------------------------------
# Extract, update and compile the translations.
translations:
    ./scripts/translations.sh all

#----------------------------------------------------------------------
# BasedPyright type check.
types:
    uv run --locked basedpyright src/imslim

#----------------------------------------------------------------------
# Remove the symlink, desktop entries and icon.
uninstall:
    #!/usr/bin/env bash
    set -uo pipefail
    data_home={{ _data_home }}
    rm -f "$HOME/.local/bin/imslim"
    rm -f "$data_home/applications/imslim.desktop" "$data_home/applications/imslim-now.desktop"
    rm -f "$data_home/icons/hicolor/scalable/apps/imslim.svg"
    rm -f "$HOME/Applications/ImSlim.AppImage"
    kbuildsycoca6 2>/dev/null || kbuildsycoca5 2>/dev/null || true
    update-desktop-database "$data_home/applications" 2>/dev/null || true

#----------------------------------------------------------------------
# Refresh the lockfile to the latest allowed versions.
update:
    uv lock --upgrade

#----------------------------------------------------------------------
# Resolve the latest upstream tools, rewrite tools.lock and rebuild (`GROUPS=libjxl` limits it).
update-tools:
    ./scripts/build_tools.sh --update {{ _groups }}

#----------------------------------------------------------------------
# Lint workflows with actionlint and zizmor (auditor persona).
workflows:
    actionlint
    zizmor --offline --persona=auditor .github/workflows
