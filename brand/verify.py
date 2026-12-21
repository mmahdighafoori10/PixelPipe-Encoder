"""Verify PixelPipe's token aliases, CSS/Qt parity, and semantic contrast pairs."""
from __future__ import annotations

import ast
import json
import re
from pathlib import Path

HERE = Path(__file__).resolve().parent
TOKENS = json.loads((HERE / "tokens.json").read_text(encoding="utf-8"))
CSS = (HERE / "theme.css").read_text(encoding="utf-8")
ALIAS = re.compile(r"\{([^{}]+)\}")
VAR = re.compile(r"var\((--[a-z0-9-]+)\)")
DEFINITION = re.compile(r"(--[a-z0-9-]+):\s*([^;]+);")
HEX = re.compile(r"#[a-fA-F0-9]{6}")


def resolve(value, visited: tuple[str, ...] = ()):
    if isinstance(value, str) and (ref := ALIAS.fullmatch(value)):
        path = ref[1]
        assert path not in visited, f"Cyclic token alias: {path}"
        result = TOKENS
        for segment in path.split("."):
            result = result[segment]
        return resolve(result["$value"], (*visited, path))
    if isinstance(value, dict):
        return {key: resolve(child, visited) for key, child in value.items()}
    if isinstance(value, list):
        return [resolve(child, visited) for child in value]
    return value


def leaves(group):
    for key, value in group.items():
        if "$value" in value:
            yield value
        else:
            yield from leaves(value)


def luminance(color: str) -> float:
    def linear(channel: float) -> float:
        return channel / 12.92 if channel <= 0.04045 else ((channel + 0.055) / 1.055) ** 2.4

    r, g, b = [linear(int(color[i:i + 2], 16) / 255) for i in (1, 3, 5)]
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(foreground: str, background: str) -> float:
    low, high = sorted((luminance(foreground), luminance(background)))
    return (high + 0.05) / (low + 0.05)


def css_name(key: str) -> str:
    return re.sub(r"([a-z])([A-Z])", r"\1-\2", key).replace("_", "-").lower()


def verify() -> None:
    tokens = list(leaves(TOKENS))
    for token in tokens:
        value = resolve(token["$value"])
        if token["$type"] == "color":
            assert value["colorSpace"] in {"srgb", "oklch"}
            assert len(value["components"]) == 3 and HEX.fullmatch(value["hex"])

    root = dict(DEFINITION.findall(CSS.split('[data-theme="dark"]', 1)[0]))
    dark = dict(DEFINITION.findall(CSS.split('[data-theme="dark"]', 1)[1].split("}", 1)[0]))
    assert set(VAR.findall(CSS)) <= root.keys(), "Undefined CSS variable"
    style_path = HERE.parent / "src" / "pixelpipe" / "styles.py"
    source = ast.parse(style_path.read_text(encoding="utf-8"))
    native_node = next(
        node.value.args[0]
        for node in source.body
        if isinstance(node, ast.Assign)
        and any(isinstance(target, ast.Name) and target.id == "DARK" for target in node.targets)
    )
    native = ast.literal_eval(native_node)
    for mode in ("light", "dark"):
        for component, roles in TOKENS["component"][mode].items():
            for role, token in roles.items():
                color_name = ALIAS.fullmatch(token["$value"])[1].split(".")[-1]
                variable = f"--pp-{css_name(component)}-{css_name(role)}"
                assert root[variable] == f"var(--pp-{css_name(color_name)})", variable
    for index, token in TOKENS["primitive"]["spacing"].items():
        assert root[f"--pp-space-{index}"] == f"{token['$value']['value']}px"
    for name, token in TOKENS["primitive"]["radius"].items():
        assert root[f"--pp-radius-{name}"] == f"{token['$value']['value']}px"

    checks = [
        ("text", "canvas", 4.5), ("text", "panel", 4.5), ("text", "raised", 4.5),
        ("text", "hover", 4.5), ("text", "selection", 4.5),
        ("secondary", "canvas", 4.5), ("secondary", "panel", 4.5), ("secondary", "raised", 4.5),
        ("disabled", "panel", 4.5), ("inverse", "primary", 4.5),
        ("inverse", "primary_hover", 4.5), ("inverse", "primary_pressed", 4.5),
        ("error", "danger_bg", 4.5), ("error", "danger_hover", 4.5),
        ("info", "canvas", 4.5), ("success", "success_bg", 4.5),
        ("success", "selection", 4.5), ("warning", "warning_bg", 4.5),
        ("focus", "canvas", 3.0), ("focus", "raised", 3.0), ("focus", "selection", 3.0),
        ("control", "raised", 3.0), ("control", "canvas", 3.0), ("control", "panel", 3.0),
        ("progress", "canvas", 3.0),
    ]
    for mode, css in (("light", root), ("dark", dark)):
        colors = {key: resolve(value["$value"])["hex"] for key, value in TOKENS["semantic"]["color"][mode].items()}
        assert {k: css[f"--pp-{css_name(k)}"] for k in colors} == colors, f"{mode}: CSS token mismatch"
        if mode == "dark":
            assert native == colors, "Native dark Qt palette differs from DTCG"
            checks_for_mode = checks + [("text", "progress", 4.5)]
        else:
            checks_for_mode = checks
        ratios = []
        failures = []
        for fg, bg, minimum in checks_for_mode:
            ratio = contrast(colors[fg], colors[bg])
            if ratio < minimum:
                failures.append(f"{fg}/{bg}: {ratio:.2f} < {minimum:.1f}")
            ratios.append((ratio, minimum))
        assert not failures, f"{mode}: " + "; ".join(failures)
        print(
            f"{mode}: {len(ratios)} semantic pairs, text >= "
            f"{min(ratio for ratio, minimum in ratios if minimum == 4.5):.2f}:1, controls >= "
            f"{min(ratio for ratio, minimum in ratios if minimum == 3.0):.2f}:1"
        )

    amber = TOKENS["primitive"]["amber"]
    for shade, minimum in (("500", 4.5), ("600", 3.0)):
        ratio = contrast(amber[shade]["$value"]["hex"], "#FFFFFF")
        assert ratio >= minimum, f"Amber {shade} on white: {ratio:.2f} < {minimum:.1f}"
    print(f"{len(tokens)} DTCG tokens; all aliases, CSS references and native palette match.")


if __name__ == "__main__":
    verify()
