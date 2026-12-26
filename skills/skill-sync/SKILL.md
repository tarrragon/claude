---
name: skill-sync
description: 'Sync Claude Code skills between local .claude/skills/ and a remote skills repository. Use for: pulling skills from remote, pushing local skills to remote, listing available remote skills.'
metadata:
  version: 1.30.3
---

# skill-sync

Sync Claude Code skills between local `.claude/skills/` and a remote skills repository.

## Terminology: which repository this tool talks to

A project that installs this tool may sync against two different upstream repositories, and calling either one "canonical" makes an instruction about one of them read as an instruction about the other. This has already cost a round trip: an agent authorised to "push to the publish repo, do not push to canonical" read the two names as one repository, judged the two clauses mutually exclusive, and stopped. This document and this tool's code therefore never use "canonical" for the repository below.

| Repository | What it holds | How it syncs | Named here as |
|---|---|---|---|
| `tarrragon/claude-skills` | Published, shareable skills | This tool: `skill-sync push` / `pull` | **publish repo** / 發佈庫 |
| `tarrragon/claude` | A project's whole `.claude/` framework | A separate project-level script, not this tool | framework canonical |

Everything below refers to the publish repo unless it says framework canonical. This tool never touches the framework canonical repository.

**Both repositories carry skills; they differ in granularity and update frequency.** Framework canonical is a whole-tree snapshot: it holds whatever `.claude/` the last pusher had at the moment of that push, and stays frozen there until the next whole-tree push. The publish repo is updated one skill at a time, on every `skill-sync push`. A skill can therefore exist in both, at different versions. When a skill's version did not change after a sync, ask two questions in order: (1) is this skill on this channel at all? (2) is this channel's snapshot older than the change you want? Asking only the first one leads to concluding "not on this channel" and abandoning a channel that has the skill. Neither channel reports that it is behind the other; the low-frequency snapshot is always older on the high-frequency channel's scale.

**A skill directory that exists only in the publish repo is an expected state, not residue.** Framework canonical is one pusher's snapshot, not the union of every project's skills, so the publish repo routinely holds skills that canonical lacks — often skills another project maintains. Do not prune them on that basis. A publish-repo-only file counts as residue only when (a) it once existed in canonical and was deleted there, or (b) it is an extra file inside a skill that both repositories carry under the same name.

## Before you push: resolve direction first

Push is not the first step. The default order is:

1. **Determine direction.** Run `skill-sync pull` with no name for a report across every installed skill, or `skill-sync push <name>` and read its preview without confirming. Either one tells you whether the remote has moved.
2. **If the remote is ahead, pull first.** Pushing over a remote that moved discards whatever moved it, and the push preview cannot tell you what you are about to overwrite — it lists files, not the reasoning behind their contents.
3. **After pulling, check your local-only changes survived.** A pull overwrites the local copy wholesale. Any edit you made locally and never pushed is gone at this point, and nothing announces it: the pull reports files updated, not intent lost. Compare against what you know you changed.
4. **Restore anything the pull overwrote, then push.**

This is a procedure, not a gate: nothing in the tool enforces it, and no step here blocks a push. It is written down because skipping step 3 is the failure that actually happens. A real run of these four steps on `skill-design-guide` pulled 1.11.1, found a local backtick correction that the pull had overwritten, restored it, and pushed 1.11.2 — the operator was not looking for that conflict and did not know it was being tracked separately at the time. The order caught it anyway, which is the argument for following it by default rather than only when a conflict is already suspected.

## Installation

The `skill-sync` command is a cwd-resolving shim installed by the SessionStart `install-skill-clis` step; editing source takes effect immediately, no reinstall needed.

```bash
uv run --no-project .claude/scripts/install-skill-clis.py
```

## Commands

| Command | Description |
|---|---|
| `skill-sync pull` | Compares every installed skill against the remote manifest by content hash and prints what diverges, grouped by direction (`[SHOULD PULL]` / `[SHOULD PUSH]` / `[CONFLICT]` / `[DIVERGED]` / `[SUSPECT REVERT]`, see below), along with the `pull` / `push` command for each. `--force` has no effect on this path. One side effect: for any skill already matching the remote (`up to date`), it re-records `.skill-sync-base` when that marker is missing or stale — this is the only file this path ever writes, and only when local already equals remote |
| `skill-sync pull <name>` | Copy the remote copy of one skill over `.claude/skills/<name>/`. Preview lists each modified file with its added/removed line count, and prints a `[WARNING]` to stderr when a recorded sync base shows local, not remote, moved since the last sync (pulling would overwrite the local-only change). A file that exists only locally is deleted when the publish repo's history shows the remote once had it with exactly the local content (the remote deleted it and you never edited it); the preview lists these under `[DEL]`. "Exactly the local content" means any past version, not only the one you last synced, so a remote file you restored or kept on purpose without editing is also deleted; with `--force` there is no stop, so read the `[DEL]` list. One the remote once had but you edited is kept and listed under `[KEEP]` for you to decide; one the remote never had is kept silently. Telling these apart clones the publish repo's history without file content, only when local-only files exist; if that fails, every local-only file is kept and a `[WARNING]` goes to stderr. Prompts before applying unless `--force`. On success, records the post-pull content hash as this skill's sync base. Refuses with exit code 1, before cloning, when the local skill carries `.skill-sync-override`; `--force` alone does not lift this (see Notes) |
| `skill-sync pull <name> --discard-local` | Pull a skill that carries `.skill-sync-override`, overwriting its local customization. Still prompts; add `--force` to skip the prompt. The marker stays in place |
| `skill-sync push <name>` | Copy one local skill to the remote repo. Preview lists each modified file with its added/removed line count, and prints a `[WARNING]` to stderr when a recorded sync base shows remote, not local, moved since the last sync (pushing would overwrite the remote-only change), or when the version string is unchanged despite content having drifted from the recorded sync base. When the local skill has no recorded sync base of its own (never pushed or pulled through this CLI before), also checks whether local content matches an older, non-latest historical commit of that skill in the publish repo — a `[WARNING]` names the matching commit, since pushing it would overwrite newer publish-repo content with a stale copy the usual base-comparison warning above has no basis to catch (see Notes). Prompts before applying unless `--force`, which for `push` has three effects: skips the confirmation prompt; bypasses the portability gate below; and removes the confirmation stop that would otherwise follow any `[WARNING]` above — the checks still run and still print, `--force` only takes away the reader's forced pause, restated as a summary line and logged to `.claude/hook-logs/skill-sync-divergence-force.jsonl` (see Notes). Files that exist only on the remote are kept; `-m` sets the commit message. Also prints a `[BannedTerm]` report to stderr, reporting only, when a language-constraints.md banned term (規則 2 — e.g. `文檔`/`代碼`/`默認`) shows up on a line the push actually adds or changes in a `.md` file — an existing line the push leaves untouched never triggers this, so pre-existing debt elsewhere in the same file is not re-reported on every unrelated push. On success, records the local content hash as this skill's sync base |
| `skill-sync push <name> --prune` | Push, and delete files that exist only on the remote. Use after deleting or renaming files locally, otherwise the removal never reaches other consumers |
| `skill-sync list` | List the remote repo's top-level entries with the first line of each `SKILL.md`. Non-skill entries at the root (`README.md`, `versions.json`) appear too, with an empty description |

How direction is resolved from the recorded sync base (three points instead of two), why `[SHOULD PULL]` is not proof of a forward move, and what the history walks cost: `references/sync-base-and-direction.md`.

## Report categories and non-interactive use

`skill-sync pull` (no name) sorts every installed skill into one of these groups. The handling column is the default; a project can narrow it (for example, a project that keeps some skills deliberately unpublished).

| Group | Meaning | Default handling |
|---|---|---|
| `[SKIP]` … no remote entry at all | the skill was never recorded in the remote `versions.json` | confirm whether the remote should have it; push it, or document why it stays local |
| `[SKIP]` … remote entry but no hash data yet | the remote `versions.json` predates content hashes for this skill | nothing; the next push of any skill regenerates the manifest |
| `[OVERRIDE]` | a `.skill-sync-override` marker declares the local copy a deliberate fork | skipped from the divergence check by design; `pull <name>` refuses it unless given `--discard-local` |
| `[SHOULD PULL]` | local unchanged since the last sync, remote moved | read the incoming change in the `pull <name>` preview, then pull |
| `[SUSPECT REVERT]` | a `[SHOULD PULL]` whose remote content matches an older commit of that skill | do not pull; find out who pushed the old copy and restore the newer one |
| `[SHOULD PUSH]` | remote unchanged since the last sync, local moved | push |
| `[SHOULD PUSH --PRUNE]` | the remote only differs by files deleted locally on purpose | push with `--prune`; pulling would restore the deleted files |
| `[CONFLICT]` | both sides moved since the last sync | compare section by section, merge, then push the merged copy |
| `[DIVERGED]` | content differs and there is no sync base to tell direction | compare both sides' history (`git log` of the remote clone for that path vs. the local repo) to decide which is newer, then pull or push |
| up to date | content hashes match | nothing |

When a `push <name>` preview prints a `[WARNING]`, do not apply it. What each one means and the default handling:

| Warning begins with | Meaning | Default handling |
|---|---|---|
| `Sync base shows both sides changed independently` | local and remote both moved since the last sync; pushing discards the remote change | read what remote changed in the `pull <name>` preview, merge section by section, push the merged copy |
| `Sync base suggests this skill has only moved the other way` | only remote moved since the last sync | run `pull <name>` instead |
| `Content changed since last sync … but version is still X` | content changed, version did not | bump the version, then push |
| `Local content matches an older historical version` | the local copy equals an older commit of this skill in the publish repo; pushing would overwrite newer content with it | `pull <name>` first to see the current remote copy, then decide |
| `--force ignored N direction warning(s)` | printed after a forced push succeeded; the warnings above it were not stopped on | read those warnings and confirm the push did not overwrite someone else's change |
| `pruned N file(s) but preview promised M` | `--prune` deleted a different number of files than the preview listed; printed after the prune is applied, so it never shows up in an `echo n` preview | compare the remote clone against the preview before pushing again |

Despite reporting only, this path is not read-only: it re-records `.skill-sync-base` for up-to-date skills whose marker is missing or stale (see Notes).

**Non-interactive callers** (an agent's shell, CI): the `[y/N]` prompt of `pull <name>` and `push` reads stdin, and end-of-file counts as N — the command prints `Aborted. No changes applied.` to stderr, changes nothing, and exits with code 1. Any answer other than `y`, end-of-file, and Ctrl-C all exit 1, so the exit code tells a caller whether changes were applied: 0 means applied (or nothing to apply), non-zero means not applied. There is no `--dry-run`; run the command twice instead. `echo n | skill-sync push <name> -m "..."` prints the full preview (file list, every `[WARNING]`, any `[Portability]` or `[BannedTerm]` report) and aborts with exit code 1, which is the expected result of a preview, not a failure; read the preview, and only if nothing in it calls for a stop, run `echo y | skill-sync push <name> -m "..."`. Push has a single `[y/N]` stop, after all warnings have printed. Two cases print no full preview: a skill that declares `metadata.portable: true` and carries consumer-specific references aborts at the portability gate before the file list (the `[Portability]` list is what to read), and a push with no changes prints `No changes to push.` — that path still re-records `.skill-sync-base`. `--force ignored N direction warning(s)` appears only after a forced push succeeds, so it never shows up in an `echo n` preview.

## Configuration

| Environment Variable | Default | Description |
|---|---|---|
| `SKILL_SYNC_REPO` | `https://github.com/tarrragon/claude-skills.git` | Remote skills repository URL |

## Notes

| Topic | Read |
|---|---|
| `EXCLUDE_DIRS`, the reserved `project-integration` name, `.skill-sync-ignore`, opt-in deletion, `.skill-sync-override` | `references/exclusions-and-markers.md` |
| Portability gate, what `metadata.portable: true` guarantees, `push --force`'s effects and force-logs, `[BannedTerm]` scan | `references/push-gates.md` |
| Sync base storage and direction rules, `push`'s no-marker revert check, `[SUSPECT REVERT]` cost | `references/sync-base-and-direction.md` |

- A "modified" file's line in either preview reads `~ path/to/file  (+A/-R lines)`, or `(binary or unreadable content)` when either side can't be decoded as UTF-8 text. The count comes from an actual line-by-line diff, not a total-line-count subtraction — two files with the same line count can still be a complete rewrite of one another, and only the real diff catches that
- Consumers outside this CLI should call `sync_status_report(skills_dir)` rather than assembling the pipeline from its parts; re-deriving the fetch also re-derives which repo it points at
- `sync_status_report` and `_classify_sync_status` accept an optional `excluded_skills` iterable. This module has no concept of a project-level "private" policy and never reads one on its own — a caller that has one (e.g. a `sync-skills.yaml` `private:` list) supplies the names here so they land in the `excluded_by_policy` category instead of `skipped_remote_missing`. **Boundary**: `skill-sync pull` (no name, `cmd_pull_all`) is a standalone CLI path that does not call into any consumer's config file, so it never passes `excluded_skills` and does not benefit from this — that path stays zero-dependency by design
- This tool has zero framework dependencies and works in any project

---

版本紀錄在同目錄的 `CHANGELOG.md`。
