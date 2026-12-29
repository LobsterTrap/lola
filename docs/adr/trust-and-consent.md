# ADR: Trust and Consent

**Status**: Proposed
**Date**: 2026-12-28
**Last Updated**: 2026-12-28
**Authors**: Trevor Vaughan
**Reviewers**:

## Context

A Lola module is someone else's content. It can carry install hooks, runtime
hooks, MCP servers (programs or URLs an assistant connects to) and native
programs (compiled binaries). A project's `project.yml`, which lists its
modules, is committed, so after `git pull` it is someone else's content too.

The Python `lola` runs a module's install hooks with the user's permissions and
asks nothing (issue #42). This ADR records what the Go rewrite, which replaces
it, trusts and when it asks. "Lola" below means the Go rewrite, lola-go.

Terms:

- A **target** is an assistant integration, such as `claude-code`.
- **Project scope** installs into one project. **User scope** installs into
  the user's home directory.
- An **entry** is one module in `project.yml` or in a profile: its source,
  version and options. A **pin** is the commit or digest an entry names.
- A **profile** is a named list of entries. It is the *user's own* (in the
  user's config directory), a *project profile* (committed in
  `.lola/profiles/`) or a *remote profile* (fetched from a URL).
- `lola sync` makes an installation match its entries. `lola update`
  updates installed modules from their sources.
- A **consent question** asks whether to run code, or to act on a change that
  someone else made to what Lola installs.
- The **digest** of a script or hook is a sha256 over what would run.

## Decision

Lola treats every source as untrusted, a project's committed `project.yml`
included. At project scope it applies a change someone else made to that file
only after a yes or `--trust`. It runs a module's install hooks and a project's
install scripts, and installs runtime hooks, only after consent bound to their
content, which `-y` and `--force` never give.

This is consent, not a sandbox, and it does not cover everything a module
installs: MCP servers, for one. Known gaps lists what is missing today.

Three kinds of code are easy to confuse:

| Code            | What it is and who writes it                                                                                                      | When it runs                                                         | Does lola-go ask today?                                                                     |
|-----------------|-----------------------------------------------------------------------------------------------------------------------------------|----------------------------------------------------------------------|---------------------------------------------------------------------------------------------|
| Install hooks   | `pre-install` and `post-install` scripts inside a module, by the module's author                                                  | Lola runs them around writing the module's files, once per target    | Yes, before they run                                                                        |
| Install scripts | Scripts outside the module: a project's (named in `project.yml`), the user's (in `config.yaml`), or one named on the command line | Lola runs them around each module copy it writes, once per target    | A project's: yes, before they run. The user's: no. `--pre-install` and `--post-install`: no |
| Runtime hooks   | Commands, HTTP requests, MCP tool calls, prompts or agents tied to Claude Code's events, by the module's author                   | Claude Code runs them later, on its own events. Lola never runs them | Yes, before they are installed                                                              |

### 1. Every source is untrusted

This covers folders, git repositories, archives, marketplace catalogs,
remote profiles, and the files a project commits.

- Lola has one sanitizing step for names, paths and values from them. It
  replaces control, bidi and zero-width characters and indents continuation
  lines, so text that went through it cannot drive the terminal or pose as
  Lola's output. Not every output path uses it: see Known gaps.
- A source URL with a password, an `http(s)` user name, a query or a fragment
  is refused. So are `git://`, `git+git://` and `git+ftp://`.
- A plain `http://` source URL is refused, except to a loopback host. An
  explicit opt-in will allow it for git sources, catalog files and
  `git+http://` catalogs (decided; not yet in lola-go).
- Sources that a remote profile or a catalog names have tighter rules:
  - Only `https://` and ssh (including `user@host:path`) are accepted.
  - `localhost` is refused, and so are loopback, link-local, unspecified,
    private, carrier-grade NAT and site-local IP addresses, and IPv4 addresses
    not written as four decimal numbers.
  - An entry in a `marketplace.json` catalog may also name a path inside the
    catalog's own tree.
  - An ssh host in a catalog entry must be one the user allowed, and cannot be
    an IP address, even a public one.
- These rules check the URL as written. A redirect is checked only in some
  cases: see Known gaps.
- A symbolic link that leads out of the source is not followed.
- A marketplace catalog cannot add hooks. Hooks that a YAML catalog names are
  ignored, with a notice; a `marketplace.json` entry that declares hooks is
  skipped.

### 2. A per-field trust record covers `project.yml`

Lola keeps its own record of what each project's `project.yml` and project
profiles held when the user last trusted them. It is `trust.json` in
`$XDG_STATE_HOME/lola` (by default `~/.local/state/lola`), outside the project,
so a pull does not change it.

Three kinds of entry are outside this record:

- those at user scope, and those from one of the user's own profiles.
  `lola update` applies an upstream change to them without a trust question.
- those from a remote profile that is turned on in a project: see Known gaps.

For the other entries of a project:

- An entry is *covered* when the record matches it in every field that can
  change what Lola fetches or writes. A project with no record covers nothing.
- `lola install <name>` refuses an uncovered entry and names `lola sync` as the
  way to review it.
- When Lola writes the manifest, it trusts only the fields it changed. A
  pulled change in another field stays untrusted.
- `lola sync` applies an uncovered change only after a yes or `--trust`. It
  shows the files, MCP servers and hooks of each version it has fetched. `-y`
  confirms removals and never answers this question.
- At a terminal the user can accept some entries and decline others. A declined
  entry stays as installed and is asked about again.
- Off a terminal and without `--trust`, the run is refused.
- A local folder whose content changed is also a trust question, even when
  `project.yml` did not change.
- A local source that a pulled change names, or one written inside the
  project, must resolve inside the project. No flag overrides this.
- `--at <module>=<version>` makes a run refuse any other version, given as a
  commit or digest.
- With git on `PATH`, `install`, `sync`, `update`, `uninstall` and `list` refuse
  a project where git tracks `.lola/lock.json`, Lola's list of the files it
  owns, so a pull cannot supply it to them.

### 3. Consent is given per kind

The user answers at a terminal, or passes `--trust=<kind>[,<kind>]`:

| Kind            | What it accepts                                     |
|-----------------|-----------------------------------------------------|
| `entries`       | Changed `project.yml` entries and top-level targets |
| `profiles`      | Project profiles and remote profiles                |
| `scripts`       | A project's install scripts                         |
| `hooks`         | A module's install hooks                            |
| `runtime-hooks` | Runtime hooks and agents' MCP servers               |

- `runtime-hooks` includes hooks in a skill's, command's or agent's
  frontmatter. Only `claude-code` installs runtime hooks.
- A bare `--trust` means `entries,profiles`, or whichever of them the command
  takes: the kinds that make Lola run no code. Code consent is always named.
- Accepting an entry also accepts the MCP servers that its module lists.
- `--trust` accepts `scripts`, `hooks` and `runtime-hooks` only if Lola has
  already printed that content in full to this user on this machine. A dry run
  (`-n`) counts. `entries` and `profiles` have no such limit.
- `--unseen` lifts this limit, for CI and fresh machines. A script over 64 KiB,
  or one that is not text, is never printed, so `--trust` always needs
  `--unseen` for it.
- A refusal or a dry run records no consent.
- `--force` never answers a consent question and does not relax the source
  rules in section 1. Among other things, it overwrites edited files and files
  Lola does not own, confirms destructive questions such as removals, and
  installs components that Lola would skip.

### 4. Consent to code is bound to its digest

- A module's install hooks run after the user accepts them. The record is kept
  per module name and covers each hook's event, path and script bytes. A
  change to any of these asks again. Without consent, a pre-install hook stops
  the install. A post-install hook is skipped with a warning and stays
  pending, and `lola sync <module>` offers it again.
- A project's `pre_install` and `post_install` scripts also need consent. It
  is recorded per project and event and bound to the script's bytes; the
  script's path is not covered.
- A `--pre-install` or `--post-install` script will be shown and accepted once,
  bound to its sha256 (decided; not yet in lola-go, which runs it unasked). It
  wraps the module's hook and does not replace it.
- A script set in the user's own `config.yaml` runs without a question.
- Runtime hooks are written into Claude Code's settings only under a consent
  bound to the rendered hooks and the module version.
- `--hooks-once` will run install hooks once for all assistants (decided; not
  yet in lola-go). How consent applies to such a hook is not yet designed.
- Lola runs a hook or script directly, adding no shell, in the module copy,
  with `LOLA_*` variables added to the user's environment and its output on
  the terminal. After 10 minutes it stops the hook's own process, but not
  processes the hook started.
- The Python `lola` runs hooks with `bash`, in the project directory (at user
  scope, the current one), for 5 minutes, so an existing hook may need changes.

### 5. Native programs in skills and commands are reported

Lola warns about native programs (Linux, macOS and Windows binaries) in the
skill and command directories that a target copies. No consent is asked.
`--strict` turns the warning into a failure on `install`, `update` and `check`;
`lola sync` has no `--strict`. A native program elsewhere in a module, such as
an MCP server in `bin/` or an install hook, gets no warning.

## Rationale

- A question is useful only when it is informed. The user can read what
  would run, and consent is tied to that content, so a changed script asks
  again. Known gaps lists the exceptions.
- Different risks need different answers. `-y` (do not stop to confirm),
  `--force` (do it although a check objects) and `--trust` (run or believe
  this) are separate, so neither `-y` nor `--force` answers a consent
  question.
- The record must be outside the repository. Otherwise one pull could bring
  both a change and its approval.
- Per-field trust stops an unrelated install from approving every pulled
  change in the manifest.
- Go's standard library detects binaries without a new dependency that
  parses untrusted input.

## Consequences

### Positive Consequences

- A module's install hook does not start until the user has accepted hooks
  with that module name and content. Once an accepted hook runs, what later
  hooks in the same run contain is not checked again (see Known gaps).
- In CI, `lola sync` fails on an unaccepted `project.yml` entry, pre-install
  hook or project pre-install script.
- A refusal hints a command to review or accept what it refused.

### Negative Consequences

- **Consent is not confinement.** An accepted hook or script runs with the
  user's permissions and environment, credentials included.
- A CI run can succeed with something left out. An unaccepted post-install
  hook or script, or runtime hook, is skipped with a warning. `lola install`
  of another module and `lola update --project` can succeed while a pulled
  entry stays unapplied.
- A refusal does not always name every kind the run needs. `lola install` of
  an uncovered entry names none, and a refusal for an unfetched entry cannot
  name the consent its hooks will need, so the next run can be refused again.
- A script's digest does not cover other files that the script runs or reads.
- A consent persists in the user's state directory. On a CI runner that keeps
  that directory between jobs, one job's `--trust` covers later jobs with the
  same content.
- A fresh machine or CI job needs `--unseen`, or a dry run first, before
  `--trust` can accept code. `--unseen` accepts content nobody has read.
- An internal `http://` server that the Python `lola` accepted does not work
  without the opt-in, which is not yet in lola-go.
- `sync` and `update` remove an MCP server or runtime hook that a new version
  dropped without a question of its own. Where the trust record applies, the
  version change is asked first.
- Host names are not resolved, so a name that points inside a private network
  is still fetched.

#### Known gaps

What Lola does not protect against today:

- `install` writes a module's MCP servers without a consent question.
  `lola update` adds a new upstream server unasked at user scope, and in a
  project for modules from one of the user's own profiles. Lola never starts a
  server, but an assistant may start one without asking.
- A `--pre-install` or `--post-install` script runs without a consent
  question, even when it is a file that a pull changed.
- `allowed-tools` in a skill, command or agent, an agent's `permissionMode`,
  and shell lines in a skill or command are installed without a consent
  question.
- An OpenCode agent's `permission`, such as `{bash: allow, edit: allow}`, is
  installed without a consent question or a warning.
- Always-on rules, text that an assistant reads in every session, are
  installed without a consent question.
- Accepted frontmatter hooks and agents' inline MCP servers are written into
  component files that a project may commit (see the
  `assistant-file-ownership` ADR).
- `install` (also with `-v`, `-n` or `--json`), `update` without a trust
  question, and `info` show an MCP server's command or URL, not its
  environment (`LD_PRELOAD`, for one) or headers.
- URL checks apply to the URL as written, and git and archive downloads follow
  redirects. A source that a user types, a `project.yml` entry, a remote
  profile's entry or an address given to `market add` can be redirected: git to
  plain `http://` or to a private address, and an archive or catalog file to a
  private `https://` address. So can a source that a catalog named, on
  `lola cache update`, or on `lola update` if it was installed with `--ref`.
- `lola sync`, at a terminal or with `-n`, contacts an entry's source, and any
  address it redirects to, before the user has trusted the entry.
- Turning on a remote profile in a project asks no trust question and leaves no
  trust record. The user is asked when the profile is added.
- A native program outside skill and command directories gets no warning,
  even with `--strict`.
- A script over 64 KiB, or one that is not text, can be accepted at a
  terminal without being shown.
- Some commands that Lola hints do not pin a version. They install what the
  source serves when they run, which can differ from what Lola showed.
- For an unfetched entry with no pin, Lola showed nothing, and the hinted
  `--trust=entries` run applies it with no further trust question.
- Some warnings and skip messages, and their hints, print a module's
  frontmatter keys and skill names as written, terminal escape sequences and
  newlines included, so a module can forge whole lines of Lola's output.
- The output of a running hook or script reaches the terminal unfiltered.
- `--json` carries script bodies and some paths without the sanitizing step.
- No command withdraws a consent, and uninstalling a module keeps it, so a
  reinstall runs the same hook unasked.
- An install hook consent is keyed by module name and content, not by source,
  and covers every project and user scope.
- A project script's consent still holds when `project.yml` points at another
  path with the same bytes.
- Module hooks are not hashed again before they run. An accepted hook can
  rewrite a later hook, or itself between two targets, and the new content
  runs while the report shows the original sha256.
- A process that a hook leaves in the background keeps running after the hook,
  the time limit and Lola itself have ended.
- `consent.json`, the record of accepted code, is accepted through a symbolic
  link and when other users can write it. `trust.json` is refused in both
  cases.
- `--force`, given to overwrite a file, also installs an agent without the
  tool limits its author set, where the assistant cannot enforce them.

This list records what reviews have found so far; it is not the result of a
security audit, and macOS and Windows behavior was not tested.

## Alternatives Considered

### Alternative 1: Sandbox hooks as subprocess extensions

- Description: `extension-sandboxing.md` proposes a host for third-party
  extensions with two tiers. Tier 1 is WASM: the extension returns a plan and
  the host carries it out. Tier 2 is an ordinary subprocess. Existing install
  hooks would run as tier 2 from its first release, with the same scripts and
  environment, under a deadline, bounded output, cleanup of child processes
  and an audit log. A per-module opt-in would be the consent that issue #42
  asks for, with a signature required once modules can carry one.
- Pros: one host for all third-party code; an audit log; bounded output and
  cleanup of child processes, neither of which lola-go has; a later path to
  confinement for a hook rewritten for tier 1.
- Cons: by that ADR's own account, a tier 2 hook is not confined: it is a
  trusted native program. Its remaining gate is consent, and it must wait for
  the extension host to be proven and built.
- That ADR says a prompt is worth having. It also says that a prompt asks the
  person least able to answer it and cannot limit what a script can reach.
  Both points apply to this decision.
- Reason for rejection: the Go code has no extension host, and issue #42 asks
  for a warning and a confirmation, which do not need one. This choice does
  not rule out confinement later.

### Alternative 2: One yes for everything

- Description: let `-y`, or one boolean `--trust`, accept all changes and code.
- Pros: simple in CI.
- Cons: a flag added to skip a removal prompt would also run new code.
- Reason for rejection: the two risks differ.

### Alternative 3: Keep running hooks unasked, as Python does

- Description: run a module's install hooks during the install, with no
  question.
- Pros: no behavior change.
- Cons: installing a module runs its code (issue #42).
- Reason for rejection: the user never agreed to run it.

## Implementation Notes

The parts of the Decision marked "decided; not yet in lola-go" land before or
with the Go code. The form of the `http://` opt-in is not designed.

Accepting this ADR accepts the Decision, not the Known gaps. Which gaps will be
closed, and when, is not decided.

The behavior described here was checked on Linux only. From reading the code,
Lola on Windows refuses every hook and script, because it requires an
executable bit that Go does not report there.

Which files Lola may overwrite or delete, including writes through symlinks in
a project, belongs to the `assistant-file-ownership` ADR.

## References

- Issue #42: install hooks execute without a consent prompt
- [ADR: Extension Sandboxing](extension-sandboxing.md)
