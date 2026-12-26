"""Docmost client for sync: the HTTP endpoints that Docmost's own web app uses, v0.70.0 or later.

Only this file knows the endpoints, the session cookie and the page address format. Python 3.8+ stdlib only.

    log_in("http://docs.example.com/s/ops", email, password)      # once per computer, until the session expires
    docmost = Docmost("http://docs.example.com/s/ops")
    url = docmost.create(None, "Payment API")
    docmost.write(url, "Payment API", "## Setup\\n...")
"""
import html
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

HEADING_RE = re.compile(r"^#{1,6} ")
UPLOAD_RE = re.compile(r"!\[[^\]]*\]\((/api/files/[^)\s]+)\)")
FENCE_OR_IMAGE_RE = re.compile(r"^(?P<fence>`{3,})(?P<language>[\w+-]*)[^\n`]*\n(?P<code>.*?)^(?P=fence)[ \t]*$"
                               r"|^(?P<indent> *)!\[(?P<alt>[^\]]*)\]\((?P<src>/api/files/[^)\s]+)\)[ \t]*$", re.M | re.S)
SAVE_TIMEOUT = 20       # seconds; Docmost saves a page a moment after it accepts it


class DocmostError(Exception):
    """One request failed. The message says what to do, or what Docmost answered."""


class NeedsLogin(DocmostError):
    """There is no session for this server, or it expired: the user has to log in."""


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None     # a redirect could send the password or the session to another host


class _Connection:
    """Requests to one server, with the cookies it set."""

    def __init__(self, base, token=None):
        self.base = base
        self.cookies = {"authToken": token} if token else {}    # a proxy or load balancer can add its own
        self._opener = urllib.request.build_opener(_NoRedirect)

    def call(self, path, **fields):
        _, answer = self.send("/api" + path, json.dumps(fields).encode())
        return self.decode(path, answer or b"{}").get("data")

    def send(self, path, body=None, content_type="application/json"):
        headers = {"Content-Type": content_type}
        if self.cookies:
            headers["Cookie"] = "; ".join("%s=%s" % pair for pair in self.cookies.items())
        try:
            with self._opener.open(urllib.request.Request(self.base + path, body, headers), timeout=60) as response:
                for cookie in response.headers.get_all("Set-Cookie") or []:
                    name, _, value = cookie.split(";", 1)[0].partition("=")
                    self.cookies[name.strip()] = value.strip()
                return response.headers, response.read()
        except urllib.error.HTTPError as error:
            if error.code in (301, 302, 307, 308):
                raise DocmostError("%s redirects to %s: use that address as the root URL" % (self.base, error.headers.get("Location")))
            if error.code == 401 and self.cookies.get("authToken"):
                raise NeedsLogin("the Docmost session expired")
            failure = DocmostError("%s answered HTTP %d: %s" % (path, error.code, error.read().decode("utf-8", "replace")[:300]))
            failure.status = error.code
            raise failure
        except OSError as error:
            raise DocmostError("cannot connect to %s: %s" % (self.base, error))

    @staticmethod
    def decode(path, answer):
        try:
            return json.loads(answer)
        except ValueError:
            raise DocmostError("%s did not answer with JSON: is a proxy between this computer and Docmost?" % path)


def _split_url(url):
    """(server address, space slug, page slug id or None)"""
    parts = urllib.parse.urlsplit(url)
    match = re.match(r"^/s/([^/]+)(?:/p/([^/]+))?", parts.path)
    if parts.scheme not in ("http", "https") or not match:
        raise DocmostError("not a Docmost space or page address: %s (expected http://host/s/<space>)" % url)
    page = match.group(2)
    return "%s://%s" % (parts.scheme, parts.netloc), match.group(1), page.rsplit("-", 1)[-1] if page else None


def _sessions_file():
    return Path.home() / ".app-docs" / "docmost-sessions.json"


def _load_sessions():
    path = _sessions_file()
    try:
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    except ValueError:
        return {}       # a damaged file only costs one login


def log_in(url, email, password):
    """Open a session for the server of `url` and save it for this user on this computer. The password isn't saved."""
    base = _split_url(url)[0]
    connection = _Connection(base)
    headers, answer = connection.send("/api/auth/login", json.dumps({"email": email, "password": password}).encode())
    if "authToken" not in connection.cookies:
        try:
            result = json.loads(answer or b"{}").get("data") or {}
        except (ValueError, AttributeError):
            result = {}
        if result.get("userHasMfa") or result.get("requiresMfaSetup"):
            raise DocmostError("Docmost asks for a second login step (MFA), which sync can't do")
        raise DocmostError("the login answer has no session (content-type %s, cookies %s): is a proxy between this computer and Docmost?"
                           % (headers.get("Content-Type"), sorted(connection.cookies)))
    sessions = _load_sessions()
    sessions[base] = connection.cookies["authToken"]
    path = _sessions_file()
    path.parent.mkdir(mode=0o700, exist_ok=True)
    with os.fdopen(os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as fh:
        json.dump(sessions, fh, indent=1)


class Docmost:
    """The pages under one root (a space or a page) of a Docmost server, addressed by their page URLs.

    Raises NeedsLogin when there is no valid session, DocmostError when the server refuses a request."""

    def __init__(self, root_url):
        base, self._space, root_slug = _split_url(root_url)
        token = _load_sessions().get(base)
        if not token:
            raise NeedsLogin("no Docmost session on this computer")
        self._http = _Connection(base, token)
        self._space_id = self._http.call("/spaces/info", spaceId=self._space)["id"]
        self._root_id = self._http.call("/pages/info", pageId=root_slug)["id"] if root_slug else None

    def read(self, url):
        """The page's text, "" for an empty page, or None when the page doesn't exist or is in the trash."""
        page = self._page(url)
        return None if page is None else "\n".join(n["text"] for n in _nodes(page.get("content")) if n.get("text"))

    def children(self, parent):
        """{page URL: title} directly under a page URL, or under the root when `parent` is None."""
        found, cursor = {}, None
        while True:
            fields = {"spaceId": self._space_id, "limit": 100}
            parent_id = self._id(parent)
            if parent_id:
                fields["pageId"] = parent_id
            if cursor:
                fields["cursor"] = cursor
            answer = self._http.call("/pages/sidebar-pages", **fields)
            found.update((self._url(p), p.get("title") or "") for p in answer["items"])
            cursor = (answer.get("meta") or {}).get("nextCursor")
            if not cursor:
                return found

    def create(self, parent, title):
        """Make an empty page under a page URL, or under the root when `parent` is None. Returns its URL."""
        fields = {"spaceId": self._space_id, "title": title}
        parent_id = self._id(parent)
        if parent_id:
            fields["parentPageId"] = parent_id
        return self._url(self._http.call("/pages/create", **fields))

    def upload(self, url, svg):
        """Attach an .svg file to a page. Returns the address to use for it in that page's markdown."""
        boundary = uuid.uuid4().hex
        body = b"".join([
            ('--%s\r\nContent-Disposition: form-data; name="pageId"\r\n\r\n%s\r\n' % (boundary, self._id(url))).encode(),
            ('--%s\r\nContent-Disposition: form-data; name="file"; filename="%s"\r\nContent-Type: image/svg+xml\r\n\r\n'
             % (boundary, Path(svg).name)).encode("utf-8"),
            Path(svg).read_bytes(), ("\r\n--%s--\r\n" % boundary).encode()])
        _, answer = self._http.send("/api/files/upload", body, "multipart/form-data; boundary=" + boundary)
        attachment = self._http.decode("/api/files/upload", answer)
        attachment = attachment.get("data", attachment)     # sent without the "data" wrapper by some versions
        return "/api/files/%s/%s" % (attachment["id"], urllib.parse.quote(attachment["fileName"]))

    def write(self, url, title, markdown):
        """Replace a page's title and whole body, and wait until Docmost has saved every heading and diagram."""
        # an empty string means "no change" to Docmost; a comment has no visible text and clears the body
        self._http.call("/pages/update", pageId=self._id(url), title=title, content=_without_empty_lines(markdown) or "<!-- -->",
                        format="markdown", operation="replace")
        headings, uploads = _count_headings(markdown), set(UPLOAD_RE.findall(markdown))
        deadline = time.time() + SAVE_TIMEOUT
        while True:
            nodes = _nodes((self._page(url) or {}).get("content"))
            saved = sum(1 for n in nodes if n["type"] == "heading")
            shown = {n["attrs"].get("src") for n in nodes if n["type"] == "image"}
            if saved == headings and uploads <= shown:
                return
            if time.time() > deadline:
                raise DocmostError("Docmost saved %d of %d headings and %d of %d diagrams"
                                   % (saved, headings, len(uploads & shown), len(uploads)))
            time.sleep(1)

    def trash(self, url):
        """Move a page, with the pages under it, to the Docmost trash, where a person can restore it."""
        if self._page(url) is not None:
            self._http.call("/pages/delete", pageId=self._id(url))

    def _page(self, url):
        try:
            page = self._http.call("/pages/info", pageId=_split_url(url)[2])
        except DocmostError as error:
            if getattr(error, "status", None) == 404:
                return None
            raise
        return None if page.get("deletedAt") else page

    def _id(self, url):
        if url is None:
            return self._root_id
        page = self._page(url)
        if page is None:
            raise DocmostError("the page %s doesn't exist any more" % url)
        return page["id"]

    def _url(self, page):
        slug = re.sub(r"[^a-z0-9]+", "-", (page.get("title") or "untitled").lower()).strip("-")
        return "%s/s/%s/p/%s" % (self._http.base, self._space, "-".join(filter(None, [slug, page["slugId"]])))


def _without_empty_lines(markdown):
    """Code blocks and diagrams as HTML. From markdown, Docmost gives each code block an empty last line, and puts an
    empty paragraph above each diagram."""
    def as_html(match):
        if match.group("src"):
            return '%s<img src="%s" alt="%s">' % (match.group("indent"), match.group("src"), html.escape(match.group("alt")))
        language = ' class="language-%s"' % match.group("language") if match.group("language") else ""
        return "<pre><code%s>%s</code></pre>" % (language, html.escape(match.group("code"), quote=False).rstrip("\n"))
    return FENCE_OR_IMAGE_RE.sub(as_html, markdown)


def _nodes(document):
    """Every node of a saved page body, in page order."""
    out, stack = [], [document or {"type": "doc"}]
    while stack:
        node = stack.pop()
        out.append(node)
        stack.extend(reversed(node.get("content") or []))
    return out


def _count_headings(markdown):
    count, in_fence = 0, False
    for line in markdown.splitlines():
        if line.lstrip().startswith("```"):
            in_fence = not in_fence
        elif not in_fence and HEADING_RE.match(line):
            count += 1
    return count
