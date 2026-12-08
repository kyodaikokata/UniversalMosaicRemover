"""Offline editing of legacy Windows Unreal PAKs and split cooked material packages."""
import ctypes
from functools import lru_cache
import hashlib
import zlib
import io
import os
import subprocess
import tempfile
from pathlib import Path
import re
import struct

from pak_index import count, exact, number, string

ENTRY = struct.Struct("<qqqI20sBI")
LIMIT = 256 * 1024 * 1024
EXTENSIONS = (".uasset", ".uexp", ".ubulk", ".uptnl", ".m.ubulk", ".o.ubulk")
MAGIC = bytes.fromhex("c1832a9e")


def codec_name(tail,version,method):
    if method==0:return "none"
    if version==3:return {1:"zlib",2:"gzip"}.get(method,"unknown")
    if not 1<=method<=5:return "unknown"
    start=61+32*(method-1)
    return tail[start:start+32].split(b"\0",1)[0].decode("ascii",errors="replace").lower()


@lru_cache(maxsize=32)
def oodle_decoder(pak_dir):
    from unreal_material import oodle
    root=pak_dir.parent.parent
    tool=Path(__file__).resolve().parents[1]/"backend/IoStore/UnrealEffectTool.exe"
    dll=oodle(root,tool)
    if not dll:return None
    # Only load a known local binary or the codec explicitly configured by the user.
    configured = os.environ.get("UMR_OODLE_DLL")
    explicitly_selected = configured and Path(configured).resolve() == dll.resolve()
    if not explicitly_selected and hashlib.sha256(dll.read_bytes()).hexdigest()!="6f5d41a7892ea6b2db420f2458dad2f84a63901c9a93ce9497337b16c195f457":
        return None
    try:
        decode=ctypes.CDLL(str(dll.resolve())).OodleLZ_Decompress
    except (OSError,AttributeError):
        return None
    ptr=ctypes.c_void_p
    n=ctypes.c_ssize_t
    decode.argtypes=[ptr,n,ptr,n,ctypes.c_int,ctypes.c_int,ctypes.c_int,ptr,n,ptr,ptr,ptr,n,ctypes.c_int]
    decode.restype=n
    return decode


def readable(path,row):
    if not row or row[5] or max(row[1:3])>LIMIT:return False
    return row[8] in ("none","zlib","gzip") or (row[8]=="oodle" and oodle_decoder(path.parent) is not None)


def modern_index(stream,tail,size):
    if len(tail)!=221 or tail[16] or tail[17:21]!=bytes.fromhex("e1126f5a"):
        return None
    version,offset,length=struct.unpack_from("<iqq",tail,21)
    if version not in (10,11) or not 0<length<=LIMIT or not 0<=offset<=size-221-length:
        return None
    stream.seek(offset)
    raw=exact(stream,length)
    if hashlib.sha1(raw).digest()!=tail[41:61]:
        raise ValueError("PAK index checksum mismatch")
    meta=io.BytesIO(raw)
    mount=string(meta).rstrip("/")
    total=count(meta,4_000_000)
    exact(meta,8)
    if number(meta,"i"):exact(meta,36)
    if not number(meta,"i"):return None
    directory_at,directory_size=struct.unpack("<qq",exact(meta,16))
    checksum=exact(meta,20)
    encoded=exact(meta,count(meta,LIMIT))
    if not 0<directory_size<=LIMIT or not 0<=directory_at<=size-221-directory_size:
        raise ValueError("Invalid PAK directory size")
    stream.seek(directory_at)
    raw=exact(stream,directory_size)
    if hashlib.sha1(raw).digest()!=checksum:raise ValueError("PAK directory checksum mismatch")
    directory=io.BytesIO(raw)
    entries={}
    for _ in range(count(directory,4_000_000)):
        parent=string(directory).strip("/")
        for _ in range(count(directory,total)):
            leaf=string(directory)
            at=number(directory,"i")
            key="/".join(part for part in (mount,parent,leaf) if part)
            if key in entries:raise ValueError("Duplicate PAK entry")
            entries[key]=None
            if not 0<=at<=len(encoded)-4:continue
            bits=struct.unpack_from("<I",encoded,at)[0]
            method=(bits>>23)&63
            flags=(bits>>22)&1
            blocks=(bits>>6)&65535
            at+=4
            block=(bits&63)<<11
            if bits&63==63:
                if at+4>len(encoded):raise ValueError("Truncated block size")
                block=struct.unpack_from("<I",encoded,at)[0]
                at+=4
            fmt="<"+("I" if bits&(1<<31) else "Q")+("I" if bits&(1<<30) else "Q")
            if method:fmt+="I" if bits&(1<<29) else "Q"
            if at+struct.calcsize(fmt)>len(encoded):raise ValueError("Invalid encoded entry")
            sizes=struct.unpack_from(fmt,encoded,at)
            start,n=sizes[:2]
            entries[key]=(start,sizes[2] if method else n,n,method,None,flags,n if blocks==1 else min(block,n),offset,codec_name(tail,version,method),version,blocks)
    if directory.tell()!=len(raw):raise ValueError("Invalid directory extent")
    return entries


def index(path):
    """Read conventional v3, v8B, v10 and v11 PAK indexes."""
    size = path.stat().st_size
    with path.open("rb") as stream:
        stream.seek(max(0,size-221))
        tail = stream.read()
        if len(tail)==221 and tail[17:21]==bytes.fromhex("e1126f5a") and struct.unpack_from("<i",tail,21)[0] in (10,11):
            return modern_index(stream,tail,size)
        for footer_size, version in ((44,3),(221,8)):
            if size < footer_size:
                continue
            pos = len(tail)-footer_size+(17 if version==8 else 0)
            if tail[pos:pos+8] != struct.pack("<II",0x5a6f12e1,version):
                continue
            if version==8 and tail[pos-1]:
                return None
            offset,length = struct.unpack_from("<qq",tail,pos+8)
            if offset < 0 or not 0 < length <= LIMIT or offset+length!=size-footer_size:
                return None
            stream.seek(offset)
            raw=exact(stream,length)
            if hashlib.sha1(raw).digest()!=tail[pos+24:pos+44]:
                raise ValueError("PAK index checksum mismatch")
            break
        else:
            return None
    table=io.BytesIO(raw)
    mount=string(table)
    entries={}
    for _ in range(count(table,4_000_000)):
        leaf=string(table)
        start,packed,unpacked,method=struct.unpack("<qqqI",exact(table,28))
        sha=exact(table,20)
        blocks=0
        if method:
            blocks=count(table,1_000_000)
            exact(table,16*blocks)
        flags,block=struct.unpack("<BI",exact(table,5))
        key=mount.rstrip("/")+"/"+leaf
        if key in entries or min(start,packed,unpacked)<0:
            raise ValueError("Invalid classic PAK entry")
        entries[key]=(start,packed,unpacked,method,sha,flags,block,offset,codec_name(tail,version,method),version,blocks)
    if table.tell()!=len(raw):
        return None
    return entries


def read_entry(path, row):
    if not readable(path,row):
        raise ValueError("Unsupported codec, encrypted entry or material exceeds limit")
    start,packed,unpacked,method,sha,flags,block,index_offset,codec,version,blocks=row
    header_size=ENTRY.size+(4+16*blocks if method else 0)
    if start+header_size+packed>index_offset:
        raise ValueError("Invalid material entry extent")
    with path.open("rb") as stream:
        stream.seek(start)
        _,p,n,m=struct.unpack("<qqqI",exact(stream,28))
        checksum=exact(stream,20)
        if (p,n,m)!=(packed,unpacked,method) or sha is not None and checksum!=sha:
            raise ValueError("Material entry header mismatch")
        spans=[]
        if method:
            if not block or not blocks or blocks!=(unpacked+block-1)//block or number(stream,"I")!=blocks:
                raise ValueError("Invalid compressed block count")
            cursor=start+header_size
            for first,last in struct.iter_unpack("<qq",exact(stream,16*blocks)):
                if version>=5:first+=start;last+=start
                if first!=cursor or not first<last<=start+header_size+packed:
                    raise ValueError("Invalid compressed block range")
                spans.append(last-first)
                cursor=last
            if cursor!=start+header_size+packed:raise ValueError("Invalid compressed payload extent")
        actual_flags,actual_block=struct.unpack("<BI",exact(stream,5))
        if actual_flags!=flags or (actual_block!=block and not (blocks==1 and min(actual_block,unpacked)==block)):
            raise ValueError("Material entry block size mismatch")
        payload=exact(stream,packed)
    if hashlib.sha1(payload).digest()!=checksum:raise ValueError("Material entry checksum mismatch")
    if not method:
        if packed!=unpacked:raise ValueError("Uncompressed size mismatch")
        return payload
    result=bytearray()
    cursor=0
    for length in spans:
        chunk=payload[cursor:cursor+length]
        cursor+=length
        expected=min(block,unpacked-len(result))
        if codec=="oodle":
            dest=ctypes.create_string_buffer(expected)
            if oodle_decoder(path.parent)(chunk,length,dest,expected,1,0,0,None,0,None,None,None,0,3)!=expected:
                raise ValueError("Oodle block could not be decoded")
            result.extend(dest.raw)
        else:
            decoder=zlib.decompressobj(31 if codec=="gzip" else 15)
            try:
                raw=decoder.decompress(chunk,expected+1)
            except zlib.error as exc:
                raise ValueError("Invalid compressed block") from exc
            if len(raw)!=expected or not decoder.eof or decoder.unused_data:raise ValueError("Compressed block size mismatch")
            result.extend(raw)
    return bytes(result)


def group(path, entries, base):
    return {ext:read_entry(path,entries[base+ext]) for ext in EXTENSIONS if base+ext in entries}


def validate(files, asset):
    header=files.get(".uasset",b"")
    export=files.get(".uexp",b"")
    if not header.startswith(MAGIC) or len(header)<48 or len(export)<4 or not export.endswith(MAGIC):
        raise ValueError("Expected a split cooked Unreal material (.uasset and .uexp)")
    stem=asset.rsplit("/",1)[-1]
    def named(name):
        for encoding in ("utf-8","utf-16-le"):
            value=(name+"\0").encode(encoding)
            n=len(value) if encoding=="utf-8" else -len(value)//2
            if struct.pack("<i",n)+value in header:
                return True
        return False
    if not named(asset) or not named(stem) or not (named("Material") or named("MaterialInstanceConstant")):
        raise ValueError("Cooked material path, object name or class does not match selection")


def uasset_gui():
    configured=os.environ.get("UMR_UASSETGUI")
    path=Path(configured) if configured else Path(__file__).resolve().parents[1]/"backend/UAssetGUI/UAssetGUI.exe"
    return path if path.is_absolute() and path.is_file() else None


def convert(tool,command,source,output,version=None):
    args=[str(tool),command,str(source),str(output)]
    if version:
        args.append(".".join(version.split(".")[:2]))
    if os.environ.get("UMR_USMAP"):
        args.append(os.environ["UMR_USMAP"])
    subprocess.run(args,check=True,timeout=120,cwd=output.parent)
    if not output.is_file() or not output.stat().st_size:
        raise ValueError("UAssetGUI conversion did not produce "+output.name)


def export_json(folder,asset,version):
    tool=uasset_gui()
    if not tool or not version:return
    name=asset.rsplit("/",1)[-1]
    header=folder/(name+".uasset")
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        staging=Path(tmp)
        document=staging/(name+".json")
        convert(tool,"tojson",header,document,version)
        verify=staging/(name+".uasset")
        convert(tool,"fromjson",document,verify)
        for ext in EXTENSIONS:
            initial=header.with_suffix(ext)
            rebuilt=verify.with_suffix(ext)
            if initial.exists()!=rebuilt.exists() or (initial.exists() and initial.read_bytes()!=rebuilt.read_bytes()):
                raise ValueError("UAssetGUI binary round-trip mismatch")
        document.rename(folder/document.name)


def replacement(source, root, asset):
    if source.suffix.casefold()==".json":
        tool=uasset_gui()
        if not tool:raise ValueError("UAssetGUI.exe is needed for JSON import")
        with tempfile.TemporaryDirectory() as temp:
            header=Path(temp)/(asset.rsplit("/",1)[-1]+".uasset")
            convert(tool,"fromjson",source,header)
            for ext in EXTENSIONS[2:]:
                if source.with_suffix(ext).exists() and not header.with_suffix(ext).is_file():
                    raise ValueError("JSON conversion omitted a bulk data sidecar: "+ext)
            return replacement(header,root,asset)
    if source.suffix.casefold()==".pak":
        entries=index(source)
        if entries is None:
            raise ValueError("Source PAK requires a readable v3, v8B, v10 or v11 index")
        filename="/Content/"+asset.removeprefix("/Game/")+".uasset"
        matches=[p[:-7] for p in entries if p.endswith(filename)]
        if len(matches)!=1:
            raise ValueError("Source PAK must contain one matching cooked material")
        files=group(source,entries,matches[0])
    elif source.suffix.casefold()==".uasset":
        files={}
        for ext in EXTENSIONS:
            part=source.with_suffix(ext)
            if part.is_file():
                if part.stat().st_size>LIMIT:
                    raise ValueError("Cooked material exceeds supported size")
                files[ext]=part.read_bytes()
    else:
        raise ValueError("Select a cooked .uasset or .pak")
    validate(files,asset)
    base=root.name+"/Content/"+asset.removeprefix("/Game/")
    return {base+ext:data for ext,data in files.items()}


def scalar_edits(files,asset):
    """Recognize UE4 tagged scalar overrides, not shader bytecode literals."""
    validate(files,asset)
    h=files[".uasset"]
    if struct.unpack_from("<i",h,4)[0]!=-7:
        return None
    # Legacy -7 summary: custom version GUIDs then folder, package flags and name table.
    custom=struct.unpack_from("<i",h,20)[0]
    if not 0<=custom<=1024 or 28+20*custom>=len(h):return None
    summary=io.BytesIO(h);summary.seek(28+20*custom)
    string(summary)
    flags,n,off=struct.unpack("<Iii",exact(summary,12))
    if flags & 0x2000 or not 0<n<=100000 or not summary.tell()<=off<len(h):return None
    summary.seek(off)
    names=[]
    for _ in range(n):
        names.append(string(summary));exact(summary,4)
    required=("ScalarParameterValues","ParameterName","NameProperty","ParameterValue","FloatProperty")
    if not all(k in names for k in required):return None
    blob=files[".uexp"]
    def fname(name): return struct.pack("<ii",names.index(name),0)
    def tag(prop,kind,size):return fname(prop)+fname(kind)+struct.pack("<iiB",size,0,0)
    if "ArrayProperty" not in names or "StructProperty" not in names:return None
    marker=fname("ScalarParameterValues")+fname("ArrayProperty")
    if blob.count(marker)!=1:return None
    pos=blob.index(marker)+len(marker)
    if pos+17>len(blob):return None
    size,idx=struct.unpack_from("<ii",blob,pos)
    if idx or blob[pos+8:pos+17]!=fname("StructProperty")+b"\0" or size<4:return None
    start=pos+17;end=start+size
    if end>len(blob):return None
    edits=[]
    inner=tag("ParameterValue","FloatProperty",4)
    for name in ("MosaicOpacity","MosaicStrength","MosaicIntensity","CensorOpacity","CensorStrength"):
        if name not in names:continue
        binding=tag("ParameterName","NameProperty",8)+fname(name)+inner
        for m in re.finditer(re.escape(binding),blob[start:end]):
            at=start+m.end()
            if at+4<=end and 0<struct.unpack_from("<f",blob,at)[0]<=1:
                edits.append(at)
    if not edits:return None
    edited=bytearray(blob)
    for at in edits:struct.pack_into("<f",edited,at,0.0)
    return dict(files, **{".uexp":bytes(edited)})


def install(files,root,data,asset,change):
    import json
    import tempfile
    from patch_pak import pak_bytes
    suffix=hashlib.sha256(asset.encode()).hexdigest()[:16]
    dest=data/("UMR_Cooked_"+suffix+"_P.pak")
    payload=pak_bytes(files)
    with tempfile.TemporaryDirectory() as tmp:
        staged=Path(tmp)/"patch.pak"
        staged.write_bytes(payload)
        entries=index(staged)
        if not entries or set(entries)!={"../../../"+k for k in files}:
            raise ValueError("Generated PAK directory mismatch")
        for key,raw in files.items():
            if read_entry(staged,entries["../../../"+key])!=raw:
                raise ValueError("Generated material PAK readback failed")
    expected=None
    if dest.exists():
        expected=hashlib.sha256(dest.read_bytes()).hexdigest()
        if expected==hashlib.sha256(payload).hexdigest():return dest
        relative=str(dest.relative_to(root))
        owned=False
        for manifest in (root/".effecttool").glob("*/manifest.json"):
            if (manifest.parent/"restored").exists():continue
            for record in json.loads(manifest.read_text(encoding="utf8")):
                if record["path"]==relative and record["after"]==expected:
                    owned=True
        if not owned:raise ValueError("Existing patch was modified externally: "+str(dest))
    change.put(dest,payload,expected=expected)
    return dest
