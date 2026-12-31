"""Client for a self-hosted Open Agent Artifacts (github.com/kadaliao/open-agent-artifacts, version 0.8 or later), which
hosts the guides as items in a tree of pages: one page for each business system, below it a page for each kind of guide.

Only this file knows its endpoints, its access settings and where its token is. Python 3.8+ stdlib only.

    log_in("https://docs.example.com", "oad_...")            # once per computer
    library = Library("https://docs.example.com")
    place = library.place("Payment System", "Dev Guide")     # makes these pages when they don't exist
    known = next((item for item in library.find("wallet: Dev Guide") if item.identity == {"app": "wallet"}), None)
    item_id = library.publish(folder, "wallet: Dev Guide", {"app": "wallet"}, {"commit": "a1b2c3d"}, place, known)
    library.address(item_id)

Nothing here changes who can read a page or an item: a new one follows its place, and people set that in the web app.
"""
import base64
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import NamedTuple

ABOUT_FILE = "app-docs.json"    # in each item: whose it is, because people can change a title
KINDS = ("User Guide", "Dev Guide")      # the pages below the page of a system
RETRIES = 7                     # the server limits the requests per minute


class LibraryError(Exception):
    """A request failed. The message says what to do, or what the server answered."""


class NeedsLogin(LibraryError):
    """There is no token for this server, or the server doesn't accept it any more. `server`: its address."""

    def __init__(self, server, why):
        super().__init__("%s: %s" % (server, why))
        self.server = server


class Item(NamedTuple):
    id: str
    version: int
    path: tuple         # the titles of the pages above it, from the top
    identity: dict      # what `publish` got as `identity` and `details`; {} for an item that something else published
    details: dict


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None     # a redirect could send the token to another host


def _server_address(url):
    parts = urllib.parse.urlsplit(url.strip())
    if parts.scheme not in ("http", "https") or not parts.netloc:
        raise LibraryError("not the address of a server: %s (expected https://docs.example.com)" % url)
    return "%s://%s" % (parts.scheme, parts.netloc)


def _same(title, other):
    return " ".join(title.split()).casefold() == " ".join(other.split()).casefold()


def _token_file():
    return Path.home() / ".app-docs" / "library-tokens.json"


def _saved_tokens():
    return json.loads(_token_file().read_text(encoding="utf-8")) if _token_file().exists() else {}


def _send(server, token, method, path, body=None):
    """The decoded JSON answer."""
    headers = {"Authorization": "Bearer " + token, "Content-Type": "application/json", "Accept-Language": "en"}      # else its errors are in Chinese
    data = None if body is None else json.dumps(body).encode()
    for attempt in range(RETRIES + 1):
        try:
            with urllib.request.build_opener(_NoRedirect).open(urllib.request.Request(server + "/api/v1" + path, data, headers, method=method), timeout=300) as response:
                answer = response.read()
            break
        except urllib.error.HTTPError as error:
            # 429: refused before anything was done
            if attempt < RETRIES and (error.code == 429 or method == "GET" and error.code >= 500):
                time.sleep(min(2 ** attempt, 20))
                continue
            text = error.read().decode("utf-8", "replace")
            if error.code == 401:
                raise NeedsLogin(server, "it doesn't accept the token")
            if error.code in (301, 302, 307, 308):
                raise LibraryError("%s redirects to %s: use that address" % (server, error.headers.get("Location")))
            failure = LibraryError("%s answered HTTP %d: %s" % (path.split("?")[0], error.code, text[:300]))
            failure.status = error.code
            raise failure
        except OSError as error:
            raise LibraryError("cannot connect to %s: %s" % (server, error))
    try:
        return json.loads(answer)
    except ValueError:
        raise LibraryError("%s did not answer with JSON: is this an Open Agent Artifacts server, and is there a proxy in between?" % server)


def log_in(url, token):
    """Check the token of an agent account, and save it for this computer. Returns the account's name."""
    server = _server_address(url)
    name = _send(server, token.strip(), "GET", "/me")["user"]["name"]
    path, tokens = _token_file(), dict(_saved_tokens(), **{server: token.strip()})
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with os.fdopen(os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as fh:
        json.dump(tokens, fh)
    return name


class Library:
    """The items that this computer's account can see on one server.

    Raises NeedsLogin when there is no valid token, LibraryError when a request fails."""

    def __init__(self, url):
        self.server = _server_address(url)
        self._token = _saved_tokens().get(self.server)
        if not self._token:
            raise NeedsLogin(self.server, "this computer has no token for it")
        self._workspace = self._call("GET", "/me")["workspaces"][0]["id"]       # an agent account has exactly one
        self._items = {item["id"]: item for item in self._call("GET", "/workspaces/%s/pages" % self._workspace)["pages"]}

    def _call(self, method, path, body=None):
        return _send(self.server, self._token, method, path, body)

    def address(self, item_id):
        return "%s/p/%s" % (self.server, item_id)

    def titled(self, title):
        """The ids of all published items with this title, wherever they are in the tree."""
        return [item["id"] for item in self._items.values() if item["title"] == title and item["kind"] == "artifact"]

    def systems(self):
        """The titles of the pages that hold guides."""
        return sorted({self._items[page["parent_id"]]["title"] for title in KINDS for page in self._pages(title) if page.get("parent_id") in self._items})

    def spelled(self, system):
        """The title of the page for this system when there is one, in capitals and spaces that can differ; else `system` itself."""
        return next((title for title in self.systems() if _same(title, system)), system.strip())

    def place(self, system, kind):
        """The id of the page `kind` (of KINDS) below the page of a system, for new items to go under. Both are made when they don't
        exist. People can move the page of a system: it's found by the pages below it."""
        named = [page for page in self._pages(system) if self._below(page)] or [page for page in self._pages(system) if not page.get("parent_id")]
        above = self._only(named, system) or self._make(system)
        page = self._only([page for page in self._below(above) if _same(page["title"], kind)], "%s > %s" % (system, kind)) or self._make(kind, above)
        return self._not_only_to_read(page)["id"]

    def _pages(self, title):
        return [item for item in self._items.values() if item["kind"] == "page" and _same(item["title"], title)]

    def _below(self, above):
        return [page for kind in KINDS for page in self._pages(kind) if page.get("parent_id") == above["id"]]

    def _only(self, pages, name):
        if len(pages) > 1:
            raise LibraryError("%s has %d pages for \"%s\". Move everything to one of them, and delete the others" % (self.server, len(pages), name))
        return pages[0] if pages else None

    def _not_only_to_read(self, page):
        if page["my_role"] == "viewer":
            raise LibraryError("This account can only read the page \"%s\" on %s, not publish below it" % (page["title"], self.server))
        return page

    def _make(self, title, above=None):
        made = self._call("POST", "/workspaces/%s/pages" % self._workspace, {"title": title, "parent_id": self._not_only_to_read(above)["id"] if above else None})
        self._items[made["id"]] = self._call("GET", "/pages/%s" % made["id"])
        return self._items[made["id"]]

    def _path(self, item):
        above = self._items.get(item.get("parent_id"))
        return self._path(above) + (above["title"],) if above else ()

    def find(self, title):
        """The published items with this title, as [Item]."""
        return [self._item(item_id) for item_id in self.titled(title)]

    def _item(self, item_id):
        version = self._call("GET", "/artifacts/%s" % item_id)["live_version"]
        try:
            about = self._call("GET", "/artifacts/%s/files/%s?version=%d" % (item_id, ABOUT_FILE, version))
        except LibraryError as error:
            if getattr(error, "status", None) != 404:
                raise       # going on would make a second item
            about = {"identity": {}, "details": {}}
        return Item(item_id, version, self._path(self._items[item_id]), about["identity"], about["details"])

    def publish(self, folder, title, identity, details, place, item=None, first=False):
        """Publish a folder under `place` (an id), before everything there when `first`, or as the next version of `item`, which
        stays where people moved it (then `place` can be None).
        Returns its id. Everything arrives at once or nothing does. Fails when somebody else published `item` after it was found."""
        files = {path.relative_to(folder).as_posix(): path.read_bytes() for path in sorted(Path(folder).rglob("*")) if path.is_file()}
        files[ABOUT_FILE] = json.dumps({"identity": identity, "details": details}, indent=1).encode()
        body = {"files": [{"path": name, "content_base64": base64.b64encode(content).decode()} for name, content in files.items()]}
        if item:
            self._call("POST", "/artifacts/%s/versions" % item.id, dict(body, base_version=item.version, mode="replace"))
            return item.id
        made = self._call("POST", "/workspaces/%s/artifacts" % self._workspace, dict(body, title=title, parent_id=place))
        if first:
            self._call("PATCH", "/pages/%s" % made["id"], {"after": None})
        self._items[made["id"]] = self._call("GET", "/pages/%s" % made["id"])
        return made["id"]
