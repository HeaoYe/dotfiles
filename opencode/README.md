# OpenCode

Run from the dotfiles root with Python 3.10+ (standard library only).

## Preview

Windows PowerShell

```powershell
python .\opencode\deploy.py
```

WSL2 (run inside the distribution with Linux Python)

```bash
python3 opencode/deploy.py
```

Check the destination against `opencode debug paths`. The script selects
Windows for native Windows Python and the WSL2 profile for Linux Python.
Run it separately on each system. Windows keeps the default shell. WSL2 uses Bash.

## Install

Review the preview, then repeat the command with the flags it prints.
An existing installation needs `--apply --replace TOKEN` if files would
be overwritten or removed. Changes invalidate the token.

**Replacement discards unmanaged settings in both user config files.**
The installer writes a complete `opencode.jsonc` before removing the sibling
`opencode.json`. No local backup is retained. Check for settings you want
to keep before applying. Other files, credentials and sessions are untouched.
If removal fails, preview again and retry after correcting the error.

```sh
opencode reload
opencode debug config
```

Check the global sources from your home directory. Project directories may add
their own sources. Keep diagnostic output private if it contains credentials.

## Edit

Edit `components/common.jsonc`, then add differences in `windows.jsonc` or
`wsl2.jsonc`. Objects merge recursively. Arrays, including permission lists,
are replaced in full. Keep secrets and private endpoints out of this repository.
To restore a tracked version, check out its components and deploy again.

Components support line comments, block comments and trailing commas.
Comments stay in the source files. The generated JSONC contains only the
merged settings. Run `python opencode/test_deploy.py` to test locally.
