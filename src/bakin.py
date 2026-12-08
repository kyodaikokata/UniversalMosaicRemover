"""Read BKNPAK v1 directory tables and edit dedicated PNG overlays in the resource table."""
import hashlib
import io
import mmap
from pathlib import PureWindowsPath
import re
import struct
import tempfile
import zipfile
import zlib

NAMES = (2,14,4,10,6,11,3,0,9,15,7,1,13,8,12,5)
PROJECT = (0,8,7,3,5,12,11,10,9,1,2,14,4,13,6,15)
LIMIT = 64 << 20


def detect(path):
    pack = path/"data.rbpack"
    if pack.is_file() and (path/"bakinplayer.exe").is_file():
        with pack.open("rb") as f:
            if f.read(6) == b"BKNPAK":
                return "RPG Developer Bakin", path.parent if path.name.lower()=="data" else path, pack


def transform(data, key, offset=0, sign=-1):
    result = bytearray(data)
    for i, value in enumerate(key):
        delta = sign*i*value
        lane = (i-offset)%16
        table = bytes((x+delta)%256 for x in range(256))
        result[lane::16] = data[lane::16].translate(table)
    return bytes(result)


def index(buf):
    if buf[:8] != b"BKNPAK\x00\x01":
        raise ValueError("Unsupported Bakin package version")
    start = 16 + struct.unpack_from("<Q",buf,8)[0]
    if not 16 < start <= len(buf)-4:
        raise ValueError("Invalid Bakin directory offset")
    count, = struct.unpack_from("<I",buf,start)
    if count > 1000000:
        raise ValueError("Invalid Bakin entry count")
    pos = start+4
    entries = []
    for _ in range(count):
        length = 0
        for shift in (0,7,14):
            b = buf[pos]; pos += 1
            length |= (b&127)<<shift
            if b < 128: break
        if not 0 < length <= 32768 or pos+length+16 > len(buf):
            raise ValueError("Invalid Bakin entry name")
        name = transform(buf[pos:pos+length],NAMES,pos).decode("utf-8")
        pos += length
        size,raw = struct.unpack_from("<QQ",buf,pos)
        entries.append((name,pos,size,raw))
        pos += 16
    if pos+sum(row[2] for row in entries) != len(buf):
        raise ValueError("Bakin directory and resource sizes disagree")
    return start,pos,entries


def inner_files(buf,start,rank):
    # v1 exports use either a title directly or a flags byte followed by the title.
    for title in (17,16):
        length = buf[title]
        n = title+1+length+4
        if n >= start or buf[n]!=16: continue
        field=n+17
        if field+8 > start: continue
        size,=struct.unpack_from("<Q",buf,field)
        if size != start-field or size > LIMIT: continue
        data = b"PK\x03\x04\x14\x00\x00\x00"+transform(buf[field+8:start],PROJECT,field+8)
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            rows=[]
            for entry in archive.infolist():
                path=PureWindowsPath(entry.filename)
                strength=rank(path.stem)
                if strength:
                    rows.append((entry.filename,"nameHint"))
                elif path.suffix.lower() in (".cg",".cgh",".cs") and entry.file_size<=2<<20:
                    key=NAMES if path.suffix.lower()==".cs" else PROJECT
                    source=transform(archive.read(entry),key).decode("utf-8",errors="replace")
                    if any(rank(word)==2 for word in re.findall(r"\w+",source)):
                        rows.append((entry.filename,"nameHint"))
            return len(archive.infolist()),rows
    raise ValueError("Unsupported Bakin project directory header")


def png_bytes(buf, start, size, raw):
    data=buf[start:start+size]
    if size!=raw:
        decoder=zlib.decompressobj()
        data=decoder.decompress(data,raw+1)
        if not decoder.eof or decoder.unused_data:
            raise ValueError("Invalid compressed Bakin resource")
    if len(data)!=raw: raise ValueError("Incorrect Bakin resource size")
    return transform(data,NAMES)


def overlay(png):
    from PIL import Image
    with Image.open(io.BytesIO(png)) as im:
        if im.format!="PNG" or im.width*im.height>16000000 or getattr(im,"n_frames",1)!=1:
            return None
        rgba=im.convert("RGBA")
        alpha=rgba.getchannel("A")
        box=alpha.getbbox()
        if box is None: return b""
        if box==(0,0,im.width,im.height) or alpha.getextrema()[0]!=0: return None
        rgba.putalpha(0)
        dst=io.BytesIO()
        rgba.save(dst,format="PNG")
        return dst.getvalue()


def process(path, change, rank, emit, allowed=lambda target: True):
    with path.open("rb") as f, mmap.mmap(f.fileno(),0,access=mmap.ACCESS_READ) as buf:
        start,pos,entries=index(buf)
        inner,rows=inner_files(buf,start,rank)
        replacements={}
        cursor=pos
        for name,field,size,raw in entries:
            asset=PureWindowsPath(name)
            if rank(asset.stem):
                state="nameHint"
                if (rank(asset.stem)==2 and asset.suffix.lower()==".png" and max(size,raw)<=LIMIT
                    and re.search(r"overlay|遮罩|かぶせ",asset.stem,re.I)):
                    result=overlay(png_bytes(buf,cursor,size,raw))
                    if result is not None:
                        state="rpgEdit" if result else "rpgPatched"
                        if change and result and allowed(name):
                            payload=transform(result,NAMES,sign=1)
                            packed=zlib.compress(payload)
                            replacements[field]=(packed if len(packed)<len(payload) else payload,len(payload))
                rows.append((name,state))
            cursor+=size
        emit("bakin", outer=len(entries),inner=inner,rows=rows)
        if not replacements: return
        original=hashlib.sha256(buf).hexdigest()
        with tempfile.TemporaryFile() as tmp:
            prefix=bytearray(buf[:pos])
            for field,(data,raw) in replacements.items():
                struct.pack_into("<QQ",prefix,field,len(data),raw)
            tmp.write(prefix)
            cursor=pos
            for _,field,size,_ in entries:
                if field in replacements: tmp.write(replacements[field][0])
                else:
                    for at in range(cursor,cursor+size,1<<20):
                        tmp.write(buf[at:min(at+(1<<20),cursor+size)])
                cursor+=size
            tmp.flush()
            with mmap.mmap(tmp.fileno(),0,access=mmap.ACCESS_READ) as result:
                _,cursor,rebuilt=index(result)
                for _,field,size,raw in rebuilt:
                    if field in replacements and overlay(png_bytes(result,cursor,size,raw))!=b"":
                        raise ValueError("Bakin overlay verification failed")
                    cursor+=size
                buf.close(); f.close()
                change.put(path,result,expected=original)

