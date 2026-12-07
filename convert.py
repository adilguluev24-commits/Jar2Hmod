import os
import zipfile
import json
import re
import shutil
from pathlib import Path

INPUT_DIR = Path("input_jars")
OUTPUT_DIR = Path("output_hmods")
TEMP_DIR = Path("temp_build")

PATH_FIXES = {
    "/recipes/": "/recipe/",
    "/loot_tables/": "/loot_table/",
    "/advancements/": "/advancement/",
    "/structures/": "/structure/",
    "/tags/items/": "/tags/item/",
    "/tags/blocks/": "/tags/block/",
    "/tags/functions/": "/tags/function/",
    "/tags/entity_types/": "/tags/entity_type/",
}

def toml_str(s):
    return json.dumps(str(s), ensure_ascii=True)

def norm_version(v):
    nums = re.findall(r"\d+", str(v))
    nums = (nums + ["0", "0", "0"])[:3]
    return ".".join(nums)

def norm_authors(a):
    out = []
    if isinstance(a, list):
        for x in a:
            if isinstance(x, str):
                out.append(x)
            elif isinstance(x, dict):
                out.append(x.get("name", "Unknown"))
    elif isinstance(a, str):
        out.append(a)
    return out or ["Unknown"]

def parse_fabric_meta(jar_path):
    with zipfile.ZipFile(jar_path) as z:
        if "fabric.mod.json" in z.namelist():
            data = json.loads(z.read("fabric.mod.json"))
            return {
                "id": data.get("id", "unknown_mod"),
                "name": data.get("name", "Unknown Mod"),
                "version": data.get("version", "1.0.0"),
                "description": data.get("description", ""),
                "authors": norm_authors(data.get("authors", [])),
            }
    return None

def parse_forge_meta(jar_path):
    with zipfile.ZipFile(jar_path) as z:
        for meta_path in ["META-INF/mods.toml", "META-INF/neoforge.mods.toml"]:
            if meta_path in z.namelist():
                content = z.read(meta_path).decode("utf-8", errors="ignore")
                def grab(key):
                    m = re.search(key + r'\s*=\s*"([^"]+)"', content)
                    return m.group(1) if m else None
                return {
                    "id": grab("modId") or "unknown_mod",
                    "name": grab("displayName") or "Unknown Mod",
                    "version": grab("version") or "1.0.0",
                    "description": "",
                    "authors": norm_authors(grab("authors") or []),
                }
    return None

def get_meta(jar_path):
    return parse_fabric_meta(jar_path) or parse_forge_meta(jar_path) or {
        "id": jar_path.stem, "name": jar_path.stem, "version": "1.0.0",
        "description": "", "authors": ["Unknown"],
    }

def detect_namespaces(jar_path):
    ns = set()
    with zipfile.ZipFile(jar_path) as z:
        for name in z.namelist():
            for root in ("data/", "assets/"):
                if name.startswith(root) and name.count("/") >= 2:
                    n = name.split("/")[1]
                    if n not in ("minecraft", "c", "horizon"):
                        ns.add(n)
    return sorted(ns)

def extract_resources(jar_path, dest, mod_id):
    with zipfile.ZipFile(jar_path) as z:
        for name in z.namelist():
            if not (name.startswith("assets/") or name.startswith("data/")):
                continue
            if name.endswith("/"):
                continue
            parts = name.split("/")
            root, ns = parts[0], parts[1]
            rest = "/".join(parts[2:])
            if ns == "minecraft":
                if root == "data" and parts[2:3] == ["tags"]:
                    pass
                elif root == "assets" and parts[2:3] == ["atlases"]:
                    pass
                elif root == "data":
                    ns = mod_id
                else:
                    continue
            elif ns in ("c", "neoforge"):
                if root == "data" and parts[2:3] == ["tags"]:
                    pass
                else:
                    continue
            new_name = f"{root}/{ns}/{rest}"
            for old, new in PATH_FIXES.items():
                new_name = new_name.replace(old, new)
            target = dest / new_name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(z.read(name))

def build_hmod(meta, jar_path):
    namespaces = detect_namespaces(jar_path)
    mod_id = namespaces[0] if namespaces else meta["id"]
    mod_id = re.sub(r'[^a-z0-9_]', '_', mod_id.lower())
    extra_ns = [n for n in namespaces if n != mod_id]

    build_dir = TEMP_DIR / mod_id
    if build_dir.exists():
        shutil.rmtree(build_dir)
    build_dir.mkdir(parents=True)

    extract_resources(jar_path, build_dir, mod_id)

    item_dir = build_dir / "data" / mod_id / "horizon" / "item"
    item_dir.mkdir(parents=True, exist_ok=True)
    (item_dir / "token.json").write_text(json.dumps({
        "template": "minecraft:paper",
        "rarity": "common"
    }, indent=2))

    model_dir = build_dir / "assets" / mod_id / "models" / "item"
    model_dir.mkdir(parents=True, exist_ok=True)
    (model_dir / "token.json").write_text(json.dumps({
        "parent": "minecraft:item/generated",
        "textures": {"layer0": "minecraft:item/paper"}
    }, indent=2))

    items_dir = build_dir / "assets" / mod_id / "items"
    items_dir.mkdir(parents=True, exist_ok=True)
    (items_dir / "token.json").write_text(json.dumps({
        "model": {"type": "minecraft:model", "model": f"{mod_id}:item/token"}
    }, indent=2))

    lang_path = build_dir / "assets" / mod_id / "lang" / "en_us.json"
    lang = {}
    if lang_path.exists():
        try:
            lang = json.loads(lang_path.read_text(encoding="utf-8"))
        except Exception:
            lang = {}
    lang[f"item.{mod_id}.token"] = f"{meta['name']} Token"
    lang_path.parent.mkdir(parents=True, exist_ok=True)
    lang_path.write_text(json.dumps(lang, indent=2, ensure_ascii=False), encoding="utf-8")

    version = norm_version(meta["version"])
    lines = [
        f"id = {toml_str(mod_id)}",
        f"name = {toml_str(meta['name'])}",
        f"version = {toml_str(version)}",
        f"description = {toml_str(meta['description'])}",
        f"authors = {json.dumps(meta['authors'], ensure_ascii=True)}",
        'api = "0.2"',
        'side = "both"',
        'capabilities = ["registries"]',
        f"namespaces = {json.dumps(extra_ns)}",
    ]
    manifest = "\n".join(lines) + "\n"
    (build_dir / "horizon-mod.toml").write_text(manifest, encoding="utf-8")
    print("=== MANIFEST ===")
    print(manifest)

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    out_path = OUTPUT_DIR / f"{mod_id}.hmod"
    with zipfile.ZipFile(out_path, "w", zipfile.ZIP_DEFLATED) as zout:
        for root, dirs, files in os.walk(build_dir):
            for f in files:
                fp = Path(root) / f
                zout.write(fp, fp.relative_to(build_dir).as_posix())
    print(f"  ✓ Created: {out_path}")

def main():
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    jars = list(INPUT_DIR.glob("*.jar"))
    if not jars:
        print("No JARs in input_jars/")
        return
    for jar in jars:
        print(f"\nProcessing: {jar.name}")
        build_hmod(get_meta(jar), jar)
    if TEMP_DIR.exists():
        shutil.rmtree(TEMP_DIR)
    print("\nDone!")

if __name__ == "__main__":
    main()
