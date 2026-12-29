# ADR: State and Reproducibility

**Status**: Proposed
**Date**: 2026-12-28
**Last Updated**: 2026-12-28
**Authors**: Trevor Vaughan
**Reviewers**:

## Context

The Python `lola` keeps its state under `~/.lola/` (or `$LOLA_HOME`): one
directory per added module, and a machine-wide record of what is installed in
which project. That record is not something a project can commit, so two people
working on one repository have no shared statement of which modules, at which
content, the repository uses. It also keeps one version of each added module, so
updating a module replaces the copy that later installs are made from.

The Go implementation (see the `go-implementation` ADR) has to decide where
files live, which of them a project shares, and what makes an install
repeatable. These terms are used below:

- The **cache** holds the content of fetched modules.
- A **scope** is what a command acts on: one project, or your user account.
- A **pin** is the exact version recorded for a module.
- A **profile** is a named, switchable set of module entries.
- **Trust** is your recorded acceptance, on one machine, of what a project asks
  `lola` to install (see the `trust-and-consent` ADR).

## Decision

Machine-wide files go in the XDG directories. Each project commits
`.lola/project.yml`, which lists its modules and pins those from git or an
archive, while the record of what is installed stays on each machine. `lola
sync` applies the committed file, `lola update` fetches newer versions, and only
`lola migrate` reads the Python `lola`'s records.

### Machine-wide files follow the XDG base directories

Each location is `lola/` inside one of these:

| Variable | Default | Holds |
|---|---|---|
| `XDG_CONFIG_HOME` | `~/.config` | what you choose: `config.yaml`, `selections.yaml`, `profiles/`, `targets/` (your own assistant definitions), marketplaces, `keep.yaml` (what `lola tidy` leaves alone); plus user-scope pins |
| `XDG_CACHE_HOME` | `~/.cache` | the cache (`modules/`), marketplace catalogs (`markets/`), scratch |
| `XDG_STATE_HOME` | `~/.local/state` | the user-scope `lock.json`, trust and consent records, file locks, the trash |
| `XDG_DATA_HOME` | `~/.local/share` | user-scope module copies (`user-modules/`), remote profiles (added from a URL), modules' data directories |

An unset, empty or relative variable falls back to the default, on every
operating system. `~/.lola/` and `LOLA_HOME` move nothing.

### A project's desired state lives in its `.lola/` directory

| Path | Holds | In git |
|---|---|---|
| `project.yml` | the desired state: modules, sources, pins, targets | commit it |
| `profiles/` | the project's own profiles | commit them |
| `lock.json` | what `lola` installed here (digests, files written) and which profile is on | ignored |
| `modules/` | the project's copy of each installed module | ignored |
| `plugin-data/` | data directories for modules | ignored |
| `.gitignore` | written by `lola`; lists the three ignored paths | |

`lola install <source>` fetches a module and writes its entry into `project.yml`
in one step, or into the active profile when one is on (the profiles ADR says
which). You commit that file, and a teammate runs `lola sync`.
`lola` edits `project.yml` in place, keeping comments and the order of entries.

`lock.json` records one machine's installation, so it is never shared.
`install`, `sync`, `update`, `uninstall` and `list` refuse a project whose
`lock.json` git tracks. Because it also records the profile switched on, a clone
does not get that choice: its `sync` applies `project.yml` alone until someone
runs `lola profile --project switch <name>`.

The files `lola` writes for assistants, for example under `.claude/`, are not
ignored, so a project may commit them. The exception is
`.claude/settings.local.json`: runtime hooks are not written there when git
could commit it, unless you pass `--force`. Outside a git work tree they are
written. A clone's `sync` accepts a committed file that matches what it would
write, and reports one that differs as a conflict. If a tracked JSON file holds
paths of your machine, `lola` warns that a teammate's `sync` will refuse it.

User scope has no `project.yml`: its base is your default profile,
`profiles/default.yml` in the config directory.

### Component exclusions are yours

`selections.yaml` holds the components you leave out: globally, for user scope,
or per project. Your clones of a repository share a project's exclusions, per
directory within it, only when `origin` names another host; a local-path clone,
or a project with no `origin`, loses them when moved. For a module that a
profile provides, the profile's entry says which components are left out, and a
per-project section for that module is ignored with a warning.

### The cache is versioned, and `install` adds modules to it on apply

The cache keeps each version of a module separately, named by a digest of its
content, so a newer fetch never overwrites an older version. Installed files and
each scope's module copies are made from the cache. Removing the cache leaves
them in place, but `sync` still needs it (see below).

Apply is the point where a run starts making its changes. A dry run (`-n`) never
reaches it.

| Command or action | Writes to the cache before Apply? | Note |
|---|---|---|
| `lola install`, including `-n`, cancelled, declined or refused | no | What it fetched is added when the install is applied. |
| **Add a source...** in the picker that `lola install` opens with no argument | yes | The source stays cached if you then quit. |
| `lola sync` or `lola update`, declined or refused | no | |
| `lola sync -n`, either scope | yes | Only content you already trust that the cache lacks: a pinned version or an unchanged folder. |
| `lola update -n` and `lola sync --update -n`, project scope | yes | Same limit: newer versions stay out. |
| `lola update -n` and `lola sync --update -n`, user scope | yes | Newer versions they fetch are added too. |
| `lola cache add -n`, `lola check <source>` | no | Fetched into scratch space. |
| `lola cache add`, `lola cache update`, `lola info <source>` | yes | At once; there is no apply step. |
| `lola migrate`, `lola migrate -n` | yes | `-n` adds what it fetches although it reports that nothing was written. |
| `lola profile switch <name> -n` | yes | Adds trusted pinned versions. |

`lola cache clean` removes versions that newer fetches replaced, including one a
project pins or has installed. `--unused-for` (or `cache_unused_for` in
`config.yaml`) also removes current versions unused that long, and `--all`
removes every module and marketplace catalog.

### Pins and digests give reproducibility

`project.yml` pins a module from git by commit and content digest, and a module
from an archive by digest. A folder source is never pinned; it is read again on
each run. A `--ref` of 40 or 64 hex characters is always that commit, never a
branch or tag of the same name. A project profile's entries are pinned in the
profile's own file in the same way.

At user scope, `lola` writes no pins into `default.yml`, though it honors one
you write there. It records pins in `pins.yaml` in the config directory, for the
entries of your profiles. It never records one for a folder, a local archive or
a `file://` source. Copy the config directory to another machine and `lola sync
--user` installs the versions `pins.yaml` records.

`lola sync` installs the pinned version even when the cache holds a newer one.
Fetched content whose digest differs from the pin is refused. Git content is
checked out as committed, without line-ending conversion or filter programs, so
the digest does not depend on the machine's git configuration. Git submodules
are not fetched, so a commit pin does not bring their content.

A pin is exact. There are no version ranges.

### `sync` applies desired state; `update` fetches newer versions

A scope's manifest is `project.yml`, or the default profile at user scope. Its
entries are combined with those of the scope's active profile (see the
`profiles` ADR).

| Command | What it does |
|---|---|
| `lola sync` | Makes the scope match its manifest: installs listed modules at their pins, and removes unlisted ones after you confirm (`-y` or `--force` answers). |
| `lola sync --update` | The same, after fetching the refs again and moving the pins. It leaves a pin written in your own profile, or set by a remote profile. |
| `lola update` | Moves installed modules to what their sources serve now; installs and removes no module. |

For git modules, `sync` runs without the network when both of these hold:

1. The cache has each pinned version it needs. The copies in `.lola/modules/`
   do not substitute for it.
2. At project scope, you have trusted the entries on this machine.

Otherwise it fetches from the source, and fails if it cannot. A fresh clone of a
project with git modules therefore needs the network even when the cache already
holds them.

`update` reuses a ref fetched within `cache_fresh_for` (a `config.yaml` setting,
one day by default); `--fetch` fetches now. Files that a new version no longer
ships are deleted only after you confirm. MCP server entries and runtime hook
entries that it drops are removed without that question. Without renewed hook
consent, a new version also removes the hook entries it keeps, unasked, at both
scopes. At project scope a pin
that moves also needs your trust, except for a module from one of your own
profiles; at user scope it does not.
`lola cache update` refreshes the cache and changes no installation.

### `lola migrate` is the only reader of Python state

No other command reads `~/.lola/` or `LOLA_HOME` for the Python `lola`'s
records, so the Go `lola` does not see those modules until you migrate. `lola
migrate` installs, with the Go `lola`, what the Python one had installed. It
moves `~/.lola/` to the trash once every record has migrated. The directory
stays in other cases too: for example if you pass `--keep-python`, or it holds
a file that the Python `lola` does not write there.

## Rationale

- XDG separates what a user edits, what can be fetched again, and what must
  survive, so each can be backed up or deleted on its own.
- A committed `project.yml` states intent that is the same on every machine.
  Paths, resolved links and file digests are facts about one machine and would
  cause conflicts if shared.
- A commit and a content digest name bytes. A branch or tag can move, and a
  cache refresh on one machine must not change what a project runs.
- Caching on apply means a source you give `lola install` and then decline is
  not left in the cache (one given through **Add a source...** stays), and the
  bytes you reviewed are the bytes installed.
- Separate verbs keep `update` safe to run: it cannot add or remove a module.
- One migration path keeps the Python layout out of every other command.

## Consequences

### Positive Consequences

- A teammate who clones a repository, runs `lola sync` and accepts the trust
  question (off a terminal, `--trust=entries`) gets the pinned content of its
  git and archive modules.
- The cache can be removed to free space; a later command that needs a version
  fetches it again, if its source still serves it.
- There is no global registry of projects. `lola list` and `lola uninstall` act
  on the current scope: `list` shows the current project and user scope, and
  `uninstall` changes one of them (`uninstall --all --scope both` empties
  both). Deleting or moving a project leaves no installation record behind to
  report or repair.

### Negative Consequences

- No command lists or uninstalls a module across all your projects; you run it
  in each one. The Python `lola` did both.
- Reproducibility has limits. Folder modules and entries without a pin can
  differ between machines. A pin fixes module content, not the files a different
  `lola` release renders from it.
- A pin is only as durable as its source. If the commit or archive is gone and
  no cache holds it, `sync` fails for that module.
- With no ranges, every upgrade is a change to a pin that someone makes and
  commits.
- State is spread over four directories instead of one.
- Trust records are keyed by the project's path, so a moved project is asked for
  trust again. A local-path clone, or a project with no `origin`, also loses
  its exclusions when moved.
- While `~/.lola/` exists, your home directory is taken for a project, as any
  directory holding `.lola/` is.
- `lola migrate` fetches each module again from its source, at the current head
  for a branch or unpinned source, not from the Python `lola`'s copy.
- Of modules, `lola migrate` covers only installed ones, for claude-code,
  gemini-cli, opencode, cursor, copilot and openclaw. It also registers your
  enabled marketplaces that it can; the rest are listed.
- A module added but never installed is neither imported nor reported, and goes
  to the trash with `~/.lola/`.

## Alternatives Considered

### Alternative 1: Keep `~/.lola/`, with `LOLA_HOME` to move it

- Description: Issue #206 proposes XDG directories only when `LOLA_HOME` is
  unset and `~/.lola/` does not exist.
- Pros: Existing users change nothing; everything is in one place.
- Cons: Two layouts to support and test; the cache cannot be told apart from
  state worth backing up.
- Reason for rejection: The Go tool records installs in another format, so
  existing users need `lola migrate` wherever the files live.

### Alternative 2: `lola.mod` and `lola.sum` with version constraints

- Description: Issues #212 and #214 propose a dependency file with version
  operators, and a checksum file kept in version control.
- Pros: Familiar from language package managers; upgrades within a range need
  no edit.
- Cons: A range does not name content, so it needs a second committed file, and
  modules are not required to carry meaningful version numbers.
- Reason for rejection: One `project.yml` entry with a commit and digest gives
  both intent and integrity.

### Alternative 3: Commit `lock.json`

- Description: Share the installation record as a lock file.
- Pros: Unpinned entries would also resolve alike.
- Cons: It holds one machine's facts and changes with each machine; `lola`
  would have to trust a pulled list of files to overwrite and delete.
- Reason for rejection: The shareable facts, the pins, are in `project.yml`.

### Alternative 4: A machine-wide registry of installations

- Description: What the Python `lola` does, in `installed.yml`.
- Pros: List and uninstall can span every project.
- Cons: Records go stale when projects move or are deleted, and one command
  can change many repositories.
- Reason for rejection: Each project's `.lola/` already says what it uses.

## Implementation Notes

Users of the Python `lola` run `lola migrate`. Its `-n` flag shows the plan and
installs nothing, but adds what it fetches to the cache. A `.lola-req` file is
not migrated.

The details of the cache layout and of `sync` are in the lola-go architecture
pages `cache.md` and `sync.md`, which will be contributed with the code.

## References

- Sibling ADRs: `go-implementation`, `profiles`, `trust-and-consent`
- Issue #206: configuration and paths (XDG here, with no `~/.lola/` fallback)
- Issue #212: `lola update` and `lola sync` (no `.lola-req` or version
  operators here)
- Issue #214: `lola.mod` and `lola.sum` (pins and digests in `project.yml`
  instead)
