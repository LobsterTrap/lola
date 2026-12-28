# ADR: CLI Verb Conventions

**Status**: Proposed
**Date**: 2026-08-25
**Last Updated**: 2026-12-28
**Authors**: trevor-vaughan
**Reviewers**:

----
> 🦾 Written with LLM assistance [claude-opus-5]
> 💪 Reviewed by a human before submission
----

## Context

The context below describes the Python CLI. The decision describes the Go CLI
that replaces it; `lola help --all` prints its whole command tree.

Lola's users arrive from other package managers and type what those managers
taught them. Issue #137 asks for `list` and `remove` alongside `ls` and `rm`.
Issue #157 asks for `ls` to be the default under `lola mod`. Both are the same
request: the command someone already knows should work.

Whether that request is worth honouring can be settled with evidence rather than
taste. Running each verb with `--help` against dnf 4.20.0, npm 11.9.0,
pip 23.3.2, cargo 1.96.1 and gem 3.6.9:

|       | `install` | `uninstall` | `remove` | `rm` | `erase` | `add` |
|-------|-----------|-------------|----------|------|---------|-------|
| dnf   | yes       | **no**      | yes      | yes  | yes     | no    |
| npm   | yes       | yes         | yes      | yes  | no      | yes   |
| pip   | yes       | yes         | **no**   | no   | no      | no    |
| cargo | yes       | yes         | yes      | yes  | no      | yes   |
| gem   | yes       | yes         | **no**   | no   | no      | no    |

|       | `list` | `ls` | `info` | `show` | `search` | `update` | `upgrade` |
|-------|--------|------|--------|--------|----------|----------|-----------|
| dnf   | yes    | yes  | yes    | no     | yes      | yes      | yes       |
| npm   | yes    | yes  | yes    | yes    | yes      | yes      | yes       |
| pip   | yes    | no   | **no** | yes    | yes      | no       | no        |
| cargo | **no** | no   | yes    | no     | yes      | yes      | no        |
| gem   | yes    | no   | yes    | no     | yes      | yes      | no        |

`install` and `search` are the only verbs all five agree on. Every other
operation is spelled differently depending on where the user came from, so any
single choice is wrong for a large share of them.

Lola sits on that fault line. It uses `uninstall`, which is the one removal verb
dnf does not have, while `dev-guide/architecture.md` opens by comparing Lola to
DNF.

The spellings also disagree inside Lola. `lola market ls` and `lola mod ls` use
the short form; `lola list` uses the long one. Same operation, two spellings,
depending on depth.

## Decision

The Go CLI keeps few operations and accepts many spellings of them. The
canonical name is the verb most surveyed package managers support, the other
spellings are stable aliases, and an ambiguous removal is refused with a hint.
Commands also share the conventions in §6: scope, confirmation, consent,
machine output and error hints.

### 1. The command set stays small; the accepted names do not

The size of the CLI is managed by keeping few *operations*, not few *names*. An
alias adds a spelling, not a concept, and costs the reader nothing because they
never see the ones they did not type. npm accepts `install`, `add`,
`uninstall`, `remove` and `rm` across two operations.

Where the number of commands does grow, it is managed with command groups (from
Cobra, the Go CLI's command-line library) rather than by refusing useful
commands.

### 2. Canonical names follow the evidence

Where managers disagree, the canonical name is the one with the widest support
in the table above, and the others become aliases:

| Operation | Canonical   | Aliases                                  |
|-----------|-------------|------------------------------------------|
| Install   | `install`   | `add`                                    |
| Remove    | `uninstall` | `remove`, `rm`, `erase`, `delete`, `del` |
| List      | `list`      | `ls`                                     |
| Describe  | `info`      | `show`, `view` (top level only)          |
| Search    | `search`    | `find`                                   |
| Update    | `update`    | `upgrade`                                |

`uninstall` beats `remove` four managers to three, so it is canonical although
dnf lacks it. `add` is an alias of `install`, so `lola add <source>` installs;
`lola cache add` only caches.

`list` beats `ls` four managers to two, so `list` is canonical at every level:
`lola market list` and `lola cache list`, with `ls` accepted by both.

`info` beats `show` four to two, so `lola info`, which describes a module, is
canonical, with `show` and `view` as its aliases. Inside a group the describing
verb is `show`: `lola market show`, `lola profile show` (a profile is a named
set of module entries) and `lola trash show` (the trash holds files lola moved
aside instead of deleting). There `info` and `view` are not accepted, and `lola
cache` has no describing verb, because `lola info` covers cached modules. The
full alias table is in the [design
document](../dev-guide/design/cli-verb-conventions.md#alias-table).

Aliases are **additive and stable**. An alias is never repurposed and never
collides with a sibling command, and documentation and JSON use the canonical
name.

### 3. `upgrade` is an alias of `update`

`lola update` moves installed modules to the version their sources hold now. It
then renders them, that is, writes their files for each assistant. It installs
and removes no module; files a new version no longer ships are listed and
confirmed before they are deleted. A ref fetched within the `cache_fresh_for`
setting of `config.yaml` (one day by default) is served from the cache, and
`--fetch` fetches regardless. There is no
`render` command: `lola sync`, which makes a scope match its manifest (the list
of modules it should have), renders at the installed versions.

Users read `update` as update-from-source, and a command that fetches is what
dnf and npm also call `upgrade`. The apt split (apt is not in the survey
above), where `update` only refreshes an index, has its own command here: `lola
market update` refreshes marketplace catalogs. `upgrade` is also accepted by
`lola market update` and `lola profile update`. `lola cache update`, which
re-fetches into the cache and leaves installed modules alone, has no alias.

`update` is the one recorded exception to "never repurpose an alias". Before
the Go CLI's first release, a command named `render` rewrote assistant files
from the installed versions, and `update` was its alias. `render` was then
removed and `update` became a command of its own, which fetches. Python lola
never had `render`, but `update` changes for its users too: there
`lola update` regenerated assistant files from `.lola/modules/` without
fetching. No Go command takes its place: neither `sync` nor `update` renders an
edit made in `.lola/modules/`.

### 4. Ambiguous verbs are answered, not guessed

Lola has two removal concepts where dnf has one: a module can leave a project
(`lola uninstall`) or leave the cache, its machine-wide copy of fetched modules
(`lola cache rm`).

At the top level, `remove` and its aliases map to `uninstall`, because in every
manager surveyed "remove" means removing from the thing you are operating on,
and for Lola that is the project. No manager empties its cache with `remove`.

Inside a command group the object is already named, so the removal aliases map
to that group's own `rm`: `lola cache remove`, `lola market remove` and
`lola profile remove`. The routing above applies only to top-level commands.
`uninstall` is not an alias of any group's `rm`: `lola cache uninstall` is
refused with a hint naming `lola cache rm`.

When the module remains in the cache after an uninstall, Lola says so and names
the command that would remove it there.

One case is genuinely ambiguous: a top-level removal naming a module that is
not installed in the project but is present in the cache. Lola exits non-zero
and hints `lola cache rm`, rather than picking that operation silently. The
rule covers every top-level removal spelling, `uninstall` included, so an alias
and its canonical name always behave identically.

### 5. Aliases must be discoverable

Cobra registers aliases but does not complete them, and shows them only in the
aliased command's own help. Lola closes both gaps: parent help lists each
alias beside its command, and shell completion offers an alias once what is
typed matches it and not the canonical name.

A group run without a subcommand lists its contents (`lola cache`, and so
`lola mod`, lists the cache, which answers #157); on a terminal, `lola market`
and a non-empty `lola trash` open a picker by default. A word that is not a
command is an error that hints where to look, never a silent listing.

### 6. Conventions every command follows

- **Scope is resolved by a rule.** A command that writes to a scope (a project
  or the user's home) takes the first of these that applies:

  1. `--project`, `--user`, `-C <dir>` (the project there) or `--scope`.
  2. On a terminal, without `-y` or `--json`, the answer to a question
     (`install`'s picker, which is a terminal menu, or a prompt).
  3. The project found at or above the current directory.
  4. `default_scope` in `config.yaml`.
  5. None: it refuses, with `hint:` lines that name the scopes.

  Four commands do not follow this list:

  | Command | Scope it acts at |
  |---|---|
  | `lola profile edit` | never asks; no flag: on at user only: user, even in a project; on at both: both, without `--scope both`; `base` edit outside a project: user; `--project` narrows it |
  | `lola profile update` | no flag: project and user, where on (from the code, not run) |
  | `lola migrate` | where the Python lola installed; scope flags do not narrow it |
  | `lola trash restore` | where the files came from; scope flags do not narrow it |

  The read-only `list` and `info` never ask.
- **Destructive commands confirm.** A command that removes or deletes asks on a
  terminal and takes `-y/--yes`; off a terminal it refuses without it. A
  removal that follows from an `install`, `sync` or `update` asks the same way,
  except in the cases the assistant file ownership ADR lists. Where a
  command has `--force`, it overrides safety checks and answers the destructive
  question. A consent question asks before lola runs a module's code, or
  accepts entries (the modules a scope lists) that changed since you last
  trusted them. Neither `-y` nor `--force` answers one; off a terminal only
  `--trust` does.
- **Machine output is stable.** `--json` prints one JSON document with
  snake_case keys, and arrays are `[]` when empty, never `null`. The exception
  is `completion`, which prints a shell script even with `--json`. `--plain`
  prints tab-separated lines without color. Help follows `--json` too.
- **Picks can be repeated.** What `install`'s pickers choose can also be given
  as flags, and lola prints the equivalent commands.
- **Errors coach.** An error names the next step where there is one, usually
  on `hint:` lines, or in a `hints` array under `--json`.
- **One word for the cache.** User-facing text says "cache", never "store" or
  "origin".
- **`-v` means `--verbose`**, never `--version`. The version is printed by
  `lola version` or `--version`.

## Rationale

- **The question is empirical.** The five managers share no removal verb. Any
  single spelling is wrong for a large share of users, so this
  is not a matter of preference.
- **Lola's own analogy points away from the canonical verb.** The architecture
  doc leads with DNF, and dnf is the one manager without `uninstall`, so
  `remove` has to work too.
- **Aliases are read-cheap.** A user never sees the spellings they did not type.
  The cost lands on maintainers, in help text and completion, and both are
  mechanical.
- **Spelling and meaning are different problems.** Aliasing is safe where
  vocabularies differ and dangerous where they collide. `update` collides only
  with apt, whose index refresh is a separate command in Lola.
- **A tool that writes files must not guess.** A wrong scope or an unasked
  deletion is hard to notice and to undo.
- **Two removal concepts is a model question, not a CLI question.** The CLI can
  route the common case and name the other, but the underlying split is the same
  one #48 raises about registry and cache.

## Consequences

### Positive Consequences

- Someone arriving from dnf, apt, npm, pip, cargo or gem can type their own
  removal verb and have it work
- `lola list` and `lola cache list` stop disagreeing about the same operation
- #137 and #157 are both answered by one rule rather than two patches
- Aliases become discoverable through completion and help, which is what makes
  them worth having
- A script can rely on one output shape (`completion` excepted) and one consent
  rule

### Negative Consequences

- Every accepted alias is API. Removing `del` later breaks whoever used it, so
  the set should be argued once rather than grown casually
- Six spellings of one operation makes documentation choose a voice; docs
  should use canonical names throughout or they teach the aliases by accident
- `lola update` means something different from the Python command of that name,
  and no alias can soften a change of meaning
- apt users mean "refresh the index" by `update`, and Lola does something else.
  The failure is not silent: it installs and removes no module, and at project
  scope changed content, except from your own profiles, is shown and must be
  trusted before it is written
- `--pre-install` and `--post-install` now run a file given relative to the
  current directory, with no consent question, where the Python required a path
  inside the module
- Python CLI compatibility is not a goal, so some Python spellings are refused;
  [CLI Object Model](cli-object-model.md) lists them
- A script that installs into a directory with no project yet must now name a
  scope, unless `config.yaml` sets `default_scope`

## Alternatives Considered

### Alternative 1: Pick one spelling and document it

- Description: Choose `uninstall`, document it, decline aliases.
- Pros: Smallest surface; one name in docs, help and errors.
- Cons: The table shows no spelling covers the audience. Documentation does not
  help someone who typed the wrong verb and got "unknown command".
- Reason for rejection: It answers #137 with "read the manual", which is what
  the issue is about.

### Alternative 2: Ship the aliases as default configuration

- Description: Seed the conventional verbs into the user config at first run.
- Pros: No alias table in the code; users can edit the defaults.
- Cons: Behaviour becomes dependent on config state, so a cleared config removes
  verbs the documentation promises, and support cannot assume a baseline.
- Reason for rejection: Defaults that live in mutable state are not defaults.

### Alternative 3: Keep `update` and `upgrade` apart

- Description: Accept neither as an alias of the other, and keep a separate
  `render` command for regenerating assistant files.
- Pros: Nobody's idea of `update` or `upgrade` is assumed; apt users are not
  surprised.
- Cons: A user typing `update` expects newer versions, and a `render` command
  could not fetch them. The only way to move an installed version would be
  `lola sync --update`, and `sync` also installs and removes modules to match
  the manifest.
- Reason for rejection: The expectation the two words share is the common one.

### Alternative 4: Make `remove` an error that names both options

- Description: Refuse to route `remove`, and print the two candidates.
- Pros: Never does the wrong thing; teaches the model.
- Cons: The common case has an obvious answer, and an error for the common case
  is not "just works".
- Reason for rejection: The error is used only for the one ambiguous case in
  §4, not for `remove` itself.

### Alternative 5: User-configurable aliases

- Description: A `lola alias set|list|delete|import` command modelled on
  [`gh alias`](https://cli.github.com/manual/gh_alias), in addition to the
  built-in aliases.
- Pros: Users can define their own shorthand, and presets can be shared.
- Cons: A new piece of configuration to support, and bug reports would have to
  say whether an alias was involved.
- Reason for rejection: The Go CLI has no `lola alias` command. Built-in
  aliases answer the open issues, and a shell alias serves personal shorthand.
  A later proposal should not let a user alias shadow a built-in name, and
  should keep the built-in aliases out of user configuration.

## Implementation Notes

The Go CLI implements this decision. A test pins the published alias table, so
adding or changing an alias is a deliberate edit.

These decided changes to the command line land before or with the code:

- `lola search` matches skill, command and agent names as well as module names,
  descriptions and keywords (decided; not yet in lola-go).
- `install --hooks-once`, which the Python has, runs install hooks once for all
  assistants (decided; not yet in lola-go).
- A marketplace can be disabled and kept (decided; not yet in lola-go).
- Plain `http://` sources need an explicit opt-in (decided; not yet in
  lola-go).
- `--pre-install` and `--post-install` scripts are shown and consented to,
  bound to their sha256 (decided; not yet in lola-go).

Python lola users move their installed state once with `lola migrate`.

## References

- Issue #137 — `list` and `remove` as alternatives for `ls` and `rm`
- Issue #157 — make `ls` the default for `lola mod`
- Issue #56 — LLM-friendly `--help`; `lola help --all` and `lola help --json`
  print the whole command surface
- Issue #48 — mental model and terminology, including registry versus cache
- [ADR: CLI Object Model](cli-object-model.md) — what each command acts on
- [Design: CLI Verb Conventions](../dev-guide/design/cli-verb-conventions.md)
