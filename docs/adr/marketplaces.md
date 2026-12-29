# ADR: Marketplaces

**Status**: Proposed
**Date**: 2026-12-28
**Last Updated**: 2026-12-28
**Authors**: Trevor Vaughan
**Reviewers**:

## Context

A marketplace is a catalog of modules, each with the source it is fetched
from. Users browse and search it, then install an entry as
`@<marketplace>/<entry>`. The Python lola has this as `lola market`, with its
own YAML catalog format. lola is being rewritten in Go, and the rewrite needs
decisions on three points.

First, which catalog format to document. Claude Code publishes marketplaces
as `marketplace.json`, and users of the Python lola already have YAML
catalogs.

Second, how much to trust a catalog. It is text written by someone else that
names URLs and commits for lola to fetch. It can try to point lola at local
files or at hosts inside the user's network, to pin a commit that nobody
reviewed, or to run code.

Third, what a marketplace name means in a shared project. Each user names
their own marketplaces, so a committed file that relied on a name would
install whatever the reader's catalog of that name lists.

Terms used below:

- **Entry**: one module a catalog offers. **Cache**: where lola keeps what it
  has fetched.
- **Scope**: where an install applies, the user (every project) or one
  project. A project's modules are listed in the committed
  `.lola/project.yml`.
- **Pin**: a commit or checksum that fetched content must match.
- **Consent**: the user's yes before content that can run code is installed.
- **Trust**: the user's acceptance, on their own machine, of what a project's
  file asks lola to install.

## Decision

lola documents Claude Code's `marketplace.json` as the catalog format and still
reads the Python lola's YAML catalogs. A catalog is untrusted input, limited in
what sources and commits it may name. Marketplaces belong to the user, a project
records where each module really came from, and the command stays
`lola market`.

### Catalog formats

- The documented format is `marketplace.json`, at
  `.claude-plugin/marketplace.json` by default.
- YAML catalogs are still read. Both formats become one internal model, so the
  same commands work on both.
- Cursor and GitHub Copilot catalogs are read only when `--path`, an option of
  `lola market add`, names the catalog file:
  `lola market add <source> --path .cursor-plugin/marketplace.json`.
- An entry lola cannot use is skipped on its own, with its reason; the rest of
  the catalog stays usable. A catalog that is unreadable or ambiguous as a
  whole is refused.

### Ownership and storage

- Marketplaces belong to the user and are shared by both scopes. A project
  cannot declare marketplaces; that is deferred.
- `$XDG_CONFIG_HOME/lola/markets.yaml` lists them and is safe to edit by hand.
  Each fetched catalog is kept in `$XDG_CACHE_HOME/lola/markets/`. Losing the
  cache costs one `lola market update --all`.
- A marketplace can be disabled and re-enabled (decided; not yet in lola-go).
  A disabled marketplace stays registered, and its entries are neither listed
  nor installed (decided; not yet in lola-go). `lola market enable` is not that
  re-enable: today it registers a known marketplace.

### Commands

- `market` is the canonical name: help lists `marketplace`, `markets`, `repo`
  and `repository` as its aliases, and `--json` output names the list
  `markets`.
- Its subcommands are `list` (your marketplaces), `show` (one marketplace and
  its entries), `add`, `enable`, `known`, `update`, `rm` and `check` (asks each
  git marketplace's remote whether it has moved). `add` takes the source first,
  then an optional name: `lola market add <source> [<name>]`.
- On a terminal, bare `lola market` opens a picker that can also add, enable,
  check, update and remove marketplaces. `market_picker: false` in lola's
  `config.yaml` turns it off.
- `set` and `search` are refused with a message and, where one can be written,
  the lola command to run instead. Search is the top-level `lola search`,
  which reads the cache and fetched catalogs and never fetches.

### Known marketplaces

`known` lists a short set of catalogs shipped with lola, each pinned to a
fixed commit that lola's list records with a date. `lola market enable <id>`
registers one at that commit. Nothing is enabled by default. The limits of that
pin:

- It covers the catalog, and entries stored in the catalog's own repository.
  An entry in another repository is fetched at what the pinned catalog names,
  which may be a branch.
- The picker can move a marketplace registered at a commit, known or added
  with `--ref <sha>`, to the default branch's head after a confirmation.

### Fetch rules

- A catalog installs and runs nothing. `npm` and `command` sources are listed
  as skipped.
- A `marketplace.json` entry that carries HTTP headers, or declares for
  example hooks or MCP servers, is skipped. A YAML entry with `hooks` is kept,
  and its hooks are ignored with a notice.
- A module's components are read from its own files. Those that run code need
  consent when installed.
- A relative entry (`"source": "./tools/x"` in `marketplace.json`) is a
  directory of the marketplace itself. It is fetched from the marketplace's own
  source, at its commit for a git source. A marketplace added as a single
  catalog file has no directories, so such entries are skipped.
- For an entry that names its own source, git follows no redirect, and each
  redirect of an archive download must pass the same host rule as the original
  URL. `lola cache update` (which refreshes cached modules), and later fetches
  of an entry installed with `--ref`, do not apply this redirect rule.
- `list`, `show <name>` and `search` read what is already cached and do not
  fetch a missing catalog.

### Sources accepted

The table is what lola-go does today.

| Source                           | Named by a catalog entry                         | Marketplace source the user types      |
|----------------------------------|--------------------------------------------------|----------------------------------------|
| `https://`                       | Accepted, except the hosts listed below          | Accepted: git, archive or catalog file |
| SSH (`ssh://`, `user@host:path`) | Skipped until the user allows the host name      | Accepted: git                          |
| Relative path                    | `marketplace.json` only, inside the marketplace  | Accepted: folder                       |
| Absolute path, `file://`         | Skipped                                          | Accepted: folder                       |
| Plain `http://`                  | Skipped                                          | Refused, except on a loopback host     |
| `git://`                         | Skipped                                          | Refused                                |
| `git+https://`                   | Skipped                                          | Refused                                |
| `git+ssh://`                     | Skipped                                          | Refused                                |
| `git+http://`                    | Skipped                                          | Refused                                |
| `git+git://`                     | Skipped                                          | Refused                                |
| `git+ftp://`                     | Skipped                                          | Refused                                |
| URL with a query or credentials  | Skipped                                          | Refused                                |

- A catalog entry may not name `localhost`, an IP address that is loopback,
  link-local, unspecified, private, carrier-grade NAT or site-local, or an IPv4
  address not written as four decimal numbers.
- An SSH entry uses the user's keys, so each marketplace has its own list of
  allowed hosts (`ssh_hosts` in `markets.yaml`). `--ssh-host` on `add`,
  `enable` or `update`, or a question on a terminal, adds one;
  `lola market rm <name> --ssh-host <host>` revokes it. `localhost` and IP
  addresses are always skipped. An SSH user name is allowed, a password is not.

An explicit opt-in will make lola accept plain `http://` in what the user types:
git sources and catalog URLs, `git+http://` catalogs among them (decided; not
yet in lola-go). Its form is not designed, and whether it reaches sources named
by catalog entries is not decided. `git+https://` stays refused while
`git+http://` would be accepted under the opt-in, which the design has to
resolve.

### Installing an entry

- A bare module name that the cache lacks is never resolved from a
  marketplace on its own, even when only one lists it. If the current directory
  holds a directory of that name, lola installs from it. If not, a terminal
  asks which entry is meant; otherwise the install is refused, with one
  `lola install @<marketplace>/<name>` hint for each marketplace that lists it.
- A module installs under its entry's name; content that declares another name
  is refused.
- A project records the entry's real source, ref and path, and its commit and
  digest (a checksum of the content) where the source has them; a folder is
  never pinned. The marketplace's name and source are kept beside them as
  provenance only, so a teammate can sync (`lola sync`, which installs what
  `project.yml` lists) without having the marketplace. An install with `--ref`,
  which names a branch, tag or commit of your choosing, records no marketplace.
- A relative entry may list the skills, commands and agents that form its
  module. The project records that selection, so a teammate's sync installs
  the same. An entry with such lists for another repository is skipped.
- A file that names a module as `@<marketplace>/<entry>` is refused, never
  resolved through the reader's marketplaces.

### Pins

What a catalog can pin:

| Entry                                                  | Pin                                                   |
|--------------------------------------------------------|-------------------------------------------------------|
| `marketplace.json` git (`github`, `url`, `git-subdir`) | `sha`, or a `ref` that is a full SHA                  |
| `marketplace.json` `archive`                           | `sha256`; `sha` and `ref` are silently ignored        |
| YAML catalog                                           | a `ref` that is a full SHA; `sha` is silently ignored |

- A pinned commit must be reachable from the entry's `ref`, or from the default
  branch when it gives none or gives a full SHA. lola checks this before
  caching anything. A `sha256` is checked before the archive is extracted.
- `lola install --ref` replaces the catalog's ref and drops its pin.

How an installed entry moves:

- `lola sync` installs the recorded commit.
- `lola sync --update` and `lola update`, when they fetch, take the catalog's
  new pin only if all of these hold:
  1. the user has a marketplace of the recorded name and source;
  2. it still lists the entry at the same source, path, ref and selection;
  3. at project scope, the entry was trusted before this run.
- Otherwise the entry updates from its own source: the head of its recorded
  ref, or of the default branch. A project's changed pin needs the user's trust
  before it is written.

## Rationale

- **One documented format that others already publish.** Reading
  `marketplace.json` gives users existing catalogs without conversion. Keeping
  the YAML reader means Python users keep theirs.
- **A catalog is untrusted input.** It is browsed data, so it gets no way to
  execute code and only the narrowest kind of network access. Consent to run
  code is asked where content is installed, not where a catalog is added.
- **Pins must mean something.** Git hosts can serve a fork's commit through the
  upstream URL, so a commit is accepted only if the branch or tag the entry
  names, or else the default branch, actually contains it.
- **Names are personal, sources are shared.** Recording the real source stops
  one user's catalog from deciding what another installs.
- **One bad entry must not cost the others** in a catalog the user does not
  control.

## Consequences

### Positive Consequences

- Claude Code marketplaces and existing Python YAML catalogs both work.
- A teammate who trusts the project's entries reproduces an install without
  adding any marketplace, except for a relative entry of a folder marketplace.
- A hostile catalog cannot run code or read local files through a source.
- For an entry that names its own source, the install is not redirected to a
  URL whose host is written as a private IP address. Only the host as written
  is checked: a host name that resolves to a private address passes. A relative
  entry follows the redirects of the marketplace's own source.

### Negative Consequences

- Entries that name absolute paths, `file://` URLs, plain `http://`, `git://`
  or `git+` URLs, or SSH hosts the user has not allowed are skipped.
- Off a terminal, a bare name no longer installs from a marketplace, as it did
  in the Python lola; the user names `@<marketplace>/<name>`.
- The committed `project.yml` carries each marketplace's source, which can
  publish a private catalog URL or a path under the user's home directory.
- A relative entry of a folder marketplace records that folder's path. A
  teammate's `lola sync` then fails as a whole, installing none of the other
  entries either.
- `sha` in a YAML catalog, and `sha` or `ref` on an archive entry, are ignored
  with no notice, so a publisher may believe an entry is pinned when it is not.
- `project.yml` does not record that a commit was a catalog pin: without the
  marketplace, `lola sync --update` moves past it once the change is trusted.
- Cached catalogs stay stale until `lola market update`, or an update of an
  entry installed through them, fetches them.
- A catalog entry that names a git repository must give its final URL, since
  redirects are not followed.
- `lola list` shows no marketplace version for an installed module.
- Python users relearn some spellings: the operand order of `add`, no
  `market set`, and the plain git URL with `--path` in place of a `git+` URL.
- The shipped list of known marketplaces is a maintenance duty. Being listed
  is not an audit of the modules an entry points to.

## Alternatives Considered

### Alternative 1: Rename `market` to `repo`

- Description: The [Go migration ADR](go-migration.md) planned to rename
  `market` to `repo`, following package manager terminology.
- Pros: Familiar to users of system package managers.
- Cons: Breaks the command Python users know. A catalog is not a repository of
  packages, and "repo" already suggests a git repository, which is only one of
  the source kinds.
- Reason for rejection: The rename was not made. The command stays
  `lola market`, and `repo` and `repository` are accepted as aliases.

### Alternative 2: Keep the YAML catalog as the documented format

- Description: Continue with lola's own format and convert others to it.
- Pros: No change for Python catalog authors.
- Cons: Every publisher of a `marketplace.json` would need a second file.
- Reason for rejection: An existing published format serves more users.

### Alternative 3: A pluggable repository extension interface

- Description: Catalog handlers as extensions, with the YAML catalog built in.
- Pros: Third parties could add formats.
- Cons: A plugin boundary that handles untrusted input and network access, for
  two formats that are both built in.
- Reason for rejection: Not needed for the formats in use.

### Alternative 4: Accept the Python command forms

- Description: Keep `add <name> <url>` and `set --enable|--disable`.
- Pros: Old scripts keep working.
- Cons: Two spellings for each action, in help, completion and hints.
- Reason for rejection: Python CLI compatibility is not a goal.

## Implementation Notes

- `lola migrate`, which converts a Python lola setup, registers its enabled
  marketplaces once, under their names where lola can use them, lists the ones
  it cannot register, and translates their `git+` URLs.
- The behaviour marked "decided; not yet in lola-go" (disabling a marketplace,
  and the opt-in for plain `http://`) was decided for the contribution. These
  changes are to be made in lola-go before the code that implements this ADR
  is contributed. Their command and setting names are not designed yet.

## References

- [Go migration ADR](go-migration.md), which planned the `repo` rename.
- #205, repo extension interface and built-in YAML catalog. This ADR keeps the
  `market` name and has no extension interface.
- #213, `lola repo`, list, search and completions. This ADR differs on the
  command name and has no `set`.
- #69, module info from a marketplace: `lola info @<marketplace>/<entry>`.
- #217, installing `@<marketplace>/<module>` a second time fails. In lola-go
  the second run succeeds and reports that the module is up to date.
