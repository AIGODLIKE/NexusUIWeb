# pyright: reportUnknownMemberType=false, reportUnknownArgumentType=false, reportUnknownVariableType=false
"""Public API surface stability snapshot.

The "menu" Nexus UI Web promises to plugin authors. Any change here
(rename, signature drift, dropped/added field, dropped/added enum value
or alias, dataclass parameter changes that affect generated behaviour,
etc.) must be a deliberate decision reviewed through the baseline diff,
not an accident.

To deliberately update the baseline:

    UPDATE_PUBLIC_API_BASELINE=1 .venv/bin/python3 -m pytest \\
        qa/tests/contracts/test_public_api_surface.py

then inspect the diff and commit the updated baseline file alongside the
real change. ``UPDATE_PUBLIC_API_BASELINE`` must be exactly ``1`` and is
rejected when ``CI`` is set, to prevent CI from silently accepting drift.
Anything *not* listed below is internal and free to evolve.
"""

from __future__ import annotations

import dataclasses
import enum
import importlib
import inspect
import os
import sys
import types
import typing
from difflib import unified_diff
from pathlib import Path

import pytest

from nexus_web.public import WebErrorInfo, WebErrorKind

_BASELINE_PATH = Path(__file__).parent / "public_api_baseline.txt"
_PUBLIC_MODULES: tuple[str, ...] = (
    "nexus_web",
    "nexus_web.web",
    "nexus_web.ui",
)

# Declaration types that appear in public signatures but are defined outside
# the formal public modules above. Locked here so their field
# shape — not just their type name — is part of the contract baseline.
_EXTRA_LOCKED_TYPES: tuple[tuple[str, str], ...] = (
    ("nexus_web.contracts.source", "WebDevServerApp"),
    ("nexus_web.contracts.source", "WebLocalApp"),
    ("nexus_web.contracts.source", "WebRemotePageApp"),
    ("nexus_web.contracts.source", "WebWindowApp"),
    ("nexus_web.contracts.window", "WebAreaScope"),
    ("nexus_web.contracts.window", "WebAreaTarget"),
    ("nexus_web.contracts.window", "WebBrowserStateKind"),
    ("nexus_web.contracts.window", "WebBrowserStateSpec"),
    ("nexus_web.contracts.window", "WebExistingPolicy"),
    ("nexus_web.contracts.window", "WebExternalFileGesture"),
    ("nexus_web.contracts.window", "WebExternalFilesSpec"),
    ("nexus_web.contracts.window", "WebResourceExportsSpec"),
    ("nexus_web.contracts.window", "WebResourceIOSpec"),
    ("nexus_web.contracts.window", "WebResourceImportSource"),
    ("nexus_web.contracts.window", "WebResourceImportsSpec"),
    ("nexus_web.contracts.window", "WebResourceOverwritePolicy"),
    ("nexus_web.contracts.window", "WebWindowOverflowMode"),
    ("nexus_web.contracts.window", "WebWindowPlacement"),
    ("nexus_web.contracts.window", "WebWindowPlacementContainer"),
    ("nexus_web.contracts.window", "WebWindowPlacementMode"),
    ("nexus_web.contracts.window", "WebWindowPlacementName"),
    ("nexus_web.contracts.window", "WebWindowSize"),
    ("nexus_web.contracts.window", "WebWindowSpec"),
)
_CONTRACTS_ROOT_ALLOWED_ALL = (
    "WebAreaScope",
    "WebAreaTarget",
    "WebBrowserStateKind",
    "WebBrowserStateSpec",
    "WebDevServerApp",
    "WebExistingPolicy",
    "WebExternalFileGesture",
    "WebExternalFilesSpec",
    "WebLocalApp",
    "WebRemotePageApp",
    "WebResourceExportsSpec",
    "WebResourceIOSpec",
    "WebResourceImportSource",
    "WebResourceImportsSpec",
    "WebResourceOverwritePolicy",
    "WebWindowApp",
    "WebWindowOverflowMode",
    "WebWindowPlacement",
    "WebWindowPlacementContainer",
    "WebWindowPlacementMode",
    "WebWindowPlacementName",
    "WebWindowSize",
    "WebWindowSpec",
)

# Facade classes that are constructed indirectly (via ``bind()`` / ``browser()``)
# rather than by plugin authors calling the constructor. Their ``__init__``
# signature is an internal detail and should not appear in the baseline.
_FACADE_CLASSES_NO_INIT: frozenset[tuple[str, str]] = frozenset(
    {
        ("nexus_web.app", "WebPlugin"),
        ("nexus_web.app", "WebBrowser"),
    }
)


def _is_facade_class(cls: type) -> bool:
    return (cls.__module__, cls.__name__) in _FACADE_CLASSES_NO_INIT


_UPDATE_ENV = "UPDATE_PUBLIC_API_BASELINE"

# Non-default dataclass-level parameters worth surfacing: each entry
# (name, default) — anything that diverges from the default lands in the
# class header so plugin-author-visible behaviour changes show up as diff.
# Python 3.11's ``__dataclass_params__`` only exposes a subset of the
# decorator arguments; the rest (``match_args``, ``slots``, ``weakref_slot``,
# ``kw_only``) are reconstructed from observable class attributes by
# ``_dataclass_header_flags`` directly.
_DATACLASS_PARAM_DEFAULTS: tuple[tuple[str, object], ...] = (
    ("init", True),
    ("repr", True),
    ("eq", True),
    ("order", False),
    ("unsafe_hash", False),
    ("frozen", False),
)

# Non-default per-field flags worth surfacing.
_FIELD_FLAG_DEFAULTS: tuple[tuple[str, object], ...] = (
    ("init", True),
    ("repr", True),
    ("compare", True),
    ("hash", None),
)


def _signature_text(obj: object) -> str:
    try:
        return str(inspect.signature(obj))  # type: ignore[arg-type]
    except TypeError:
        return "(<signature-unavailable: TypeError>)"
    except ValueError:
        return "(<signature-unavailable: ValueError>)"


def _format_callable(name: str, obj: object) -> str:
    target = obj.__func__ if isinstance(obj, staticmethod) else obj
    targets: tuple[object, ...] = (target, type(target).__call__)
    if isinstance(obj, type):
        targets += (obj.__new__, inspect.getattr_static(obj, "__init__"))
    is_async = any(inspect.iscoroutinefunction(target) or inspect.isasyncgenfunction(target) for target in targets)
    suffix = "  # async" if is_async else ""
    return f"{name}{_signature_text(obj)}{suffix}"


def _format_member(name: str, member: object) -> str:
    if isinstance(member, property):
        getter = member.fget
        return _format_callable(f"  @property {name}", getter) if getter is not None else f"  @property {name}(...)"
    if isinstance(member, staticmethod):
        return _format_callable(f"  @staticmethod {name}", member.__func__)
    if isinstance(member, classmethod):
        return _format_callable(f"  @classmethod {name}", member.__func__)
    if callable(member):
        return _format_callable(f"  {name}", member)
    return f"  {name} = {member!r}"


def _class_public_member_lines(cls: type, skip: frozenset[str]) -> list[str]:
    """List public methods/properties on ``cls``, excluding ``skip`` and dunders."""
    lines: list[str] = []
    for name in sorted(vars(cls)):
        if name.startswith("_") or name in skip:
            continue
        member = inspect.getattr_static(cls, name)
        lines.append(_format_member(name, member))
    return lines


def _dataclass_header_flags(cls: type) -> list[str]:
    params = cls.__dataclass_params__  # type: ignore[attr-defined]
    flags: list[str] = []
    for key, default in _DATACLASS_PARAM_DEFAULTS:
        actual = getattr(params, key, default)
        if actual == default:
            continue
        flags.append(key if isinstance(actual, bool) and actual else f"{key}={actual!r}")
    # ``match_args=False`` suppresses the generated ``__match_args__`` tuple;
    # absence on the class itself is the only signal in Python 3.11. A
    # user-supplied ``__match_args__`` value (different from the default
    # field-name tuple) is also a contract surface and is surfaced verbatim.
    # The default match_args under Python 3.11 is the tuple of positional
    # (non kw_only) ``__init__`` parameter names — InitVar fields are
    # included, kw_only fields are excluded. Recover this from the actual
    # ``__init__`` signature so the comparison is accurate.
    declared_match_args = cls.__dict__.get("__match_args__")
    if declared_match_args is None:
        flags.append("match_args=False")
    else:
        try:
            sig = inspect.signature(cls)
            expected_default = tuple(
                name
                for name, p in sig.parameters.items()
                if p.kind in (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD)
            )
        except (TypeError, ValueError):
            expected_default = tuple(f.name for f in dataclasses.fields(cls) if f.init)
        if tuple(declared_match_args) != expected_default:
            flags.append(f"match_args={tuple(declared_match_args)!r}")
    # ``slots=True`` materialises as a real ``__slots__`` attribute. Only when
    # slots are present is ``weakref_slot=True`` observable: it adds the
    # ``__weakref__`` entry to ``__slots__``.
    slots = cls.__dict__.get("__slots__")
    if slots is not None:
        flags.append("slots")
        if "__weakref__" in slots:
            flags.append("weakref_slot")
    # ``kw_only=True`` at the dataclass level marks every field as keyword-only
    # without ``__dataclass_params__`` recording the choice; inspect the
    # generated fields instead.
    declared_fields = dataclasses.fields(cls)
    if declared_fields and all(getattr(f, "kw_only", False) is True for f in declared_fields):
        flags.append("kw_only")
    return flags


def _field_flag_suffix(field: dataclasses.Field[object]) -> str:
    flags: list[str] = []
    for key, default in _FIELD_FLAG_DEFAULTS:
        actual = getattr(field, key)
        if actual == default:
            continue
        flags.append(f"{key}={actual!r}")
    if getattr(field, "kw_only", dataclasses.MISSING) is True:
        flags.append("kw_only=True")
    return ("  # " + " ".join(flags)) if flags else ""


def _format_dataclass(cls: type) -> list[str]:
    flags = _dataclass_header_flags(cls)
    header = f"class {cls.__name__} (dataclass"
    if flags:
        header += " " + " ".join(flags)
    header += "):"
    lines = [header]
    # __init__ signature (covers InitVar declarations not in fields()).
    # Skip for facade classes whose ``__init__`` is an internal construction
    # detail (e.g. ``WebPlugin`` / ``WebBrowser``) and would otherwise lock
    # internal parameter names to public contract.
    if not _is_facade_class(cls):
        lines.append(_format_callable("  __init__", cls))
    field_names: set[str] = set()
    for field in dataclasses.fields(cls):
        field_names.add(field.name)
        if field.name.startswith("_"):
            continue
        annotation = field.type if isinstance(field.type, str) else repr(field.type)
        default = ""
        if field.default is not dataclasses.MISSING:
            default = f" = {field.default!r}"
        elif field.default_factory is not dataclasses.MISSING:
            factory = field.default_factory
            factory_name = getattr(factory, "__name__", repr(factory))
            default = f" = <factory: {factory_name}>"
        lines.append(f"  {field.name}: {annotation}{default}{_field_flag_suffix(field)}")
    lines.extend(_class_public_member_lines(cls, frozenset(field_names)))
    return lines


def _format_enum(cls: type[enum.Enum]) -> list[str]:
    enum_kind = cls.__bases__[0].__name__ if cls.__bases__ else type(cls).__name__
    lines = [f"class {cls.__name__} ({enum_kind}):"]
    # ``__members__`` includes aliases — ``for member in cls`` does not. Using
    # ``__members__`` ensures alias additions/removals show up in the diff.
    for member_name, member in cls.__members__.items():
        if member_name != member.name:
            lines.append(f"  {member_name} = {member.value!r}  # alias of {member.name}")
        else:
            lines.append(f"  {member_name} = {member.value!r}")
    return lines


def _own_class_annotations(cls: type) -> dict[str, object]:
    """Return public class-level annotations declared on ``cls`` itself."""
    own = cls.__dict__.get("__annotations__", {})
    return {name: ann for name, ann in own.items() if not name.startswith("_")}


def _class_annotation_lines(cls: type) -> list[str]:
    lines: list[str] = []
    for ann_name in sorted(_own_class_annotations(cls)):
        ann = _own_class_annotations(cls)[ann_name]
        ann_str = ann if isinstance(ann, str) else repr(ann)
        lines.append(f"  {ann_name}: {ann_str}")
    return lines


def _format_exception(cls: type) -> list[str]:
    bases = ", ".join(b.__name__ for b in cls.__bases__)
    lines = [f"class {cls.__name__}({bases}):"]
    lines.append(_format_callable("  __init__", cls))
    lines.extend(_class_annotation_lines(cls))
    skip = frozenset(_own_class_annotations(cls))
    lines.extend(_class_public_member_lines(cls, skip))
    return lines


def _format_regular_class(cls: type) -> list[str]:
    lines = [f"class {cls.__name__}:"]
    if not _is_facade_class(cls):
        lines.append(_format_callable("  __init__", cls))
    lines.extend(_class_annotation_lines(cls))
    skip = frozenset(_own_class_annotations(cls))
    lines.extend(_class_public_member_lines(cls, skip))
    return lines


def _is_protocol(cls: type) -> bool:
    return bool(getattr(cls, "_is_protocol", False))


def _iter_protocol_bases(cls: type) -> list[type]:
    """Return the user-declared protocol bases (cls and ancestors), MRO order
    from base to subclass so subclass overrides land last.

    ``typing.Protocol`` itself and any non-protocol base are skipped.
    """
    return [
        base
        for base in reversed(cls.__mro__)
        if getattr(base, "_is_protocol", False) and getattr(base, "__module__", "") != "typing"
    ]


def _collect_protocol_annotations(cls: type) -> dict[str, object]:
    """Collect public annotations across ``cls`` and its protocol bases."""
    out: dict[str, object] = {}
    for base in _iter_protocol_bases(cls):
        out.update(
            {
                ann_name: ann
                for ann_name, ann in base.__dict__.get("__annotations__", {}).items()
                if not ann_name.startswith("_")
            }
        )
    return out


def _collect_protocol_members(cls: type) -> dict[str, object]:
    """Collect public methods (and __call__) across ``cls`` and its protocol
    bases, with subclass entries overriding base entries.
    """
    out: dict[str, object] = {}
    for base in _iter_protocol_bases(cls):
        out.update(
            {
                member_name: member
                for member_name, member in vars(base).items()
                # Keep __call__ explicitly; drop everything else dunder/private.
                if member_name == "__call__" or not member_name.startswith("_")
            }
        )
    return out


def _format_protocol(cls: type) -> list[str]:
    """Lock the structural shape of a Protocol: annotations, __call__, methods,
    including those inherited from parent protocols.
    """
    extra_bases = [b.__name__ for b in cls.__bases__ if b.__name__ not in {"Protocol", "Generic", "object"}]
    header = f"class {cls.__name__} (Protocol"
    if extra_bases:
        header += ", " + ", ".join(extra_bases)
    header += "):"
    lines = [header]
    # Structural fields live in __annotations__ across the protocol's MRO so
    # inherited fields are part of the locked shape.
    annotations = _collect_protocol_annotations(cls)
    for ann_name in sorted(annotations):
        ann = annotations[ann_name]
        ann_str = ann if isinstance(ann, str) else repr(ann)
        lines.append(f"  {ann_name}: {ann_str}")
    # Members (methods + __call__) also collected across the MRO so inherited
    # callable signatures are part of the locked shape.
    members = _collect_protocol_members(cls)
    if "__call__" in members and callable(members["__call__"]):
        lines.append(_format_callable("  __call__", members["__call__"]))
    for member_name in sorted(members):
        if member_name == "__call__" or member_name in annotations:
            continue
        lines.append(_format_member(member_name, members[member_name]))
    return lines


def _is_newtype(obj: object) -> bool:
    return not isinstance(obj, type) and hasattr(obj, "__supertype__")


def _format_newtype(name: str, obj: object) -> list[str]:
    super_type = obj.__supertype__  # type: ignore[attr-defined]
    super_name = getattr(super_type, "__name__", repr(super_type))
    declared_name = getattr(obj, "__name__", name)
    return [f"{name} = NewType({declared_name!r}, {super_name})"]


def _format_symbol(name: str, obj: object) -> list[str]:
    if isinstance(obj, types.ModuleType):
        # Sub-module re-export — record the binding (its content is scoped by
        # ``_PUBLIC_MODULES`` separately) so its removal from __all__ still
        # surfaces in the diff.
        return [f"{name} = <module {obj.__name__!r}>"]
    # NewType objects are callable but not classes; detect before the type
    # branch so their underlying type is part of the contract.
    if _is_newtype(obj):
        return _format_newtype(name, obj)
    if isinstance(obj, type):
        # A class exported under a *different* name than its own ``__name__``
        # is an alias (e.g. ``CefViewportPoint = Point``). Record the binding
        # so renaming the alias or repointing it to another class shows up.
        if obj.__name__ != name:
            qual = f"{obj.__module__}.{obj.__name__}"
            return [f"{name} = <alias of {qual}>"]
        # Protocol detection precedes the generic class branches because
        # protocols carry their contract in annotations and __call__.
        if _is_protocol(obj):
            return _format_protocol(obj)
        if dataclasses.is_dataclass(obj):
            return _format_dataclass(obj)
        if issubclass(obj, enum.Enum):
            return _format_enum(obj)
        if issubclass(obj, BaseException):
            return _format_exception(obj)
        return _format_regular_class(obj)
    if inspect.isfunction(obj) or inspect.isbuiltin(obj):
        return [_format_callable(f"def {name}", obj)]
    return [f"{name} = {obj!r}"]


def _build_snapshot() -> str:
    out: list[str] = [
        "# Nexus UI Web public API surface",
        "# AUTO-GENERATED by qa/tests/contracts/test_public_api_surface.py",
        "# This file is the framework's promise to plugin authors. Update via",
        "#   UPDATE_PUBLIC_API_BASELINE=1 .venv/bin/python3 -m pytest qa/tests/contracts/test_public_api_surface.py",
        "# and review the diff before committing.",
        "",
    ]
    for module_name in _PUBLIC_MODULES:
        module = importlib.import_module(module_name)
        out.append(f"## module {module_name}")
        out.append("")
        symbols = sorted(getattr(module, "__all__", ()))
        for name in symbols:
            obj = getattr(module, name)
            lines = _format_symbol(name, obj)
            if not lines:
                continue
            out.extend(lines)
            out.append("")
    if _EXTRA_LOCKED_TYPES:
        out.append("## extra-locked public surface (types exposed via public signatures)")
        out.append("")
        for module_name, type_name in _EXTRA_LOCKED_TYPES:
            module = importlib.import_module(module_name)
            obj = getattr(module, type_name)
            lines = _format_symbol(type_name, obj)
            if not lines:
                continue
            out.extend(lines)
            out.append("")
    return "\n".join(out).rstrip() + "\n"


def test_public_api_surface_matches_baseline() -> None:
    actual = _build_snapshot()

    update_value = os.environ.get(_UPDATE_ENV)
    if update_value is not None:
        if update_value != "1":
            pytest.fail(
                f"{_UPDATE_ENV} must be set to exactly '1' to update the baseline "
                f"(got {update_value!r}). This prevents accidental updates."
            )
        if os.environ.get("CI"):
            pytest.fail(
                f"{_UPDATE_ENV}=1 is not allowed when CI is set. "
                "Update the baseline locally and commit it; CI must not silently accept drift."
            )
        _BASELINE_PATH.write_text(actual, encoding="utf-8")
        sys.stderr.write(f"[public-api] baseline updated at {_BASELINE_PATH}\n")
        return

    if not _BASELINE_PATH.exists():
        pytest.fail(
            f"公开 API baseline 不存在: {_BASELINE_PATH}\n"
            f"首次生成请运行: {_UPDATE_ENV}=1 .venv/bin/python3 -m pytest qa/tests/contracts/test_public_api_surface.py"
        )

    expected = _BASELINE_PATH.read_text(encoding="utf-8")
    if actual == expected:
        return

    diff = "\n".join(
        unified_diff(
            expected.splitlines(),
            actual.splitlines(),
            fromfile="baseline (committed)",
            tofile="actual (current code)",
            lineterm="",
        )
    )
    pytest.fail(
        "公开 API 表面发生了变化。\n\n"
        "如果这是 BUG，请回退代码。\n"
        f"如果这是有意修改，请运行 {_UPDATE_ENV}=1 .venv/bin/python3 -m pytest qa/tests/contracts/test_public_api_surface.py 更新 baseline 并连同代码一起提交。\n\n"
        f"diff:\n{diff}"
    )


# ---------------------------------------------------------------------------
# Formatter self-tests — guard the snapshot generator itself against the
# kinds of silent-miss bugs we just fixed (module re-export skipped, enum
# aliases dropped, dataclass behaviour parameters not surfaced).
# ---------------------------------------------------------------------------


def test_formatter_records_module_re_export() -> None:
    fake = types.ModuleType("nexus_web._fake_module")
    out = _format_symbol("fake", fake)
    assert out, "module re-export must appear in baseline"
    assert "module" in out[0] and "nexus_web._fake_module" in out[0]


def test_formatter_records_async_callable_forms() -> None:
    def synchronous(value: object) -> object:
        return value

    async def asynchronous(value: object) -> object:
        return value

    async def stream() -> typing.AsyncIterator[int]:
        yield 1

    (sync_line,) = _format_symbol("call", synchronous)
    assert _format_symbol("call", asynchronous) == [f"{sync_line}  # async"]
    assert _format_symbol("stream", stream)[0].endswith("  # async")

    for sync_member, async_member in (
        (synchronous, asynchronous),
        (staticmethod(synchronous), staticmethod(asynchronous)),
        (classmethod(synchronous), classmethod(asynchronous)),
        (property(synchronous), property(asynchronous)),
    ):
        sync_line = _format_member("call", sync_member)
        assert _format_member("call", async_member) == f"{sync_line}  # async"


def test_formatter_records_async_protocol_call(monkeypatch: pytest.MonkeyPatch) -> None:
    class _Base(typing.Protocol):
        def __call__(self: _Base, value: int) -> int: ...

    class _Sample(_Base, typing.Protocol): ...

    async def asynchronous(self: _Base, value: int) -> int:
        return value

    before = _format_symbol("_Sample", _Sample)
    monkeypatch.setattr(_Base, "__call__", asynchronous)
    assert _format_symbol("_Sample", _Sample) == [before[0], f"{before[1]}  # async"]


def test_formatter_records_async_constructor(monkeypatch: pytest.MonkeyPatch) -> None:
    class _Sample:
        def __init__(self, value: int) -> None: ...

    async def asynchronous(self: _Sample, value: int) -> None: ...

    before = _format_symbol("_Sample", _Sample)
    monkeypatch.setattr(_Sample, "__init__", asynchronous)
    assert _format_symbol("_Sample", _Sample) == [before[0], f"{before[1]}  # async"]


def test_formatter_records_enum_aliases() -> None:
    class _Sample(enum.StrEnum):
        NEW = "new"
        LEGACY_NEW = "new"  # alias of NEW

    out = "\n".join(_format_enum(_Sample))
    assert "NEW = 'new'" in out
    assert "LEGACY_NEW" in out
    assert "alias of NEW" in out


def test_formatter_surfaces_non_default_dataclass_params() -> None:
    @dataclasses.dataclass(eq=False)
    class _Sample:
        x: int

    out = "\n".join(_format_dataclass(_Sample))
    # eq=False is non-default: must appear so a regression is visible.
    assert "eq=False" in out


def test_formatter_surfaces_non_default_field_flags() -> None:
    @dataclasses.dataclass
    class _Sample:
        x: int
        y: int = dataclasses.field(repr=False)

    out = "\n".join(_format_dataclass(_Sample))
    assert "repr=False" in out


def test_formatter_records_init_signature_for_init_var() -> None:
    @dataclasses.dataclass
    class _Sample:
        x: int
        seed: dataclasses.InitVar[int] = 0

        def __post_init__(self, seed: int) -> None:
            del seed

    out = "\n".join(_format_dataclass(_Sample))
    # InitVar parameters do not appear in dataclasses.fields() but must be
    # caught via the recorded __init__ signature.
    assert "__init__" in out
    assert "seed" in out


def test_signature_unavailable_records_error_kind() -> None:
    sig = _signature_text(object())  # object() is not callable as a signature target
    # Either it returns a normal signature or a typed unavailable marker —
    # never the lossy ``(...)`` we used to produce.
    assert sig == "()" or "signature-unavailable" in sig


def test_update_env_must_equal_one(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(_UPDATE_ENV, "yes")
    monkeypatch.delenv("CI", raising=False)
    with pytest.raises(pytest.fail.Exception) as excinfo:
        test_public_api_surface_matches_baseline()
    assert "exactly '1'" in str(excinfo.value)


def test_update_env_rejected_under_ci(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(_UPDATE_ENV, "1")
    monkeypatch.setenv("CI", "true")
    with pytest.raises(pytest.fail.Exception) as excinfo:
        test_public_api_surface_matches_baseline()
    assert "CI" in str(excinfo.value)


def test_formatter_records_protocol_fields_and_call() -> None:
    from typing import Protocol

    class _Reporter(Protocol):
        threshold: int

        def __call__(self, exc: Exception) -> None: ...

    out = "\n".join(_format_symbol("_Reporter", _Reporter))
    assert "Protocol" in out
    assert "threshold:" in out
    assert "__call__" in out and "exc" in out


def test_formatter_records_type_alias_binding() -> None:
    class _Real:
        x: int

    alias = _Real
    out = "\n".join(_format_symbol("_Alias", alias))
    assert "alias of" in out and "_Real" in out


def test_formatter_records_newtype_supertype() -> None:
    from typing import NewType

    _UserId = NewType("_UserId", str)
    out = "\n".join(_format_symbol("_UserId", _UserId))
    assert "NewType" in out and "str" in out


def test_formatter_records_exception_init_signature() -> None:
    class _CustomError(RuntimeError):
        def __init__(self, code: str, message: str) -> None:
            super().__init__(message)
            self.code = code

    out = "\n".join(_format_symbol("_CustomError", _CustomError))
    assert "RuntimeError" in out
    assert "__init__" in out and "code" in out and "message" in out


def test_formatter_records_match_args_false() -> None:
    @dataclasses.dataclass(match_args=False)
    class _Sample:
        x: int

    out = "\n".join(_format_dataclass(_Sample))
    assert "match_args=False" in out


def test_formatter_records_weakref_slot() -> None:
    @dataclasses.dataclass(slots=True, weakref_slot=True)
    class _Sample:
        x: int

    out = "\n".join(_format_dataclass(_Sample))
    assert "weakref_slot" in out


def test_formatter_records_dataclass_kw_only() -> None:
    @dataclasses.dataclass(kw_only=True)
    class _Sample:
        x: int
        y: int

    out = "\n".join(_format_dataclass(_Sample))
    assert "kw_only" in out


def test_formatter_records_class_level_annotations_on_exception() -> None:
    class _CustomError(RuntimeError):
        code: str

        def __init__(self, code: str, message: str) -> None:
            super().__init__(message)
            self.code = code

    out = "\n".join(_format_symbol("_CustomError", _CustomError))
    assert "code:" in out
    # ensure the class-level annotation, not just the __init__ parameter, is recorded
    assert any(line.strip().startswith("code:") for line in out.splitlines())


def test_formatter_records_inherited_protocol_fields() -> None:
    from typing import Protocol

    class _BaseProto(Protocol):
        base_field: int

    class _ChildProto(_BaseProto, Protocol):
        child_field: str

    out = "\n".join(_format_symbol("_ChildProto", _ChildProto))
    assert "base_field:" in out
    assert "child_field:" in out


def test_formatter_records_inherited_protocol_methods_and_call() -> None:
    from typing import Protocol

    class _BaseProto(Protocol):
        def base_method(self, x: int) -> str: ...

        def __call__(self, payload: bytes) -> None: ...

    class _ChildProto(_BaseProto, Protocol):
        def child_method(self) -> bool: ...

    out = "\n".join(_format_symbol("_ChildProto", _ChildProto))
    # Inherited callable surface must appear; previously only own vars() was
    # walked so base_method and __call__ silently disappeared.
    assert "base_method" in out
    assert "child_method" in out
    assert "__call__" in out and "payload" in out


def test_formatter_records_custom_match_args_tuple() -> None:
    @dataclasses.dataclass
    class _Sample:
        x: int
        y: str
        __match_args__: typing.ClassVar[tuple[str, ...]] = ("x",)

    out = "\n".join(_format_dataclass(_Sample))
    # User-supplied __match_args__ that differs from the default field tuple
    # must be surfaced as match_args=('x',) — previously hidden.
    assert "match_args=('x',)" in out


_PUBLIC_EXCEPTION_PROBES: tuple[tuple[str, str, tuple[object, ...]], ...] = (
    ("nexus_web.contracts.errors", "NexusWebError", ("msg",)),
    (
        "nexus_web.public",
        "WebOperationError",
        (WebErrorInfo(kind=WebErrorKind.INTERNAL_ERROR, message="msg"),),
    ),
)


def test_public_exception_instance_attrs_have_class_annotations() -> None:
    """Every ``self.xxx`` set in a public exception's ``__init__`` must also
    appear as a class-level annotation so the baseline can lock the attribute.
    """
    for module_name, cls_name, args in _PUBLIC_EXCEPTION_PROBES:
        module = importlib.import_module(module_name)
        cls = getattr(module, cls_name)
        annotations = set(cls.__dict__.get("__annotations__", {}).keys())
        instance = cls(*args)
        instance_attrs = {k for k in vars(instance) if not k.startswith("_")}
        missing = instance_attrs - annotations
        assert not missing, (
            f"{cls_name}: 实例属性 {sorted(missing)} 没有 class-level 注解。"
            f"请在 class 体内加 `name: type` 一行，否则 baseline 锁不住这些公开属性。"
        )


def test_contracts_package_root_stays_declaration_only() -> None:
    contracts = importlib.import_module("nexus_web.contracts")

    assert tuple(contracts.__all__) == _CONTRACTS_ROOT_ALLOWED_ALL


def test_all_public_exceptions_are_probed() -> None:
    """Anti-bypass: every public exception class found via the scanned modules
    must be registered in ``_PUBLIC_EXCEPTION_PROBES`` so the instance-attribute
    self-test cannot be silently sidestepped by adding new public exceptions
    without a probe entry.
    """
    probed_classes: set[type] = set()
    for module_name, cls_name, _args in _PUBLIC_EXCEPTION_PROBES:
        module = importlib.import_module(module_name)
        probed_classes.add(getattr(module, cls_name))

    actual_classes: set[type] = set()
    for module_name in _PUBLIC_MODULES:
        module = importlib.import_module(module_name)
        for name in getattr(module, "__all__", ()):
            obj = getattr(module, name)
            if isinstance(obj, type) and issubclass(obj, BaseException):
                actual_classes.add(obj)

    missing = actual_classes - probed_classes
    assert not missing, (
        "以下公开异常未在 _PUBLIC_EXCEPTION_PROBES 中登记: "
        f"{sorted(c.__qualname__ for c in missing)}。"
        "请加入 probe 以确保其实例属性都有 class-level 注解。"
    )
