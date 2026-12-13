"""Context-safe callbacks for Qt signals whose sender can outlive a receiver.

A plain ``lambda`` connected to a long-lived sender keeps the Python wrapper of
its receiver alive. After Qt deletes the receiver's C++ object, the next
emission can reach deleted widgets and abort the process. Bound QObject slots
are preferable when the signal signature matches. For callbacks that also need
to pass a per-item argument, :func:`weak_slot` keeps only weak references to
the receiver and weak-referenceable arguments, becomes a no-op after either is
gone, and also checks ``sip.isdeleted()`` for Qt wrappers whose C++ object was
deleted while the Python wrapper survived.
"""

from __future__ import annotations

import weakref
from typing import Any, Callable

try:
    from PyQt6 import sip as _sip
except ImportError:  # pure/no-Qt CLI environments
    _sip = None


def _is_deleted(value: Any) -> bool:
    """Return True when a PyQt wrapper's underlying C++ object is gone."""
    if _sip is None:
        return False
    try:
        return bool(_sip.isdeleted(value))
    except (TypeError, AttributeError, RuntimeError):
        return False  # ordinary Python objects are not sip wrappers


def _constant(value: Any) -> Callable[[], Any]:
    """Return a resolver for immutable/non-weak-referenceable arguments."""
    return lambda: value


def weak_slot(
    owner: Any,
    method_name: str,
    *args: Any,
    forward_signal_args: bool = False,
) -> Callable[..., None]:
    """Return a signal callback for ``owner.method_name(*args)``.

    ``owner`` must support weak references (QObject wrappers and ordinary
    Python objects do). Weak-referenceable positional arguments are also held
    weakly; immutable values such as integers or strings are kept as constants.
    By default signal arguments are ignored, so one callback can connect to
    signals with different signatures. With ``forward_signal_args=True`` the
    emitted arguments are prepended to the bound arguments, for slots such as
    ``on_results(payload, source)``.
    """
    owner_ref = weakref.ref(owner)
    arg_refs: list[Callable[[], Any]] = []
    for arg in args:
        try:
            arg_refs.append(weakref.ref(arg))
        except TypeError:
            arg_refs.append(_constant(arg))

    def callback(*_signal_args: Any) -> None:
        target = owner_ref()
        # sip.delete() removes the C++ object but can leave the Python wrapper
        # alive, so a weak reference alone is not enough for QObject receivers.
        if target is None or _is_deleted(target):
            return
        resolved: list[Any] = []
        for resolve in arg_refs:
            value = resolve()
            if value is None or _is_deleted(value):
                return
            resolved.append(value)
        if forward_signal_args:
            resolved = list(_signal_args) + resolved
        getattr(target, method_name)(*resolved)

    return callback
