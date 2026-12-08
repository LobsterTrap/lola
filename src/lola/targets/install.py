"""
Install orchestration functions for lola targets.

This module provides:
- Registry management (get_registry)
- Module copying (copy_module_to_local)
- Installation helpers for skills, commands, agents, instructions, MCPs
- The main install_to_assistant orchestration function
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess  # nosec B404 - required for running install hook scripts
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, Optional, cast

import click
from rich.console import Console

import lola.config as config
from lola.config import SymlinkConflictPolicy
from lola.exceptions import InstallationError
from lola.models import Installation, InstallationRegistry, Module
from lola.prompts import is_interactive, prompt_agent_conflict, prompt_command_conflict

from .base import (
    AssistantTarget,
    _get_content_path,
    _get_skill_description,
    _skill_source_dir,
    unlink_symlink_if_present,
)

console = Console()


# =============================================================================
# Idempotency helpers
# =============================================================================


def _path_contains_symlink(base: Path, child: Path) -> bool:
    """Return True if any component of ``child`` below ``base`` is a symlink.

    A destination that only exists through a symlink (e.g. a user's manual
    ``ln -s`` into a separate checkout) was not written by Lola, so it must
    not be treated as an idempotent re-install.
    """
    if base.is_symlink():
        return True
    try:
        rel = child.relative_to(base)
    except ValueError:
        return True
    current = base
    for part in rel.parts:
        current = current / part
        if current.is_symlink():
            return True
    return False


def _first_symlinked_parent(path: Path) -> Path | None:
    """Return the first symlink component above ``path``, if any."""
    for parent in path.absolute().parents:
        if parent.is_symlink():
            return parent
    return None


def _installation_destinations(
    target: AssistantTarget,
    module: Module,
    project_path: str | None,
    scope: str,
    planned_commands: list[_CommandInstallPlan] | None = None,
    planned_agents: list[_AgentInstallPlan] | None = None,
) -> list[tuple[str, Path]]:
    """Return every output path this installation may write."""
    path_context = project_path or ""
    destinations: list[tuple[str, Path]] = []

    if module.skills:
        skill_dest = target.get_skill_path(path_context, scope)
        if target.uses_managed_section:
            destinations.append(("managed skill destination", skill_dest))
        else:
            destinations.extend(
                (f"skill '{skill}'", skill_dest / skill) for skill in module.skills
            )

    if module.commands:
        command_dest = target.get_command_path(path_context, scope)
        if command_dest is not None:
            if planned_commands is None:
                destinations.extend(
                    (
                        f"command '{command}'",
                        command_dest
                        / target.get_command_filename(module.name, command),
                    )
                    for command in module.commands
                )
            else:
                destinations.extend(
                    (f"command '{plan.effective_name}'", destination)
                    for plan in planned_commands
                    for destination in plan.destinations
                )

    if module.agents and target.supports_agents:
        agent_dest = target.get_agent_path(path_context, scope)
        if agent_dest is not None:
            if planned_agents is None:
                destinations.extend(
                    (
                        f"agent '{agent}'",
                        agent_dest / target.get_agent_filename(module.name, agent),
                    )
                    for agent in module.agents
                )
            else:
                destinations.extend(
                    (f"agent '{plan.effective_name}'", plan.destination)
                    for plan in planned_agents
                )

    if module.mcps:
        mcp_dest = target.get_mcp_path(path_context, scope)
        if mcp_dest is not None:
            destinations.append(("MCP configuration", mcp_dest))
            if module.mcps_data:
                from lola.agent_plugins import module_plugin_data_path

                destinations.append(
                    (
                        "MCP plugin data",
                        module_plugin_data_path(module.name, scope, project_path),
                    )
                )

    if module.has_instructions and not (scope == "project" and not project_path):
        destinations.append(
            (
                "instructions",
                target.get_instructions_destination_path(
                    path_context, module.name, scope
                ),
            )
        )

    return destinations


def _preflight_install_destinations(
    target: AssistantTarget,
    module: Module,
    project_path: str | None,
    scope: str,
    policy: SymlinkConflictPolicy,
    local_modules: Path | None = None,
    planned_commands: list[_CommandInstallPlan] | None = None,
    planned_agents: list[_AgentInstallPlan] | None = None,
) -> None:
    """Reject unsafe parent links and all error-policy leaf conflicts upfront."""
    destinations = _installation_destinations(
        target, module, project_path, scope, planned_commands, planned_agents
    )
    for resource, destination in destinations:
        parent_symlink = _first_symlinked_parent(destination)
        if parent_symlink:
            raise InstallationError(
                module.name,
                target.name,
                message=(
                    f"Refusing to write {resource} through symlinked parent "
                    f"'{parent_symlink}'"
                ),
            )

    if local_modules is not None:
        local_module_destination = local_modules / module.name
        if local_module_destination.resolve() != module.path.resolve():
            parent_symlink = _first_symlinked_parent(local_module_destination)
            if parent_symlink:
                raise InstallationError(
                    module.name,
                    target.name,
                    message=(
                        "Refusing to write local module copy through symlinked "
                        f"parent '{parent_symlink}'"
                    ),
                )

    if policy == "error":
        for resource, destination in destinations:
            if not destination.is_symlink():
                continue
            if resource == "managed skill destination":
                message = (
                    f"Symlink conflict at managed skill destination "
                    f"'{destination}'; leaving it unchanged"
                )
            else:
                message = (
                    f"Symlink conflict for {resource} at '{destination}'; "
                    "leaving it unchanged"
                )
            raise InstallationError(module.name, target.name, message=message)


def _preflight_local_module_copy(
    target: AssistantTarget,
    module: Module,
    local_modules: Path,
    policy: SymlinkConflictPolicy,
) -> bool:
    """Apply the symlink policy to the local module-copy leaf.

    Returns False when ``skip`` leaves a conflicting destination untouched.
    """
    destination = local_modules / module.name
    if not destination.is_symlink():
        return True
    if destination.resolve() == module.path.resolve():
        return True
    if policy == "skip":
        console.print(
            "  [yellow]Skipped local module copy due to symlink conflict; "
            "leaving destination unchanged[/yellow]"
        )
        return False
    if policy == "error":
        raise InstallationError(
            module.name,
            target.name,
            message=(
                "Symlink conflict for local module copy at "
                f"'{destination}'; leaving it unchanged"
            ),
        )
    return True


def _generation_is_idempotent(
    generate_fn: Callable[[Path], bool], real_dest: Path
) -> bool:
    """Report whether generating now would reproduce existing files exactly.

    ``generate_fn`` is invoked with a temporary destination mirroring
    ``real_dest``. Every file it produces is compared, byte-for-byte, against
    the corresponding file already present under ``real_dest``. Returns True
    only if the generation succeeds and every generated file already exists
    with identical content (i.e. re-installing would be a no-op).

    This lets two targets that write identical output to the same path (for
    example copilot-cli and copilot-vscode sharing ``.github/``) coexist
    without a spurious overwrite conflict.

    Files that are only reachable through a symlink are never considered a
    no-op: Lola did not create them, so the normal overwrite prompt should
    apply instead of silently skipping.
    """
    import tempfile

    with tempfile.TemporaryDirectory() as tmp:
        tmp_dest = Path(tmp)
        try:
            if not generate_fn(tmp_dest):
                return False
        except Exception:
            return False

        produced_any = False
        for gen_file in tmp_dest.rglob("*"):
            if gen_file.is_dir():
                continue
            produced_any = True
            rel = gen_file.relative_to(tmp_dest)
            real_file = real_dest / rel
            if _path_contains_symlink(real_dest, real_file):
                return False
            if not real_file.exists() or real_file.is_dir():
                return False
            if gen_file.read_bytes() != real_file.read_bytes():
                return False
        return produced_any


# =============================================================================
# Hook execution
# =============================================================================


def _run_install_hook(
    hook_type: str,
    script_path: str,
    module: Module,
    local_module_path: Path,
    project_path: str,
    assistant: str,
    scope: str,
) -> None:
    """Execute a pre-install or post-install hook script."""
    content_dirname = get_content_dirname(module)
    content_path = _get_content_path(local_module_path, content_dirname)
    full_script_path = (content_path / script_path).resolve()

    if not full_script_path.exists():
        raise InstallationError(
            module.name,
            assistant,
            f"{hook_type} script not found: {script_path}",
        )

    try:
        full_script_path.relative_to(local_module_path.resolve())
    except ValueError:
        raise InstallationError(
            module.name,
            assistant,
            f"{hook_type} script outside module directory: {script_path}",
        )

    env = os.environ.copy()
    env.update(
        {
            "LOLA_MODULE_NAME": module.name,
            "LOLA_MODULE_PATH": str(local_module_path),
            "LOLA_PROJECT_PATH": project_path,
            "LOLA_ASSISTANT": assistant,
            "LOLA_SCOPE": scope,
            "LOLA_HOOK": hook_type,
        }
    )

    console.print(f"  [dim]Running {hook_type} script: {script_path}[/dim]")

    try:
        result = subprocess.run(  # nosec B603 B607 - list args (no shell), bash from PATH is intentional
            ["bash", str(full_script_path)],
            cwd=project_path,
            env=env,
            text=True,
            timeout=300,
        )

        if result.returncode != 0:
            raise InstallationError(
                module.name,
                assistant,
                f"{hook_type} script failed (exit code {result.returncode})",
            )

    except subprocess.TimeoutExpired:
        raise InstallationError(
            module.name, assistant, f"{hook_type} script timed out after 5 minutes"
        )
    except FileNotFoundError:
        raise InstallationError(
            module.name,
            assistant,
            f"{hook_type} script is not executable: {script_path}",
        )


# =============================================================================
# Registry
# =============================================================================


def get_registry() -> InstallationRegistry:
    return InstallationRegistry(config.INSTALLED_FILE)


# =============================================================================
# Content directory helper
# =============================================================================


def get_content_dirname(module: Module) -> Optional[str]:
    """Extract content subdirectory name from module.

    Returns:
        - None if content is at module root
        - Subdirectory name (e.g., "lola-module") if content is in subdirectory
    """
    if module.content_path == module.path:
        return None
    try:
        relative = module.content_path.relative_to(module.path)
        return str(relative)
    except ValueError:
        return None


def plugin_mcp_root(
    local_module_path: Path,
    content_dirname: Optional[str],
) -> Path:
    """Pack root for MCP install/update (materialization and ``mcps.json``).

    Nested packs use ``_get_content_path``. Root-level plugins
    (``content_dirname is None``) must use the module root directly:
    ``_get_content_path`` auto-detects ``module/`` and ``lola-module/`` when
    dirname is unset, which would mis-resolve paths for a root-level pack that
    happens to contain those directories.
    """
    if content_dirname is None:
        return local_module_path
    return _get_content_path(local_module_path, content_dirname)


# =============================================================================
# Install helpers
# =============================================================================


def copy_module_to_local(module: Module, local_modules_path: Path) -> Path:
    """Copy module to local .lola/modules directory."""
    dest = local_modules_path / module.name
    if dest.resolve() == module.path.resolve():
        return dest

    local_modules_path.mkdir(parents=True, exist_ok=True)
    if dest.is_symlink() or dest.exists():
        if dest.is_symlink():
            dest.unlink()
        else:
            shutil.rmtree(dest)

    shutil.copytree(module.path, dest)
    return dest


def _remove_local_module_copy(module: Module, local_module_path: Path) -> None:
    """Remove a copied module after a failed install without touching its source."""
    if local_module_path.resolve() == module.path.resolve():
        return
    if local_module_path.is_symlink():
        local_module_path.unlink()
    elif local_module_path.exists():
        shutil.rmtree(local_module_path)


def _check_skill_exists(
    target: AssistantTarget,
    skill_name: str,
    project_path: str | None,
    scope: str = "project",
) -> bool:
    """Check if a skill already exists at the destination."""
    if not project_path and scope == "project":
        return False

    skill_dest = target.get_skill_path(project_path or "", scope)

    if target.uses_managed_section:
        # For managed sections, we allow overwriting since skills are grouped by module
        return False
    else:
        # For file-based targets, check if directory/file exists
        candidate = _skill_destination_path(target, skill_dest, skill_name)
        return candidate.is_symlink() or candidate.exists()


@dataclass(frozen=True)
class _SkillInstallPlan:
    """A skill destination decision resolved before any target writes."""

    skill: str
    effective_name: str
    action: Literal["install", "skip", "failed", "already-installed"]
    replace_symlink: bool = False


def _plan_skill_installs(
    target: AssistantTarget,
    module: Module,
    local_module_path: Path,
    project_path: str | None,
    scope: str,
    force: bool,
    on_symlink_conflict: SymlinkConflictPolicy,
) -> list[_SkillInstallPlan]:
    """Resolve all skill conflicts and final names without writing outputs."""
    if not module.skills or target.uses_managed_section:
        return []

    skill_dest = target.get_skill_path(project_path or "", scope)
    content_dirname = get_content_dirname(module)
    plans: list[_SkillInstallPlan] = []

    for skill in module.skills:
        source = _skill_source_dir(local_module_path, skill, content_dirname)
        if not source.exists():
            plans.append(_SkillInstallPlan(skill, skill, "failed"))
            continue

        skill_name = skill
        destination = _skill_destination_path(target, skill_dest, skill_name)
        parent_symlink = _first_symlinked_parent(destination)
        if parent_symlink:
            raise InstallationError(
                module.name,
                target.name,
                message=(
                    "Refusing to write skills through symlinked parent "
                    f"'{parent_symlink}'"
                ),
            )

        conflict_action = _skill_symlink_conflict_action(
            target, module, skill_dest, skill_name, on_symlink_conflict
        )
        if conflict_action == "skip":
            plans.append(_SkillInstallPlan(skill, skill_name, "skip"))
            continue

        already_installed = False
        prefixed = False
        if conflict_action != "replace" and _check_skill_exists(
            target, skill_name, project_path, scope
        ):
            if force:
                pass
            elif _generation_is_idempotent(
                lambda d: target.generate_skill(source, d, skill_name, project_path),
                skill_dest,
            ):
                already_installed = True
            elif not is_interactive():
                console.print(
                    f"  [yellow]Skill '{skill_name}' already exists; "
                    "use --force to overwrite in non-interactive mode.[/yellow]"
                )
                plans.append(_SkillInstallPlan(skill, skill_name, "failed"))
                continue
            elif click.confirm(
                f"Skill '{skill_name}' already exists. Overwrite?", default=False
            ):
                pass
            elif click.confirm(
                f"Use prefixed name '{module.name}_{skill}' instead?", default=True
            ):
                skill_name = f"{module.name}_{skill}"
                prefixed = True
            else:
                console.print(f"  [yellow]Skipped {skill}[/yellow]")
                plans.append(_SkillInstallPlan(skill, skill_name, "skip"))
                continue

        # Selecting a prefixed name is still a destination choice, not an
        # implicit overwrite. Re-run both the symlink policy and the ordinary
        # existing-skill checks against that final path.
        if prefixed:
            destination = _skill_destination_path(target, skill_dest, skill_name)
            parent_symlink = _first_symlinked_parent(destination)
            if parent_symlink:
                raise InstallationError(
                    module.name,
                    target.name,
                    message=(
                        "Refusing to write skills through symlinked parent "
                        f"'{parent_symlink}'"
                    ),
                )
            conflict_action = _skill_symlink_conflict_action(
                target, module, skill_dest, skill_name, on_symlink_conflict
            )
            if conflict_action == "skip":
                plans.append(_SkillInstallPlan(skill, skill_name, "skip"))
                continue

            if conflict_action != "replace" and _check_skill_exists(
                target, skill_name, project_path, scope
            ):
                if force:
                    pass
                elif _generation_is_idempotent(
                    lambda d: target.generate_skill(
                        source, d, skill_name, project_path
                    ),
                    skill_dest,
                ):
                    already_installed = True
                elif not is_interactive():
                    console.print(
                        f"  [yellow]Skill '{skill_name}' already exists; "
                        "use --force to overwrite in non-interactive mode.[/yellow]"
                    )
                    plans.append(_SkillInstallPlan(skill, skill_name, "failed"))
                    continue
                elif click.confirm(
                    f"Skill '{skill_name}' already exists. Overwrite?", default=False
                ):
                    pass
                else:
                    console.print(f"  [yellow]Skipped {skill_name}[/yellow]")
                    plans.append(_SkillInstallPlan(skill, skill_name, "skip"))
                    continue

        destination = _skill_destination_path(target, skill_dest, skill_name)
        parent_symlink = _first_symlinked_parent(destination)
        if parent_symlink:
            raise InstallationError(
                module.name,
                target.name,
                message=(
                    "Refusing to write skills through symlinked parent "
                    f"'{parent_symlink}'"
                ),
            )
        final_conflict_action = _skill_symlink_conflict_action(
            target, module, skill_dest, skill_name, on_symlink_conflict
        )
        if final_conflict_action == "skip":
            plans.append(_SkillInstallPlan(skill, skill_name, "skip"))
            continue

        plans.append(
            _SkillInstallPlan(
                skill,
                skill_name,
                "already-installed" if already_installed else "install",
                replace_symlink=final_conflict_action == "replace",
            )
        )

    return plans


def _install_skills(
    target: AssistantTarget,
    module: Module,
    local_module_path: Path,
    project_path: str | None,
    scope: str = "project",
    force: bool = False,
    on_symlink_conflict: SymlinkConflictPolicy = "replace",
    planned_skills: list[_SkillInstallPlan] | None = None,
) -> tuple[list[str], list[str]]:
    """Install skills for a target. Returns (installed, failed) lists."""
    if not module.skills:
        return [], []

    installed: list[str] = []
    failed: list[str] = []

    # For user scope, project_path may be None
    path_context = project_path or ""
    skill_dest = target.get_skill_path(path_context, scope)

    content_dirname = get_content_dirname(module)

    # Batch updates for managed section targets (Gemini, OpenCode)
    if target.uses_managed_section:
        batch_skills: list[tuple[str, str, Path]] = []
        for skill in module.skills:
            source = _skill_source_dir(local_module_path, skill, content_dirname)
            if source.exists():
                batch_skills.append((skill, _get_skill_description(source), source))
                installed.append(skill)
            else:
                failed.append(skill)
        parent_symlink = _first_symlinked_parent(skill_dest)
        if batch_skills and parent_symlink:
            raise InstallationError(
                module.name,
                target.name,
                message=(
                    "Refusing to write skills through symlinked parent "
                    f"'{parent_symlink}'"
                ),
            )
        if batch_skills and skill_dest.is_symlink():
            if on_symlink_conflict == "skip":
                console.print(
                    f"  [yellow]Skipped symlinked skill destination "
                    f"'{skill_dest}'[/yellow]"
                )
                return [], failed
            if on_symlink_conflict == "error":
                raise InstallationError(
                    module.name,
                    target.name,
                    message=(
                        f"Symlink conflict at managed skill destination "
                        f"'{skill_dest}'; leaving it unchanged"
                    ),
                )
            # Do not read or write through a managed-file symlink.
            unlink_symlink_if_present(skill_dest)
        if batch_skills:
            target.generate_skills_batch(
                skill_dest, module.name, batch_skills, project_path
            )
    else:
        plans = planned_skills
        if plans is None:
            plans = _plan_skill_installs(
                target,
                module,
                local_module_path,
                project_path,
                scope,
                force,
                on_symlink_conflict,
            )
        failed.extend(plan.effective_name for plan in plans if plan.action == "failed")

        # Revalidate every selected leaf before writing any skill. This keeps a
        # newly appeared conflict from leaving earlier skills unregistered.
        validated_plans: list[_SkillInstallPlan] = []
        for plan in plans:
            if plan.action not in ("install", "already-installed"):
                continue
            destination = _skill_destination_path(
                target, skill_dest, plan.effective_name
            )
            parent_symlink = _first_symlinked_parent(destination)
            if parent_symlink:
                raise InstallationError(
                    module.name,
                    target.name,
                    message=(
                        "Refusing to write skills through symlinked parent "
                        f"'{parent_symlink}'"
                    ),
                )
            conflict_action = _skill_symlink_conflict_action(
                target,
                module,
                skill_dest,
                plan.effective_name,
                on_symlink_conflict,
            )
            if conflict_action == "skip":
                continue
            validated_plans.append(
                _SkillInstallPlan(
                    skill=plan.skill,
                    effective_name=plan.effective_name,
                    action=("install" if conflict_action == "replace" else plan.action),
                    replace_symlink=conflict_action == "replace",
                )
            )

        for plan in validated_plans:
            if plan.action == "already-installed":
                installed.append(plan.effective_name)
                continue
            if plan.replace_symlink:
                unlink_symlink_if_present(
                    _skill_destination_path(target, skill_dest, plan.effective_name)
                )
            source = _skill_source_dir(local_module_path, plan.skill, content_dirname)
            if target.generate_skill(
                source, skill_dest, plan.effective_name, project_path
            ):
                installed.append(plan.effective_name)
            else:
                failed.append(plan.skill)

    return installed, failed


def _skill_destination_is_symlink(
    target: AssistantTarget, skill_dest: Path, skill_name: str
) -> bool:
    """Return whether the actual skill leaf destination is a symlink."""
    return _skill_destination_path(target, skill_dest, skill_name).is_symlink()


def _skill_symlink_conflict_action(
    target: AssistantTarget,
    module: Module,
    skill_dest: Path,
    skill_name: str,
    policy: SymlinkConflictPolicy,
) -> Literal["none", "replace", "skip"]:
    """Resolve the configured action for a skill's actual leaf destination."""
    if not _skill_destination_is_symlink(target, skill_dest, skill_name):
        return "none"

    destination = _skill_destination_path(target, skill_dest, skill_name)
    if policy == "skip":
        console.print(
            f"  [yellow]Skipped '{skill_name}' due to symlink conflict[/yellow]"
        )
        return "skip"
    if policy == "error":
        raise InstallationError(
            module.name,
            target.name,
            message=(
                f"Symlink conflict for skill '{skill_name}' at '{destination}'; "
                "leaving it unchanged"
            ),
        )
    return "replace"


def _destination_symlink_conflict_action(
    target: AssistantTarget,
    module: Module,
    destination: Path,
    resource: str,
    policy: SymlinkConflictPolicy,
) -> Literal["none", "replace", "skip"]:
    """Resolve a resource leaf conflict without following symlinks."""
    parent_symlink = _first_symlinked_parent(destination)
    if parent_symlink:
        raise InstallationError(
            module.name,
            target.name,
            message=(
                f"Refusing to write {resource} through symlinked parent "
                f"'{parent_symlink}'"
            ),
        )

    if not destination.is_symlink():
        return "none"
    if policy == "skip":
        if resource == "instructions":
            console.print(
                "  [yellow]Skipped instructions due to symlink conflict; "
                "leaving destination unchanged[/yellow]"
            )
        else:
            console.print(
                f"  [yellow]Skipped {resource} due to symlink conflict; "
                "leaving destination unchanged[/yellow]"
            )
        return "skip"
    if policy == "error":
        raise InstallationError(
            module.name,
            target.name,
            message=(
                f"Symlink conflict for {resource} at '{destination}'; "
                "leaving it unchanged"
            ),
        )
    return "replace"


def _skill_destination_path(
    target: AssistantTarget, skill_dest: Path, skill_name: str
) -> Path:
    """Return the path the target's skill generator writes to."""
    if target.uses_managed_section:
        return skill_dest
    return skill_dest / skill_name


def _command_output_destinations(
    target: AssistantTarget,
    source: Path,
    command_dest: Path,
    command_name: str,
    module_name: str,
) -> list[Path]:
    """Discover a command generator's top-level outputs without touching them."""
    import tempfile

    main_destination = command_dest / target.get_command_filename(
        module_name, command_name
    )
    if not source.with_suffix("").is_dir():
        return [main_destination]

    with tempfile.TemporaryDirectory() as temp_dir:
        temp_destination = Path(temp_dir)
        try:
            target.generate_command(source, temp_destination, command_name, module_name)
        except Exception:
            # Inspect partial output too: a generator may create its main file
            # before failing while copying an auxiliary sidecar.
            pass
        outputs = sorted(temp_destination.iterdir(), key=lambda path: path.name)
        if not outputs:
            return [main_destination]
        destinations = [command_dest / output.name for output in outputs]
        if main_destination not in destinations:
            destinations.insert(0, main_destination)
        return destinations


def _install_commands(
    target: AssistantTarget,
    module: Module,
    local_module_path: Path,
    project_path: str | None,
    force: bool = False,
    scope: str = "project",
    on_symlink_conflict: SymlinkConflictPolicy = "replace",
    planned_commands: list[_CommandInstallPlan] | None = None,
) -> tuple[list[str], list[str]]:
    """Install commands for a target. Returns (installed, failed) lists."""
    if not module.commands:
        return [], []

    installed: list[str] = []
    failed: list[str] = []

    path_context = project_path or ""
    command_dest = target.get_command_path(path_context, scope)

    if command_dest is None:
        console.print(
            f"  [yellow]Slash commands are not supported by {target.name} "
            f"in {scope}-scoped installs; skipping. Please submit an issue or "
            f"PR if this has changed: "
            f"https://github.com/LobsterTrap/lola[/yellow]"
        )
        return [], []

    command_plans = planned_commands
    if command_plans is None:
        command_plans = _plan_command_installs(
            target,
            module,
            local_module_path,
            project_path,
            force,
            scope,
            on_symlink_conflict,
        )

    for (cmd, source), plan in zip(
        zip(module.commands, module.get_command_paths_from(local_module_path)),
        command_plans,
    ):
        if plan.action == "skip":
            continue
        if plan.action == "failed":
            failed.append(cmd)
            continue
        if plan.action == "already-installed":
            installed.append(plan.effective_name)
            continue

        main_destination = command_dest / target.get_command_filename(
            module.name, plan.effective_name
        )
        skip_command = False
        for destination in plan.destinations:
            resource = (
                f"command '{plan.effective_name}'"
                if destination == main_destination
                else f"command sidecar for '{plan.effective_name}'"
            )
            conflict_action = _destination_symlink_conflict_action(
                target, module, destination, resource, on_symlink_conflict
            )
            if conflict_action == "skip":
                skip_command = True
            elif conflict_action == "replace":
                unlink_symlink_if_present(destination)
        if skip_command:
            continue

        if target.generate_command(
            source, command_dest, plan.effective_name, module.name
        ):
            installed.append(plan.effective_name)
        else:
            failed.append(cmd)

    return installed, failed


@dataclass(frozen=True)
class _CommandInstallPlan:
    """A command decision resolved before any target resources are written."""

    effective_name: str
    action: Literal["install", "skip", "failed", "already-installed"]
    destinations: tuple[Path, ...] = ()


def _plan_command_installs(
    target: AssistantTarget,
    module: Module,
    local_module_path: Path,
    project_path: str | None,
    force: bool,
    scope: str,
    on_symlink_conflict: SymlinkConflictPolicy,
) -> list[_CommandInstallPlan]:
    """Resolve prompts and validate final command destinations without writes."""
    if not module.commands:
        return []

    command_dest = target.get_command_path(project_path or "", scope)
    if command_dest is None:
        return []

    plans: list[_CommandInstallPlan] = []
    sources = module.get_command_paths_from(local_module_path)
    for cmd, source in zip(module.commands, sources):
        effective_name = cmd
        initial_destinations = _command_output_destinations(
            target, source, command_dest, cmd, module.name
        )
        main_destination = command_dest / target.get_command_filename(module.name, cmd)
        main_conflict_action = _destination_symlink_conflict_action(
            target, module, main_destination, f"command '{cmd}'", on_symlink_conflict
        )
        skip_command = main_conflict_action == "skip"
        for destination in initial_destinations:
            if destination == main_destination:
                continue
            sidecar_action = _destination_symlink_conflict_action(
                target,
                module,
                destination,
                f"command sidecar for '{cmd}'",
                on_symlink_conflict,
            )
            skip_command = skip_command or sidecar_action == "skip"
        if skip_command:
            plans.append(_CommandInstallPlan(cmd, "skip", tuple(initial_destinations)))
            continue

        if (
            main_conflict_action != "replace"
            and main_destination.exists()
            and not force
        ):
            if _generation_is_idempotent(
                lambda d: target.generate_command(source, d, cmd, module.name),
                command_dest,
            ):
                plans.append(
                    _CommandInstallPlan(
                        cmd, "already-installed", tuple(initial_destinations)
                    )
                )
                continue
            if not is_interactive():
                plans.append(
                    _CommandInstallPlan(cmd, "failed", tuple(initial_destinations))
                )
                continue
            action, new_name = prompt_command_conflict(cmd, module.name)
            if action == "skip":
                plans.append(
                    _CommandInstallPlan(cmd, "failed", tuple(initial_destinations))
                )
                continue
            if action == "rename":
                effective_name = new_name

        final_destinations = (
            initial_destinations
            if effective_name == cmd
            else _command_output_destinations(
                target, source, command_dest, effective_name, module.name
            )
        )
        final_main_destination = command_dest / target.get_command_filename(
            module.name, effective_name
        )
        final_main_action = _destination_symlink_conflict_action(
            target,
            module,
            final_main_destination,
            f"command '{effective_name}'",
            on_symlink_conflict,
        )
        final_skip = final_main_action == "skip"
        for destination in final_destinations:
            if destination == final_main_destination:
                continue
            sidecar_action = _destination_symlink_conflict_action(
                target,
                module,
                destination,
                f"command sidecar for '{effective_name}'",
                on_symlink_conflict,
            )
            final_skip = final_skip or sidecar_action == "skip"
        if final_skip:
            plans.append(
                _CommandInstallPlan(effective_name, "skip", tuple(final_destinations))
            )
            continue
        plans.append(
            _CommandInstallPlan(effective_name, "install", tuple(final_destinations))
        )

    return plans


@dataclass(frozen=True)
class _AgentInstallPlan:
    """An agent decision resolved before any target resources are written."""

    effective_name: str
    action: Literal["install", "skip", "failed", "already-installed"]
    destination: Path


def _plan_agent_installs(
    target: AssistantTarget,
    module: Module,
    local_module_path: Path,
    project_path: str | None,
    force: bool = False,
    scope: str = "project",
    on_symlink_conflict: SymlinkConflictPolicy = "replace",
) -> list[_AgentInstallPlan]:
    """Resolve agent prompts and final destinations before any writes."""
    if not module.agents or not target.supports_agents:
        return []

    path_context = project_path or ""
    agent_dest = target.get_agent_path(path_context, scope)
    if not agent_dest:
        return []

    plans: list[_AgentInstallPlan] = []
    for agent, source in zip(
        module.agents, module.get_agent_paths_from(local_module_path)
    ):
        effective_agent = agent
        dest_file = agent_dest / target.get_agent_filename(module.name, agent)
        conflict_action = _destination_symlink_conflict_action(
            target, module, dest_file, f"agent '{agent}'", on_symlink_conflict
        )
        if conflict_action == "skip":
            plans.append(_AgentInstallPlan(agent, "skip", dest_file))
            continue

        if conflict_action != "replace" and dest_file.exists() and not force:
            if _generation_is_idempotent(
                lambda d: target.generate_agent(source, d, agent, module.name),
                agent_dest,
            ):
                plans.append(_AgentInstallPlan(agent, "already-installed", dest_file))
                continue
            if not is_interactive():
                plans.append(_AgentInstallPlan(agent, "failed", dest_file))
                continue
            action, new_name = prompt_agent_conflict(agent, module.name)
            if action == "skip":
                plans.append(_AgentInstallPlan(agent, "failed", dest_file))
                continue
            elif action == "rename":
                effective_agent = new_name

        final_dest_file = agent_dest / target.get_agent_filename(
            module.name, effective_agent
        )
        final_conflict_action = _destination_symlink_conflict_action(
            target,
            module,
            final_dest_file,
            f"agent '{effective_agent}'",
            on_symlink_conflict,
        )
        if final_conflict_action == "skip":
            plans.append(_AgentInstallPlan(effective_agent, "skip", final_dest_file))
            continue
        plans.append(_AgentInstallPlan(effective_agent, "install", final_dest_file))

    return plans


def _install_agents(
    target: AssistantTarget,
    module: Module,
    local_module_path: Path,
    project_path: str | None,
    force: bool = False,
    scope: str = "project",
    on_symlink_conflict: SymlinkConflictPolicy = "replace",
    planned_agents: list[_AgentInstallPlan] | None = None,
) -> tuple[list[str], list[str]]:
    """Install agents for a target. Returns (installed, failed) lists."""
    if not module.agents or not target.supports_agents:
        return [], []

    path_context = project_path or ""
    agent_dest = target.get_agent_path(path_context, scope)
    if not agent_dest:
        return [], []

    plans = planned_agents
    if plans is None:
        plans = _plan_agent_installs(
            target,
            module,
            local_module_path,
            project_path,
            force,
            scope,
            on_symlink_conflict,
        )

    installed: list[str] = []
    failed: list[str] = []
    for (agent, source), plan in zip(
        zip(module.agents, module.get_agent_paths_from(local_module_path)), plans
    ):
        if plan.action == "skip":
            continue
        if plan.action == "failed":
            failed.append(agent)
            continue
        if plan.action == "already-installed":
            installed.append(plan.effective_name)
            continue

        final_conflict_action = _destination_symlink_conflict_action(
            target,
            module,
            plan.destination,
            f"agent '{plan.effective_name}'",
            on_symlink_conflict,
        )
        if final_conflict_action == "skip":
            continue
        if final_conflict_action == "replace":
            unlink_symlink_if_present(plan.destination)

        if target.generate_agent(source, agent_dest, plan.effective_name, module.name):
            installed.append(plan.effective_name)
        else:
            failed.append(agent)

    return installed, failed


def _install_instructions(
    target: AssistantTarget,
    module: Module,
    local_module_path: Path,
    project_path: str | None,
    append_context: list[str] | None = None,
    scope: str = "project",
    on_symlink_conflict: SymlinkConflictPolicy = "replace",
) -> bool:
    """Install module instructions for a target. Returns True if installed."""

    if not module.has_instructions:
        return False

    if scope == "project" and not project_path:
        return False

    instructions_dest = target.get_instructions_path(project_path or "", scope)
    instructions_file_dest = target.get_instructions_destination_path(
        project_path or "", module.name, scope
    )
    conflict_action = _destination_symlink_conflict_action(
        target, module, instructions_file_dest, "instructions", on_symlink_conflict
    )
    if conflict_action == "skip":
        return False
    # Defer unlinking until source/context validation has completed.
    replace_instructions_symlink = conflict_action == "replace"

    # --append-context: insert references instead of verbatim copy
    if append_context:
        project_root = Path(cast(str, project_path)).resolve() if project_path else None
        references: list[str] = []
        missing_files: list[str] = []
        seen_paths: set[str] = set()

        for ctx_path in append_context:
            stripped = ctx_path.strip()
            if not stripped:
                continue

            # Determine the actual file path
            if Path(stripped).is_absolute():
                context_file = Path(stripped)
            else:
                context_file = local_module_path / stripped

            if not context_file.exists():
                missing_files.append(stripped)
                continue

            # Compute path for reference
            resolved = context_file.resolve()
            if project_root is not None:
                try:
                    relative_path = resolved.relative_to(project_root)
                except ValueError:
                    relative_path = resolved
            else:
                relative_path = resolved

            ref_text = f"Read the module context from `{relative_path}`"

            # Deduplicate
            if ref_text not in seen_paths:
                seen_paths.add(ref_text)
                references.append(ref_text)

        if missing_files:
            for mf in missing_files:
                console.print(f"  [red]Context file not found: {mf}[/red]")
            return False

        if references:
            if replace_instructions_symlink:
                unlink_symlink_if_present(instructions_file_dest)
            return target.generate_instructions(
                references, instructions_dest, module.name
            )

        # All were empty strings
        return False

    # Default: verbatim copy of AGENTS.md
    if not module.has_instructions:
        return False

    instructions_source = module.get_instructions_path_from(local_module_path)
    if not instructions_source.exists():
        return False

    if replace_instructions_symlink:
        unlink_symlink_if_present(instructions_file_dest)
    return target.generate_instructions(
        instructions_source, instructions_dest, module.name
    )


def _install_mcps(
    target: AssistantTarget,
    module: Module,
    local_module_path: Path,
    project_path: str | None,
    scope: str = "project",
    on_symlink_conflict: SymlinkConflictPolicy = "replace",
) -> tuple[list[str], list[str]]:
    """Install MCPs for a target. Returns (installed, failed) lists."""
    if not module.mcps:
        return [], []

    path_context = project_path or ""
    mcp_dest = target.get_mcp_path(path_context, scope)
    if mcp_dest is None:
        console.print(
            f"  [yellow]MCP servers are not supported by {target.name} "
            f"in {scope}-scoped installs; skipping. Please submit an issue or "
            f"PR if this has changed: "
            f"https://github.com/LobsterTrap/lola[/yellow]"
        )
        return [], []

    conflict_action = _destination_symlink_conflict_action(
        target, module, mcp_dest, "MCP configuration", on_symlink_conflict
    )
    if conflict_action == "skip":
        return [], []

    if module.mcps_data:
        from lola.agent_plugins import materialize_module_mcps
        from lola.agent_plugins import module_plugin_data_path

        plugin_data_dest = module_plugin_data_path(module.name, scope, project_path)
        plugin_data_action = _destination_symlink_conflict_action(
            target, module, plugin_data_dest, "MCP plugin data", on_symlink_conflict
        )
        if plugin_data_action == "skip":
            return [], []

        content_dirname = get_content_dirname(module)
        content_path = plugin_mcp_root(local_module_path, content_dirname)
        servers = materialize_module_mcps(
            module.mcps_data,
            content_path,
            module.name,
            scope,
            project_path,
            create_data_dir=False,
        )
        if not servers:
            return [], list(module.mcps)
        if plugin_data_action == "replace":
            unlink_symlink_if_present(plugin_data_dest)
        plugin_data_dest.mkdir(parents=True, exist_ok=True)
        if conflict_action == "replace":
            unlink_symlink_if_present(mcp_dest)
        if target.generate_mcps(servers, mcp_dest, module.name):
            return list(servers), []
        return [], list(module.mcps)

    content_dirname = get_content_dirname(module)
    content_path = plugin_mcp_root(local_module_path, content_dirname)
    mcps_file = content_path / config.MCPS_FILE
    if not mcps_file.exists():
        return [], list(module.mcps)

    try:
        mcps_data = json.loads(mcps_file.read_text())
        servers = mcps_data.get("mcpServers", {})
    except json.JSONDecodeError:
        return [], list(module.mcps)

    if not servers:
        return [], list(module.mcps)
    if conflict_action == "replace":
        unlink_symlink_if_present(mcp_dest)

    # Generate MCPs
    if target.generate_mcps(servers, mcp_dest, module.name):
        installed = list(servers.keys())
        return installed, []

    return [], list(module.mcps)


def _print_summary(
    assistant: str,
    installed_skills: list[str],
    installed_commands: list[str],
    installed_agents: list[str],
    installed_mcps: list[str],
    has_instructions: bool,
    failed_skills: list[str],
    failed_commands: list[str],
    failed_agents: list[str],
    failed_mcps: list[str],
    module_name: str,
    verbose: bool,
) -> None:
    """Print installation summary."""
    if not (
        installed_skills
        or installed_commands
        or installed_agents
        or installed_mcps
        or has_instructions
    ):
        return

    parts: list[str] = []
    if installed_skills:
        parts.append(
            f"{len(installed_skills)} skill{'s' if len(installed_skills) != 1 else ''}"
        )
    if installed_commands:
        parts.append(
            f"{len(installed_commands)} command{'s' if len(installed_commands) != 1 else ''}"
        )
    if installed_agents:
        parts.append(
            f"{len(installed_agents)} agent{'s' if len(installed_agents) != 1 else ''}"
        )
    if installed_mcps:
        parts.append(
            f"{len(installed_mcps)} MCP{'s' if len(installed_mcps) != 1 else ''}"
        )
    if has_instructions:
        parts.append("instructions")

    console.print(f"  [green]{assistant}[/green] [dim]({', '.join(parts)})[/dim]")

    if verbose:
        for skill in installed_skills:
            console.print(f"    [green]{skill}[/green]")
        for cmd in installed_commands:
            console.print(f"    [green]/{cmd}[/green]")
        for agent in installed_agents:
            console.print(f"    [green]@{agent}[/green]")
        for mcp in installed_mcps:
            console.print(f"    [green]mcp:{mcp}[/green]")
        if has_instructions:
            console.print("    [green]instructions[/green]")

    if failed_skills or failed_commands or failed_agents or failed_mcps:
        for skill in failed_skills:
            console.print(f"    [red]{skill}[/red] [dim](source not found)[/dim]")
        for cmd in failed_commands:
            console.print(f"    [red]{cmd}[/red] [dim](source not found)[/dim]")
        for agent in failed_agents:
            console.print(f"    [red]{agent}[/red] [dim](source not found)[/dim]")
        for mcp in failed_mcps:
            console.print(f"    [red]{mcp}[/red] [dim](source not found)[/dim]")


def install_to_assistant(
    module: Module,
    assistant: str,
    scope: str,
    project_path: Optional[str],
    local_modules: Path,
    registry: InstallationRegistry,
    verbose: bool = False,
    force: bool = False,
    pre_install_script: Optional[str] = None,
    post_install_script: Optional[str] = None,
    append_context: Optional[list[str]] = None,
    on_symlink_conflict: SymlinkConflictPolicy = "replace",
) -> int:
    """Install module to a specific assistant."""
    # Late import to avoid circular imports - get_target is defined in __init__.py
    from lola.targets import get_target

    target = get_target(assistant)

    if not _preflight_local_module_copy(
        target, module, local_modules, on_symlink_conflict
    ):
        return 0

    planned_commands = _plan_command_installs(
        target,
        module,
        module.path,
        project_path,
        force,
        scope,
        on_symlink_conflict,
    )
    planned_agents = _plan_agent_installs(
        target,
        module,
        module.path,
        project_path,
        force,
        scope,
        on_symlink_conflict,
    )
    _preflight_install_destinations(
        target,
        module,
        project_path,
        scope,
        on_symlink_conflict,
        local_modules,
        planned_commands,
        planned_agents,
    )
    planned_skills = (
        None
        if target.uses_managed_section
        else _plan_skill_installs(
            target,
            module,
            module.path,
            project_path,
            scope,
            force,
            on_symlink_conflict,
        )
    )

    local_module_path = copy_module_to_local(module, local_modules)

    if pre_install_script:
        try:
            _run_install_hook(
                "pre-install",
                pre_install_script,
                module,
                local_module_path,
                project_path or "",
                assistant,
                scope,
            )
        except InstallationError:
            _remove_local_module_copy(module, local_module_path)
            raise

    # Hooks or other work after the initial preflight may introduce a new
    # destination conflict. Recheck every planned output before any writes.
    try:
        _preflight_install_destinations(
            target,
            module,
            project_path,
            scope,
            on_symlink_conflict,
            local_modules,
            planned_commands,
            planned_agents,
        )
    except InstallationError:
        _remove_local_module_copy(module, local_module_path)
        raise

    try:
        installed_skills, failed_skills = _install_skills(
            target,
            module,
            local_module_path,
            project_path,
            scope,
            force,
            on_symlink_conflict,
            planned_skills,
        )
    except InstallationError:
        _remove_local_module_copy(module, local_module_path)
        raise
    installed_commands, failed_commands = _install_commands(
        target,
        module,
        local_module_path,
        project_path,
        force,
        scope,
        on_symlink_conflict,
        planned_commands,
    )
    installed_agents, failed_agents = _install_agents(
        target,
        module,
        local_module_path,
        project_path,
        force,
        scope,
        on_symlink_conflict,
        planned_agents,
    )
    installed_mcps, failed_mcps = _install_mcps(
        target,
        module,
        local_module_path,
        project_path,
        scope,
        on_symlink_conflict,
    )
    instructions_installed = _install_instructions(
        target,
        module,
        local_module_path,
        project_path,
        append_context,
        scope,
        on_symlink_conflict,
    )

    _print_summary(
        assistant,
        installed_skills,
        installed_commands,
        installed_agents,
        installed_mcps,
        instructions_installed,
        failed_skills,
        failed_commands,
        failed_agents,
        failed_mcps,
        module.name,
        verbose,
    )

    if (
        installed_skills
        or installed_commands
        or installed_agents
        or installed_mcps
        or instructions_installed
    ):
        registry.add(
            Installation(
                module_name=module.name,
                assistant=assistant,
                scope=scope,
                project_path=project_path,
                skills=installed_skills,
                commands=installed_commands,
                agents=installed_agents,
                mcps=installed_mcps,
                has_instructions=instructions_installed,
                append_context=append_context,
            )
        )

    if post_install_script:
        try:
            _run_install_hook(
                "post-install",
                post_install_script,
                module,
                local_module_path,
                project_path or "",
                assistant,
                scope,
            )
        except InstallationError as e:
            console.print("[yellow]Warning: post-install hook failed[/yellow]")
            console.print(f"[yellow]{e}[/yellow]")
            console.print(
                "[yellow]Installation completed but post-install hook failed[/yellow]"
            )

    return (
        len(installed_skills)
        + len(installed_commands)
        + len(installed_agents)
        + len(installed_mcps)
        + (1 if instructions_installed else 0)
    )


# =============================================================================
# Uninstall helpers
# =============================================================================


def _uninstall_skills(
    target: AssistantTarget,
    inst: Installation,
) -> tuple[list[str], list[str]]:
    """Uninstall skills for a target. Returns (removed, failed) lists."""
    if not inst.skills:
        return [], []

    removed: list[str] = []
    failed: list[str] = []

    path_context = inst.project_path or ""
    scope = inst.scope
    skill_dest = target.get_skill_path(path_context, scope)

    for skill in inst.skills:
        if target.remove_skill(skill_dest, skill):
            removed.append(skill)
        else:
            failed.append(skill)

    return removed, failed


def _uninstall_commands(
    target: AssistantTarget,
    inst: Installation,
) -> tuple[list[str], list[str]]:
    """Uninstall commands for a target. Returns (removed, failed) lists."""
    if not inst.commands:
        return [], []

    removed: list[str] = []
    failed: list[str] = []

    path_context = inst.project_path or ""
    scope = inst.scope
    command_dest = target.get_command_path(path_context, scope)

    if command_dest is None:
        return [], []

    for cmd in inst.commands:
        if target.remove_command(command_dest, cmd, inst.module_name):
            removed.append(cmd)
        else:
            failed.append(cmd)

    return removed, failed


def _uninstall_agents(
    target: AssistantTarget,
    inst: Installation,
) -> tuple[list[str], list[str]]:
    """Uninstall agents for a target. Returns (removed, failed) lists."""
    if not inst.agents or not target.supports_agents:
        return [], []

    path_context = inst.project_path or ""
    scope = inst.scope
    agent_dest = target.get_agent_path(path_context, scope)
    if not agent_dest:
        return [], []

    removed: list[str] = []
    failed: list[str] = []

    for agent in inst.agents:
        if target.remove_agent(agent_dest, agent, inst.module_name):
            removed.append(agent)
        else:
            failed.append(agent)

    return removed, failed


def _uninstall_instructions(
    target: AssistantTarget,
    inst: Installation,
) -> bool:
    """Uninstall module instructions for a target. Returns True if removed."""
    if not inst.has_instructions:
        return False

    path_context = inst.project_path or ""
    scope = inst.scope
    instructions_dest = target.get_instructions_path(path_context, scope)
    return target.remove_instructions(instructions_dest, inst.module_name)


def _uninstall_mcps(
    target: AssistantTarget,
    inst: Installation,
) -> tuple[list[str], list[str]]:
    """Uninstall MCPs for a target. Returns (removed, failed) lists."""
    if not inst.mcps:
        return [], []

    path_context = inst.project_path or ""
    scope = inst.scope
    mcp_dest = target.get_mcp_path(path_context, scope)
    if not mcp_dest:
        return [], []

    if target.remove_mcps(mcp_dest, inst.module_name, list(inst.mcps)):
        return list(inst.mcps), []

    return [], list(inst.mcps)


def _print_uninstall_summary(
    assistant: str,
    removed_skills: list[str],
    removed_commands: list[str],
    removed_agents: list[str],
    removed_mcps: list[str],
    had_instructions: bool,
    module_name: str,
    verbose: bool,
) -> None:
    """Print uninstall summary."""
    if not (
        removed_skills
        or removed_commands
        or removed_agents
        or removed_mcps
        or had_instructions
    ):
        return

    parts: list[str] = []
    if removed_skills:
        parts.append(
            f"{len(removed_skills)} skill{'s' if len(removed_skills) != 1 else ''}"
        )
    if removed_commands:
        parts.append(
            f"{len(removed_commands)} command{'s' if len(removed_commands) != 1 else ''}"
        )
    if removed_agents:
        parts.append(
            f"{len(removed_agents)} agent{'s' if len(removed_agents) != 1 else ''}"
        )
    if removed_mcps:
        parts.append(f"{len(removed_mcps)} MCP{'s' if len(removed_mcps) != 1 else ''}")
    if had_instructions:
        parts.append("instructions")

    console.print(f"  [green]{assistant}[/green] [dim]({', '.join(parts)})[/dim]")

    if verbose:
        for skill in removed_skills:
            console.print(f"    [dim]- {skill}[/dim]")
        for cmd in removed_commands:
            console.print(f"    [dim]- /{cmd}[/dim]")
        for agent in removed_agents:
            console.print(f"    [dim]- @{agent}[/dim]")
        for mcp in removed_mcps:
            console.print(f"    [dim]- mcp:{mcp}[/dim]")
        if had_instructions:
            console.print("    [dim]- instructions[/dim]")


def uninstall_from_assistant(
    inst: Installation,
    registry: InstallationRegistry,
    verbose: bool = False,
    local_modules: Optional[Path] = None,
) -> int:
    """Uninstall module from a specific assistant.

    Args:
        inst: Installation record describing what to remove
        registry: Registry to remove installation from
        verbose: Print detailed output
        local_modules: Optional path to local modules directory for cleanup

    Returns:
        Count of items removed
    """
    # Late import to avoid circular imports
    from lola.targets import get_target

    target = get_target(inst.assistant)

    removed_skills, _ = _uninstall_skills(target, inst)
    removed_commands, _ = _uninstall_commands(target, inst)
    removed_agents, _ = _uninstall_agents(target, inst)
    removed_mcps, _ = _uninstall_mcps(target, inst)
    instructions_removed = _uninstall_instructions(target, inst)

    _print_uninstall_summary(
        inst.assistant,
        removed_skills,
        removed_commands,
        removed_agents,
        removed_mcps,
        instructions_removed,
        inst.module_name,
        verbose,
    )

    # Clean up local module copy if requested
    if local_modules:
        source_module = local_modules / inst.module_name
        if source_module.is_symlink():
            source_module.unlink()
        elif source_module.exists():
            shutil.rmtree(source_module)

    # Remove from registry
    registry.remove(inst.module_name, inst.assistant)

    return (
        len(removed_skills)
        + len(removed_commands)
        + len(removed_agents)
        + len(removed_mcps)
        + (1 if instructions_removed else 0)
    )
