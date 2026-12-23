"""Preview or install one user-level OpenCode configuration."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import tempfile
from pathlib import Path

COMPONENTS = Path(__file__).resolve().parent / "components"


def merge(base: dict, override: dict) -> dict:
    result = base.copy()
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            value = merge(result[key], value)
        result[key] = value
    return result


def parse_jsonc(text: str) -> dict:
    # Mask comments without moving line/column positions or touching strings.
    chars = list(text)
    decoder = json.JSONDecoder()
    last = None
    i = 0
    while i < len(text):
        if text[i] in " \r\n\t":
            i += 1
            continue
        if text.startswith(("//", "/*"), i):
            if text[i + 1] == "/":
                end = text.find("\n", i)
                if end == -1:
                    end = len(text)
            else:
                end = text.find("*/", i + 2)
                if end == -1:
                    raise json.JSONDecodeError("Unclosed comment", text, i)
                end += 2
            for j in range(i, end):
                if chars[j] not in "\r\n":
                    chars[j] = " "
            i = end
            continue
        if text[i] in "]}" and last is not None and text[last] == ",":
            chars[last] = " "
        if text[i] == "," and last is not None and text[last] in "[{":
            raise json.JSONDecodeError("Unexpected comma", text, i)
        last = i
        if text[i] == '"':
            _, i = decoder.raw_decode(text, i)
        else:
            i += 1

    data = json.loads("".join(chars))
    if not isinstance(data, dict):
        raise ValueError("Expected a top-level object")
    return data


def compose(profile: str) -> bytes:
    def load(name: str) -> dict:
        path = COMPONENTS / f"{name}.jsonc"
        try:
            return parse_jsonc(path.read_text(encoding="utf-8-sig"))
        except ValueError as exc:
            raise ValueError(f"{path}: {exc}") from exc

    config = merge(load("common"), load(profile))
    return (json.dumps(config, indent=2, ensure_ascii=False, allow_nan=False) + "\n").encode()


def read(path: Path) -> bytes | None:
    if path.is_symlink():
        raise ValueError(f"Refusing symlink: {path}")
    return path.read_bytes() if path.exists() else None


def deploy(root: Path, profile: str, apply: bool, replace: str | None) -> None:
    target = root / "opencode.jsonc"
    legacy = root / "opencode.json"
    new = compose(profile)
    old, other = read(target), read(legacy)
    if old == new and other is None:
        print(f"Already current: {target}")
        return

    print(f"Profile: {profile}")
    if old != new:
        print("Create" if old is None else "Replace", target)
        print(new.decode())
    if other is not None:
        print("Remove", legacy)
    # Require a preview of the exact local files and intended output.
    digest = hashlib.sha256()
    for item in (os.fsencode(root), old, other, new):
        digest.update(b"-" if item is None else hashlib.sha256(item).hexdigest().encode())
    token = digest.hexdigest()[:12]
    destructive = other is not None or (old is not None and old != new)
    if not apply:
        print("Preview only. To install, append --apply" +
              (f" --replace {token}" if destructive else ""))
        return
    if (destructive or replace is not None) and token != replace:
        raise ValueError("Preview again before replacing existing configuration.")

    root.mkdir(parents=True, exist_ok=True)
    if old != new:
        with tempfile.NamedTemporaryFile(dir=root, delete=False) as tmp:
            stage = Path(tmp.name)
        try:
            stage.write_bytes(new)
            if (read(target), read(legacy)) != (old, other):
                raise ValueError("Local files changed. Preview again.")
            os.replace(stage, target)
        finally:
            stage.unlink(missing_ok=True)
    if other is not None:
        if read(legacy) != other or read(target) != new:
            raise ValueError("Local files changed. Preview again.")
        legacy.unlink()
    print("Installed. Run opencode reload and opencode debug config.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--replace", help="confirmation from preview")
    args = parser.parse_args()
    if args.replace and not args.apply:
        parser.error("--replace requires --apply")
    if os.name == "nt":
        profile = "windows"
    elif sys.platform == "linux":
        profile = "wsl2"
    else:
        parser.error("Run on Windows or WSL2.")
    if any(os.getenv(k) for k in ("OPENCODE_CONFIG", "OPENCODE_CONFIG_DIR", "OPENCODE_CONFIG_CONTENT")):
        parser.error("Custom OpenCode configuration detected. Check paths before deploying.")
    base = Path(os.getenv("XDG_CONFIG_HOME") or Path.home() / ".config")
    if not base.is_absolute():
        parser.error("Expected an absolute config directory.")
    try:
        deploy(base / "opencode", profile, args.apply, args.replace)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
