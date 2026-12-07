import os
import zipfile
import json
import re
import shutil
import urllib.request
import urllib.parse
from pathlib import Path

INPUT_DIR = Path("input_jars")
OUTPUT_DIR = Path("output_hmods")
TEMP_DIR = Path("temp_build")

MODRINTH_API = "https://api.modrinth.com/v2"
SKIP_DEPS = {
    "minecraft", "fabricloader", "fabric-api", "fabric_api",
    "quilt_loader", "quilted_fabric_api", "forge", "neoforge", "java",
}

# Преобразования путей из старых форматов в актуальный (26.3 / 1.21.x)
PATH_FIXES_121 = {
    "/recipes/": "/recipe/",
    "/loot_tables/": "/loot_table/",
    "/advancements/": "/advancement/",
    "/structures/": "/structure/",
    "/tags/items/": "/tags/item/",
    "/tags/blocks/": "/tags/block/",
    "/tags/functions/": "/tags/function/",
    "/tags/entity_types/": "/tags/entity_type/",
}

# Для мода уже в новом формате (1.21.x) — теги всё равно нужно приводить
PATH_FIXES_121_ONLY_TAGS = {
    "/tags/items/": "/tags/item/",
    "/tags/blocks/": "/tags/block/",
    "/tags/functions/": "/tags/function/",
    "/tags/entity_types/": "/tags/entity_type/",
}

# 1.19/1.18: ванильные теги могут жить в /tags/item/, но сторонние теги в /tags/items/
PATH_FIXES_118_119 = {
    "/recipes/": "/recipe/",
    "/loot_tables/": "/loot_table/",
    "/advancements/": "/advancement/",
    "/structures/": "/structure/",
    "/tags/items/": "/tags/item/",
    "/tags/blocks/": "/tags/block/",
}

LOADERS = {
    "fabric": {
        "meta": ["fabric.mod.json"],
        "versions": {
            "1.21": PATH_FIXES_121_ONLY_TAGS,
            "1.20": PATH_FIXES_121,
            "1.19": PATH_FIXES_118_119,
            "1.18": PATH_FIXES_118_119,
            "fallback": PATH_FIXES_121,
        },
    },
    "forge": {
        "meta": ["META-INF/mods.toml"],
        "versions": {
            "1.21": PATH_FIXES_121_ONLY_TAGS,
            "1.20": PATH_FIXES_121,
            "1.19": PATH_FIXES_118_119,
            "1.18": PATH_FIXES_118_119,
            "fallback": PATH_FIXES_121,
        },
    },
    "neoforge": {
        "meta": ["META-INF/neoforge.mods.toml"],
        "versions": {
            "1.21": PATH_FIXES_121_ONLY_TAGS,
            "1.20": PATH_FIXES_121,
            "fallback": PATH_FIXES_121,
        },
    },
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

def http_json(url):
    req = urllib.request.Request(url, headers={"User-Agent": "jar2hmod/1.0"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode("utf-8"))

# ---------- Парсеры метаданных ----------

def parse_fabric_meta(jar_path):
    with zipfile.ZipFile(jar_path) as z:
        if "fabric.mod.json" not in z.namelist():
            return None
        data = json.loads(z.read("fabric.mod.json"))
        depends = data.get("depends", {})
        mc_range = depends.get("minecraft", "*") if isinstance(depends, dict) else "*"
        return {
            "id": data.get("id", "unknown_mod"),
            "name": data.get("name", "Unknown Mod"),
            "version": data.get("version", "1.0.0"),
            "description": data.get("description", ""),
            "authors": norm_authors(data.get("authors", [])),
            "depends": depends if isinstance(depends, dict) else {},
            "loader": "fabric",
            "mc_range": mc_range,
        }

def parse_forge_meta(jar_path, meta_path, loader_name):
    with zipfile.ZipFile(jar_path) as z:
        if meta_path not in z.namelist():
            return None
        content = z.read(meta_path).decode("utf-8", errors="ignore")
        def grab(key):
            m = re.search(key + r'\s*=\s*"([^"]+)"', content)
            return m.group(1) if m else None
        def grab_loader_version(key):
            m = re.search(key + r'\s*=\s*"([^"]+)"', content)
            return m.group(1) if m else None
        return {
            "id": grab("modId") or "unknown_mod",
            "name": grab("displayName") or "Unknown Mod",
            "version": grab("version") or "1.0.0",
            "description": "",
            "authors": norm_authors(grab("authors") or []),
            "depends": {},
            "loader": loader_name,
            "mc_range": grab_loader_version("minecraftVersion") or grab_loader_version("loaderVersion") or "*",
        }

def get_meta(jar_path):
    with zipfile.ZipFile(jar_path) as z:
        names = z.namelist()
    if "fabric.mod.json" in names:
        m = parse_fabric_meta(jar_path)
        if m:
            return m
    if "META-INF/neoforge.mods.toml" in names:
        m = parse_forge_meta(jar_path, "META-INF/neoforge.mods.toml", "neoforge")
        if m:
            return m
    if "META-INF/mods.toml" in names:
        m = parse_forge_meta(jar_path, "META-INF/mods.toml", "forge")
        if m:
            return m
    return {
        "id": jar_path.stem, "name": jar_path.stem, "version": "1.0.0",
        "description": "", "authors": ["Unknown"], "depends": {},
        "loader": "unknown", "mc_range": "*",
    }

def detect_mc_version_bucket(mc_range):
    """Определяет bucket версии: 1.21, 1.20, 1.19, 1.18, fallback"""
    if not mc_range or mc_range == "*":
        return "fallback"
    m = re.search(r"1\.(\d+)", str(mc_range))
    if not m:
        return "fallback"
    minor = int(m.group(1))
    if minor >= 21:
        return "1.21"
    if minor == 20:
        return "1.20"
    if minor == 19:
        return "1.19"
    if minor == 18:
        return "1.18"
    return "fallback"

# ---------- Namespace и ресурсы ----------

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

def extract_resources(jar_path, dest, mod_id, path_fixes):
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
            for old, new in path_fixes.items():
                new_name = new_name.replace(old, new)
            target = dest / new_name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(z.read(name))

# ---------- Modrinth / зависимости ----------

def modrinth_find(dep_id):
    for candidate in (dep_id, dep_id.replace("_", "-")):
        try:
            return http_json(f"{MODRINTH_API}/project/{candidate}")
        except Exception:
            pass
    try:
        res = http_json(
            f"{MODRINTH_API}/search?query={urllib.parse.quote(dep_id)}&limit=1"
        )
        if res.get("hits"):
            return http_json(f"{MODRINTH_API}/project/{res['hits'][0]['project_id']}")
    except Exception:
        pass
    return None

def modrinth_download(project, dest_path):
    try:
        versions = http_json(f"{MODRINTH_API}/project/{project['id']}/version")
    except Exception:
        return False
    if not versions:
        return False
    files = versions[0].get("files") or []
    if not files:
        return False
    req = urllib.request.Request(files[0]["url"], headers={"User-Agent": "jar2hmod/1.0"})
    with urllib.request.urlopen(req, timeout=60) as r:
        dest_path.write_bytes(r.read())
    return True

# ---------- Сборка .hmod ----------

def build_hmod(meta, jar_path, seen):
    loader = meta["loader"]
    loader_cfg = LOADERS.get(loader, LOADERS["fabric"])
    bucket = detect_mc_version_bucket(meta["mc_range"])
    path_fixes = loader_cfg["versions"].get(bucket, loader_cfg["versions"]["fallback"])

    namespaces = detect_namespaces(jar_path)
    mod_id = namespaces[0] if namespaces else meta["id"]
    mod_id = re.sub(r'[^a-z0-9_]', '_', mod_id.lower())
    extra_ns = [n for n in namespaces if n != mod_id]

    build_dir = TEMP_DIR / mod_id
    if build_dir.exists():
        shutil.rmtree(build_dir)
    build_dir.mkdir(parents=True)

    print(f"  Loader: {loader}, MC bucket: {bucket}")
    extract_resources(jar_path, build_dir, mod_id, path_fixes)

    # Фиктивный предмет для content mod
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
    mc_comment = f"source: {loader} for MC {bucket or '?'}"
    lines = [
        f"# {mc_comment}",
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
    print(f"  MANIFEST:\n{manifest}")

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    out_path = OUTPUT_DIR / f"{mod_id}.hmod"
    with zipfile.ZipFile(out_path, "w", zipfile.ZIP_DEFLATED) as zout:
        for root, dirs, files in os.walk(build_dir):
            for f in files:
                fp = Path(root) / f
                zout.write(fp, fp.relative_to(build_dir).as_posix())
    print(f"  ✓ Created: {out_path}")
    return out_path

# ---------- Обработка зависимостей ----------

def process_deps(meta, seen):
    deps = meta.get("depends") or {}
    if not isinstance(deps, dict):
        return
    TEMP_DIR.mkdir(parents=True, exist_ok=True)
    for dep_id in deps:
        if dep_id in SKIP_DEPS or dep_id in seen:
            continue
        seen.add(dep_id)
        print(f"  Dependency: {dep_id}")
        project = modrinth_find(dep_id)
        if not project:
            print("    ! not found on Modrinth, skipped")
            continue
        dep_jar = TEMP_DIR / f"dep_{dep_id}.jar"
        if not modrinth_download(project, dep_jar):
            print("    ! download failed, skipped")
            continue
        with zipfile.ZipFile(dep_jar) as z:
            names = z.namelist()
        has_content = any(n.startswith("assets/") or n.startswith("data/") for n in names)
        has_code = any(n.endswith(".class") for n in names)
        if has_code:
            print("    ! contains Java code: code part will NOT be converted")
        if has_content:
            dep_meta = get_meta(dep_jar)
            build_hmod(dep_meta, dep_jar, seen)
        else:
            print("    ! no content files, skipped")

# ---------- Точка входа ----------

def main():
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    jars = list(INPUT_DIR.glob("*.jar"))
    if not jars:
        print("No JARs in input_jars/")
        return
    seen = set()
    for jar in jars:
        print(f"\nProcessing: {jar.name}")
        meta = get_meta(jar)
        print(f"  Mod: {meta['name']} v{meta['version']} (id={meta['id']})")
        print(f"  MC range: {meta['mc_range']}")
        build_hmod(meta, jar, seen)
        process_deps(meta, seen)
    if TEMP_DIR.exists():
        shutil.rmtree(TEMP_DIR)
    print("\nDone!")

if __name__ == "__main__":
    main()
