# CLI Object Model

----
> 🦾 Written with LLM assistance [claude-opus-5]
> 💪 Reviewed by a human before submission
----

Implementation design for
[ADR: CLI Object Model](../../adr/cli-object-model.md). The ADR argues which
object each command acts on; this document is the resulting command map, what
happens to the Python spellings, and how to check it.

Read [CLI Verb Conventions](cli-verb-conventions.md) and its
[ADR](../../adr/cli-verb-conventions.md) first. The first of these holds the
full command tree and alias table.

## Placement rule

One question decides where a command goes:

```text
Does it act on a module?
├── yes, installed or anywhere → top level, object implied  lola install
├── yes, in the cache only     → lola cache <verb>          lola cache add
├── yes, on disk here          → top level, authoring verb  lola init
└── no
    ├── a whole scope or lola  → top level                  lola sync
    └── another object         → lola <noun> <verb>         lola market add
```

Object type is never a flag.

## Command map

| Operation | Command | Acts on |
|---|---|---|
| Install | `lola install` | project or user scope |
| Remove | `lola uninstall` | project or user scope |
| List installed | `lola list` | project and user scope |
| Update from sources | `lola update` | project or user scope |
| Match the manifest | `lola sync` | project or user scope |
| Move unmanaged files away | `lola tidy` | project or user scope |
| Check or describe | `lola check`, `lola info` | a module, any tier |
| Search | `lola search` | cache and catalogs |
| Author a new module | `lola init` | a directory |
| Manage the cache | `lola cache <verb>` | cache |
| Manage marketplaces | `lola market <verb>` | marketplace |
| Manage profiles | `lola profile <verb>` | profile |
| Manage the trash | `lola trash <verb>` | trash |
| Move from the Python lola | `lola migrate` | what the Python installed |
| Repair lock records | `lola repair` | project or user scope |
| Print the version | `lola version` | lola |
| Print shell completion | `lola completion` | lola |
| Show help | `lola help` | lola |

## How `install` reads an argument

In this order:

1. `@market/module`: that marketplace's entry.
2. A valid module name that is in the cache: install from the cache.
3. A source form: a URL or git's `[user@]host:path` form is never looked up on
   disk; anything else that is an existing directory or archive is a folder or
   archive source. Fetch, then install. The manifest records the source, ref
   and `--path`, so `lola update` can fetch it again.
4. A name that a fetched marketplace catalog lists: ask on a terminal which
   entry is meant; otherwise refuse, hinting `lola install @market/module` for
   each marketplace that lists it.
5. Otherwise refuse, naming the accepted source forms and hinting
   `lola cache list`.

The cache check comes before the path check, so a cached module still wins over
a directory of the same name. A bare name is never resolved from a marketplace
without asking.
`install`, `info` and `cache add` read sources with the same parser, so what
one accepts the others accept.

An install refused for a conflict leaves the cache as it was.

## Python spellings

`lola mod` is an alias of the `cache` group, so `mod add`, `rm`, `ls`,
`update` and `search` run the `cache` commands, which behave differently in
places:

| Python spelling | In the Go CLI |
|---|---|
| `lola mod rm <name>` | cache only; the Python also uninstalled it everywhere |
| `lola mod init` | refused; without Python flags, hints `lola init` |
| `lola mod info <name>` | refused; hints `lola info <name>` |
| `lola mod add --name`, `--module-content` | unknown flag |
| `lola mod add -n <name>` | `-n` is now `--dry-run` |
| `lola mod ls -v`, `lola mod rm -f` (or `--force`) | unknown flag |
| `lola search --mod` | unknown flag; use `lola cache search` |
| `lola search --market` | unknown flag; see below |
| `lola market set` | refused |
| `lola market add <name> <url>` | `lola market add <source> [<name>]` |
| `lola market ls <name>` | refused; hints `lola market show <name>` |
| `lola market update` (all) | refused; use `lola market update --all` |
| `-a` on `install`, `uninstall`, `list` | unknown flag; use `-t` |
| `-a` on `update`, `sync` | unknown flag; neither takes `-t` |
| `lola install <module> <path>` | path read as a second source; use `-C` |
| `lola uninstall <module> <path>` | path read as a module name; use `-C` |
| `lola sync <path>` | operand is a module name; use `-C` |
| `lola sync --file` | unknown flag |
| `lola uninstall -f` | unknown flag; `--force` exists |
| `--append-context`, `--workspace` | unknown flag |
| `install --hooks-once` | unknown flag; see below |
| `lola completions` | refused; hints `lola completion` |
| `lola -v` (version) | unknown flag; use `lola version` |
| `lola update` (regenerate) | no equivalent; see below |
| `--pre-install`, `--post-install` | accepted, different meaning; see below |

- **`update`.** The Python regenerated assistant files from `.lola/modules/`.
  Neither `lola sync` nor `lola update` renders an edit made there. Edit the
  module's source and run `lola update --fetch`.
- **`--pre-install`, `--post-install`.** The Python required a path inside the
  module and ran it instead of the module's hook. The Go CLI takes a path
  relative to the current directory, asks no consent, and runs the script
  around the module's hook. Planned: consent bound to the script's sha256
  (decided; not yet in lola-go).
- **`--hooks-once`.** The Go CLI is to accept it (decided; not yet in lola-go).

No command searches marketplaces alone. `lola search <query>` searches the
cache and then every fetched marketplace catalog, and `lola market <name>`
shows one marketplace with its entries.

`lola migrate` imports the Python lola's installed state once. `.lola-req`
files are a Python format; the Go CLI's manifest is `.lola/project.yml`.

## Tier vocabulary

One word per tier, in documentation, help and error messages:

| Tier | Location | Word | Never |
|---|---|---|---|
| Source | git, archive, folder, marketplace | source | origin |
| Machine-global | `$XDG_CACHE_HOME/lola/modules/` | cache | registry, store |
| Project | `<project>/.lola/` | project | workspace |

"Registry" is retired for the local tier: `npm config get registry` returns
`https://registry.npmjs.org/`, so the word means the remote everywhere else,
and Lola's remote is a marketplace.

## Verification

- `lola cache add <source>` and `lola mod add <source>` produce identical state
- `lola install <git-url>` on an empty cache leaves the module both cached and
  installed
- `lola install <name>` with `<name>` cached does not fetch, even if a
  directory of that name exists in the working directory
- `lola install <unknown-name>` errors naming the accepted source forms
- `lola install <source>` followed by `lola update <name>` fetches from the
  recorded source
- `lola mod info <name>` and `lola mod init <name>` exit non-zero and name the
  new command
- `lola cache bogsu` exits non-zero rather than listing, per
  [CLI Verb Conventions](cli-verb-conventions.md)
- No occurrence of "registry" meaning the cache remains in the CLI's
  user-facing strings
