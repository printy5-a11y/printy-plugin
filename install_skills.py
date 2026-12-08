"""CLI installer to copy print design AI Agent Skills into Claude Code, Cursor, Antigravity, or custom directories."""

from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
SKILLS_SRC_DIR = BASE_DIR / "skills"

PRESET_LOCAL_DIRS: dict[str, Path] = {
    "claude": Path(".claude/skills"),
    "cursor": Path(".cursor/skills"),
    "antigravity": Path(".agent/skills"),
}

PRESET_GLOBAL_DIRS: dict[str, Path] = {
    "claude": Path.home() / ".claude" / "skills",
    "cursor": Path.home() / ".cursor" / "skills",
    "antigravity": Path.home() / ".gemini" / "antigravity" / "skills",
}


def discover_skills(skills_dir: Path = SKILLS_SRC_DIR) -> dict[str, Path]:
    """Return mapping of {skill_name: skill_folder_path} for all valid skills."""
    found: dict[str, Path] = {}
    if not skills_dir.is_dir():
        return found
    for child in sorted(skills_dir.iterdir()):
        if child.is_dir() and (child / "SKILL.md").is_file():
            found[child.name] = child
    return found


def parse_frontmatter(skill_md: Path) -> tuple[str, str]:
    """Extract name and description from YAML frontmatter without external YAML dependency."""
    text = skill_md.read_text(encoding="utf-8")
    name = skill_md.parent.name
    description = ""
    if text.startswith("---"):
        parts = text.split("---", 2)
        if len(parts) >= 3:
            for line in parts[1].splitlines():
                stripped = line.strip()
                if stripped.startswith("name:"):
                    name = stripped.split(":", 1)[1].strip().strip("\"'")
                elif stripped.startswith("description:"):
                    description = stripped.split(":", 1)[1].strip().strip("\"'")
    return name, description


def resolve_target_dir(target: str | None, preset: str, is_global: bool) -> Path:
    if target:
        return Path(target).expanduser().resolve()
    if is_global:
        return PRESET_GLOBAL_DIRS[preset].resolve()
    return (Path.cwd() / PRESET_LOCAL_DIRS[preset]).resolve()


def install_skills(
    selected: list[str] | None = None,
    target_dir: Path | None = None,
    force: bool = False,
    dry_run: bool = False,
) -> list[Path]:
    """Copy selected (or all) skill folders into target_dir."""
    available = discover_skills()
    if not available:
        raise FileNotFoundError(f"No skills found under {SKILLS_SRC_DIR}")

    names_to_install = selected if selected else list(available.keys())
    unknown = [n for n in names_to_install if n not in available]
    if unknown:
        raise ValueError(
            f"Unknown skill(s): {', '.join(unknown)}. Available: {', '.join(available.keys())}"
        )

    dest_root = target_dir or (Path.cwd() / PRESET_LOCAL_DIRS["claude"]).resolve()
    installed_paths: list[Path] = []

    if not dry_run:
        dest_root.mkdir(parents=True, exist_ok=True)
        shared_src = SKILLS_SRC_DIR / "_shared"
        if shared_src.is_dir():
            shared_dst = dest_root / "_shared"
            if shared_dst.exists() and force:
                shutil.rmtree(shared_dst)
            if not shared_dst.exists():
                shutil.copytree(shared_src, shared_dst)
                print(f"[INSTALLED] _shared knowledge base -> {shared_dst}")

    for skill_name in names_to_install:
        src = available[skill_name]
        dst = dest_root / skill_name
        if dst.exists():
            if not force:
                print(f"[SKIP] {skill_name} already exists at {dst} (use --force to overwrite)")
                installed_paths.append(dst)
                continue
            if not dry_run:
                shutil.rmtree(dst)

        if dry_run:
            print(f"[DRY-RUN] Would copy {src} -> {dst}")
        else:
            shutil.copytree(src, dst)
            print(f"[INSTALLED] {skill_name} -> {dst / 'SKILL.md'}")
        installed_paths.append(dst)

    return installed_paths


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Install AI Print-Ready Design Plugin skills into Claude Code, Cursor, Antigravity, or a custom folder."
    )
    parser.add_argument(
        "--list",
        action="store_true",
        help="List all available skills and exit.",
    )
    parser.add_argument(
        "--skills",
        nargs="+",
        default=None,
        help="Specific skill folder names to install (default: all skills).",
    )
    parser.add_argument(
        "--target",
        default=None,
        help="Custom destination directory (overrides --preset).",
    )
    parser.add_argument(
        "--preset",
        choices=["claude", "cursor", "antigravity"],
        default="claude",
        help="Target platform directory preset (default: claude -> .claude/skills).",
    )
    parser.add_argument(
        "--global",
        dest="is_global",
        action="store_true",
        help="Install into the user's global home skills folder for the chosen --preset.",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Overwrite existing installed skill folders.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Preview installation without writing files.",
    )
    args = parser.parse_args()

    available = discover_skills()
    if args.list:
        print("Available Print Design Agent Skills:")
        for folder_name, folder_path in available.items():
            skill_name, desc = parse_frontmatter(folder_path / "SKILL.md")
            print(f"  - {skill_name} ({folder_name}): {desc}")
        return 0

    target_dir = resolve_target_dir(args.target, args.preset, args.is_global)
    try:
        install_skills(
            selected=args.skills,
            target_dir=target_dir,
            force=args.force,
            dry_run=args.dry_run,
        )
        return 0
    except (ValueError, FileNotFoundError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
