#
# Copyright (c) 2023 TUM Department of Electrical and Computer Engineering.
#
# This file is part of Seal5.
# See https://github.com/tum-ei-eda/seal5.git for further info.
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
#
"""Settings module for seal5."""

import logging
import os
import re
import tempfile
from pathlib import Path
from dataclasses import dataclass, field, asdict, fields, replace
from typing import List, Union, Optional, Dict

import yaml
import dacite
from dacite import from_dict, Config

from seal5.types import PatchStage
from seal5.utils import parse_cond


def get_logger():
    from seal5.logging import Logger

    return Logger("settings")


DEFAULT_SETTINGS = {
    # "directory": ?,
    "name": "default",
    "logging": {
        "console": {
            "level": "INFO",
        },
        "file": {
            "level": "DEBUG",
            "rotate": True,
            "limit": 3,
        },
    },
    "git": {
        "author": "Seal5",
        "mail": "example@example.com",
        "prefix": "[Seal5]",
    },
    "patches": [
        {
            "name": "gitignore",
            "file": "gitignore.patch",
            "target": "llvm",
            "stage": 0,
            "comment": "Add .seal5 directory to .gitignore",
        },
    ],
    "filter": {
        "sets": {
            "keep": [],
            "drop": [],
        },
        "instructions": {
            "keep": [],
            "drop": [],
        },
        "aliases": {
            "keep": [],
            "drop": [],
        },
        "intrinsics": {
            "keep": [],
            "drop": [],
        },
        "opcodes": {
            "keep": [],
            "drop": [],
        },
        "encoding_sizes": {
            "keep": [],
            "drop": [],
        },
    },
    # "transform": {
    #     "passes": "*",
    # },
    "passes": {
        "skip": [],
        "only": [],
        "overrides": {},
    },
    "test": {
        "paths": [],
        # "paths": ["MC/RISCV", "CodeGen/RISCV"],
    },
    "llvm": {
        "state": {"version": "auto", "base_commit": "unknown", "supported_imm_types": []},
        "ninja": True,
        "ccache": {
            "enable": False,
            "executable": "auto",
            "directory": None,
        },
        "default_config": "release",
        "clone_depth": None,
        "configs": {
            "release": {
                "options": {
                    "CMAKE_BUILD_TYPE": "Release",
                    "LLVM_BUILD_TOOLS": True,
                    "LLVM_ENABLE_ASSERTIONS": False,
                    "LLVM_OPTIMIZED_TABLEGEN": True,
                    "LLVM_ENABLE_PROJECTS": ["clang", "lld", "lldb"],
                    "LLVM_TARGETS_TO_BUILD": ["RISCV"],
                },
            },
            "release_assertions": {
                "options": {
                    "CMAKE_BUILD_TYPE": "Release",
                    "LLVM_BUILD_TOOLS": True,
                    "LLVM_ENABLE_ASSERTIONS": True,
                    "LLVM_OPTIMIZED_TABLEGEN": True,
                    "LLVM_ENABLE_PROJECTS": ["clang", "lld", "lldb"],
                    "LLVM_TARGETS_TO_BUILD": ["RISCV"],
                },
            },
            "debug": {
                "options": {
                    "CMAKE_BUILD_TYPE": "Debug",
                    "LLVM_BUILD_TOOLS": True,
                    "LLVM_ENABLE_ASSERTIONS": True,
                    "LLVM_OPTIMIZED_TABLEGEN": True,
                    "LLVM_ENABLE_PROJECTS": ["clang", "lld", "lldb"],
                    "LLVM_TARGETS_TO_BUILD": ["RISCV"],
                },
            },
        },
    },
    "inputs": [],
    "models": {},
    # "groups": {
    #     "all": "*",
    # },
    "tools": {
        "pattern_gen": {
            "integrated": True,
            "clone_url": None,
            "ref": None,
            # "clone_depth": None,
            "clone_depth": 1,
            "sparse_checkout": False,
        },
    },
    "intrinsics": {},
}


ALLOWED_YAML_TYPES = (int, float, str, bool)


def check_supported_types(data):
    """Assert that now unsupported types are written into YAML file."""
    if isinstance(data, dict):
        for value in data.values():
            check_supported_types(value)
    elif isinstance(data, list):
        for x in data:
            check_supported_types(x)
    else:
        if data is not None:
            assert isinstance(data, ALLOWED_YAML_TYPES), f"Unsupported type: {type(data)}"


class YAMLSettings:  # TODO: make abstract
    """Generic YAMLSettings."""

    @classmethod
    def from_dict(cls, data: dict):
        """Convert dict into instance of YAMLSettings."""
        try:
            return from_dict(data_class=cls, data=data, config=Config(strict=True))
        except dacite.exceptions.UnexpectedDataError as err:
            logger = get_logger()
            logger.error("Unexpected key in Seal5Settings. Check for missmatch between Seal5 versions!")
            raise err

    @classmethod
    def from_yaml(cls, text: str):
        """Write settings to YAML file."""
        data = yaml.safe_load(text)
        return cls.from_dict(data)

    @classmethod
    def from_yaml_file(cls, path: Path):
        """Parse settings from YAML file."""
        with open(path, "r", encoding="utf-8") as file:
            data = yaml.safe_load(file)
        return cls.from_dict(data)

    def to_yaml(self):
        """Convert settings to YAML string."""
        data = asdict(self)
        check_supported_types(data)
        text = yaml.dump(data)
        return text

    def to_yaml_file(self, path: Path):
        """Write settings to YAML file."""
        text = self.to_yaml()
        path = Path(path)
        temporary = None
        try:
            # Parallel passes read this file in subprocesses. Publish a complete
            # snapshot with a same-directory rename instead of truncating it.
            with tempfile.NamedTemporaryFile(
                mode="w", encoding="utf-8", dir=path.parent, prefix=f".{path.name}.", delete=False
            ) as file:
                temporary = Path(file.name)
                file.write(text)
            os.replace(temporary, path)
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)

    def merge(self, other: "YAMLSettings", overwrite: bool = False, inplace: bool = False):
        """Merge two instances of YAMLSettings."""
        ret = None
        if not inplace:
            ret = replace(self)  # Make a copy of self
        for f1 in fields(other):
            k1 = f1.name
            v1 = getattr(other, k1)
            if v1 is None:
                continue
            t1 = type(v1)
            found = False
            for f2 in fields(self):
                k2 = f2.name
                v2 = getattr(self, k2)
                if k2 == k1:
                    found = True
                    if v2 is None:
                        if inplace:
                            setattr(self, k2, v1)
                        else:
                            setattr(ret, k2, v1)
                    else:
                        t2 = type(v2)
                        assert t1 is t2, "Type conflict"
                        if isinstance(v1, YAMLSettings):
                            v2.merge(v1, overwrite=overwrite, inplace=True)
                        elif isinstance(v1, dict):
                            if overwrite:
                                v2.clear()
                                v2.update(v1)
                            else:
                                for dict_key, dict_val in v1.items():
                                    if dict_key in v2:
                                        if isinstance(dict_val, YAMLSettings):
                                            assert isinstance(v2[dict_key], YAMLSettings)
                                            v2[dict_key].merge(dict_val, overwrite=overwrite, inplace=True)
                                        elif isinstance(dict_val, dict):
                                            v2[dict_key].update({**dict_val})
                                        else:
                                            v2[dict_key] = dict_val
                                    else:
                                        v2[dict_key] = dict_val
                        elif isinstance(v1, list):
                            if overwrite:
                                v2.clear()
                            new = [x for x in v1 if x not in v2]
                            v2.extend(new)
                        else:
                            assert isinstance(
                                v2, (int, float, str, bool, Path)
                            ), f"Unsupported field type for merge {t1}"
                            if inplace:
                                setattr(self, k1, v1)
                            else:
                                setattr(ret, k1, v1)
                    break
            assert found
        if not inplace:
            return ret

        # input("123")
        # if overwrite:
        #     ret.data.update(other.data)
        # else:
        #     # ret.data = utils.merge_dicts(ret.data, other.data)

    # @staticmethod
    # def from_yaml(text: str):
    #     data = yaml.safe_load(text)
    #     return Seal5Settings(data=data)

    # @staticmethod
    # def from_yaml_file(path: Path):
    #     with open(path, "r") as file:
    #         data = yaml.safe_load(file)
    #     return Seal5Settings(data=data)

    # # def __init__(self, data: dict = {}):
    # #     self.data: dict = data
    # #     assert self.validate()

    # def to_yaml(self):
    #     data = self.data
    #     text = yaml.dump(data)
    #     return text

    # def to_yaml_file(self, path: Path):
    #     text = self.to_yaml()
    #     with open(path, "w") as file:
    #         file.write(text)

    # def validate(self):
    #     # TODO
    #     return True

    # def merge(self, other: "YAMLSettings", overwrite: bool = False):
    #     # TODO:
    #     if overwrite:
    #         self.data.update(other.data)
    #     else:
    #         self.data = utils.merge_dicts(self.data, other.data)


@dataclass
class TestSettings(YAMLSettings):
    """Seal5 test settings."""

    paths: Optional[List[Union[Path, str]]] = None


@dataclass
class GitSettings(YAMLSettings):
    """Seal5 git settings."""

    author: str = "Seal5"
    mail: str = "example@example.com"
    prefix: Optional[str] = "[Seal5]"


@dataclass
class PatchSettings(YAMLSettings):
    """Seal5 patch settings."""

    name: str
    target: Optional[str] = None
    stage: Optional[Union[PatchStage, int]] = None  # TODO: default to 0? Allow int with union?
    comment: Optional["str"] = None
    file: Optional[Union[Path, str]] = None
    index: Optional[Union[Path, str]] = None
    # _file: Optional[Union[Path, str]] = field(init=False, repr=False)
    enable: bool = True
    weak: bool = False  # Default patch than can be overriden
    generated: bool = False
    applied: bool = False
    applied_commit: Optional[str] = None
    provenance: Optional[dict] = None
    onlyif: Optional[str] = None
    # high priority (p=100) patches will be applied before lower priority ones (p=10)
    priority: Optional[float] = None

    def get_priority(self):
        prio = self.priority
        if prio is None:
            return 10
        assert isinstance(prio, (float, int))
        return prio

    def check_enabled(self, settings: YAMLSettings):
        if self.onlyif is not None:
            if isinstance(self.onlyif, str):
                res = parse_cond(self.onlyif, settings)
            elif isinstance(self.onlyif, int):
                res = bool(res)
            assert isinstance(res, bool)
            return res
        return self.enable

    # @property
    # def file(self) -> Path:
    #     return self._file

    # @file.setter
    # def file(self, value: Optional[Union[Path, str]]):
    #     self._file = value


# @dataclass
# class TransformSettings(YAMLSettings):
#     pass


# @dataclass
# class PassesSetting(YAMLSettings):
#     """Seal5 model-specific passes settings."""
#
#     skip: Optional[List[str]] = None
#     only: Optional[List[str]] = None
#     overrides: Optional[dict] = None
#
#
# @dataclass
# class PassesSettings(YAMLSettings):
#     """Seal5 passes settings."""
#
#     defaults: Optional[PassesSetting] = None
#     per_model: Optional[Dict[str, PassesSetting]] = None


@dataclass
class PassesSettings(YAMLSettings):
    """Seal5 model-specific passes settings."""

    skip: Optional[List[str]] = None
    only: Optional[List[str]] = None
    overrides: Optional[dict] = None


@dataclass
class ConsoleLoggingSettings(YAMLSettings):
    """Seal5 console logging settings."""

    level: Union[int, str] = logging.INFO


@dataclass
class FileLoggingSettings(YAMLSettings):
    """Seal5 file logging settings."""

    level: Union[int, str] = logging.INFO
    limit: Optional[int] = None  # TODO: implement
    rotate: bool = False  # TODO: implement
    filename: str = "seal5.log"


@dataclass
class LoggingSettings(YAMLSettings):
    """Seal5 logging settings."""

    console: ConsoleLoggingSettings
    file: FileLoggingSettings
    progress: Optional[str] = None  # None/"none" (default), "tqdm" or "rich" (mutually exclusive)

    def __post_init__(self):
        if self.progress is not None and self.progress not in ("none", "tqdm", "rich"):
            raise ValueError(f"Invalid progress mode: {self.progress} (expected none, tqdm or rich)")


@dataclass
class FilterSetting(YAMLSettings):
    """Seal5 set/instr/alias/instrinsic/opcode/enc-specific filter settings."""

    keep: List[Union[str, int]] = field(default_factory=list)
    drop: List[Union[str, int]] = field(default_factory=list)


@dataclass
class FilterSettings(YAMLSettings):
    """Seal5 filter settings."""

    sets: Optional[FilterSetting] = None
    instructions: Optional[FilterSetting] = None
    aliases: Optional[FilterSetting] = None
    intrinsics: Optional[FilterSetting] = None
    opcodes: Optional[FilterSetting] = None
    encoding_sizes: Optional[FilterSetting] = None
    # TODO: functions


@dataclass
class LLVMVersion(YAMLSettings):
    """Seal5 llvm version settings."""

    major: Optional[int] = None
    minor: Optional[int] = None
    patch: Optional[int] = None
    rc: Optional[int] = None

    @property
    def triple(self):
        return (self.major, self.minor, self.patch)


@dataclass
class LLVMState(YAMLSettings):
    """Seal5 llvm state settings."""

    base_commit: Optional[str] = None
    version: Optional[Union[str, LLVMVersion]] = None
    supported_imm_types: Optional[List[str]] = None


@dataclass
class LLVMConfig(YAMLSettings):
    """Seal5 llvm config settings."""

    options: dict = field(default_factory=dict)


@dataclass
class CcacheSettings(YAMLSettings):
    """Seal5 ccache settings."""

    enable: Optional[bool] = None
    executable: Optional[str] = None
    directory: Optional[str] = None


@dataclass
class LLVMSettings(YAMLSettings):
    """Seal5 llvm settings."""

    ninja: Optional[bool] = None
    ccache: Optional[CcacheSettings] = None
    clone_depth: Optional[int] = None
    default_config: Optional[str] = None
    configs: Optional[Dict[str, LLVMConfig]] = None
    state: Optional[LLVMState] = None


@dataclass
class RISCVLegalizerSetting(YAMLSettings):
    """Seal5 riscv legalizer single settings."""

    name: Optional[Union[str, List[str]]] = None
    types: Optional[Union[str, List[str]]] = None
    onlyif: Optional[Union[str, List[str]]] = None
    action: str = "legal"
    xlen: Optional[int] = None
    gisel_min_scalar: bool = False
    canonicalize_rotates: bool = False


@dataclass
class RISCVLegalizerSettings(YAMLSettings):
    """Seal5 riscv legalizer settings."""

    ops: Optional[List[RISCVLegalizerSetting]] = None


@dataclass
class LLVMOperationSetting(YAMLSettings):
    """Explicit semantic contract between an instruction and a standard operation."""

    operation: str
    type: str
    instruction: str
    set_name: str
    selectors: List[str] = field(default_factory=lambda: ["dagisel", "gisel"])
    lanes: Optional[int] = None
    lane_width: Optional[int] = None
    signedness: Optional[List[str]] = None
    operands: Optional[List[str]] = None
    accumulating_instruction: Optional[str] = None
    accumulator: Optional[str] = None
    vectorize: bool = False


@dataclass
class PostIncrementMemorySetting(YAMLSettings):
    """Explicit RV32 scalar memory/writeback contract for SelectionDAG."""

    instruction: str
    set_name: str
    kind: str  # load or store
    memory_bits: int
    value: str
    base: str
    writeback: str
    offset: str
    offset_kind: str  # simm12 or register
    extension: str = "none"  # none, sign, zero (loads only)


@dataclass
class PackedLaneInstructionSetting(YAMLSettings):
    """Low bits of named GPR inputs write the specified packed lanes."""

    instruction: str
    operands: Dict[str, int]
    preserve: Optional[str] = None
    index: Optional[str] = None


@dataclass
class PackedLanesSetting(YAMLSettings):
    """Explicit packed construction and constant-index insertion contracts."""

    set_name: str
    lanes: int
    lane_width: int
    build: Optional[List[PackedLaneInstructionSetting]] = None
    insert: Optional[PackedLaneInstructionSetting] = None


@dataclass
class RISCVSettings(YAMLSettings):
    """Seal5 riscv settings."""

    xlen: Optional[int] = None
    features: Optional[List[str]] = None
    # Used for  baseline extensions, tune and legalizer + pattern gen
    # default: zicsr,m,(32/64bit),fast-unaligned-access
    # others: zmmul,a,f,d,zfh,zfinx,zdinx,c,zba,zbb,zbc,zbs,zca,zcb,zcd
    #   zcmp,zce,e,no-optimized-zero-stride-load,no-default-unroll,...
    transform_info: Optional[Dict[str, Optional[Union[bool, int]]]] = None
    # options: see ttiimpl_notes.txt
    # TODO: processor/pipeline/mcpu/tune -> ProcessorSettings
    legalization: Optional[Dict[str, RISCVLegalizerSettings]] = None
    operations: Optional[List[LLVMOperationSetting]] = None
    post_increment_memory: Optional[List[PostIncrementMemorySetting]] = None
    packed_lanes: Optional[List[PackedLanesSetting]] = None


@dataclass
class CustomRegisterSettings(YAMLSettings):
    """Representation of extension-local CoreDSL registers in LLVM."""

    mode: str
    state_register: Optional[str] = None

    def __post_init__(self):
        if self.mode not in ("implicit", "explicit", "state"):
            raise ValueError("custom_registers.mode must be implicit, explicit or state")
        if self.state_register is not None:
            if self.mode != "state":
                raise ValueError("custom_registers.state_register requires state mode")
            if not re.fullmatch(r"[A-Za-z_][A-Za-z_0-9]*", self.state_register):
                raise ValueError("Invalid custom_registers.state_register identifier")


@dataclass
class ExtensionsSettings(YAMLSettings):
    """Seal5 extensions settings."""

    # name: Optional[str] = None
    feature: Optional[str] = None
    predicate: Optional[str] = None
    arch: Optional[str] = None
    version: Optional[str] = None
    experimental: Optional[bool] = None
    vendor: Optional[bool] = None
    description: Optional[str] = None
    requires: Optional[List[str]] = None
    parent: Optional[str] = None
    max_parent: Optional[str] = None
    backend_features: Optional[List[str]] = None  # Non-ISA TableGen feature dependencies
    instructions: Optional[List[str]] = None
    riscv: Optional[RISCVSettings] = None
    passes: Optional[PassesSettings] = None
    required_imm_types: Optional[List[str]] = None
    enc_sizes: Optional[List[int]] = None
    custom_registers: Optional[CustomRegisterSettings] = None
    # patches

    def get_decoder_namespace(self, name: Optional[str] = None):
        if self.max_parent is not None:
            return self.max_parent
        else:
            return name

    def get_version(self):
        """Get extension version."""
        if self.version:
            return self.version
        return "1.0"

    def get_description(self, name: Optional[str] = None):
        """Get extension description."""
        if self.description is None:
            if name:
                description = name
            else:
                description = "RISC-V"
            description += " Extension"
            return description
        return self.description

    def get_arch(self, name: Optional[str] = None):
        """Get extension arch."""
        arch = self.arch
        if arch is None:
            feature = self.get_feature(name=name)
            assert feature is not None
            arch = feature.lower()
            assert len(arch) > 1
            if arch[0] != "x":
                arch = f"x{arch}"
            # if self.experimental:
            #     arch = "experimental-" + arch
        assert arch[0] in ["z", "x"], "Arch needs to be start with z/x"
        return arch

    def get_attr(self, name: Optional[str] = None):
        """Get extension attr."""
        attr = self.get_arch(name)
        if self.experimental:
            attr = "experimental-" + attr
        return attr

    def get_feature(self, name: Optional[str] = None):
        """Get extension feature."""
        if self.feature is None:
            assert name is not None
            feature = name.replace("_", "")
            assert len(feature) > 1
            if feature.lower()[0] != "x":
                feature = f"X{feature}"
            return feature
        return self.feature

    def get_predicate(self, name: Optional[str] = None, with_has: bool = False):
        """Get extension predicate."""
        if self.predicate is None:
            feature = self.get_feature(name=name)
            assert feature is not None
            if self.vendor:
                prefix = "Vendor"
            else:
                prefix = "StdExt"
            if with_has:
                prefix = "Has" + prefix
            return prefix + feature
        if with_has:
            assert "has" in self.predicate.lower()
        return self.predicate


@dataclass
class ModelSettings(YAMLSettings):
    """Seal5 model settings."""

    extensions: Optional[Dict[str, ExtensionsSettings]] = None
    riscv: Optional[RISCVSettings] = None
    passes: Optional[PassesSettings] = None


@dataclass
class PatternGenSettings(YAMLSettings):
    """Seal5 pattern-gen settings."""

    integrated: Optional[bool] = None
    clone_url: Optional[str] = None
    ref: Optional[str] = None
    clone_depth: Optional[int] = None
    sparse_checkout: Optional[bool] = None


@dataclass
class ToolsSettings(YAMLSettings):
    """Seal5 tools settings."""

    pattern_gen: Optional[PatternGenSettings] = None


@dataclass
class IntrinsicArg(YAMLSettings):
    arg_name: str
    arg_type: str
    immediate: bool = False
    signed: bool = False


@dataclass
class IntrinsicDefn(YAMLSettings):
    instr_name: str
    intrinsic_name: str
    set_name: Optional[str] = None
    ret_type: Optional[str] = None
    ret_signed: Optional[bool] = None
    args: Optional[List[IntrinsicArg]] = None
    has_side_effects: bool = False
    state_register: Optional[str] = None


@dataclass
class IntrinsicsSettings(YAMLSettings):
    intrinsics: Optional[List[IntrinsicDefn]] = None


@dataclass
class SchedulingResource(YAMLSettings):
    name: str
    units: int = 1
    buffer_size: int = 0


@dataclass
class SchedulingClass(YAMLSettings):
    name: str
    matches: List[str]
    response_latency: int
    state_latency: int
    resource_cycles: Dict[str, int]
    exclude: List[str] = field(default_factory=list)
    cpu_blocking: bool = False
    result_latency: Optional[int] = None
    resource_acquire_cycles: Dict[str, int] = field(default_factory=dict)


@dataclass
class SchedulingCPUWrite(YAMLSettings):
    name: str
    latency: int
    resource_cycles: Optional[Dict[str, int]] = None
    resource_acquire_cycles: Dict[str, int] = field(default_factory=dict)


@dataclass
class SchedulingCPU(YAMLSettings):
    writes: List[SchedulingCPUWrite] = field(default_factory=list)
    resources: List[SchedulingResource] = field(default_factory=list)
    read_advances: Dict[str, int] = field(default_factory=dict)
    provenance: Dict[str, str] = field(default_factory=dict)


@dataclass
class SchedulingProfile(YAMLSettings):
    name: str
    tune: str
    classes: List[SchedulingClass] = field(default_factory=list)
    cpu: Optional[SchedulingCPU] = None
    cpu_only: bool = False
    provenance: Dict[str, str] = field(default_factory=dict)
    enable_intervals: bool = False
    disable_memory_clustering: bool = False


@dataclass
class SchedulingSettings(YAMLSettings):
    schema_version: int = 1
    enabled: bool = True
    baseline: str = "rocket"
    namespace: str = "Seal5Custom"
    resources: List[SchedulingResource] = field(default_factory=list)
    profiles: List[SchedulingProfile] = field(default_factory=list)
    post_ra: bool = True
    register_only: bool = False


@dataclass
class InstructionAliasSettings(YAMLSettings):
    set_name: str
    target: str
    mnemonic: str
    operands: List[str]
    fixed: Dict[str, int] = field(default_factory=dict)
    emit_priority: int = 1


@dataclass
class MnemonicAliasSettings(YAMLSettings):
    set_name: str
    target: str
    mnemonic: str


@dataclass
class AssemblySettings(YAMLSettings):
    instruction_aliases: List[InstructionAliasSettings] = field(default_factory=list)
    mnemonic_aliases: List[MnemonicAliasSettings] = field(default_factory=list)


@dataclass
class SourceMetricsSettings(YAMLSettings):
    """Accounting exclusions; these never modify the compiler or build targets."""

    exclude_generator_infrastructure: bool = True
    exclude_patches: List[str] = field(default_factory=list)
    exclude_paths: List[str] = field(default_factory=list)


@dataclass
class Seal5Settings(YAMLSettings):
    """Seal5 settings."""

    directory: Optional[str] = None
    name: Optional[str] = None
    meta_dir: Optional[str] = None
    build_dir: Optional[str] = None
    logging: Optional[LoggingSettings] = None
    filter: Optional[FilterSettings] = None
    llvm: Optional[LLVMSettings] = None
    git: Optional[GitSettings] = None
    patches: Optional[List[PatchSettings]] = None
    # transform: Optional[TransformSettings] = None  # TODO: make list?
    passes: Optional[PassesSettings] = None  # TODO: make list?
    test: Optional[TestSettings] = None
    models: Optional[Dict[str, ModelSettings]] = None
    # groups: Optional[GroupsSettings] = None  # TODO: make list?
    inputs: Optional[List[str]] = None
    riscv: Optional[RISCVSettings] = None
    tools: Optional[ToolsSettings] = None
    metrics: list = field(default_factory=list)
    intrinsics: Optional[IntrinsicsSettings] = None
    assembly: Optional[AssemblySettings] = None
    lookup_paths: Optional[List[str]] = None
    scheduling: Optional[SchedulingSettings] = None
    source_metrics: SourceMetricsSettings = field(default_factory=SourceMetricsSettings)

    def reset(self):
        """Reset Seal5 seetings."""
        self.models = {}
        self.patches = []
        self.name = "default"
        self.inputs = []
        self.metrics = []
        self.test = TestSettings(paths=[])
        self.filter = FilterSettings(
            sets=FilterSetting(keep=[], drop=[]),
            instructions=FilterSetting(keep=[], drop=[]),
            aliases=FilterSetting(keep=[], drop=[]),
            intrinsics=FilterSetting(keep=[], drop=[]),
            opcodes=FilterSetting(keep=[], drop=[]),
            encoding_sizes=FilterSetting(keep=[], drop=[]),
        )
        self.passes = PassesSettings(
            skip=[],
            only=[],
            overrides={},
        )
        self.riscv = RISCVSettings(
            xlen=None,
            features=None,
            transform_info=None,
            legalization=None,
        )
        self.intrinsics = IntrinsicsSettings()
        self.scheduling = None
        self.source_metrics = SourceMetricsSettings()
        self.assembly = AssemblySettings()
        self.lookup_paths = []

    def save(self, dest: Optional[Path] = None):
        """Save Seal5 settings to file."""
        if dest is None:
            dest = self.settings_file
        self.to_yaml_file(dest)

    def add_patch(self, patch_settings: PatchSettings, force: bool = False):
        """Add a patch, retaining explicit settings over weak defaults."""
        from seal5.patch_provenance import capture

        capture(self, patch_settings)
        for index, existing in enumerate(self.patches):
            if existing.name != patch_settings.name:
                continue
            logger = get_logger()
            if not existing.weak and patch_settings.weak and not force:
                logger.info("Skipping weak patch '%s'", existing.name)
                return
            if existing.weak or force:
                self.patches[index] = patch_settings
                logger.info("Overriding patch '%s'", existing.name)
                return
            raise RuntimeError(
                f"Duplicate patch '{existing.name}'. Either use force=True, clean patches or rename patch."
            )
        self.patches.append(patch_settings)

    @property
    def model_names(self):
        """Seal5 model_names getter."""
        return [Path(path).stem for path in self.inputs]

    @property
    def _meta_dir(self):
        """Seal5 _meta_dir getter."""
        return Path(self.meta_dir)

    @property
    def settings_file(self):
        """Seal5 settings_file getter."""
        return self._meta_dir / "settings.yml"

    @property
    def source_dir(self):
        """LLVM source directory as a path, including for patch conditions."""
        return Path(self.directory)

    @property
    def deps_dir(self):
        """Seal5 deps_dir getter."""
        return self._meta_dir / "deps"

    @property
    def _build_dir(self):
        """Seal5 build_dir getter."""
        if self.build_dir is None:
            return self._meta_dir / "build"
        return Path(self.build_dir)

    def get_llvm_build_dir(self, config: Optional[str] = None, fallback: bool = True, check: bool = False):
        """Resolve the requested config, allowing discovery only for an implicit default."""
        use_default = config is None
        if use_default:
            assert self.llvm is not None
            config = self.llvm.default_config

        assert config is not None, "Could not resolve LLVM build dir"

        llvm_build_dir = self._build_dir / config

        if not llvm_build_dir.is_dir():
            assert fallback, f"LLVM build dir {llvm_build_dir} does not exist and fallback is disabled."
            if use_default and self._build_dir.is_dir():
                candidates = (path for path in self._build_dir.iterdir() if path.is_dir() and any(path.iterdir()))
                llvm_build_dir = next(candidates, llvm_build_dir)
        if check:
            assert llvm_build_dir.is_dir(), f"LLVM build dir does not exist: {llvm_build_dir}"
        return llvm_build_dir

    @property
    def install_dir(self):
        """Seal5 install_dir getter."""
        return self._meta_dir / "install"

    @property
    def logs_dir(self):
        """Seal5 logs_dir getter."""
        return self._meta_dir / "logs"

    @property
    def models_dir(self):
        """Seal5 models_dir getter."""
        return self._meta_dir / "models"

    @property
    def inputs_dir(self):
        """Seal5 inputs_dir getter."""
        return self._meta_dir / "inputs"

    @property
    def temp_dir(self):
        """Seal5 temp_dir getter."""
        return self._meta_dir / "temp"

    @property
    def gen_dir(self):
        """Seal5 gen_dir getter."""
        return self._meta_dir / "gen"

    @property
    def tests_dir(self):
        """Seal5 tests_dir getter."""
        return self._meta_dir / "tests"

    @property
    def patches_dir(self):  # TODO: maybe merge with gen_dir
        """Seal5 patches_dir getter."""
        return self._meta_dir / "patches"

    @property
    def cache_dir(self):
        """Seal5 cache_dir getter."""
        return self._meta_dir / "cache"

    @property
    def log_file_path(self):
        """Seal5 log_file_path getter."""
        return self.logs_dir / "seal5.log"

    def get_extra_includes(self):
        if self.lookup_paths is None:
            return []
        assert isinstance(self.lookup_paths, list)
        return self.lookup_paths


#  TODO: implement Seal5Settings.validate()
