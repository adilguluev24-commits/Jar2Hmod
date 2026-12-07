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
    "recipes/": "recipe/",
    "loot_tables/": "loot_table/",
    "advancements/": "advancement/",
    "structures/": "structure/",
}

def parse_fabric_meta(jar_path):
    with zipfile.ZipFile(jar_path) as z:
        if "fabric.mod.json" in z.namelist():
            data = json.loads(z.read("fabric.mod.json"))
            return {
                "id": data.get("id", "unknown_mod"),
                "name": data.get("name", "Unknown Mod"),
                "version": data.get("version", "1.0.0"),
                "description": data.get("description", ""),
                "authors": data.get("authors", ["Unknown"]),
                "license": data.get("license", "Unknown"),
                "loader": "fabric",
            }
    return None

def parse_forge_meta(jar_path):
    with zipfile.ZipFile(jar_path) as z:
        for meta_path in ["META-INF/mods.toml", "META-INF/neoforge.mods.toml"]:
            if meta_path in z.namelist():
                content = z.read(meta_path).decode("utf-8", errors="ignore")
                mod_id = re.search(r'modId\s*=\s*"([^"]+)"', content)
                mod_name = re.search(r'displayName\s*=\s*"([^"]+)"', content)
                mod_ver = re.search(r'version\s*=\s*"([^"]+)"', content)
                mod_auth = re.search(r'authors\s*=\s*"([^"]+)"', content)
                mod_lic = re.search(r'license\s*=\s*"([^"]+)"', content)
                loader = "neoforge" if "neoforge" in meta_path else "forge"
                return {
                    "id": mod_id.group(1) if mod_id else "unknown_mod",
                    "name": mod_name.group(1) if mod_name else "Unknown Mod",
                    "version": mod_ver.group(1) if mod_ver else "1.0.0",
                    "description": "",
                    "authors": [mod_auth.group(1)] if mod_auth else ["Unknown"],
                    "license": mod_lic.group(1) if mod_lic else "Unknown",
                    "loader": loader,
                }
    return None

def get_meta(jar_path):
    return parse_fabric_meta(jar_path) or parse_forge_meta(jar_path) or {
        "id": jar_path.stem, "name": jar_path.stem, "version": "1.0.0",
        "description": "", "authors": ["Unknown"], "license": "Unknown", "loader": "unknown",
    }

def detect_namespace(jar_path):
    with zipfile.ZipFile(jar_path) as z:
        for name in z.namelist():
            if name.startswith("data/") and name.count("/") >= 2:
                parts = name.split("/")
                ns = parts[1]
                if ns != "minecraft":
                    return ns
    return None

def extract_resources(jar_path, dest):
    with zipfile.ZipFile(jar_path) as z:
        for name in z.namelist():
            if name.startswith("assets/") or name.startswith("data/"):
                new_name = name
                for old, new in PATH_FIXES.items():
                    new_name = new_name.replace("/" + old, "/" + new)
                target = dest / new_name
                target.parent.mkdir(parents=True, exist_ok=True)
                if not name.endswith("/"):
                    target.write_bytes(z.read(name))

def extract_icon(jar_path, dest):
    with zipfile.ZipFile(jar_path) as z:
        for name in z.namelist():
            if name.lower() == "icon.png" or name.lower().endswith("/icon.png"):
                (dest / "icon.png").write_bytes(z.read(name))
                return

def build_hmod(meta, jar_path):
    real_ns = detect_namespace(jar_path)
    mod_id = real_ns if real_ns else meta["id"]
    mod_id = re.sub(r'[^a-z0-9_]', '_', mod_id.lower())
    
    build_dir = TEMP_DIR / mod_id
    if build_dir.exists():
        shutil.rmtree(build_dir)
    build_dir.mkdir(parents=True)

    extract_resources(jar_path, build_dir)
    extract_icon(jar_path, build_dir)

    # ФИКТИВНЫЙ ПРЕДМЕТ — чтобы Horizon распознал Content Mod
    horizon_item_dir = build_dir / "data" / mod_id / "horizon" / "item"
    horizon_item_dir.mkdir(parents=True, exist_ok=True)
    (horizon_item_dir / "token.json").write_text(json.dumps({
        "template": "minecraft:paper",
        "rarity": "common"
    }, indent=2))
    
    # Модель предмета (старый формат)
    assets_item_dir = build_dir / "assets" / mod_id / "models" / "item"
    assets_item_dir.mkdir(parents=True, exist_ok=True)
    (assets_item_dir / "token.json").write_text(json.dumps({
        "parent": "minecraft:item/generated",
        "textures": {"layer0": "minecraft:item/paper"}
    }, indent=2))

    # Item model definition (новый формат Horizon 26.3)
    items_dir = build_dir / "assets" / mod_id / "items"
    items_dir.mkdir(parents=True, exist_ok=True)
    (items_dir / "token.json").write_text(json.dumps({
        "model": {
            "type": "minecraft:model",
            "model": f"{mod_id}:item/token"
        }
    }, indent=2))

    # Название предмета
    lang_dir = build_dir / "assets" / mod_id / "lang"
    lang_dir.mkdir(parents=True, exist_ok=True)
    (lang_dir / "en_us.json").write_text(json.dumps({
        f"item.{mod_id}.token": "Crafting+ Token"
    }, indent=2))

    authors_toml = ", ".join(f'"{a}"' for a in meta["authors"])
    desc_escaped = meta["description"].replace('"', '\\"').replace("\n", " ")

    toml_content = f'''id = "{mod_id}"
name = "{meta["name"]}"
version = "{meta["version"]}"
description = "{desc_escaped}"
authors = [{authors_toml}]
license = "{meta["license"]}"
api = "0.2"
side = "both"
capabilities = ["registries"]
'''
    (build_dir / "horizon-mod.toml").write_text(toml_content)

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    out_path = OUTPUT_DIR / f"{mod_id}.hmod"
    with zipfile.ZipFile(out_path, "w", zipfile.ZIP_DEFLATED) as zout:
        for root, dirs, files in os.walk(build_dir):
            for f in files:
                fp = Path(root) / f
                zout.write(fp, fp.relative_to(build_dir).as_posix())
    print(f"  ✓ Created Content Mod: {out_path} (id={mod_id})")

def main():
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    jars = list(INPUT_DIR.glob("*.jar"))
    if not jars:
        print("No JARs in input_jars/")
        return
    for jar in jars:
        print(f"\nProcessing: {jar.name}")
        meta = get_meta(jar)
        print(f"  Mod: {meta['name']} v{meta['version']} (id={meta['id']})")
        build_hmod(meta, jar)
    if TEMP_DIR.exists():
        shutil.rmtree(TEMP_DIR)
    print("\nDone!")

if __name__ == "__main__":
    main()
