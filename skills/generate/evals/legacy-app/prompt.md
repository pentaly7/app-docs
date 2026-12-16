---
tags: [app-docs]
max_turns: 200
timeout_seconds: 3600
allowed_tools: [Read, Glob, Grep, Skill, Write, Edit, Bash, Agent, AskUserQuestion]
---

/app-docs:generate

Input files: the benchmark repository (copied into files/ as a git repo, including .git)

When the plugin asks you: take its suggestion (its pick of flows, its list of data tables, continue without stored procedure sources), approve every review, and answer agents' questions with "Don't know".
