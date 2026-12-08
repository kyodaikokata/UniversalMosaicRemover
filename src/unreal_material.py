"""Renderer-independent patch for cooked Unreal overlay material parameters."""
from pathlib import Path
import hashlib
import os
import mmap
import re
import struct
import subprocess
import tempfile

from ue_iohash import io_hash


def oodle(root, tool):
    explicit = os.environ.get("UMR_OODLE_DLL")
    if explicit and Path(explicit).is_file():
        return Path(explicit).resolve()
    for folder in (tool.parent, root/"Binaries/Win64"):
        for dll in sorted(folder.glob("oo2core_*_win64.dll"), reverse=True):
            return dll.resolve()
    # Only use a previously verified codec when borrowing from another installation.
    for pat in ("*/*/Binaries/Win64/oo2core_9_win64.dll","*/Binaries/Win64/oo2core_9_win64.dll"):
        for dll in root.parent.parent.glob(pat):
            if dll.stat().st_size < 4_000_000 and hashlib.sha256(dll.read_bytes()).hexdigest() == "6f5d41a7892ea6b2db420f2458dad2f84a63901c9a93ce9497337b16c195f457":
                return dll.resolve()
    return None


def extract(tool, toc, path, output, codec=None):
    args=[str(tool),"extract",str(toc),path,str(output)]
    if codec:
        args.append(str(codec))
    result=subprocess.run(args,capture_output=True)
    if result.returncode:
        raise ValueError("Cannot decode material: "+path)
    return output.read_bytes()


def name_batch(raw, offset):
    if offset<0 or offset+16>len(raw):
        return None
    count,chars=struct.unpack_from("<II",raw,offset)
    if not 0<count<=4096:
        return None
    names_at=offset+16+8*count
    pos=names_at+2*count
    if pos+chars>len(raw):
        return None
    names=[]
    for j in range(count):
        header=int.from_bytes(raw[names_at+2*j:names_at+2*j+2],"big")
        size=(header&32767)*(2 if header&32768 else 1)
        if pos+size>len(raw):
            return None
        try:
            names.append(raw[pos:pos+size].decode("utf-16-le" if header&32768 else "utf-8"))
        except UnicodeDecodeError:
            return None
        pos+=size
    if pos!=names_at+2*count+chars:
        return None
    return names


def material_values(raw):
    names=name_batch(raw,60)
    if not names:
        return None
    keys=("BlockResolution","MosaicThickness")
    if any(names.count(k)!=1 for k in keys):
        return None
    def info(key):
        return b"\0\x07"+struct.pack("<IIBi",names.index(key),0,2,-1)
    params=struct.pack("<I",2)+info(keys[0])+info(keys[1])
    where=raw.find(params)
    if where<0 or raw.count(params)!=1:
        return None
    layout=struct.pack("<IiiII",2,-1,-1,0,2)
    begin=where+len(params)
    window=raw[begin:begin+256]
    if window.count(layout)!=1:
        return None
    value=begin+window.index(layout)+len(layout)
    old=raw[value:value+8]
    resolution,thickness=struct.unpack("<ff",old)
    if not (1<=resolution<=65536 and 0<=thickness<=1):
        return None
    platforms=set(re.findall(rb"PCD3D_SM[56]\x00",raw))
    marker=old+bytes(5)+"Material".encode("utf-16-le")
    copies=[m.start() for m in re.finditer(re.escape(marker),raw)]
    if not platforms or len(copies)!=len(platforms) or any(i<=value+8 for i in copies):
        return None
    edited=bytearray(raw)
    for offset in [value,*copies]:
        struct.pack_into("<ff",edited,offset,65536.0,0.0)
    return bytes(edited)


def mesh_section(raw, material_pkgs, mesh_name, strong):
    if len(raw)<80:
        return None
    header=struct.unpack_from("<15I",raw)
    imports=name_batch(raw,header[12]) or []
    refs=[name for name in imports if name in material_pkgs]
    if not refs:
        return None
    ref_names=[material_pkgs[name] for name in refs]
    # Unresolved references still appear in the UI, but do not authorize an edit.
    unresolved=(ref_names,None,0)
    if len(refs)!=1 or len(imports)!=2 or not strong(mesh_name):
        return unresolved
    other=next((p for p in imports if p!=refs[0]),"")
    if "skeleton" not in other.casefold():
        return unresolved
    begin,end=header[7:9]
    if not 0<begin<=end<=header[1]<=len(raw) or (end-begin)%8:
        return unresolved
    package=imports.index(refs[0])
    links=[-1-i for i,(v,) in enumerate(struct.iter_unpack("<Q",raw[begin:end]))
           if (v>>62)==2 and ((v>>32)&0x3fffffff)==package]
    if len(links)!=1:
        return unresolved
    names=name_batch(raw,60) or []
    body=raw[header[1]:]
    slots=[i for i,name in enumerate(names) if strong(name) and
           body.count(struct.pack("<IiII",1,links[0],i,0))==1]
    if len(slots)!=1:
        return unresolved
    ranges=[]
    for marker in re.finditer(rb"\x02\x02\x00\x00\x00",body):
        pos=marker.end()
        if pos+4>len(body): continue
        count=struct.unpack_from("<I",body,pos)[0]
        start=pos+4
        stop=start+2*count
        if count<3 or count%3 or stop+16>len(body): continue
        stride,n,stride2,n2=struct.unpack_from("<4I",body,stop)
        if stride!=12 or stride2!=12 or not 3<=n==n2<=65536 or stop+16+12*n>len(body): continue
        # One section, material slot zero, first index zero, covering this index buffer.
        section=struct.pack("<IBBHII",1,5,1,0,0,count//3)
        section_pos=body.rfind(section,0,marker.start())
        if section_pos<0 or body.count(section)!=1 or marker.start()-section_pos>65536: continue
        indices=struct.unpack_from("<%dH"%count,body,start)
        if max(indices)>=n: continue
        ranges.append((header[1]+start,header[1]+stop))
    if len(ranges)!=1:
        return unresolved
    start,stop=ranges[0]
    return ref_names, raw[:start]+bytes(stop-start)+raw[stop:], (stop-start)//6


def skeletal_materials(raw, stem):
    if len(raw) < 60:
        return None
    h = struct.unpack_from("<15I", raw)
    size, imports, exports, end = h[1], *h[7:10]
    if not 60 <= imports <= exports <= end <= size <= len(raw) or (end-exports)%72 or (exports-imports)%8:
        return None
    names = name_batch(raw, 60) or []
    packages = name_batch(raw, h[12]) or []
    refs = {-i-1:packages[(v>>32)&0x3fffffff] for i,(v,) in enumerate(struct.iter_unpack("<Q",raw[imports:exports]))
            if v>>62 == 2 and ((v>>32)&0x3fffffff) < len(packages)}
    arrays = []
    for at in range(exports, end, 72):
        offset, length, key, number = struct.unpack_from("<QQII", raw, at)
        if key >= len(names) or number or names[key] != stem or size+offset+length > len(raw):
            continue
        if struct.unpack_from("<Q", raw, at+32)[0] != 4816949904923301985:
            continue
        body = raw[size+offset:size+offset+length]
        # Supported cooked FSkeletalMaterial layout: 44 bytes per slot.
        for match in re.finditer(rb"(?=[\x01-\x40]\x00\x00\x00)", body, re.DOTALL):
            pos = match.start()
            count = body[pos]
            if pos+4+44*count > len(body):
                continue
            slots = []
            for slot in range(count):
                start = pos+4+44*slot
                ref, name, instance, imported, initialized = struct.unpack_from("<iIIII", body, start)
                if ref not in refs or not 0 < name < len(names) or instance or imported or initialized != 1:
                    break
                slots.append(refs[ref])
            else:
                arrays.append(slots)
                if len(arrays)>1:
                    return None
    return arrays[0] if arrays else None


def component_overrides(raw, materials, strong, slot_count):
    """Resolve cooked Zen skeletal mesh component templates and their local material slots."""
    if len(raw) < 60:
        return None
    header = struct.unpack_from("<15I", raw)
    size, imports_at, exports_at, exports_end = header[1], *header[7:10]
    if not 60 <= imports_at <= exports_at <= exports_end <= size <= len(raw):
        return None
    if (exports_at-imports_at) % 8 or (exports_end-exports_at) % 72:
        return None
    packages = name_batch(raw, header[12]) or []
    names = name_batch(raw, 60) or []
    masks, clear = {}, []
    for index, (value,) in enumerate(struct.iter_unpack("<Q", raw[imports_at:exports_at])):
        package = (value >> 32) & 0x3fffffff
        if value >> 62 != 2 or package >= len(packages):
            continue
        path = packages[package]
        ref = -index-1
        if path in materials:
            masks[ref] = materials[path]
        if path.rsplit("/", 1)[-1].casefold() in {"m_transparent", "mi_transparent", "m_tomei", "m_invisible"}:
            clear.append(ref)
    if len(clear) != 1 or not masks:
        return None
    transparent = clear[0]
    replacement = struct.pack("<i", transparent)
    edited = bytearray(raw)
    references = set()
    components = []
    exclusive = True
    for at in range(exports_at, exports_end, 72):
        offset, length, key, number = struct.unpack_from("<QQII", raw, at)
        # Script object ID of /Script/Engine.SkeletalMeshComponent.
        if struct.unpack_from("<Q", raw, at+32)[0] != 7576140328427935419:
            continue
        if key >= len(names) or number or offset+length > len(raw)-size:
            continue
        name = names[key]
        if not name.endswith("_GEN_VARIABLE") or not strong(name):
            continue
        start = size+offset
        body = raw[start:start+length]
        # These two identical object references precede the local override array in
        # the supported cooked layout. Require an existing transparent slot or a
        # single-slot mask with the transparent material used elsewhere in the asset.
        matches = []
        for pos in range(8, len(body)-7):
            first, second, count = struct.unpack_from("<iiI", body, pos-8)
            if first >= 0 or first != second or -first > (exports_at-imports_at)//8:
                continue
            if not 1 <= count <= 64 or pos+4+4*count > len(body):
                continue
            slots = struct.unpack_from("<%di" % count, body, pos+4)
            if not all(slot == transparent or slot in masks for slot in slots):
                continue
            if count == 1 and raw.count(replacement, size) <= slots.count(transparent):
                continue
            matches.append((pos+4, slots, first))
        if len(matches) != 1:
            continue
        pos, slots, mesh_ref = matches[0]
        mesh_import = struct.unpack_from("<Q",raw,imports_at+8*(-1-mesh_ref))[0]
        package_index = (mesh_import>>32)&0x3fffffff
        exclusive = (exclusive and all(slot in masks for slot in slots)
                     and mesh_import>>62 == 2 and package_index < len(packages)
                     and slot_count(packages[package_index]) == len(slots))
        for slot_index, slot in enumerate(slots):
            if slot in masks:
                dest = start+pos+4*slot_index
                edited[dest:dest+4] = replacement
                references.add(masks[slot])
        components.append(name.removesuffix("_GEN_VARIABLE"))
    if components:
        return sorted(references), components, bytes(edited), exclusive


def inspect(tool, root, data, report, materials, strong):
    plans={}
    patched=set()
    meshes=[]
    containers={c["Name"]:c for c in report["Containers"]}
    candidates={m.split(".")[0]:m for m in materials}
    codec=oodle(root,tool)
    package_entries = {}
    for item in report["Files"]:
        base, sep, leaf = item["Path"].partition("/Content/")
        if sep and leaf.endswith(".uasset"):
            mount = base.rsplit("/",1)[-1]
            key = "/" + ("Game" if mount.casefold()==root.name.casefold() else mount) + "/" + leaf[:-7]
            package_entries.setdefault(key, []).append(item)
    slot_cache = {}
    def slot_count(package):
        if package in slot_cache:
            return slot_cache[package]
        count = None
        entries = package_entries.get(package, [])
        if len(entries)==1:
            item = entries[0]
            c = containers.get(item.get("Container"))
            if c and c["Format"]=="IoStore" and c["Version"]==8 and not c["Flags"]&6 and 0<item["Bytes"]<=4*1024*1024:
                with tempfile.TemporaryDirectory() as tmp:
                    try:
                        mesh = extract(tool,data/c["Name"],item["Path"],Path(tmp)/"mesh",codec)
                        slots = skeletal_materials(mesh,package.rsplit("/",1)[-1])
                        count = len(slots) if slots else None
                    except ValueError:
                        pass
        slot_cache[package] = count
        return count
    for entry in report["Files"]:
        path=entry["Path"]
        prefix,sep,leaf=path.partition("/Content/")
        if not sep or not leaf.endswith(".uasset"):
            continue
        mount="Game" if prefix.split("/")[-1].lower()==root.name.lower() else prefix.split("/")[-1]
        package="/"+mount+"/"+leaf[:-7]
        mat=candidates.get(package)
        stem=Path(leaf).stem
        is_mesh="/skeletalmeshes/" in ("/"+leaf.lower()) or stem.lower().startswith(("sk_","skm_"))
        is_blueprint=stem.casefold().startswith(("bp_", "bpc_")) or "/blueprints/" in ("/"+leaf.casefold())
        if not mat and not is_mesh and not is_blueprint:
            continue
        c=containers.get(entry.get("Container"))
        if not c or c["Format"]!="IoStore" or c["Version"]!=8 or c["Flags"]&6 or not 0<entry["Bytes"]<=4*1024*1024:
            continue
        toc=data/c["Name"]
        with toc.open("rb") as stream:
            header=stream.read(144)
        if len(header)!=144 or struct.unpack_from("<I",header,52)[0]!=1 or ("Oodle" in c["Compression"] and not codec):
            continue
        with tempfile.TemporaryDirectory() as tmp:
            try:
                raw=extract(tool,toc,path,Path(tmp)/"material",codec)
            except ValueError:
                continue
        if not mat and is_blueprint:
            overrides=component_overrides(raw,candidates,strong,slot_count)
            if overrides:
                refs,components,edited,exclusive=overrides
                target=package+"."+stem
                meshes.append(dict(target=target,referenceKind="component",recommended=exclusive,materials=components+refs,triangles=0,
                                   state="componentSlots" if edited!=raw else "patched"))
                if edited!=raw:
                    plans[target]=[(toc,entry,raw,edited)]
                continue
        if not mat and not is_mesh:
            continue
        if not mat:
            match=mesh_section(raw,candidates,stem,strong)
            if match:
                refs,edited,triangles=match
                slots=skeletal_materials(raw,stem)
                exclusive=bool(slots) and all(slot in candidates for slot in slots)
                target=package+"."+stem
                meshes.append(dict(target=target,referenceKind="mesh",recommended=exclusive,materials=refs,triangles=triangles,
                                   state="inspectOnly" if edited is None else "patched" if edited==raw else "overlaySection"))
                if edited is not None and edited!=raw:
                    plans[target]=[(toc,entry,raw,edited)]
            continue
        edited=material_values(raw)
        if edited==raw:
            patched.add(mat)
        elif edited is not None:
            plans.setdefault(mat,[]).append((toc,entry,raw,edited))
    return plans,sorted(patched-plans.keys()),meshes


def write(tool, materials, change, root):
    codec=oodle(root,tool)
    grouped={}
    for toc,entry,raw,bounds in materials:
        grouped.setdefault(toc,[]).append((entry,raw,bounds))
    for toc,items in grouped.items():
        index=bytearray(toc.read_bytes())
        original=hashlib.sha256(index).hexdigest()
        h,n,blocks,record,methods,width,blocksize,directory,partitions=struct.unpack_from("<9I",index,20)
        if index[16]!=8 or partitions!=1 or record!=12 or not 0<blocksize<=0xffffff or index[80]&6:
            raise ValueError("Unsupported IoStore patch layout: "+toc.name)
        seeds=struct.unpack_from("<I",index,84)[0]
        extra=struct.unpack_from("<I",index,96)[0]
        block_end=h+22*n+4*(seeds+extra)+blocks*record
        meta=block_end+methods*width+directory
        if meta+24*n!=len(index):
            raise ValueError("Unexpected IoStore metadata extent")
        base_file=toc.with_suffix(".ucas")
        initial_size=base_file.stat().st_size
        partition_size=struct.unpack_from("<Q",index,88)[0]
        payload=bytearray()
        checks=[]
        changed_blocks=set()
        block_start=block_end-blocks*record
        for entry,raw,edited in items:
            j=entry["Chunk"]
            base=h+12*n+10*j
            target=meta+24*j
            offset=int.from_bytes(index[base:base+5],"big")
            if offset%blocksize or int.from_bytes(index[base+5:base+10],"big")!=len(raw) or io_hash(raw)!=index[target:target+20]:
                raise ValueError("Original material layout or hash mismatch")

            index[target:target+20]=io_hash(edited)
            for number in sorted({i//blocksize for i,(a,b) in enumerate(zip(raw,edited)) if a!=b}):
                k=offset//blocksize+number
                at=block_start+k*12
                chunk=edited[number*blocksize:(number+1)*blocksize]
                if k>=blocks or k in changed_blocks or int.from_bytes(index[at+8:at+11],"little")!=len(chunk):
                    raise ValueError("Mesh block is shared or truncated")
                changed_blocks.add(k)
                payload.extend(bytes((-(initial_size+len(payload)))%65536))
                disk_offset=initial_size+len(payload)
                if disk_offset+len(chunk)>min(partition_size,1<<40):
                    raise ValueError("IoStore partition capacity exceeded")
                index[at:at+12]=disk_offset.to_bytes(5,"little")+len(chunk).to_bytes(3,"little")*2+b"\0"
                payload.extend(chunk)
            checks.append((entry["Path"],edited))
        payload.extend(bytes((-(initial_size+len(payload)))%65536))
        # Stage and verify the complete pair before the transactional writer takes backups.
        with tempfile.TemporaryDirectory(dir=toc.parent) as tmp:
            staged=Path(tmp)/toc.name
            staged.write_bytes(index)
            staged_data=staged.with_suffix(".ucas")
            source_hash=hashlib.sha256()
            with base_file.open("rb") as source, staged_data.open("wb") as output:
                while block:=source.read(4*1024*1024):
                    source_hash.update(block)
                    output.write(block)
                if output.tell()!=initial_size:
                    raise ValueError("Source container size changed")
                output.write(payload)
            for path,expected in checks:
                if extract(tool,staged,path,Path(tmp)/"verify",codec)!=expected:
                    raise ValueError("IoStore material readback failed")
            with staged_data.open("rb") as stream, mmap.mmap(stream.fileno(),0,access=mmap.ACCESS_READ) as mapped:
                change.put(base_file,mapped,expected=source_hash.hexdigest())
            change.put(toc,index,expected=original)
