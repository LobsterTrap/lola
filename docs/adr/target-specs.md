# ADR: Target Specs

**Status**: Proposed
**Date**: 2026-12-28
**Last Updated**: 2026-12-28
**Authors**: Trevor Vaughan
**Reviewers**:

## Context

A *target* is an assistant lola installs modules into: Claude Code, Cursor and
so on. In the Python lola each target is a class in a hardcoded registry, so
supporting a new assistant, or following a change in an existing one, takes a
code change and a release.

Three proposals set out to fix this with *extensions*, code that plugs into
lola. [Extension Architecture](extension-architecture.md) planned an
`extension.yaml` manifest and a subprocess protocol for five extension kinds
(target, marketplace, runtime, source and scan).
[Extension Sandboxing](extension-sandboxing.md) planned how to confine that
third-party code. A third, proposal #221, made every target and source a
separate program loaded through `hashicorp/go-plugin`.

The Go rewrite of lola, lola-go (the `go-implementation` ADR), takes none of
these. What differs between assistants is mostly facts: which directory holds
skills, which file holds MCP servers, which frontmatter keys are read. Those
can be data, so that adding an assistant runs no third-party code.

## Decision

Each target is described by a declarative YAML file, built in or supplied by the
user, that names compiled Go code. lola loads no third-party code, so every
extension kind is retired: target, source, marketplace, runtime and scan.

### A target is a declarative spec

A target is a YAML *spec*. It records facts about one assistant:

- `roots`: the directory lola writes into, per scope (project or user).
- `detect`: how lola sees that the assistant is set up or installed.
- `probe`: how lola reads the installed version, by running a command (`exec`)
  or reading a file (`file`).
- `layout`: where each artifact kind goes and which *mechanism* writes it. The
  kinds are skill, command, agent, MCP server, rule (always-on instructions)
  and runtime hook (a command the assistant runs on its own events).
- `kinds`: which frontmatter keys each kind accepts, requires or ignores.
- `behaviors`: constructs in a command body that the assistant treats
  differently from Claude Code.

A spec may hold several *eras*, one per range of assistant versions. For a
target with more than one, lola renders for the version declared in
`target_versions`, a setting in `.lola/project.yml` at project scope and
`$XDG_CONFIG_HOME/lola/config.yaml` at user scope. With none declared, the
result depends on the command and where it runs: `install` can ask, record the
installed version or refuse, and `sync` and `check` use the newest era.

Once a version is declared, the installed version only adds findings (messages
about what may be lost, below), so teammates on different versions do not
rewrite each other's committed files.

A mechanism is compiled Go code with parameters, such as "write one Markdown
file per command" or "merge servers into a JSON object". A spec names
mechanisms; it cannot define one.

### Built-in targets

| Id            | Assistant                                          |
|---------------|----------------------------------------------------|
| `claude-code` | Claude Code                                        |
| `gemini-cli`  | Gemini CLI                                         |
| `opencode`    | OpenCode                                           |
| `cursor`      | Cursor                                             |
| `copilot`     | GitHub Copilot                                     |
| `windsurf`    | Windsurf                                           |
| `codex`       | Codex                                              |
| `openclaw`    | OpenClaw workspaces; skills only                   |
| `agents`      | the shared `.agents/skills` directory; skills only |

`copilot` replaces the Python `copilot-cli` and `copilot-vscode`;
`lola migrate` maps both to it. `windsurf`, `codex` and `agents` are new.

`agents` has no program to detect, so lola offers it only where
`.agents/skills/` exists or when it is named.

When `agents` or `codex` is among a module's targets, lola writes each skill
once, to `.agents/skills`. Cursor, Gemini CLI, OpenCode, Copilot, Windsurf and
OpenClaw read that directory and get no copy in their own. Under `--force`, a
skill the shared directory's target skipped is written to their own
directories.

`openclaw` writes into one workspace's `skills/` directory. At project scope
the workspace is the project; at user scope it is the default,
`~/.openclaw/workspace`.

### Users add and replace targets

lola reads `*.yaml` files from `$XDG_CONFIG_HOME/lola/targets`
(normally `~/.config/lola/targets`).

- A new id adds a target.
- A built-in's id replaces that spec whole; nothing is merged. lola says so
  with a note on stderr (not in `--json` or `--plain` output) and a finding.
- A `.yaml` spec that cannot be loaded stops every command, naming the file,
  the problem and the fix; lola does not fall back to the built-in.
- A `.yml` file is refused. A file with any other suffix (`.YAML`, for one), or
  a `.yaml` symlink that points nowhere, is skipped without a message, so a
  built-in it was meant to replace stays in use.

Some rules stay in lola, whatever a spec says. In particular, `hooks` and
`mcpServers` in a skill's, command's or agent's frontmatter run code:

- Where the spec sets up user consent for that key in that kind of artifact
  (the `trust-and-consent` ADR), as Claude Code's does for hooks, lola asks. If
  the user declines, the whole skill, command or agent is skipped.
- Elsewhere lola drops the key with a warning and installs the rest.

MCP servers listed in a module's `mcps.json` are different: `install` writes
them without a consent question.

### What a target cannot express is a finding

A *finding* is a message, with a severity, about something a target drops,
adapts or cannot express. An artifact a target cannot use is skipped for that
target with a finding, and the rest of the module installs. It is never an
error. A user who wants a loss to fail the run passes `--strict` to `install`,
`update` or `check`; `sync`, which applies a committed `project.yml`, has no
such flag. `lola check` reports a module's findings without installing it.

A user can override some skips with `--force`. In the Codex, Cursor, Gemini CLI
and OpenCode specs, an agent with a `tools` list that the target cannot enforce
is skipped by default; with `--force` it is installed, and the restriction is
not enforced on that target.

### No executable extensions

lola loads no third-party code to support a target, a module source or a
marketplace. There is no extension manifest, subprocess protocol, WebAssembly
(WASM) host or go-plugin provider.

This retires the other extension kinds too. Module sources, marketplaces and
their formats are compiled in (the `module-formats` and `marketplaces` ADRs),
and lola-go has no runtime or scan extension kind. There is no public extension
contract (`pkg/sdk`). It is deferred on purpose, as the `go-implementation` ADR
records: a public contract is hard to change, so the internal interfaces are
left free to settle first. A future ADR may reintroduce these extension kinds.

## Rationale

- **Facts change more often than mechanisms.** A moved directory or a new
  frontmatter key is an edit to a YAML file, which a user can make without
  waiting for a release.
- **No code to confine.** The sandboxing design existed because extensions
  were programs running as the user. A spec is validated data, so there is no
  runtime, binary interface, signing gate or process lifecycle to build and
  maintain.
- **One place for safety.** Targets return a list of intended writes and only
  lola's engine performs them. This keeps the sandboxing ADR's central idea, a
  plan that the host applies, without untrusted code producing the plan.
- **Facts and policy stay apart.** Specs record what a tool reads; lola decides
  severities and hints, so those are consistent across targets.
- **No scripting in YAML.** Mechanisms hold real logic. An interpreter for that
  logic would be a larger maintenance and security surface.

## Consequences

### Positive Consequences

- Adding an assistant that fits the mechanisms needs no Go change or rebuild.
- Every built-in target ships inside the one `lola` binary.
- `lola check` shows a module author what lola knows each target will lose,
  before anyone installs the module.
- A module or a project cannot supply a spec; only the user's configuration
  directory can.

### Negative Consequences

- An assistant that needs a new file format or layout needs a new mechanism,
  and so a lola release.
- Nobody can add a module source or marketplace type without changing lola,
  and the planned runtime and scan extensions have no replacement.
- A user spec is as trusted as a shell profile. It decides where lola writes:
  anywhere under the project, or at user scope under the home, config or data
  directory. Its `exec` probe runs a program from `PATH`, with arguments the
  spec chooses, without asking. Do not copy a spec from an untrusted source.
- A replaced built-in stops following lola: later fixes to the built-in do not
  reach the user's copy.
- Removing the spec of a target with installed files makes `list`, `sync` and
  `uninstall` refuse for that whole scope.
- The skip for an unenforceable `tools` list is a rule in the Codex, Cursor,
  Gemini CLI and OpenCode specs, not one lola applies to every target. A user
  spec, or a user replacement of a built-in, that omits it gets no skip, so a
  restricted agent installs even where the target cannot enforce the list. A
  spec with no `kinds` section drops every frontmatter key, so such an agent
  installs without a skip and without `--force`.
- An agent restricted by `disallowedTools` or `permissionMode` still installs:
  Cursor, Gemini CLI and Codex drop the key with a warning, so a restriction it
  set is lost there.
- OpenCode and Copilot receive `disallowedTools` and `permissionMode` as
  written, with no finding. Whether either one enforces them was not verified.
- Copilot also receives a map-form `tools`, such as `{Read: true, Bash: false}`,
  as written in `.github/agents/`, with no finding. How Copilot interprets it
  was not verified.
- Claude Code receives a map-form `tools` as written too, with no finding.
  Converting it is decided; not yet in lola-go.
- For Claude Code, a command's `allowed-tools` pre-approves those tools. lola
  warns but does not ask.
- `--force` applies to every skip it can override in that run, and also
  replaces files lola did not write or that were edited by hand (the old copies
  go to lola's trash).
- `--force` is not remembered. The next `sync` or `update` without it removes
  whatever it forced in.
- Install hooks (scripts a module runs at install time) still run as ordinary
  programs with the user's permissions. Nothing here confines them; consent for
  them belongs to the `trust-and-consent` ADR.
- Retiring the sandboxing design also drops its proposals for host-held
  credentials (issue #175) and for output bounds and an audit log. This ADR
  does not replace them. lola-go keeps a fixed time limit on install hooks,
  which the `trust-and-consent` ADR states.

## Alternatives Considered

### Alternative 1: `extension.yaml` and a subprocess protocol
- Description: [Extension Architecture](extension-architecture.md). A manifest
  and a language-agnostic protocol over stdin and stdout, with gRPC later, for
  target, marketplace, runtime, source and scan extensions.
- Pros: any language; every kind extensible; process isolation from crashes.
- Cons: a protocol to version and support; third-party code running with the
  user's permissions; subprocess overhead.
- Reason for rejection: targets, the main case, need data rather than
  programs. For the other kinds, a public contract waits (see Decision).

### Alternative 2: Confined extensions (WASM and subprocess tiers)
- Description: [Extension Sandboxing](extension-sandboxing.md). Extensions
  return a plan the host applies. Tier 1 runs WASM under wazero in a shim
  process; tier 2 is an opt-in, signed native process, which also runs install
  hooks.
- Pros: real confinement for tier 1; arbitrary logic in Go, Rust or
  JavaScript; audit log.
- Cons: a shim, ABI, capability model and two execution paths to maintain;
  Python only in the unconfined tier.
- Reason for rejection: a large security surface built to make code safe that
  lola does not need to run for targets. For the other kinds, a public
  contract waits (see Decision).

### Alternative 3: go-plugin providers
- Description: proposal #221 (`adr/provider-go-plugin`). Every target and
  source, shipped ones included, is a `lola-provider-<name>` binary speaking
  gRPC through `hashicorp/go-plugin`, performing its own file writes.
- Pros: arbitrary logic; crash isolation; defaults double as examples.
- Cons: gRPC and protobuf dependencies; several binaries to ship and verify;
  providers write files as the user, limited only by convention.
- Reason for rejection: the largest cost for the same need, with no
  confinement and no single point that controls writes.

### Alternative 4: Targets hardcoded in Go
- Description: one type per assistant, as in the Python lola.
- Pros: simplest; full freedom per target.
- Cons: every change needs a release, and users cannot add a tool.
- Reason for rejection: this is the problem to solve.

## Implementation Notes

The spec format, mechanisms, findings and user specs exist in lola-go today.

The field-by-field reference is the lola-go guide `docs/guides/target-specs.md`,
which is to be contributed with the code.

## References

- [ADR: Extension Architecture](extension-architecture.md), deprecated by this
  ADR
- [ADR: Extension Sandboxing](extension-sandboxing.md), deprecated by this ADR
- Issue #199: base extension interface and kind registry
- Issue #200: target extension interface
- Issue #201: Claude Code built-in target extension
- Issue #202: remaining built-in target extensions
- Issue #218: Google Antigravity support. Antigravity is not a built-in
  target; a user spec is how to add a tool lola does not know, where the
  existing mechanisms fit it.
- [Proposal #221](https://github.com/LobsterTrap/lola/pull/221): go-plugin
  provider architecture
