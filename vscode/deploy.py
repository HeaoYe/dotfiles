from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path


SCRIPT_ROOT = Path(__file__).resolve().parent
COMPOSE_SCRIPT = SCRIPT_ROOT / "compose.py"

PROJECT_ROOT = Path.cwd()
DEPLOY_ROOT = PROJECT_ROOT / ".deploy" / "vscode"


def parse_args() -> tuple[str, list[str]]:
    parser = argparse.ArgumentParser(
        description="Deploy composed VS Code configuration to a Profile."
    )

    parser.add_argument(
        "--profile",
        required=True,
        help="Target VS Code Profile name.",
    )

    parser.add_argument(
        "components",
        nargs="+",
        help=(
            "Same component arguments as compose.py, e.g. "
            "computer/rog_7945hx_4080 language/rust project/rust_learn"
        ),
    )

    args = parser.parse_args()

    return args.profile, args.components


def combination_name(components: list[str]) -> str:
    return "-".join(Path(component).name for component in components)


def run_compose(components: list[str]) -> Path:
    print(f"[compose] {' '.join(components)}")

    subprocess.run(
        [
            sys.executable,
            str(COMPOSE_SCRIPT),
            *components,
        ],
        cwd=PROJECT_ROOT,
        check=True,
    )

    output = (
        DEPLOY_ROOT
        / combination_name(components)
    )

    settings = output / "settings.json"
    extensions = output / "extensions.txt"

    if not settings.is_file():
        raise RuntimeError(
            f"Generated settings not found: {settings}"
        )

    if not extensions.is_file():
        raise RuntimeError(
            f"Generated extensions not found: {extensions}"
        )

    return output


def find_vscode_cli() -> str:
    override = os.environ.get("VSCODE_CLI")

    if override:
        return override

    # Prefer Code - OSS on Linux.
    candidates = (
        ("code-oss", "code", "code-insiders")
        if sys.platform != "win32"
        else ("code", "code-oss", "code-insiders")
    )

    for name in candidates:
        executable = shutil.which(name)

        if executable:
            return executable

    raise RuntimeError(
        "Cannot find VS Code CLI.\n"
        "Set VSCODE_CLI to the executable path."
    )


def ensure_profile(
    cli: str,
    profile: str,
) -> None:
    print(
        f'[profile] Opening "{profile}". '
        "It will be created if it does not exist."
    )

    subprocess.run(
        [
            cli,
            "--profile",
            profile,
            "--new-window",
        ],
        check=True,
    )


def load_extensions(path: Path) -> list[str]:
    result: list[str] = []

    for raw_line in path.read_text(
        encoding="utf-8"
    ).splitlines():
        line = raw_line.strip()

        if not line or line.startswith("#"):
            continue

        result.append(line)

    return result


def install_extensions(
    cli: str,
    profile: str,
    extensions: list[str],
) -> list[str]:
    print(
        f"[extensions] Installing {len(extensions)} "
        f'extension(s) into "{profile}"...'
    )

    failed: list[str] = []

    for extension in extensions:
        print(f"[extensions] {extension}")

        result = subprocess.run(
            [
                cli,
                "--profile",
                profile,
                "--install-extension",
                extension,
            ],
            check=False,
        )

        if result.returncode != 0:
            failed.append(extension)

    if failed:
        print(
            f"[extensions] {len(failed)} extension(s) failed.",
            file=sys.stderr,
        )
    else:
        print("[extensions] Done.")

    return failed


def make_settings_guide(
    profile: str,
    combination: str,
    settings: Path,
    failed_extensions: list[str],
) -> str:
    lines = [
        "VS Code Profile Deployment",
        "==========================",
        "",
        f"Profile:     {profile}",
        f"Composition: {combination}",
        "",
        "Extensions",
        "----------",
    ]

    if failed_extensions:
        lines += [
            "Some extensions failed to install:",
            *[
                f"  - {extension}"
                for extension in failed_extensions
            ],
        ]
    else:
        lines.append(
            "All required extensions were installed successfully."
        )

    lines += [
        "",
        "Settings",
        "--------",
        "",
        "The generated settings.json has been opened in this Profile.",
        "",
        "To deploy it:",
        "",
        "1. Press Ctrl+Shift+P",
        "2. Run: Preferences: Open User Settings (JSON)",
        "3. Copy all contents from the generated settings.json",
        "4. Replace all contents of the Profile's User Settings",
        "5. Save",
        "",
        "Generated settings:",
        str(settings.resolve()),
        "",
    ]

    return "\n".join(lines)


def write_guide(
    output: Path,
    profile: str,
    combination: str,
    failed_extensions: list[str],
) -> Path:
    guide = output / "deploy.txt"

    content = make_settings_guide(
        profile=profile,
        combination=combination,
        settings=output / "settings.json",
        failed_extensions=failed_extensions,
    )

    guide.write_text(
        content,
        encoding="utf-8",
    )

    print(f"[guide] {guide}")

    return guide


def open_guide(
    cli: str,
    profile: str,
    settings: Path,
    guide: Path,
) -> None:
    print("[guide] Opening generated settings and deployment instructions...")

    subprocess.run(
        [
            cli,
            "--profile",
            profile,
            "--reuse-window",
            str(settings),
            str(guide),
        ],
        check=True,
    )


def main() -> int:
    profile, components = parse_args()

    if not COMPOSE_SCRIPT.is_file():
        raise RuntimeError(
            f"compose.py not found: {COMPOSE_SCRIPT}"
        )

    output = run_compose(components)
    combination = combination_name(components)

    cli = find_vscode_cli()

    print(f"[vscode] CLI: {cli}")

    # Official --profile behavior creates an empty Profile
    # when the requested name does not yet exist.
    ensure_profile(
        cli,
        profile,
    )

    extensions = load_extensions(
        output / "extensions.txt"
    )

    failed_extensions = install_extensions(
        cli,
        profile,
        extensions,
    )

    guide = write_guide(
        output,
        profile,
        combination,
        failed_extensions,
    )

    open_guide(
        cli,
        profile,
        output / "settings.json",
        guide,
    )

    print()
    print(
        f'[done] Profile "{profile}" prepared from '
        f'"{combination}".'
    )
    print("[done] Follow deploy.txt to install settings.")

    return 1 if failed_extensions else 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())

    except KeyboardInterrupt:
        print("\nCancelled.", file=sys.stderr)
        raise SystemExit(130)

    except Exception as exc:
        print(f"error: {exc}", file=sys.stderr)
        raise SystemExit(1)
