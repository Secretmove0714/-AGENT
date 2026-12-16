"""一次性/可重复的前端内联资源拆分工具。

将 static/*.html 中的 style/script 块提取到 static/css 与 static/js，配合严格
CSP（禁止内联）使用。重复运行时若已无内联块则直接报告无需处理。
"""
from __future__ import annotations

import argparse
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "static"


def extract(name: str, *, html_only_from_git: bool = False) -> tuple[bool, bool]:
    html_path = STATIC / f"{name}.html"
    if html_only_from_git:
        source = subprocess.check_output(
            ["git", "show", f"HEAD:static/{name}.html"],
            cwd=str(ROOT),
            text=True,
            encoding="utf-8",
        )
    else:
        source = html_path.read_text(encoding="utf-8")
    did_style = False
    did_script = False

    def replace_style(match: re.Match[str]) -> str:
        nonlocal did_style
        did_style = True
        if not html_only_from_git:
            css_dir = STATIC / "css"
            css_dir.mkdir(parents=True, exist_ok=True)
            (css_dir / f"{name}.css").write_text(
                match.group(1).strip() + "\n", encoding="utf-8"
            )
        return f'<link rel="stylesheet" href="/static/css/{name}.css">'

    def replace_script(match: re.Match[str]) -> str:
        nonlocal did_script
        did_script = True
        if not html_only_from_git:
            js_dir = STATIC / "js"
            js_dir.mkdir(parents=True, exist_ok=True)
            (js_dir / f"{name}.js").write_text(
                match.group(1).strip() + "\n", encoding="utf-8"
            )
        return f'<script src="/static/js/{name}.js" defer></script>'

    source = re.sub(r"<style>\s*(.*?)\s*</style>", replace_style, source, flags=re.S)
    source = re.sub(r"<script>\s*(.*?)\s*</script>", replace_script, source, flags=re.S)
    if did_style or did_script or html_only_from_git:
        html_path.write_text(source, encoding="utf-8")
    return did_style, did_script


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--html-only-from-git",
        action="store_true",
        help="仅从 HEAD 重建 HTML 外壳（保留已提取的 CSS/JS 文件）",
    )
    args = parser.parse_args()
    for name in ("login", "index", "admin", "system"):
        style, script = extract(name, html_only_from_git=args.html_only_from_git)
        print(f"{name}.html: style={style} script={script}")


if __name__ == "__main__":
    main()
