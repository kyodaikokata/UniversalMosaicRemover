"""Inspect standalone Godot resource packs and patch dedicated screen overlays."""
import hashlib
import mmap
from pathlib import PurePosixPath
import re
import struct


def header(path):
    with path.open("rb") as f:
        return f.read(4) == b"GDPC"


def index(buf):
    if len(buf) < 88 or buf[:4] != b"GDPC":
        raise ValueError("Invalid Godot PCK header")
    fmt, major, minor, patch = struct.unpack_from("<4I", buf, 4)
    if fmt not in (1, 2, 3):
        raise ValueError(f"Unsupported Godot PCK format {fmt}")
    base, pos = 0, 84
    if fmt >= 2:
        flags, base = struct.unpack_from("<IQ", buf, 20)
        if flags & ~2:
            raise ValueError("Encrypted or unsupported Godot PCK directory")
        pos = 96 if fmt == 2 else struct.unpack_from("<Q", buf, 32)[0]
    start = pos
    if not 0 <= pos <= len(buf)-4:
        raise ValueError("Invalid Godot PCK directory offset")
    count, = struct.unpack_from("<I", buf, pos)
    pos += 4
    entries = []
    if count > 2_000_000:
        raise ValueError("Invalid Godot PCK entry count")
    for _ in range(count):
        n, = struct.unpack_from("<I", buf, pos)
        pos += 4
        if not 0 < n <= 65536 or pos+n+32+(4 if fmt >= 2 else 0) > len(buf):
            raise ValueError("Invalid Godot PCK entry")
        name = buf[pos:pos+n].rstrip(b"\0").decode("utf-8")
        pos += n
        offset, size = struct.unpack_from("<QQ", buf, pos)
        checksum = pos + 16
        pos += 32
        flags = 0
        if fmt >= 2:
            flags, = struct.unpack_from("<I", buf, pos)
            pos += 4
        offset += base
        if offset + size > len(buf):
            raise ValueError("Invalid resource extent: " + name)
        entries.append((name, offset, size, checksum, flags))
    earliest = {1:88, 2:100, 3:104}[fmt]
    for name, offset, size, _, _ in entries:
        if size and (offset < earliest or (offset < pos and offset+size > start)):
            raise ValueError("Resource overlaps pack metadata: " + name)
    return f"{major}.{minor}.{patch}", entries


def overlay(source):
    # Keep byte positions while ignoring shader comments, including braces inside them.
    code = re.sub(rb"//[^\r\n]*|/\*.*?\*/", lambda m: b" "*len(m[0]), source, flags=re.S)
    if not re.search(rb"\bshader_type\s+canvas_item\s*;", code):
        return None
    match = re.search(rb"\bvoid\s+fragment\s*\(\s*\)\s*\{", code)
    if not match or b"#" in code:
        return None
    begin = match.end()
    depth = 1
    for end in range(begin, len(code)):
        ch = code[end]
        depth += (ch == 123) - (ch == 125)
        if depth:
            continue
        body = code[begin:end]
        if body.strip() == b"discard;":
            return source
        if not (re.search(rb"\bSCREEN_UV\b", body) and
                re.search(rb"\b(?:hint_screen_texture|SCREEN_TEXTURE)\b", code) and
                re.search(rb"\b(?:floor|round|trunc)\s*\(", body)):
            return None
        return source[:begin] + b"discard;".ljust(len(body)) + source[end:]
    return None


def process(path, change, name_rank, emit, allowed=lambda target: True):
    with path.open("rb") as f, mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_COPY if change else mmap.ACCESS_READ) as buf:
        version, entries = index(buf)
        original = hashlib.sha256(buf).hexdigest() if change else None
        rows, edits = [], []
        for name, offset, size, checksum, flags in entries:
            asset = PurePosixPath(name)
            if asset.suffix.lower() not in (".gdshader", ".shader") or not name_rank(asset.stem):
                continue
            if name_rank(asset.stem) == 1:
                rows.append(dict(path=name, state="nameHint"))
                continue
            state = "unsupportedShader"
            if not flags and 0 < size <= 2*1024*1024:
                source = buf[offset:offset+size]
                stored = buf[checksum:checksum+16]
                if stored != bytes(16) and stored != hashlib.md5(source).digest():
                    raise ValueError("PCK checksum mismatch: " + name)
                replacement = overlay(source)
                if replacement is not None:
                    state = "patched" if replacement == source else "editable"
                    if change and replacement != source and allowed(name):
                        if any(other != checksum and size2 and pos < offset+size and offset < pos+size2
                               for _, pos, size2, other, _ in entries):
                            raise ValueError("Shared PCK entry: " + name)
                        edits.append((offset, replacement, checksum, stored))
            rows.append(dict(path=name, state=state))
        emit("godot", version=version, count=len(entries), rows=rows)
        if edits:
            for offset, data, checksum, stored in edits:
                buf[offset:offset+len(data)] = data
                if stored != bytes(16):
                    buf[checksum:checksum+16] = hashlib.md5(data).digest()
                if overlay(buf[offset:offset+len(data)]) != data:
                    raise ValueError("Godot shader verification failed")
            # On Windows the source mapping must close before replacing the file.
            import tempfile
            with tempfile.TemporaryFile() as staged:
                staged.write(buf)
                buf.close()
                f.close()
                staged.seek(0)
                with mmap.mmap(staged.fileno(), 0, access=mmap.ACCESS_READ) as output:
                    change.put(path, output, expected=original)
        return rows

