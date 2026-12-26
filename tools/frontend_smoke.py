#!/usr/bin/env python3
from __future__ import annotations

import re
from collections import Counter
from pathlib import Path
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"


def main() -> None:
    index = (WEB / "index.html").read_text(encoding="utf-8")
    teacher = (WEB / "teacher.html").read_text(encoding="utf-8")
    app_js = (WEB / "app.js").read_text(encoding="utf-8")
    teacher_js = (WEB / "teacher.js").read_text(encoding="utf-8")
    style = (WEB / "style.css").read_text(encoding="utf-8")
    errors = []
    icons = {node.get("id") for node in ElementTree.parse(WEB / "icons.svg").iter()}
    for path in WEB.glob("*.html"):
        html = path.read_text(encoding="utf-8")
        for asset in re.findall(r'(?:src|href)="/(static|vendor)/([^"?#]+)', html):
            folder, relative = asset
            directory = WEB if folder == "static" else WEB / "vendor"
            if not (directory / relative).is_file():
                errors.append(f"{path.name}: missing {relative}")
        ids = Counter(re.findall(r'\sid="([^"]+)"', html))
        for name, count in ids.items():
            if count > 1:
                errors.append(f"{path.name}: duplicate id {name}")
        for name in re.findall(r'\s(?:for|aria-controls|aria-labelledby)="([^"]+)"', html):
            for target in name.split():
                if target not in ids:
                    errors.append(f"{path.name}: missing control {target}")
        for icon in re.findall(r'href="/static/icons.svg#([^"]+)"', html):
            if icon not in icons:
                errors.append(f"{path.name}: missing icon {icon}")
    if "cdnjs.cloudflare.com" in index or "cdnjs.cloudflare.com" in teacher:
        errors.append("CDN leftover in HTML")
    scripts = re.findall(r'<script src="/static/([^"?]+)', index)
    for dependency in ("storage.js", "student-auth.js", "editor.js", "statement.js", "practice.js", "catalog.js"):
        if "app.js" not in scripts or dependency not in scripts[:scripts.index("app.js")]:
            errors.append(f"index.html: {dependency} must load before app.js")
    vendor = WEB / "vendor" / "codemirror" / "lib" / "codemirror.min.js"
    license_file = WEB / "vendor" / "codemirror" / "LICENSE"
    if not vendor.is_file():
        errors.append("missing vendored CodeMirror")
    if not license_file.is_file():
        errors.append("missing CodeMirror LICENSE")
    if 'aria-live="polite"' not in index or 'role="progressbar"' not in index:
        errors.append("student page missing live region or progressbar")
    if 'aria-live="polite"' not in teacher:
        errors.append("teacher page missing live region")
    if "X-CSRF-Token" not in app_js or "X-CSRF-Token" not in teacher_js:
        errors.append("frontend missing CSRF header")
    if "localStorage.getItem(\"solved\")" in app_js:
        errors.append("client still treats localStorage.solved as source of truth")
    scroll_calls = [line for line in app_js.splitlines() if ".scrollIntoView(" in line]
    if scroll_calls:
        errors.append("student page has unexpected automatic scrollIntoView calls")
    if "capturePagePosition" not in app_js or "preventScroll" not in app_js:
        errors.append("student check does not preserve page scroll")
    if "scrollToCard" in app_js:
        errors.append("check still auto-scrolls to the explanation card")
    run_bar = index.partition('class="run-bar">')[2].partition("</div>")[0]
    if 'id="result"' not in run_bar:
        errors.append("student verdict must stay inside the run bar")
    if "explain-card" in app_js or "data-show-tests" not in app_js or 'id="check-details"' not in index:
        errors.append("keep the mentor review separate and show test details only on request")
    if "replaceAll(\"\\n\", \" ↵ \")" in app_js or "replaceAll('\\n', ' ↵ ')" in app_js:
        errors.append("preview still uses ↵ instead of a line break")
    if "function ruPlural" not in app_js or "function ruPlural" not in teacher_js:
        errors.append("missing Russian plural helper")
    if "looksLikeSizedTable" not in app_js:
        errors.append("reading guide still treats every n+row sample as two lines")
    if "verdictLabel" not in app_js:
        errors.append("test table still shows English verdicts")
    if "data-view-solution" not in app_js or "solution_views" not in teacher_js:
        errors.append("solution review workflow is missing from frontend")
    if "prefers-reduced-motion" not in style:
        errors.append("missing reduced motion")
    if errors:
        raise SystemExit("\n".join(errors))
    print("frontend smoke ok")


if __name__ == "__main__":
    main()
