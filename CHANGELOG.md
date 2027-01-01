# Changelog

The newest version is first. How an upgrade works in general: "Upgrading" in the [README](README.md).

## 8.0.0 (from 7.1.0)

To get all the new parts, write the docs again: `/app-docs:generate restart`.

- **New place on the server.** Delete the pages `User Guides` and `Dev Guides` of version 7 with everything below them, then run `/app-docs:publish`. It asks for the business system and makes the new pages. Comments and public links on the old pages are gone. While a guide is still below an old page, the script doesn't publish it.
- **Everyone who is signed in can read the Dev Guides now.** To keep one closed, see `shared/references/hosting.md`.
- **Deployment questions.** The next run asks once for the deployment steps of each app, because the code can't show them. The answers are in `docs/.docgen/deployment/<app>.json`: change them by hand or with `/app-docs:deployment`. A missing answer is a visible gap in the guide.
- **A page with the ERD** in the Dev Guide: all tables the app uses, with all columns, and the tables they refer to. When the code has no table definitions, the run asks for a DDL export once.
- **A request and a response for each flow** of your own API and of partners, with a table that says which fields are mandatory.
- **Hover in a diagram is smooth.** You see it at the next build.

## 7.1.0 (from 7.0.0)

- **Every flow has a page with a sequence diagram and a flow diagram,** in both guides. The page "Other flows" is gone. The next `/app-docs:generate` or `/app-docs:update` writes the pages and diagrams that your docs don't have, and keeps the text that is there. That costs tokens for every small flow: limit a run with `max-apps N`. Until then you can still publish the old pages.
- **The architecture has a frame around each server, database, file store or other system,** and isn't one column any more when a system calls back. You see it at the next build. A new draft names the frames (`@groups`); an old one gets a frame per kind of box.
- **More than 10 response codes** get a page of their own, linked from the start page. You see it at the next build.
- **An app with more than about 90 pages** needs a higher `OAA_ARTIFACT_MAX_MB` on the server (`shared/references/hosting.md`).

## 7.0.0 (from 6.0.0)

**`/app-docs:publish` uses Open Agent Artifacts, and artifact-site isn't supported any more.** Nothing in your docs is redone.

1. Set up the new server: `shared/references/hosting.md`.
2. Run `/app-docs:publish <address>`. It asks each developer once for a token, in a terminal. It publishes every guide as new; comments and access rights of artifact-site don't come along.
3. Commit `state.json`, and stop the old server. On each computer that published there, delete `~/.config/artifact-site/`: it holds a login.

`--team` is gone, and so is the patch for GitLab links: this server doesn't need it.

## 6.0.0 (from 5.1.0)

**`/app-docs:sync` is gone, and with it everything about Docmost.** `/app-docs:publish` puts the guides online. Nothing is redone.

1. **Convert the apps that still have Markdown guides.** `/app-docs:generate` lists them and asks, with a token estimate. In a big workspace, take a few at a time: `/app-docs:generate max-apps 3`, and run it again for the next ones. To convert one service only, run it in that repo. Until an app is converted, its docs can't be updated or published.
2. **Read the new pages, merge them, then publish.** Full flows are reviewed by Opus against the code, but the old text can hold things that only a person knew.
3. **Delete the old files.** While they exist, the report ends each repo with one `git rm` command for its Markdown guides, diagrams and diagram specs. It leaves out an app with a page that isn't written yet.
4. **Take care of the old Docmost pages.** The first run after an app is converted names their addresses, once, and takes them out of `state.json`. Put a link to the new guide on them or delete them, so nobody follows old steps.
5. **On every computer that ran sync:** delete `~/.app-docs/docmost-sessions.json`. It holds a Docmost login that can stay valid for 90 days.

`docs_tool.py migrate` is gone too.

## 5.1.0 (from 5.0.0)

Nothing is redone. New: `/app-docs:publish`, and each page shows the commit it was written from. Agents write links to other services as `[wallet](app:wallet)`; pages that name a service without such a link get it when they are rewritten.

## 5.0.0 (from 4.x)

**The guides are HTML pages now, and this version doesn't write or update Markdown guides any more.** Stay on 4.1.1 for as long as you must update them.

1. Install once per computer: `python3 shared/scripts/setup_check.py install`. Nothing starts without archify. draw.io, Graphviz and Chrome aren't needed any more, and the words `drawio` and `archify` do nothing in a command.
2. Commit your docs, then run `/app-docs:generate`. It asks if it may convert the documented apps, with a token estimate. Not now: their docs stay as they are, and they aren't updated.
3. Convert: agents write each page from the old text and the code, and the review checks it. Kept: the pages that you wrote with `/app-docs:page`, the facts file, your answers, your choice of full flows, and `app-docs:keep` blocks.
4. The old files `dev-guide.md`, `operator-guide.md` and `diagrams/` stay, but nothing updates them. See "6.0.0" for when to delete them.

`/app-docs:page` is gone: `generate` and `update` write pages. `/app-docs:build` builds them.

## 4.0.1 (from 4.0.0)

Nothing is redone.
- **The report shows only input tokens.** It also showed output tokens, but session transcripts hold only the first count of each response, so the number was much too low. `/usage` shows the real one.
- `proof.py` compares two versions of the plugin, see "Customizing" in the README.

## 4.0.0 (from 3.7.0)

Nothing is redone. Docs written by 2.10 or later keep working and are updated as before.
- **No upgrade jobs and no upgrade question** any more, see "Upgrading" in the README. Docs from before 2.10 (template 3 and older) can't be updated: the next run asks to start them again, and leaves them alone when you say no.
- **Scripts write the mechanical parts:** commit, branch, date and author of each section, its subtitle, and all links from the Dev Guide to GitLab. Agents wrote each link in full before. When code moves, a checked section's links move with it.
- **Hand-written blocks** no longer disappear when their section does.
- Token estimates come from a real run now; they were less than half of the real cost.

## 3.7.0 (from 3.6.0)

Nothing is redone, and existing docs need no new run.
- **Smaller updates:** see "What an update rewrites" in the README. Go and Java repos need the code parser for the first step (`setup_check.py install`); without it, whole files are compared, and the second step still works.
- **Moved code:** a flow's entry is found again when lines above it were added or removed.
- **New entry points** in new files are found, also when no documented file changed (Go and Java).

## 3.6.0 (from 3.5.0)

Nothing is redone.
- **Cheaper review:** Opus reads only full flows and the data guide; Sonnet reads the rest. Reviewers get the exact lines of each section and of its code, and read the small diagram specs, not the drawings.
- **A second check:** Opus checks every serious error again after its fix. An error that stays is published with a warning, and wrong SQL isn't published (see "How a run works" in the README).
- **Diagram specs are committed** now, in `docs/.docgen/specs/<app>/`, so any developer's computer can change one box of a diagram. The next run moves the ones on your computer there. Commit them.

## 3.5.0 (from 3.4.0)

Nothing is redone. Documented flows keep their full section or their row in the index.
- **Levels:** new apps get full sections only for risky flows, at most 15; other flows get a short section or a row of the index (see "Which flows, chunks, and your review" in the README). A new flow in a documented app gets its level by the same rule.
- **Similar flows** get one section with a table of differences.
- **The code index** now shows which entries write tables or call another system, and which look alike.
- In `docs/.docgen/apps/<app>.json`, `level` and `effects` replace `important` and `external`. The scripts read both.

## 3.4.0 (from 3.3.0)

Nothing is redone.
- **Install the code parser once per computer** if you have Go or Java repos: `python3 shared/scripts/setup_check.py install`. Without it, `generate` and `update` stop and show this command; an unattended run continues without the index.
- **Code index:** the app, flow and data agents start from a script's map of the code instead of searching for it (see "How a run works" in the README).
- **Java apps built with Ant** (`build.xml`) are found now. Before, `generate` didn't see them.

## 3.3.0 (from 3.2.0)

Nothing is redone.
- **Setup check:** `generate` and `update` try each program they need before they start an agent. With `drawio`, a missing or failing draw.io, Graphviz or draw.io skill now stops the run; before, it continued with Mermaid. An unattended run still continues with Mermaid. `shared/scripts/setup_check.py` runs the same check by hand.
- **Windows without WSL:** scripts read and write UTF-8 with LF line endings whatever the system's code page is, find draw.io and Graphviz where their installers put them, and give commands that Git Bash can run.
- What differs between computers is in one file, `shared/scripts/host.py`.

## 3.1.0 (from 3.0.1)

Template 5. Nothing is redone, and nothing is asked: the next `generate` or `update` adds the data guide to every documented app (template 4) as a `data` job, and asks you only to confirm each app's tables. Apps still at template 3 get it with the upgrade, when you accept that.
- **Finish 3.0 runs first** if you can. A 3.0 job cut off mid-way resumes without the new steps (no pick, no chunks, no data chunk); its app gets the data guide in the next run.
- **Flow pick and chunks** start with the next fresh or regenerate of an app with more than 10 flows. Agents now put every flow in a group (at most 8), so older docs get groups when an app is next updated.
- **Validator:** new failures `pan-unmasked` (card numbers in guides, facts or diagrams), and `data-*` for the data guide. Run `python3 shared/scripts/docs_tool.py pan-check docs/` to check existing docs for card numbers now.

## 3.0.0 (from 2.10.3)

Nothing in your docs is redone. What changes:
- **Finish 2.x runs first.** 3.0 doesn't continue 2.x stages: an app left mid-run (stage `app-done`, `drafted`, …) makes the next run ask whether to start it fresh or stop so you can finish it with 2.10.3.
- **The orchestrator runs on Sonnet** and only follows `pipeline.py`. The script does every non-model step, so none can be skipped.
- **Workspaces**, `max-apps N`, 3 agents at a time, questions once per run.
- **Removed:** `usage-record` and `usage-report` (the local token log). The report shows the input tokens from `usage-spend`.

## 2.10 and older

Docs written by 2.10 keep working, see the notes above. Docs written by an older version can't be updated: the next run asks to start them again (see "Upgrading" in the README). 2.10.0 left a GitLab CI check in `docs/.docgen/`; you can delete it.
