# VS Code

## Compose

```bash
python /path/to/dotfiles/vscode/compose.py \
    computer/rog_7945hx_4080 \
    language/rust \
    project/rust_learn
```

Output:

```text
.deploy/vscode/rog_7945hx_4080-rust-rust_learn/
├── settings.json
└── extensions.txt
```

`common.setting.jsonc` and `common.extensions.txt` are included automatically.

Later components override earlier components.

## Preview

```bash
python /path/to/dotfiles/vscode/preview.py \
    computer/rog_7945hx_4080 \
    language/rust \
    project/rust_learn
```

- Backup current User `settings.json`
- Link generated `settings.json`
- Re-compose on component changes
- `Ctrl+C` to restore original settings

## Deploy

```bash
python /path/to/dotfiles/vscode/deploy.py \
    --profile RustLearn \
    computer/rog_7945hx_4080 \
    language/rust \
    project/rust_learn
```

Then:

```text
Ctrl+Shift+P
Preferences: Open User Settings (JSON)
```

Copy the generated `settings.json` into the Profile User Settings and save.

Extensions are installed automatically.

## Common Combinations

RustLearn:

```text
computer/rog_7945hx_4080
language/rust
project/rust_learn
```

CPUPathTracing:

```text
computer/rog_7945hx_4080
language/cpp
project/cpu_path_tracing
```

## Naming

```text
component:   snake_case
composition: component-component-component
```
