# ADR: Profiles

**Status**: Proposed
**Date**: 2026-12-28
**Last Updated**: 2026-12-28
**Authors**: Trevor Vaughan
**Reviewers**:

## Context

The Python lola installs and uninstalls modules one at a time, into user or
project scope. A `.lola-req` file lists modules for `lola sync` to install,
but `lola sync` does not remove what you no longer want.

People who keep different module sets for different work (a Go set, a
documentation set, and a few modules they always want) have to install and
uninstall by hand or wrap lola in scripts. Every module that stays installed
takes space in the assistant's context. Issue #223 asks for "loadouts": a base
set that is always loaded, plus task-specific sets loaded and unloaded as a
group, without one set's removal taking a module another still needs. Issue
#28 asks for groups of modules that install together.

This is a new feature and replaces no earlier ADR.

## Decision

lola gets profiles: named sets of modules. Each scope (user or project) always
loads a base and at most one profile over it, and where both list a module the
profile's entry replaces the base's. `lola profile` changes which one is on,
installing and removing only the affected modules.

### Terms

- **Scope**: where lola installs. User scope is your home directory; project
  scope is one project, with lola's files in `.lola/`.
- **Manifest**: `.lola/project.yml`, the committed list of what a project
  always installs.
- **Profile**: a named file of module entries, kept apart from the manifest.
  An entry says which module to install, from where and at what version, as a
  manifest entry does.
- **Selection**: the components of one module to take or leave out. In a
  profile they are the entry's `only:` and `skip:` lists.
- **Layer**: one file of entries that a scope loads: its base, or a profile
  over the base.
- **Base**: the layer that is always loaded. At user scope it is your profile
  named `default`; at project scope it is the manifest.
- **Active profile**: the one profile that is on over the base of a scope.
- **Bundle**: a profile that lists other profiles, its members, instead of
  modules.
- **Project profile**: a profile committed in `.lola/profiles/<name>.yml`,
  usable only in that project.
- **Remote profile**: a profile fetched from a git repository or an https
  archive and kept on your machine for every scope.
- **Trust**: your recorded approval of content that came with a project or a
  download, asked before lola uses it (`--trust=<kind>` gives it off a
  terminal).
- **Pin**: a recorded commit or content digest, so that what installs is what
  was recorded.
- **Hooks**: scripts a module asks to have run, at install or by the assistant
  while it works.

Your own profiles are `$XDG_CONFIG_HOME/lola/profiles/<name>.yml`
(`~/.config/lola/profiles/` by default); remote ones are kept under
`$XDG_DATA_HOME/lola/profiles/<name>/`. When a name alone would be ambiguous,
write `user:<name>`, `project:<name>` or `remote:<name>`.

### A base plus at most one active profile

Each scope loads its base and at most one active profile. To combine two
profiles you make a bundle. A scope can use your own profiles and remote ones;
a project can also use its own. User scope and each project have their own
active profile, so what is on at user scope stays installed while you work in a
project. The choice is recorded in `lock.json`, lola's uncommitted record of
what it installed (`$XDG_STATE_HOME/lola/lock.json` at user scope,
`.lola/lock.json` in a project). Committing a project therefore does not pass
your choice to anyone else.

`base` is reserved: no profile has that name. The name `default` is only for
user scope's base: a project cannot define a profile of that name, and an entry
from a project reaches your `default` only through a command you run.

### Precedence

Layers load lowest first. When two list the same module, the later entry wins
**whole**: no field is merged between layers, and lola prints a notice when the
entries differ. One thing outside the layers still applies: `selections.yaml`,
your own file of components not to install. Its global `skip:` is applied to
the winning entry, a profile's included (a manifest entry also takes the
project's section).

A profile cannot remove a module from the base. It can replace the base's entry
with one whose `only:` or `skip:` leaves out some or all of the module's
components. To have a module in only some profiles, move it out of the base.

### Example

Your base, `~/.config/lola/profiles/default.yml`:

```yaml
version: 1
targets: [claude-code]      # assistants for entries that name none
modules:
  - name: style
    source: https://github.com/example/style
    ref: v1.0.0
```

A profile over it, `~/.config/lola/profiles/go.yml`:

```yaml
version: 1
targets: [claude-code]
modules:
  - name: style             # also in the base: this whole entry wins
    source: https://github.com/example/style
    ref: v2.0.0
    skip: [skill/draft*]
  - name: go-test
    source: https://github.com/example/go-test
    ref: v1.0.0
```

After `lola profile switch go`, `style` comes from `go.yml` (`v2.0.0`, without
its `draft` skills), not from the base, and `go-test` is added.

### Bundles

A bundle is written with `bundle: [go-review, docs]` in place of `modules:`; a
file with both is refused, and `lola profile split` separates it. Members load
in the order listed, depth-first through nested bundles, so a later member
wins. A profile reached twice keeps its first place. Cycles are refused, and
nesting and size are bounded (8 levels, 64 profiles, 64 bundles).

A project's bundle never takes a profile of yours. A bare name the project
lacks means the remote profile you have kept, so what it installs can differ
between machines.

### Project profiles

A project profile arrived with the project, so lola treats it like the
manifest: its entries, its file-wide `targets:` and a bundle's member list are
reviewed and trusted before they are used (see the `trust-and-consent` ADR).
Committing a profile turns nothing on. Local folders it names must be inside
the project, and lola refuses a symbolic link at `.lola/`, `.lola/profiles/`
or the file.

lola asks no trust question about your own profiles. It therefore copies or
moves an entry from a project's files into one of your profiles only when both
hold:

- the entry is installed as you trusted it;
- its source is not a local folder inside a project.

A `git pull` may add a project profile with the same name as your profile that
is on. Yours stays on. `on`, `switch` and `show` then refuse the plain name as
ambiguous; `off <name>` accepts it and turns off the one that is on.

### Remote profiles

`lola profile add <source> <name>` fetches a profile, shows it and the content
of every module it lists, and asks before keeping it. Off a terminal it needs
`--trust=profiles`. Adding turns nothing on.

- What you accept is pinned: a digest of the profile file and, for a git
  source, the commit. lola refuses to use a kept file that no longer has that
  digest.
- Every entry in it must carry its own pin. `lola profile update` changes the
  kept profile, after showing the changes and asking.
- The source and every entry must use `https://`, `ssh://` or git's
  `user@host:path`. lola refuses:
  - local paths, plain `http://`, `git://` and `localhost`;
  - IP addresses that are loopback, link-local, unspecified, private,
    carrier-grade NAT or site-local;
  - IPv4 addresses not written as four decimal numbers;
  - URLs with a query, a fragment or credentials (an `ssh://` user name is
    allowed).

  Host names are not resolved for this check.
- When you turn it on, directly or in a bundle of yours, lola does not ask you
  to trust its entries again. When a project's bundle names it, the project
  reviews its entries with that bundle.
- Accepting it approves the MCP servers in its modules: commands the assistant
  will launch, written into its configuration with no further question. Hooks
  are still asked about separately.
- A remote profile is read-only and cannot be a bundle. Its entries take no
  `only:`, `skip:`, `market:` or `components:` key. A local profile with the
  same name shadows it.

### Turning profiles on and off

`on`, `off` and `switch` apply at once and change only the modules the switch
affects: a module another layer still wants stays installed. Other pending
changes are left to `lola sync`, the command that brings a scope's installed
files up to date with its base and profile. Removing files asks first; off a
terminal it needs `-y` or `--force`, and the run may also need `--trust`.

`switch` never asks which profile, while `on` asks when another is on, except
for `project:<name>` over a same-named one.

`lola install` and `lola uninstall` write to the active profile when it is
yours or the project's (under a bundle, to a member), else to the base, unless
only a lower layer has the module; `--profile <name>` picks another.

## Rationale

- With one base and one active profile, "what is loaded?" has one answer.
- The later entry winning whole means no installed entry is assembled from
  fields of several layers.
- The profile must win over the base where both list a module, or switching
  would change nothing there.
- Bundle members are ordinary layers, merged by the same rule, so combining
  profiles needs no second mechanism.
- lola, not a wrapper script, does the switching: it already records which files
  each module installed, so it knows what is safe to remove.
- Local names beat fetched ones, so your own file never loses to a download.

## Consequences

### Positive Consequences

- One command replaces a set of installed modules with another, so the
  assistant need not load sets your current work does not use.
- A team can commit profiles for different kinds of work; each member chooses
  one, and changes to them are reviewed.
- A set can be shared as a repository and stays at the reviewed version until
  you accept an update.

### Negative Consequences

- There are more concepts and files to learn than "installed or not".
- One profile is on per scope; combining profiles in a scope needs a bundle.
- An override replaces the whole entry, so settings such as template variables
  from the lower layer are dropped. lola says so, but the user must copy them.
- lola does not resolve a remote profile's host names: a name or redirect that
  points inside your network is still fetched.
- A remote profile you accept installs wherever you turn it on without a
  further trust question about its entries, including its modules' MCP servers,
  which run arbitrary commands.
- `pins.yaml`, lola's file of your user-scope versions and remote profiles,
  restores a remote profile missing from this machine with no question and no
  `--trust`. Whoever writes the file chooses that profile's source and digest.
- `lola profile on project:<name>` replaces a same-named profile of yours or a
  remote one without asking whether to replace it.
- With your own profile on, `lola install` in a project edits that profile in
  your home directory, which user scope and other projects share.
- A project's bundle can depend on your machine: a bare name the project lacks
  means the remote profile you have kept.
- Turning a profile off removes files. lola asks first, but `--force` also
  removes files you edited (they go to lola's trash).
- Groups published by a marketplace and dependencies between modules are not
  provided, so #28 is only partly met.

## Alternatives Considered

### Alternative 1: Groups in marketplace catalogs

- Description: the #28 proposal, `groups:` with `depends_on:` in marketplace
  YAML, installed by `lola group install`.
- Pros: curators publish sets; dependencies resolve.
- Cons: a user cannot compose a set without publishing it; installing is not
  switching; needs version constraints and a resolver.
- Reason for rejection: it does not solve loading one set in place of another.

### Alternative 2: Several active profiles in an ordered list

- Description: turn on any number of profiles; order decides conflicts.
- Pros: no bundle files.
- Cons: the winner and the destination of an edit depend on hidden order.
- Reason for rejection: a bundle states the order in a file that can be read.

### Alternative 3: The manifest overrides the profile

- Description: the base is the last word on any module it lists.
- Pros: a project's list is never changed by a personal choice.
- Cons: switching profiles cannot change a module the base also lists.
- Reason for rejection: switching must have an effect, and the override is
  announced and local to the checkout.

### Alternative 4: Merge entries field by field

- Description: an upper layer changes only the fields it sets.
- Pros: shorter overrides.
- Cons: the result exists in no file; hard to review and to trust.
- Reason for rejection: replacing whole entries is predictable.

### Alternative 5: Symlink farm or wrapper scripts

- Description: the approaches named in #223.
- Pros: no new file formats.
- Cons: it is not established that every assistant follows links; a wrapper
  does not know which files are shared or edited and can race another run.
- Reason for rejection: switching runs as one locked apply inside lola.

## Implementation Notes

- The design is implemented in the Go lola and is contributed with it (see the
  `go-implementation` ADR). It is not added to the Python lola.
- There is nothing to migrate: the Python lola has no profiles.
- Where recorded versions, locks and `pins.yaml` (which carries your profile
  versions and remote profiles to another machine) live is decided by the
  `state-and-reproducibility` ADR.
- Command naming and aliases follow the `cli-verb-conventions` ADR.

## References

- Issue #223: loadouts, a base plus task-specific sets of modules.
- Issue #28: group install with dependency resolution.
- Related ADRs: `go-implementation`, `trust-and-consent`,
  `state-and-reproducibility`, `cli-verb-conventions`, `marketplaces`.
- User guides contributed with the Go code: profiles, bundles and remote
  profiles.
