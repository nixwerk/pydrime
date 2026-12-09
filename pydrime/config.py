"""Configuration management for Drime credentials and execution profiles."""

from __future__ import annotations

import json
import os
import re
from copy import deepcopy
from pathlib import Path
from typing import Any

try:
    import tomllib
except ModuleNotFoundError:  # Python 3.10
    import tomli as tomllib

from dotenv import dotenv_values

from .exceptions import DrimeConfigError, DrimePolicyError
from .policy import Action, ExecutionContext, ExecutionPolicy


class Config:
    """Manage legacy configuration, named profiles, and active credentials."""

    CONFIG_DIR = Path.home() / ".config" / "pydrime"
    CONFIG_FILE = CONFIG_DIR / "config"
    LOG_DIR = CONFIG_DIR / "logs"
    DEFAULT_LOG_FILE = LOG_DIR / "pydrime.log"
    PROFILE_FILE_NAME = "profiles.toml"
    PROFILE_SCHEMA_VERSION = 2

    def __init__(self) -> None:
        """Load legacy settings and profile definitions without loading CWD dotenv."""
        self._config_api_key: str | None = None
        self._config_current_folder_id: int | None = None
        self._config_default_workspace_id: int | None = None
        self._profile_data: dict[str, Any] = {}
        self._profiles: dict[str, dict[str, Any]] = {}
        self._profile_load_error: str | None = None
        self.default_profile = "default"
        self.profile_name = "default"
        self.profile: dict[str, Any] = self._legacy_profile()
        self.execution_policy = ExecutionPolicy.from_profile(
            self.profile_name,
            self.profile,
            self._config_default_workspace_id,
            self._config_current_folder_id,
        )
        self.execution_context = ExecutionContext(
            self.execution_policy,
            "none",
            "unconfigured",
        )
        self.token: str | None = None
        self.api_key: str | None = None
        self.api_url = os.getenv("DRIME_API_URL", "https://app.drime.cloud/api/v1")
        self.current_folder_id: int | None = None
        self.default_workspace_id: int | None = None
        self._active_token_override: str | None = None
        self._load_from_config_file()
        self._load_profile_file()
        self.activate_profile(profile_name=self.default_profile)

    @property
    def PROFILE_FILE(self) -> Path:
        """Return the profile store path under the active config directory."""
        return self.CONFIG_DIR / self.PROFILE_FILE_NAME

    def _legacy_profile(self) -> dict[str, Any]:
        return {
            "credential": "config:default",
            "workspace_id": self._config_default_workspace_id,
            "cwd_folder_id": self._config_current_folder_id,
            "locked": False,
        }

    def _load_from_config_file(self) -> None:
        """Load the backward-compatible key/value configuration file."""
        if not self.CONFIG_FILE.exists():
            return
        try:
            with self.CONFIG_FILE.open(encoding="utf-8") as stream:
                for raw_line in stream:
                    line = raw_line.strip()
                    if not line or line.startswith("#") or "=" not in line:
                        continue
                    key, value = line.split("=", 1)
                    key = key.strip()
                    value = value.strip().strip('"').strip("'")
                    if key == "DRIME_API_KEY":
                        self._config_api_key = value
                    elif key == "CURRENT_FOLDER_ID":
                        self._config_current_folder_id = self._parse_optional_int(value)
                    elif key == "DEFAULT_WORKSPACE_ID":
                        self._config_default_workspace_id = self._parse_optional_int(
                            value
                        )
        except OSError:
            return

    @staticmethod
    def _parse_optional_int(value: str) -> int | None:
        if not value:
            return None
        try:
            return int(value)
        except ValueError:
            return None

    def _load_profile_file(self) -> None:
        """Load and validate the versioned profile store."""
        path = self.PROFILE_FILE
        if not path.exists():
            return
        try:
            data = tomllib.loads(path.read_text(encoding="utf-8"))
            if data.get("schema_version") != self.PROFILE_SCHEMA_VERSION:
                raise ValueError(
                    f"Expected profile schema version {self.PROFILE_SCHEMA_VERSION}."
                )
            profiles = data.get("profiles", {})
            if not isinstance(profiles, dict):
                raise ValueError("The profiles setting must be a table.")
            self._profiles = {
                str(name): deepcopy(profile)
                for name, profile in profiles.items()
                if isinstance(profile, dict)
            }
            self.default_profile = str(data.get("default_profile", "default"))
            self._profile_data = data
        except (OSError, ValueError, TypeError) as exc:
            self._profile_load_error = f"Could not load {path}: {exc}"

    def _get_profile(self, name: str) -> dict[str, Any]:
        if self._profile_load_error:
            raise DrimeConfigError(self._profile_load_error)
        if name in self._profiles:
            return deepcopy(self._profiles[name])
        if not self._profiles and name in {"default", "human"}:
            return self._legacy_profile()
        raise DrimeConfigError(f"Profile '{name}' does not exist.")

    def activate_profile(
        self,
        profile_name: str | None = None,
        token_override: str | None = None,
        dotenv_path: str | Path | None = None,
    ) -> None:
        """Select a profile and resolve credentials without exposing their values.

        Args:
            profile_name: Explicit profile selected by the CLI.
            token_override: Explicit CLI or Click environment-variable token.
            dotenv_path: Optional dotenv file loaded only for this invocation.

        Raises:
            DrimeConfigError: If the selected profile is invalid.
            DrimePolicyError: If dotenv loading is requested for a locked profile.
        """
        selected_name = (
            profile_name or os.getenv("PYDRIME_PROFILE") or self.default_profile
        )
        profile = self._get_profile(selected_name)
        if dotenv_path and profile.get("locked", False):
            raise DrimePolicyError(
                "--load-dotenv is not allowed with a locked profile.",
                details={"profile": selected_name},
            )

        dotenv_env: dict[str, str] = {}
        if dotenv_path:
            try:
                dotenv_env = {
                    key: value
                    for key, value in dotenv_values(dotenv_path).items()
                    if key and value is not None
                }
            except OSError as exc:
                raise DrimeConfigError(f"Could not load dotenv file: {exc}") from exc

        self.profile_name = selected_name
        self.profile = profile
        self._active_token_override = token_override
        self.execution_policy = ExecutionPolicy.from_profile(
            selected_name,
            profile,
            self._config_default_workspace_id,
            self._config_current_folder_id,
        )

        credential = str(profile.get("credential", "config:default"))
        token, source = self._resolve_token(token_override, credential, dotenv_env)
        self.token = token
        self.api_key = token
        self.current_folder_id = self.execution_policy.cwd_folder_id
        self.default_workspace_id = self.execution_policy.workspace_id
        self.api_url = (
            os.getenv("DRIME_API_URL")
            or dotenv_env.get("DRIME_API_URL")
            or "https://app.drime.cloud/api/v1"
        )
        self.execution_context = ExecutionContext(
            self.execution_policy,
            "pat" if token else "none",
            source,
        )

    def _resolve_token(
        self,
        token_override: str | None,
        credential: str,
        dotenv_env: dict[str, str],
    ) -> tuple[str | None, str]:
        if token_override:
            return token_override, "explicit"
        for env_name in ("DRIME_API_TOKEN", "DRIME_API_KEY"):
            value = os.getenv(env_name) or dotenv_env.get(env_name)
            if value:
                return value, "environment"
        if credential == "config:default":
            if self._config_api_key:
                return self._config_api_key, "config"
            return None, "unconfigured"
        if credential.startswith("env:"):
            env_name = credential.removeprefix("env:")
            if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", env_name):
                raise DrimeConfigError(
                    "Profile credential has an invalid environment reference."
                )
            value = os.getenv(env_name) or dotenv_env.get(env_name)
            return (value, "environment") if value else (None, "unconfigured")
        raise DrimeConfigError(
            "Profile credential must use config:default or env:VARIABLE_NAME."
        )

    def is_configured(self) -> bool:
        """Return whether an access token is available."""
        return bool(self.token)

    def get_headers(self) -> dict[str, str]:
        """Return authentication headers for API requests."""
        if not self.token:
            raise ValueError("Access token not configured")
        return {
            "Authorization": f"Bearer {self.token}",
            "Content-Type": "application/json",
        }

    def save_api_key(self, api_key: str) -> None:
        """Save a legacy-compatible API key in the user config file.

        Args:
            api_key: Personal access token to save.
        """
        self._write_legacy_value("DRIME_API_KEY", api_key)
        self._config_api_key = api_key
        if self.profile.get("credential", "config:default") == "config:default":
            self.token = self.api_key = api_key
            self.execution_context = ExecutionContext(
                self.execution_policy, "pat", "config"
            )

    def _write_legacy_value(self, key: str, value: str | int | None) -> None:
        self.CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        lines = []
        if self.CONFIG_FILE.exists():
            lines = [
                line
                for line in self.CONFIG_FILE.read_text(encoding="utf-8").splitlines(
                    True
                )
                if not line.strip().startswith(f"{key}=")
            ]
        lines.append(f"{key}={'' if value is None else value}\n")
        self.CONFIG_FILE.write_text("".join(lines), encoding="utf-8")
        self.CONFIG_FILE.chmod(0o600)

    def get_config_path(self) -> Path:
        """Return the legacy-compatible config file path."""
        return self.CONFIG_FILE

    def save_current_folder(self, folder_id: int | None) -> None:
        """Save the active profile's current folder, preserving legacy defaults."""
        self.current_folder_id = folder_id
        self.profile["cwd_folder_id"] = folder_id
        if self.profile_name in self._profiles:
            self._profiles[self.profile_name]["cwd_folder_id"] = folder_id
            self._write_profiles(self._profiles, self.default_profile)
        else:
            self._config_current_folder_id = folder_id
            self._write_legacy_value("CURRENT_FOLDER_ID", folder_id)
        self.execution_policy = ExecutionPolicy.from_profile(
            self.profile_name,
            self.profile,
            self._config_default_workspace_id,
            self._config_current_folder_id,
        )
        self.execution_context = ExecutionContext(
            self.execution_policy,
            self.execution_context.credential_type,
            self.execution_context.credential_source,
        )

    def get_current_folder(self) -> int | None:
        """Return the active profile's current folder, or ``None`` for its root."""
        return self.current_folder_id

    def save_default_workspace(self, workspace_id: int | None) -> None:
        """Save the active profile's workspace, preserving legacy defaults."""
        self.default_workspace_id = workspace_id
        self.profile["workspace_id"] = workspace_id
        if self.profile_name in self._profiles:
            self._profiles[self.profile_name]["workspace_id"] = workspace_id
            self._write_profiles(self._profiles, self.default_profile)
        else:
            self._config_default_workspace_id = workspace_id
            self._write_legacy_value("DEFAULT_WORKSPACE_ID", workspace_id)
        self.execution_policy = ExecutionPolicy.from_profile(
            self.profile_name,
            self.profile,
            self._config_default_workspace_id,
            self._config_current_folder_id,
        )
        self.execution_context = ExecutionContext(
            self.execution_policy,
            self.execution_context.credential_type,
            self.execution_context.credential_source,
        )

    def get_default_workspace(self) -> int | None:
        """Return the active profile's workspace ID."""
        return self.default_workspace_id

    def list_profiles(self) -> list[str]:
        """Return names of configured profiles, including the legacy default."""
        if self._profiles:
            return sorted(self._profiles)
        return ["default"]

    def get_profile_info(self, name: str | None = None) -> dict[str, Any]:
        """Return profile metadata without credential values."""
        profile_name = name or self.profile_name
        profile = self._get_profile(profile_name)
        policy = ExecutionPolicy.from_profile(
            profile_name,
            profile,
            self._config_default_workspace_id,
            self._config_current_folder_id,
        )
        return {
            "name": profile_name,
            "credential_type": (
                "pat" if self._credential_available(profile_name, profile) else "none"
            ),
            "credential_source": self._credential_source_for(profile_name, profile),
            "workspace_id": policy.workspace_id,
            "root_folder_id": policy.root_folder_id,
            "cwd_folder_id": policy.cwd_folder_id,
            "locked": policy.locked,
            "allowed_actions": sorted(
                action.value for action in policy.allowed_actions
            ),
            "denied_actions": sorted(action.value for action in policy.denied_actions),
            "allow_workspace_discovery": policy.allow_workspace_discovery,
            "allow_global_views": policy.allow_global_views,
        }

    def _credential_available(self, profile_name: str, profile: dict[str, Any]) -> bool:
        if profile_name == self.profile_name:
            return bool(self.token)
        credential = str(profile.get("credential", "config:default"))
        if credential == "config:default":
            return bool(
                os.getenv("DRIME_API_TOKEN")
                or os.getenv("DRIME_API_KEY")
                or self._config_api_key
            )
        env_name = credential.removeprefix("env:")
        return bool(
            os.getenv("DRIME_API_TOKEN")
            or os.getenv("DRIME_API_KEY")
            or os.getenv(env_name)
        )

    def _credential_source_for(self, profile_name: str, profile: dict[str, Any]) -> str:
        if profile_name == self.profile_name:
            return self.execution_context.credential_source
        credential = str(profile.get("credential", "config:default"))
        return "config" if credential == "config:default" else "environment"

    def create_profile(
        self,
        name: str,
        *,
        credential: str,
        workspace_id: int,
        root_folder_id: int | None,
        allowed_actions: set[Action],
        denied_actions: set[Action],
        activate: bool = False,
    ) -> None:
        """Create a locked profile with explicit permissions and boundaries."""
        if not re.fullmatch(r"[A-Za-z0-9_.-]+", name):
            raise ValueError(
                "Profile names may contain letters, digits, dot, "
                "underscore, and hyphen."
            )
        if name in self._profiles:
            raise ValueError(f"Profile '{name}' already exists.")
        if credential != "config:default" and not credential.startswith("env:"):
            raise ValueError("Credential must be config:default or env:VARIABLE_NAME.")
        if credential.startswith("env:") and not re.fullmatch(
            r"env:[A-Za-z_][A-Za-z0-9_]*", credential
        ):
            raise ValueError("Credential environment reference is invalid.")

        profiles = deepcopy(self._profiles)
        if not profiles:
            profiles["default"] = self._legacy_profile()
        allowed = set(allowed_actions) - set(denied_actions)
        profile = {
            "credential": credential,
            "workspace_id": workspace_id,
            "root_folder_id": root_folder_id,
            "cwd_folder_id": root_folder_id,
            "locked": True,
            "allow_workspace_discovery": False,
            "allow_global_views": False,
            "policy": {action.value: action in allowed for action in Action},
        }
        profiles[name] = profile
        default_profile = name if activate else self.default_profile
        self._write_profiles(profiles, default_profile)
        self._profiles = profiles
        self.default_profile = default_profile
        if activate:
            self.activate_profile(name)

    def set_default_profile(self, name: str) -> None:
        """Set the profile used when no explicit profile is selected."""
        self._get_profile(name)
        profiles = deepcopy(self._profiles)
        if not profiles:
            profiles["default"] = self._legacy_profile()
        self._write_profiles(profiles, name)
        self._profiles = profiles
        self.default_profile = name

    def _write_profiles(
        self, profiles: dict[str, dict[str, Any]], default_profile: str
    ) -> None:
        """Persist profiles as a versioned TOML document with private permissions."""
        lines = [
            f"schema_version = {self.PROFILE_SCHEMA_VERSION}",
            f"default_profile = {json.dumps(default_profile)}",
            "",
        ]
        for name, profile in sorted(profiles.items()):
            table = f"profiles.{json.dumps(name)}"
            lines.append(f"[{table}]")
            for key in (
                "credential",
                "workspace_id",
                "root_folder_id",
                "cwd_folder_id",
                "locked",
                "allow_workspace_discovery",
                "allow_global_views",
            ):
                if key in profile and profile[key] is not None:
                    value = profile[key]
                    rendered = (
                        json.dumps(value)
                        if isinstance(value, str)
                        else str(value).lower()
                        if isinstance(value, bool)
                        else str(value)
                    )
                    lines.append(f"{key} = {rendered}")
            policy = profile.get("policy", {})
            if policy:
                lines.extend(["", f"[{table}.policy]"])
                for action in Action:
                    lines.append(
                        f"{action.value} = "
                        f"{str(bool(policy.get(action.value, False))).lower()}"
                    )
            lines.append("")

        self.CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        self.PROFILE_FILE.write_text("\n".join(lines), encoding="utf-8")
        self.PROFILE_FILE.chmod(0o600)


# Global config instance
config = Config()
