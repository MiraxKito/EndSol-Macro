"""Read-only, per-session origin for the packaged panel and its media cache."""
import contextlib
import mimetypes
import os
import re
import secrets
import stat
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

FRONTEND = re.compile(
    r"index\.html|endsol-macro\.svg|fonts/(?:inter-var\.woff2|sarpanch-[4-9]00\.ttf)"
    r"|assets/(?:[A-Za-z0-9_-]+)-[A-Za-z0-9_-]{8,}\.(?:css|js|jpg|webp|svg|png|woff2)"
)
MEDIA = re.compile(
    r"[a-f0-9]{40}(?:_t[0-9]{2,4})?\.(?:mp4|webm|mov|ogv|ogg|oga|mp3|wav|gif|jpg|jpeg|png|webp|bmp|svg|avif|bin)"
)
POLICY = (
    "default-src 'none'; script-src 'self' 'unsafe-eval'; style-src 'self' 'unsafe-inline'; "
    "font-src 'self' data:; img-src 'self' https: data: blob:; media-src 'self' https: data: blob:; "
    "worker-src 'self' blob:; connect-src 'self' https://cdn.jsdelivr.net https://raw.githubusercontent.com "
    "https://*.fandom.com https://*.wikia.nocookie.net; base-uri 'none'; frame-ancestors 'none'; "
    "object-src 'none'; form-action 'none'"
)


def navigation_allowed(uri, page):
    return str(uri or "").split("#", 1)[0] == page


@contextlib.contextmanager
def restrict_navigation(page):
    # This includes the recorder and biome prompts, not just the first window.
    from gi.repository import GObject, WebKit2
    webview = WebKit2.WebView
    if not GObject.signal_lookup("decide-policy", webview):
        get_class = getattr(GObject.TypeClass, "get", None) or GObject.type_class_ref
        get_class(webview)

    def check(view, decision, kind):
        if kind in (WebKit2.PolicyDecisionType.NAVIGATION_ACTION, WebKit2.PolicyDecisionType.NEW_WINDOW_ACTION):
            try:
                request = decision.get_navigation_action().get_request()
                if navigation_allowed(request.get_uri(), page):
                    return True
            except Exception:
                pass
            decision.ignore()
        return True  # Keep the hook connected for the next navigation.

    hook = GObject.add_emission_hook(webview, "decide-policy", check)
    if not hook:
        raise RuntimeError("Can't restrict browser navigation to the local EndSol panel.")
    try:
        yield
    finally:
        GObject.remove_emission_hook(webview, "decide-policy", hook)


def span(header, size):
    if not header:
        return 0, size
    match = re.fullmatch(r"bytes=([0-9]{0,16})-([0-9]{0,16})", header.strip())
    if not match or not any(match.groups()):
        return None
    if not match[1]:
        start, end = max(0, size-int(match[2])), size
    else:
        start = int(match[1])
        end = min(int(match[2])+1, size) if match[2] else size
    return (start, end) if start < end else None


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def _open(self):
        path = urlsplit(self.path).path
        if self.headers.get("Host") != self.server.authority or not path.startswith(self.server.prefix):
            raise FileNotFoundError
        name = path[len(self.server.prefix):]
        if FRONTEND.fullmatch(name):
            root, media = self.server.bundle, False
        elif name.startswith("media/") and MEDIA.fullmatch(name[6:]):
            name, root, media = name[6:], self.server.media, True
        else:
            raise FileNotFoundError
        target = root / name
        if target.resolve() != target or not target.is_file():
            raise FileNotFoundError
        descriptor = os.open(target, os.O_RDONLY | os.O_NOFOLLOW)
        handle = os.fdopen(descriptor, "rb")
        info = os.fstat(descriptor)
        if (not stat.S_ISREG(info.st_mode) or
                (media and (info.st_uid != os.getuid() or info.st_nlink != 1))):
            handle.close()
            raise FileNotFoundError
        return handle, name, info.st_size, media

    def do_GET(self):
        try:
            handle, name, size, media = self._open()
        except (OSError, RuntimeError, ValueError):
            self.send_error(404)
            return
        with handle:
            requested = self.headers.get("Range")
            bounds = span(requested, size)
            if bounds is None:
                self.send_response(416)
                self.send_header("Content-Range", f"bytes */{size}")
                self.end_headers()
                return
            start, end = bounds
            self.send_response(206 if requested else 200)
            if requested:
                self.send_header("Content-Range", f"bytes {start}-{end-1}/{size}")
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Length", str(end-start))
            self.send_header("Content-Type", mimetypes.guess_type(name)[0] or "application/octet-stream")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy", "default-src 'none'; sandbox" if media else POLICY)
            self.send_header("Cross-Origin-Resource-Policy", "same-origin")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Cache-Control", "private, max-age=300" if media else "no-store")
            self.end_headers()
            if self.command == "HEAD":
                return
            handle.seek(start)
            remaining = end - start
            try:
                while remaining:
                    data = handle.read(min(remaining, 65536))
                    if not data:
                        break
                    self.wfile.write(data)
                    remaining -= len(data)
            except (BrokenPipeError, ConnectionResetError):
                pass  # User closed the entry before playback finished.

    do_HEAD = do_GET


@contextlib.contextmanager
def serve(bundle, media):
    bundle, media = Path(bundle).absolute(), Path(media).absolute()
    if any(p.resolve() != p for p in (bundle, media)) or not (bundle / "index.html").is_file():
        raise RuntimeError("Missing or linked panel files. Rebuild the desktop frontend first.")
    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        server.bundle, server.media = bundle, media
        server.authority = f"127.0.0.1:{server.server_port}"
        server.prefix = "/" + secrets.token_urlsafe(24) + "/"
        worker = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.1},
                                  name="PanelAssets", daemon=True)
        worker.start()
        try:
            yield f"http://{server.authority}{server.prefix}"
        finally:
            server.shutdown()
            worker.join(timeout=2)
