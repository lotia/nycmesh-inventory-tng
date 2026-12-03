---
name: batch
description: Use when running a batch of beads end to end in this repository, as the agent coordinating it or as one of its stages. Covers the batch's own workspace (jj or git) and compose stack, the stage brief and its template, the stages as fresh agents and their handoffs, the review tools reading a diff, the checks, the check-in before the push, and the teardown after it.
---

# Running a batch

AGENTS.md says what a batch must do: rule 13 (batch beads, order, labels,
check-ins), rule 5 (review, then simplify, before a push) and rule 15 (CI
watched after it). This skill says how a batch is run. Where they differ,
AGENTS.md wins.

Two roles:

- **The coordinator** is the agent working with the person. It sets up the
  workspace, writes the brief, starts each stage, checks in with the
  person, pushes and tears down.
- **A stage** is a fresh agent the coordinator starts for one piece of
  work. It reads the brief and its bead, does that piece, writes its
  handoff and stops. It never pushes.

## jj or git

The commands below are jj's. In a clone without a `.jj` folder, use git
instead, never jj (AGENTS rule 1):

| Step | jj | git |
| --- | --- | --- |
| Fetch | `jj git fetch` | `git fetch` |
| Clone is on `main` | `jj log -r 'main & ::@'` lists `main` | `git merge-base --is-ancestor origin/main HEAD` exits 0 |
| Make the workspace | `jj workspace add --name <batch-name> -r main <workspace-path>` | `git worktree add -b <batch-name> <workspace-path> origin/main` |
| One issue's diff | `jj diff --git -r <change>` | `git show <commit>` |
| The batch's diff | `jj diff --git -r 'main..@'` | `git diff origin/main...HEAD` |
| History | `jj log`, `jj file annotate` | `git log`, `git blame` |
| Describe a change | `jj describe` | `git commit` |
| Push | `jj bookmark set main -r <change>`, `jj git push` | `git push origin HEAD:main` |
| Remove the workspace | `jj workspace forget <batch-name>`, delete its folder | `git worktree remove <workspace-path>`, `git branch -D <batch-name>` |

## 1. Before the work starts

- The main clone is on the current `main`: fetch, then check it is on
  `main` (both in the table above). If it isn't, the
  AGENTS.md and skills checked out there may be stale: tell the person,
  and move their change onto `main` only if they say so. Read AGENTS.md
  and this skill again once the clone is current.
- Every decision the batch needs from the person is answered and recorded
  on its bead (AGENTS rule 18). A bead still labelled `needs-decision`
  does not start.
- Claim the batch as rule 13 says.

## 2. A workspace with its own stack

A batch works in a workspace of its own (a jj workspace, or a git
worktree), never in the main clone, so the person's working copy and
development database stay as they are.

1. Make it from `main`, in a folder outside the clone (the table above).
2. In the workspace, run `mise run setup` before any test. It writes the
   workspace's `.env`, which names a compose stack of its own
   ([CONTRIBUTING, Local settings](../../../CONTRIBUTING.md#local-settings)).
3. Check `grep COMPOSE_PROJECT_NAME .env`: it must not name the main
   clone's stack (the one the main clone's `.env` names, or else
   `compose.yaml`'s `name`), or tests and compose run against the
   person's stack.

Logs, diffs and briefs go in a scratch folder outside the clone, never in
the workspace's files.

## 3. The stage brief

The coordinator writes one brief per batch in the scratch folder, from
the template below, and gives every stage its path; keep every safety
rule in it. A stage's own instructions add its bead, its stage, and the
person's decisions it must follow.

## 4. The stages

Each issue goes through three stages, each a fresh agent:

1. **Implement.** Make the change, with focused tests for it, as one jj
   change or git commit, described per
   [CONTRIBUTING, Working on an issue](../../../CONTRIBUTING.md#working-on-an-issue).
2. **Review and fix.** Review the change for bugs (rule 5), fix what is
   found, and run the focused tests again.
3. **Simplify and fix.** Simplify the change, fix what that finds, then
   run `mise run check` in full and end the change's description with
   its result.

Once every issue is through, two more stages take the whole batch's diff:
a batch review and fix, then a batch simplify and fix, which ends with
`mise run check` in full. Their handoffs go in the batch bead's notes.
Each browser suite then runs twice in all, one suite at a time. That full
check is the first run of `mise run check-browser`, so run it once more,
then `mise run test-browser-webkit` twice.

An investigation batch has its own stages instead (rule 13).

Review and simplify stages hand their tool a diff file, and
every stage appends a handoff to its bead's notes, both as the brief
says. The next stage reads the handoffs before it starts. If a stage had
to review by hand, the coordinator tells the person at the check-in
(rule 5).

### Manual tests

A bead asking the person to test by hand names every page, button and
tap, in order, and says how to set up each part. It names nothing
internal: no functions, tables or settings.

## 5. Check-in, push, CI

Push only after the person's check-in (rule 15). At it, say
what the batch changed, what the checks showed, and what is still open
(rule 13). Push as CONTRIBUTING says, from the workspace, then watch CI as
rule 15 says.

## 6. Teardown, after the push

In the workspace:

1. Check that `grep COMPOSE_PROJECT_NAME .env` names the batch's own
   stack, never the main clone's.
2. `mise run compose -- --profile webkit down --volumes`.
3. Remove the workspace (the table above).
4. In the main clone, `mise run list-stale-stacks`. If it lists the
   batch's stack, a profile the teardown did not name left something:
   `mise run remove-stale-stacks` removes it.

Only the coordinator's teardown runs `down --volumes`. A stage never does,
and nothing ever runs it on the main clone's stack (rule 17).

## The stage-brief template

Fill in each `<placeholder>`; where one offers `a | b`, keep the one
for the clone's version control. Cut a line that does not apply.

````markdown
# Batch <n> brief (<batch-bead>)

You are one stage of a batch. Read this whole brief, then
`bd show <batch-bead>` and the bead your stage names (its description,
notes and comments).

Issues, in order:

1. <bead>: <one line on what it is>.
2. <bead>: <one line>.

## Where to work

- Workspace (<a jj workspace | a git worktree> of its own):
  `<workspace-path>`, starting from main <change-or-commit-id>. Work only
  there.
- Scratch folder for logs, diffs, traces: `<scratch-path>`. Name files
  `b<n>-...`.
- Its compose stack is `<stack-name>` (`mise run setup` already ran).
  Check `grep COMPOSE_PROJECT_NAME .env` in the workspace before running
  tests.

## Safety rules (all stages)

- **Path rule:** every file write and every shell redirect uses an
  absolute path inside the workspace or the scratch folder. Never write
  anything under `<main-clone-path>`. Never redirect `jj file show` or
  `git show` output to a repository path.
- <jj only, never git | git only, never jj>, read-only commands included.
  Run it from inside the workspace.
- No push, no moving `main`. The coordinator pushes.
- Never touch the main clone's stack (`<main-stack-name>`) or any other
  workspace's stack. Never `down --volumes`. Compose only via
  `mise run compose -- ...`.
- Run one browser suite at a time.
- Follow AGENTS.md and CONTRIBUTING.md in the workspace.
- Track nothing outside beads. Don't close beads; the coordinator does.

## The review tools read the diff from a file

Review and simplify stages: write the change's diff
(<`jj diff --git -r <change>` | `git show <commit>`>, run in the
workspace) to a file in the scratch folder and hand that file to the
review tool. <In a jj clone: tell it never to run git; history comes from
`jj log` and `jj file annotate`.> Say in your handoff whether the tool
worked; if it
can't, review by hand and say so plainly.

## Handoff

Append your handoff to your bead's notes, or the batch bead's for a
batch-level stage (`bd update <bead> --append-notes`), headed
`## Stage: <name>`, in short headed sections, one point per bullet:

- decisions taken, and alternatives rejected;
- known limits;
- findings, and what was done with each: fixed, filed, or not fixed and
  why;
- proofs run: commands, results, log paths.

A decision the person makes is a `bd comments add` naming who decided
(AGENTS rule 18). Describe a code change (<`jj describe` | `git commit`>)
as CONTRIBUTING's "Working on an issue" says.

## CI's conditions (for proofs)

A proof that a check passes as it does in CI runs it as
`.github/workflows/ci.yml` does. For the browser tests: every browser in
one `npx playwright test`, WebKit in its container (as
`mise run test-browser-webkit` starts it), pinned with `taskset` to as
many CPUs as CI's runner has, with the workers Playwright picks for them:
<the exact command for this batch>.

## The person's decisions

- <decision, who made it, and the bead whose comment records it>.
````
