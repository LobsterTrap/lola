"""
config:
    Configuration and paths for the lola package manager
"""

import os
from pathlib import Path
from typing import Literal

import yaml

# Base lola directory
LOLA_HOME = Path(os.environ.get("LOLA_HOME", Path.home() / ".lola"))

# Where modules are stored after being added
MODULES_DIR = LOLA_HOME / "modules"

# Installation tracking file
INSTALLED_FILE = LOLA_HOME / "installed.yml"

# Marketplace directories
MARKET_DIR = LOLA_HOME / "market"
CACHE_DIR = MARKET_DIR / "cache"

# Skill definition filename
SKILL_FILE = "SKILL.md"

# MCP servers definition filename
MCPS_FILE = "mcps.json"

SymlinkConflictPolicy = Literal["replace", "skip", "error"]


def get_install_symlink_conflict_policy() -> SymlinkConflictPolicy | None:
    """Read the optional user-wide install symlink policy.

    Lola currently has no project configuration loader. Keep this setting
    scoped to ``LOLA_HOME/config.yml`` rather than inventing merge rules.
    """
    config_path = LOLA_HOME / "config.yml"
    try:
        with config_path.open(encoding="utf-8") as config_file:
            data = yaml.safe_load(config_file)
    except FileNotFoundError:
        return None
    except (OSError, yaml.YAMLError) as exc:
        raise ValueError(f"Could not read Lola config at {config_path}: {exc}") from exc

    if data is None:
        return None
    if not isinstance(data, dict):
        raise ValueError(f"Lola config at {config_path} must be a YAML mapping")

    install_settings = data.get("install", {})
    if not isinstance(install_settings, dict):
        raise ValueError(f"'install' in {config_path} must be a YAML mapping")

    policy = install_settings.get("on_symlink_conflict")
    if policy is None:
        return None
    if policy in ("replace", "skip", "error"):
        return policy
    raise ValueError(
        "'install.on_symlink_conflict' in "
        f"{config_path} must be one of: replace, skip, error"
    )


def get_user_config_dir() -> Path:
    """Get the user-scope config directory for OpenCode.

    lola installs to OpenCode's XDG location: ``$XDG_CONFIG_HOME/opencode``
    when ``XDG_CONFIG_HOME`` is set, otherwise ``~/.config/opencode``.

    OpenCode also reads from other platform-specific/system config paths,
    but lola always uses the XDG path above and does not provide a way to
    choose a different location.
    """
    xdg_config_home = os.environ.get("XDG_CONFIG_HOME")
    base = Path(xdg_config_home) if xdg_config_home else Path.home() / ".config"
    return base / "opencode"
