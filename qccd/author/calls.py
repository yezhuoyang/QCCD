"""A machine made from records of the calls that make it: `{"method", "args", "kwargs"}`.

A listing, the browser's editor and an agent all describe a machine this way.  Only the methods named
in `qccd.arch.edit` (`SEED`, `BUILD`, `MUTATE`) can be called; nothing is ever executed as text.
"""

from __future__ import annotations

from typing import Mapping, Sequence

from ..arch.builder import DeviceBuilder
from ..arch.device import ExpansionError
from ..arch.edit import BUILD, MUTATE, SEED, EditError
from .machine import Machine

__all__ = ["apply_call", "apply_program"]


def apply_call(state, call: Mapping):
    """Run one `{"method", "args", "kwargs"}` record.  Returns `(machine, builder)`.

    `state` is the `(machine, builder)` pair the previous call returned, or `None`.
    Never `exec`; nothing here can name a Python attribute the whitelist does not list.
    """
    machine, builder = state if state else (None, None)
    method = str(call.get("method", ""))
    args = list(call.get("args", ()))
    kwargs = dict(call.get("kwargs", {}))

    if method in SEED:
        if method == "blank":
            if not args:
                raise EditError(
                    "missing_generator", method,
                    "Machine.blank() needs the generator name as its first positional "
                    "argument; the listing record must carry it in `args`, not only in "
                    "`target`")
            return Machine.blank(args[0], **kwargs), builder
        if method == "from_template":
            gen = args[0] if args else kwargs.pop("generator", None)
            if gen is None:
                raise EditError("missing_generator", method,
                                "a template seed needs its generator name in `args`")
            return getattr(Machine, str(gen))(**kwargs), builder
        if builder is None:
            raise EditError("no_builder", method,
                            f"{method} needs a DeviceBuilder to have been built first")
        device = builder.build()
        if method == "blank_device":
            zones = kwargs.pop("zones", None)
            if zones is None:
                zones = sorted({n.zone_type for n in device.nodes.values() if n.zone_type})
            kwargs.pop("template", None)
            return Machine.blank_device(device, zones=zones, **kwargs), builder
        return Machine.from_device(device, **kwargs), builder

    if method in BUILD:
        if method == "DeviceBuilder":
            gen = args[0] if args else "explicit"
            return machine, DeviceBuilder(gen, **kwargs)
        if builder is None:
            raise EditError("no_builder", method, f"{method} needs a DeviceBuilder first")
        getattr(builder, method.split(".", 1)[1])(*args, **kwargs)
        return machine, builder

    if method in MUTATE:
        if machine is None:
            raise EditError("no_machine", method,
                            f"no geometry yet: {method} needs a Machine.blank(...) first")
        try:
            getattr(machine, method)(*args, **kwargs)
        except (ValueError, KeyError, TypeError) as exc:
            raise EditError(type(exc).__name__, method, str(exc)) from None
        return machine, builder

    raise EditError("unknown_method", method,
                    f"{method!r} is not an editable method "
                    f"(have: {', '.join(sorted(SEED | MUTATE | BUILD))})")


def apply_program(calls: Sequence[Mapping]):
    """Replay a whole command list from scratch.  Returns the `Machine`.

    Raises `EditError` with `index` set to the statement that failed, so the browser and
    the test agree on WHICH statement was refused and not merely that one was.
    """
    state = None
    for i, call in enumerate(calls):
        try:
            state = apply_call(state, call)
        except EditError as exc:
            exc.index = i
            raise
        except (ExpansionError, ValueError, KeyError, TypeError) as exc:
            raise EditError(type(exc).__name__, str(call.get("method", "")), str(exc), i) from None
    if state is None or state[0] is None:
        raise EditError("empty", "", "the command list declared no geometry", None)
    return state[0]
