# Dotfiles

Personal development environment configuration.

## Font

[Maple Mono NF CN](https://github.com/subframe7536/maple-font).

### Windows

Install with [Scoop](https://scoop.sh/):

```bash
scoop bucket add nerd-fonts
scoop install Maple-Mono-NF-CN
```

Update:

```bash
scoop update Maple-Mono-NF-CN
```

### Arch Linux

Install from AUR:

```bash
paru -S ttf-maplemono-nf-cn-unhinted
```

Update:

```bash
paru -Syu
```

Verify:

```bash
fc-match "Maple Mono NF CN"
```

## Configuration

- [VS Code](./vscode/README.md)
- [OpenCode](./opencode/README.md)
