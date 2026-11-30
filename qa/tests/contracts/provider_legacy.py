"""Load bounded, verbatim pre-identity selector/timer/transaction samples.

Only imports and the process/host dependencies are supplied by current contracts;
the sampled function bodies execute unchanged. No installed plugin is consulted.
"""

from __future__ import annotations

from pathlib import Path
from types import ModuleType

from nexus_web.provider import convergence, registry, transition
from nexus_web.provider.hooks import coerce_provider_endpoint


def _sample(name: str, dependency: ModuleType) -> ModuleType:
    module = ModuleType(f"legacy_provider_{name}")
    module.__dict__.update(dependency.__dict__)
    source = Path(__file__).parent / "fixtures" / f"provider_legacy_{name}.py.fixture"
    exec(compile("from __future__ import annotations\n" + source.read_text(), str(source), "exec"), module.__dict__)
    return module


def legacy_modules() -> tuple[ModuleType, ModuleType, ModuleType]:
    old_transition = _sample("transition", transition)
    old_registry = _sample("registry", registry)
    old_registry.__dict__["coerce_provider_endpoint"] = coerce_provider_endpoint
    old_registry.__dict__["transition_provider"] = old_transition.transition_provider
    old_timer = _sample("convergence", convergence)
    old_timer.__dict__["provider_registry"] = old_registry
    return old_registry, old_timer, old_transition
