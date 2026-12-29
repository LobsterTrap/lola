# Assistant File Ownership

Where lola-go, the Go rewrite of Lola, writes the content covered by
[ADR: Assistant File
Ownership](../../adr/assistant-file-ownership.md). The ADR owns the decision
and its reasons; this document is the layout reference.

## Rules

A module's rules are the files `rules/<rule>.md`. Project paths are relative
to the project; user paths are relative to the home directory unless noted.
`<config>` is `$XDG_CONFIG_HOME/opencode`, by default `~/.config/opencode`.

| Target        | Project scope                        | User scope           |
|---------------|--------------------------------------|----------------------|
| `claude-code` | `.claude/rules/lola/<module>/`       | same, under home     |
| `gemini-cli`  | `.gemini/lola/<module>/GEMINI.md`    | same, under home     |
| `opencode`    | `.opencode/lola/<module>/`           | `<config>/lola/`     |
| `copilot`     | `.github/instructions/`              | `.copilot/`          |
|               |                                      | `instructions/`      |
| `cursor`      | `.cursor/rules/<module>/<rule>.mdc`  | not delivered        |
| `windsurf`    | `.devin/rules/<module>-<rule>.md`    | same, under home     |
| `codex`       | not delivered                        | not delivered        |
| `openclaw`    | not delivered                        | not delivered        |
| `agents`      | not delivered                        | not delivered        |

`copilot` files are named `<module>-<rule>.instructions.md`.

Three targets get frontmatter in each rule file that makes it always-on:
`applyTo: "**"` for `copilot`, `alwaysApply: true` for `cursor` and
`trigger: always_on` for `windsurf`.

## Registrations

Two assistants load rules only from places listed in their configuration.
Lola adds one member per module to the list, records it in the ledger, and
removes that member alone on uninstall.

| Target       | File                      | List                         |
|--------------|---------------------------|------------------------------|
| `gemini-cli` | `.gemini/settings.json`   | `context.includeDirectories` |
| `opencode`   | `opencode.json` or        | `instructions`               |
|              | `opencode.jsonc`          |                              |

- `gemini-cli` has no rules directory, so a module's rules are joined into one
  `GEMINI.md` in a directory of Lola's own, and that directory is listed.
- `opencode` members are globs, `.opencode/lola/<module>/*.md`. There is one
  per module because OpenCode expands a wildcard only in the last component of
  an absolute path.
- At user scope both members are absolute paths, because user settings apply
  in every project.

Editing a JSON file leaves the bytes outside the edited member as they were,
comments included.

## Shared skills directory

The `agents` and `codex` targets install skills into `.agents/skills/`, which
several assistants read. When a skill is installed there, Lola does not write a
second copy for `cursor`, `copilot`, `gemini-cli`, `opencode`, `windsurf` or
`openclaw`. Nothing is installed into `.agents/plugins/`.

## Claude Code hooks and inline MCP servers

| Source in the module            | Written to            | git check |
|---------------------------------|-----------------------|-----------|
| `hooks/hooks.json`              | the settings file     | yes       |
| skill, command or agent hooks   | the file in `.claude/`| no        |
| agent inline MCP servers        | the file in `.claude/`| no        |

The settings file is `.claude/settings.local.json` (project) or
`~/.claude/settings.json` (user). The git check looks at that path, not at where
it leads: hooks written through an ignored link to a committed
`.claude/settings.json` land in the committed file.

Each matcher group there is one owned member of `hooks.<Event>`, identified by
its content. Lola no longer recognises a group the user has edited: uninstall
leaves it in the file, where it keeps running.

Component files under `.claude/` may be committed, so their hooks and servers
can reach everyone who clones the project.

## Instruction files written by the Python CLI

lola-go neither reads Python's state during normal commands nor edits the
managed sections the Python CLI left in `CLAUDE.md`, `GEMINI.md`, `AGENTS.md`
and similar files. `lola migrate` imports the state once and lists each
section with its file and marker, for the user to remove. A symbolic link at one
of the destinations above can still lead a write to one of these files; see
Symbolic Links in the ADR.
