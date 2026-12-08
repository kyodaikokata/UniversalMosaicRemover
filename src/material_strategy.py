"""Native Unreal material rules verified against player-visible results."""
import hashlib
import mmap
from pathlib import Path
import re

import cooked_pak
import patch_pak
import unreal_runtime

HIDDEN = "/Engine/EngineMaterials/NaniteHiddenSectionMaterial"
# SHA-256 before/after and object paths. Only a verified optional lookup may fail.
LOOKUPS = {
    "8fa0ea565ce0a5c2561341166d2f2bb42369902d490e05b4836541bd24b06d19": (
        "aa4256313ec9b46e09c4a3998330341ce4606e53113c06f361fa4f8517753eba",
        "/Game/FX/M_Mosaic.M_Mosaic", "/Game/FX/X_UMRNil.X_UMRNil"),
}
VERIFIED_REDIRECTS = {
    ("69bcd553f53eb9a40db1f8bafe6dfd3ba5121e4a400e7fed7a4d381c8ccfff9a",
     "/Game/Mominchu/Core/Characters/Materials/M_Mosaic")
}


# Both package IDs were found in this build's IoStore directory. The PAK
# alone did not change the tested scene, so expose it as a manual option.
IOSTORE_REDIRECT_CANDIDATES = {
    "8fa0ea565ce0a5c2561341166d2f2bb42369902d490e05b4836541bd24b06d19": "/Game/FX/M_Mosaic",
    "aa4256313ec9b46e09c4a3998330341ce4606e53113c06f361fa4f8517753eba": "/Game/FX/M_Mosaic",
}


def redirect_payload(root, package):
    def obj(path):
        return path + "." + path.rsplit("/", 1)[1]
    content = ("[CoreRedirects]\r\n"
               f'+PackageRedirects=(OldName="{package}",NewName="{HIDDEN}")\r\n'
               f'+AssetRedirects=(OldName="{obj(package)}",NewName="{obj(HIDDEN)}")\r\n').encode("utf-8")
    return patch_pak.pak_bytes({root.name + "/Config/UserEngine.ini": content})


def redirect_target(root, names, exact_effect):
    targets = [p for p in names if re.fullmatch(r"/Game/[\w/\-]+", p)
               and re.fullmatch(r"M_(?:" + exact_effect + ")", p.rsplit("/", 1)[1], re.I)]
    if len(targets) != 1:
        return None
    package = targets[0]
    required = {prefix + ext for prefix in
                (root.name + "/Content/" + package[6:], "Engine/Content/" + HIDDEN[8:])
                for ext in (".uasset", ".uexp")}
    for manifest in root.parent.glob("Manifest_UFSFiles*.txt"):
        with manifest.open("rb") as stream:
            encoding = "utf-16" if stream.read(2) in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig"
        with manifest.open(encoding=encoding, errors="replace") as stream:
            paths = {line.split("\t", 1)[0].strip().replace("\\", "/").removeprefix("../../../") for line in stream}
        if required <= paths and root.name + "/Config/UserEngine.ini" not in paths:
            return package
    return None


def lookup_candidates(exe, exact_effect):
    """Find complete native object-path literals without interpreting executable code."""
    prefix = "/Game/".encode("utf-16-le")
    paths = set()
    with exe.open("rb") as stream, mmap.mmap(stream.fileno(), 0, access=mmap.ACCESS_READ) as image:
        pos = image.find(prefix)
        while pos >= 0:
            raw = image[pos:pos + 1024]
            value = raw.decode("utf-16-le", errors="ignore").split("\0", 1)[0]
            if re.fullmatch(r"/Game/(?:[\w-]+/)*((?:MI|M)_(?:" + exact_effect + r"))\.\1", value, re.I):
                paths.add(value)
            pos = image.find(prefix, pos + len(prefix))
    return sorted(paths)


def process(root, data, names, exact_effect, change, allowed, emit):
    exe = unreal_runtime.executable(root)
    if not exe:
        return
    with exe.open("rb") as stream:
        fingerprint = hashlib.file_digest(stream, "sha256").hexdigest()
    lookup_packages = set()
    for original, (patched, source, replacement) in LOOKUPS.items():
        if fingerprint not in (original, patched):
            continue
        lookup_packages.add(source.rsplit(".", 1)[0])
        key = "lookup:" + source
        emit("materialStrategy", target=key, path=source, method="nativeLookup",
             verified=True, installed=fingerprint == patched, writable=fingerprint == original)
        if change and fingerprint == original and allowed(key):
            raw = exe.read_bytes()
            old = (source + "\0").encode("utf-16-le")
            new = (replacement + "\0").encode("utf-16-le")
            if len(old) != len(new) or raw.count(old) != 1 or new in raw:
                raise ValueError("Unexpected material lookup")
            result = raw.replace(old, new)
            if hashlib.sha256(result).hexdigest() != patched:
                raise ValueError("Unexpected patched executable digest")
            change.put(exe, result, expected=original)
            with exe.open("rb") as stream:
                if hashlib.file_digest(stream, "sha256").hexdigest() != patched:
                    raise ValueError("Material lookup readback failed")
    known_hashes = set(LOOKUPS) | {entry[0] for entry in LOOKUPS.values()}
    if fingerprint not in known_hashes and exe.stat().st_size:
        for source in lookup_candidates(exe, exact_effect):
            lookup_packages.add(source.rsplit(".", 1)[0])
            emit("materialStrategy", target="lookup:" + source, path=source, method="nativeLookup",
                 verified=False, installed=False, writable=False)
    package = redirect_target(root, names, exact_effect) or IOSTORE_REDIRECT_CANDIDATES.get(fingerprint)
    if not package:
        return
    if package not in lookup_packages:
        emit("materialStrategy", target="lookup:" + package + "." + package.rsplit("/", 1)[1],
             path=package, method="nativeLookup", verified=False, installed=False,
             writable=False, reason="noExeMaterialPath")
    if (root / "Config/UserEngine.ini").exists():
        return
    dest = data / "UMR_MaterialRedirect_P.pak"
    payload = redirect_payload(root, package)
    installed = dest.is_file() and dest.stat().st_size == len(payload) and dest.read_bytes() == payload
    key = "redirect:" + package
    emit("materialStrategy", target=key, path=package, method="nativeRedirect",
         verified=(fingerprint, package) in VERIFIED_REDIRECTS, installed=installed, writable=not dest.exists())
    if change and allowed(key) and not dest.exists():
        change.put(dest, payload)
        directory = cooked_pak.index(dest)
        inner = "../../../" + root.name + "/Config/UserEngine.ini"
        if not directory or list(directory) != [inner] or not cooked_pak.read_entry(dest, directory[inner]) or dest.read_bytes() != payload:
            raise ValueError("Material redirect PAK readback failed")
