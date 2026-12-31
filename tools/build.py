"""Build dist/lapse-plugin.zip (Claude plugin) and dist/lapse.mcpb (Claude Desktop extension)."""
import glob
import os
import zipfile

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
SHARED = ["scripts/lapse.py", "src/lapse/*.py", "LICENSE", "README.md"]
PACKAGES = {
    "lapse-plugin.zip": [".claude-plugin/plugin.json", "hooks/hooks.json",
                         "skills/lapse/SKILL.md"],
    "lapse.mcpb": ["mcpb/manifest.json"],
}


def build(out=os.path.join(ROOT, "dist")):
    os.makedirs(out, exist_ok=True)
    built = []
    for name, extra in PACKAGES.items():
        target = os.path.join(out, name)
        with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
            for pattern in SHARED + extra:
                matches = sorted(glob.glob(os.path.join(ROOT, pattern)))
                if not matches:
                    raise SystemExit(f"missing: {pattern}")
                for path in matches:
                    inside = os.path.relpath(path, ROOT).replace(os.sep, "/")
                    archive.write(path, inside.removeprefix("mcpb/"))
        built.append(target)
    return built


if __name__ == "__main__":
    print("\n".join(build()))
