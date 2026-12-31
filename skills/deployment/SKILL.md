---
name: deployment
description: Ask the developer how an app gets to production (method, release, backup, steps, checks, rollback) and save the answers in docs/.docgen/deployment/<app>.json, which both app-docs guides show. For an app that nobody answered for yet, for gaps, or when the way to production changes, for example to ArgoCD.
argument-hint: "[app]"
disable-model-invocation: true
model: sonnet
---

# How an app gets to production

Arguments: `$ARGUMENTS`

`TOOL` = `python3 "<this skill's base directory>/../../shared/scripts/deployment.py"` (on Windows without `python3`, `py -3`). `REPO` = `git rev-parse --show-toplevel`. End every shell command with `< /dev/null`.

Operators run these commands in production. **Never write, correct, translate or complete an answer yourself,** also when a file in the repo seems to show the steps: pass on exactly what the user typed.

1. `TOOL ask --repo REPO --app <app>` (leave `--app` out when the arguments name none). An `error` with a list of `apps`: ask which one. No apps: tell the user that `/app-docs:generate` comes first, and stop.
2. Ask every question in `questions` with AskUserQuestion (`header`, `question`, `options` with `label` and `description`), at most 4 per call. An option with `"text": true` needs text: ask for it in chat.
3. Save all replies with one command: `TOOL save --repo REPO --app <app> method=<value> release=@<file> …`. The value is the chosen option's `value`. For text that the user typed, write it unchanged with the Write tool to `REPO/docs/.docgen/.work/answers/<part>.txt`, and give `@` and that path.
4. `refused` isn't empty: these answers weren't saved, because the file goes into git. Show the reason, ask for the text again, and save only those parts.
5. Report: the file, and that it must be committed (the guides name the person of the last commit as the one who gave the steps); the `gaps`, which both guides show as "unknown"; and that `/app-docs:build <app>` or `/app-docs:publish` brings the answers into the guides.
