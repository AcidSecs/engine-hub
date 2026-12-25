"""The security log: what Stranger Shield took out or held back, and which requests were refused. Reusable module (no Qt).

add(kind, d) writes one line into security_log.jsonl in the Hub's data folder; read() gives the newest ones first. Only this computer has the file.
Secrets (keys, passwords) are blacked out before anything is written. When the file is bigger than 2 MB, it becomes security_log.old.jsonl."""
import datetime, json, os, threading
import plat

FILE = os.path.join(plat.data_dir(), "security_log.jsonl")
MAX = 2_000_000
_LOCK = threading.Lock()
KINDS = {"removed": "Taken out", "held": "Held back", "allowed": "You allowed it", "tool_text": "Order in a tool's description", "tool_changed": "A tool changed its description",
         "picture": "Picture, not checked", "refused": "Request refused", "model_file": "Model file", "download": "Download refused"}


def _plain(v, n=600):
    s = v if isinstance(v, str) else json.dumps(v, ensure_ascii=False, default=str)
    try:
        import tool_guard
        s = tool_guard.redact(s)
    except Exception:
        s = "[text left out: the part that blacks out secrets is missing]"
    return " ".join(s.split())[:n]


def add(kind, d=None):
    """Never raises: a full disk must not stop the shield."""
    d = d or {}
    line = {"time": datetime.datetime.now().isoformat(timespec="seconds"), "kind": str(kind)[:40], "what": _plain(d.get("what", "")), "why": _plain(d.get("why", ""))}
    if d.get("tool"):
        line["tool"] = _plain(d["tool"], 80)
    try:
        with _LOCK:
            os.makedirs(os.path.dirname(FILE), exist_ok=True)
            if os.path.isfile(FILE) and os.path.getsize(FILE) > MAX:
                os.replace(FILE, FILE.replace(".jsonl", ".old.jsonl"))
            new = not os.path.isfile(FILE)
            with open(FILE, "a", encoding="utf-8") as f:
                f.write(json.dumps(line, ensure_ascii=False) + "\n")
            if new:
                plat.make_private(FILE)
    except OSError:
        pass


def refused(handler, where, why):
    """A visit that a door of the Hub turned away."""
    h = handler.headers
    add("refused", {"what": "%s: %s %s" % (where, handler.command, handler.path[:80].split("?")[0]), "why": "%s Origin: %s, Host: %s" % (why, h.get("Origin") or "none", h.get("Host") or "none")})


def read(limit=500):
    out = []
    for p in (FILE.replace(".jsonl", ".old.jsonl"), FILE):
        try:
            with open(p, encoding="utf-8") as f:
                for l in f:
                    try:
                        x = json.loads(l)
                        if isinstance(x, dict):
                            out.append(x)
                    except ValueError:
                        pass
        except OSError:
            pass
    return out[::-1][:limit]


def connect():
    """Gives the shield this log, when the shield knows how to use one."""
    try:
        import shield_messages
        if hasattr(shield_messages, "LOG"):
            shield_messages.LOG = add
    except Exception:
        pass
