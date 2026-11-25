#!/usr/bin/env python3
"""Gate G0: the static checks every pull request runs. Free, offline, no model calls.

    python3 tools/check.py            # exit 0 pass, 1 fail

What it enforces (CONTRIBUTING.md, "The gates"):

- every plugin in .claude-plugin/marketplace.json exists, and every plugin folder is listed;
- each plugin folder is self-contained: .claude-plugin/plugin.json, README.md (40+ words), LICENSE;
- each skill's SKILL.md frontmatter uses only Agent Skills spec keys, its name matches its folder,
  its description says when to use it and stays under 500 characters, and the body stays short;
- skill names are unique across the repo;
- nothing in a plugin folder is over 256 KiB or binary (except images), and no parquet: fixtures
  live in tests/fixtures/, outside the plugins, so a directory submission is never held;
- a skill that touches Aperiodic says so in its SKILL.md and says how to use your own data;
- every skill has at least three eval cases (claude plugin eval format) and, if it ships scripts,
  known-answer tests under tests/.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SPEC_KEYS = {"name", "description", "license", "compatibility", "metadata", "allowed-tools"}
NAME_RE = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
MAX_DESCRIPTION = 500
MAX_SKILL_LINES = 250
MAX_FILE_BYTES = 256 * 1024
IMAGE_EXT = {".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp"}
TEXT_EXT = {".md", ".py", ".json", ".yaml", ".yml", ".txt", ".csv", ".toml", ".sh", ""}
MIN_EVAL_CASES = 3
MIN_README_WORDS = 40

errors: list[str] = []


def err(where: Path | str, msg: str) -> None:
    rel = where.relative_to(ROOT) if isinstance(where, Path) else where
    errors.append(f"{rel}: {msg}")


def frontmatter(text: str) -> tuple[dict[str, str], str] | None:
    m = re.match(r"^---\n(.*?)\n---\n?(.*)$", text, re.S)
    if not m:
        return None
    fields: dict[str, str] = {}
    key = None
    for line in m.group(1).splitlines():
        top = re.match(r"^([A-Za-z0-9_-]+):\s*(.*)$", line)
        if top and not line.startswith((" ", "\t")):
            key = top.group(1)
            fields[key] = top.group(2).strip()
        elif key is not None:  # folded or nested continuation
            fields[key] = (fields[key] + " " + line.strip()).strip()
    return fields, m.group(2)


def unquote(value: str) -> str:
    value = value.strip()
    if value[:1] in {">", "|"}:
        value = value[1:].lstrip("-+").strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
        value = value[1:-1]
    return value


def check_skill(skill_dir: Path, plugin_dir: Path, seen: dict[str, Path]) -> None:
    md = skill_dir / "SKILL.md"
    if not md.exists():
        err(skill_dir, "no SKILL.md")
        return
    text = md.read_text(encoding="utf-8")
    parsed = frontmatter(text)
    if parsed is None:
        err(md, "no YAML frontmatter")
        return
    fields, body = parsed
    extra = set(fields) - SPEC_KEYS
    if extra:
        err(md, f"frontmatter keys outside the Agent Skills spec: {sorted(extra)} "
                "(claude.ai uploads reject them)")
    name = unquote(fields.get("name", ""))
    if name != skill_dir.name:
        err(md, f"name '{name}' must equal the folder name '{skill_dir.name}'")
    if not NAME_RE.match(name) or len(name) > 64:
        err(md, f"name '{name}' must be 1-64 chars of a-z, 0-9 and single hyphens")
    if "claude" in name or "anthropic" in name:
        err(md, "name must not contain 'claude' or 'anthropic'")
    if name in seen:
        err(md, f"skill name '{name}' also used in {seen[name].relative_to(ROOT)}")
    seen[name] = skill_dir
    desc = unquote(fields.get("description", ""))
    if not desc:
        err(md, "description is empty")
    if len(desc) > MAX_DESCRIPTION:
        err(md, f"description is {len(desc)} chars; keep it under {MAX_DESCRIPTION} "
                "(Codex trims the whole skill list at 8,000)")
    if not re.search(r"\buse (this skill )?when\b", desc, re.I):
        err(md, "description must say when to use it ('Use when ...')")
    lines = text.count("\n") + 1
    if lines > MAX_SKILL_LINES:
        err(md, f"{lines} lines; keep SKILL.md under {MAX_SKILL_LINES} and move detail to references/")

    # Aperiodic disclosure: a skill that touches it says so, and says how to swap it out.
    touches = any(
        re.search(r"aperiodic", p.read_text(encoding="utf-8", errors="ignore"), re.I)
        for p in skill_dir.rglob("*")
        if p.is_file() and p.suffix in TEXT_EXT and "__pycache__" not in p.parts
    )
    if touches:
        if not re.search(r"Aperiodic", body):
            err(md, "a file in this skill uses Aperiodic; SKILL.md must say so")
        if not re.search(r"your own data", body, re.I):
            err(md, "a skill that uses Aperiodic must say how to use your own data")

    # Evals: case folders named <skill>--<case> under the plugin's evals/.
    cases = [p for p in (plugin_dir / "evals").glob(f"{name}--*") if p.is_dir()]
    if len(cases) < MIN_EVAL_CASES:
        err(skill_dir, f"{len(cases)} eval case(s) in {plugin_dir.name}/evals/{name}--*; "
                       f"need {MIN_EVAL_CASES}")
    # Known-answer tests for scripts.
    scripts = list((skill_dir / "scripts").glob("*.py")) if (skill_dir / "scripts").exists() else []
    if scripts and not list((ROOT / "tests").glob(f"test_{name.replace('-', '_')}*.py")):
        err(skill_dir, f"ships scripts but has no tests/test_{name.replace('-', '_')}*.py")


def check_plugin(plugin_dir: Path, seen: dict[str, Path]) -> None:
    manifest = plugin_dir / ".claude-plugin" / "plugin.json"
    if not manifest.exists():
        err(plugin_dir, "no .claude-plugin/plugin.json")
    else:
        data = json.loads(manifest.read_text())
        if data.get("name") != plugin_dir.name:
            err(manifest, f"name '{data.get('name')}' must equal the folder '{plugin_dir.name}'")
    readme = plugin_dir / "README.md"
    if not readme.exists():
        err(plugin_dir, "no README.md")
    else:
        prose = re.sub(r"```.*?```", "", readme.read_text(), flags=re.S)
        if len(prose.split()) < MIN_README_WORDS:
            err(readme, f"under {MIN_README_WORDS} words of prose (directory rule)")
    if not (plugin_dir / "LICENSE").exists():
        err(plugin_dir, "no LICENSE (directory rule: each plugin folder is self-contained)")
    for p in plugin_dir.rglob("*"):
        if not p.is_file() or "results" in p.parts or "__pycache__" in p.parts:
            continue
        if p.suffix == ".parquet":
            err(p, "parquet inside a plugin folder; move fixtures to tests/fixtures/")
        elif p.stat().st_size > MAX_FILE_BYTES:
            err(p, f"{p.stat().st_size // 1024} KiB; files in a plugin stay under 256 KiB")
        elif p.suffix not in TEXT_EXT | IMAGE_EXT:
            err(p, f"unexpected file type '{p.suffix}' in a plugin folder")
    skills = plugin_dir / "skills"
    if not skills.exists():
        err(plugin_dir, "no skills/ folder")
        return
    for skill_dir in sorted(d for d in skills.iterdir() if d.is_dir()):
        check_skill(skill_dir, plugin_dir, seen)


def main() -> int:
    market = ROOT / ".claude-plugin" / "marketplace.json"
    if not market.exists():
        err(market, "missing")
        print("\n".join(errors))
        return 1
    data = json.loads(market.read_text())
    listed = {}
    for entry in data.get("plugins", []):
        src = entry.get("source", "")
        if not isinstance(src, str) or not src.startswith("./plugins/"):
            err(market, f"plugin '{entry.get('name')}' source must be ./plugins/<name>")
            continue
        listed[entry["name"]] = ROOT / src
    on_disk = {d.name: d for d in (ROOT / "plugins").iterdir() if d.is_dir()} \
        if (ROOT / "plugins").exists() else {}
    for name in sorted(set(on_disk) - set(listed)):
        err(on_disk[name], "plugin folder not listed in marketplace.json")
    seen: dict[str, Path] = {}
    for name, path in sorted(listed.items()):
        if not path.exists():
            err(market, f"plugin '{name}' points at {path.relative_to(ROOT)}, which does not exist")
            continue
        if path.name != name:
            err(market, f"plugin '{name}' must live in plugins/{name}")
        check_plugin(path, seen)
    import subprocess
    if subprocess.run([sys.executable, str(ROOT / "tools" / "sync_shared.py"), "--check"]).returncode:
        errors.append("a skill's scripts/qsio.py differs from tools/shared/qsio.py")
    if subprocess.run([sys.executable, str(ROOT / "tools" / "build_index.py"), "--check"]).returncode:
        errors.append("skills.json or the README's use-cases section is out of date")
    if errors:
        print(f"G0 static checks: {len(errors)} problem(s)")
        print("\n".join(f"  - {e}" for e in errors))
        return 1
    print(f"G0 static checks: ok ({len(listed)} plugin(s), {len(seen)} skill(s))")
    return 0


if __name__ == "__main__":
    sys.exit(main())
