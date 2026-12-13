"""Executor: applies the chosen configuration and keeps the record of what happened.
Today it writes the active-engine file that a launcher reads and keeps a history of choices plus any speed
you measure. It does not start or stop engines yet (nothing running, such as Strata, is ever touched).
Reusable: call apply(), record_measurement(), last_measured(), accuracy().
Command line:  python executor.py record <engine id> <tokens per second>"""
import os, sys, json, datetime

DATA = os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")), "EngineHub")
ACTIVE_FILE = os.path.join(DATA, "active_engine.json")
HISTORY = os.path.join(DATA, "history.jsonl")
MEASURED = os.path.join(DATA, "measurements.jsonl")


def init(data_dir=None):
    global DATA, ACTIVE_FILE, HISTORY, MEASURED
    if data_dir:
        DATA = data_dir
        ACTIVE_FILE = os.path.join(DATA, "active_engine.json")
        HISTORY = os.path.join(DATA, "history.jsonl")
        MEASURED = os.path.join(DATA, "measurements.jsonl")
    os.makedirs(DATA, exist_ok=True)


def _now():
    return datetime.datetime.now().isoformat(timespec="seconds")


def _append(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(obj) + "\n")


def _read_lines(path):
    out = []
    try:
        with open(path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    try:
                        out.append(json.loads(line))
                    except ValueError:
                        pass
    except OSError:
        pass
    return out


def apply(eid, name, auto, settings, hw=None, score=None, why=""):
    """Record the active engine with its resolved settings and the reason it was chosen."""
    d = {"active": eid, "auto": bool(auto), "name": name, "time": _now(), "settings": settings or {},
         "predicted_score": score, "why": why}
    if hw:
        d["hardware"] = {"gpus": [f"{g['name']} {g['total_gb']} GB" for g in hw.get("gpus", [])],
                         "vram_total_gb": hw.get("vram_total"), "cpu": hw.get("cpu"),
                         "ram_gb": hw.get("ram_gb"), "ram_speed_mts": hw.get("ram_speed"), "os": hw.get("os")}
    os.makedirs(DATA, exist_ok=True)
    with open(ACTIVE_FILE, "w", encoding="utf-8") as f:
        json.dump(d, f, indent=2)
    _append(HISTORY, {"time": d["time"], "engine": eid, "auto": bool(auto), "score": score,
                      "settings": settings or {}})
    return d


def _last_score(eid):
    for row in reversed(_read_lines(HISTORY)):
        if row.get("engine") == eid and row.get("score") is not None:
            return row["score"]
    return None


def record_measurement(eid, tok_s, note="", model="", est_tok_s=None, mem_gb=None, latency_ms=None, est_mem_gb=None):
    """Store a measured run next to what the Hub expected: speed, memory used and delay before the first word."""
    row = {"time": _now(), "engine": eid, "tokens_per_second": float(tok_s),
           "predicted_score": _last_score(eid), "note": note, "model": model,
           "est_tok_s": est_tok_s, "mem_gb": mem_gb, "est_mem_gb": est_mem_gb, "latency_ms": latency_ms}
    _append(MEASURED, row)
    return row


def measurements(eid=None):
    """All saved runs, oldest first. Optionally only one engine."""
    rows = _read_lines(MEASURED)
    return [r for r in rows if (eid is None or r.get("engine") == eid)]


def calibration(eid=None):
    """How the Hub's speed estimate compares with reality: average of measured / estimated over saved runs
    that had an estimate. 1.0 means the estimate was right. Returns (factor or None, runs counted)."""
    ratios = [r["tokens_per_second"] / r["est_tok_s"] for r in measurements(eid)
              if r.get("est_tok_s") and r.get("tokens_per_second")]
    if not ratios:
        return None, 0
    return sum(ratios) / len(ratios), len(ratios)


def last_measured(eid):
    for row in reversed(_read_lines(MEASURED)):
        if row.get("engine") == eid:
            return row
    return None


def accuracy():
    """Do higher Optimizer scores really run faster? Needs 3 or more measured engines.
    Returns {'engines': n, 'agreement': 0..1} using pairs: a higher score should mean a higher speed."""
    best = {}
    for row in _read_lines(MEASURED):
        if row.get("predicted_score") is not None:
            best[row["engine"]] = (row["predicted_score"], row["tokens_per_second"])
    items = list(best.values())
    if len(items) < 3:
        return {"engines": len(items), "agreement": None}
    good = total = 0
    for i in range(len(items)):
        for j in range(i + 1, len(items)):
            (s1, v1), (s2, v2) = items[i], items[j]
            if s1 == s2 or v1 == v2:
                continue
            total += 1; good += ((s1 > s2) == (v1 > v2))
    return {"engines": len(items), "agreement": (good / total) if total else None}


if __name__ == "__main__":
    if len(sys.argv) >= 4 and sys.argv[1] == "record":
        init(); print(json.dumps(record_measurement(sys.argv[2], sys.argv[3]), indent=2))
    else:
        print(__doc__)
