"""model_file_check.py - a quick look into a model file before an engine opens it. Reusable module, standard library only. (2026-12-25)

    from model_file_check import check
    r = check(path)      # {"verdict": "ok" | "careful" | "stop", "why": [plain sentences]}

What it finds
  * pickle files (.bin .pt .pth .ckpt .pkl): such a file can run programs while it is being opened. The file is only read here, never opened as a pickle
  * programs hidden in the chat template of a GGUF or tokenizer file (the "poisoned template" trick), and orders or web addresses in it
  * GGUF and safetensors files whose tables point outside the file, or with a program or a lot of unknown data after the end
  * model folders that want to run their own Python files (auto_map, trust_remote_code)
It reads only the header and the ends of a file, so a file of 100 GB takes a moment. "ok" means that none of these tricks was found, not that the model behaves well."""
import json, os, pickletools, re, struct, sys, zipfile

PICKLE = (".bin", ".pt", ".pth", ".ckpt", ".pkl", ".pickle")
SAFE_IMPORT = re.compile(r"^(?:torch(?:\.\w+)* (?:_rebuild\w*|\w+Storage|Size|device|dtype|float\d*|bfloat16|half|int\d+|uint8|bool|Tensor|Parameter)|collections OrderedDict|numpy(?:\.\w+)* (?:_reconstruct|ndarray|dtype|scalar)|_codecs encode)$")
# Parts that whole saved models (YOLO and the like) really use. They do nothing by themselves, but such a file is more program than numbers.
USUAL_IMPORT = re.compile(r"^(?:torch\.nn\.(?:modules|parameter|parallel|init)(?:\.\w+)* \w+|torch\.(?:optim|ao\.nn|quantization|fx)(?:\.\w+)* \w+|torch(?:\._utils|\._tensor|\.storage|\.serialization)? _\w+|numpy(?:\.\w+)* \w*(?:dtype|DType|_frombuffer|_pickle_ctor|RandomState|Generator)\w*"
                          r"|(?:__builtin__|builtins) (?:getattr|set|frozenset|dict|list|tuple|int|float|bool|str|bytes|bytearray|complex|slice|range|object|type)|copyreg? (?:_reconstructor|__newobj__)|copy_reg (?:_reconstructor|__newobj__)|functools partial"
                          r"|(?:collections|datetime|decimal|fractions|uuid|enum|argparse|pathlib|pathlib\._local|types|typing|threading|math) (?:defaultdict|Counter|deque|datetime|date|timedelta|timezone|Decimal|Fraction|UUID|Namespace|\w*Path|SimpleNamespace|Any|Union|Optional|sqrt|floor|ceil))$")
CODE = re.compile(r"__(?:class|globals|builtins|subclasses|mro|base|bases|init|import|getattribute|dict|code)__|\b(?:os|subprocess|sys|socket|shutil)\s*\.\s*\w+|\bpopen\b|\beval\s*\(|\bexec\s*\(|\|\s*attr\s*\(|\blipsum\b|\bcycler\b\s*\.|\bjoiner\b\s*\.|\bimport_module\b")
LINK = re.compile(r"(?i)https?://([a-z0-9.-]+)")
KNOWN_LINKS = ("huggingface.co", "json-schema.org", "example.com", "example.org", "w3.org", "github.com")
MAGIC = ((b"MZ", "a Windows program"), (b"\x7fELF", "a Linux program"), (b"PK\x03\x04", "a ZIP file"), (b"\xcf\xfa\xed\xfe", "a Mac program"), (b"\xca\xfe\xba\xbe", "a Mac program"), (b"#!", "a script"))
SIZES = {0: 1, 1: 1, 2: 2, 3: 2, 4: 4, 5: 4, 6: 4, 7: 1, 10: 8, 11: 8, 12: 8}
KINDS = {0: "<B", 1: "<b", 2: "<H", 3: "<h", 4: "<I", 5: "<i", 6: "<f", 7: "<?", 10: "<Q", 11: "<q", 12: "<d"}


STANDARD = set(getattr(sys, "stdlib_module_names", ())) | {"os", "nt", "posix", "sys", "subprocess", "socket", "shutil", "builtins", "importlib", "runpy", "ctypes", "pty", "code"} | {"__builtin__", "copy_reg", "commands", "torch", "numpy", "pip", "setuptools", "pkg_resources", "requests", "urllib3", "IPython"}


class Broken(Exception):
    pass


def template(text, name="the chat template"):
    """(stop sentences, careful sentences) for a chat template. An engine runs a template like a small program."""
    stop, careful = [], []
    parts, pos = [], 0
    while True:
        m = re.compile(r"\{\{|\{%").search(text, pos)
        end = text.find("}}" if m and m.group(0) == "{{" else "%}", m.end()) if m else -1
        if not m:
            break
        parts.append(text[m.start():end if end >= 0 else len(text)])
        if end < 0:
            break
        pos = end + 2
    code = " ".join(parts)
    bare = re.sub(r"'(?:[^'\\]|\\.)*'|\"(?:[^\"\\]|\\.)*\"", "''", code)      # words inside quotes are only text for the model
    m = CODE.search(bare) or re.search(r"__(?:class|globals|builtins|subclasses|mro|import)__", code)
    if m:
        stop.append("%s tries to reach programs on this computer (%s). A normal template never does that." % (name[0].upper() + name[1:], m.group(0)[:60]))
    sites = sorted({h.lower() for h in LINK.findall(text) if not h.lower().endswith(KNOWN_LINKS)})
    if sites:
        careful.append("%s holds a web address: %s. The model could pass it on to you." % (name[0].upper() + name[1:], ", ".join(sites[:3])))
    hidden = [c for c in text if c in "\u200b\u200c\u200d\u2060\u2062\u2063\u202d\u202e" or 0xE0020 <= ord(c) <= 0xE007E]
    if len(hidden) >= 4:
        careful.append("%s holds invisible characters." % (name[0].upper() + name[1:]))
    try:
        import stranger_shield as SS
        import tool_guard as TG
        R = TG.Rules(SS.HERE / "injection_rules.json")
        bad = [f for f in TG.scan_result(R, text, "outside") if f["level"] == "high" and f["cat"] not in ("override",) and f["rule"] not in ("role_tags", "system_label", "secrecy", "steal_prompt", "ai_must", "to_the_ai", "must_run", "must_first", "fake_turn")]
        if bad:
            careful.append("%s holds a sentence that looks like a planted order: %s" % (name[0].upper() + name[1:], bad[0]["text"][:160]))
    except Exception:
        pass      # the shield's files are not here: the checks above still count
    return stop, careful


def gguf(path):
    size, stop, careful = os.path.getsize(path), [], []
    with open(path, "rb") as f:
        def take(n):
            if n < 0 or f.tell() + n > size:
                raise Broken("a length in the file points past its end")
            return f.read(n)

        def num(fmt):
            return struct.unpack(fmt, take(struct.calcsize(fmt)))[0]

        def text(limit=200_000_000):
            n = num("<Q")
            if n > limit:
                raise Broken("a text in the file claims to be %d bytes long" % n)
            return take(n).decode("utf-8", "replace")

        def value(kind, depth=0):
            if kind == 8:
                return text()
            if kind == 9:
                inner, n = num("<I"), num("<Q")
                if depth > 3 or n > size:
                    raise Broken("a list in the file claims %d entries" % n)
                if inner in SIZES:
                    if n * SIZES[inner] > size - f.tell():
                        raise Broken("a list in the file is longer than the file")
                    f.seek(n * SIZES[inner], 1)
                    return None
                for _ in range(n):
                    value(inner, depth + 1)
                return None
            if kind not in KINDS:
                raise Broken("an unknown kind of value (%d)" % kind)
            return num(KINDS[kind])
        if take(4) != b"GGUF":
            raise Broken("it does not start like a GGUF file")
        version = num("<I")
        if version not in (2, 3):
            raise Broken("unknown GGUF version %d" % version)
        tensors, pairs = num("<Q"), num("<Q")
        if tensors > 1_000_000 or pairs > 1_000_000:
            raise Broken("the file claims %d tensors and %d entries" % (tensors, pairs))
        align = 32
        for _ in range(pairs):
            key, v = text(65536), value(num("<I"))
            if key == "general.alignment" and isinstance(v, int):
                if v <= 0 or v % 8 or v > 1 << 20:
                    raise Broken("a strange alignment (%d)" % v)
                align = v
            if key.startswith("tokenizer.chat_template") and isinstance(v, str):
                a, b = template(v)
                stop += a
                careful += b
        last = 0
        for _ in range(tensors):
            text(65536)
            dims = num("<I")
            if dims > 8:
                raise Broken("a tensor with %d dimensions" % dims)
            for _ in range(dims):
                num("<Q")
            num("<I")
            last = max(last, num("<Q"))
        start = (f.tell() + align - 1) // align * align
        if tensors and start + last > size:
            raise Broken("a tensor starts behind the end of the file (the download may be incomplete)")
    return stop, careful


def safetensors(path):
    size = os.path.getsize(path)
    with open(path, "rb") as f:
        n = struct.unpack("<Q", f.read(8).ljust(8, b"\0"))[0]
        if n > 100_000_000 or n + 8 > size:
            raise Broken("its table claims to be %d bytes long" % n)
        try:
            table = json.loads(f.read(n))
        except ValueError:
            raise Broken("its table cannot be read")
        end = 0
        for k, v in table.items():
            if k == "__metadata__":
                continue
            a, b = (v.get("data_offsets") if isinstance(v, dict) else None) or (0, -1)
            if not (0 <= a <= b <= size - 8 - n):
                raise Broken("a tensor points outside the file (the download may be incomplete)")
            end = max(end, b)
        extra = size - 8 - n - end
        if extra > 0:
            f.seek(8 + n + end)
            head = f.read(8)
            kind = next((w for m, w in MAGIC if head.startswith(m)), "")
            return (["There is %s behind the end of the model." % kind], []) if kind else ([], ["There are %d unknown bytes behind the end of the model." % extra])
    return [], []


def pickle_imports(data):
    """Every program part that a pickle would load, read without running anything."""
    out, texts = set(), []
    for op, arg, _ in pickletools.genops(data):
        if op.name in ("GLOBAL", "INST"):
            out.add(str(arg))
        elif op.name == "STACK_GLOBAL":
            out.add(" ".join(texts[-2:]) if len(texts) >= 2 else "unknown")
        elif isinstance(arg, str):
            texts.append(arg)
    return out


def pickle(path):
    def judge(data):
        try:
            odd = sorted(x for x in pickle_imports(data) if not SAFE_IMPORT.match(x))
        except Exception as e:
            return ["It holds a pickle that cannot be read to the end (%s)." % str(e)[:80]], []
        bad = [x for x in odd if not USUAL_IMPORT.match(x) and (x.split(" ")[0].split(".")[0] in STANDARD or x == "unknown")]
        if odd and not bad:
            own = sorted({x.split(" ")[0].split(".")[0] for x in odd if not USUAL_IMPORT.match(x)})
            return [], ["This model file runs parts of programs while it is being opened%s. Nothing known to be dangerous is among them, but only open it if you know who made it." % (" (from: %s)" % ", ".join(own[:4]) if own else "")]
        if bad:
            return ["It would load %s while it is being opened. A model does not need that." % ", ".join(b.replace(" ", ".") for b in bad[:4])], []
        return [], ["This is an old kind of model file (pickle) that can run programs when it is opened. Nothing dangerous was found in it. A .safetensors or .gguf version of the model is safer."]
    if zipfile.is_zipfile(path):
        stop, careful = [], []
        with zipfile.ZipFile(path) as z:
            inner = [i for i in z.infolist() if i.filename.lower().endswith((".pkl", ".pickle"))]
            if not inner:
                return [], ["It is a ZIP file without the parts of a normal model file."]
            for i in inner[:50]:
                if i.file_size > 300_000_000:
                    return ["A part of it is far too big (%s)." % i.filename[:80]], []
                a, b = judge(z.read(i))
                stop += a
                careful += b
        return stop, careful[:1]
    with open(path, "rb") as f:
        head = f.read(2)
        if head[:1] != b"\x80":
            return [], ["It has the name of an old model file, but it is not one."]
        if os.path.getsize(path) > 300_000_000:
            return ["An old kind of model file (pickle) that is too big to be checked here."], []
        f.seek(0)
        return judge(f.read())


def folder(path):
    stop, careful = [], []
    for root, dirs, files in os.walk(path):
        dirs[:] = [d for d in dirs if not d.startswith(".")][:200]
        for n in files:
            p, low = os.path.join(root, n), n.lower()
            if low.endswith((".gguf", ".safetensors") + PICKLE):
                r = check(p)
                (stop if r["verdict"] == "stop" else careful).extend(n + ": " + w for w in r["why"] if r["verdict"] != "ok")
            elif low in ("config.json", "tokenizer_config.json", "processor_config.json") and os.path.getsize(p) < 50_000_000:
                try:
                    d = json.load(open(p, encoding="utf-8", errors="replace"))
                except ValueError:
                    careful.append(n + " cannot be read.")
                    continue
                if isinstance(d, dict) and d.get("auto_map"):
                    careful.append(n + " wants to run the model maker's own Python files. Only allow that (trust remote code) if you know the maker.")
                t = d.get("chat_template") if isinstance(d, dict) else None
                for x in [t] if isinstance(t, str) else [y.get("template", "") for y in t if isinstance(y, dict)] if isinstance(t, list) else []:
                    a, b = template(x, "the chat template in " + n)
                    stop += a
                    careful += b
            elif low.endswith(".jinja") and os.path.getsize(p) < 5_000_000:
                a, b = template(open(p, encoding="utf-8", errors="replace").read(), "the chat template " + n)
                stop += a
                careful += b
            elif low.endswith((".exe", ".dll", ".bat", ".cmd", ".ps1", ".vbs", ".scr", ".msi")):
                careful.append("The model folder holds a program: %s. A model does not need one." % n)
    return stop, careful


def check(path):
    """Never raises. 'stop' = do not open it, 'careful' = tell the person first, 'ok' = none of the known tricks was found."""
    try:
        low = str(path).lower()
        if os.path.isdir(path):
            stop, careful = folder(path)
        else:
            with open(path, "rb") as f:
                head = f.read(8)
            kind = next((w for m, w in MAGIC if head.startswith(m)), "")
            if head.startswith(b"GGUF") or low.endswith(".gguf"):
                stop, careful = gguf(path)
            elif low.endswith(".safetensors"):
                stop, careful = safetensors(path)
            elif low.endswith(PICKLE):
                stop, careful = pickle(path)
            elif kind:
                stop, careful = ["This is %s, not a model file." % kind], []
            else:
                stop, careful = [], ["This is not a kind of model file that can be checked."]
    except Broken as e:
        stop, careful = ["The file is damaged or was tampered with: %s." % e], []
    except Exception as e:
        stop, careful = [], ["The file could not be checked (%s: %s)." % (type(e).__name__, str(e)[:120])]
    return {"verdict": "stop" if stop else "careful" if careful else "ok", "why": list(dict.fromkeys(stop + careful))[:12]}


if __name__ == "__main__":
    import sys
    for a in sys.argv[1:]:
        r = check(a)
        print("%-8s %s" % (r["verdict"], a))
        for w in r["why"]:
            print("         " + w)
