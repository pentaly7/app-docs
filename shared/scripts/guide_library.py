"""Client for a self-hosted Open Agent Artifacts (github.com/kadaliao/open-agent-artifacts, version 0.8 or later), which
hosts the guides as items in a tree of pages.

Only this file knows its endpoints, its access settings and where its token is. Python 3.8+ stdlib only.

    log_in("https://docs.example.com", "oad_...")            # once per computer
    library = Library("https://docs.example.com")
    place = library.place("Dev Guides", invited_only=True)
    known = next((item for item in library.find("wallet: Dev Guide") if item.identity == {"app": "wallet"}), None)
    item_id = library.publish(folder, "wallet: Dev Guide", {"app": "wallet"}, {"commit": "a1b2c3d"}, place, known)
    library.address(item_id)

Nothing here changes who can read an item: a new one follows its place, and people set that in the web app.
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
    invited_only: bool  # False: every member of the workspace can read it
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

    def place(self, title, invited_only=False):
        """The id of the page with this title, for new items to go under. Raises LibraryError when it isn't ready for that;
        `invited_only`: also when every member of the workspace can read it."""
        found = [item for item in self._items.values() if item["title"] == title and item["kind"] == "page"]
        if len(found) != 1:
            raise LibraryError("This account sees %s with the title \"%s\" on %s" % ("%d pages" % len(found) if found else "no page", title, self.server))
        if found[0]["my_role"] == "viewer":
            raise LibraryError("This account can only read \"%s\" on %s, not publish there" % (title, self.server))
        if invited_only and found[0]["access"] != "none":
            raise LibraryError("Every member can read \"%s\" on %s. Set its general access to \"Only people invited\"" % (title, self.server))
        return found[0]["id"]

    def find(self, title):
        """The published items with this title, as [Item]."""
        return [self._item(item_id) for item_id in self.titled(title)]

    def _item(self, item_id):
        version, invited_only = self._call("GET", "/artifacts/%s" % item_id)["live_version"], self._items[item_id]["access"] == "none"
        try:
            about = self._call("GET", "/artifacts/%s/files/%s?version=%d" % (item_id, ABOUT_FILE, version))
        except LibraryError as error:
            if getattr(error, "status", None) != 404:
                raise       # going on would make a second item
            about = {"identity": {}, "details": {}}
        return Item(item_id, version, invited_only, about["identity"], about["details"])

    def publish(self, folder, title, identity, details, place, item=None):
        """Publish a folder under `place` (an id), or as the next version of `item`, which stays where people moved it.
        Returns its id. Everything arrives at once or nothing does. Fails when somebody else published `item` after it was found."""
        files = {path.relative_to(folder).as_posix(): path.read_bytes() for path in sorted(Path(folder).rglob("*")) if path.is_file()}
        files[ABOUT_FILE] = json.dumps({"identity": identity, "details": details}, indent=1).encode()
        body = {"files": [{"path": name, "content_base64": base64.b64encode(content).decode()} for name, content in files.items()]}
        if item:
            self._call("POST", "/artifacts/%s/versions" % item.id, dict(body, base_version=item.version, mode="replace"))
            return item.id
        made = self._call("POST", "/workspaces/%s/artifacts" % self._workspace, dict(body, title=title, parent_id=place))
        self._items[made["id"]] = self._call("GET", "/pages/%s" % made["id"])
        return made["id"]
