"""Build standalone Unreal PAKs from public manifests and newly cooked content."""
import hashlib
import json
import os
from pathlib import Path
import re
import struct
import subprocess
import tempfile
import uuid
import zipfile


def manifest_matches(root, rank):
    matches = {}
    for manifest in sorted(root.parent.glob("Manifest_UFSFiles*.txt")):
        with manifest.open("rb") as source:
            encoding = "utf-16" if source.read(2) in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig"
        with manifest.open(encoding=encoding, errors="replace") as source:
            for line in source:
                path = line.split("\t", 1)[0].strip().replace("\\", "/").removeprefix("../../../")
                project, sep, leaf = path.partition("/Content/")
                if not sep or project.casefold() != root.name.casefold() or not leaf.endswith((".uasset", ".usf", ".ush")):
                    continue
                if any(not part or part in (".","..") or re.search(r'[<>:"|?*\x00-\x1f]',part) for part in leaf.split("/")):
                    continue
                stem = Path(leaf).stem
                if rank(stem) and (stem.lower().startswith(("m_", "mi_")) or leaf.endswith((".usf",".ush"))):
                    matches["/Game/"+leaf.rsplit(".",1)[0]] = leaf
    return matches


def probe_status(root, data):
    pak = data/"UMR_MountProbe_P.pak"
    if not pak.is_file():
        return "probeAbsent"
    if pak.stat().st_size > 4096:
        return "probeInvalid"
    payload = pak.read_bytes()
    marker = re.search(rb"UMR-[0-9a-f]{32}", payload)
    if marker is None:
        return "probeInvalid"
    value = marker.group()
    expected = pak_bytes({root.name+"/Content/UMR/"+value.decode()+".txt":value})
    return "probePresent" if expected == payload else "probeInvalid"


def mount_evidence(root, data):
    state = probe_status(root,data)
    if state != "probePresent":
        return state
    pak = data/"UMR_MountProbe_P.pak"
    folders = {root/"Saved/Logs",root.parent/"Saved/Logs"}
    if os.environ.get("LOCALAPPDATA"):
        folders.add(Path(os.environ["LOCALAPPDATA"])/root.name/"Saved/Logs")
    candidates = []
    for folder in folders:
        for path in folder.glob("*.log"):
            try:
                stamp=path.stat().st_mtime_ns
                if stamp >= pak.stat().st_mtime_ns:
                    candidates.append((stamp,path))
            except OSError:
                continue
    for _,log in sorted(candidates,reverse=True):
        try:
            with log.open("rb") as stream:
                head=stream.read(4)
                start=max(0,log.stat().st_size-8*1024*1024)
                stream.seek(start-start%2)
                encoding="utf-16-le" if head.startswith(b"\xff\xfe") or head[1:2]==b"\0" else "utf-8-sig"
                lines=stream.read().decode(encoding,errors="replace").splitlines()
        except OSError:
            continue
        for line in reversed(lines):
            if "umr_mountprobe_p.pak" in line.casefold() and "logpakfile:" in line.casefold():
                if re.search(r"(?i)failed to mount|unable to mount|invalid signature",line):
                    return "probeRejected"
                if re.search(r"(?i)\bmounted (?:pak file|pakfile|pak)\b",line):
                    return "probeMounted"
    return "probePresent"


def fstring(text):
    wide = not text.isascii()
    data = (text+"\0").encode("utf-16-le" if wide else "ascii")
    return struct.pack("<i", -len(data)//2 if wide else len(data))+data


def pak_bytes(files):
    # UE PAK v3, uncompressed entries, legacy full index.
    data = bytearray()
    index = bytearray(fstring("../../../")+struct.pack("<i",len(files)))
    for name, payload in sorted(files.items()):
        offset = len(data)
        fields = struct.pack("<qqI",len(payload),len(payload),0)+hashlib.sha1(payload).digest()+struct.pack("<BI",0,0)
        data.extend(bytes(8)+fields+payload)
        index.extend(fstring(name)+struct.pack("<q",offset)+fields)
    footer = struct.pack("<I i q q",0x5a6f12e1,3,len(data),len(index))+hashlib.sha1(index).digest()
    return bytes(data+index+footer)


def engine_tools(version):
    import winreg
    minor = ".".join(version.split(".")[:2])
    engines = []
    for keyname in (rf"SOFTWARE\EpicGames\Unreal Engine\{minor}",):
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,keyname) as key:
                engines.append(Path(winreg.QueryValueEx(key,"InstalledDirectory")[0]))
        except OSError:
            pass
    if os.environ.get("UE_ENGINE_ROOT"):
        engines.insert(0,Path(os.environ["UE_ENGINE_ROOT"]))
    engines.append(Path(os.environ.get("ProgramFiles","C:/Program Files"))/"Epic Games"/("UE_"+minor))
    for engine in engines:
        base = engine/"Engine"
        try:
            meta=json.loads((base/"Build/Build.version").read_text(encoding="utf-8-sig"))
        except (OSError,ValueError):
            continue
        if f"{meta.get('MajorVersion')}.{meta.get('MinorVersion')}" == minor:
            editor=base/"Binaries/Win64/UnrealEditor-Cmd.exe"
            if editor.is_file():
                return editor
    return None


EDITOR_SCRIPT = """import json, unreal
from pathlib import Path
spec = json.loads(Path(__file__).with_name("targets.json").read_text(encoding="utf-8"))
source = json.loads(Path(__file__).with_name("invisible.gltf").read_text(encoding="utf-8"))["materials"][0]
rgba = source["pbrMetallicRoughness"]["baseColorFactor"]
if source["alphaMode"] != "BLEND" or "KHR_materials_unlit" not in source["extensions"] or rgba != [0,0,0,0]:
    raise RuntimeError("Unsupported invisible material template")
for asset in spec:
    package, name = asset.rsplit("/", 1)
    material = unreal.AssetToolsHelpers.get_asset_tools().create_asset(name,package,unreal.Material,unreal.MaterialFactoryNew())
    if not material:
        raise RuntimeError(asset)
    material.set_editor_property("blend_mode",unreal.BlendMode.BLEND_TRANSLUCENT)
    material.set_editor_property("shading_model",unreal.MaterialShadingModel.MSM_UNLIT)
    material.set_editor_property("used_with_skeletal_mesh",True)
    zero = unreal.MaterialEditingLibrary.create_material_expression(material,unreal.MaterialExpressionConstant)
    zero.set_editor_property("r",float(rgba[3]))
    if not unreal.MaterialEditingLibrary.connect_material_property(zero,"",unreal.MaterialProperty.MP_OPACITY):
        raise RuntimeError("Opacity connection failed")
    unreal.MaterialEditingLibrary.recompile_material(material)
    if not unreal.EditorAssetLibrary.save_loaded_asset(material):
        raise RuntimeError(asset)
"""


def prepare(root, version, selected, platforms, workspace):
    workspace.mkdir(parents=True,exist_ok=True)
    out=Path(tempfile.mkdtemp(prefix="UMR-",dir=workspace))
    marker=("UMR-"+uuid.uuid4().hex).encode()
    probe=out/"UMR_MountProbe_P.pak"
    probe.write_bytes(pak_bytes({root.name+"/Content/UMR/"+marker.decode()+".txt":marker}))
    if not selected:
        return out, "probeOnly"
    project=out/"Overlay.uproject"
    project.write_text(json.dumps({"FileVersion":3,"Plugins":[{"Name":"PythonScriptPlugin","Enabled":True},{"Name":"EditorScriptingUtilities","Enabled":True}]}),encoding="utf-8")
    (out/"targets.json").write_text(json.dumps(sorted(selected),ensure_ascii=False),encoding="utf-8")
    script=out/"material.py"
    script.write_text(EDITOR_SCRIPT,encoding="utf-8")
    config=out/"Config"
    config.mkdir()
    (config/"DefaultGame.ini").write_text("[/Script/UnrealEd.ProjectPackagingSettings]\nbShareMaterialShaderCode=False\nbSharedMaterialNativeLibraries=False\n",encoding="utf-8")
    rhi=["[/Script/WindowsTargetPlatform.WindowsTargetSettings]"]
    for fmt,api in [("PCD3D_SM5","D3D11"),("PCD3D_SM6","D3D12")]:
        if fmt in platforms:
            rhi.append(f"+{api}TargetedShaderFormats={fmt}")
    (config/"DefaultEngine.ini").write_text("\n".join(rhi)+"\n",encoding="utf-8")
    templates=Path(__file__).with_name("materials")
    for filename in ("invisible.gltf","NOTICE.txt"):
        (out/filename).write_bytes((templates/filename).read_bytes())
    # Cooked UObject names include the target path. Only reuse the exact cook inputs.
    key = hashlib.sha256()
    for filename in ("invisible.gltf","material.py","targets.json","Config/DefaultEngine.ini","Config/DefaultGame.ini","Overlay.uproject"):
        key.update(hashlib.sha256((out/filename).read_bytes()).digest())
    key.update(json.dumps([root.name,version,"Windows",sorted(platforms)],ensure_ascii=True).encode())
    cache_name=key.hexdigest()+".zip"
    cache_dir=workspace/"CookedMaterials"
    prefix=root.name+"/Content/"
    required={prefix+a.removeprefix("/Game/")+ext for a in selected for ext in (".uasset",".uexp")}
    permitted=required|{prefix+a.removeprefix("/Game/")+".ubulk" for a in selected}
    for cached in (templates/"cooked"/cache_name,cache_dir/cache_name):
        if not cached.is_file():
            continue
        try:
            with zipfile.ZipFile(cached) as archive:
                names=set(archive.namelist())
                if not required<=names<=permitted or len(names)!=len(archive.infolist()):
                    continue
                if sum(item.file_size for item in archive.infolist())>256*1024*1024:
                    continue
                files={name:archive.read(name) for name in sorted(names)}
                if any(not payload or (name.endswith(".uasset") and not payload.startswith(bytes.fromhex("c1832a9e"))) for name,payload in files.items()):
                    continue
            (out/"UMR_Material_P.pak").write_bytes(pak_bytes(files))
            return out,"builtPak"
        except (OSError,ValueError,zipfile.BadZipFile):
            continue
    editor=engine_tools(version)
    if editor is None:
        return out,"needCook"
    common=[str(editor),str(project),"-unattended","-nop4","-nosplash"]
    subprocess.run(common+["-ExecutePythonScript="+str(script)],check=True)
    subprocess.run(common+["-run=Cook","-targetplatform=Windows","-CookAll","-unversioned"],check=True)
    files={}
    for asset in selected:
        rel=asset.removeprefix("/Game/")
        cooked=out/"Saved/Cooked/Windows/Overlay/Content"
        for ext in (".uasset",".uexp",".ubulk"):
            f=cooked/(rel+ext)
            if f.exists():
                files[root.name+"/Content/"+rel+ext]=f.read_bytes()
            elif ext!=".ubulk":
                raise RuntimeError("Missing cooked material: "+str(f))
    cache_dir.mkdir(exist_ok=True)
    staged=cache_dir/(uuid.uuid4().hex+".tmp")
    try:
        with zipfile.ZipFile(staged,"w",zipfile.ZIP_STORED) as archive:
            for name,payload in files.items():
                archive.writestr(name,payload)
        os.replace(staged,cache_dir/cache_name)
    finally:
        staged.unlink(missing_ok=True)
    (out/"UMR_Material_P.pak").write_bytes(pak_bytes(files))
    return out,"builtPak"
