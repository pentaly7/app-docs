# Hosting the guides on Open Agent Artifacts

`/app-docs:publish` needs one [Open Agent Artifacts](https://github.com/kadaliao/open-agent-artifacts) server, version 0.8 or later. This is for the person who runs that server. Tested with version 0.8.0.

## Set up once

1. **Server.** Follow its `docs/en/quickstart.md` and `docs/en/deployment.md` (one Docker container or one program, behind your HTTPS proxy). Set:
   - `OAA_PUBLIC_URL`: the address that people use.
   - `OAA_ARTIFACT_MAX_MB`: the largest size of one guide, 64 when you leave it out. One page is about 0.7 MB, so a guide with more than about 90 pages needs a higher number.
   - `OAA_ADMIN_EMAIL`, `OAA_ADMIN_PASSWORD`: the first administrator.
   - `OAA_OIDC_ISSUER`, `OAA_OIDC_CLIENT_ID`, `OAA_OIDC_CLIENT_SECRET`, `OAA_OIDC_ALLOWED_DOMAINS`: the company login. The redirect address for the provider is `<OAA_PUBLIC_URL>/api/v1/auth/oidc/callback`.
   - `OAA_OIDC_DEFAULT_ROLE=viewer`. The default is `editor`: everyone could then change pages.
   - `OAA_OIDC_GROUPS_CLAIM=groups`, only when you want to close pages to everyone outside a group (see "Who can do what").
2. **An agent account per developer.** Agents → New agent, scope `write`, a name such as `publish-dina` (no spaces). Give the token to that developer only: it can do what the developer can.

Each developer then runs `/app-docs:publish <address>` and enters the token once, in their own terminal. It is saved in `~/.app-docs/library-tokens.json`, readable by that person only.

You can also change the workspace's name in the settings; a new server has a Chinese one.

## The tree

`/app-docs:publish` makes the pages that don't exist yet:

```
Payment System                                  a business system: the first publish asks for its name
├── User Guide
│   ├── All services of Payment System: User Guide      published from the folder with all services
│   ├── billing-gateway: User Guide
│   └── wallet: User Guide
└── Dev Guide
    ├── All services of Payment System: Dev Guide
    ├── billing-gateway: Dev Guide
    └── wallet: Dev Guide
```

The name is saved in each repo (`publish` in `docs/.docgen/state.json`). A service belongs to one system.

## Who can do what

- **Everyone who is signed in** reads both guides of every system, and can comment. The Dev Guide names security findings and weak places in the code: don't let anyone sign in who must not know them.
- **The agent accounts of the developers** publish.
- **Without login** nobody reads anything, except a guide with a public link (Share → public link, on one guide or on a page with everything below it). Never make one for a Dev Guide or for the page of a system: the script doesn't look for public links.
- **The script never changes access.** A new page or guide follows the page above it. To close a system or its Dev Guide to others: Share → Who has access → Set separately, on that page. Give a group of the readers "Can view", and the developers' agent accounts "Can edit".
- **Administrators of the server read everything.**

## Good to know

- **Order in the tree is yours.** Move guides, or the page of a system with everything below it, where you want. The next publish finds them. Don't change the title of a guide, of a system's page, or of its pages `User Guide` and `Dev Guide`: the script finds them by that.
- **A service goes to another system:** run `/app-docs:publish` in its repo and say so, then move its two guides on the server. The page above all services of the old system still names it: delete that page, and the next publish from the folder with all services makes it again.
- **Address of a guide:** `<server>/p/<id>`, for example for an alert. It opens the start page; a link from outside to one page or section of a guide isn't possible.
- **A link to another service** opens that guide in a new tab.
- **The search** reads the start page of each guide: response codes, log messages, config and flows.
- **Versions:** each publish is a new version, with the name of the account. People can open and restore older ones.
- **A developer leaves:** revoke their agent account. The guides stay.
- **Azure AD:** with `OAA_OIDC_ALLOWED_DOMAINS`, version 0.8 refuses its users, because Azure AD doesn't say that an email is verified. See the project's `docs/en/access.md`.
- **Backup:** every day, as `docs/en/deployment.md` says. The guides can always be published again from git, but comments and access rights can't.
- **When the server is down:** the pages also open from a folder. `/app-docs:build` makes them from a clone.
