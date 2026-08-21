from __future__ import annotations

import argparse
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path


SCRIPT_ROOT = Path(__file__).resolve().parent
COMPONENT_ROOT = SCRIPT_ROOT / "components"
COMPOSE_SCRIPT = SCRIPT_ROOT / "compose.py"

PROJECT_ROOT = Path.cwd()
DEPLOY_ROOT = PROJECT_ROOT / ".deploy" / "vscode"

POLL_INTERVAL = 0.25
DEBOUNCE_INTERVAL = 0.15


def path_exists(path: Path) -> bool:
    """Path.exists() returns False for broken symlinks."""
    return os.path.lexists(path)


def find_system_settings() -> Path:
    override = os.environ.get("VSCODE_USER_SETTINGS")
    if override:
        return Path(override).expanduser().resolve()

    if sys.platform == "win32":
        appdata = os.environ.get("APPDATA")
        if not appdata:
            raise RuntimeError("%APPDATA% is unavailable.")

        root = Path(appdata)
        candidates = [
            root / "Code" / "User" / "settings.json",
            root / "Code - OSS" / "User" / "settings.json",
        ]

    elif sys.platform == "darwin":
        root = Path.home() / "Library" / "Application Support"
        candidates = [
            root / "Code" / "User" / "settings.json",
            root / "Code - OSS" / "User" / "settings.json",
        ]

    else:
        root = Path.home() / ".config"
        candidates = [
            root / "Code - OSS" / "User" / "settings.json",
            root / "Code" / "User" / "settings.json",
        ]

    for candidate in candidates:
        if candidate.parent.exists():
            return candidate

    raise RuntimeError(
        "Cannot locate VS Code / Code - OSS User directory.\n"
        "Set VSCODE_USER_SETTINGS to the full settings.json path."
    )


def component_path(name: str) -> Path:
    path = COMPONENT_ROOT / name

    if not path.is_dir():
        raise RuntimeError(f'Component not found: "{name}"')

    return path


def combination_name(components: list[str]) -> str:
    return "-".join(Path(component).name for component in components)


def generated_settings_path(components: list[str]) -> Path:
    return DEPLOY_ROOT / combination_name(components) / "settings.json"


def run_compose(components: list[str]) -> None:
    command = [
        sys.executable,
        str(COMPOSE_SCRIPT),
        *components,
    ]

    print(f"[compose] {' '.join(components)}")

    subprocess.run(
        command,
        cwd=PROJECT_ROOT,
        check=True,
    )


def watched_roots(components: list[str]) -> list[Path]:
    roots: list[Path] = [
        COMPONENT_ROOT / "common.settings.jsonc",
        COMPONENT_ROOT / "common.extensions.txt",
        COMPOSE_SCRIPT,
    ]

    roots.extend(component_path(component) for component in components)

    return roots


def snapshot(roots: list[Path]) -> dict[Path, tuple[int, int]]:
    result: dict[Path, tuple[int, int]] = {}

    for root in roots:
        if root.is_file():
            files = [root]
        elif root.is_dir():
            files = [
                path
                for path in root.rglob("*")
                if path.is_file()
            ]
        else:
            continue

        for path in files:
            try:
                stat = path.stat()
            except FileNotFoundError:
                continue

            result[path] = (
                stat.st_mtime_ns,
                stat.st_size,
            )

    return result


class SettingsPreview:
    def __init__(self, system_settings: Path, generated_settings: Path):
        self.system_settings = system_settings
        self.generated_settings = generated_settings.resolve()

        self.backup = system_settings.with_name(
            system_settings.name + ".preview-backup"
        )
        self.state = system_settings.with_name(
            system_settings.name + ".preview-state.json"
        )

        self.active = False

    def recover_stale_preview(self) -> None:
        # Crash after backup creation but before state creation.
        if path_exists(self.backup) and not self.state.exists():
            print(f"[recover] Found orphan backup:")
            print(f"          {self.backup}")
            print(f"[recover] Restoring to:")
            print(f"          {self.system_settings}")

            if path_exists(self.system_settings):
                self.system_settings.unlink()

            os.replace(self.backup, self.system_settings)

            print("[recover] Original settings restored.")
            return

        if not self.state.exists():
            return

        print("[recover] Found stale preview session.")

        try:
            state = json.loads(
                self.state.read_text(encoding="utf-8")
            )
            had_original = bool(state["had_original"])
        except Exception as exc:
            raise RuntimeError(
                f"Invalid preview state: {self.state}"
            ) from exc

        if path_exists(self.system_settings):
            if self.system_settings.is_dir():
                raise RuntimeError(
                    f"Refusing to remove directory: {self.system_settings}"
                )

            self.system_settings.unlink()

        if had_original:
            if not path_exists(self.backup):
                raise RuntimeError(
                    f"Preview backup is missing: {self.backup}"
                )

            os.replace(self.backup, self.system_settings)

        elif path_exists(self.backup):
            self.backup.unlink()

        self.state.unlink()

        print("[recover] Previous preview state restored.")

    def start(self) -> None:
        self.recover_stale_preview()

        self.system_settings.parent.mkdir(
            parents=True,
            exist_ok=True,
        )

        had_original = path_exists(self.system_settings)

        if path_exists(self.backup):
            raise RuntimeError(
                f"Backup already exists: {self.backup}"
            )

        if had_original:
            print("[backup] Backing up VS Code settings:")
            print(f"         {self.system_settings}")
            print(f"      -> {self.backup}")

            os.replace(
                self.system_settings,
                self.backup,
            )

            print("[backup] Done.")
        else:
            print(
                f"[backup] No existing settings.json: "
                f"{self.system_settings}"
            )

        # State is deliberately persisted before creating the symlink,
        # so an interrupted setup can be recovered on the next launch.
        self.state.write_text(
            json.dumps(
                {
                    "had_original": had_original,
                    "generated_settings": str(
                        self.generated_settings
                    ),
                },
                indent=2,
            ),
            encoding="utf-8",
        )

        try:
            self.system_settings.symlink_to(
                self.generated_settings,
                target_is_directory=False,
            )
        except Exception:
            self.restore()
            raise

        self.active = True

        print(
            f"[preview] {self.system_settings}\n"
            f"       -> {self.generated_settings}"
        )

    def restore(self) -> None:
        if not self.state.exists() and not self.active:
            return

        print("\n[restore] Restoring VS Code settings...")

        had_original = False

        if self.state.exists():
            try:
                state = json.loads(
                    self.state.read_text(encoding="utf-8")
                )
                had_original = bool(state["had_original"])
            except Exception:
                # Do not destroy the backup if state is damaged.
                print(
                    f"[restore] Cannot parse state file: {self.state}",
                    file=sys.stderr,
                )
                return

        if path_exists(self.system_settings):
            if self.system_settings.is_symlink():
                self.system_settings.unlink()
            else:
                print(
                    "[restore] settings.json is no longer the preview "
                    "symlink; refusing to overwrite it.",
                    file=sys.stderr,
                )
                return

        if had_original:
            if not path_exists(self.backup):
                print(
                    f"[restore] Backup missing: {self.backup}",
                    file=sys.stderr,
                )
                return

            os.replace(
                self.backup,
                self.system_settings,
            )
        elif path_exists(self.backup):
            self.backup.unlink()

        if self.state.exists():
            self.state.unlink()

        self.active = False

        print("[restore] Done.")


def parse_args() -> list[str]:
    parser = argparse.ArgumentParser(
        description="Live preview VS Code composed settings."
    )

    parser.add_argument(
        "components",
        nargs="+",
        help=(
            "Same component arguments as compose.py, e.g. "
            "computer/rog_7945hx_4080 language/rust project/rust_learn"
        ),
    )

    return parser.parse_args().components


def main() -> int:
    components = parse_args()

    if not COMPOSE_SCRIPT.is_file():
        raise RuntimeError(
            f"compose.py not found: {COMPOSE_SCRIPT}"
        )

    # Validate component paths before touching the real settings.
    for component in components:
        component_path(component)

    generated_settings = generated_settings_path(components)

    # Generate a valid target before replacing settings.json.
    run_compose(components)

    if not generated_settings.is_file():
        raise RuntimeError(
            "compose.py completed, but generated settings were not found:\n"
            f"{generated_settings}"
        )

    system_settings = find_system_settings()

    preview = SettingsPreview(
        system_settings=system_settings,
        generated_settings=generated_settings,
    )

    stop = False

    def request_stop(signum=None, frame=None) -> None:
        nonlocal stop
        stop = True

    signal.signal(signal.SIGINT, request_stop)

    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, request_stop)

    preview.start()

    roots = watched_roots(components)
    previous = snapshot(roots)

    print("[watch] Watching:")
    for root in roots:
        print(f"        {root}")

    print("[watch] Ctrl+C to stop.")

    try:
        while not stop:
            time.sleep(POLL_INTERVAL)

            current = snapshot(roots)

            if current == previous:
                continue

            # Editors commonly write via temporary file + rename.
            # Give the save operation a short time to settle.
            time.sleep(DEBOUNCE_INTERVAL)

            current = snapshot(roots)
            previous = current

            try:
                run_compose(components)
                print("[watch] Preview updated.")
            except subprocess.CalledProcessError as exc:
                print(
                    f"[watch] compose.py failed ({exc.returncode}); "
                    "keeping the previous preview.",
                    file=sys.stderr,
                )

    finally:
        preview.restore()

    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"error: {exc}", file=sys.stderr)
        raise SystemExit(1)
