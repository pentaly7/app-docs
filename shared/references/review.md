# Review

For the two reviewers: goldfish-reviewer (full flows, the data guide) and section-reviewer (everything else). A script chose your sections.

## What you read

Only these, in this order. Anything else costs tokens without finding more:
1. The reading list in your prompt.
2. The plan your prompt names: one entry per section, with its `file` and `lines` in the guide, its code, and its diagram specs.
3. Those lines of the guides (Read with `offset` and `limit`).
4. In the facts file, only the entries your sections show: `flow_details.<flow-id>` and `flows.<flow-id>` for a flow, else the part named after the section (`config`, `storage`, `logs`, `alerts`, `data`, …). Every table and list in both guides is rendered from it, so reviewing it reviews them, the User Guide's Indonesian `id` fields included. `docgen:render` blocks in the guides hold the same text: skip them.

The rest of the User Guide isn't in your plan: it mirrors the Dev Guide, and a script compares the two guides' facts.

## Review

Work section by section. `code` (for a flow) and `files` say where to start in the code: `code.steps` are the functions behind the flow's entry in call order, from a script that can miss a call or list one too many. Read those line ranges, not whole files, and follow the code where it leads you.

**Accuracy (both docs)**
- Is each step of each flow what the code actually does, in that order? Read the code, don't trust the prose.
- Dev guide: open a sample of the `path:line` references (at least one per flow section). Do they point at the code the sentence describes?
- Are there branches, errors, side effects (writes, events, external calls) or config keys the code has but the doc misses? Misses that matter to the reader are findings. Exhaustive trivia isn't.
- Are Unverified marks really unresolvable? If you can resolve one from the code, that's a finding with the answer.
- Is anything presented as fact that the repo can't support (production URLs, log locations, SLAs)?
- Any secret value, or any file path or line number in the User Guide sections you read?
- Troubleshooting, log index, alerts: is each check something an operator can actually do, and does the code back it (the log message exists, the alert rule exists in the repo, the symptom follows from the code)?

- Short sections (`level: "short"`) have no diagrams by design. Check their steps, errors and side effects. Missing detail is a finding only when a reader would act wrongly.
- Similar flows (`similar` in the plan): open the code of at least one per group. A flow whose steps or error exits differ from the lead's, and whose row in the "same steps" table doesn't say so, is a `high` accuracy finding.
- A flow that moves money, calls another system or makes a change that can't be reversed, while its `effects` in the app state don't say so, is a `high` finding. A risky flow with the right `effects` and a short section isn't: the limit or the dev decided that.

**Audience fit**
- Dev guide: could a new developer find where to change behavior X using only this doc? Is it concise, with no filler and no restating?
- User Guide: could an operator who never reads code go from a symptom ("payments stuck in PENDING") to what to check? Does every error branch in the flowchart have a `flow_details` error entry with an `id` cause and check? Is each check actionable, never just "hubungi developer"? (Tone isn't your job here. The humanizer runs after you.)
- For each flow with `level: "full"`, compare the **flowchart against the code**: list the branches the code can take (error exits, retries, timeouts, flags, fallbacks) and check each one is drawn, labelled with its condition, and ends at a terminal. A missing branch is a `high` accuracy finding. Check the sequence diagram's order and participants too.
- **Sequence stories (Dev Guide):** does every arrow in the diagram have its line, in order? Do the inline code references point at the code that does what the line says (open at least one per phase)?
- A `state-machine/…` section: check the machine against the code (state-machines.md). Grep every write to its field (assignments, `UPDATE … SET`, library calls, cron jobs, other apps' consumers). A write with no matching transition is a `high` accuracy finding. So is a transition the code can't make. Check that inferred state names carry an Unverified mark in the dev doc, and that the facts or the User Guide's state section say what to check when a record is stuck in each non-final state.
- Do diagrams carry the detail in diagrams §7 (method and path, columns, payload fields, timeouts with keys)? Read each diagram from its spec (`specs`): nodes, edges and messages with their labels, a tenth of the size of the drawing. A script draws it and checks the layout, so layout, colors and overlaps are never findings. No spec exists (the path ends in `.drawio.svg`, or the diagram is a Mermaid block in the guide): read the labels there.

**Data guide** (`op:data-guide` is in your list). Read conventions §13, the facts file's `data`, the User Guide's data-guide section, and the code each table's `files` cover. An operator runs this SQL on production without approval: every wrong statement is `high`.
- Each table is master or config data, not a table the app writes itself.
- Keys: the `key` columns are what the DDL or the code uses to identify one row. Every modify, delete and deactivate targets one row by them.
- Each `change` does what its title says and nothing more; each `rollback` undoes exactly it; each `check` and `verify` would show a problem.
- Insert sets every column the code needs (NOT NULL in the DDL, read without a null check in the code), with the key made the way `new_id` says.
- Delete: the check counts every `referenced_by` row, and no table that references it is missing.
- `refresh`: the app really picks the change up that way (startup load, cache TTL with its key, reload endpoint).
- Value meanings match the code's constants; types match the DDL or are marked assumed.
- No secret column with a value; no card or account number unmasked.

Skip pure style preferences. Every finding must name something a reader would get wrong or be unable to do.

## Output

Write JSON to the path in your prompt, `"findings": []` when there is nothing to report:

```json
{
  "app_id": "payment-api",
  "findings": [
    {
      "id": "F1",
      "severity": "high",
      "lens": "accuracy",
      "doc": "dev",
      "target": "doc",
      "section": "app-flow/create-payment",
      "problem": "Step 3 says the charge happens after the DB commit; code charges inside the transaction.",
      "evidence": "services/payment-api/internal/service/payment.go:61-74",
      "fix": "Reorder steps 2–3 and note that a gateway timeout rolls back the payment row."
    }
  ]
}
```

- `severity`: `high` (a reader would act wrongly: it is checked again after the fix, and published with a warning when it stays, so keep it for errors that matter), `medium` (a reader would be slowed or confused), `low` (minor gap).
- `lens`: `accuracy` | `audience`. `doc`: `dev` | `op` | `both`.
- `target`: `doc` when the markdown prose must change, `facts` when the fix is in the facts file (any rendered table or list); then name the facts path in `section`, e.g. `facts:flow_details.create-payment.errors[1]`. In the data guide always name the table, and the change when only one is wrong: `facts:data.tables[0].ops.delete`. SQL of a wrong change that nobody could correct isn't published, and without a name that is all of it.
- `evidence`: the `path:start-end` that proves it, inside the repo or in installed library source (Go: `go env GOMODCACHE`; Java: `~/.m2/repository`; Node: `node_modules`; PHP: `vendor`). A claim you can't check anywhere is a finding of its own ("needs an Unverified mark"), not a correction. The fixer reads only these lines unless you add `"wide": true` (a missing branch or flow that needs more of the code).
- Make the fix concrete enough that someone else can apply it without re-investigating.

Return one line: the number of findings by severity.
