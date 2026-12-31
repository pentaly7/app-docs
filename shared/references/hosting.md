# Hosting the guides on Open Agent Artifacts

`/app-docs:publish` needs one [Open Agent Artifacts](https://github.com/kadaliao/open-agent-artifacts) server, version 0.8 or later. This is for the person who runs that server. Tested with version 0.8.0.

## Set up once

1. **Server.** Follow its `docs/en/quickstart.md` and `docs/en/deployment.md` (one Docker container or one program, behind your HTTPS proxy). Set:
   - `OAA_PUBLIC_URL`: the address that people use.
   - `OAA_ARTIFACT_MAX_MB`: the largest size of one guide, 64 when you leave it out. One page is about 0.7 MB, so a guide with more than about 90 pages needs a higher number.
   - `OAA_ADMIN_EMAIL`, `OAA_ADMIN_PASSWORD`: the first administrator.
   - `OAA_OIDC_ISSUER`, `OAA_OIDC_CLIENT_ID`, `OAA_OIDC_CLIENT_SECRET`, `OAA_OIDC_ALLOWED_DOMAINS`: the company login. The redirect address for the provider is `<OAA_PUBLIC_URL>/api/v1/auth/oidc/callback`.
   - `OAA_OIDC_DEFAULT_ROLE=viewer`. The default is `editor`: everyone could then change pages.
   - `OAA_OIDC_GROUPS_CLAIM=groups`, when the provider sends groups.
2. **Group.** Settings → Groups: create `Developers`. Fill in the provider's group name, and people join and leave at their next login. Without it, add them by hand.
3. **Two pages.** Create them with exactly these titles, then Share → Who has access → Set separately:

   | Page | General access | Also |
   |---|---|---|
   | `User Guides` | Workspace members, view only | group `Developers`: Can edit |
   | `Dev Guides` | **Only people invited** | group `Developers`: Can edit |

4. **An agent account per developer.** Agents → New agent, scope `write`, a name such as `publish-dina` (no spaces). Add it to the group `Developers`. Give the token to that developer only: it can do what the developer can.

Each developer then runs `/app-docs:publish <address>` and enters the token once, in their own terminal. It is saved in `~/.app-docs/library-tokens.json`, readable by that person only.

You can also change the workspace's name in the settings; a new server has a Chinese one.

## Who can do what

| | User Guides | Dev Guides |
|---|---|---|
| Group `Developers` | read, comment, publish | read, comment, publish |
| Everyone else who is signed in | read, comment | nothing: the page doesn't exist for them, also in the search |
| Without login | nothing, except a guide with a public link | nothing |

- **The script never changes access.** A new guide follows its page. It publishes nothing while `Dev Guides` is open to every member, and gives a Dev Guide that somebody opened no new text.
- **Public:** Share → public link, on one guide or on a page with everything below it. Never make one for a Dev Guide: the script doesn't look for public links.
- **Administrators of the server read everything.**

## Good to know

- **Order in the tree is yours.** Make pages such as `Payments` below `User Guides` and move guides there. The next publish finds them. Don't change a guide's title: the script finds it by that.
- **Address of a guide:** `<server>/p/<id>`, for example for an alert. It opens the start page; a link from outside to one page or section of a guide isn't possible.
- **A link to another service** opens that guide in a new tab.
- **The search** reads the start page of each guide: response codes, log messages, config and flows.
- **Versions:** each publish is a new version, with the name of the account. People can open and restore older ones.
- **A developer leaves:** revoke their agent account. The guides stay.
- **Azure AD:** with `OAA_OIDC_ALLOWED_DOMAINS`, version 0.8 refuses its users, because Azure AD doesn't say that an email is verified. See the project's `docs/en/access.md`.
- **Backup:** every day, as `docs/en/deployment.md` says. The guides can always be published again from git, but comments and access rights can't.
- **When the server is down:** the pages also open from a folder. `/app-docs:build` makes them from a clone.
