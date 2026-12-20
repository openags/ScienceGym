"""Build the instruments listed in the public reconstruction guide with Blender."""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import re
import shutil
import subprocess


ROOT = Path(__file__).resolve().parents[1]


def published_builders() -> dict[str, Path]:
    guide = ROOT / "docs/instrument-reconstructions.md"
    links = re.findall(r"\[Builder\]\((\.\./assets/[^)]+\.py)\)",
                       guide.read_text(encoding="utf-8"))
    builders = {}
    for link in links:
        path = (guide.parent / link).resolve()
        if not path.is_relative_to(ROOT / "assets") or not path.is_file():
            raise ValueError(f"Missing published builder: {link}")
        name = path.parent.name
        if name in builders:
            raise ValueError(f"Duplicate instrument name: {name}")
        builders[name] = path
    if not builders:
        raise ValueError("No builders in the reconstruction guide")
    return builders


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("assets", nargs="*", help="Instrument directory names from --list")
    parser.add_argument("--all", action="store_true", help="Build every published instrument")
    parser.add_argument("--list", action="store_true", help="List published instrument names")
    parser.add_argument("--blender", default="blender", help="Blender executable or full path")
    parser.add_argument("--output-root", type=Path,
                        default=Path(os.environ.get("SCIENCEGYM_ASSET_BUILD_ROOT",
                                     ROOT.parent / "ScienceGym_hub/asset_builds")))
    parser.add_argument("--dry-run", action="store_true", help="Print commands without building")
    args = parser.parse_args()
    builders = published_builders()
    if args.list:
        print("\n".join(builders))
        return 0
    if args.all and args.assets:
        parser.error("Choose --all or explicit instrument names")
    selected = list(builders) if args.all else list(dict.fromkeys(args.assets))
    if not selected:
        parser.error("Choose instruments, --all, or --list")
    missing = set(selected) - builders.keys()
    if missing:
        parser.error("Unknown instrument names: " + ", ".join(sorted(missing)))
    executable = shutil.which(args.blender)
    if executable is None and not args.dry_run:
        parser.error("Blender was not found; supply --blender PATH")
    executable = executable or args.blender
    output = args.output_root.resolve()
    if output.is_relative_to(ROOT):
        parser.error("Choose an output directory outside the source repository")
    env = os.environ.copy()
    env["SCIENCEGYM_ASSET_BUILD_ROOT"] = str(output)
    cache = output / "_build_cache"
    logs = output / "_build_logs"
    env.update({k: str(cache) for k in ("TMP", "TEMP", "TMPDIR", "XDG_CACHE_HOME")})
    for key in ("BLENDER_USER_CONFIG", "BLENDER_USER_SCRIPTS", "BLENDER_USER_DATAFILES"):
        env[key] = str(cache / key.lower())
    if not args.dry_run:
        for path in (cache, logs, *(Path(env[k]) for k in
                      ("BLENDER_USER_CONFIG", "BLENDER_USER_SCRIPTS", "BLENDER_USER_DATAFILES"))):
            path.mkdir(parents=True, exist_ok=True)
    failed = []
    for i, name in enumerate(selected, 1):
        command = [executable, "--background", "--factory-startup", "--python-exit-code", "1",
                   "--python", str(builders[name])]
        print(f"[{i}/{len(selected)}] {name}", flush=True)
        if args.dry_run:
            print(subprocess.list2cmdline(command))
            continue
        log = logs / (name + ".log")
        with log.open("wb") as stream:
            result = subprocess.run(command, cwd=ROOT, env=env, stdout=stream,
                                    stderr=subprocess.STDOUT,
                                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        print(f"  {'built' if result.returncode == 0 else 'failed'}: {log}", flush=True)
        if result.returncode:
            failed.append(name)
    if args.dry_run:
        print(f"SCIENCEGYM_ASSET_BUILD_ROOT={output}")
    if failed:
        print("Failed builds: " + ", ".join(failed))
    return int(bool(failed))


if __name__ == "__main__":
    raise SystemExit(main())
