"""Language selection and state registration for opt-in Web demos."""

from __future__ import annotations

from collections.abc import Mapping
from importlib import import_module
from types import ModuleType
from typing import Final, Protocol, TypeAlias, cast

from ..shared import _blender

WebLocale: TypeAlias = str
WebMessages: TypeAlias = Mapping[str, str]
WebCatalog: TypeAlias = Mapping[WebLocale, WebMessages]

_STATE_KEY: Final = "plugin.i18n"
_ENGLISH: Final = "en"
_SIMPLIFIED_CHINESE: Final = "zh-CN"
_BLENDER_SIMPLIFIED_CHINESE: Final = "zh_HANS"


class _StateRegistrarLike(Protocol):
    def __call__(
        self,
        key: str,
        handler: object,
        *,
        shape: str,
        fields: object,
        default_fields: tuple[str, ...],
    ) -> object: ...


class _BridgeLike(Protocol):
    state: _StateRegistrarLike


def effective_locale(bpy: object | None = None) -> WebLocale:
    """Return the language visible in Blender's interface."""

    module = _blender.load_bpy_module() if bpy is None else bpy
    app = getattr(module, "app", None)
    translations = getattr(app, "translations", None)
    locale = getattr(translations, "locale", "")
    context = getattr(module, "context", None)
    preferences = getattr(context, "preferences", None)
    view = getattr(preferences, "view", None)
    translate_interface = getattr(view, "use_translate_interface", False)
    if translate_interface is True and locale == _BLENDER_SIMPLIFIED_CHINESE:
        return _SIMPLIFIED_CHINESE
    return _ENGLISH


def _catalog_module(domain: str) -> ModuleType:
    if not domain.isidentifier() or domain.startswith("_"):
        raise ValueError(f"Invalid Web I18N domain: {domain!r}.")
    return import_module(f"{__package__}.catalogs.{domain}")


def _catalog(domain: str) -> WebCatalog:
    candidate = getattr(_catalog_module(domain), "MESSAGES", None)
    if not isinstance(candidate, Mapping):
        raise RuntimeError(f"Web I18N domain {domain!r} does not define MESSAGES.")
    catalog = cast(WebCatalog, candidate)
    locales = set(catalog)
    if locales != {_ENGLISH, _SIMPLIFIED_CHINESE}:
        raise RuntimeError(f"Web I18N domain {domain!r} must define en and zh-CN.")
    english_keys = set(catalog[_ENGLISH])
    if english_keys != set(catalog[_SIMPLIFIED_CHINESE]):
        raise RuntimeError(f"Web I18N domain {domain!r} has mismatched message keys.")
    if not all(
        isinstance(key, str) and isinstance(value, str)
        for messages in catalog.values()
        for key, value in messages.items()
    ):
        raise RuntimeError(f"Web I18N domain {domain!r} contains a non-string message.")
    return catalog


def _snapshot(domain: str) -> dict[str, object]:
    locale = effective_locale()
    return {
        "item": {
            "locale": locale,
            "messages": dict(_catalog(domain)[locale]),
        }
    }


def message(domain: str, key: str, /, **values: object) -> str:
    """Translate one host-generated message for a Web demo."""

    template = _catalog(domain)[effective_locale()][key]
    return template.format(**values)


def register_state(bridge: _BridgeLike, domain: str) -> None:
    """Register the one small, read-only I18N state for an opted-in demo."""

    _catalog(domain)

    def snapshot(query: object, context: object) -> dict[str, object]:
        del query, context
        return _snapshot(domain)

    bridge.state(
        _STATE_KEY,
        snapshot,
        shape="item",
        fields={
            "locale": {"type": "string", "enum": (_ENGLISH, _SIMPLIFIED_CHINESE)},
            "messages": {"type": "object"},
        },
        default_fields=("locale", "messages"),
    )
