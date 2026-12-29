# ADR: CLI Object Model

**Status**: Proposed
**Date**: 2026-08-26
**Last Updated**: 2026-12-28
**Authors**: trevor-vaughan
**Reviewers**:

----
> 🦾 Written with LLM assistance [claude-opus-5]
> 💪 Reviewed by a human before submission
----

## Context

The context below describes the Python CLI. The decision describes the Go CLI
that replaces it.

Readers of `dev-guide/architecture.md` cannot work out why some operations
live under `lola mod` and some live at the top level. The reflex is to reach
for `lola mod install`, which does not exist, and the docs do not explain the
absence.

[CLI Verb Conventions](cli-verb-conventions.md) settled how operations are
*spelled*. This ADR settles what they operate *on*. Issue #48 asks what
separates the registry from the cache; the same split is why that ADR's §4 has
to decide where `remove` goes.

### Lola runs three grammars at once

**A — `lola <verb>`, object implied.**
`install`, `uninstall`, `update`, `list`, `sync`

**B — `lola <noun> <verb>`.**
`mod add|init|rm|ls|info|update|search`,
`market add|ls|set|rm|update`

**C — `lola <verb> --<noun>`.**
`search --mod`, `search --market`

Grammar A works only because the object is silently assumed to be a module.
`lola mod search` is already a deprecated alias for `lola search --mod`, so one
command has been migrated from B to C without any written rule saying that is
the direction of travel.

### What the other managers actually do

Verbs run with `--help` on the system named under Implementation Notes; a
command is a noun-first group when `<manager> <noun> --help` exits zero and
lists subcommands.

| Manager | Implicit primary object | Noun-first groups |
|---|---|---|
| dnf | `dnf install foo` | 4 — `group`, `module`, `history`, `mark` |
| npm | `npm install foo` | 9 — `cache`, `config`, `pkg`, `org`, … |
| pip | `pip install foo` | 3 — `cache`, `config`, `index` |
| podman | `podman run` (alias) | canonical — `container`, `image`, … |
| gh | **none** | all — `pr`, `issue`, `repo`, `alias`, … |

npm's nine are `cache`, `config`, `team`, `org`, `token`, `profile`, `pkg`,
`owner` and `access`.

Four of five accept an implicit primary object at the top level *and* carry
noun-first groups for secondary objects. **Lola's A+B mixture is the majority
pattern, not a defect.** Grammar C is the outlier: no surveyed manager selects
an object type with a flag.

### What a local cache is called elsewhere, and what verbs it takes

| Manager | Name | Verbs it accepts |
|---|---|---|
| dnf | not exposed | `clean {metadata,packages,dbcache,expire-cache,all}` |
| npm | `cache` | `add`, `clean`, `ls`, `verify` |
| pip | `cache` | `dir`, `info`, `list`, `remove`, `purge` |
| **lola** | **`mod`** | `add`, `rm`, `ls`, `info`, `update`, `init`, `search` |

Two findings follow:

1. **No manager puts `install` on the cache namespace.** `npm cache add` fills
   the cache; `npm install` installs. They are different operations with
   different names. So `lola mod install` is correctly absent — but nothing in
   the CLI communicates that, because the group is named after the *domain
   noun* (`mod`) rather than after the *tier* it manages.

2. **"Registry" means the remote, everywhere else.**
   `npm config get registry` returns `https://registry.npmjs.org/`. Lola's
   `concepts/what-is-lola.md` labels the *local* directory
   `~/.lola/modules/` the "GLOBAL REGISTRY", while `dev-guide/architecture.md`
   calls the same path the "Local Cache". The two docs disagree, and
   `what-is-lola.md` is the one at odds with other tools: it uses their word
   for the tier Lola calls a marketplace. `cli-reference/index.md` does too,
   describing `lola search` as covering "the local registry" and `--mod` as
   scoping to "the local module registry".

### The tier is only half transparent

The Python's `src/lola/cli/install.py` searches enabled marketplaces when a
module is not found locally, so `lola install <name>` populates the cache by
itself. There is no equivalent for direct sources: a git URL, archive or folder
must go through `lola mod add` first, because `install` takes a module name and
not a source. `architecture.md` shows this as two arrows into the cache but
describes it as one flow — "added (via `lola mod add` or through a market
install)".

That asymmetry is the actual cause of the confusion. A cache you must populate
by hand for half your sources is not experienced as a cache; it is experienced
as a second install step, which is exactly what makes `lola mod install` feel
like it should exist.

## Decision

Modules are the implied object of top-level verbs; every other object gets a
noun-first group, never a type flag. The machine-wide tier that the Python calls
`mod` and the registry is the cache (`mod` stays an alias), and `lola install`
takes sources directly, so the cache never has to be filled by hand.

### 1. The object model is hybrid, and this is the rule

- The **module is the primary object.** Operations on modules are top-level
  verbs with the object implied: `lola install`, `lola uninstall`,
  `lola list`, `lola update`, `lola info`, `lola search`, `lola check`,
  `lola init`.
- Commands that act on a whole scope or on lola itself are also top level:
  `sync` (make a scope match its manifest, the list of modules it should have),
  `tidy` (move what lola does not manage to the trash), `migrate` (move from
  the Python lola), `repair` (forget `lock.json` entries lola could not have
  written), `version`, `completion`, `help`. `check` reports what each
  assistant would drop, change or skip of a module.
- **Every other object gets a noun-first group**: `cache`, `market`,
  `profile` (a named set of module entries) and `trash` (the files lola moved
  aside instead of deleting, which can be restored). Actions are subcommands
  and modifiers are flags. A bare noun lists, though on a terminal `market` and
  a non-empty `trash` open a picker by default; `lola <noun> <name>` shows the
  item for `market`, `profile` and `trash`.
- **Object type is never selected with a flag.** `lola search` searches the
  cache and then every fetched marketplace catalog, with no `--mod` or
  `--market`; `lola cache search` searches the cache alone, and
  `lola market <name>` shows one marketplace, its entries included.

A new command answers one question first: does it act on a module, or on
something else? That determines its position before its name is chosen.

### 2. The three tiers are named source, cache and project

| Tier | Location | Name |
|---|---|---|
| Source | git, archive, folder, marketplace | **source** |
| Machine-global | `$XDG_CACHE_HOME/lola/modules/` | **cache** |
| Project | `<project>/.lola/` | **project** |

"Registry" is retired for the local tier. It is the industry's word for the
remote, and Lola already has a word for the remote. Every install goes through
the cache, so "cache" is accurate as well as conventional: removing a module
from it leaves installed copies working. Where each tier's files live, and the
user scope that parallels the project, belong to the
`state-and-reproducibility` ADR.

This resolves the registry/cache half of #48. The other half,
marketplace-versus-repository, keeps "marketplace" as the word for the thing.
The command is `lola market`; `marketplace`, `markets`, `repo` and
`repository` are its aliases.

### 3. The cache tier is transparent

`lola install` accepts a module already in the cache, a source (folder,
archive or git URL) or `@market/module`, an entry of a marketplace. Installing
from a source fetches into the cache and then installs, so the cache never has
to be populated by hand. `lola info` accepts the same arguments. This answers
#234.

A bare name means a cached module, or else a path, so a directory of that name
in the current directory is installed without a question about which was meant.
It never installs from a marketplace on its own: when a fetched catalog lists
the name, lola asks on a terminal which entry is meant, and otherwise refuses
with a hint that spells each one `@market/module`.

`install` renames nothing. A skill, command or agent name that an installed
module already uses is refused, and `--force` cannot override it: the user
skips that component with `--skip` or uninstalls the other module.

### 4. `lola mod` is now `lola cache`, with `mod` kept as an alias

`cache` is the canonical noun and `mod` is an alias of the group, so both
spellings reach the same subcommands: `add`, `rm`, `list`, `update`, `search`
and `clean` (remove what the cache no longer needs). `lola cache add` makes the
tier explicit, and `lola cache install` is refused with a hint naming
`lola install`.

The Python `mod` group mixed three objects. Two commands left it:

| Python command | Acts on | Go command |
|---|---|---|
| `lola mod add\|rm\|ls\|update\|search` | the cache | `lola cache <verb>` |
| `lola mod info` | any module | `lola info` |
| `lola mod init` | a directory | `lola init` |

`lola mod info` and `lola mod init` are refused with a hint naming the new
command; with the Python command's own flags, the hint can be missing or
wrong. `lola init` takes a directory, `--format` (the
package layout) and `-y`. The Python switches that chose what to scaffold, such
as `--skill` and `--no-agent`, are gone, a directory whose name is not a
valid module name is refused rather than renamed, and `cache add` has no
`--name`: a module's name comes from its manifest or source.

### 5. Each `update` names what it updates

| Command | Updates |
|---|---|
| `lola update` | installed modules, from their sources |
| `lola cache update` | cached modules; installed ones stay as they are |
| `lola market update` | marketplace catalogs |
| `lola profile update` | remote profiles, then applies them where on |

There is no `lola render`: `lola sync` renders (writes the assistants' files)
at the installed versions. It does not pick up edits made in `.lola/modules/`,
which the Python `update` did. See CLI Verb Conventions §3 for `upgrade`.

### 6. Nothing else adds commands

No plugin or user file adds a command: assistant integrations (targets) are
data that lola reads. If an extension ever contributes commands, they form a
noun-first group under §1 and may not claim a built-in name or alias.

## Rationale

- **The hybrid grammar is empirically the norm.** Four of five managers do what
  Lola does. Rewriting the surface to be uniformly noun-first (`gh`) or
  uniformly flat would trade a conventional shape for an unconventional one.
- **The confusion is a naming failure, not a structural one.** `lola mod` is
  named for the domain noun, so it reads as "everything about modules" and
  invites `mod install`. `npm cache` and `pip cache` are named for the tier,
  and nobody reaches for `npm cache install`.
- **"Registry" is actively wrong, not merely inconsistent.** It names the local
  tier with the word npm uses for the remote — which is the tier Lola calls a
  marketplace. Two docs disagreeing is a drift bug; the loser being backwards
  relative to the industry is an architecture bug.
- **Half-transparency is what makes the split visible.** Marketplace installs
  need one command and direct sources need two. Users generalise from whichever
  they met first, and one of the two groups is always surprised.
- **The group rename is cheap under CLI Verb Conventions.** The `mod` alias
  keeps the group's cache commands working. The cost is documentation choosing
  one voice, which is a cost that ADR already accepted.
- **Describing and scaffolding are not cache operations.** `info` takes any
  module `install` would, cached or not, and `init` never touches the cache.
- **One group holding three objects is the root cause.** `mod init` writing to
  the working directory while its siblings write to `~/.lola/modules/` is the
  clearest evidence that `mod` is a bag rather than a namespace.

## Consequences

### Positive Consequences

- The reflex to type `lola mod install` is answered: it is refused with a hint
  naming `lola install`
- `lola install <git-url>` works, removing the two-step asymmetry and answering
  #234
- #48's registry/cache half is settled with evidence rather than preference
- CLI Verb Conventions §4's `remove` routing rests on a documented model
- The `update` collision is resolved: each one is qualified by its group

### Negative Consequences

- This is a large user-visible change. Tutorials and issue threads citing
  `lola mod add` now teach a non-canonical form, and `lola mod init` and
  `lola mod info` stop working
- Many Python spellings are refused, among them `lola search --mod` and
  `--market`, `lola market set` and `-a` (now `-t`); the design document lists
  them
- `lola mod rm` no longer uninstalls: the module stays installed wherever it
  was
- `lola market add` takes the source before the name, the reverse of Python
- Installing a marketplace module by bare name no longer works
- A bare word that is not cached but names a directory or archive in the
  current directory is installed from it
- Two names for one group is a documentation tax for as long as both are
  accepted, which under the CLI Verb Conventions rules is forever

## Alternatives Considered

### Alternative 1: Add `lola mod install` and keep everything else

- Description: Honour the reflex directly by aliasing `lola mod install` to
  `lola install`.
- Pros: Smallest possible change; the command people reach for works.
- Cons: Puts a project-tier operation inside a cache-tier namespace, so the
  group means two tiers at once. No surveyed manager does this.
- Reason for rejection: It removes the error message without removing the
  confusion, and makes the model harder to explain afterwards.

### Alternative 2: Go uniformly noun-first, like `gh`

- Description: `lola mod install`, `lola mod list`, `lola market add`, with no
  implicit object anywhere.
- Pros: One rule, no exceptions; the reflex is correct by construction.
- Cons: One of five surveyed managers works this way, and none of the package
  managers Lola names as models do. `lola mod install` is longer than every
  equivalent it competes with.
- Reason for rejection: Consistency bought by leaving the convention Lola's own
  analogy invokes.

### Alternative 3: Hide the cache entirely, like dnf

- Description: Delete the group. `lola install <source>` does everything;
  cache maintenance is `lola clean`.
- Pros: Simplest surface; matches the DNF analogy `architecture.md` opens with.
- Cons: Destroys real workflows — pinning, offline install and inspecting what
  is cached all need the verbs. npm and pip both expose the tier for this
  reason.
- Reason for rejection: dnf can hide its cache because nothing else uses it.
  Lola's tier is shared across projects, so it is a thing users reason about.

### Alternative 4: Rename the tier only, leave the commands alone

- Description: Fix `registry` → `cache` in the docs, keep `lola mod`.
- Pros: Documentation-only; no CLI change and no alias tax.
- Cons: Leaves the group named after the domain noun, which is the thing that
  invites `mod install`. Leaves the half-transparent cache.
- Reason for rejection: It fixes the contradiction two docs have with each
  other without fixing what either of them describes.

### Alternative 5: Rename top-level `update` to `render`

- Description: `lola render` regenerates assistant files and `update` stays as
  its alias, ending the three-way collision by removing one `update`.
- Pros: No command shares the word; the name says no fetch happens.
- Cons: Renames the most-typed command, and users who type `update` expect
  newer versions, which `render` does not bring.
- Reason for rejection: `update` fetches instead, and `lola sync` renders.

## Implementation Notes

The Go CLI implements this decision. These follow-ups are not part of it yet:

- A marketplace can be disabled and kept, under the Go CLI's own verbs
  (decided; not yet in lola-go). `lola market set` stays refused.
- `lola search` matches skill, command and agent names as well as module names,
  descriptions and keywords (decided; not yet in lola-go).

These land before or with the code.

The user documentation (`architecture.md`, `what-is-lola.md`,
`cli-reference/`) moves to `cache` when the Go code replaces the Python code.

The verb tables in Context were produced on CentOS Stream 10 with dnf 4.20.0,
npm 11.9.0, pip 23.3.2, podman 6.1.0 and gh 2.97.0.

## References

- Issue #48 — mental model and terminology, including registry versus cache
- Issue #234 — one-command install
- Issue #217 — install only works the first time
- Issue #137 — `list` and `remove` aliases (answered by CLI Verb Conventions)
- [ADR: CLI Verb Conventions](cli-verb-conventions.md) — verb spellings and the
  alias rules this ADR depends on; §4 defers the model question answered here
- [Design: CLI Object Model](../dev-guide/design/cli-object-model.md)
- [`npm cache`](https://docs.npmjs.com/cli/commands/npm-cache) and
  [`pip cache`](https://pip.pypa.io/en/stable/cli/pip_cache/) — the two
  managers whose local tier matches Lola's
