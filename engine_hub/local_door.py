"""Who may talk to the Hub's local addresses (gateway, chat page, Studio). Reusable module (no Qt, standard library only).

127.0.0.1 is not enough by itself: any web page that is open in a browser can send requests to it, and a site can point its own name at 127.0.0.1
and then also read the answers (DNS rebinding). So every request is looked at first:
  * it must ask for a local name (127.0.0.1, localhost, ::1, or Docker's name for this computer);
  * a web page may only send something when it comes from this computer itself. Programs send no Origin and are not affected;
  * what is sent must be marked as JSON, which a foreign page cannot do without asking first, and it must not be too big.
refused(handler, body=True) returns "" or the reason in plain words."""
import re

LOCAL = {"127.0.0.1", "localhost", "::1", "host.docker.internal"}
MAX_BODY = 100_000_000
_HOST = re.compile(r"^(\[[0-9a-fA-F:]+\]|[A-Za-z0-9.-]+)(?::\d{1,5})?$")


def local_name(value):
    m = _HOST.match((value or "").strip())
    return bool(m) and m.group(1).strip("[]").lower().rstrip(".") in LOCAL


def local_origin(origin):
    """A page on this computer, or a program with its own address style (an editor's window, for example). "null" is what a page in a closed-off frame sends."""
    o = (origin or "").strip()
    if not o:
        return True
    m = re.match(r"^([a-z][a-z0-9+.-]*)://([^/]*)$", o, re.I)
    return bool(m) and (m.group(1).lower() not in ("http", "https") or local_name(m.group(2)))


def drain(handler):
    """Reads a small request to its end before it is refused. Otherwise Windows cuts the connection and the other side never sees the reason."""
    n = handler.headers.get("Content-Length") or ""
    if handler.command == "POST" and n.isdigit() and int(n) <= 1_000_000:
        try:
            handler.rfile.read(int(n))
        except OSError:
            pass


def refused(handler, body=True):
    why = _refused(handler, body)
    if why:
        drain(handler)
    return why


def _refused(handler, body):
    h = handler.headers
    if len(h.get_all("Host") or []) != 1 or not local_name(h.get("Host")):
        return "This address only answers programs on this computer."
    if not local_origin(h.get("Origin")) or (h.get("Sec-Fetch-Site") or "").lower() == "cross-site":
        return "A web page from another site tried to use this address. It was refused."
    if body and handler.command == "POST":
        if "json" not in (h.get("Content-Type") or "").lower():
            return "Send the request as JSON (Content-Type: application/json)."
        n = h.get("Content-Length") or ""
        if not n.isdigit():
            return "The request does not say how long it is."
        if int(n) > MAX_BODY:
            return "The request is too big (limit %d MB)." % (MAX_BODY // 1000000)
    return ""


def page_rules(nonce, frames=False):
    """Content-Security-Policy for the Hub's own pages: nothing is loaded from or sent to another site, whatever a model writes into the page."""
    return ("default-src 'none'; script-src 'self' 'nonce-%s'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; media-src 'self' data: blob:; font-src 'self' data:; "
            "connect-src 'self' data: blob:; worker-src 'self' blob:; frame-src %s; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
            % (nonce, "http://127.0.0.1:* http://localhost:*" if frames else "'none'"))
