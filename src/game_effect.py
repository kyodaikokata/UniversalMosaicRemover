"""Game directory detection and reversible effect processing."""
import argparse
import unreal_runtime
import unreal_material
import material_strategy
import patch_pak
import cooked_pak
import pak_index
import rpgmaker
import godot_pack
import bakin
import contextlib
import gc
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import uuid

HOME = Path(__file__).resolve().parents[1]
# Match known spellings inside shader and material identifiers, including camelCase.
# Restrict actor-level hiding to a dedicated BP name; controllers can own unrelated visuals.
import unicodedata
# Demosaic_colMask 1.06 uses substring hints. Short hints also match ordinary art.
HINTS = ("mos", "moz", "masi", "maz", "pixel", "censor", "ピクセル", "モザイク")
IGNORED = ("atmospher", "pixelmorph", "antialias", "subpixel")
ALIASES = ("mosaic", "mozaic", "mosaiku", "mozaiku", "mosaikk", "mozaikk",
           "mosaik", "mozaik", "mosiac", "moziac", "masic", "mazic", "mosic", "mozic",
           "masaic", "mazaic", "masiac", "maziac", "mosaïque", "censorship", "censor",
           "モザイク", "もざいく", "모자이크", "马赛克", "馬賽克")
EFFECT_WORD = "(?:" + "|".join(map(re.escape, sorted(ALIASES, key=len, reverse=True))) + ")"
MATCH = re.compile(EFFECT_WORD, re.I)
HINT = "(?:" + "|".join(map(re.escape, HINTS)) + ")"
EXCLUSION = re.compile(r"(?:un|de|no|anti|disable[ds]?|remove[ds]?)[\s_/-]*(?:" + EFFECT_WORD + "|" + HINT + ")" +
                       r"|" + EFFECT_WORD + r"[\s_/-]*(?:remov(?:er|al|ed)|disabled|off)", re.I)

def name_rank(name):
    text = unicodedata.normalize("NFKC", name).lower()
    if any(word in text for word in IGNORED) or EXCLUSION.search(text):
        return 0
    if MATCH.search(text):
        return 2
    return int(any(word in text for word in HINTS))

def effect_name(name):
    return name_rank(name) == 2

def dedicated_actor(name):
    return re.fullmatch(r"BP_" + EFFECT_WORD + r"(?:_\d+)?", unicodedata.normalize("NFKC", name), re.I)
IGNORE = {"engine", "managed", "plugins", "bepinex", "saved", "mods", ".effecttool"}


def ui_event(kind, **fields):
    if os.environ.get("GAME_EFFECT_UI") == "1":
        print("@GET " + json.dumps(dict(kind=kind, **fields), ensure_ascii=True), flush=True)

def mapped_share(drive):
    import ctypes
    from ctypes import wintypes
    lookup = ctypes.WinDLL("mpr").WNetGetConnectionW
    lookup.argtypes = (wintypes.LPCWSTR, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD))
    lookup.restype = wintypes.DWORD
    size = wintypes.DWORD(32768)
    remote = ctypes.create_unicode_buffer(size.value)
    return Path(remote.value) if lookup(drive, remote, ctypes.byref(size)) == 0 else None


def game_directory(selected):
    path = Path(selected).absolute()
    try:
        os.stat(path)
    except OSError:
        if os.name != "nt" or len(path.drive) != 2:
            raise
        share = mapped_share(path.drive)
        if share is None:
            raise
        path = share.joinpath(*path.parts[1:])
        os.stat(path)
    # Some drive providers support directory I/O but not GetFinalPathNameByHandle.
    return path.resolve(strict=False)


def detect(selected):
    selected = game_directory(selected)
    # os.walk normally hides an inaccessible root and reports zero game matches.
    with os.scandir(selected) as entries:
        next(entries, None)
    found = []
    for folder, dirs, files in os.walk(selected):
        path = Path(folder)
        dirs[:] = [name for name in dirs if name.lower() not in IGNORE
                   and not (path / name).is_junction() and not (path / name).is_symlink()]
        packs = [path / name for name in files if name.lower().endswith(".pck") and godot_pack.header(path / name)]
        paired = [p for p in packs if p.with_suffix(".exe").is_file()]
        rpg = rpgmaker.detect(path, {name.lower() for name in files})
        bakin_game = bakin.detect(path)
        if bakin_game:
            found.append(bakin_game)
            dirs.clear()
        elif rpg:
            found.append(rpg)
            dirs.clear()
        elif paired or packs:
            found.extend(("Godot", path, p) for p in paired or packs)
            dirs.clear()
        elif path.name.lower().endswith("_data") and (
                any((path / name).is_file() for name in ("globalgamemanagers", "data.unity3d", "boot.config"))
                or ((path / "mainData").is_file() and (path / "Managed/UnityEngine.dll").is_file())):
            found.append(("Unity", path.parent, path))
            dirs.clear()
        elif path.name.lower() == "paks" and path.parent.name.lower() == "content" and any(
                p.suffix.lower() in (".utoc", ".pak") for p in path.iterdir()):
            found.append(("Unreal", path.parent.parent, path))
            dirs.clear()
        elif path.name.lower() == "content" and not (path / "Paks").is_dir() and (path.parent / "Binaries/Win64").is_dir() and next(path.rglob("*.uasset"), None):
            found.append(("Unreal", path.parent, path))
            dirs.clear()
        elif len(path.relative_to(selected).parts) >= 7:
            dirs.clear()
    if len(found) != 1:
        raise ValueError("请选择单款游戏的目录。匹配数量 " + str(len(found)) + " " + str([str(x[2]) for x in found]))
    return found[0]


def digest(path):
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def write_json(path, data):
    pending = path.with_suffix(".new")
    pending.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(pending, path)


def file_times(path):
    stat = path.stat()
    return dict(created=getattr(stat, "st_birthtime_ns", None),
                accessed=stat.st_atime_ns, modified=stat.st_mtime_ns)


def apply_file_times(path, times):
    if os.name != "nt" or times["created"] is None:
        os.utime(path, ns=(times["accessed"], times["modified"]))
        return
    import ctypes
    import msvcrt
    from ctypes import wintypes
    set_times = ctypes.WinDLL("kernel32", use_last_error=True).SetFileTime
    set_times.argtypes = [wintypes.HANDLE] + [ctypes.POINTER(wintypes.FILETIME)] * 3
    set_times.restype = wintypes.BOOL
    values = []
    for key in ("created", "accessed", "modified"):
        ticks = times[key] // 100 + 116444736000000000
        values.append(wintypes.FILETIME(ticks & 0xffffffff, ticks >> 32))
    with path.open("r+b") as f:
        if not set_times(msvcrt.get_osfhandle(f.fileno()), *(ctypes.byref(t) for t in values)):
            raise ctypes.WinError(ctypes.get_last_error())


@contextlib.contextmanager
def preserve_folder_dates(paths):
    dates = {p: p.stat().st_mtime_ns for p in set(paths) if p.is_dir()}
    try:
        yield
    finally:
        for p, modified in dates.items():
            stat = p.stat()
            if stat.st_mtime_ns != modified:
                os.utime(p, ns=(stat.st_atime_ns, modified))


class Changes:
    def __init__(self, root):
        self.root = root
        self.folder = root / ".effecttool" / (time.strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:8])
        self.items = []

    def put(self, dest, data, expected=None):
        with preserve_folder_dates((self.root, dest.parent)):
            self._put(dest, data, expected)

    def _put(self, dest, data, expected):
        dest = dest.resolve()
        relative = dest.relative_to(self.root)
        times = file_times(dest) if dest.exists() else None
        old = digest(dest) if dest.exists() else None
        if expected is not None and old != expected:
            raise RuntimeError("文件已经被其他程序修改 " + str(dest))
        new = hashlib.sha256(data).hexdigest()
        if old == new:
            return
        self.folder.mkdir(parents=True, exist_ok=True)
        if old:
            backup = dest.with_name(dest.name + ".bak")
            if backup.exists() or backup.is_symlink():
                backup = dest.with_name(dest.name + "." + self.folder.name + ".bak")
            with backup.open("xb") as out:
                try:
                    with dest.open("rb") as src:
                        shutil.copyfileobj(src, out)
                except BaseException:
                    out.close()
                    backup.unlink()
                    raise
            if digest(backup) != old:
                raise RuntimeError("备份校验失败 " + str(backup))
            apply_file_times(backup, times)
        self.items.append(dict(path=str(relative), before=old, after=new,
                               times=times,
                               backup=str(backup.relative_to(self.root)) if old else None))
        write_json(self.folder / "manifest.json", self.items)
        dest.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=dest.parent, delete=False) as out:
            temp = Path(out.name)
            out.write(data)
        try:
            if (digest(dest) if dest.exists() else None) != old:
                raise RuntimeError("文件已经被其他程序修改 " + str(dest))
            if times is not None:
                apply_file_times(temp, times)
            os.replace(temp, dest)
        finally:
            temp.unlink(missing_ok=True)


def restore(root, folder):
    items = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    parents = {root}
    for item in items:
        path = (root / item["path"]).resolve()
        path.relative_to(root)
        parents.add(path.parent)
    with preserve_folder_dates(parents):
        restore_files(root, folder, items)


def verified_backup(root, folder, dest, item):
    if item.get("backup"):
        original = (root / item["backup"]).resolve()
        if original.parent != dest.parent or not original.name.endswith(".bak"):
            raise ValueError("Invalid backup path")
    else:
        original = (folder / "originals" / item["path"]).resolve()
        original.relative_to((folder / "originals").resolve())
    if digest(original) != item["before"]:
        raise RuntimeError("备份校验失败")
    return original


def verify_restore_chain(root, manifests):
    # Simulate the reverse writes so older backups validate against their own batch.
    states = {}
    for manifest in manifests:
        for item in reversed(json.loads(manifest.read_text(encoding="utf-8"))):
            dest = (root / item["path"]).resolve()
            dest.relative_to(root)
            if dest not in states:
                states[dest] = digest(dest) if dest.exists() else None
            if states[dest] == item["before"]:
                continue
            if states[dest] != item["after"]:
                raise RuntimeError("检测到后续修改，已保留 " + str(dest))
            if item["before"] is not None:
                verified_backup(root, manifest.parent, dest, item)
            states[dest] = item["before"]


def restore_files(root, folder, items):
    for item in reversed(items):
        dest = (root / item["path"]).resolve()
        dest.relative_to(root)
        current = digest(dest) if dest.exists() else None
        if current == item["before"]:
            continue
        if current != item["after"]:
            raise RuntimeError("检测到后续修改，已保留 " + str(dest))
        if item["before"] is None:
            dest.unlink()
        else:
            times = item.get("times") or file_times(dest)
            original = verified_backup(root, folder, dest, item)
            with tempfile.NamedTemporaryFile(dir=dest.parent, delete=False) as stream:
                tmp = Path(stream.name)
            try:
                shutil.copyfile(original, tmp)
                apply_file_times(tmp, times)
                os.replace(tmp, dest)
            finally:
                tmp.unlink(missing_ok=True)
    (folder / "restored").touch()


def asset_files(data):
    for folder, dirs, files in os.walk(data):
        dirs[:] = [d for d in dirs if d.lower() not in IGNORE and not (Path(folder)/d).is_junction()]
        for name in files:
            p = Path(folder) / name
            if p.suffix.lower() in (".bak", ".dll", ".ress", ".resource", ".pdb") or p.is_symlink():
                continue
            with p.open("rb") as stream:
                header = stream.read(8)
            scene_file = p.parent == data and (name == "mainData" or re.fullmatch(r"level[0-9]+", name))
            if scene_file or header.startswith((b"UnityFS", b"UnityWeb", b"UnityRaw")) or p.suffix.lower() == ".assets" or name in ("globalgamemanagers", "unity_builtin_extra"):
                yield p


def masks(tree):
    for sub in tree.get("m_ParsedForm", {}).get("m_SubShaders", []):
        for shader_pass in sub.get("m_Passes", []):
            for key, blend in shader_pass.get("m_State", {}).items():
                if re.fullmatch(r"rtBlend[0-7]", key) and isinstance(blend, dict):
                    mask = blend.get("colMask", {})
                    if isinstance(mask.get("val"), (int,float)):
                        yield mask


def literal_color_mask(mask):
    binding = mask.get("name")
    # Older SerializedShaderFloatValue stores the binding as a FastPropertyName.
    if isinstance(binding, dict):
        if "name" not in binding:
            return False
        binding = binding["name"]
    return binding in (None, "", "<noninit>")


def legacy_stencil_patch(name, script, reader_refs):
    if name.casefold() != "moza" and not effect_name(name):
        return None
    if len(re.findall(r"\bPass\s*\{", script)) != 1 or not re.search(r"\bZWrite\s+Off\b", script):
        return None
    if len(re.findall(r"\bStencil\s*\{", script)) != 1 or re.search(r"\b(?:Fallback|UsePass|GrabPass|Program)\b", script, re.I):
        return None
    writer = re.search(r"\bStencil\s*\{\s*Ref\s+(\d+)\s+(Pass(?:Front\s+Replace\s+PassBack)?\s+Replace)\s*\}", script)
    if not writer or int(writer[1]) not in reader_refs:
        return None
    # Keep line breaks and byte length so the standalone serialized object stays in place.
    start, end = writer.span(2)
    blank = re.sub(r"[^\r\n]", " ", writer[2])
    return script[:start] + "Comp Never" + blank[10:] + script[end:]


def legacy_texture_patch(script):
    # A dual-source image effect samples the scene and its downsampled copy.
    # Keep compiled programs and bindings intact, redirect just the texture name.
    if not isinstance(script, str) or "_SmallTex" not in script:
        return None
    programs = re.split(r'(?m)^[ \t]*Program[ \t]+"fp"[ \t]*\{', script)
    if len(programs) != 2 or not re.search(r'\bZTest\s+Always\b', programs[0]):
        return None
    fragment = programs[1]
    variants = re.split(r'(?m)^[ \t]*SubProgram[ \t]+"[^"]+"[ \t]*\{', fragment)[1:]
    bindings = re.compile(r'(?m)^([ \t]*SetTexture 0 \[_MainTex\] 2D 0[ \t]*\r?\n[ \t]*SetTexture 1 )\[_SmallTex\]( 2D 1[ \t]*\r?$)')
    if not variants or any(len(bindings.findall(v)) != 1 or v.count("_SmallTex") != 1 for v in variants):
        return None
    prefix = script[:len(script)-len(fragment)]
    return prefix + bindings.sub(r'\g<1>[_MainTex] \2', fragment)


def manual_legacy_shader(script):
    if not isinstance(script, str) or not re.match(r'^\s*Shader\s+"[^"\r\n]+"\s*\{', script):
        return None
    start = re.search(r'(?m)^[ \t]*SubShader\s*\{', script)
    if not start:
        return None
    prefix = script[:start.start()]
    # Preserve the property declarations and serialized byte count.
    tail = "SubShader { Pass { ColorMask 0 ZWrite Off ZTest Never } } Fallback Off }"
    available = len(script[start.start():].encode("utf-8"))
    if available < len(tail) or script[start.start():].rstrip() == tail:
        return None
    return prefix + tail.ljust(available)


def unity_file(path, change, rows, selected=None, catalog=False):
    import UnityPy
    from UnityPy.files import BundleFile
    # Load only this physical container. Embedded files are identified by both CAB name and path ID.
    env = UnityPy.load(str(path))
    bundled = isinstance(env.file, BundleFile)
    edited = {}
    standalone = None
    def identity(obj):
        # A standalone SerializedFile opened from bytes has a generated name.
        return (obj.assets_file.name if bundled else None, obj.path_id)
    candidates = []
    readers = {}
    for obj in env.objects:
        if obj.type.name != "Shader":
            continue
        tree = obj.read_typetree()
        name = tree.get("m_ParsedForm", {}).get("m_Name") or tree.get("m_Name", "")
        rank = name_rank(name)
        if not rank and not catalog:
            continue
        script = tree.get("m_Script", "")
        candidates.append((obj, tree, name, rank, script))
        if isinstance(script, str) and name.casefold().split("/")[-1] == "pixelation":
            ref = re.search(r"\bStencil\s*\{\s*Ref\s+(\d+)\s+Comp\s+Equal\s*\}", script)
            if ref and re.search(r"\bZTest\s+Always\b", script) and re.search(r'\bProgram\s+"fp"', script):
                readers.setdefault(id(obj.assets_file), set()).add(int(ref[1]))
    for obj, tree, name, rank, script in candidates:
        legacy = legacy_stencil_patch(name, script, readers.get(id(obj.assets_file), ())) if isinstance(script, str) else None
        fields = list(masks(tree))
        target = "\n".join((str(path), obj.assets_file.name if bundled else "", str(obj.path_id), name))
        manual = selected is not None and target in selected
        texture = legacy_texture_patch(script) if catalog or manual else None
        editable = [m for m in fields if (rank == 2 or catalog) and literal_color_mask(m) and m["val"] != 0]
        category = 2 if legacy is not None else max(rank,1) if texture is not None else rank
        generic = None
        if (catalog or manual) and not editable and legacy is None and texture is None:
            generic = manual_legacy_shader(script)
        rows.append({"file": str(path), "shader": name, "id": obj.path_id, "editable": len(editable) + int(any(v is not None for v in (legacy,texture,generic))), "manualDisable":generic is not None, "legacyStencil": legacy is not None, "target": target, "rank": category, "hint": category == 1})
        if change and (selected is None or manual) and (editable or legacy is not None or (manual and (texture is not None or generic is not None))):
            original = obj.get_raw_data() if not bundled else None
            if legacy is not None:
                tree["m_Script"] = legacy
            elif manual and texture is not None:
                tree["m_Script"] = texture
            elif manual and generic is not None:
                tree["m_Script"] = generic
            for m in editable:
                m["val"] = 0
            obj.save_typetree(tree)
            if not bundled:
                replacement = obj.data
                if standalone is None:
                    standalone = bytearray(path.read_bytes())
                start = obj.byte_start
                end = start + len(original)
                if len(replacement) != len(original) or standalone[start:end] != original:
                    raise ValueError("Shader object layout changed: " + str(path))
                standalone[start:end] = replacement
            edited[identity(obj)] = (name, [(m.get("name"), m["val"]) for m in fields], tree.get("m_Script"))
    if edited:
        payload = env.file.save(packer="original") if bundled else bytes(standalone)
        reread = UnityPy.load(payload)
        verified = set()
        for obj in reread.objects:
            key = identity(obj)
            if key in edited:
                tree = obj.read_typetree()
                name = tree.get("m_ParsedForm", {}).get("m_Name") or tree.get("m_Name", "")
                values = [(m.get("name"), m["val"]) for m in masks(tree)]
                if (name, values, tree.get("m_Script")) == edited[key]:
                    verified.add(key)
        if verified != edited.keys():
            raise RuntimeError("生成文件未通过 Shader 回读校验")
        candidates.clear()
        del reread, env, obj
        gc.collect()
        change.put(path, payload)


def native_settings(root, change, allowed):
    # Only edit explicit boolean settings in the game's own configuration files.
    key = rf"(?:b?(?:enable|show){EFFECT_WORD}|b?{EFFECT_WORD}(?:enabled|visible))"
    setting = re.compile(r"^([ \t]*"+key+r"[ \t]*=[ \t]*)(true|false|0|1)(?=[ \t]*(?:[;#].*)?\r?$)", re.I|re.M)
    found = []
    for folder in (root / "Config", root / "Saved/Config"):
        if not folder.is_dir(): continue
        for path in sorted(folder.rglob("*.ini")):
            raw = path.read_bytes()
            if raw.startswith(b"\xff\xfe"): encoding = "utf-16-le"
            elif raw.startswith(b"\xfe\xff"): encoding = "utf-16-be"
            else: encoding = "latin1"  # Byte-preserving for ASCII keys, UTF-8 and local code pages.
            text = raw.decode(encoding)
            matches = list(setting.finditer(text))
            if not matches: continue
            found.extend(str(path)+" | "+m.group().strip() for m in matches)
            if change:
                result = setting.sub(lambda m: m[1]+("0" if m[2] in ("0","1") else "False") if m[2].lower() in ("true","1") and allowed(str(path)+" | "+m.group().strip()) else m[0], text)
                if result != text: change.put(path, result.encode(encoding))
    return found


def unreal(data, root, change, allowed, edit=None):
    with tempfile.TemporaryDirectory() as out:
        exe = HOME / "backend/IoStore/UnrealEffectTool.exe"
        subprocess.run([str(exe), "scan", str(data), out], stdout=subprocess.DEVNULL, check=True)
        report = json.loads((Path(out) / "scan.json").read_text(encoding="utf-8"))
    classic={}
    published=set()
    for c in report["Containers"]:
        if c["Format"]!="Pak":continue
        archive=data/c["Name"]
        try:
            directory=cooked_pak.index(archive)
        except (ValueError,OSError,UnicodeError):
            directory=None
        if directory is None:continue
        c.update(Status="Read",IndexedFiles=len(directory))
        for key in directory:
            prefix="../../../"+root.name+"/Content/"
            if not key.startswith(prefix) or not key.endswith(".uasset"):continue
            rel=key[len(prefix):-7]
            if not all(part and part not in (".","..") and not re.search(r'[<>:"|?*\\]',part) for part in rel.split("/")):continue
            package="/Game/"+rel
            if c["Name"].startswith("UMR_Cooked_"):
                published.add(package)
                continue
            report["Files"].append({"Path":key})
            classic.setdefault(package,[]).append((archive,directory,key[:-7]))
    for container in report["Containers"]:
        if container["Format"] != "Pak" or container["Status"]=="Read": continue
        if container["Name"].casefold()=="umr_mountprobe_p.pak" and patch_pak.probe_status(root,data)=="probePresent":
            container.update(Status="Read", IndexedFiles=1, Flags=0)
            continue
        try:
            names = pak_index.paths(data / container["Name"])
        except (ValueError, OSError) as error:
            container["Status"] = str(error)
            continue
        if names is not None:
            report["Files"].extend({"Path": name} for name in names)
            container["Status"] = "Read"
            container["IndexedFiles"] = len(names)
    if data.name.lower() == "content":
        report["Files"] = [{"Path": root.name+"/Content/"+p.relative_to(data).as_posix()} for p in data.rglob("*.uasset")]
    incomplete = False
    for container in report["Containers"]:
        status = container["Status"]
        if status in ("Read", "Read; signature not verified"):
            continue
        incomplete = True
        if status.startswith("Encrypted index") or (container["Format"] == "Pak" and container["Flags"] & 2):
            issue = "encryptedIndex"
            container["Status"] = "AES-256 encrypted index; a matching key is required"
        elif status.startswith("TOC version") or status.startswith("Footer read"):
            issue = "unsupportedIndex"
        elif status.startswith(("Invalid ", "Incomplete ", "Not an IoStore", "Pak footer not recognized")):
            issue = "invalidIndex"
        else:
            issue = "unreadIndex"
        container["issue"] = issue
    encrypted = any(c.get("issue")=="encryptedIndex" for c in report["Containers"])
    names={}
    if encrypted:
        names = patch_pak.manifest_matches(root,name_rank)
        iostore = any(c["Format"]=="IoStore" and c["Name"].lower()!="global.utoc" for c in report["Containers"])
        signed = any(data.glob("*.sig")) or any(c["Format"]=="IoStore" and c["Flags"]&4 for c in report["Containers"])
        eligible = [k for k,v in names.items() if not iostore and v.endswith(".uasset")
                    and Path(v).stem.casefold().startswith("m_") and effect_name(Path(v).stem)]
        ui_event("externalPak",names=sorted(names),eligible=eligible,signed=signed,iostore=iostore,mount=patch_pak.mount_evidence(root,data))
    if encrypted and not edit:
        manual_change = change if os.environ.get("UMR_SELECTION") else None
        material_strategy.process(root, data, names, EFFECT_WORD,
                                  manual_change, allowed, ui_event)
    assets = {"actors": [], "materials": [], "hints": []}
    for row in report["Files"]:
        stem = Path(row["Path"]).stem
        rank = name_rank(stem)
        if not rank or not row["Path"].endswith(".uasset"):
            continue
        parts = row["Path"].rsplit("/Content/", 1)
        if len(parts) != 2:
            continue
        mount = parts[0].split("/")[-1]
        if mount.lower() == root.name.lower():
            mount = "Game"
        elif "/plugins/" not in ("/"+parts[0].lower()+"/"):
            continue
        path = "/" + mount + "/" + parts[1][:-7] + "." + stem
        if rank == 1:
            if stem.lower().startswith(("bp_", "m_", "mi_")): assets["hints"].append(path)
        elif dedicated_actor(stem):
            assets["actors"].append(path+"_C")
        elif stem.lower().startswith(("m_", "mi_")):
            assets["materials"].append(path)
    legacy_mode=not any(c["Format"]=="IoStore" and c["Name"].lower()!="global.utoc" for c in report["Containers"])
    available={m.rsplit(".",1)[0] for m in assets["materials"]}|{k for k,v in names.items() if v.endswith(".uasset") and Path(v).stem.casefold().startswith(("m_","mi_"))}
    candidates=sorted(available) if legacy_mode else []
    readable=set()
    for k in candidates:
        records=classic.get(k,[])
        if len(records)!=1:continue
        archive,entries,base=records[0]
        parts=[entries.get(base+ext) for ext in cooked_pak.EXTENSIONS if ext in (".uasset",".uexp") or base+ext in entries]
        if all(cooked_pak.readable(archive,row) for row in parts):
            readable.add(k)
    ui_event("cookedEditor",targets=candidates,readable=sorted(readable))
    if edit:
        action,package,source=edit
        if package not in candidates:raise ValueError("Not a scanned legacy material")
        records=classic.get(package,[])
        if action=="replaceCooked":
            if not source:raise ValueError("Select a compatible cooked replacement material.")
            files=cooked_pak.replacement(Path(source),root,package)
            dest=cooked_pak.install(files,root,data,package,change)
            ui_event("installedCooked",path=str(dest))
        else:
            if len(records)!=1:raise ValueError("A single readable classic PAK entry is required")
            files=cooked_pak.group(*records[0])
            cooked_pak.validate(files,package)
            parent=Path(source)
            with tempfile.TemporaryDirectory(dir=parent) as temp:
                stage=Path(temp)/"material"
                stage.mkdir()
                for ext,raw in files.items():
                    (stage/(package.rsplit("/",1)[-1]+ext)).write_bytes(raw)
                try:
                    cooked_pak.export_json(stage,package,unreal_runtime.engine_version(unreal_runtime.executable(root)))
                except (ValueError,OSError,subprocess.SubprocessError) as error:
                    ui_event("jsonSkipped",detail=str(error))
                destination=parent/("UMR-export-"+uuid.uuid4().hex[:8])
                stage.rename(destination)
            ui_event("cookedExport",path=str(destination))
        return
    scalar_rules={}
    for package in candidates:
        records=classic.get(package,[])
        if len(records)!=1 or package in published or not effect_name(package.rsplit("/",1)[-1]):continue
        try:
            files=cooked_pak.group(*records[0])
            modified=cooked_pak.scalar_edits(files,package)
        except (ValueError,UnicodeError,struct.error):
            continue
        if modified:
            scalar_rules[package+"."+package.rsplit("/",1)[-1]]=(package,modified)
    plans,patched,meshes=unreal_material.inspect(exe,root,data,report,assets["materials"],effect_name) if assets["materials"] else ({},[],[])
    ui_event("unreal", targets=assets, materialRules=list(plans)+list(scalar_rules), scalarRules=list(scalar_rules), patchedMaterials=patched+[k+"."+k.rsplit("/",1)[-1] for k in published], meshes=meshes, incomplete=incomplete, count=len(report["Files"]), containers=report["Containers"])
    print(json.dumps(assets, ensure_ascii=False), flush=True)
    print("IoStore indexed:",len(report["Files"]), " | ", ", ".join(c["Name"]+" "+c["Status"] for c in report["Containers"]),flush=True)
    
    if change and os.environ.get("UMR_SELECTION"):
        for target,(package,modified) in scalar_rules.items():
            if allowed(target):
                base=root.name+"/Content/"+package.removeprefix("/Game/")
                cooked_pak.install({base+ext:raw for ext,raw in modified.items()},root,data,package,change)
    if change and plans:
        manual=bool(os.environ.get("UMR_SELECTION"))
        unreal_material.write(exe,[item for target, items in plans.items() if allowed(target) and
                                   (manual or target in assets["materials"]) for item in items],change,root)
    settings = native_settings(root, change, allowed)
    ui_event("native", settings=settings)
    if change and not plans and not settings and not os.environ.get("UMR_SELECTION"):
        raise ValueError("No supported native override found.")


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("action",choices=["detect","scan","apply","restore","restoreAll","launch","dx11","buildPak","exportCooked","replaceCooked"])
    parser.add_argument("game")

    args=parser.parse_args()
    if args.action=="buildPak":
        args.action="replaceCooked"
    engine,root,data=detect(args.game)
    ui_event("game", engine=engine, root=str(root), data=str(data))
    print(engine, str(root), str(data), sep="\n",flush=True)
    if engine == "Unreal":
        version = unreal_runtime.engine_version(unreal_runtime.executable(root))
        ui_event("version", value=version or "")
        platforms = unreal_runtime.shader_platforms(root)
        if platforms:
            ui_event("platforms", value=", ".join(platforms))
    if args.action=="detect": return
    if args.action in ("apply", "restore", "restoreAll", "launch", "dx11","replaceCooked"):
        # Windows releases the non-inheritable mutex handle when this worker exits.
        import ctypes
        from ctypes import wintypes
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.CreateMutexW.argtypes = (ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR)
        kernel.CreateMutexW.restype = wintypes.HANDLE
        key = hashlib.sha256(os.path.normcase(str(root)).encode()).hexdigest()
        handle = kernel.CreateMutexW(None, True, "Local\\GameEffectTool-" + key)
        if not handle or ctypes.get_last_error() == 183:
            raise RuntimeError("此游戏已有另一项修改正在运行")
        executable = (root / (data.name[:-5] + ".exe")) if engine == "Unity" else None
        if engine == "Godot": executable = data.with_suffix(".exe")
        executables = [executable] if executable else [p for p in [unreal_runtime.executable(root)] if p]
        if engine.startswith("RPG Maker"):
            executables = list(root.glob("*.exe"))
        if engine == "RPG Developer Bakin":
            executables = [data.parent/"bakinplayer.exe", *root.glob("*.exe")]
        for exe in executables:
            env = dict(os.environ, EFFECT_GAME_EXE=str(exe))
            probe = ("$p=$env:EFFECT_GAME_EXE; $n=[IO.Path]::GetFileNameWithoutExtension($p); "
                     "if(Get-Process -Name $n -ErrorAction SilentlyContinue | Where-Object "
                     "{ $_.Path -eq $p }){exit 3};exit 0")
            result = subprocess.run(["powershell.exe","-NoProfile","-Command",probe],env=env)
            if result.returncode == 3:
                raise RuntimeError("请保存并退出游戏，再应用或还原")
            result.check_returncode()
    if args.action in ("launch", "dx11"):
        exe = unreal_runtime.executable(root) if engine == "Unreal" else None
        if not exe:
            raise ValueError("Compatible Unreal Win64 game executable not found.")
        if args.action == "launch":
            if not unreal_runtime.launch_default(root, exe):
                return
            # A bootstrapper may exit while its shipping process is still alive.
            if subprocess.run(["powershell.exe","-NoProfile","-Command",probe], env=env).returncode != 0:
                return
            ui_event("retry")
        shortcut = unreal_runtime.dx11_shortcut(root, exe)
        ui_event("dx11Shortcut", path=str(shortcut))
        os.startfile(str(exe), arguments="-dx11", cwd=str(exe.parent))
        return
    if args.action in ("restore", "restoreAll"):
        store = root / ".effecttool"
        manifests = sorted((m for m in store.glob("*/manifest.json") if not (m.parent/"restored").exists()),
                           key=lambda m: (m.stat().st_mtime_ns, m.parent.name), reverse=True)
        if not manifests:
            ui_event("unchanged")
            print("没有待还原的修改")
            return
        if args.action == "restoreAll":
            verify_restore_chain(root, manifests)
            for count, manifest in enumerate(manifests, 1):
                restore(root, manifest.parent)
                ui_event("restoreProgress", count=count, total=len(manifests))
            print("已恢复修改批次", len(manifests))
        else:
            restore(root, manifests[0].parent)
            ui_event("restored")
            print("已还原")
        return
    selection_path = os.environ.get("UMR_SELECTION")
    selected = None
    edit = None
    if selection_path and args.action in ("apply","buildPak","replaceCooked","exportCooked"):
        selection = json.loads(Path(selection_path).read_text(encoding="utf-8-sig"))
        if Path(selection["data"]) != data or not isinstance(selection["targets"], list):
            raise ValueError("Selection does not match the scanned game.")
        selected = set(selection["targets"])
    if args.action in ("replaceCooked","exportCooked"):
        if engine!="Unreal" or not selected or len(selected)!=1:raise ValueError("Select one scanned material")
        edit=(args.action,next(iter(selected)),selection["file"])
    catalog = os.environ.get("UMR_CATALOG") == "1"
    if catalog and args.action == "apply" and selected is None:
        raise ValueError("Missing selection.")
    def allowed(target):
        return selected is None or target in selected
    change=Changes(root) if args.action in ("apply","replaceCooked") else None
    try:
        if engine=="Unreal":
            unreal(data,root,change,allowed,edit)
        elif engine.startswith("RPG Maker"):
            rpgmaker.process(data, engine, change, name_rank, ui_event, allowed)
        elif engine=="RPG Developer Bakin":
            bakin.process(data, change, name_rank, ui_event, allowed)
        elif engine=="Godot":
            rows = godot_pack.process(data, change, name_rank, ui_event, allowed)
            print(json.dumps(rows, ensure_ascii=False), flush=True)
        else:
            rows=[]; count=0; errors=0
            for path in asset_files(data):
                count+=1
                try:
                    unity_file(path, change, rows, selected, catalog or selected is not None)
                except Exception as e:
                    if change: raise
                    errors+=1; ui_event("error", message=str(e), path=str(path)); print("未读取",path,str(e),flush=True)
                gc.collect()
            ui_event("unity", rows=rows, count=count, errors=errors)
            print(json.dumps(rows, ensure_ascii=False),flush=True)
            print("资源容器",count,"读取错误",errors,"Shader 匹配",len(rows),flush=True)
        if change:
            ui_event("write", count=len(change.items), backups=[str(root / item["backup"]) for item in change.items if item.get("backup")])
            print("写入文件",len(change.items),"备份",str(change.folder) if change.items else "无")
    except BaseException:
        if change and change.items: restore(root,change.folder)
        raise

if __name__=="__main__":
    # The embedded Windows interpreter may use the ANSI code page for redirected pipes.
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    try:
        main()
    except Exception as exc:
        code = getattr(exc, "winerror", None)
        key = ("shareOffline" if code in (53, 55, 59, 64, 67, 121, 1201, 1222, 1231, 2250)
               else "pathDenied" if code in (5, 65, 86, 1326) else "")
        ui_event("error", message=str(exc), reason=key)
        raise






