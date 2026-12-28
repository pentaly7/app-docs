# State files

State is committed, so drift detection, resume and Docmost page IDs work on any machine that pulls the repo. There are two kinds of file, so parallel app agents never write the same file:

- `docs/.docgen/state.json`: global. Written **only by scripts**.
- `docs/.docgen/apps/<app-id>.json`: one per app. The app agent writes what needs judgement; scripts write the rest.

**What agents write in `apps/<app-id>.json`:** `flows` (`id`, `label`, `kind`, `entry`, `effects`, `group`, `same_as`, `subflows_owned`, `subflows_used`, `status`, `removed_in`), `state_machines`, and `files` in `sections`. Everything else below is written by scripts: don't fill it in, and don't change it.

Write JSON with 2-space indent and sorted keys, so git diffs stay small.

## `state.json`

```json
{
  "template_version": 5,
  "split_all": false,
  "skills": {
    "humanizer-indonesia": { "sha256": "3f2a…", "commit": "9c1d2e3f4a" },
    "drawio": { "sha256": "b81c…", "commit": null }
  },
  "apps": {
    "payment-api": {
      "root": "services/payment-api",
      "kind": "backend",
      "fsm": false,
      "stage": "done",
      "stage_updated_at": "2026-11-15T07:30:00+07:00"
    }
  },
  "docmost": {
    "root_url": "https://docmost.example.com/s/engineering",
    "pages": {
      "payment-api": {
        "url": "https://docmost.example.com/s/engineering/p/payment-api-x1y2",
        "content_hash": "sha256:…",
        "uploads": {"sha256:…": "/api/files/…/create.flow.drawio.svg"},
        "synced_sha": "a1b2c3d4…",
        "synced_at": "2026-11-15T08:00:00+07:00"
      }
    }
  }
}
```

- `kind`: `backend` | `frontend` | `worker` | `cli` | `library`.
- `stage`: `pending` (never documented), `working`, `failed` (with a `stage_error` string) or `done`. Only `done` apps are synced and get READMEs.
- `apps.<id>.flow_pick`: the dev's saved choice of flows with a full section (conventions §9): `rule` (`ranking`, `all`, or the patterns typed), `include` and `exclude` (flow ids that are always or never full), `known` (flow ids the dev has seen). Later runs apply it and ask only about flows not in `known`. To make one flow full, add its id to `include` (`{"include": ["<flow-id>"]}` is enough when there is no saved choice); the next run rewrites its section. Delete it to be asked again.
- `chunks`, `chunk`, `chunked`: written by `pipeline.py` while a job runs: the job's chunks (a flow group each, or one for all flows, then `data`), the one it's on, and whether the dev asked for a review stop per chunk.
- `job`, `step`, `jobs`, `job_started`, `flows_todo`, `flows_done`: written by `pipeline.py` only, while an app has work (pipeline §5). They're what lets a cut-off run resume at the same step; they're removed when the app is `done`. 2.x stages (`app-done`, `drafted`, …) aren't continued: the next run asks to start those apps fresh.
- `flows_done`: flows whose flow agent finished in the current pass (cleared when the app reaches `done`), so a resumed run starts only the missing ones.
- `apps.<id>.fsm`: state machine detection is on for this app. Set by running with `fsm`, kept for every later run.
- `split_all`: true when the repo has more than 10 apps (conventions §10).
- `docmost.pages` holds **User Guide pages only**; the Dev Guide is read in GitLab. Keys follow the doc's structure, not its file paths, so splitting a doc or renaming a file keeps the same Docmost page (and its URL, history and comments):
  - `<app-id>`: the app's page. Its body is the User Guide (single mode) or the User Guide's top `00-index.md` (split mode; empty without one).
  - `<app-id>/op/<first-anchor-id>`: one split-mode file, keyed by the first section anchor in it, under the app page.
  `docs_tool.py migrate` converts keys from plugin versions before 2.9 (file paths) and drops `<app-id>/dev…` keys from 2.x without touching Docmost. `docmost` stays `{}` until the first sync.
- Inside a workspace, `docmost.root_url` is also kept in the workspace file (`pipeline.md` §8), and the workspace's value wins. Each repo keeps its own copy, so a sync from that repo alone still works.
- `skills`: the version of each outside skill used by the last run (`docs_tool.py skill-pin`), so a changed humanizer or draw.io skill is reported.

## `apps/<app-id>.json`

```json
{
  "app_id": "payment-api",
  "template_version": 5,
  "root": "services/payment-api",
  "kind": "backend",
  "split": false,
  "fsm": false,
  "state_machines": [],
  "docs": {
    "dev": "docs/payment-api/dev-guide.md",
    "operator": "docs/payment-api/operator-guide.md"
  },
  "flows": [
    {
      "id": "create-payment",
      "label": "POST /v1/payments",
      "kind": "http",
      "effects": ["money", "external"],
      "level": "full",
      "entry": "services/payment-api/internal/handler/payment.go:42",
      "status": "active",
      "removed_in": null
    }
  ],
  "sections": {
    "dev:app-flow/create-payment": {
      "sha": "a1b2c3d4e5f6…(full)",
      "dirty": false,
      "branch": "main",
      "date": "2026-11-15",
      "run_by": "Jane Doe",
      "files": [
        "services/payment-api/internal/handler/payment.go",
        "services/payment-api/internal/service/payment.go"
      ],
      "diagram": "drawio",
      "status": "active"
    }
  }
}
```

- In split mode, `docs.dev` and `docs.operator` are folders (`docs/payment-api/dev/`).
- `flows[].kind`: `http` | `grpc` | `consumer` | `cron` | `cli` | `page` | `iso8583` | `other`.
- `open_errors` (app state, top level): serious review findings that two corrections didn't solve: `id`, `section`, `docs` (`dev`, `op`), `text` (`en`, `id`), `evidence`, and for the data guide `no_sql` (the changes whose SQL isn't published). **Scripts own it** (`review_rules.py`). A review of the rewritten section replaces it; after a correction by hand, `docs_tool.py close-error` takes it away.
- `flows[].effects`: what the flow does: any of `money`, `irreversible`, `external`, `write`, `logic`, or `[]` (conventions §9). Written by the app agent for every flow; a flow agent corrects it. Older docs have `external` (true or false) instead.
- `flows[].entry_at`: `{entry, blob}`, written by scripts: the version of the file that the line in `entry` is about, so the entry is found again after the code moves. Agents write `entry` from the code as it is, and leave this alone.
- `flows[].level`: `full` | `short` | `list`. **Scripts own it** (`flow_levels.py`): agents never write or change it. Older docs have `important` (true: full, false: list) until an update touches the app.
- `flows[].same_as`: the id of the flow whose section documents this one, because it runs the same steps on other data (conventions §9).
- `sections["…:app-flow/<id>"].level`, `.similar`: the level and the similar flows that the section was written for, recorded by the assembler. A section is written again when they no longer match.
- `flows[].group`: flows documented by one flow agent together because they share most of their code; at most 8, and set on every flow, picked or not (conventions §9). A group is also a chunk. Missing means one group for all.
- `stage_at`: when `stage` last changed, written by `docs_tool.py stage`.
- `docmost.pages.<key>.content_hash`: the title and text as last published, with each diagram's hash in the text. A page without it exists in Docmost but its text wasn't sent completely; the next sync sends it. `uploads`: the diagrams on that page, by content hash, so an update doesn't upload an unchanged one again.
- `flows[].subflows_owned` / `subflows_used`: shared sub-flow ids (`shared.<sub-id>` diagrams). Exactly one full flow owns each; its agent draws it.
- `flows[].label` must appear verbatim in both docs. The validator checks this.
- Section keys: `dev:<section-id>` or `op:<section-id>`, matching the anchors.
- `sha`, `branch`, `date`, `run_by`, `dirty`, `diagram`: recorded by a script when a section was written or checked again. The same values are in its subtitle.
- `blobs` / `blobs_at`: written by `docs_tool.py stamp`, never by agents. The git blob id of each file in `files` at the section's commit, so drift compares file contents and still works after a squash merge or rebase removes the commit.
- `template_version` (app state, top level): the structure of this app's docs. Apps can differ; `state.json → template_version` is the lowest. Docs below 4 can't be updated, only started again (pipeline §5). Newer writing, diagram and humanizer rules need no number: they apply to a section when it is rewritten.
- `checked`: `{path: blob id}`, written by the pipeline. The section was compared with these newer versions of its files, and is still right.
- `files`: every repo-root-relative file whose change could make this section wrong. Drift detection depends on this list, so be generous. The script adds the files that the section cites, and for a flow every file with code it can run (Go, Java). For `setup`, include the build files, config loader, `.env.example`, Dockerfile and CI files. `glossary` may be empty, since it's refreshed whenever any other section in the doc changes.
- `diagram`: `drawio` | `archify` | `mermaid` | `none`.
- `fsm` / `state_machines`: see `state-machines.md` §7.
- `status`: `active` | `removed`.

## `answers/<app-id>.json`

The dev's answers to agents' questions (conventions §14), committed, so no later run asks again. Written only by `pipeline.py`; every agent's prompt points at it.

```json
{"answers": [{"question": "Routing for 0200 comes from TRX_TYPE: can you give an export?", "answer": "docs/exports/trx_type.csv",
              "by": "app", "date": "2026-12-15"}]}
```

`answer` is the dev's text, or `unknown` (keep it marked unknown). Questions the dev put off ("Ask me later") aren't saved.
