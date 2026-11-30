from __future__ import annotations

import keyring
from keyring.errors import KeyringError

_SERVICE_NAME = "ACGGIT Nexus Agent"
_ACCOUNT_NAME = "ai-service-api-key"


class CredentialStoreError(RuntimeError):
    """Raised when the operating-system password vault is unavailable."""


def read_api_key() -> str:
    try:
        value = keyring.get_password(_SERVICE_NAME, _ACCOUNT_NAME)
    except KeyringError as ex:
        raise CredentialStoreError("Could not read the API Key from the system password vault.") from ex
    return (value or "").strip()


def write_api_key(value: str) -> None:
    api_key = value.strip()
    if not api_key:
        raise ValueError("The API Key cannot be empty.")
    try:
        keyring.set_password(_SERVICE_NAME, _ACCOUNT_NAME, api_key)
        stored_value = keyring.get_password(_SERVICE_NAME, _ACCOUNT_NAME)
    except KeyringError as ex:
        raise CredentialStoreError("Could not save the API Key to the system password vault.") from ex
    if stored_value != api_key:
        raise CredentialStoreError("The system password vault did not retain the API Key.")


def delete_api_key() -> None:
    try:
        if keyring.get_password(_SERVICE_NAME, _ACCOUNT_NAME) is None:
            return
        keyring.delete_password(_SERVICE_NAME, _ACCOUNT_NAME)
        if keyring.get_password(_SERVICE_NAME, _ACCOUNT_NAME) is not None:
            raise CredentialStoreError("The system password vault did not clear the API Key.")
    except KeyringError as ex:
        raise CredentialStoreError("Could not clear the API Key from the system password vault.") from ex


__all__ = ["CredentialStoreError", "delete_api_key", "read_api_key", "write_api_key"]
