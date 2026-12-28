# Install Hooks

Execute custom scripts before or after module installation for setup, validation, or cleanup tasks.

## Hook Types

- **Pre-install**: Runs before installation (validate prerequisites, download resources)
- **Post-install**: Runs after installation (run verification, display instructions)

## Configuration

**Module metadata** (`lola.yaml` or `lola.yml`, at the module root or in `module/`):

```yaml
hooks:
  pre-install: scripts/check-deps.sh
  post-install: scripts/verify.sh
```

**CLI flags** (override module metadata):

```bash
lola install my-module --pre-install scripts/setup.sh --post-install scripts/verify.sh
```

**Marketplace definition:**

```yaml
modules:
  - name: data-tools
    hooks:
      pre-install: scripts/check-python.sh
      post-install: scripts/install-deps.sh
```

## Run Hooks Once

By default the hooks run once for each assistant. With `--hooks-once` they run
once for the whole installation. The pre-install hook runs before the first
assistant and the post-install hook after the last one:

```bash
lola install my-module --hooks-once
```

`LOLA_ASSISTANT` is `all` in this case.

## Hook Environment

Scripts receive these environment variables:

| Variable | Description |
|----------|-------------|
| `LOLA_MODULE_NAME` | Module being installed |
| `LOLA_MODULE_PATH` | Path to local module copy |
| `LOLA_PROJECT_PATH` | Project installation directory (empty with `--scope user`) |
| `LOLA_ASSISTANT` | Target assistant (claude-code, cursor, etc.) or `all` |
| `LOLA_SCOPE` | Installation scope (project or user) |
| `LOLA_HOOK` | Hook type (pre-install or post-install) |

## Example Hook Script

```bash
#!/bin/bash
# scripts/check-deps.sh - Pre-install hook

echo "Checking dependencies for ${LOLA_MODULE_NAME}..."
echo "Installing to: ${LOLA_PROJECT_PATH}"
echo "Target assistant: ${LOLA_ASSISTANT}"

# Check for required tools
if ! command -v sed &> /dev/null; then
    echo "Error: sed is required but not installed"
    exit 1
fi

# Validate Python version
if ! python3 --version | grep -q "3\.[0-9]"; then
    echo "Error: Python 3.x is required"
    exit 1
fi

echo "All dependencies met for ${LOLA_MODULE_NAME}"
exit 0
```

## Precedence

1. **CLI flags** - highest priority
2. **Module metadata** (`lola.yaml`, or `lola.yml` when `.yaml` is absent)
3. **Marketplace definition** - lowest priority

## Error Handling

- **Pre-install failure**: Aborts installation and cleans up
- **Post-install failure**: Shows warning but keeps installation

!!! warning
    Hooks execute with your user permissions. Only use hooks from trusted modules and review scripts before running.
