"""Native event and dedicated shader edits for RPG Maker MV and MZ."""
import hashlib
import json
from pathlib import Path
import re


def detect(path, names):
    for version, core in (("MZ", "rmmz_core.js"), ("MV", "rpg_core.js")):
        if (path/"js"/core).is_file() and (path/"data/System.json").is_file():
            root = path.parent if path.name.lower() == "www" else path
            return "RPG Maker "+version, root, path
    for version, archive, suffix in (("VX Ace","game.rgss3a","rvdata2"),
                                     ("VX","game.rgss2a","rvdata"), ("XP","game.rgssad","rxdata")):
        if archive in names or ((path/"Game.ini").is_file() and (path/f"Data/System.{suffix}").is_file()):
            return "RPG Maker "+version, path, path
    if {"rpg_rt.ldb","rpg_rt.lmt"} <= names:
        return "RPG Maker 2000/2003", path, path
    return None


def event_lists(data, name):
    if name == "CommonEvents.json":
        for event in data:
            if event:
                yield event["list"]
    else:
        for event in data if name == "Troops.json" else data.get("events", []):
            if event:
                for page in event.get("pages", []):
                    yield page["list"]


def overlay_image(base, name, cache):
    if name in cache:
        return cache[name]
    from PIL import Image
    root = (base/"img/pictures").resolve()
    path = (root/(name+".png")).resolve()
    if not path.is_relative_to(root) or not path.is_file():
        return False
    with Image.open(path) as image:
        alpha = image.convert("RGBA").getchannel("A")
        box = alpha.getbbox()
        result = box is not None and box != (0, 0, image.width, image.height) and alpha.getextrema()[0] == 0
    cache[name] = result
    return result


def process(base, engine, change, name_rank, emit, allowed=lambda target: True):
    rows = []
    supported = engine in ("RPG Maker MV", "RPG Maker MZ")
    def report(path, detail, state):
        target = str(path.relative_to(base)) + "\n" + detail
        rows.append(dict(path=str(path.relative_to(base)), detail=detail, state=state, target=target))
        return allowed(target)
    if supported:
        settings = base/"js/plugins.js"
        active = set()
        if settings.is_file():
            match = re.search(r"\$plugins\s*=\s*(\[)", settings.read_text(encoding="utf-8-sig"))
            if match:
                plugins = json.JSONDecoder().raw_decode(match.string[match.start(1):])[0]
                active = {p["name"] for p in plugins if p.get("status") is True}
        script = base/"js/plugins/PictureSpine.js"
        if "PictureSpine" in active and script.is_file():
            raw = script.read_bytes()
            body = re.search(rb"class\s+MosaicFilter\s+extends\s+PIXI\.Filter\s*\{\s*constructor\b.{0,4500}?super\(\s*vertex\s*,\s*fragment\s*\)", raw, re.S)
            if body and b"gl_FragColor=texture2D(uSampler, coord)" in body[0]:
                before = b"return floor(coord / size) * size;"
                after = b"return coord; /* UMR */"
                if body[0].count(before) == 1:
                    chosen = report(script,"MosaicFilter","editable")
                    if change and chosen:
                        result = raw[:body.start()] + body[0].replace(before,after) + raw[body.end():]
                        change.put(script, result, expected=hashlib.sha256(raw).hexdigest())
                elif after in body[0]:
                    report(script,"MosaicFilter","patched")
        folder = base/"data"
        cache = {}
        filter_ids = set()
        paths = sorted(p for p in folder.glob("Map*.json") if re.fullmatch(r"Map\d+\.json",p.name))
        paths += [p for p in (folder/"CommonEvents.json", folder/"Troops.json") if p.is_file()]
        for path in paths:
            raw = path.read_bytes()
            data = json.loads(raw)
            dirty = False
            for commands in event_lists(data, path.name):
                previous = None
                for command in commands:
                    code = command.get("code")
                    args = command.get("parameters", [])
                    if code == 231 and len(args) >= 10 and isinstance(args[1], str) and name_rank(args[1]):
                        name = args[1]
                        stem = Path(name).name.lower()
                        labelled = re.search(r"overlay|mask|layer|かぶせ|マスク|遮罩", stem)
                        same_layer = previous and previous["indent"] == command["indent"]
                        under = previous["parameters"] if same_layer else []
                        aligned = (len(under)>=10 and 0 < under[0] < args[0] and under[2:8] == args[2:8]
                                   and under[8] == 255 and under[9] == 0 and args[3] == 0
                                   and isinstance(under[1],str) and under[1] and name_rank(under[1]) != 2)
                        pictures = (base/"img/pictures").resolve()
                        backing = (pictures/(under[1]+".png")).resolve() if aligned else None
                        editable = bool(name_rank(name) == 2 and labelled and backing and backing.is_relative_to(pictures)
                                        and backing.is_file() and overlay_image(base,name,cache))
                        chosen = report(path,name,"editable" if editable else "nameHint" if name_rank(name) == 1 else "unsupportedShader")
                        if change and editable and chosen:
                            args[1] = ""  # Preserves the picture slot, timing and later move commands.
                            dirty = True
                    elif code == 357 and len(args)>=4 and isinstance(args[3],dict):
                        plugin, action, _, config = args[:4]
                        if (plugin == "FilterControllerMZ" and plugin in active and action == "createFilter"
                            and config.get("filterType") == "pixelate" and config.get("filterTarget") == "SpecificPicture"):
                            identifier = config.get("filterId")
                            if isinstance(identifier,str) and name_rank(identifier) == 2:
                                filter_ids.add(identifier)
                            elif isinstance(identifier,str) and name_rank(identifier) == 1:
                                report(path,identifier,"nameHint")
                        if plugin == "OnspineCALL" and plugin in active and action in ("CallSpineFull","CallSpineVar"):
                            value = config.get("mosaicSettings")
                            if isinstance(value,str) and value.strip():
                                layers = json.loads(value)
                                if isinstance(layers,list) and layers:
                                    chosen = report(path,action+" / mosaicSettings","editable")
                                    if change and chosen:
                                        config["mosaicSettings"] = "[]"
                                        dirty = True
                    previous = command if code == 231 else None
            if dirty:
                payload = json.dumps(data,ensure_ascii=False,separators=(",",":")).encode("utf-8")
                if raw.startswith(b"\xef\xbb\xbf"):
                    payload = b"\xef\xbb\xbf" + payload
                if json.loads(payload) != data:
                    raise ValueError("RPG Maker event verification failed")
                change.put(path,payload,expected=hashlib.sha256(raw).hexdigest())
        controller = base/"js/plugins/FilterControllerMZ.js"
        if filter_ids and controller.is_file():
            raw = controller.read_bytes()
            line = b"filter.enabled = Filter_Controller.enabledAll && this.enabled"
            ids = json.dumps(sorted(filter_ids),ensure_ascii=True).encode()
            guard = (line + b' && !(this._filterType === "pixelate" && this._targetType === "SpecificPicture" && '
                     + ids + b'.includes(this._id)) /* UMR */;')
            compatible = (raw.count(line+b";") == 1 and b"this._id = id;" in raw and
                          b"Filter_Controller.prototype.updateFilter = function(filter)" in raw)
            state = "patched" if guard in raw else "editable" if compatible else "unsupportedShader"
            chosen = report(controller,", ".join(sorted(filter_ids)),state)
            if change and chosen and state == "editable":
                change.put(controller, raw.replace(line+b";",guard), expected=hashlib.sha256(raw).hexdigest())
    emit("rpg", rows=rows, supported=supported)
    print(json.dumps(rows,ensure_ascii=False),flush=True)

