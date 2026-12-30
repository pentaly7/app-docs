# Hosting the guides on artifact-site

`/app-docs:publish` needs one [artifact-site](https://github.com/lexmount/artifact-site) server, version 0.6 or later, with company login. This is for the person who runs that server. Tested with version 0.6.1.

## Set up once

1. **Server.** Follow its `SELFHOST.md` (one Linux machine, `make build up`). In `.env`:
   - `ARTIFACT_PUBLIC_URL`: the address that people use.
   - `ARTIFACT_OIDC_ISSUER`, `ARTIFACT_OIDC_CLIENT_ID`, `ARTIFACT_OIDC_CLIENT_SECRET`: the company login.
   - `ARTIFACT_CREATE_POLICY=login`, and leave `ARTIFACT_DEFAULT_VISIBILITY=private`.
   - `ARTIFACT_ADMIN_EMAILS`: your address.
2. **Links to GitLab.** Before `make build`, apply `shared/hosting/open-gitlab-links.patch` of this plugin in the server's folder: `git apply <plugin>/shared/hosting/open-gitlab-links.patch`. Without it, a click on a code reference opens GitLab in a locked window without its login and storage, and the file doesn't load. The patch adds one permission (`allow-popups-to-escape-sandbox`): a page can then open a normal browser tab. It gives the page no access to artifact-site itself. Leave it out if people whom you don't trust can publish on this server.
3. **Team.** Administration → Tenant management: create one team for the developers, and add each developer after their first login. Never use the team `init`: every account is in it.

Each developer then runs `/app-docs:publish <address>` and allows their computer once in the browser. The login can also be done with artifact-site's own command line: both use the same file (`~/.config/artifact-site/tokens/`).

## Who can do what

| | User Guide | Dev Guide |
|---|---|---|
| Members of the developers' team | read, publish, answer comments | read, publish, answer comments |
| Everyone else who is signed in | read, comment | nothing: "Access denied" |
| Without login | nothing | nothing |

The script sets this when it creates a site, and never changes it later. To limit a User Guide to some people, change it in the site's Sharing panel.

## Good to know

- **Address of a page:** `<site>?file=<flow-id>.html`, for example for an alert. A link to one section of a page from outside doesn't work: the page opens at the top.
- **A link to another service** asks "Open this artifact?" and opens that service's start page.
- **Versions:** each publish is a new version. A team member can compare them and go back.
- **The first publisher owns the site.** When that person leaves, an administrator gives the site to a colleague (Administration → Sites).
- **Backup:** `make backup`, every day. The guides can always be built and published again from git, but comments and access rights can't.
- **When the server is down:** the pages also open from a folder. `/app-docs:build` makes them from a clone.
