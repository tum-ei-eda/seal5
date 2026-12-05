# SPDX-License-Identifier: Apache-2.0
"""Opt-in, read-only extension settings backed by the model's canonical YAML tree.

Views are transient accessors. Instruction sets persist only the root reference
and model key, so normal pickle memoization retains one shared settings tree.
"""

from collections.abc import Mapping, Sequence
from copy import deepcopy
from dataclasses import fields, is_dataclass

from seal5.settings import ExtensionsSettings, default_extension_feature


def settings_from_attributes(set_def):
    """Interpret the existing source annotations without copying YAML subtrees."""
    from seal5.model import Seal5InstSetAttribute

    attrs = getattr(set_def, "attributes", {})
    values = {}
    for attr, name in (
        (Seal5InstSetAttribute.FEATURE, "feature"),
        (Seal5InstSetAttribute.ARCH, "arch"),
        (Seal5InstSetAttribute.VER, "version"),
        (Seal5InstSetAttribute.VERSION, "version"),
    ):
        if attr in attrs:
            value = attrs[attr]
            if not isinstance(value, str) or not value:
                raise ValueError(f"{set_def.name}: {attr.name.lower()} requires a value")
            if name in values:
                raise ValueError(f"{set_def.name}: specify only one of ver and version")
            values[name] = value
    if Seal5InstSetAttribute.EXPERIMENTAL in attrs:
        value = attrs[Seal5InstSetAttribute.EXPERIMENTAL]
        if value not in (None, "true", "false"):
            raise ValueError(f"{set_def.name}: experimental must be a flag, true, or false")
        values["experimental"] = value != "false"
    return values


class _ReadOnly:
    __slots__ = ()

    def __setattr__(self, name, value):
        raise AttributeError("Settings views are read-only; update the canonical settings tree")

    def __reduce_ex__(self, protocol):
        raise TypeError("Settings views are transient; serialize the model/root binding or materialize explicitly")


class _MappingView(_ReadOnly, Mapping):
    __slots__ = ("_resolve",)

    def __init__(self, resolve):
        object.__setattr__(self, "_resolve", resolve)

    def __getitem__(self, key):
        return _readonly(lambda: self._resolve()[key])

    def __iter__(self):
        return iter(self._resolve())

    def __len__(self):
        return len(self._resolve())


class _SequenceView(_ReadOnly, Sequence):
    __slots__ = ("_resolve",)

    def __init__(self, resolve):
        object.__setattr__(self, "_resolve", resolve)

    def __getitem__(self, index):
        if isinstance(index, slice):
            return tuple(self[i] for i in range(*index.indices(len(self))))
        return _readonly(lambda: self._resolve()[index])

    def __len__(self):
        return len(self._resolve())

    def __eq__(self, other):
        if not isinstance(other, Sequence):
            return NotImplemented
        return list(self) == list(other)


class _DataclassView(_ReadOnly):
    __slots__ = ("_resolve", "_defaults")

    def __init__(self, resolve, defaults=None):
        object.__setattr__(self, "_resolve", resolve)
        object.__setattr__(self, "_defaults", defaults or {})

    def __getattr__(self, name):
        value = self._resolve()
        if value is None:
            raise LookupError("The referenced configuration node no longer exists")
        if name not in {item.name for item in fields(value)}:
            raise AttributeError(name)

        def resolve():
            configured = getattr(self._resolve(), name)
            if configured is None and name in self._defaults:
                return self._defaults[name]()
            return configured

        return _readonly(resolve)

    def materialize(self):
        value = self._resolve()
        if value is None:
            raise LookupError("The referenced configuration node no longer exists")
        return type(value)(**{item.name: _snapshot(getattr(self, item.name)) for item in fields(value)})


def _readonly(resolve):
    value = resolve()
    if is_dataclass(value):
        return _DataclassView(resolve)
    if isinstance(value, Mapping):
        return _MappingView(resolve)
    if isinstance(value, (list, tuple)):
        return _SequenceView(resolve)
    return value


def _snapshot(value):
    if isinstance(value, (ExtensionSettingsView, _DataclassView)):
        return value.materialize()
    if isinstance(value, _MappingView):
        return {key: _snapshot(item) for key, item in value.items()}
    if isinstance(value, _SequenceView):
        return [_snapshot(item) for item in value]
    return deepcopy(value)


def materialize_settings(value):
    """Adapt a view at an existing dataclass merge boundary; legacy inputs pass through."""
    if isinstance(value, (ExtensionSettingsView, _DataclassView)):
        return value.materialize()
    return value


class ExtensionSettingsView(_ReadOnly):
    """YAML extension values override source attributes; unset values retain defaults.

    This PoC deliberately preserves extension-local lookup semantics. Global/model
    RISC-V defaults remain resolved by existing backend logic, not by a new merge
    policy hidden inside this view. Replacing nested canonical nodes is supported.
    """

    __slots__ = ("_root", "_model_key", "_set")
    _fields = frozenset(item.name for item in fields(ExtensionsSettings))

    def __init__(self, root, model_key, set_def):
        object.__setattr__(self, "_root", root)
        object.__setattr__(self, "_model_key", model_key)
        object.__setattr__(self, "_set", set_def)

    def _configured(self):
        model = (self._root.models or {}).get(self._model_key)
        return (model.extensions or {}).get(self._set.name) if model is not None else None

    def _value(self, name):
        configured = self._configured()
        value = getattr(configured, name) if configured is not None else None
        if value is None:
            value = settings_from_attributes(self._set).get(name)
        if value is None and name == "feature":
            value = default_extension_feature(self._set.name)
        return value

    def __getattr__(self, name):
        if name not in self._fields:
            raise AttributeError(name)

        def resolve():
            return self._value(name)

        if name == "riscv" and resolve() is not None:
            defaults = {"xlen": lambda: self._set.xlen} if self._set.instructions else {}
            return _DataclassView(resolve, defaults)
        return _readonly(resolve)

    def get_decoder_namespace(self, name=None):
        return ExtensionsSettings.get_decoder_namespace(self, name)

    def get_version(self):
        return ExtensionsSettings.get_version(self)

    def get_description(self, name=None):
        return ExtensionsSettings.get_description(self, name)

    def get_arch(self, name=None):
        return ExtensionsSettings.get_arch(self, name or self._set.name)

    def get_attr(self, name=None):
        return ExtensionsSettings.get_attr(self, name or self._set.name)

    def get_feature(self, name=None):
        return ExtensionsSettings.get_feature(self, name or self._set.name)

    def get_predicate(self, name=None, with_has=False):
        return ExtensionsSettings.get_predicate(self, name or self._set.name, with_has)

    def materialize(self):
        """Return an independent mutable dataclass snapshot when explicitly requested."""
        return ExtensionsSettings(**{name: _snapshot(getattr(self, name)) for name in self._fields})

    def __repr__(self):
        return f"ExtensionSettingsView(model={self._model_key!r}, set={self._set.name!r})"
