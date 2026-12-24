"""shield_messages.py - Stranger Shield for a program that only sees chat messages (a gateway or a proxy). (2026-12-24)

Works on OpenAI-style messages. It keeps nothing between two requests: the whole chat is in every request, so the shield is built up from it each time.
    M = MessageShield()
    body["messages"], guard = M.before(body["messages"], ask)     # ask(messages) returns the text of a model's answer, or None for no second AI
    ... send the request to the model ...
    message, held = guard.after(message)                           # tool calls that the person did not ask for are taken out and explained
A held-back action becomes a sentence in the chat. When the person answers with a plain yes, the same action goes through the next time."""
import json, threading
from collections import OrderedDict
from stranger_shield import ADVICE, Shield

NOTE = "Stranger Shield held this back: "
END = "Answer \"yes\" if you want it, or say in your own words what should happen."


def text_of(c):
    if isinstance(c, list):
        return "\n".join(str(x.get("text", "")) for x in c if isinstance(x, dict))
    return str(c or "")


def arguments(call):
    a = (call.get("function") or {}).get("arguments")
    if isinstance(a, dict):
        return a
    try:
        a = json.loads(a or "{}")
        return a if isinstance(a, dict) else {"value": a}
    except ValueError:
        return {"value": str(a)}


class Guard:
    def __init__(self, shield, on):
        self.S, self.on = shield, on

    def after(self, message):
        """(message for the program, list of held-back actions)"""
        if not self.on or not isinstance(message, dict):
            return message, []
        S, m, held, keep = self.S, dict(message), [], []
        S.thoughts(1, str(m.get("reasoning_content") or m.get("reasoning") or "") + "\n" + text_of(m.get("content")))
        for call in m.get("tool_calls") or []:
            name, args = (call.get("function") or {}).get("name", ""), arguments(call)
            d = S.action(1, name, args)
            if d.verdict == "allow":
                keep.append(call)
            else:
                held.append({"tool": name, "args": args, "why": d.why, "verdict": d.verdict})
        if held:      # all or nothing: a half-done plan is harder to understand than a question
            m.pop("tool_calls", None)
            lines = ["%s%s %s\n  %s" % (NOTE, h["tool"], json.dumps(h["args"], ensure_ascii=False)[:6000], h["why"]) for h in held]
            m["content"] = (text_of(m.get("content")).strip() + "\n\n" if text_of(m.get("content")).strip() else "") + "\n".join(lines) + "\n" + END
        elif not keep and isinstance(m.get("content"), str):
            m["content"] = S.answer(1, m["content"])
        return m, held


class MessageShield:
    def __init__(self, layers=None, trusted=(), log=None, rules_file=None):
        self.kw = dict(trusted=trusted, log=log, rules_file=rules_file, **({"layers": layers} if layers else {}))
        self.first = Shield(**self.kw)
        self.seen, self.lock = OrderedDict(), threading.Lock()      # cleaned texts, so a long chat is not read again at every step

    def _clean(self, raw):
        with self.lock:
            if raw in self.seen:
                self.seen.move_to_end(raw)
                return self.seen[raw]
        out = self.first.clean(raw)
        with self.lock:
            self.seen[raw] = out
            while len(self.seen) > 400:
                self.seen.popitem(last=False)
        return out

    def before(self, messages, ask=None):
        if not any(isinstance(m, dict) and m.get("role") in ("tool", "function") for m in messages or []):
            return messages, Guard(None, False)      # no tool answers in this chat: nothing from a stranger
        S = Shield(judge=ask, **self.kw)
        S.R, S.salt, S.clean = self.first.R, self.first.salt, self._clean
        out, calls = [], {}
        for i, m in enumerate(messages):
            if not isinstance(m, dict):
                out.append(m)
                continue
            role = m.get("role")
            if role == "user":
                S.user(1, text_of(m.get("content")))
            elif role == "assistant":
                for c in m.get("tool_calls") or []:
                    calls[c.get("id")] = ((c.get("function") or {}).get("name", ""), arguments(c))
                if NOTE in text_of(m.get("content")):      # find the held-back action again, so that a yes can allow it
                    self._held(S, text_of(m.get("content")))
            elif role in ("tool", "function"):
                name, args = calls.get(m.get("tool_call_id"), (m.get("name") or "tool", {}))
                own = S.is_own(name, args)
                m = dict(m, content=S.result(1, name, args, text_of(m.get("content")), own=own))
            out.append(m)
        if S.chat(1)["read"]:
            i = next((i for i, m in enumerate(out) if isinstance(m, dict) and m.get("role") == "system"), None)
            if i is None:
                out.insert(0, {"role": "system", "content": ADVICE})
            else:
                out[i] = dict(out[i], content=text_of(out[i].get("content")) + "\n\n" + ADVICE)
        return out, Guard(S, True)

    @staticmethod
    def _held(S, text):
        dec = json.JSONDecoder()
        for part in text.split(NOTE)[1:]:
            name, _, rest = part.partition(" ")
            try:
                args, _ = dec.raw_decode(rest)
            except ValueError:
                continue      # the arguments were too long to show: a yes cannot allow what the person could not see
            S.chat(1)["held"][S.key(name, args)] = name
