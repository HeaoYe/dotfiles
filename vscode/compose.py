from __future__ import annotations

import argparse
import copy
import json
import re
from dataclasses import dataclass, field
from pathlib import Path


# =============================================================================
# JSONC model / parser
# =============================================================================

@dataclass
class Token:
    kind: str
    text: str
    start: int
    end: int
    line: int
    end_line: int


@dataclass
class Node:
    # object: recursively mergeable
    # raw: scalar or array, replaced as a whole
    kind: str
    raw: str = ""
    properties: list["Property"] = field(default_factory=list)
    closing_comments: list[str] = field(default_factory=list)


@dataclass
class Property:
    key: str
    key_raw: str
    value: Node
    leading_comments: list[str] = field(default_factory=list)
    trailing_comment: str | None = None


class JsoncParser:
    def __init__(self, text: str, path: Path):
        self.text = text
        self.path = path
        self.tokens = self._tokenize(text)
        self.index = 0

    @staticmethod
    def _tokenize(text: str) -> list[Token]:
        result: list[Token] = []
        i = 0
        line = 1

        def emit(kind: str, start: int, end: int, start_line: int) -> None:
            token_text = text[start:end]
            result.append(
                Token(
                    kind=kind,
                    text=token_text,
                    start=start,
                    end=end,
                    line=start_line,
                    end_line=start_line + token_text.count("\n"),
                )
            )

        while i < len(text):
            ch = text[i]

            if ch.isspace():
                if ch == "\n":
                    line += 1
                i += 1
                continue

            start = i
            start_line = line

            # // comment
            if ch == "/" and i + 1 < len(text) and text[i + 1] == "/":
                i += 2
                while i < len(text) and text[i] not in "\r\n":
                    i += 1
                emit("COMMENT", start, i, start_line)
                continue

            # /* comment */
            if ch == "/" and i + 1 < len(text) and text[i + 1] == "*":
                i += 2
                while i + 1 < len(text):
                    if text[i] == "*" and text[i + 1] == "/":
                        i += 2
                        break
                    if text[i] == "\n":
                        line += 1
                    i += 1
                else:
                    raise ValueError("unterminated block comment")
                emit("COMMENT", start, i, start_line)
                continue

            # JSON string
            if ch == '"':
                i += 1
                escaped = False
                while i < len(text):
                    cur = text[i]
                    if cur == "\n":
                        line += 1
                    if escaped:
                        escaped = False
                    elif cur == "\\":
                        escaped = True
                    elif cur == '"':
                        i += 1
                        break
                    i += 1
                else:
                    raise ValueError("unterminated string")
                emit("STRING", start, i, start_line)
                continue

            if ch in "{}[]:,":
                i += 1
                emit(ch, start, i, start_line)
                continue

            # number / true / false / null
            while (
                i < len(text)
                and not text[i].isspace()
                and text[i] not in "{}[]:,/"
            ):
                i += 1

            if i == start:
                raise ValueError(f"unexpected character: {text[i]!r}")

            emit("ATOM", start, i, start_line)

        return result

    def peek(self) -> Token | None:
        if self.index >= len(self.tokens):
            return None
        return self.tokens[self.index]

    def take(self, kind: str | None = None) -> Token:
        token = self.peek()
        if token is None:
            raise ValueError(f"{self.path}: unexpected end of file")
        if kind is not None and token.kind != kind:
            raise ValueError(
                f"{self.path}:{token.line}: expected {kind}, got {token.kind}"
            )
        self.index += 1
        return token

    def take_comments(self) -> list[str]:
        comments: list[str] = []
        while self.peek() is not None and self.peek().kind == "COMMENT":
            comments.append(self.take().text)
        return comments

    def parse(self) -> Node:
        # Root-external comments are intentionally ignored. The generated file
        # owns its root-level scope headers.
        self.take_comments()
        root = self.parse_value()
        self.take_comments()

        if self.peek() is not None:
            token = self.peek()
            raise ValueError(
                f"{self.path}:{token.line}: unexpected token {token.text!r}"
            )

        if root.kind != "object":
            raise ValueError(f"{self.path}: root must be a JSON object")

        return root

    def parse_value(self) -> Node:
        token = self.peek()
        if token is None:
            raise ValueError(f"{self.path}: missing value")

        if token.kind == "{":
            return self.parse_object()

        if token.kind == "[":
            return self.parse_array_raw()

        if token.kind in {"STRING", "ATOM"}:
            self.take()
            return Node(kind="raw", raw=token.text)

        raise ValueError(
            f"{self.path}:{token.line}: invalid value starting with {token.text!r}"
        )

    def parse_array_raw(self) -> Node:
        start = self.take("[")
        depth = 1
        end = start

        while depth:
            token = self.take()

            if token.kind == "[":
                depth += 1
            elif token.kind == "]":
                depth -= 1
            elif token.kind == "{":
                self.skip_balanced("{", "}")

            end = token

        # Exact slice preserves all comments and formatting inside the array.
        return Node(kind="raw", raw=self.text[start.start:end.end])

    def skip_balanced(self, opening: str, closing: str) -> None:
        depth = 1
        while depth:
            token = self.take()
            if token.kind == opening:
                depth += 1
            elif token.kind == closing:
                depth -= 1
            elif token.kind == "[":
                self.skip_balanced("[", "]")

    def parse_object(self) -> Node:
        self.take("{")
        properties: list[Property] = []
        pending_comments: list[str] = []

        while True:
            pending_comments.extend(self.take_comments())

            token = self.peek()
            if token is None:
                raise ValueError(f"{self.path}: unterminated object")

            if token.kind == "}":
                self.take()
                return Node(
                    kind="object",
                    properties=properties,
                    closing_comments=pending_comments,
                )

            key_token = self.take("STRING")
            try:
                key = json.loads(key_token.text)
            except json.JSONDecodeError as exc:
                raise ValueError(
                    f"{self.path}:{key_token.line}: invalid object key"
                ) from exc

            self.take(":")
            value = self.parse_value()
            value_end_line = self.tokens[self.index - 1].end_line

            trailing_comment: str | None = None

            # "key": value // comment
            if (
                self.peek() is not None
                and self.peek().kind == "COMMENT"
                and self.peek().line == value_end_line
            ):
                trailing_comment = self.take().text

            comma: Token | None = None
            if self.peek() is not None and self.peek().kind == ",":
                comma = self.take()

            # "key": value, // comment
            if (
                trailing_comment is None
                and comma is not None
                and self.peek() is not None
                and self.peek().kind == "COMMENT"
                and self.peek().line == comma.end_line
            ):
                trailing_comment = self.take().text

            properties.append(
                Property(
                    key=key,
                    key_raw=key_token.text,
                    value=value,
                    leading_comments=pending_comments,
                    trailing_comment=trailing_comment,
                )
            )
            pending_comments = []

            if comma is None:
                pending_comments.extend(self.take_comments())
                if self.peek() is None or self.peek().kind != "}":
                    token = self.peek()
                    where = token.line if token else "EOF"
                    raise ValueError(
                        f"{self.path}:{where}: expected ',' or '}}'"
                    )


def parse_jsonc(path: Path) -> Node:
    return JsoncParser(
        path.read_text(encoding="utf-8-sig"),
        path,
    ).parse()


# =============================================================================
# Settings composition
# =============================================================================

def prop_map(node: Node) -> dict[str, Property]:
    return {prop.key: prop for prop in node.properties}


def merge_node(base: Node, overlay: Node) -> Node:
    # VS Code-like requested granularity:
    # object -> recursive merge
    # array/scalar -> whole replacement
    if base.kind != "object" or overlay.kind != "object":
        return copy.deepcopy(overlay)

    result = copy.deepcopy(base)
    current = prop_map(result)

    for incoming in overlay.properties:
        if incoming.key not in current:
            added = copy.deepcopy(incoming)
            result.properties.append(added)
            current[incoming.key] = added
            continue

        target = current[incoming.key]
        target.value = merge_node(target.value, incoming.value)

        # The overriding source owns comments where it supplied them.
        if incoming.leading_comments:
            target.leading_comments = copy.deepcopy(incoming.leading_comments)
        if incoming.trailing_comment is not None:
            target.trailing_comment = incoming.trailing_comment

        target.key_raw = incoming.key_raw

    if overlay.closing_comments:
        result.closing_comments = copy.deepcopy(overlay.closing_comments)

    return result


def merge_settings(
    layers: list[tuple[str, Path]],
) -> tuple[Node, list[str], dict[str, str], dict[str, str]]:
    parsed = [
        (label, parse_jsonc(path))
        for label, path in layers
    ]

    base_label, base = parsed[0]
    assert base_label == "common"

    result = copy.deepcopy(base)
    base_order = [prop.key for prop in base.properties]
    base_keys = set(base_order)

    # Final provenance for settings that existed in common.
    base_override_owner: dict[str, str] = {}

    # Final owner for top-level settings introduced after common.
    added_owner: dict[str, str] = {}

    for label, overlay in parsed[1:]:
        current = prop_map(result)

        for incoming in overlay.properties:
            if incoming.key in current:
                target = current[incoming.key]
                target.value = merge_node(target.value, incoming.value)

                if incoming.leading_comments:
                    target.leading_comments = copy.deepcopy(
                        incoming.leading_comments
                    )
                if incoming.trailing_comment is not None:
                    target.trailing_comment = incoming.trailing_comment

                target.key_raw = incoming.key_raw
            else:
                result.properties.append(copy.deepcopy(incoming))

            if incoming.key in base_keys:
                base_override_owner[incoming.key] = label
            else:
                # If component C touches a setting first introduced by B,
                # ownership moves to C. It disappears from B's Add By block.
                added_owner[incoming.key] = label

    return result, base_order, base_override_owner, added_owner


# =============================================================================
# Settings rendering
# =============================================================================

def indent_comment(comment: str, indent: str) -> list[str]:
    return [
        indent + line.lstrip()
        for line in (comment.splitlines() or [comment])
    ]


def reindent_raw(raw: str, continuation_indent: str) -> list[str]:
    lines = raw.splitlines()
    if len(lines) <= 1:
        return lines

    source_indent = re.match(r"[ \t]*", lines[-1]).group(0)

    result = [lines[0].rstrip()]
    for line in lines[1:]:
        if not line.strip():
            result.append("")
            continue

        if source_indent and line.startswith(source_indent):
            line = line[len(source_indent):]

        result.append(continuation_indent + line.rstrip())

    return result


def render_node(node: Node, indent_level: int) -> list[str]:
    indent = " " * indent_level

    if node.kind == "raw":
        return reindent_raw(node.raw, indent)

    lines = ["{"]
    for index, prop in enumerate(node.properties):
        child_indent = indent + " " * 4

        for comment in prop.leading_comments:
            lines.extend(indent_comment(comment, child_indent))

        value_lines = render_node(prop.value, indent_level + 4)
        prefix = child_indent + f"{prop.key_raw}: "

        if len(value_lines) == 1:
            line = prefix + value_lines[0]
            if index < len(node.properties) - 1:
                line += ","
            if prop.trailing_comment:
                line += f" {prop.trailing_comment}"
            lines.append(line)
            continue

        lines.append(prefix + value_lines[0])
        lines.extend(value_lines[1:])

        if index < len(node.properties) - 1:
            lines[-1] += ","
        if prop.trailing_comment:
            lines[-1] += f" {prop.trailing_comment}"

    for comment in node.closing_comments:
        lines.extend(
            indent_comment(
                comment,
                indent + " " * 4,
            )
        )

    lines.append(indent + "}")
    return lines


def render_top_property(
    prop: Property,
    provenance: str | None,
) -> list[str]:
    indent = " " * 4
    lines: list[str] = []

    for comment in prop.leading_comments:
        lines.extend(indent_comment(comment, indent))

    value_lines = render_node(prop.value, 4)
    prefix = indent + f"{prop.key_raw}: "

    if len(value_lines) == 1:
        line = prefix + value_lines[0] + ","
        if prop.trailing_comment:
            line += f" {prop.trailing_comment}"
        if provenance:
            line += f' // override by "{provenance}"'
        lines.append(line)
        return lines

    lines.append(prefix + value_lines[0])
    lines.extend(value_lines[1:])

    # Deliberately keep a trailing comma on every generated top-level setting.
    # settings.json accepts it, and it leaves a clean insertion point for VS Code
    # below /* Auto Gen */.
    lines[-1] += ","

    if prop.trailing_comment:
        lines[-1] += f" {prop.trailing_comment}"
    if provenance:
        lines[-1] += f' // override by "{provenance}"'

    return lines


def render_settings(
    result: Node,
    base_order: list[str],
    base_override_owner: dict[str, str],
    added_owner: dict[str, str],
    layers: list[tuple[str, Path]],
) -> str:
    current = prop_map(result)

    sections: list[tuple[str, list[str]]] = [
        (
            "Basic Settings",
            [key for key in base_order if key in current],
        )
    ]

    for label, _ in layers[1:]:
        keys = [
            prop.key
            for prop in result.properties
            if prop.key not in base_order
            and added_owner.get(prop.key) == label
        ]
        if keys:
            sections.append((f'Add By "{label}"', keys))

    lines = ["{"]

    for section_index, (title, keys) in enumerate(sections):
        if section_index:
            lines.append("")

        lines.append(f"    /* {title} */")

        for key in keys:
            provenance = (
                base_override_owner.get(key)
                if section_index == 0
                else None
            )
            lines.extend(
                render_top_property(
                    current[key],
                    provenance,
                )
            )

    lines.append("")
    lines.append("    /* Auto Gen */")
    lines.append("}")
    lines.append("")

    return "\n".join(lines)


# =============================================================================
# Extension composition
# =============================================================================

def load_extensions(path: Path) -> list[str]:
    result: list[str] = []

    for raw in path.read_text(encoding="utf-8-sig").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        result.append(line)

    return result


def render_extensions(
    layers: list[tuple[str, Path]],
) -> str:
    seen: set[str] = set()
    sections: list[tuple[str, list[str]]] = []

    for label, path in layers:
        fresh: list[str] = []

        for extension in load_extensions(path):
            if extension in seen:
                continue
            seen.add(extension)
            fresh.append(extension)

        if fresh:
            title = (
                "Basic Extensions"
                if label == "common"
                else f'Add By "{label}"'
            )
            sections.append((title, fresh))

    lines: list[str] = []

    for index, (title, extensions) in enumerate(sections):
        if index:
            lines.append("")
        lines.append(f"# {title}")
        lines.extend(extensions)

    lines.append("")
    return "\n".join(lines)


# =============================================================================
# Components / CLI
# =============================================================================

def component_name(component: str) -> str:
    normalized = component.replace("\\", "/").rstrip("/")
    return normalized.rsplit("/", 1)[-1]


def main() -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Compose VS Code settings/extensions from common plus ordered "
            "components."
        )
    )
    parser.add_argument(
        "components",
        nargs="*",
        help=(
            "Ordered component paths relative to components/, e.g. "
            "compute/laptop language/cpp project/graphics"
        ),
    )
    args = parser.parse_args()

    vscode_root = Path(__file__).resolve().parent
    components_root = vscode_root / "components"
    project_root = Path.cwd()

    common_settings = components_root / "common.settings.jsonc"
    common_extensions = components_root / "common.extensions.txt"

    if not common_settings.is_file():
        raise SystemExit(
            f"compose: missing required base: {common_settings}"
        )
    if not common_extensions.is_file():
        raise SystemExit(
            f"compose: missing required base: {common_extensions}"
        )

    settings_layers: list[tuple[str, Path]] = [
        ("common", common_settings)
    ]
    extension_layers: list[tuple[str, Path]] = [
        ("common", common_extensions)
    ]

    for component in args.components:
        directory = components_root / component

        if not directory.is_dir():
            raise SystemExit(
                f"compose: component not found: {directory}"
            )

        settings = directory / "settings.jsonc"
        extensions = directory / "extensions.txt"

        if not settings.is_file() and not extensions.is_file():
            raise SystemExit(
                f"compose: component has no settings.jsonc or extensions.txt: "
                f"{directory}"
            )

        if settings.is_file():
            settings_layers.append((component, settings))

        if extensions.is_file():
            extension_layers.append((component, extensions))

    combo = (
        "-".join(component_name(x) for x in args.components)
        if args.components
        else "common"
    )

    output_dir = (
        project_root
        / ".deploy"
        / "vscode"
        / combo
    )
    output_dir.mkdir(parents=True, exist_ok=True)

    try:
        (
            merged,
            base_order,
            base_override_owner,
            added_owner,
        ) = merge_settings(settings_layers)

        settings_text = render_settings(
            merged,
            base_order,
            base_override_owner,
            added_owner,
            settings_layers,
        )

        extensions_text = render_extensions(extension_layers)

    except (OSError, ValueError) as exc:
        raise SystemExit(f"compose: {exc}") from exc

    settings_output = output_dir / "settings.json"
    extensions_output = output_dir / "extensions.txt"

    settings_output.write_text(
        settings_text,
        encoding="utf-8",
        newline="\n",
    )
    extensions_output.write_text(
        extensions_text,
        encoding="utf-8",
        newline="\n",
    )

    print(settings_output)
    print(extensions_output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
