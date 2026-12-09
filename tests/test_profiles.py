"""Tests for profile loading, policy, and safe inspection commands."""

from __future__ import annotations

import json
from unittest.mock import patch

import pytest
from click.testing import CliRunner

from pydrime.cli import main
from pydrime.config import Config
from pydrime.exceptions import DrimePolicyError
from pydrime.policy import Action


def _config_at(tmp_path):
    config_dir = tmp_path / "pydrime"
    with (
        patch.object(Config, "CONFIG_DIR", config_dir),
        patch.object(Config, "CONFIG_FILE", config_dir / "config"),
    ):
        return Config()


def test_legacy_config_maps_to_default_profile(tmp_path):
    config_dir = tmp_path / "pydrime"
    config_dir.mkdir()
    (config_dir / "config").write_text(
        "DRIME_API_KEY=legacy-token\nDEFAULT_WORKSPACE_ID=42\nCURRENT_FOLDER_ID=17\n"
    )

    with (
        patch.dict("os.environ", {}, clear=True),
        patch.object(Config, "CONFIG_DIR", config_dir),
        patch.object(Config, "CONFIG_FILE", config_dir / "config"),
    ):
        config = Config()

    assert config.profile_name == "default"
    assert config.token == "legacy-token"
    assert config.execution_policy.workspace_id == 42
    assert config.execution_policy.cwd_folder_id == 17


def test_token_environment_precedence_and_legacy_alias(tmp_path):
    config_dir = tmp_path / "pydrime"
    config_dir.mkdir()
    (config_dir / "config").write_text("DRIME_API_KEY=legacy-token\n")
    with (
        patch.dict(
            "os.environ",
            {"DRIME_API_TOKEN": "preferred-token", "DRIME_API_KEY": "old-env-token"},
            clear=True,
        ),
        patch.object(Config, "CONFIG_DIR", config_dir),
        patch.object(Config, "CONFIG_FILE", config_dir / "config"),
    ):
        config = Config()

    assert config.token == "preferred-token"
    assert config.api_key == "preferred-token"


def test_locked_profile_round_trip_and_workspace_assertion(tmp_path):
    config_dir = tmp_path / "pydrime"
    with (
        patch.dict("os.environ", {}, clear=True),
        patch.object(Config, "CONFIG_DIR", config_dir),
        patch.object(Config, "CONFIG_FILE", config_dir / "config"),
    ):
        config = Config()
        config.create_profile(
            "agent-team",
            credential="env:TEAM_TOKEN",
            workspace_id=42,
            root_folder_id=480,
            allowed_actions={Action.READ, Action.WRITE},
            denied_actions={Action.WRITE},
        )
        with patch.dict("os.environ", {"TEAM_TOKEN": "private-token"}, clear=True):
            config.activate_profile("agent-team")
            assert config.token == "private-token"
            assert config.execution_policy.locked is True
            assert config.execution_policy.workspace_id == 42
            assert config.execution_policy.root_folder_id == 480
            assert config.execution_policy.allowed_actions == {Action.READ}
            assert config.execution_policy.resolve_workspace(42) == 42
            with pytest.raises(DrimePolicyError):
                config.execution_policy.resolve_workspace(7)
            info = config.get_profile_info()
            assert "private-token" not in repr(info)
            assert info["credential_type"] == "pat"

        reloaded = Config()
        reloaded.activate_profile("agent-team")
        assert reloaded.execution_policy.workspace_id == 42
        assert reloaded.execution_policy.root_folder_id == 480
        assert "private-token" not in config.PROFILE_FILE.read_text()


def test_current_folder_is_scoped_to_the_active_profile(tmp_path):
    config_dir = tmp_path / "pydrime"
    with (
        patch.dict(
            "os.environ",
            {"ALPHA_TOKEN": "alpha", "BETA_TOKEN": "beta"},
            clear=True,
        ),
        patch.object(Config, "CONFIG_DIR", config_dir),
        patch.object(Config, "CONFIG_FILE", config_dir / "config"),
    ):
        config = Config()
        for name, token, workspace_id in (
            ("alpha", "ALPHA_TOKEN", 9),
            ("beta", "BETA_TOKEN", 11),
        ):
            config.create_profile(
                name,
                credential=f"env:{token}",
                workspace_id=workspace_id,
                root_folder_id=None,
                allowed_actions=set(),
                denied_actions=set(),
            )

        config.activate_profile("alpha")
        config.save_current_folder(101)
        config.activate_profile("beta")
        assert config.get_current_folder() is None
        config.save_current_folder(202)
        config.activate_profile("alpha")
        assert config.get_current_folder() == 101
        config.activate_profile("beta")
        assert config.get_current_folder() == 202


def test_locked_profile_rejects_explicit_dotenv(tmp_path):
    config_dir = tmp_path / "pydrime"
    env_file = tmp_path / ".env"
    env_file.write_text("TEAM_TOKEN=secret\n")
    with (
        patch.dict("os.environ", {}, clear=True),
        patch.object(Config, "CONFIG_DIR", config_dir),
        patch.object(Config, "CONFIG_FILE", config_dir / "config"),
    ):
        config = Config()
        config.create_profile(
            "agent",
            credential="env:TEAM_TOKEN",
            workspace_id=3,
            root_folder_id=None,
            allowed_actions={Action.READ},
            denied_actions=set(),
        )
        with pytest.raises(DrimePolicyError):
            config.activate_profile("agent", dotenv_path=env_file)


def test_profile_and_capability_commands_are_json_and_secret_free(tmp_path):
    config_dir = tmp_path / "pydrime"
    with (
        patch.dict("os.environ", {"AGENT_TOKEN": "private-token"}, clear=True),
        patch.object(Config, "CONFIG_DIR", config_dir),
        patch.object(Config, "CONFIG_FILE", config_dir / "config"),
    ):
        configured = Config()
        configured.create_profile(
            "agent",
            credential="env:AGENT_TOKEN",
            workspace_id=9,
            root_folder_id=90,
            allowed_actions={Action.READ, Action.WRITE},
            denied_actions=set(),
        )
        with (
            patch("pydrime.cli.config", configured),
            patch("pydrime.cli.security_commands.config", configured),
        ):
            runner = CliRunner()
            result = runner.invoke(
                main, ["--json", "--profile", "agent", "profile", "show"]
            )
            assert result.exit_code == 0
            profile_payload = json.loads(result.output)
            assert profile_payload["data"]["workspace_id"] == 9
            assert "private-token" not in result.output

            result = runner.invoke(
                main, ["--json", "--profile", "agent", "capabilities"]
            )
            assert result.exit_code == 0
            capability_payload = json.loads(result.output)
            assert capability_payload["data"]["oauth_scopes"] is None
            assert capability_payload["data"]["profile"] == "agent"
            assert "private-token" not in result.output

            result = runner.invoke(
                main, ["--json", "--profile", "agent", "auth", "status"]
            )
            assert result.exit_code == 0
            auth_payload = json.loads(result.output)
            assert auth_payload["data"]["configured"] is True
            assert auth_payload["data"]["oauth_scope_status"] == "not_introspectable"
            assert "private-token" not in result.output
