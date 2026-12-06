import os
import zipfile
import hashlib
import json
import re
import shutil
import subprocess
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

def sha512_file(path):
    h = hashlib.sha512()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(8192), b""):
            h.update(chunk)
    return h.hexdigest()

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
                mod_desc = re.search(r'description\s*=\s*\'\'\'(.+?)\'\'\'', content, re.DOTALL)
                mod_auth = re.search(r'authors\s*=\s*"([^"]+)"', content)
                mod_lic = re.search(r'license\s*=\s*"([^"]+)"', content)
                loader = "neoforge" if "neoforge" in meta_path else "forge"
                return {
                    "id": mod_id.group(1) if mod_id else "unknown_mod",
                    "name": mod_name.group(1) if mod_name else "Unknown Mod",
                    "version": mod_ver.group(1) if mod_ver else "1.0.0",
                    "description": (mod_desc.group(1).strip() if mod_desc else ""),
                    "authors": [mod_auth.group(1)] if mod_auth else ["Unknown"],
                    "license": mod_lic.group(1) if mod_lic else "Unknown",
                    "loader": loader,
                }
    return None

def get_meta(jar_path):
    meta = parse_fabric_meta(jar_path)
    if meta:
        return meta
    meta = parse_forge_meta(jar_path)
    if meta:
        return meta
    return {
        "id": jar_path.stem,
        "name": jar_path.stem,
        "version": "1.0.0",
        "description": "",
        "authors": ["Unknown"],
        "license": "Unknown",
        "loader": "unknown",
    }

def extract_resources(jar_path, dest):
    with zipfile.ZipFile(jar_path) as z:
        for name in z.namelist():
            if name.startswith("assets/") or name.startswith("data/"):
                new_name = name
                for old, new in PATH_FIXES.items():
                    new_name = new_name.replace("/" + old, "/" + new)
                target = dest / new_name
                target.parent.mkdir(parents=True, exist_ok=True)
                if name.endswith("/"):
                    target.mkdir(parents=True, exist_ok=True)
                else:
                    target.write_bytes(z.read(name))

def extract_icon(jar_path, dest):
    with zipfile.ZipFile(jar_path) as z:
        for name in z.namelist():
            if name.lower() == "icon.png" or name.lower().endswith("/icon.png"):
                (dest / "icon.png").write_bytes(z.read(name))
                return

def build_wasm(mod_id, dest):
    crate_dir = dest / "rust_crate"
    src_dir = crate_dir / "src"
    src_dir.mkdir(parents=True, exist_ok=True)

    (crate_dir / "Cargo.toml").write_text(f'''[package]
name = "{mod_id}"
version = "0.1.0"
edition = "2021"

[lib]
crate-type = ["cdylib"]

[profile.release]
opt-level = "s"
lto = true
''')

    (src_dir / "lib.rs").write_text(f'''// Auto-generated stub for {mod_id}
#[no_mangle]
pub extern "C" fn horizon_init() -> i32 {{
    0
}}

#[no_mangle]
pub extern "C" fn horizon_tick() -> i32 {{
    0
}}

#[no_mangle]
pub extern "C" fn horizon_shutdown() -> i32 {{
    0
}}
''')

    result = subprocess.run(
        ["cargo", "build", "--target", "wasm32-unknown-unknown", "--release"],
        cwd=crate_dir,
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        print("RUST BUILD ERROR:")
        print(result.stderr)
        raise RuntimeError("WASM build failed")

    wasm_src = crate_dir / "target" / "wasm32-unknown-unknown" / "release" / f"{mod_id}.wasm"
    return wasm_src

def build_hmod(meta, jar_path):
    mod_id = re.sub(r'[^a-z0-9_]', '_', meta["id"].lower())
    build_dir = TEMP_DIR / mod_id
    if build_dir.exists():
        shutil.rmtree(build_dir)
    build_dir.mkdir(parents=True)

    extract_resources(jar_path, build_dir)
    extract_icon(jar_path, build_dir)

    print(f"  Building WASM for {mod_id}...")
    wasm_path = build_wasm(mod_id, build_dir)
    shutil.copy(wasm_path, build_dir / "mod.wasm")

    wasm_hash = sha512_file(build_dir / "mod.wasm")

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
loader_source = "{meta["loader"]}"

[wasm]
sha512 = "{wasm_hash}"
'''
    (build_dir / "horizon-mod.toml").write_text(toml_content)

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    out_path = OUTPUT_DIR / f"{mod_id}.hmod"
    with zipfile.ZipFile(out_path, "w", zipfile.ZIP_DEFLATED) as zout:
        for root, dirs, files in os.walk(build_dir):
            if "rust_crate" in root or "target" in root:
                continue
            for f in files:
                fp = Path(root) / f
                arcname = fp.relative_to(build_dir).as_posix()
                zout.write(fp, arcname)

    print(f"  ✓ Created: {out_path}")

def main():
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    jars = list(INPUT_DIR.glob("*.jar"))
    if not jars:
        print("No JARs in input_jars/")
        return

    for jar in jars:
        print(f"\nProcessing: {jar.name}")
        meta = get_meta(jar)
        print(f"  Mod: {meta['name']} v{meta['version']} ({meta['loader']})")
        build_hmod(meta, jar)

    if TEMP_DIR.exists():
        shutil.rmtree(TEMP_DIR)
    print("\nDone!")

if __name__ == "__main__":
    main()
