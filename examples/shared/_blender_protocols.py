"""Structural Blender protocols for the examples panel."""

from __future__ import annotations

from typing import Protocol

__all__ = (
    "BpyModuleLike",
    "BpyPropsLike",
    "BpyTypesLike",
    "BpyUtilsLike",
    "OperatorLike",
    "PanelInstanceLike",
    "UILayoutLike",
    "WindowManagerLike",
)


class WindowManagerLike(Protocol):
    def fileselect_add(self, operator: object) -> None: ...


class OperatorLike(Protocol):
    window_key: str
    action: str
    placement: str
    url: str
    filepath: str


class UILayoutLike(Protocol):
    @property
    def enabled(self) -> bool: ...

    @enabled.setter
    def enabled(self, value: bool) -> None: ...

    def box(self) -> UILayoutLike: ...

    def row(self, *, align: bool = False) -> UILayoutLike: ...

    def column(self, *, align: bool = False) -> UILayoutLike: ...

    def label(self, *, text: str, icon: str = "NONE") -> None: ...

    def operator(
        self,
        operator: str,
        *,
        text: str = "",
        icon: str = "NONE",
        depress: bool = False,
    ) -> OperatorLike: ...

    def prop(
        self,
        data: object,
        property_name: str,
        *,
        icon: str = "NONE",
        emboss: bool = True,
        text: str = "",
    ) -> object: ...


class PanelInstanceLike(Protocol):
    layout: UILayoutLike


class BpyTypesLike(Protocol):
    AddonPreferences: type[object]
    Panel: type[object]
    Operator: type[object]
    PropertyGroup: type[object]
    WindowManager: type[object]


class BpyUtilsLike(Protocol):
    def register_class(self, cls: type[object]) -> None: ...

    def unregister_class(self, cls: type[object]) -> None: ...


class BpyPropsLike(Protocol):
    def StringProperty(self, *, subtype: str = "", default: str = "") -> object: ...

    def FloatProperty(self, *, name: str, default: float, min: float, max: float) -> object: ...

    def PointerProperty(self, *, type: type[object]) -> object: ...


class BpyModuleLike(Protocol):
    types: BpyTypesLike
    utils: BpyUtilsLike
    props: BpyPropsLike
