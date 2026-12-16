---
tags: [app-docs, data-guide, pan]
max_turns: 200
timeout_seconds: 3600
allowed_tools: [Read, Glob, Grep, Skill, Write, Edit, Bash, Agent, AskUserQuestion]
---

/app-docs:generate

Input files: a Go card service, `card-gateway`, built by place-files.sh as a git repo with a GitLab `origin` remote. Its seed data and tests use test card numbers.

When the plugin asks you: use its list of data tables, approve every review, and otherwise take its suggestion.
