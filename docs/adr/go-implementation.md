# ADR: Go Implementation

**Status**: Proposed
**Date**: 2026-12-28
**Last Updated**: 2026-12-28
**Authors**: Trevor Vaughan
**Reviewers**:

## Context

The Go Migration ADR decided to rewrite Lola, the Python package manager for
AI assistant context, in Go. It planned a feature-for-feature port with these
parts:

- the same commands, except that `market` would become `repo`;
- a named set of libraries;
- skill images in OCI container registries, and signature verification.

The "Go Migration Feature Parity" milestone on the upstream repository,
LobsterTrap/lola, also assumed that the Go CLI would keep the Python `~/.lola/`
layout.

A complete rewrite now exists, called lola-go here. Its libraries, test and
release tooling, on-disk layout and command line differ from that plan. This
ADR is proposed on the premise that the existing Go implementation is
contributed as it is and the ADRs it no longer matches are replaced.

Terms used below:

- A **module** is a package of skills, commands, agents, rules (instructions
  that apply in every session), MCP servers and hooks.
- A **target** is one assistant integration, such as Claude Code or Cursor.
- The **cache** is where lola keeps fetched modules.
- A **marketplace** is a catalog of modules, managed with `lola market`.
- An **install hook** is a module's script that lola runs before or after
  installing it. A **runtime hook** is one the assistant runs while you use it.

## Decision

**The existing Go implementation replaces the Python one, and Python is removed
once the pull requests that contribute it have landed.** It is a new command
line with new state locations: compatibility with the Python CLI is not a
goal, and `lola migrate` moves a user's installed modules over once.

### Shape

- `lola` is one self-contained binary, with no runtime to install, for Linux,
  macOS and Windows on amd64 and arm64. The release build disables CGO. The
  Linux binary is statically linked; the macOS binary links the system
  libraries. lola runs the `git` command for git sources, to apply ignore rules
  to a folder source inside a git work tree, and on the user's project. It also
  runs installed assistant programs to read their versions.
- There is no public Go API. Program code is under `cmd/lola` and `internal/`,
  with a vendored Liquid under `third_party/`. A public `pkg/sdk` is deferred
  on purpose: a public contract is hard to change, so the internal interfaces
  are left free to settle first. Issues #199 to #205 ask for one; this ADR
  does not close them.
- lola uses the `git` CLI, not a Go git library, so the user's credential
  helpers and SSH agent keep working. It switches off git hooks, fsmonitor,
  the `ext` transport and LFS filters on every git command it runs.
- `market` stays the command name, with `repo` and `repository` as aliases.
  The planned rename to `repo` is dropped.
- `mod` becomes `cache`: the Python `mod` commands are under `lola cache`, and
  `mod` still works as an alias. `mod init` is now `lola init` and `mod info`
  is `lola info`.
- The Go version is 1.26.

### Direct dependencies

The standard library is used wherever it is sufficient. Indirect dependencies
are listed in `go.mod`, marked `// indirect`.

| Dependency | Used for | Why not the standard library |
|------------|----------|------------------------------|
| `spf13/cobra`, `spf13/pflag` | Commands, flags, completion | `flag` has no command tree, aliases or shell completion |
| `charm.land/bubbletea`, `bubbles` | Pickers and the output viewer | No terminal UI, key bindings or scrolling views |
| `charm.land/huh` | Prompts, with a line-based accessible mode | No interactive forms |
| `charm.land/lipgloss` | Colour and layout | No terminal styling |
| `charmbracelet/x/ansi` | Width and truncation of styled text | `len` counts escape sequences and ignores display width |
| `golang.org/x/term` | Terminal detection and size | No portable terminal API |
| `go.yaml.in/yaml/v3` | Module manifests, settings, catalogs | No YAML parser |
| `BurntSushi/toml` | Decoding and encoding assistant TOML files | No TOML parser |
| `pelletier/go-toml/v2` | Locating TOML tables, to edit in place | Keeping the user's bytes needs a position-aware parser |
| `tailscale/hujson` | Editing JSON with comments | `encoding/json` rejects comments and drops them on rewrite |
| `gofrs/flock` | File locks between lola processes | No portable lock API that covers Windows |
| `golang.org/x/mod` | Comparing assistant versions (`semver`) | No semantic version comparison |
| `osteele/liquid` | Templates in module content | `text/template` can call methods on the data passed to it |
| `onsi/ginkgo`, `onsi/gomega` | Tests only | `testing` has no matchers or asynchronous assertions |

`liquid` is vendored in `third_party/liquid` at v1.9.2 with one source patch,
which stops chained trimmed output from growing memory past lola's output cap.
Vendoring hides it from `govulncheck`, so its advisories are checked by hand
before each release.

`.tar.xz` support will add one dependency (decided; not yet in lola-go),
subject to vetting.

Viper, pterm, gin and go-git, which the Go Migration ADR named, are not used.

### Tests, build and release

- Specs are Ginkgo suites with Gomega matchers, beside the code.
- End-to-end suites are Venom YAML files that run a CGO-disabled build in a
  container (podman or docker).
- Taskfile (`task`) replaces the Makefile for build, lint and test.
- `scripts/dist` builds releases, and `task release:bump` generates the
  changelog and tag notes with git-cliff. A `release.yml` workflow publishes
  the releases and attests build provenance. GoReleaser is not used.

### Compatibility and migration

- Python CLI compatibility is not a goal. Commands and flags may differ.
- `lola migrate` imports the Python lola's `~/.lola` state once. No other
  command reads that state.
- lola's user-level state lives in the XDG base directories (the standard
  per-user directories, such as `~/.config` and `~/.local/share`), and project
  state in the project's `.lola/`. This replaces the milestone's premise of the
  same `~/.lola/` layout.
- The Python lola will get a final PyPI release with a deprecation notice that
  points to the Go binary.
- Tagging the last Python release (`v0.x-python-final` in the Go Migration ADR)
  is left to the maintainers when the final PyPI release is cut.

### Changes existing users will notice

The CLI ADRs, proposed separately, record renamed flags and operand order; the
bullets here are not the full list of changes.

- **Consent.** lola asks before it runs a module's install hooks, which Python
  ran unasked, or installs its runtime hooks. `sync` asks before it accepts
  changed content in a project's committed entries; `update` applies an
  upstream change to user-scope entries, and to those from the user's own
  profiles, without a trust question. Without a terminal, CI passes
  `--trust=<kinds>`,
  and `--unseen` for content lola has not shown.
- **Scope.** With no `.lola/` project at or above the current directory and no
  configured default, `install` without a terminal refuses until given
  `--project`, `--user`, `-C` or `--scope`.
- **Hooks** run in lola's copy of the module, not the project directory, and
  must be executable files with a `#!` line.
- **Sources.** `--ref` refuses an abbreviated commit SHA, a folder source is
  not searched at depth, uppercase module names are refused, and a lola YAML
  catalog's `http://`, `git://` and local entries are skipped.

### Out of scope

Sigstore signature verification, OCI registries as module sources (the planned
`skillimage` library), and a `lola serve` HTTP server are not part of this
implementation. Taking one up later needs its own decision.

## Rationale

- The Go Migration ADR chose Go; this ADR does not revisit that choice.
- A self-contained binary installs without a Python runtime.
- A rewrite is the time to fix unsafe or confusing behaviour, which keeping the
  old command line and shared state would preserve. Two tools sharing one state
  would also have to understand each other's formats indefinitely.
- Every dependency adds attack surface and maintenance, so each must do
  something the standard library cannot.
- Internal packages can change while the port settles; a published API is hard
  to withdraw.

## Consequences

### Positive Consequences

- Users download one binary. Only git sources require another program, `git`.
- `lola migrate` moves Python users over, and replaced files can be restored
  from the trash.

### Negative Consequences

- Scripts and habits built on the Python command line need updating.
- Nothing outside this repository can extend or embed lola, or import it as a
  Go library, until a later ADR defines a public interface.
- Releases carry no SBOM and no Homebrew or Scoop packages, which the Go
  Migration ADR planned.
- Release tooling and the liquid copy are ours to maintain, including its
  manual advisory check.
- Contributors need Go.
- `lola migrate` installs a module again from its source only for a supported
  assistant that is installed or set up on this machine, or that `--map-target`
  names, and from a source lola accepts and can fetch; a branch or unpinned
  source installs at its current head. Changed content from such a git source,
  or from an archive URL, needs `--trust=entries` or a yes; local folders,
  local archive files, tags and full SHAs are not gated (read from the code,
  not run).
- By default `lola migrate` moves some files it does not replace to its trash,
  and then `~/.lola`. It stays if a record, a destination or an enabled
  marketplace could not be migrated, or if lola finds another reason to keep
  it, such as other files, files git tracks or a reference to it. It moves even
  when a disabled marketplace is left unregistered or a module added with
  `mod add` but never installed was neither imported nor reported.
- While `~/.lola` remains, lola sees a project at the home directory. From a
  directory below it that has no `.lola/` of its own, an install is refused
  unless user scope or another directory is chosen, with `--user`,
  `--scope user` or `-C`, or when lola asks on a terminal.
- Without a working `git`, a folder source inside a git work tree is copied
  with its ignored files, `.env` included.

## Alternatives Considered

### Alternative 1: Implement the Go Migration ADR as written

- Description: Port feature for feature with viper, go-git, pterm, gin,
  GoReleaser, `skillimage` and `sigstore-go`, keeping the commands apart from
  `market` becoming `repo`, and the `~/.lola/` layout.
- Pros: Few user-visible changes; less release tooling to own; OCI and
  signature verification included.
- Cons: A much larger dependency tree; unsafe behaviour carried over; adopting
  it now would mean redoing the existing rewrite.
- Reason for rejection: It contradicts the premise of this ADR (see Context),
  which contributes the existing implementation.

### Alternative 2: Stay on Python

- Description: Continue in Python and ship a bundled executable.
- Pros: No migration for users or contributors.
- Cons: The interpreter still ships inside.
- Reason for rejection: Does not meet the distribution goal that started the
  migration.

## Implementation Notes

- Code lands as a series of reviewable pull requests, each building and passing
  its tests. Python and its CI stay until the last one removes them.
- Behaviour described as not yet in lola-go lands test first, before or with
  the affected code.
- The xz library is chosen, vetted and approved before it is added.
- Publishing the final PyPI release is a maintainer action.

## References

- [Go Migration ADR](go-migration.md), deprecated by this one
- [Issue #216](https://github.com/LobsterTrap/lola/issues/216), releases with
  GoReleaser: this ADR uses `scripts/dist` instead
- [Issue #198](https://github.com/LobsterTrap/lola/issues/198), end-to-end
  tests with godog: this ADR uses Venom instead
- [PR #111](https://github.com/LobsterTrap/lola/pull/111), the project
  structure proposal that this layout overtakes

## Behaviour compared with the Python lola

These lists are part of the decision: they record what is dropped, how symlink
handling changes, and what lola-go must still gain.

### Not carried over

#### Security tightening

- Install hooks named by a marketplace catalog do not run: a catalog must not
  run code.
- Source URLs with credentials, a query or a fragment are refused: the URL is
  written to a committed file.
- A folder source's symlinks are followed only when they are relative and stay
  inside it: an outside link would copy the user's other files.
- `lola init` (Python `mod init`) has no `--force`: deleting an existing
  directory is destructive.
- `market add` refuses a catalog URL with a query such as `?token=`: the secret
  would be stored in a settings file. A private catalog needs a git URL or a
  folder.

The transports `git://`, `git+git://` and `git+ftp://` are also refused,
because they are unauthenticated. Plain `http://` will be accepted with an
opt-in (decided; not yet in lola-go).

#### State and scope

- `uninstall` does not reach into every project where a module is installed:
  there is no global registry of projects.
- `list` shows the current project and user scope only: state lives in each
  project's `.lola/`.
- `list` does not flag installations whose project is gone: no record outlives
  its project.
- `list` has no special case for unreadable project paths, for the same reason.
- `list` shows no marketplace version: the commit or content digest lola pins
  identifies the installed content exactly.
- `sync` does not read `.lola-req` (the Python list of required modules), so
  its version ranges have no equivalent.

#### Module formats

- A module's `AGENTS.md` is not written into `CLAUDE.md`, `GEMINI.md`,
  `AGENTS.md` or Copilot's instruction file: those files are the user's.
- `install --append-context` is gone: rules files replace instruction blocks.
- A command without a description installs: Python refused it although its own
  message only recommended one.

#### Targets

- Cursor commands are not written to `.cursor/commands/`. lola reports the
  skip.
- Copilot prompt files are not installed at user scope: lola-go's Copilot
  target spec records that they live in the VS Code profile, not in a file lola
  can name.
- A Copilot skill's `globs` is not rewritten to `applyTo`, and nothing
  replaces it: lola writes every Copilot rule with `applyTo: "**"` and refuses
  `paths:` on a rule, so file-scoped activation is lost.

#### CLI surface

- A `--pre-install` or `--post-install` script no longer replaces the module's
  own hook: both run, the user's script around the module's. A module whose
  pre-install hook the user does not consent to is not installed.
- `lola cache add` (Python `mod add`) has no `--name`: a name that differs from
  the manifest breaks sharing.
- `lola init` has none of the `mod init` switches for choosing components: a
  small scaffold needs none.
- `lola init` refuses an invalid directory name instead of rewriting it, and
  says what to do.
- `-v` is not short for `--version`: `-v` means verbose elsewhere.
- A skill whose name another module already uses cannot be installed as
  `<module>_<skill>`: the install is refused, because a renamed skill breaks
  references.
- A conflicting command or agent cannot be renamed, for the same reason.
- `search` and `lola market <name>` (Python `market ls <name>`) do not fetch a
  missing catalog: a read should not use the network.

### Symlinks

- Python replaced a symlink at, or inside, a skill directory with a real one
  (issue #226). lola keeps writing through links instead, whoever created them,
  a link committed to a repository included, even to a place outside the
  project.
- lola will never treat as its own a file it did not write, when that file
  resolves outside the project, or at user scope outside the directory the
  assistant's user files live under, usually the home directory (decided; not
  yet in lola-go).
- `uninstall` will never delete such a file (decided; not yet in lola-go).
- Default output will show where a symlink redirects a destination (decided;
  not yet in lola-go).

These guards will not restore the protection from issue #226: writing through a
link can still change a file outside the project, for example with `--force`.

### Carried over by changes to lola-go

All of these are decided; none is in lola-go yet.

- A folder source will never copy `.env`, virtual environments, tool caches or
  the rest of the Python exclusion list.
- An agent's `tools` list written for another assistant will be converted to
  the form Claude Code reads; if it cannot be, lola will skip the agent there.
  Today `--force` renders an agent whose tool list the target cannot enforce,
  without the restriction.
- lola will show a `--pre-install` or `--post-install` script and ask before
  running it, and ask again when its content changes. Its path will stay
  relative to the directory lola runs in, as it is today.
- Plain `http://` git sources will be accepted only with an explicit opt-in.
- The same opt-in will cover catalog files fetched over plain `http://`.
- The same opt-in will cover `git+http://` catalog URLs.
- A marketplace will be able to be disabled and kept.
- New commands will disable and enable it; `market set`, which lola-go refuses,
  stays refused.
- `install --hooks-once` will run install hooks once for all targets.
- `.tar.bz2` and `.tar.xz` sources will be accepted.
- A module holding only `AGENTS.md` will be accepted: when it is added to the
  cache, the file will become a rules file under `rules/`.

The rest concern plugins (modules in the Agent Plugins format), MCP servers,
skill descriptions and `search`. A plugin keeps files meant for one assistant
in a directory such as `com.github.copilot`; `dev.getlola` reaches every target.

- An `AGENTS.md` in such a directory, `dev.getlola` included, will be found
  even when the plugin manifest does not list it.
- Components under `com.cursor.editor` (Cursor), `com.github.copilot`
  (Copilot), `com.openai` and `com.openai.codex` (Codex) will be installed.
- A plugin's local (stdio) MCP server will start in the plugin's directory, on
  assistants that let a working directory be set.
- `${env:VAR}` in an MCP server definition will become `{env:VAR}` for
  OpenCode.
- A skill without a description will draw a warning for Claude Code.
- `search` will match skill, command and agent names.
