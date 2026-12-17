import hashlib
import json
import os
import re
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CACHE = Path(__file__).resolve().parent / ".cache"
CURRENT = "26.4"
# Oldest version the pack still loads on without a warning. Raise it when a port breaks the older one
OLDEST = "26.3"
MANIFEST = "https://piston-meta.mojang.com/mc/game/version_manifest_v2.json"


def _get_json(url):
    with urllib.request.urlopen(url) as r:
        return json.load(r)


def vanilla(version, jar=None):
    out = CACHE / version
    if (out / "assets").is_dir():
        return out / "assets"
    CACHE.mkdir(parents=True, exist_ok=True)
    if jar is None:
        jar = CACHE / f"client-{version}.jar"
        if not jar.exists():
            entry = next((v for v in _get_json(MANIFEST)["versions"] if v["id"] == version), None)
            if entry is None:
                raise SystemExit(f"Mojang has no version called {version}")
            url = _get_json(entry["url"])["downloads"]["client"]["url"]
            print(f"downloading {version} client")
            urllib.request.urlretrieve(url, jar)
    with zipfile.ZipFile(jar) as z:
        names = [n for n in z.namelist() if n.startswith("assets/") or n == "version.json"]
        z.extractall(out, names)
    return out / "assets"


def pack_version(version):
    vanilla(version)
    info = json.loads((CACHE / version / "version.json").read_text())
    pv = info["pack_version"]
    if isinstance(pv, dict):
        return pv.get("resource_major", pv.get("resource")), pv.get("resource_minor", 0)
    return pv, 0


def format_range():
    lo_major, lo_minor = pack_version(OLDEST)
    hi_major, _ = pack_version(CURRENT)
    return (lo_major if not lo_minor else [lo_major, lo_minor]), hi_major


def walk(root):
    root = Path(root)
    if not root.is_dir():
        return {}
    return {p.relative_to(root).as_posix(): p for p in root.rglob("*") if p.is_file()}


def read_json(path):
    text = Path(path).read_text(encoding="utf-8-sig")
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        # Hand-edited files in the pack carry the odd trailing comma
        return json.loads(re.sub(r",(\s*[}\]])", r"\1", text))


def write_json(path, data, like=None):
    path = Path(path)
    indent = 4
    newline = "\n"
    if like and Path(like).exists():
        raw = Path(like).read_bytes().decode("utf-8-sig")
        newline = "\r\n" if "\r\n" in raw else "\n"
        m = re.search(r"\n([ \t]+)\S", raw)
        if m:
            indent = "\t" if m.group(1).startswith("\t") else len(m.group(1))
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(data, indent=indent, ensure_ascii=False) + "\n"
    # Short lists like [0, 0, 16] on one line, the way Blockbench and Mojang write them
    text = re.sub(r"\[\s+([^\[\]{}]*?)\s+\]", lambda m: "[" + ", ".join(x.strip() for x in m.group(1).split(",")) + "]", text)
    path.write_bytes(text.replace("\n", newline).encode("utf-8"))


def split_id(ref, default_ns="minecraft"):
    ref = ref.lstrip("#")
    ns, _, p = ref.rpartition(":")
    return (ns or default_ns), p


def join_id(ns, p):
    return f"{ns}:{p}"


def pixel_hash(img):
    img = img.convert("RGBA")
    return hashlib.md5(img.tobytes() + repr(img.size).encode()).hexdigest()


def tokens(path):
    stem = path.rsplit(".", 1)[0]
    return set(t for t in re.split(r"[/_\-.]", stem) if t and not t.isdigit())
