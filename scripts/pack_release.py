#!/usr/bin/env python3
"""
Validate and package a standalone Muse Launcher plugin into a deterministic ZIP release.

Outputs inside dist/:
  - <id>-v<version>.zip
  - <id>-v<version>.zip.sha256
  - <id>-v<version>-thumb.<ext>  (when manifest.json declares "thumbnail")
  - registry-entry.json          (ready to submit as registry/<id>.json in muse-launcher-plugins)

Usage:
  python3 scripts/pack_release.py
  python3 scripts/pack_release.py --repo owner/repo --tag v1.0.1
"""
import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DIST_DIR = ROOT / "dist"

VALID_ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,31}$")
VALID_VERSION_RE = re.compile(r"^[0-9]+\.[0-9]+\.[0-9]+(?:-[0-9A-Za-z.-]+)?$")
ALLOWED_PERMS = {"muse.fuel", "storage", "tts", "stt"}
ALLOWED_PLATFORMS = {"mobile", "desktop", "multi"}
ALLOWED_THUMB_EXTS = {".png", ".jpg", ".jpeg", ".webp"}
MAX_THUMB_BYTES = 512 * 1024  # 512 KB cap
FIXED_ZIP_TIME = (2026, 1, 1, 0, 0, 0)

EXCLUDE_TOP_DIRS = {".git", ".github", "dist", "scripts", "node_modules", "__pycache__"}
EXCLUDE_ROOT_FILES = {
    ".gitignore",
    ".gitattributes",
    "README.md",
    "LICENSE",
    "LICENSE.md",
    "CHANGELOG.md",
    "dev-harness.html",
}


def is_valid_image_bytes(raw: bytes, ext: str) -> bool:
    if ext == ".png":
        return raw.startswith(b"\x89PNG\r\n\x1a\n")
    if ext in {".jpg", ".jpeg"}:
        return raw.startswith(b"\xff\xd8\xff")
    if ext == ".webp":
        return len(raw) >= 12 and raw[:4] == b"RIFF" and raw[8:12] == b"WEBP"
    return False


def detect_repo_slug() -> str:
    env_repo = os.environ.get("GITHUB_REPOSITORY", "").strip()
    if env_repo:
        return env_repo
    try:
        url = subprocess.check_output(
            ["git", "remote", "get-url", "origin"], cwd=ROOT, text=True, stderr=subprocess.DEVNULL
        ).strip()
        m = re.search(r"github\.com[:/]([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+?)(?:\.git)?$", url)
        if m:
            return m.group(1)
    except Exception:
        pass
    return "<owner>/<repo>"


def validate_manifest(tag: str = "") -> dict:
    mf_path = ROOT / "manifest.json"
    if not mf_path.is_file():
        raise ValueError(f"Missing manifest.json at {mf_path}")
    data = json.loads(mf_path.read_text(encoding="utf-8"))

    pid = str(data.get("id", "")).strip()
    if not VALID_ID_RE.match(pid):
        raise ValueError(f"Invalid plugin id '{pid}' (must match ^[a-z0-9][a-z0-9-]{{1,31}}$)")

    name = str(data.get("name", "")).strip()
    version = str(data.get("version", "")).strip()
    if not name or not VALID_VERSION_RE.match(version):
        raise ValueError(f"Invalid name '{name}' or semver version '{version}'")

    if tag:
        expected_tag = f"v{version}"
        if tag != expected_tag:
            raise ValueError(f"Git tag '{tag}' does not match manifest.json version '{expected_tag}'")

    bridge_ver = int(data.get("bridgeVersion", 1))
    if bridge_ver != 1:
        raise ValueError(f"Unsupported bridgeVersion {bridge_ver}; expected 1")

    entry = str(data.get("entry", "index.html")).strip()
    if not entry or entry.startswith("/") or ".." in Path(entry).parts:
        raise ValueError(f"Unsafe entry path '{entry}'")
    entry_file = ROOT / entry
    if not entry_file.is_file():
        raise ValueError(f"Entry file not found: {entry_file}")

    thumb = str(data.get("thumbnail", "")).strip()
    if thumb:
        if thumb.startswith("/") or thumb.startswith("\\") or ".." in Path(thumb).parts:
            raise ValueError(f"Unsafe thumbnail path '{thumb}'")
        ext = Path(thumb).suffix.lower()
        if ext not in ALLOWED_THUMB_EXTS:
            raise ValueError(f"Unsupported thumbnail extension '{ext}'; allowed: {sorted(ALLOWED_THUMB_EXTS)}")
        thumb_file = ROOT / thumb
        if not thumb_file.is_file():
            raise ValueError(f"Thumbnail file not found: {thumb_file}")
        tb = thumb_file.read_bytes()
        if len(tb) == 0 or len(tb) > MAX_THUMB_BYTES:
            raise ValueError(f"Thumbnail size {len(tb)} out of bounds (1..{MAX_THUMB_BYTES} bytes)")
        if not is_valid_image_bytes(tb, ext):
            raise ValueError(f"Thumbnail file '{thumb}' header does not match '{ext}'")
    data["thumbnail"] = thumb

    perms = data.get("permissions", [])
    if not isinstance(perms, list) or any(p not in ALLOWED_PERMS for p in perms):
        raise ValueError(f"Invalid permissions {perms}; allowed: {sorted(ALLOWED_PERMS)}")

    platform = str(data.get("platform", "multi")).strip().lower()
    if platform not in ALLOWED_PLATFORMS:
        raise ValueError(f"Invalid platform '{platform}'; expected one of {sorted(ALLOWED_PLATFORMS)}")
    data["platform"] = platform

    # Inline JS syntax check when node is available
    if entry_file.suffix.lower() in {".html", ".htm"}:
        html = entry_file.read_text(encoding="utf-8")
        for idx, m in enumerate(re.finditer(r"<script(?:\s+[^>]*)?>([\s\S]*?)</script>", html, re.I)):
            code = m.group(1).strip()
            if not code:
                continue
            try:
                with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False, encoding="utf-8") as tf:
                    tf.write(code)
                    tf_path = tf.name
                res = subprocess.run(["node", "--check", tf_path], capture_output=True, text=True)
                os.unlink(tf_path)
                if res.returncode != 0:
                    raise ValueError(f"JS syntax error in {entry_file} script #{idx + 1}:\n{res.stderr}")
            except FileNotFoundError:
                break

    return data


def collect_runtime_files() -> list[Path]:
    files: list[Path] = []
    for p in sorted(ROOT.rglob("*")):
        if not p.is_file():
            continue
        rel = p.relative_to(ROOT)
        parts = rel.parts
        if parts[0] in EXCLUDE_TOP_DIRS:
            continue
        if any(part.startswith(".") for part in parts):
            continue
        if len(parts) == 1 and parts[0] in EXCLUDE_ROOT_FILES:
            continue
        files.append(p)
    return files


def main() -> int:
    parser = argparse.ArgumentParser(description="Package a standalone Muse Launcher plugin release.")
    parser.add_argument("--repo", default="", help="GitHub repo slug (owner/repo)")
    parser.add_argument("--tag", default="", help="Git tag (e.g. v1.0.1) to verify against manifest version")
    args = parser.parse_args()

    mf = validate_manifest(tag=args.tag.strip())
    repo = args.repo.strip() or detect_repo_slug()
    pid = mf["id"]
    ver = mf["version"]
    zip_name = f"{pid}-v{ver}.zip"

    DIST_DIR.mkdir(parents=True, exist_ok=True)
    for old in DIST_DIR.glob("*"):
        if old.is_file():
            old.unlink()

    zip_path = DIST_DIR / zip_name
    runtime_files = collect_runtime_files()
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for f in runtime_files:
            arcname = f.relative_to(ROOT).as_posix()
            zi = zipfile.ZipInfo(arcname, date_time=FIXED_ZIP_TIME)
            zi.compress_type = zipfile.ZIP_DEFLATED
            zi.external_attr = 0o644 << 16
            zf.writestr(zi, f.read_bytes())

    raw = zip_path.read_bytes()
    sha = hashlib.sha256(raw).hexdigest()
    (DIST_DIR / f"{zip_name}.sha256").write_text(f"{sha}  {zip_name}\n", encoding="utf-8")

    thumb_url = ""
    if mf["thumbnail"]:
        ext = Path(mf["thumbnail"]).suffix.lower()
        thumb_asset = f"{pid}-v{ver}-thumb{ext}"
        shutil.copy2(ROOT / mf["thumbnail"], DIST_DIR / thumb_asset)
        thumb_url = f"https://github.com/{repo}/releases/download/v{ver}/{thumb_asset}"

    registry_entry = {
        "id": pid,
        "repo": repo,
        "version": ver,
        "name": mf["name"],
        "nameEn": mf.get("nameEn", mf["name"]),
        "bridgeVersion": int(mf.get("bridgeVersion", 1)),
        "platform": mf["platform"],
        "author": mf.get("author", ""),
        "description": mf.get("description", ""),
        "descriptionEn": mf.get("descriptionEn", mf.get("description", "")),
        "downloadUrl": f"https://github.com/{repo}/releases/download/v{ver}/{zip_name}",
        "sha256": sha,
        "sizeBytes": len(raw),
    }
    if thumb_url:
        registry_entry["thumbnailUrl"] = thumb_url

    entry_path = DIST_DIR / "registry-entry.json"
    entry_path.write_text(json.dumps(registry_entry, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    print(f"Packed {zip_path.name} ({len(raw)} bytes, {len(runtime_files)} files)")
    print(f"SHA-256: {sha}")
    if thumb_url:
        print(f"Thumbnail asset: {thumb_url}")
    print(f"Registry entry written to: {entry_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
