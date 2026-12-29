# ADR: Assistant File Ownership

**Status**: Proposed
**Date**: 2026-12-28
**Last Updated**: 2026-12-28
**Authors**: Trevor Vaughan
**Reviewers**:

## Context

`lola install` writes files that an AI assistant reads. Some of the places it
can write to belong to the user. The Python CLI copies a module's `AGENTS.md`
into the user's `CLAUDE.md`, `GEMINI.md` or `AGENTS.md`. Those files are
maintained by hand, often checked into git, and loaded on every turn. Issue
#158 reports the volume of material added. Issue #148 reports a tracked
`AGENTS.md` that changes whenever a module does.

The Go rewrite of Lola (lola-go), which will replace the Python code, delivers
module content without adding it to those files. This ADR records what it does
and where that falls short.

- A **target** is Lola's integration with one assistant, selected with `-t`.
  The target's **root** is the project, or at user scope the directory the
  assistant's user files live under, usually the home directory.
- A **component** is one skill, command, agent, rule, MCP server or hook of a
  module. A **rule** is a markdown file in a module's `rules/` directory that
  the assistant loads in every session.
- A **plugin** is a module packaged in an assistant's plugin format or as an
  Agent Plugins package (see References).
- A **hook group** is one entry in a Claude Code settings file: a matcher and
  the commands it runs.
- The **ledger** is Lola's record of each file and setting it wrote:
  `.lola/lock.json` in a project, `$XDG_STATE_HOME/lola/lock.json` at user
  scope.
- `.lola/project.yml` lists a project's modules. **`lola sync`** makes the
  installed files match that list; `lola update` moves modules to newer
  versions.
- The **trash** is Lola's own, under `$XDG_STATE_HOME/lola/trash`, not the
  desktop's.
- **Consent** is the user's approval, asked for on a terminal or given with
  `--trust`, of particular executable content. Section 3 lists what it covers.

## Decision

**Lola records every file and setting it writes in a ledger, and updates or
removes only what is recorded there. It delivers a module's always-on context
as separate rule files, not by adding text to `CLAUDE.md`, `GEMINI.md` or
`AGENTS.md`. Different content already at a destination is a conflict, which
stops the command unless the user passes `--force`.**

In lola-go today this does not hold in every case: identical content the user
wrote first is recorded and later removed as if Lola wrote it, and a symbolic
link can lead a write to a file Lola otherwise leaves alone. Such exceptions are
listed under Known gaps. Behaviour marked "(decided; not yet in lola-go)" is not
in the code today.

### 1. Ownership

In a shared JSON or TOML file, ownership is per entry: one MCP server, one
hook group or one list member. The rest of the file stays the user's.

What happens at a destination depends on what is there:

| Already there | What Lola does |
|---|---|
| nothing | writes it and records it |
| different content Lola did not write | conflict: changes nothing; `--force` overwrites it |
| a file or MCP server identical to what Lola would write | adopts it: records it without rewriting it |
| an identical hook group | conflict; `--force` adopts it |
| a file or MCP server Lola wrote and the user then edited | conflict; `--force` overwrites or deletes it |
| a hook group Lola wrote and the user then edited | no conflict: reports the group as missing and leaves the edited one |

- Adopted content is removed on uninstall like any other, even though the
  user wrote it first. That includes an MCP server the user had already added
  to `.mcp.json`. An identical hook group is a conflict to avoid this.
- `lola uninstall --keep-edits` leaves edited files in place.
- For an edited hook group, `install --force` adds the original group again
  beside it.
- When the `agents` or `codex` target installs a skill into `.agents/skills/`,
  which several assistants read, Lola does not write a second copy for `cursor`,
  `copilot`, `gemini-cli`, `opencode`, `windsurf` or `openclaw`.

Install has no check that protects the user's `CLAUDE.md`, `GEMINI.md` or
`AGENTS.md` by name. No target is set up to write to them, but a symbolic link
can lead a write there (section 4).

Three things are outside these rules:

- Install scripts are ordinary programs and can change any file.
- `lola tidy` moves to the trash what Lola does not manage in the directories
  and MCP server lists it writes into. It does not move `CLAUDE.md`,
  `GEMINI.md` or `AGENTS.md`.
- `lola migrate` imports a Python CLI installation.

### 2. Always-On Context as Rules

A module ships always-on context as `rules/*.md`. Each target that can load
rules natively does so; the design page lists where each one writes. `codex`,
`openclaw` and `agents` deliver no rules, and `cursor` delivers none at user
scope. Install reports each rule they skip. For `gemini-cli`, Lola writes for
Gemini CLI 0.40 or later.

What happens to an `AGENTS.md` or `INSTRUCTIONS.md` at a module's root:

- Beside other content, it is not delivered. `lola install` does not mention
  this. `lola check` and `lola info` do, and suggest moving the file to
  `rules/`, except for a plugin or a module whose `lola.yml` lists
  `components.rules`.
- When `AGENTS.md` is the module's only content, it is converted to a `rules/`
  file as the module is added to the cache, Lola's local copy of each fetched
  module (decided; not yet in lola-go, which refuses such a module).
- An Agent Plugins package can declare an instructions file in its manifest,
  in the section for one assistant or tool. That file is delivered as a rule.

### 3. Hooks, MCP Servers and Permissions

This section covers content that runs commands or loosens an assistant's
permission checks. Consent covers only part of it today:

| Content | Consent question today |
|---|---|
| a module's install hooks and a project's install scripts | yes |
| scripts given with `--pre-install` or `--post-install` | no; a question bound to the script's sha256 is decided, but not yet in lola-go |
| install scripts in the user's own `config.yaml` | no |
| Claude Code hooks, from a hooks file or a skill's, command's or agent's frontmatter | yes |
| MCP servers defined inline in a Claude Code agent's frontmatter | yes |
| a module's MCP servers (`mcps.json`; `mcp.json` in an Agent Plugins package; `.mcp.json` in a Claude Code plugin) | no |
| `allowed-tools` in a skill, command or agent | no; warning for `claude-code` only |
| `permissionMode` in an agent | no; `claude-code` warns; Cursor, Gemini CLI and Codex drop the key with a warning |
| `sandbox_mode` in a Codex agent, including `danger-full-access` | no, and no warning |
| `permission` in an OpenCode agent, including `allow` | no, and no warning |
| shell lines in a skill or command | no |

A module's MCP servers are written to the target's MCP configuration
(`.mcp.json` for Claude Code), which a project may commit. The install report,
`lola install --dry-run` and `lola info` show each server's command and
arguments, or its URL. They do not show its `env` or `headers`, so a setting
such as `NODE_OPTIONS=--require=/tmp/x.js` is not visible there. In a project,
`sync` and `update` ask a separate question before applying changed module
content, except for modules from one of the user's own profiles, or from a
remote profile turned on directly (one that a project's bundle names is
reviewed with the bundle); for a changed server, that question does show `env`.

How long consent lasts, and that it survives uninstall, is specified in the
trust and consent ADR, proposed separately.

Only the `claude-code` target installs hooks and inline MCP servers. Where they
are written decides who else gets them:

- **A hooks file** (`hooks/hooks.json` in a Claude Code plugin) is written to
  `.claude/settings.local.json` in a project, or `~/.claude/settings.json` at
  user scope. If git tracks or does not ignore `settings.local.json`, or Lola
  cannot tell, the hooks are skipped and reported; `--force` writes them
  anyway.
- **Frontmatter hooks and inline MCP servers** stay in the component's file
  under `.claude/skills/`, `.claude/commands/` or `.claude/agents/`. A project
  may commit those files, and Lola makes no git check for them. The consent
  report is misleading here: it names `.claude/settings.local.json`.

### 4. Symbolic Links

Lola writes through symbolic links, to directories and to files, whoever
created them. This keeps dotfile setups working. It also means a link committed
to a repository decides where a write lands.

**Links that lead outside the target's root.** Three limits apply (decided; not
yet in lola-go):

- Lola shows the redirection in default output, as
  `path (via symlink → /resolved/path)`. Today it appears only with `-v`,
  `--plain` or `--json`.
- Lola does not adopt a file there that it did not write. Today it does.
- Uninstall does not delete a file there that Lola did not write. Today it
  deletes one it adopted.

**Links that stay inside the root.** The limits above do not cover these, and
no decision has been taken on them. For example, a repository can commit the
link `.claude/commands/a.md -> ../../CLAUDE.md`. Installing a module that has a
command `a` then does this:

- If `CLAUDE.md` does not exist, a plain `install` creates it with the
  command's content.
- If it exists, `install` reports a conflict, and `--force` overwrites it.

**Uninstall and links.** Uninstall deletes the file Lola wrote through a link.
If the destination itself was a link to that file, the link is removed too,
even when the user made it. A link to a directory is kept.

### 5. Removal and Recovery

Uninstall removes what the ledger records for the module, adopted content
included. It also removes directories this leaves empty, such as
`.claude/commands/`, even if the user created them.

`sync`, `update` and `install` remove files too: ones a new version no longer
ships, ones for a target or component the user dropped, and, for `sync`, ones
for a module that `project.yml` no longer lists.

Two checks limit what an altered ledger can delete. These commands refuse to
run when `.lola/lock.json` is tracked by git, or when it records a path outside
the target's root. A record that is not tracked and names another file inside
the root, with its current hash, is believed, and that file is deleted.

**An unchanged file Lola wrote or adopted is deleted outright, with or without
`--force`.** These commands put content in the trash instead, and
`lola trash restore` brings it back:

- `--force` on `install`, `sync`, `update` or `uninstall` copies a file that
  was edited or that Lola did not write. For an entry in a shared settings
  file, it copies the whole file. If the destination is itself a link to a
  file inside the root, only the link is copied and the content is lost.
- `lola tidy`, `lola migrate` and `lola profile rm` (which deletes a profile, a
  named list of modules) move what they take out of place.

Lola asks before most removals; `-y` or `--force` answers yes. In the cases
below it does not ask about the removal as such, although another prompt may
list it. The removed content does not go to the trash:

- an MCP server or hook entry that a new module version no longer ships;
- a file a new version no longer ships, when `lola install` re-reads the
  module's changed source. On a terminal, the summary shown before installing
  lists the file and asks whether to apply all changes. Without a terminal
  nothing is asked. (`sync` and `update` do ask about this removal.);
- a module's rule files, on `lola install --no-rules` without a terminal;
- files dropped by editing `selections.yaml` (the saved component picks) by
  hand, at the next `sync`, `install` or `update`;
- rule files, after setting `rules: false`, at the next `sync` or `update`, and
  at user scope also at a plain `lola install`;
- installed hooks, and the components that carry them, when the user does not
  consent to their current form, or there is no terminal to ask on;
- installed hooks, when git no longer ignores `settings.local.json`, at the next
  `install`, `update` or `sync`, with or without a terminal;
- a target's own copy of a skill that `.agents/skills/` now delivers, at the
  next `sync`.

### 6. MCP Server Names

MCP server names are written as the module declares them. Prefixing them would
break the `mcp__<server>__<tool>` names that skills refer to. Two servers with
one name in one module are an error. Two modules that want a server under one
name are a conflict that `--force` does not override, even when the two
definitions are identical.

## Rationale

- Instruction files are the user's. A marked block can be removed cleanly, but
  while it is there the file is larger, churns in version control and mixes a
  third party's text with the user's own.
- Creating one has side effects. By default Claude Code reads a repository's
  `AGENTS.md` only when there is no `CLAUDE.md`, so a `CLAUDE.md` created to
  hold a pointer would silently stop `AGENTS.md` from loading.
- Native loading needs no pointer. Each assistant that receives rules has a
  directory or a configuration list for them.
- "Rules" says what the files do. `INSTRUCTIONS.md` reads like installation
  instructions.
- A ledger is checkable. Uninstall and update act on recorded paths and hashes
  instead of finding content inside a user's prose.
- Consent is per user, so its effect should be too. A hook written to a
  committed file extends one user's consent to everyone who clones the
  repository. The git check on `settings.local.json` exists for this reason.

## Consequences

### Positive Consequences

- A tracked `CLAUDE.md`, `GEMINI.md` or `AGENTS.md` does not change when
  modules are installed, updated or removed, unless a link leads a write to it.
- Uninstall works from recorded paths and hashes, and stops on an edited file
  or MCP server instead of discarding the edit.
- Dotfile setups built from symbolic links keep working.
- One module's MCP server cannot silently replace another's.

### Negative Consequences

- Some removals happen without a removal question (section 5).
- Breaking change for module authors: `AGENTS.md` beside other content is no
  longer delivered. They must move it to `rules/`.
- Upgrading from the Python CLI leaves its blocks in the instruction files, and
  assistants keep loading them. `lola migrate` lists each block for the user to
  delete. If the module now ships the same text as a rule, it is loaded twice
  until then.
- Converting an `AGENTS.md`-only module (decided; not yet in lola-go) turns
  that file into always-on context, even if it was written as contributor
  notes.
- A module's root `AGENTS.md` is still copied into a project's
  `.lola/modules/<name>/`. An assistant that reads nested `AGENTS.md` files may
  load it when working on files there.
- `codex`, `openclaw` and `agents` receive no always-on context, and `cursor`
  receives none at user scope.
- A deleted, unchanged file is recovered by reinstalling, which needs the
  same version to still be in the cache or fetchable.

#### Known gaps

Files Lola writes or deletes against the intent of this ADR:

- A link inside the root can make `install` create `CLAUDE.md`, or any other
  file in the root, and make `--force` overwrite it (section 4).
- `--force` through such a link saves only the link to the trash, not the
  content it overwrites or deletes.
- An ignored `settings.local.json` that links to a committed `settings.json`
  gets hooks written into the committed file.
- A link in a checked-out repository can lead writes to any place the user can
  write, not only the home directory. There Lola creates files, edits shared
  settings files, adopts and later deletes identical files, and with `--force`
  overwrites files. Default output does not show it today, with or without
  `--dry-run`; `-v`, `--plain` and `--json` do.
- Uninstall removes files and MCP servers the user wrote before Lola adopted
  them, directories the user created that become empty, and a user's link to a
  file Lola wrote.
- A hook group the user edited is left behind on uninstall and keeps running.
- An untracked `lock.json` that has been altered can make Lola delete any file
  inside the root. At user scope the root is usually the home directory.

Content that runs commands or loosens permissions:

- `--pre-install` and `--post-install` scripts run with no consent question
  today.
- Install scripts named in the user's own `config.yaml` run with no consent
  question.
- A module's MCP servers, which the assistant launches, are written with no
  consent question into files a project may commit.
- The install report, dry run and `lola info` omit a module MCP server's `env`
  and `headers`.
- `allowed-tools`, which pre-approves tools in Claude Code, and an agent's
  `permissionMode`, the permission mode it runs in, are installed with no
  consent question. Lola warns about them for `claude-code`. Cursor, Gemini CLI
  and Codex drop `permissionMode` with a warning; other targets can receive
  the same keys with no warning.
- A Codex agent with `sandbox_mode: danger-full-access` and an OpenCode agent
  with `permission: allow` are installed with no consent question and no
  warning.
- Shell lines in a skill or command are installed with no consent question.
- Frontmatter hooks and inline MCP servers that one user consents to sit in
  files a project may commit, so they can reach everyone who clones it.

This list records what reviews have found so far and is not the result of a
security audit.

## Alternatives Considered

### Alternative 1: `INSTRUCTIONS.md` with Pointer Lines

- Description: Module authors opt in by shipping `INSTRUCTIONS.md`, which each
  target loads natively where it can (Cursor, Copilot, OpenCode). For Claude
  Code and Gemini CLI only, Lola adds one `@` line per module to `CLAUDE.md` or
  `GEMINI.md`, inside markers, at project scope only. A root `AGENTS.md` is no
  longer delivered; a file that an Agent Plugins manifest declares still is.
- Pros: Small diffs in user files. Presence is intent: nobody creates
  `INSTRUCTIONS.md` by accident, so a file written for contributors is not
  delivered as agent context.
- Cons: Still edits the user's files, creating `CLAUDE.md` changes what Claude
  Code loads, and Claude Code and Gemini CLI get nothing at user scope.
- Reason for rejection: Claude Code and Gemini CLI can load rules without a
  pointer, so the edit buys nothing. A `rules/` directory is also an opt-in by
  name. Converting an `AGENTS.md`-only module gives that opt-in up for those
  modules.

### Alternative 2: Automatic Removal of the Old Blocks

- Description: Remove a block the Python CLI wrote only when it exactly matches
  what that CLI would have generated; keep and report it otherwise.
- Pros: Users whose blocks are unedited end with clean files and do nothing.
- Cons: Lola still edits the user's instruction files. The comparison needs the
  module copy from the Python installation and an exact reproduction of the
  Python CLI's output.
- Reason for rejection: Lola manages only what its own ledger records.
  `lola migrate` lists each block with its file and marker instead.

### Alternative 3: Rejection of Every Path Through a Symbolic Link

- Description: Refuse any destination that traverses a link.
- Pros: A checked-out repository cannot redirect a write.
- Cons: Breaks dotfile setups, where the assistant's directory is a link.
- Reason for rejection: Dotfile setups matter more. The three limits in section
  4 (decided; not yet in lola-go) reduce the risk for links that lead outside
  the root. They do nothing for links inside it.

### Alternative 4: Trash Copies of Every Removed File

- Description: Uninstall and sync keep a copy of everything they delete.
- Pros: One recovery path for all removals.
- Cons: The trash fills with copies that installing the same version again
  recreates.
- Reason for rejection: The copies are kept for content that carries the
  user's own work, or that a command was asked to move aside.

## Implementation Notes

The behaviour is implemented in lola-go, except where it is marked "(decided;
not yet in lola-go)". Those changes land before or with the code when lola-go is
contributed to this repository:

- the three limits on links that lead outside the target's root;
- consent for `--pre-install` and `--post-install` scripts, asked once and
  bound to the script's sha256;
- conversion of an `AGENTS.md`-only module when it is added.

No decision has been taken on two points, so this ADR records only what lola-go
does today: links that stay inside the root, and frontmatter hooks and inline
MCP servers in files a project may commit.

Existing Python installations are imported once with `lola migrate`.

## References

- Issue #158: excessive material written into `AGENTS.md` and similar files
- Issue #148: opting out of `lola sync` changes to `AGENTS.md`
- Issue #250: behaviour at symlinked install destinations
- [ADR: Agent Plugins Format](agent-plugins-format.md): package layout and the
  `instructions` declaration
- [Design: Assistant File
  Ownership](../dev-guide/design/assistant-file-ownership.md): where each
  target writes
- [Claude Code memory: AGENTS.md](https://code.claude.com/docs/en/memory)
