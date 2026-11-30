from __future__ import annotations

import json
from collections.abc import Iterator
from contextlib import contextmanager

import keyring
from keyring.errors import KeyringError

_SERVICE_NAME = "ACGGIT Nexus Agent"
_ACCOUNT_NAME = "ai-service-credential"
_LEGACY_ACCOUNT = "ai-service-api-key"


class CredentialStoreError(RuntimeError):
    """Raised when the operating-system password vault is unavailable."""


def _read(account: str) -> str | None:
    try:
        return keyring.get_password(_SERVICE_NAME, account)
    except KeyringError as ex:
        raise CredentialStoreError("Could not read the API Key from the system password vault.") from ex


def _store(account: str, value: str | None) -> None:
    try:
        if value is None:
            if _read(account) is None:
                return
            keyring.delete_password(_SERVICE_NAME, account)
        else:
            keyring.set_password(_SERVICE_NAME, account, value)
    except KeyringError as ex:
        raise CredentialStoreError("Could not update the API Key in the system password vault.") from ex
    if _read(account) != value:
        raise CredentialStoreError("The system password vault did not retain the credential change.")


def read_api_key(base_url: str) -> str:
    stored = _read(_ACCOUNT_NAME) if base_url else None
    if not stored:
        return ""
    try:
        record = json.loads(stored)
    except ValueError:
        return ""
    if not isinstance(record, dict) or record.get("baseUrl") != base_url:
        return ""
    value = record.get("apiKey")
    return value.strip() if isinstance(value, str) else ""


@contextmanager
def replace_api_key(base_url: str, value: str) -> Iterator[None]:
    if not value.strip():
        raise ValueError("The API Key cannot be empty.")
    # One vault record binds the key to its destination even across power loss.
    # An empty destination preserves an unbound legacy key without making it usable.
    previous = _read(_ACCOUNT_NAME)
    legacy = _read(_LEGACY_ACCOUNT)
    try:
        _store(_ACCOUNT_NAME, json.dumps({"baseUrl": base_url, "apiKey": value.strip()}))
        if legacy is not None:
            _store(_LEGACY_ACCOUNT, None)
        yield
    except (OSError, CredentialStoreError):
        _store(_ACCOUNT_NAME, previous)
        if legacy is not None:
            _store(_LEGACY_ACCOUNT, legacy)
        raise


def delete_api_key() -> None:
    _store(_LEGACY_ACCOUNT, None)
    _store(_ACCOUNT_NAME, None)
