---
tags: [app-docs, fsm]
max_turns: 250
timeout_seconds: 5400
allowed_tools: [Read, Glob, Grep, Skill, Write, Edit, Bash, Agent, AskUserQuestion]
---

/app-docs:generate drawio fsm

Input files: the repository whose logic is a state machine (copied into files/ as a git repo, including .git)

When the plugin asks you: take its suggestion (its pick of flows, its list of data tables, continue without stored procedure sources), approve every review, and answer agents' questions with "Don't know".
