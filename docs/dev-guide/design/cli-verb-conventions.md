# CLI Verb Conventions

----
> 🦾 Written with LLM assistance [claude-opus-5]
> 💪 Reviewed by a human before submission
----

Implementation detail for
[ADR: CLI Verb Conventions](../../adr/cli-verb-conventions.md). The ADR owns
the rule; this document owns the command tree, the alias table and the two
Cobra gaps closed by hand.

It describes the Go CLI, built on Cobra. The Python CLI is built on Click and
is not changed by this document.

The support figures quoted here were produced by running each verb with `--help`
against dnf 4.20.0, npm 11.9.0, pip 23.3.2, cargo 1.96.1 and gem 3.6.9, the
same five managers the ADR surveys. They describe those versions, not the
formats in the abstract.

## Command tree

As `lola help --all` and each group's `--help` print it. Parentheses hold
aliases.

```text
Core:
  install (add)     Install modules into this project (or --user)
  sync              Make this project (or --user) match its manifest
  uninstall (remove, rm, erase, delete, del)
                    Remove modules from this project (or --user)
  list (ls)         List installed modules and their status per target
  update (upgrade)  Update the installed modules from their sources
  tidy              Move what lola does not manage to the trash
  profile           List your profiles, show one, or turn them on and off
  market (marketplace, markets, repo, repository)
                    Manage the marketplaces you browse and the ones lola knows
  check             Report what each assistant would lose, change or skip
  info (show, view) Show a module, its code and what installing it here does
  search (find)     Search for modules by name, description or keyword
  init              Create a new module in a directory (default: this one)

Cache:
  cache (mod)       Manage your module cache

Additional:
  migrate           Move from the Python lola: install its modules and clean up
  repair            Forget lock.json entries lola could not have written
  trash             List, restore and empty lola's trash
  version (ver)     Print lola's version
  completion        Print a shell completion script
  help              Show help for lola or a command
```

`lola cache`:

```text
  add (get)     Fetch a module into your cache without installing it
  rm (remove, delete, del, erase)
                Remove modules (every cached version) from your cache
  list (ls)     List modules in your cache
  update        Fetch cached modules again from their recorded sources
  search (find) Search your cache
  clean         Remove what your cache no longer needs
```

`lola market`:

```text
  list (ls)        List your marketplaces
  show             Show a marketplace, or one of its entries
  add (get)        Register the catalog at a source as a marketplace
  enable           Register a known marketplace at its pinned commit
  known            List the marketplaces lola ships, or show one by id
  update (upgrade) Fetch marketplaces' catalogs again and report what changed
  rm (remove, delete, del, erase)
                   Forget a marketplace and drop its cached catalog
  check            List each git marketplace's upstream status
```

`lola profile`:

```text
  list (ls)                 List the profiles each scope can use and which is on
  show                      Show a profile and the layer each module comes from
  on (enable, activate)     Turn a profile on and apply
  off (disable, deactivate) Turn off the profile on and apply
  switch (use)              Make a profile the one on, whatever is on, and apply
  edit (pick, modify)       Change a profile's modules and picks
  move (mv)                 Move modules between profiles, base and project.yml
  split                     Split a profile's bundle: and modules: into two
  add (get)                 Fetch a remote profile from git or an https archive
  update (upgrade)          Fetch remote profiles again, show and apply changes
  rm (remove, delete, del, erase)
                            Delete your profile (to the trash) or a remote one
```

`lola trash`:

```text
  list (ls)               List the trash's runs, newest first
  show                    Show a run's entries
  restore (undo, recover) Move a run's entries, or those named, back in place
  empty (purge, clear)    Delete the named runs, or every run
```

## Alias table

| Command | Aliases |
|---|---|
| `lola install` | `add` |
| `lola uninstall` | `remove`, `rm`, `erase`, `delete`, `del` |
| `lola list` | `ls` |
| `lola update` | `upgrade` |
| `lola info` | `show`, `view` |
| `lola search` | `find` |
| `lola version` | `ver` |
| `lola cache` | `mod` |
| `lola cache add`, `market add`, `profile add` | `get` |
| `lola cache rm`, `market rm`, `profile rm` | `remove`, `delete`, `del`, `erase` |
| `lola cache list`, `market list`, `profile list`, `trash list` | `ls` |
| `lola cache search` | `find` |
| `lola market` | `marketplace`, `markets`, `repo`, `repository` |
| `lola market update`, `profile update` | `upgrade` |
| `lola profile on` | `enable`, `activate` |
| `lola profile off` | `disable`, `deactivate` |
| `lola profile switch` | `use` |
| `lola profile edit` | `pick`, `modify` |
| `lola profile move` | `mv` |
| `lola trash restore` | `undo`, `recover` |
| `lola trash empty` | `purge`, `clear` |

A few long flags have aliases too: `update --fetch` (`--refresh`),
`profile switch --new` and `profile edit --new` (`--create`), `tidy --keep`
(`--protect`) and `tidy --unkeep` (`--unprotect`).

### Why these canonical names

| Verb        | Managers accepting it      | Chosen as             |
|-------------|----------------------------|-----------------------|
| `list`      | dnf, npm, pip, gem (4)     | canonical             |
| `ls`        | dnf, npm (2)               | alias                 |
| `info`      | dnf, npm, cargo, gem (4)   | canonical (top level) |
| `show`      | npm, pip (2)               | alias (top level)     |
| `view`      | npm (1)                    | alias (top level)     |
| `uninstall` | npm, pip, cargo, gem (4)   | canonical             |
| `remove`    | dnf, npm, cargo (3)        | alias                 |
| `erase`     | dnf (1)                    | alias                 |
| `install`   | all (5)                    | canonical, no contest |
| `search`    | all (5)                    | canonical, no contest |

`add` is accepted as an alias for `install` because npm and cargo use it that
way. It stays an alias rather than becoming canonical: `lola cache add` already
means "fetch into the cache", so promoting `add` at top level would put two
meanings on one word inside Lola.

Inside `market`, `profile` and `trash` the describing verb is `show`, with no
aliases: `info` and `view` are not accepted there. `list` is canonical in every
group.

## The two Cobra gaps

Cobra's `Aliases` field routes an alias to its command and shows it in that
command's own help. Two things it does not do, both of which decide whether an
alias is worth having.

**Completion.** Cobra completes canonical subcommand names only. A
`ValidArgsFunction` on each group whose children have aliases adds an alias
when what is typed matches the alias and not the canonical name, so
`lola remo<TAB>` yields `remove`. Groups whose first argument may also be a
name (`profile`, `market`, `trash`) offer aliases ahead of the names.

**Help.** A parent's command list shows canonical names only. Lola's help
prints each name with its aliases, as in the tree above, and `lola help
--json` carries an `aliases` array for each command.

A group run bare lists its contents (on a terminal, `market` and a non-empty
`trash` open a picker by default), and an unknown first word is refused:
`lola mod bogsu` exits non-zero rather than listing. A word that belongs
elsewhere is answered with the command that runs it:

```text
error: unknown command "install" for "lola cache"
  hint: it is not a cache command: lola install
  hint: see: lola cache --help
```

## Removal routing

At the top level, `remove` and its aliases route to `uninstall`, per the ADR.
Inside `cache`, `market` and `profile` they route to that group's `rm`.
Uninstalling something that is still cached prints one line naming the other
command:

```text
still in your cache: lola cache rm example
```

Not a warning and not a prompt. The user did what they asked for; the note only
exists because a dnf user's `remove` removes the package from the system, and
Lola's equivalent leaves a copy behind.

The one ambiguous case is a top-level removal naming a module that is not
installed in this project but is in the cache. Lola exits non-zero and names
the command that removes it from the cache. Every top-level removal spelling,
`uninstall` included, behaves this way:

```text
error: lola uninstall: "example" is not installed in this project
  hint: still in your cache: lola cache rm example
  hint: installed here: lola list --project
```

A missing argument is coached too. Where a command declares it, one value
carries the missing noun, how to find one, the usage line and worked examples,
and feeds both the argument check and the help examples so the two cannot
drift. That is also the cheapest answer to issue #56.

## Extensions

Nothing outside the `lola` binary adds a command. If an extension ever does,
the names in the alias table and the command tree are reserved vocabulary: it
may not claim a canonical name or an alias, even one whose built-in is not
currently registered.

## What has to hold

- The alias table is pinned by a test that walks the live command tree, so an
  alias cannot be added or changed unnoticed
- Shell completion offers aliases: `remo<TAB>` yields `remove`, at the top
  level and in `cache` and `market`
- Parent help lists every accepted spelling
- `lola mod` lists the cache and `lola mod bogsu` exits non-zero
- Uninstalling a still-cached module prints the cache note
- `lola remove` and `lola uninstall` of a module that is cached but not
  installed in the project both exit non-zero and name `lola cache rm`
- A command that writes to a scope, run outside a project with no
  `default_scope`, no scope flag and off a terminal, refuses and hints each
  scope. The exceptions are `profile edit`, `profile update`, `migrate` and
  `trash restore`; see the ADR, §6
- Under `--json` no array is `null`
- Documentation uses canonical names: no `ls` or `remove` in the CLI reference
  except where the alias itself is being documented
