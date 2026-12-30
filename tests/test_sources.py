"""Tests for the sources module."""

from pathlib import Path
import tarfile
import zipfile
from unittest.mock import patch, MagicMock

import pytest
import yaml

from lola.exceptions import (
    ModuleNameError,
    SecurityError,
    SourceError,
    UnsupportedSourceError,
)
from lola.parsers import (
    download_file,
    validate_module_name,
    GitSourceHandler,
    ZipSourceHandler,
    TarSourceHandler,
    ZipUrlSourceHandler,
    TarUrlSourceHandler,
    FolderSourceHandler,
    fetch_module,
    fetch_module_as_name,
    move_fetched_module_to_name,
    predict_module_name,
    detect_source_type,
    save_source_info,
    load_source_info,
    update_module,
    SOURCE_FILE,
)


class TestMoveFetchedModuleToName:
    """Tests for move_fetched_module_to_name()."""

    def test_renames_fetched_module_to_registry_name(self, tmp_path):
        """Fetched modules can be stored under an explicit registry name."""
        fetched = tmp_path / "repository-name"
        fetched.mkdir()
        (fetched / "module.txt").write_text("content")

        result = move_fetched_module_to_name(fetched, "registry-name")

        assert result == tmp_path / "registry-name"
        assert (result / "module.txt").read_text() == "content"
        assert not fetched.exists()

    def test_does_not_overwrite_existing_registry_name(self, tmp_path):
        """Existing registry-name modules are preserved on name collisions."""
        fetched = tmp_path / "repository-name"
        fetched.mkdir()
        (fetched / "module.txt").write_text("new content")
        existing = tmp_path / "registry-name"
        existing.mkdir()
        existing_marker = existing / "module.txt"
        existing_marker.write_text("existing content")

        with pytest.raises(FileExistsError, match="already exists"):
            move_fetched_module_to_name(fetched, "registry-name")

        assert existing_marker.read_text() == "existing content"
        assert not fetched.exists()


class TestFetchModuleAsName:
    """Tests for fetch_module_as_name()."""

    def test_fetches_into_explicit_registry_name(self, tmp_path):
        """Fetched modules are stored under the registry name in the destination."""
        source = tmp_path / "repository-name"
        source.mkdir()
        (source / "module.txt").write_text("content")
        modules_dir = tmp_path / "modules"

        result = fetch_module_as_name(str(source), modules_dir, "registry-name")

        assert result == modules_dir / "registry-name"
        assert (result / "module.txt").read_text() == "content"
        assert not (modules_dir / "repository-name").exists()

    def test_existing_registry_name_fails_before_fetching(self, tmp_path):
        """A canonical-name collision does not touch repo-derived destinations."""
        source = tmp_path / "repository-name"
        source.mkdir()
        (source / "module.txt").write_text("new content")
        modules_dir = tmp_path / "modules"
        existing = modules_dir / "registry-name"
        existing.mkdir(parents=True)
        existing_marker = existing / "module.txt"
        existing_marker.write_text("existing content")

        with pytest.raises(FileExistsError, match="already exists"):
            fetch_module_as_name(str(source), modules_dir, "registry-name")

        assert existing_marker.read_text() == "existing content"
        assert not (modules_dir / "repository-name").exists()


class TestValidateModuleName:
    """Tests for validate_module_name()."""

    def test_valid_name(self):
        """Accept valid module names."""
        assert validate_module_name("mymodule") == "mymodule"
        assert validate_module_name("my-module") == "my-module"
        assert validate_module_name("my_module") == "my_module"
        assert validate_module_name("module123") == "module123"

    def test_empty_name(self):
        """Reject empty names."""
        with pytest.raises(ModuleNameError, match="cannot be empty"):
            validate_module_name("")

    def test_path_traversal_dot(self):
        """Reject . and .. names."""
        with pytest.raises(ModuleNameError, match="path traversal"):
            validate_module_name(".")
        with pytest.raises(ModuleNameError, match="path traversal"):
            validate_module_name("..")

    def test_path_separators(self):
        """Reject names with path separators."""
        with pytest.raises(ModuleNameError, match="path separators"):
            validate_module_name("foo/bar")
        with pytest.raises(ModuleNameError, match="path separators"):
            validate_module_name("foo\\bar")

    def test_hidden_names(self):
        """Reject names starting with dot."""
        with pytest.raises(ModuleNameError, match="cannot start with"):
            validate_module_name(".hidden")

    def test_control_characters(self):
        """Reject names with control characters."""
        with pytest.raises(ModuleNameError, match="control characters"):
            validate_module_name("foo\x00bar")
        with pytest.raises(ModuleNameError, match="control characters"):
            validate_module_name("foo\nbar")


class TestGitSourceHandler:
    """Tests for GitSourceHandler."""

    def setup_method(self):
        """Set up handler for tests."""
        self.handler = GitSourceHandler()

    def test_can_handle_git_extension(self):
        """Handle URLs ending with .git."""
        assert self.handler.can_handle("https://example.com/repo.git") is True
        assert self.handler.can_handle("git@example.com:user/repo.git") is True

    def test_can_handle_git_scheme(self):
        """Handle git:// and ssh:// schemes."""
        assert self.handler.can_handle("git://github.com/user/repo") is True
        assert self.handler.can_handle("ssh://git@github.com/user/repo") is True

    def test_can_handle_github(self):
        """Handle GitHub HTTPS URLs."""
        assert self.handler.can_handle("https://github.com/user/repo") is True

    def test_can_handle_gitlab(self):
        """Handle GitLab HTTPS URLs."""
        assert self.handler.can_handle("https://gitlab.com/user/repo") is True

    def test_can_handle_bitbucket(self):
        """Handle Bitbucket HTTPS URLs."""
        assert self.handler.can_handle("https://bitbucket.org/user/repo") is True

    def test_can_handle_self_hosted(self):
        """Handle self-hosted git instance HTTPS URLs."""
        assert (
            self.handler.can_handle("https://gitlab.internal.company.com/org/repo")
            is True
        )
        assert self.handler.can_handle("https://git.example.com/user/repo") is True
        assert self.handler.can_handle("http://192.168.1.100:3000/org/repo") is True

    def test_cannot_handle_no_host(self):
        """Don't handle URLs without a valid host."""
        assert self.handler.can_handle("https://") is False

    def test_cannot_handle_local_path(self):
        """Don't handle local paths."""
        assert self.handler.can_handle("/path/to/folder") is False


class TestZipSourceHandler:
    """Tests for ZipSourceHandler."""

    def setup_method(self):
        """Set up handler for tests."""
        self.handler = ZipSourceHandler()

    def test_can_handle_existing_zip(self, tmp_path):
        """Handle existing zip files."""
        zip_file = tmp_path / "test.zip"
        with zipfile.ZipFile(zip_file, "w") as zf:
            zf.writestr("test.txt", "content")
        assert self.handler.can_handle(str(zip_file)) is True

    def test_cannot_handle_nonexistent_zip(self, tmp_path):
        """Don't handle nonexistent zip files."""
        zip_file = tmp_path / "nonexistent.zip"
        assert self.handler.can_handle(str(zip_file)) is False

    def test_cannot_handle_non_zip(self, tmp_path):
        """Don't handle non-zip files."""
        txt_file = tmp_path / "test.txt"
        txt_file.write_text("content")
        assert self.handler.can_handle(str(txt_file)) is False

    def test_fetch_simple_zip(self, tmp_path):
        """Fetch from a simple zip file."""
        # Create a zip file
        source_dir = tmp_path / "source"
        source_dir.mkdir()
        zip_file = source_dir / "mymodule.zip"

        with zipfile.ZipFile(zip_file, "w") as zf:
            zf.writestr("mymodule/file.txt", "content")

        dest_dir = tmp_path / "dest"
        dest_dir.mkdir()

        result = self.handler.fetch(str(zip_file), dest_dir)

        assert result.exists()
        assert (result / "file.txt").exists()

    def test_fetch_zip_with_skill(self, tmp_path):
        """Fetch zip that contains a skill (SKILL.md)."""
        source_dir = tmp_path / "source"
        source_dir.mkdir()
        zip_file = source_dir / "archive.zip"

        with zipfile.ZipFile(zip_file, "w") as zf:
            zf.writestr(
                "nested/mymodule/myskill/SKILL.md",
                "---\ndescription: test\n---\n# Skill",
            )

        dest_dir = tmp_path / "dest"
        dest_dir.mkdir()

        result = self.handler.fetch(str(zip_file), dest_dir)

        assert result.exists()
        assert (result / "myskill" / "SKILL.md").exists()


class TestTarSourceHandler:
    """Tests for TarSourceHandler."""

    def setup_method(self):
        """Set up handler for tests."""
        self.handler = TarSourceHandler()

    def test_can_handle_tar(self, tmp_path):
        """Handle .tar files."""
        tar_file = tmp_path / "test.tar"
        with tarfile.open(tar_file, "w"):
            pass  # Empty tar
        assert self.handler.can_handle(str(tar_file)) is True

    def test_can_handle_tar_gz(self, tmp_path):
        """Handle .tar.gz files."""
        tar_file = tmp_path / "test.tar.gz"
        with tarfile.open(tar_file, "w:gz"):
            pass
        assert self.handler.can_handle(str(tar_file)) is True

    def test_can_handle_tgz(self, tmp_path):
        """Handle .tgz files."""
        tar_file = tmp_path / "test.tgz"
        with tarfile.open(tar_file, "w:gz"):
            pass
        assert self.handler.can_handle(str(tar_file)) is True

    def test_can_handle_tar_bz2(self, tmp_path):
        """Handle .tar.bz2 files."""
        tar_file = tmp_path / "test.tar.bz2"
        with tarfile.open(tar_file, "w:bz2"):
            pass
        assert self.handler.can_handle(str(tar_file)) is True

    def test_cannot_handle_nonexistent_tar(self, tmp_path):
        """Don't handle nonexistent tar files."""
        tar_file = tmp_path / "nonexistent.tar.gz"
        assert self.handler.can_handle(str(tar_file)) is False

    def test_fetch_simple_tar(self, tmp_path):
        """Fetch from a simple tar file."""
        source_dir = tmp_path / "source"
        source_dir.mkdir()

        # Create content to tar
        content_dir = source_dir / "mymodule"
        content_dir.mkdir()
        (content_dir / "file.txt").write_text("content")

        tar_file = source_dir / "mymodule.tar.gz"
        with tarfile.open(tar_file, "w:gz") as tf:
            tf.add(content_dir, arcname="mymodule")

        dest_dir = tmp_path / "dest"
        dest_dir.mkdir()

        result = self.handler.fetch(str(tar_file), dest_dir)

        assert result.exists()
        assert (result / "file.txt").exists()


class TestZipUrlSourceHandler:
    """Tests for ZipUrlSourceHandler."""

    def setup_method(self):
        """Set up handler for tests."""
        self.handler = ZipUrlSourceHandler()

    def test_can_handle_http_zip(self):
        """Handle HTTP zip URLs."""
        assert self.handler.can_handle("http://example.com/file.zip") is True
        assert self.handler.can_handle("https://example.com/path/file.zip") is True

    def test_cannot_handle_local_zip(self, tmp_path):
        """Don't handle local zip files."""
        zip_file = tmp_path / "test.zip"
        assert self.handler.can_handle(str(zip_file)) is False

    def test_cannot_handle_non_zip_url(self):
        """Don't handle non-zip URLs."""
        assert self.handler.can_handle("https://example.com/file.tar.gz") is False
        assert self.handler.can_handle("https://github.com/user/repo") is False


class TestTarUrlSourceHandler:
    """Tests for TarUrlSourceHandler."""

    def setup_method(self):
        """Set up handler for tests."""
        self.handler = TarUrlSourceHandler()

    def test_can_handle_http_tar(self):
        """Handle HTTP tar URLs."""
        assert self.handler.can_handle("http://example.com/file.tar") is True
        assert self.handler.can_handle("https://example.com/file.tar.gz") is True
        assert self.handler.can_handle("https://example.com/file.tgz") is True
        assert self.handler.can_handle("https://example.com/file.tar.bz2") is True
        assert self.handler.can_handle("https://example.com/file.tar.xz") is True

    def test_cannot_handle_local_tar(self, tmp_path):
        """Don't handle local tar files."""
        tar_file = tmp_path / "test.tar.gz"
        assert self.handler.can_handle(str(tar_file)) is False

    def test_cannot_handle_zip_url(self):
        """Don't handle zip URLs."""
        assert self.handler.can_handle("https://example.com/file.zip") is False


class TestFolderSourceHandler:
    """Tests for FolderSourceHandler."""

    def setup_method(self):
        """Set up handler for tests."""
        self.handler = FolderSourceHandler()

    def test_can_handle_existing_folder(self, tmp_path):
        """Handle existing folders."""
        folder = tmp_path / "mymodule"
        folder.mkdir()
        assert self.handler.can_handle(str(folder)) is True

    def test_cannot_handle_nonexistent_folder(self, tmp_path):
        """Don't handle nonexistent folders."""
        folder = tmp_path / "nonexistent"
        assert self.handler.can_handle(str(folder)) is False

    def test_cannot_handle_file(self, tmp_path):
        """Don't handle files."""
        file = tmp_path / "test.txt"
        file.write_text("content")
        assert self.handler.can_handle(str(file)) is False

    def test_fetch_folder(self, tmp_path):
        """Fetch from a folder."""
        source_dir = tmp_path / "mymodule"
        source_dir.mkdir()
        (source_dir / "file.txt").write_text("content")
        (source_dir / "subdir").mkdir()
        (source_dir / "subdir" / "nested.txt").write_text("nested")

        dest_dir = tmp_path / "dest"
        dest_dir.mkdir()

        result = self.handler.fetch(str(source_dir), dest_dir)

        assert result.name == "mymodule"
        assert (result / "file.txt").exists()
        assert (result / "subdir" / "nested.txt").exists()

    def test_fetch_overwrites_existing(self, tmp_path):
        """Fetch overwrites existing destination."""
        source_dir = tmp_path / "mymodule"
        source_dir.mkdir()
        (source_dir / "new.txt").write_text("new content")

        dest_dir = tmp_path / "dest"
        dest_dir.mkdir()

        # Create existing destination
        existing = dest_dir / "mymodule"
        existing.mkdir()
        (existing / "old.txt").write_text("old content")

        result = self.handler.fetch(str(source_dir), dest_dir)

        assert (result / "new.txt").exists()
        assert not (result / "old.txt").exists()

    def test_fetch_excludes_dot_git_directory(self, tmp_path):
        """Skip .git/ even when source is a working repo."""
        import subprocess

        source_dir = tmp_path / "mymodule"
        source_dir.mkdir()
        (source_dir / "file.txt").write_text("content")
        subprocess.run(
            ["git", "init", "-q", str(source_dir)], check=True, capture_output=True
        )

        dest_dir = tmp_path / "dest"
        dest_dir.mkdir()

        result = self.handler.fetch(str(source_dir), dest_dir)

        assert (result / "file.txt").exists()
        assert not (result / ".git").exists()

    def test_fetch_excludes_common_caches(self, tmp_path):
        """Skip virtualenvs and cache directories on non-git sources."""
        source_dir = tmp_path / "mymodule"
        source_dir.mkdir()
        (source_dir / "file.txt").write_text("content")
        for cache in (".venv", "__pycache__", ".pytest_cache", "node_modules"):
            (source_dir / cache).mkdir()
            (source_dir / cache / "junk").write_text("ignored")

        dest_dir = tmp_path / "dest"
        dest_dir.mkdir()

        result = self.handler.fetch(str(source_dir), dest_dir)

        assert (result / "file.txt").exists()
        for cache in (".venv", "__pycache__", ".pytest_cache", "node_modules"):
            assert not (result / cache).exists()

    def test_fetch_excludes_nested_lola_directory(self, tmp_path):
        """Skip .lola/ to prevent registry-into-registry recursion."""
        source_dir = tmp_path / "mymodule"
        source_dir.mkdir()
        (source_dir / "file.txt").write_text("content")
        nested = source_dir / ".lola" / "modules" / "mymodule"
        nested.mkdir(parents=True)
        (nested / "stale.txt").write_text("from a previous install")

        dest_dir = tmp_path / "dest"
        dest_dir.mkdir()

        result = self.handler.fetch(str(source_dir), dest_dir)

        assert (result / "file.txt").exists()
        assert not (result / ".lola").exists()

    def test_fetch_honors_gitignore_when_source_is_git_repo(self, tmp_path):
        """Files matching .gitignore are not copied."""
        import subprocess

        source_dir = tmp_path / "mymodule"
        source_dir.mkdir()
        (source_dir / "file.txt").write_text("kept")
        (source_dir / ".gitignore").write_text("secrets/\nignored.log\n")
        (source_dir / "ignored.log").write_text("noise")
        secrets = source_dir / "secrets"
        secrets.mkdir()
        (secrets / "key").write_text("super secret")
        subprocess.run(
            ["git", "init", "-q", str(source_dir)], check=True, capture_output=True
        )

        dest_dir = tmp_path / "dest"
        dest_dir.mkdir()

        result = self.handler.fetch(str(source_dir), dest_dir)

        assert (result / "file.txt").exists()
        assert not (result / "ignored.log").exists()
        assert not (result / "secrets").exists()

    def test_git_kept_paths_uses_nul_terminated_output(self, tmp_path):
        """Git output paths are parsed without C-style quoting."""
        source_dir = tmp_path / "mymodule"
        (source_dir / ".git").mkdir(parents=True)
        mock_result = MagicMock(
            stdout="skills/café/SKILL.md\0commands/weird\nname.md\0\0"
        )

        with patch("lola.parsers.subprocess.run", return_value=mock_result) as run:
            kept = self.handler._git_kept_paths(source_dir)

        args = run.call_args.args[0]
        assert "-z" in args
        assert kept == {
            Path("skills/café/SKILL.md"),
            Path("commands/weird\nname.md"),
        }

    def test_fetch_locates_module_subtree(self, tmp_path):
        """When SKILL.md is under a module/ subtree, copy only that subtree."""
        source_dir = tmp_path / "mymodule"
        source_dir.mkdir()
        # Cruft at the repo root — must not appear in the module copy.
        (source_dir / "README.md").write_text("repo readme")
        (source_dir / "tests").mkdir()
        (source_dir / "tests" / "test_foo.py").write_text("noise")
        # The actual module content.
        skill_dir = source_dir / "module" / "skills" / "example"
        skill_dir.mkdir(parents=True)
        (skill_dir / "SKILL.md").write_text("---\nname: example\n---\n# Example")

        dest_dir = tmp_path / "dest"
        dest_dir.mkdir()

        result = self.handler.fetch(str(source_dir), dest_dir)

        assert result.name == "module"
        assert (result / "skills" / "example" / "SKILL.md").exists()
        assert not (result / "tests").exists()
        assert not (result / "README.md").exists()

    def test_predict_folder_name_matches_discovered_subtree(self, tmp_path):
        """Folder name prediction matches the actual fetched module name."""
        source_dir = tmp_path / "repo-name"
        source_dir.mkdir()
        skill_dir = source_dir / "module" / "skills" / "example"
        skill_dir.mkdir(parents=True)
        (skill_dir / "SKILL.md").write_text("---\nname: example\n---\n# Example")

        dest_dir = tmp_path / "dest"
        dest_dir.mkdir()

        predicted_name = predict_module_name(str(source_dir))
        result = self.handler.fetch(str(source_dir), dest_dir)

        assert result.name == "module"
        assert predicted_name == result.name

    def test_fetch_ignores_lola_paths_when_finding_git_module_root(self, tmp_path):
        """Do not let project-local .lola copies win module root discovery."""
        import subprocess

        source_dir = tmp_path / "project"
        source_dir.mkdir()
        skill_dir = source_dir / "skills" / "current"
        skill_dir.mkdir(parents=True)
        (skill_dir / "SKILL.md").write_text("---\nname: current\n---\n# Current")

        stale_skill = (
            source_dir / ".lola" / "modules" / "stale-module" / "skills" / "stale"
        )
        stale_skill.mkdir(parents=True)
        (stale_skill / "SKILL.md").write_text("---\nname: stale\n---\n# Stale")

        subprocess.run(
            ["git", "init", "-q", str(source_dir)], check=True, capture_output=True
        )

        dest_dir = tmp_path / "dest"
        dest_dir.mkdir()

        result = self.handler.fetch(str(source_dir), dest_dir)

        assert result.name == "project"
        assert (result / "skills" / "current" / "SKILL.md").exists()
        assert not (result / "skills" / "stale" / "SKILL.md").exists()
        assert not (result / ".lola").exists()

    def test_fetch_resolves_symlinks_to_content(self, tmp_path):
        """Symlinks pointing outside the module subtree resolve to their contents."""
        source_dir = tmp_path / "mymodule"
        source_dir.mkdir()
        shared = source_dir / "shared"
        shared.mkdir()
        (shared / "data.md").write_text("shared content")
        skill_dir = source_dir / "module" / "skills" / "example"
        skill_dir.mkdir(parents=True)
        (skill_dir / "SKILL.md").write_text("---\nname: example\n---\n# Example")
        (skill_dir / "data.md").symlink_to("../../../shared/data.md")

        dest_dir = tmp_path / "dest"
        dest_dir.mkdir()

        result = self.handler.fetch(str(source_dir), dest_dir)

        copied = result / "skills" / "example" / "data.md"
        assert copied.is_file()
        assert not copied.is_symlink()
        assert copied.read_text() == "shared content"

    def test_fetch_raises_when_dest_inside_source(self, tmp_path):
        """Refuse fetches whose destination would be inside the source tree."""
        source_dir = tmp_path / "mymodule"
        source_dir.mkdir()
        (source_dir / "file.txt").write_text("content")
        dest_dir = source_dir / ".lola" / "modules"
        dest_dir.mkdir(parents=True)

        with pytest.raises(SourceError, match="inside source"):
            self.handler.fetch(str(source_dir), dest_dir)

    def test_fetch_with_module_content_dirname_skips_subtree_search(self, tmp_path):
        """Marketplace ``path:`` flow: trust the caller, copy the whole source.

        When ``module_content_dirname`` is set, the handler must not walk for
        SKILL.md / commands/ — it copies the source as-is so the downstream
        Module loader can navigate into the named subdirectory. ALWAYS_IGNORE
        cruft is still filtered.
        """
        source_dir = tmp_path / "mymodule"
        source_dir.mkdir()
        # Top-level files and a sibling directory the subtree-search would
        # have stripped if it were active.
        (source_dir / "README.md").write_text("repo readme")
        (source_dir / "extras").mkdir()
        (source_dir / "extras" / "notes.md").write_text("kept")
        # A nested SKILL.md that subtree-search would otherwise lock onto.
        nested = source_dir / "packaged" / "skills" / "example"
        nested.mkdir(parents=True)
        (nested / "SKILL.md").write_text("---\nname: example\n---\n# Example")
        # Cruft must still be filtered even on the bypass path.
        (source_dir / ".venv").mkdir()
        (source_dir / ".venv" / "junk").write_text("ignored")

        dest_dir = tmp_path / "dest"
        dest_dir.mkdir()

        result = self.handler.fetch(
            str(source_dir), dest_dir, module_content_dirname="packaged"
        )

        assert result.name == "mymodule"
        assert (result / "README.md").exists()
        assert (result / "extras" / "notes.md").exists()
        assert (result / "packaged" / "skills" / "example" / "SKILL.md").exists()
        assert not (result / ".venv").exists()


class TestDetectSourceType:
    """Tests for detect_source_type()."""

    def test_detect_folder(self, tmp_path):
        """Detect folder source type."""
        folder = tmp_path / "mymodule"
        folder.mkdir()
        assert detect_source_type(str(folder)) == "folder"

    def test_detect_zip(self, tmp_path):
        """Detect zip source type."""
        zip_file = tmp_path / "test.zip"
        with zipfile.ZipFile(zip_file, "w") as zf:
            zf.writestr("test.txt", "content")
        assert detect_source_type(str(zip_file)) == "zip"

    def test_detect_tar(self, tmp_path):
        """Detect tar source type."""
        tar_file = tmp_path / "test.tar.gz"
        with tarfile.open(tar_file, "w:gz"):
            pass
        assert detect_source_type(str(tar_file)) == "tar"

    def test_detect_git(self):
        """Detect git source type."""
        assert detect_source_type("https://github.com/user/repo") == "git"
        assert detect_source_type("https://example.com/repo.git") == "git"

    def test_detect_zipurl(self):
        """Detect zip URL source type."""
        assert detect_source_type("https://example.com/file.zip") == "zipurl"

    def test_detect_tarurl(self):
        """Detect tar URL source type."""
        assert detect_source_type("https://example.com/file.tar.gz") == "tarurl"

    def test_detect_unknown(self, tmp_path):
        """Detect unknown source type."""
        file = tmp_path / "random.txt"
        file.write_text("content")
        assert detect_source_type(str(file)) == "unknown"


class TestFetchModule:
    """Tests for fetch_module()."""

    def test_fetch_from_folder(self, tmp_path):
        """Fetch module from folder."""
        source_dir = tmp_path / "mymodule"
        source_dir.mkdir()
        (source_dir / "file.txt").write_text("content")

        dest_dir = tmp_path / "dest"
        dest_dir.mkdir()

        result = fetch_module(str(source_dir), dest_dir)

        assert result.exists()
        assert (result / "file.txt").read_text() == "content"

    def test_fetch_from_zip(self, tmp_path):
        """Fetch module from zip file."""
        source_dir = tmp_path / "source"
        source_dir.mkdir()
        zip_file = source_dir / "mymodule.zip"

        with zipfile.ZipFile(zip_file, "w") as zf:
            zf.writestr("mymodule/file.txt", "content")

        dest_dir = tmp_path / "dest"
        dest_dir.mkdir()

        result = fetch_module(str(zip_file), dest_dir)

        assert result.exists()

    def test_fetch_unsupported_source(self, tmp_path):
        """Raise error for unsupported source."""
        file = tmp_path / "random.txt"
        file.write_text("content")

        dest_dir = tmp_path / "dest"
        dest_dir.mkdir()

        with pytest.raises(UnsupportedSourceError, match="Cannot handle source"):
            fetch_module(str(file), dest_dir)


class TestSourceInfo:
    """Tests for save_source_info() and load_source_info()."""

    def test_save_and_load(self, tmp_path):
        """Save and load source info."""
        module_path = tmp_path / "mymodule"
        module_path.mkdir()

        save_source_info(module_path, "https://example.com/repo.git", "git")

        info = load_source_info(module_path)
        assert info is not None
        assert info["source"] == "https://example.com/repo.git"
        assert info["type"] == "git"

    def test_save_local_path_resolves(self, tmp_path):
        """Local paths are resolved to absolute paths."""
        module_path = tmp_path / "mymodule"
        module_path.mkdir()

        source_dir = tmp_path / "source"
        source_dir.mkdir()

        save_source_info(module_path, str(source_dir), "folder")

        info = load_source_info(module_path)
        assert info is not None
        assert info["source"] == str(source_dir.resolve())

    def test_load_nonexistent(self, tmp_path):
        """Load returns None for nonexistent module."""
        module_path = tmp_path / "nonexistent"
        info = load_source_info(module_path)
        assert info is None

    def test_creates_lola_dir(self, tmp_path):
        """Creates .lola directory if needed."""
        module_path = tmp_path / "mymodule"
        module_path.mkdir()

        save_source_info(module_path, "https://example.com", "git")

        assert (module_path / ".lola").exists()
        assert (module_path / SOURCE_FILE).exists()


class TestUpdateModule:
    """Tests for update_module()."""

    def test_update_from_folder(self, tmp_path):
        """Update module from folder source."""
        # Create source folder
        source_dir = tmp_path / "source" / "mymodule"
        source_dir.mkdir(parents=True)
        (source_dir / "original.txt").write_text("v1")

        # Create destination and initial copy
        dest_dir = tmp_path / "dest"
        dest_dir.mkdir()
        module_path = dest_dir / "mymodule"
        module_path.mkdir()
        (module_path / "original.txt").write_text("v1")
        save_source_info(module_path, str(source_dir), "folder")

        # Update source
        (source_dir / "original.txt").write_text("v2")
        (source_dir / "new.txt").write_text("new content")

        # Update module
        message = update_module(module_path)

        assert "Updated" in message
        assert (module_path / "original.txt").read_text() == "v2"
        assert (module_path / "new.txt").exists()

    def test_update_no_source_info(self, tmp_path):
        """Update fails when no source info."""
        module_path = tmp_path / "mymodule"
        module_path.mkdir()

        with pytest.raises(SourceError, match="No source information"):
            update_module(module_path)

    def test_update_source_missing(self, tmp_path):
        """Update fails when source folder is missing."""
        module_path = tmp_path / "mymodule"
        module_path.mkdir()

        # Save info for nonexistent source
        nonexistent = tmp_path / "nonexistent"
        save_source_info(module_path, str(nonexistent), "folder")

        with pytest.raises(SourceError, match="no longer exists"):
            update_module(module_path)

    def test_update_invalid_source_info(self, tmp_path):
        """Update fails with invalid source info."""
        module_path = tmp_path / "mymodule"
        module_path.mkdir()

        # Write invalid source info
        source_file = module_path / SOURCE_FILE
        source_file.parent.mkdir(parents=True, exist_ok=True)
        with open(source_file, "w") as f:
            yaml.dump({"source": None, "type": None}, f)

        with pytest.raises(SourceError, match="Invalid source"):
            update_module(module_path)

    def test_update_unknown_source_type(self, tmp_path):
        """Update fails with unknown source type."""
        module_path = tmp_path / "mymodule"
        module_path.mkdir()

        source_file = module_path / SOURCE_FILE
        source_file.parent.mkdir(parents=True, exist_ok=True)
        with open(source_file, "w") as f:
            yaml.dump({"source": "something", "type": "unknowntype"}, f)

        with pytest.raises(SourceError, match="Unknown source type"):
            update_module(module_path)

    def test_update_zip_source_missing(self, tmp_path):
        """Update fails when zip source file is missing."""
        module_path = tmp_path / "mymodule"
        module_path.mkdir()

        nonexistent_zip = tmp_path / "nonexistent.zip"
        save_source_info(module_path, str(nonexistent_zip), "zip")

        with pytest.raises(SourceError, match="no longer exists"):
            update_module(module_path)

    def test_update_tar_source_missing(self, tmp_path):
        """Update fails when tar source file is missing."""
        module_path = tmp_path / "mymodule"
        module_path.mkdir()

        nonexistent_tar = tmp_path / "nonexistent.tar.gz"
        save_source_info(module_path, str(nonexistent_tar), "tar")

        with pytest.raises(SourceError, match="no longer exists"):
            update_module(module_path)

    def test_update_from_zip(self, tmp_path):
        """Update module from zip source."""
        # Create initial zip
        source_dir = tmp_path / "source"
        source_dir.mkdir()
        zip_file = source_dir / "mymodule.zip"

        with zipfile.ZipFile(zip_file, "w") as zf:
            zf.writestr("mymodule/file.txt", "v1")

        # Create destination and initial copy
        dest_dir = tmp_path / "dest"
        dest_dir.mkdir()
        module_path = dest_dir / "mymodule"
        module_path.mkdir()
        (module_path / "file.txt").write_text("v1")
        save_source_info(module_path, str(zip_file), "zip")

        # Update zip
        with zipfile.ZipFile(zip_file, "w") as zf:
            zf.writestr("mymodule/file.txt", "v2")
            zf.writestr("mymodule/new.txt", "new content")

        # Update module
        message = update_module(module_path)

        assert "Updated" in message

    def test_update_from_tar(self, tmp_path):
        """Update module from tar source."""
        # Create initial tar
        source_dir = tmp_path / "source"
        source_dir.mkdir()

        content_dir = source_dir / "mymodule"
        content_dir.mkdir()
        (content_dir / "file.txt").write_text("v1")

        tar_file = source_dir / "mymodule.tar.gz"
        with tarfile.open(tar_file, "w:gz") as tf:
            tf.add(content_dir, arcname="mymodule")

        # Create destination and initial copy
        dest_dir = tmp_path / "dest"
        dest_dir.mkdir()
        module_path = dest_dir / "mymodule"
        module_path.mkdir()
        (module_path / "file.txt").write_text("v1")
        save_source_info(module_path, str(tar_file), "tar")

        # Update tar
        (content_dir / "file.txt").write_text("v2")
        with tarfile.open(tar_file, "w:gz") as tf:
            tf.add(content_dir, arcname="mymodule")

        # Update module
        message = update_module(module_path)

        assert "Updated" in message

    def test_update_renames_if_needed(self, tmp_path):
        """Update handles source name changes."""
        # Create source folder with different name
        source_dir = tmp_path / "source" / "newname"
        source_dir.mkdir(parents=True)
        (source_dir / "file.txt").write_text("content")

        # Create destination
        dest_dir = tmp_path / "dest"
        dest_dir.mkdir()
        module_path = dest_dir / "mymodule"
        module_path.mkdir()
        save_source_info(module_path, str(source_dir), "folder")

        # Update module
        message = update_module(module_path)

        assert "Updated" in message
        # Module should still be at original name
        assert (dest_dir / "mymodule").exists()

    def test_update_folder_preserves_content_dirname(
        self,
        tmp_path: Path,
    ) -> None:
        """Update keeps repo root when content_dirname is set."""
        from lola.models import Module
        from lola.parsers import fetch_module_as_name, load_source_info

        repo = tmp_path / "monorepo"
        alpha = repo / "plugins" / "alpha" / "skills" / "a"
        alpha.mkdir(parents=True)
        (alpha / "SKILL.md").write_text("---\ndescription: alpha\n---\n# A\n")
        beta = repo / "plugins" / "beta" / "skills" / "b"
        beta.mkdir(parents=True)
        (beta / "SKILL.md").write_text("---\ndescription: beta v1\n---\n# B1\n")

        dest_dir = tmp_path / "modules"
        dest_dir.mkdir()
        module_path = fetch_module_as_name(
            str(repo),
            dest_dir,
            "beta",
            module_content_dirname="plugins/beta",
        )
        save_source_info(
            module_path,
            str(repo),
            "folder",
            content_dirname="plugins/beta",
        )

        # Modify target skill and add a new skill under plugins/beta
        (beta / "SKILL.md").write_text("---\ndescription: beta v2\n---\n# B2\n")
        extra = repo / "plugins" / "beta" / "skills" / "c"
        extra.mkdir(parents=True)
        (extra / "SKILL.md").write_text("---\ndescription: beta c\n---\n# C\n")

        update_module(module_path)

        info = load_source_info(module_path)
        assert info is not None
        assert info.get("content_dirname") == "plugins/beta"
        loaded = Module.from_path(module_path, "plugins/beta")
        assert loaded is not None
        assert loaded.skills == ["b", "c"]
        updated_skill = module_path / "plugins" / "beta" / "skills" / "b"
        assert "beta v2" in (updated_skill / "SKILL.md").read_text()

    def test_update_folder_preserves_root_content_dirname(
        self,
        tmp_path: Path,
    ) -> None:
        """Update keeps source root when content_dirname is '/'."""
        from lola.models import Module
        from lola.parsers import fetch_module_as_name, load_source_info

        repo = tmp_path / "rootmod"
        repo.mkdir()
        (repo / "SKILL.md").write_text("---\ndescription: root v1\n---\n# R1\n")
        nested = repo / "nested" / "skills" / "sub"
        nested.mkdir(parents=True)
        (nested / "SKILL.md").write_text("---\ndescription: sub\n---\n# S\n")

        dest_dir = tmp_path / "modules"
        dest_dir.mkdir()
        module_path = fetch_module_as_name(
            str(repo),
            dest_dir,
            "rootmod",
            module_content_dirname="/",
        )
        save_source_info(
            module_path,
            str(repo),
            "folder",
            content_dirname="/",
        )

        (repo / "SKILL.md").write_text("---\ndescription: root v2\n---\n# R2\n")

        update_module(module_path)

        info = load_source_info(module_path)
        assert info is not None
        assert info.get("content_dirname") == "/"
        assert (module_path / "SKILL.md").exists()
        assert "root v2" in (module_path / "SKILL.md").read_text()
        loaded = Module.from_path(module_path, "/")
        assert loaded is not None
        assert loaded.is_single_skill is True

    def test_update_passes_content_dirname_to_handler(
        self,
        tmp_path: Path,
    ) -> None:
        """update_module forwards content_dirname and ref to fetch."""
        module_path = tmp_path / "modules" / "custom-mod"
        module_path.mkdir(parents=True)
        save_source_info(
            module_path,
            "https://example.com/repo.git",
            "git",
            content_dirname="plugins/custom",
            ref="v1.0.0",
        )

        fetched = tmp_path / "fetched" / "custom-mod"
        fetched.mkdir(parents=True)

        mock_handler = MagicMock()
        mock_handler.__class__.__name__ = "GitSourceHandler"
        mock_handler.fetch.return_value = fetched

        with patch("lola.parsers.SOURCE_HANDLERS", [mock_handler]):
            update_module(module_path)

        mock_handler.fetch.assert_called_once()
        kwargs = mock_handler.fetch.call_args.kwargs
        assert kwargs.get("module_content_dirname") == "plugins/custom"
        assert kwargs.get("ref") == "v1.0.0"


class TestDownloadFile:
    """Tests for download_file()."""

    def test_download_success(self, tmp_path):
        """Download file successfully."""
        dest_path = tmp_path / "downloaded.txt"

        with patch("lola.parsers.urlopen") as mock_urlopen:
            mock_response = MagicMock()
            mock_response.__enter__ = MagicMock(return_value=mock_response)
            mock_response.__exit__ = MagicMock(return_value=False)
            mock_response.read.side_effect = [b"test content", b""]
            mock_urlopen.return_value = mock_response

            download_file("https://example.com/file.txt", dest_path)

        mock_urlopen.assert_called_once()

    def test_download_url_error(self, tmp_path):
        """Raise error on URL failure."""
        from urllib.error import URLError

        dest_path = tmp_path / "downloaded.txt"

        with patch("lola.parsers.urlopen") as mock_urlopen:
            mock_urlopen.side_effect = URLError("Connection failed")

            with pytest.raises(RuntimeError, match="Failed to download"):
                download_file("https://example.com/file.txt", dest_path)

    def test_download_generic_error(self, tmp_path):
        """Raise error on generic failure."""
        dest_path = tmp_path / "downloaded.txt"

        with patch("lola.parsers.urlopen") as mock_urlopen:
            mock_urlopen.side_effect = Exception("Generic error")

            with pytest.raises(RuntimeError, match="Download error"):
                download_file("https://example.com/file.txt", dest_path)

    def test_download_rejects_invalid_scheme(self, tmp_path):
        """Reject URLs with non-http/https schemes."""
        dest_path = tmp_path / "downloaded.txt"

        # Test various invalid schemes
        invalid_urls = [
            "file:///etc/passwd",
            "ftp://example.com/file.txt",
            "data:text/plain,hello",
            "javascript:alert(1)",
            "",  # Empty scheme
        ]

        for url in invalid_urls:
            with pytest.raises(ValueError, match="must use http or https"):
                download_file(url, dest_path)

    def test_download_accepts_valid_schemes(self, tmp_path):
        """Accept http and https URLs."""
        dest_path = tmp_path / "downloaded.txt"

        with patch("lola.parsers.urlopen") as mock_urlopen:
            # Create separate mocks for each call
            def create_mock_response():
                mock_response = MagicMock()
                mock_response.__enter__ = MagicMock(return_value=mock_response)
                mock_response.__exit__ = MagicMock(return_value=False)
                mock_response.read.side_effect = [b"test", b""]
                return mock_response

            mock_urlopen.side_effect = [create_mock_response(), create_mock_response()]

            # Both http and https should work
            download_file("http://example.com/file.txt", dest_path)
            download_file("https://example.com/file.txt", dest_path)

            assert mock_urlopen.call_count == 2


class TestGitSourceHandlerFetch:
    """Tests for GitSourceHandler.fetch()."""

    def setup_method(self):
        """Set up handler for tests."""
        self.handler = GitSourceHandler()

    def test_fetch_success(self, tmp_path):
        """Clone git repository successfully."""
        dest_dir = tmp_path / "dest"
        dest_dir.mkdir()

        with patch("subprocess.run") as mock_run:
            mock_run.return_value = MagicMock(returncode=0, stderr="")

            # Mock the directory creation that git clone would do
            repo_dir = dest_dir / "repo"
            repo_dir.mkdir()
            (repo_dir / ".git").mkdir()

            self.handler.fetch("https://github.com/user/repo.git", dest_dir)

        assert mock_run.called
        assert "git" in mock_run.call_args[0][0]
        assert "clone" in mock_run.call_args[0][0]

    def test_fetch_strips_git_extension(self, tmp_path):
        """Strip .git extension from repo name."""
        dest_dir = tmp_path / "dest"
        dest_dir.mkdir()

        with patch("subprocess.run") as mock_run:
            mock_run.return_value = MagicMock(returncode=0, stderr="")

            # Mock directory creation
            repo_dir = dest_dir / "myrepo"
            repo_dir.mkdir()

            self.handler.fetch("https://github.com/user/myrepo.git", dest_dir)

        # Check the destination path passed to git clone
        call_args = mock_run.call_args[0][0]
        assert "myrepo" in call_args[-1]  # Last arg is destination
        assert ".git" not in call_args[-1]

    def test_fetch_clone_failure(self, tmp_path):
        """Raise error on clone failure."""
        dest_dir = tmp_path / "dest"
        dest_dir.mkdir()

        with patch("subprocess.run") as mock_run:
            mock_run.return_value = MagicMock(
                returncode=1, stderr="fatal: repository not found"
            )

            with pytest.raises(RuntimeError, match="Git clone failed"):
                self.handler.fetch("https://github.com/user/nonexistent.git", dest_dir)

    def test_fetch_removes_existing(self, tmp_path):
        """Remove existing directory before clone."""
        dest_dir = tmp_path / "dest"
        dest_dir.mkdir()

        # Create existing directory
        existing = dest_dir / "repo"
        existing.mkdir()
        (existing / "old_file.txt").write_text("old")

        def mock_clone(*args, **kwargs):
            # Simulate git clone creating the directory
            repo_dir = dest_dir / "repo"
            repo_dir.mkdir(exist_ok=True)
            (repo_dir / ".git").mkdir(exist_ok=True)
            return MagicMock(returncode=0, stderr="")

        with patch("subprocess.run", side_effect=mock_clone):
            self.handler.fetch("https://github.com/user/repo.git", dest_dir)

        # Old file should be gone (directory was removed before clone)
        assert not (dest_dir / "repo" / "old_file.txt").exists()

    def test_fetch_prevents_flag_injection(self, tmp_path):
        """Verify git clone uses -- separator to prevent flag injection."""
        dest_dir = tmp_path / "dest"
        dest_dir.mkdir()

        with patch("subprocess.run") as mock_run:
            mock_run.return_value = MagicMock(returncode=0, stderr="")

            # Mock directory creation
            repo_dir = dest_dir / "repo"
            repo_dir.mkdir()
            (repo_dir / ".git").mkdir()

            # Try to inject a git flag as the source URL
            malicious_source = "--upload-pack=/tmp/evil"
            self.handler.fetch(malicious_source, dest_dir)

            # Verify the command structure includes the -- separator
            call_args = mock_run.call_args[0][0]
            assert call_args == [
                "git",
                "clone",
                "--depth",
                "1",
                "--",
                malicious_source,
                str(dest_dir / "evil"),  # Name derived from source
            ], "Git clone must use -- separator to prevent flag injection"

    def test_fetch_rejects_ref_starting_with_dash(self, tmp_path):
        """Raise ValueError when a branch/tag ref starts with '-' to prevent option injection."""
        dest_dir = tmp_path / "dest"
        dest_dir.mkdir()

        with pytest.raises(ValueError, match="refs cannot start with '-'"):
            self.handler.fetch(
                "https://github.com/user/repo.git",
                dest_dir,
                ref="-upload-pack=evil",
            )

    def test_fetch_rejects_ref_starting_with_double_dash(self, tmp_path):
        """Raise ValueError for refs starting with '--' (long-form option injection)."""
        dest_dir = tmp_path / "dest"
        dest_dir.mkdir()

        with pytest.raises(ValueError, match="refs cannot start with '-'"):
            self.handler.fetch(
                "https://github.com/user/repo.git",
                dest_dir,
                ref="--upload-pack=evil",
            )


class TestZipSlipPrevention:
    """Tests for Zip Slip attack prevention."""

    def test_zip_safe_extract_blocks_traversal(self, tmp_path):
        """Block zip entries with path traversal."""
        handler = ZipSourceHandler()

        # Create a malicious zip with path traversal
        zip_file = tmp_path / "malicious.zip"
        with zipfile.ZipFile(zip_file, "w") as zf:
            # This creates an entry that tries to escape
            zf.writestr("../../../etc/passwd", "malicious content")

        dest_dir = tmp_path / "dest"
        dest_dir.mkdir()

        with pytest.raises(SecurityError, match="Zip Slip"):
            handler.fetch(str(zip_file), dest_dir)


class TestTarSourceHandlerAdvanced:
    """Advanced tests for TarSourceHandler."""

    def setup_method(self):
        """Set up handler for tests."""
        self.handler = TarSourceHandler()

    def test_fetch_tar_with_skill(self, tmp_path):
        """Fetch tar that contains a skill (SKILL.md)."""
        source_dir = tmp_path / "source"
        source_dir.mkdir()

        # Create module structure with skill
        module_dir = source_dir / "nested" / "mymodule"
        module_dir.mkdir(parents=True)
        skill_dir = module_dir / "myskill"
        skill_dir.mkdir()
        (skill_dir / "SKILL.md").write_text("---\ndescription: test\n---\n# Skill")

        # Create tar
        tar_file = source_dir / "archive.tar.gz"
        with tarfile.open(tar_file, "w:gz") as tf:
            tf.add(source_dir / "nested", arcname="nested")

        dest_dir = tmp_path / "dest"
        dest_dir.mkdir()

        result = self.handler.fetch(str(tar_file), dest_dir)

        assert result.exists()
        assert (result / "myskill" / "SKILL.md").exists()

    def test_fetch_strips_tar_extensions(self, tmp_path):
        """Strip various tar extensions from module name."""
        source_dir = tmp_path / "source"
        source_dir.mkdir()

        for ext, mode in [
            (".tar", "w:tar"),
            (".tar.gz", "w:gz"),
            (".tgz", "w:gz"),
            (".tar.bz2", "w:bz2"),
            (".tar.xz", "w:xz"),
        ]:
            content_dir = source_dir / "content"
            content_dir.mkdir(exist_ok=True)
            (content_dir / "file.txt").write_text("content")

            tar_file = source_dir / f"mymodule{ext}"
            # Type checker doesn't recognize dynamic mode strings from the list
            tf = tarfile.open(str(tar_file), mode)  # type: ignore
            with tf:
                tf.add(content_dir, arcname="content")

            dest_dir = tmp_path / f"dest{ext.replace('.', '_')}"
            dest_dir.mkdir()

            result = self.handler.fetch(str(tar_file), dest_dir)
            # Module name should not have extension
            assert ext not in result.name
