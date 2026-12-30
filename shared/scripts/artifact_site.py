"""Client for a self-hosted artifact-site (github.com/lexmount/artifact-site, version 0.6 or later), which hosts the guides.

Only this file knows its endpoints, its roles and where its token is. Python 3.8+ stdlib only.

    log_in("https://docs.example.com", print)                 # once per computer: the person allows it in the browser
    server = ArtifactSite("https://docs.example.com")
    team = server.teams()["Developers"]
    known = next((site for site in server.find("wallet: Dev Guide") if site.identity == {"app": "wallet"}), None)
    slug = server.publish(folder, "wallet: Dev Guide", {"app": "wallet"}, {"commit": "a1b2c3d"}, team, EDITORS_ONLY, known)
    server.address(slug)
"""
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import NamedTuple

EDITORS_ONLY, EVERYONE_SIGNED_IN = "private", "login"       # who else reads a site; its team can always edit it
ABOUT_FILE = "app-docs.json"    # in each site: whose it is, because people can change a title
NOT_TEAMS = ("init", "anonymous")       # every account is in `init`, so a site there could be changed by everyone
RETRIES = 7                     # the server limits how often one computer writes; it takes about a minute to allow it again


class SiteError(Exception):
    """A request failed. The message says what to do, or what the server answered."""


class NeedsLogin(SiteError):
    """There is no token for this server, or the server doesn't accept it any more. `server`: its address."""

    def __init__(self, server, why):
        super().__init__("%s: %s" % (server, why))
        self.server = server


class Site(NamedTuple):
    slug: str
    version: str
    identity: dict      # what `publish` got as `identity` and `details`; {} for a site that something else published
    details: dict


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None     # a redirect could send the token to another host


def _server_address(url):
    parts = urllib.parse.urlsplit(url.strip())
    if parts.scheme not in ("http", "https") or not parts.netloc:
        raise SiteError("not the address of a server: %s (expected https://docs.example.com)" % url)
    return "%s://%s%s" % (parts.scheme, parts.netloc, parts.path.rstrip("/"))


def _token_file(server):
    """Where artifact-site's own command line keeps its token, so one login is enough for both."""
    config = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    return config / "artifact-site" / "tokens" / re.sub(r"[^a-z0-9.\-]", "_", urllib.parse.urlsplit(server).netloc.lower())


def _send(server, method, path, body=None, token=None, team=None):
    """The decoded JSON answer. `body`: bytes of a file, or an object for JSON."""
    is_file = isinstance(body, bytes)
    headers = {"Content-Type": "application/octet-stream" if is_file else "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    if team:
        headers["X-Artifact-Tenant"] = team
    data = body if is_file or body is None else json.dumps(body).encode()
    for attempt in range(RETRIES + 1):
        try:
            with urllib.request.build_opener(_NoRedirect).open(urllib.request.Request(server + path, data, headers, method=method), timeout=300) as response:
                answer = response.read()
            break
        except urllib.error.HTTPError as error:
            # 429: refused before anything was done. A file can be sent twice.
            if attempt < RETRIES and (error.code == 429 or method in ("GET", "PUT") and (error.code >= 500 or is_file and error.code == 409)):
                time.sleep(min(2 ** attempt, 20))
                continue
            text = error.read().decode("utf-8", "replace")
            if error.code == 401:
                raise NeedsLogin(server, "it doesn't accept the saved login" if token else "you aren't logged in")
            if error.code in (301, 302, 307, 308):
                raise SiteError("%s redirects to %s: use that address" % (server, error.headers.get("Location")))
            failure = SiteError("%s answered HTTP %d: %s" % (path.split("?")[0], error.code, text[:300]))
            failure.status = error.code
            raise failure
        except OSError as error:
            raise SiteError("cannot connect to %s: %s" % (server, error))
    try:
        return json.loads(answer or b"{}")
    except ValueError:
        raise SiteError("%s did not answer with JSON: is this an artifact-site server, and is there a proxy in between?" % server)


def log_in(url, show):
    """Ask the person to allow this computer in the browser, wait for it, and save the token. `show`: prints a text."""
    server = _server_address(url)
    start = _send(server, "POST", "/api/device/start", {})
    show(start["user_message"])
    while True:
        time.sleep(start.get("interval", 5))
        answer = _send(server, "POST", "/api/device/poll", {"device_code": start["device_code"]})
        if answer["status"] == "expired":
            raise SiteError("nobody allowed it in time")
        if answer["status"] == "approved":
            break
    path = _token_file(server)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with os.fdopen(os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as fh:
        fh.write(answer["token"])


class ArtifactSite:
    """The sites on one server that the person of this computer can edit.

    Raises NeedsLogin when the person has to log in, SiteError when a request fails."""

    def __init__(self, url):
        self.server = _server_address(url)
        path = _token_file(self.server)
        self._token = os.environ.get("ARTIFACT_SITE_TOKEN") or (path.read_text(encoding="utf-8").strip() if path.exists() else None)
        if not self._token:
            raise NeedsLogin(self.server, "you aren't logged in")
        self._listed = None

    def _call(self, method, path, body=None, team=None):
        return _send(self.server, method, path, body, self._token, team)

    def teams(self):
        """{name: id} of the teams that this person is a member of."""
        return {team["name"]: team["id"] for team in self._call("GET", "/api/tenants")["tenants"] if team["id"] not in NOT_TEAMS and not team.get("disabledAt")}

    def address(self, slug):
        return "%s/s/%s" % (self.server, slug)

    def titled(self, title):
        """The slugs of all sites with this title."""
        if self._listed is None:
            sites = self._call("GET", "/api/me/sites")
            self._listed = {site["slug"]: site["title"] for site in sites["owned"] + sites["collaborating"]}
        return [slug for slug, its_title in self._listed.items() if its_title == title]

    def find(self, title):
        """The sites with this title, as [Site]."""
        found = []
        for slug in self.titled(title):
            try:
                file = self._call("GET", "/api/sites/%s/text?file=%s&max_chars=300000" % (slug, ABOUT_FILE))
            except SiteError as error:
                if getattr(error, "status", None) != 404:
                    raise       # going on would make a second site
                found.append(Site(slug, "", {}, {}))
                continue
            about = json.loads(file["text"])
            found.append(Site(slug, file["versionId"], about["identity"], about["details"]))
        return found

    def publish(self, folder, title, identity, details, team, readers, site=None):
        """Upload a folder as a new site, or as the next version of `site`. Returns its slug.

        A new site can be edited by all members of `team` (an id), and is read by `readers`: EDITORS_ONLY or
        EVERYONE_SIGNED_IN. Who can open a site that exists is never changed, because people set that on the server. Fails when
        somebody else published `site` after it was found."""
        files = {path.relative_to(folder).as_posix(): path.read_bytes() for path in sorted(Path(folder).rglob("*")) if path.is_file()}
        files[ABOUT_FILE] = json.dumps({"identity": identity, "details": details}, indent=1).encode()
        opened = {"package": {"source": "folder", "directories": []}}
        opened.update({"slug": site.slug} if site else {"title": title})
        upload = self._call("POST", "/api/uploads", opened, None if site else team)["versionId"]
        for name, content in files.items():
            self._call("PUT", "/api/uploads/%s/files/%s" % (upload, urllib.parse.quote(name)), content)
        self._call("POST", "/api/uploads/%s/commit?async=1%s" % (upload, "&expected_version=%s" % site.version if site else ""), {} if site else {"title": title})
        slug = self._finished(upload)
        if self._listed is not None:
            self._listed[slug] = title
        if not site or not self._team_can_edit(slug, team):     # the second: an earlier run stopped before this
            self._open_to(slug, team, readers)
        return slug

    def _finished(self, upload):
        while True:
            job = self._call("GET", "/api/uploads/%s" % upload)
            if job["status"] == "completed":
                return job["result"]["slug"]
            if job["status"] == "failed":
                raise SiteError("the server could not process the upload: %s" % (job.get("error") or job.get("failure")))
            time.sleep(1)

    def _site_id(self, slug):
        return self._call("GET", "/api/sites/%s" % slug)["site"]["id"]

    def _team_can_edit(self, slug, team):
        try:
            bindings = self._call("GET", "/api/authorization/bindings?resourceType=site&resourceId=%s" % self._site_id(slug))["bindings"]
        except SiteError as error:
            if getattr(error, "status", None) == 403:
                return True         # only the owner sees the roles; a colleague who could publish has the role
            raise
        return any(binding["subject"].get("id") == team for binding in bindings)

    def _open_to(self, slug, team, readers):
        # the role comes last: it says that this is complete
        self._call("PUT", "/api/sites/%s/main-sharing" % slug, {"action": "custom", "policy": {"audience": readers, "comments": True}})
        self._call("POST", "/api/authorization/bindings", {"resource": {"type": "site", "id": self._site_id(slug)}, "subject": {"type": "tenant", "id": team}, "roleId": "editor"})
