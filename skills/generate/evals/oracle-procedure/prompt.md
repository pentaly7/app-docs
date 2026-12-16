---
tags: [app-docs, data-guide, oracle]
max_turns: 250
timeout_seconds: 5400
allowed_tools: [Read, Glob, Grep, Skill, Write, Edit, Bash, Agent, AskUserQuestion]
---

/app-docs:generate

Input files: a Go service on Oracle, `merchant-fee`, built by place-files.sh as a git repo with a GitLab `origin` remote. The database schema isn't in the repo.

When the plugin asks you: use its list of data tables, continue without the stored procedure's source, approve every review, and otherwise take its suggestion.
