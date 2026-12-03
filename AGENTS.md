# AGENTS.md

Instructions for AI coding agents, whatever the harness. For what the project
is, read [README.md](README.md).

Ways of working for agents live here, worded for any harness. A harness's
own memory may point at a rule here but never holds one. Guidance for people
and agents alike goes in [CONTRIBUTING.md](CONTRIBUTING.md).

## Rules

1. **Use the clone's version control.** In a clone with a `.jj` directory,
   use `jj`, never `git`, read-only commands included: `jj st`, `jj diff`
   and `jj log`. Otherwise use `git`, and ask before running
   `jj git init --colocate`. How to work with either and with beads is in
   [CONTRIBUTING.md](CONTRIBUTING.md#version-control-and-issues); follow it
   as written.
2. **Track work in beads (`bd`)**, not in TODO lists or a harness's own task
   tool. Run `bd prime` if beads context is missing. Label every bead you
   file: run `bd label list-all` first and reuse a label that fits before
   making a new one. Label a bead `needs-decision` whenever it waits on the
   person, and remove the label once they answer. Work on such a
   bead starts only after they answer. A bug only requests at
   once can cause is labelled `race` and is P1, ahead of features.
3. **Never implement cryptography.** No hashing, encryption, signing, key
   derivation, MAC or random-number algorithm written by hand, however
   small, and none copied in. Always call an established library or a
   platform API (Web Crypto, `hashlib`, `secrets`, `cryptography`), or a thin
   wrapper that only arranges its public calls. If none does what is needed,
   stop and say so. Do not prototype it.
4. **Run the checks before closing an issue that changed code.** See
   [Running the checks](CONTRIBUTING.md#running-the-checks).
5. **Review, then simplify, before pushing code.** First a review for bugs,
   then fix what it finds. Then a simplification pass, then fix again. Push
   only after both. In Claude Code, run `/code-review` and then `/simplify`
   yourself. In a jj clone, hand each the change's `jj diff --git` written to
   a file and tell it not to run git. In another harness, use its
   equivalents, or ask the person.
   Then check and push as [Working on an issue](CONTRIBUTING.md#working-on-an-issue)
   says, every time.
6. **Code you write logs what it does**, at the right level. Log ids, not
   names, emails, free text, request bodies or database error messages; never
   secrets. The table in [Logging](CONTRIBUTING.md#logging) is the rule.
7. **Code you write is measured where it matters.** When you add something a
   volunteer does (a save, a move, a scan), add an `inventory.*` counter or
   histogram, named and given units per OpenTelemetry's conventions, with a
   test that reads it. Metric attributes take values from a fixed list in
   code: never names, ids, addresses or free text. Don't add spans (0006).
8. **Keep documentation short, clear and current.** Follow
   [Documentation](CONTRIBUTING.md#documentation). In short: docs for people
   describe only what the current code needs, history goes in a decision
   record, docs point at a setting or command rather than copy its value,
   and a change that alters what a doc says updates that doc in the same
   change, without being asked. Change an existing doc rather than
   adding one, and add a new file only when an issue asks for it.
9. **Lint every Markdown file you write or change, and fix everything it
   finds:** `mise run check-markdown`. Never disable, relax or work around
   a rule (config, inline comments, ignores) without asking the person
   first. The ignores in `.markdownlint-cli2.jsonc` leave out only files
   tools write.
10. **Development workflows are mise tasks**, in `mise.toml` or as scripts
    in `mise-tasks/`, each with a description, so `mise tasks` lists it
    with what it does. Compose runs through `mise run compose --`, never a
    runtime's own compose command.
    `backend/tests/codebase/test_contributing.py` enforces both.
11. **Never refer to an artifact** (a claude.ai artifact link, its id, or
    words like "the questions page") in beads, docs, decision records or
    code comments, unless the person asks. Artifacts are tools to guide the
    work, deleted when it is done. Write the decision itself, in words, with
    who decided and when, not as a choice's letter or a question's code.
    `backend/tests/codebase/test_artifact_links.py` refuses artifact links
    and such citations in the clone's files.
12. **Every file and module is clearly named and does one thing.** Its
    name says what it holds: a reader can guess the functions and classes
    inside from the name, and nothing inside surprises them. When a module
    grows a second job, split it into files named for each job rather than
    widening the name. This is a judgement, not a check. Where code goes,
    and how files and tests are named, is in
    `docs/decisions/0023-code-laid-out-by-feature.md`.
13. **Work goes in batches, each with a bead of its own.** The batch bead
    says the order of its issues and anything else the batch needs, and
    each issue blocks it (`bd dep add <batch> <issue>`). Every batch bead
    is labelled `batch`, so `bd list --label batch` finds them all.
    - **Planning a batch:** every open P1 bead not already in a batch goes
      first in it, flaky-test fixes first
      (`bd list --status open --priority 1`).
    - **The next batch** is the one bead labelled `do-next`. Only one
      bead ever carries it: move the label, never add a second. It moves
      on when that batch starts (below); otherwise a planned batch gets
      it only once the person agrees it comes next.
    - **Starting a batch** claims it (`bd update <batch> --claim`).
      Starting the `do-next` one also moves the label to the batch
      waiting on it, listed under BLOCKS in `bd show <batch>`: add
      `--remove-label do-next` to the claim, then
      `bd update <next> --add-label do-next` (Ali, 2026-11-30). With
      none waiting, tell the person at the next check-in and ask them to
      plan one; with several, ask which comes next. Claim each issue as
      its work starts (`bd update <issue> --claim`).
    - **After a restart**, `bd list --status in_progress` shows the batch
      under way and its issues being worked. With none,
      `bd list --label do-next` shows what comes next.
    - **A P1 bug found while working a batch:** one the batch's own
      changes cause is fixed in that batch, before it is pushed. One that
      was there already, or is unrelated, goes first in the `do-next`
      batch: add it to that bead, put it at the front of its order, and
      tell the person at the next check-in. With no `do-next` batch, it
      leads the next one planned. A P0 bug: stop and ask whether the
      current batch takes it before it is pushed.
    - **A batch of one** is still a batch: a P1 worked on its own gets a
      bead of its own, so the restart check, stages and check-in stay
      the same.
    - **Order between batches** is dependencies between their beads
      (`bd dep add <later> <earlier>`); `do-next` marks only the one to
      start next.
    - **Inserting a batch** ahead of the `do-next` one, once the person
      agrees it goes first: move the label to it, make the displaced
      batch wait on it (`bd dep add <displaced> <inserted>`), and record
      on the displaced batch what was put ahead of it and who decided, as
      rule 18 says. Its plan stays as it was.
    - **An urgent batch while one is in progress:** ask whether to
      finish and push the current batch first or pause it. A paused
      batch stays in progress and waits on the urgent one
      (`bd dep add <paused> <urgent>`), so `bd show` says why it waits.
      A red `main` the last push caused needs no asking (rule 15).
    - **An investigation batch** has its own stages: investigate,
      review the findings, report to the person, file beads for what
      it found. Nothing is simplified or pushed; it closes once the
      person has the report and the beads are filed.
    - **Check-ins:** every progress update ends with one line, "Still
      open for you: …", naming each decision waiting on the person in a
      few words; each has a `needs-decision` bead (rule 2).
    - **The batch bead closes** once its issues are closed and pushed,
      and CI has passed on the push (rule 15).
14. **Write beads so a maintainer can follow them.** Every bead, note and
    handoff must make clear what issue it tracks and give enough context to
    act on it. Open with a short summary of the problem or task and why it
    matters, with a concrete example where it helps. Then lay it out for
    reading: short headed sections or numbered steps, one point per bullet.
    No long run-on paragraphs, and no "(1) … (2) …" lists inside a
    sentence. Name functions, files (file:line) and tables where relevant,
    but say what each does or why it matters, so the reader needn't open
    the code to follow the issue.
15. **After a push, CI is watched, not waited on.** Nothing is pushed
    without the person's check-in, except a fix forward for a red `main`
    (below). Watch the push's CI
    run without blocking on it (`gh run watch <run> --exit-status` in the
    background, or the harness's equivalent), and start the next batch
    meanwhile. When the run ends:
    - **Green:** close the pushed batch's beads, and tell the person how
      long its jobs took.
    - **Red, caused by the push** (the failing check fails locally on the
      pushed commit too): a P1 bug, P0 if it harms data. Fix it forward
      at once as a batch of one, ahead of any batch in progress, without
      asking (Ali, 2026-11-25): the stage under way finishes, then the fix
      gets its own stages and is pushed alone. Tell the person at the next
      check-in.
    - **Red, flaky** (it passes locally and on one re-run of the job): file
      a P1 bead for the flaky test, first in the `do-next` batch (rule 13).
    - **Red, from CI itself** (setup, network, the runner): re-run the job
      once and tell the person.
    - **While `main` is red,** push nothing else. The next batch may go on
      building; its push waits for green.
16. **A fix to a pattern covers every place the pattern is.** A pattern is
    anything written the same way in more than one place, such as a box
    showing its unit after it, a form marking refused boxes invalid, or a
    script re-checking on Back. A bead that applies a rule or fixes one
    such place is about the pattern, not the place it was seen
    (Ali, 2026-11-26).
    - **Filing or planning:** search the code for every instance and list
      them all in the bead, with file:line.
    - **Implementing:** confirm the list is complete before starting, and
      add any instance it missed.
    - **Reviewing:** search for instances the diff left out. One it left
      out is a gap in this change, fixed in the same batch even when the
      batch's scope is closed, not filed as an older bug for rule 13's
      next batch.
    - **Where code can hold the pattern once** (a shared macro or helper),
      prefer that, with a codebase test that fails on a copy written by
      hand.
17. **Never wipe the person's development database.** No `down --volumes`
    and no `reset-dev-database` without asking, even after editing a
    migration: the tests build their own databases. Tell the person to run
    `mise run reset-dev-database` and `mise run seed` when it suits them.
    That database is the main clone's stack. A batch workspace's own
    stack is not the person's: its volumes are dropped at teardown, once
    the batch is pushed, as the [batch skill](.agents/skills/batch/SKILL.md)
    says.
18. **Record a person's decision on a bead as a comment** naming who
    decided (`bd comments add <bead> "Ali decided: …"`). Don't type the
    date: the comment's stamp is the date. When quoting a decision back,
    give that date in the person's time zone. Batch handoffs stay in the
    bead's notes, and older notes keep the dates written in them.

## More guidance

Agent-only guidance lives in [`.agents/`](.agents/). Load it only when the
task needs it.

| Working on | Read |
| --- | --- |
| beads commands in depth | `.agents/skills/beads/SKILL.md` |
| running a batch: workspace, stages, stage brief, teardown | `.agents/skills/batch/SKILL.md` |
| where code goes, and which way imports go | `docs/decisions/0023-code-laid-out-by-feature.md` |
