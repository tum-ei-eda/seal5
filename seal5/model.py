# SPDX-License-Identifier: Apache-2.0
#
# This file is part of the M2-ISA-R project: https://github.com/tum-ei-eda/M2-ISA-R
#
# Copyright (C) 2022
# Chair of Electrical Design Automation
# Technical University of Munich
"""Define Seal5 instruction sets, instructions, registers, operands, and attributes."""

import re
import inspect
from dataclasses import dataclass, field as dataclass_field
from enum import IntEnum, Enum, auto
from typing import Dict, List, Optional, Union

from m2isar.metamodel.arch import (
    InstructionSet,
    Instruction,
    Parameter,
    Memory,
    Alias,
    Register,
    RegisterBank,
    Function,
    BaseNode,
    BitField,
    BitVal,
    # DataType,
    SizedRefOrConst,
)
from m2isar.metamodel.attribute_info import (
    InstrAttribute,
    # MemoryAttribute,
    RegisterAttribute,
)
from m2isar.metamodel.type_info import TypeKind
from m2isar.metamodel.type_info import PrimitiveType, BitFieldType, FloatType, ArrayType, PointerType, FunctionType
from m2isar.metamodel.behav import Operation, BinaryOperation, Operator, NamedReference, Literal, SliceOperation
from m2isar.metamodel.code_info import FunctionInfo
from m2isar.metamodel import M2Model

from seal5.settings import Seal5Settings, ExtensionsSettings


class Seal5InstructionSet(InstructionSet):
    """TODO."""

    def __init__(
        self,
        name: str,
        extension: "list[str]",
        parameters: "dict[str, Parameter]",
        memories: "dict[str, Memory]",
        memory_aliases: "dict[str, Alias]",
        register_banks: "dict[str, Union[RegisterBank, Register]]",
        register_aliases: "dict[str, Alias]",
        functions: "dict[str, Function]",
        instructions: "dict[tuple[int, int], Instruction]",
        intrinsics: "dict[str, Seal5Intrinsic]",
        constraints: "dict[str, Seal5Constraint]",
        aliases: "dict[str, Seal5Alias]",
        registers: "dict[str, Seal5Register]",
        register_groups: "dict[str, Seal5RegisterGroup]",
    ):
        extra = {}
        if "unencoded_instructions" in inspect.signature(InstructionSet).parameters:
            extra["unencoded_instructions"] = {}
        super().__init__(
            name,
            extension,
            parameters,
            memories,
            memory_aliases,
            register_banks,
            register_aliases,
            functions,
            instructions,
            **extra,
        )

        self.intrinsics = intrinsics
        self.constraints = constraints
        self.aliases = aliases
        self.registers = registers
        self.register_groups = register_groups
        self.settings: ExtensionsSettings = None
        self._xlen = None
        self._flen = None

    @property
    def xlen(self):
        if self._xlen is None:
            for reg_name, reg_def in self.register_banks.items():
                if reg_name == "X" or RegisterAttribute.IS_MAIN_REG in reg_def.attributes:
                    self._xlen = (
                        reg_def.ty.element_type.size if hasattr(reg_def.ty, "element_type") else reg_def.ty.size
                    )
                    break
        assert self._xlen is not None, "Could not determine XLEN"
        return self._xlen

    @property
    def flen(self):
        if self._flen is None:
            for reg_name, reg_def in self.register_banks.items():
                if reg_name == "F" or RegisterAttribute.IS_FLOAT_REG in reg_def.attributes:
                    self._flen = (
                        reg_def.ty.element_type.size if hasattr(reg_def.ty, "element_type") else reg_def.ty.size
                    )
                    break
        assert self._flen is not None, "Could not determine FLEN"
        return self._flen


class Seal5RegisterClass(IntEnum):
    GPR = 0
    FPR = 1
    CSR = 2
    CUSTOM = 3
    UNKNOWN = 4
    GPRC = 5
    GPRPair = 6
    # TODO: use auto()
    # TODO: GPRv2, GPRv4 // GPR32V2, GPR32V4


class Seal5Register:
    def __init__(self, name: str, size: int, width: int, signed: bool, is_const: bool, reg_class: Seal5RegisterClass):
        self.name = name
        self.size = size
        self.width = width
        self.signed = signed  # TODO: use
        self.is_const = is_const
        self.reg_class = reg_class
        # TODO: attributes

    def __repr__(self):
        return (
            f"{type(self)}({self.name}, size={self.size}, "
            f"width={self.width}, signed={self.signed}, is_const={self.is_const}"
            f"reg_class={self.reg_class})"
        )


class Seal5RegisterGroup:
    def __init__(
        self,
        names: List[str],
        reg_size: int,
        reg_width: int,
        reg_signed: bool,
        reg_is_const: bool,
        reg_class: Seal5RegisterClass,
    ):
        self.names = names
        self.reg_size = reg_size
        self.reg_width = reg_width
        self.reg_signed = reg_signed  # TODO: use
        self.reg_is_const = reg_is_const
        # TODO: drop reg-specifics?
        self.reg_class = reg_class

    def __repr__(self):
        return (
            f"{type(self)}({self.names}, size={self.size}, reg_size={self.reg_size}, reg_width={self.reg_width}, "
            f"reg_signed={self.reg_signed}, reg_is_const={self.reg_is_const}, reg_class={self.reg_class})"
        )

    @property
    def registers(self):
        return [
            Seal5Register(
                name,
                size=self.reg_size,
                width=self.reg_width,
                signed=self.reg_signed,
                is_const=self.reg_is_const,
                reg_class=self.reg_class,
            )
            for name in self.names
        ]

    @property
    def size(self):
        return len(self.names)

    def __len__(self):
        return self.size

    # TODO: allow indexing i.e. via group[12]


class Seal5Intrinsic:
    pass


class Seal5Constraint:
    stmts: List[BaseNode]
    description: Optional[str] = None

    def __init__(self, stmts, description=None):
        self.stmts = stmts
        self.description = description


@dataclass
class Seal5Alias:
    """An assembly spelling of a canonical instruction, with no new encoding."""

    target: str
    mnemonic: str
    operands: List[str] = dataclass_field(default_factory=list)
    fixed: Dict[str, int] = dataclass_field(default_factory=dict)
    emit_priority: int = 1
    mnemonic_only: bool = False


class Seal5InstSetAttribute(Enum):
    KEEP = auto()
    DROP = auto()
    FEATURE = auto()
    ARCH = auto()
    VER = auto()
    VERSION = auto()
    EXPERIMENTAL = auto()


class Seal5InstrAttribute(Enum):
    HAS_SIDE_EFFECTS = auto()
    MAY_LOAD = auto()
    MAY_STORE = auto()
    IS_TERMINATOR = auto()
    IS_BRANCH = auto()
    COMPRESSED = auto()
    USES = auto()
    DEFS = auto()
    SKIP_PATTERN_GEN = auto()
    LLVM_INSTR = auto()
    HAS_CALL = auto()
    HAS_LOOP = auto()
    AUTO_UNROLL_LOOP = auto()
    OPCODE = auto()
    OPCODE_NAME = auto()
    FUNCT3 = auto()
    FUNCT7 = auto()
    ENC_FORMAT = auto()
    ENC_PATTERN = auto()
    ENC_MASK = auto()
    ENC_MATCH = auto()
    AUTO_UNROLL_IMM = auto()
    AUTO_INTRIN = auto()
    KEEP = auto()
    DROP = auto()


class Seal5FunctionAttribute(Enum):
    INLINE = auto()


class Seal5OperandAttribute(Enum):
    IN = auto()  # or: READ (R)
    OUT = auto()  # or: WRITE (W)
    INOUT = auto()  # or: READWRITE (RW)
    UNUSED = auto()
    # LANES = auto()
    IS_REG = auto()
    IS_IMM = auto()
    TYPE = auto()
    REG_CLASS = auto()
    REG_TYPE = auto()
    LLVM_TYPE = auto()
    IS_IMM_LEAF = auto()
    IS_UNROLL_IMM = auto()
    IS_BRANCH_OFFS = auto()


class Seal5DataType(Enum):
    pass


# class Seal5OperandClass(Enum):
#     UNKNOWN = auto()
#     REG = auto()
#     IMM = auto()


class DataType(Enum):
    NONE = auto()
    U = auto()
    S = auto()
    F = auto()
    D = auto()
    Q = auto()
    B = auto()


KIND2DATATYPE = {
    TypeKind.NONE: DataType.NONE,
    TypeKind.UINT: DataType.U,
    TypeKind.INT: DataType.S,
    TypeKind.FLOAT: DataType.F,
}


class Seal5Type:
    datatype: Union[DataType, Seal5DataType] = DataType.NONE
    width: Optional[int] = None
    lanes: Optional[int] = None
    # TODO: is_vector,...

    @staticmethod
    def from_type(ty: Union[PrimitiveType, BitFieldType, FloatType, ArrayType, PointerType, FunctionType]):
        datatype = None
        width = None
        lanes = None
        if isinstance(ty, PrimitiveType):
            datatype = KIND2DATATYPE.get(ty.kind)
            if datatype is None:
                raise NotImplementedError(f"Kind: {ty.element_type.kind}")
            width = ty.size
        elif isinstance(ty, BitFieldType):
            raise NotImplementedError(f"ty: {type(ty)}")
        elif isinstance(ty, FloatType):
            raise NotImplementedError(f"ty: {type(ty)}")
        elif isinstance(ty, ArrayType):
            datatype = KIND2DATATYPE.get(ty.element_type.kind)
            if datatype is None:
                raise NotImplementedError(f"Kind: {ty.element_type.kind}")
            width = ty.element_type.size
            lanes = ty.length
        elif isinstance(ty, PointerType):
            raise NotImplementedError(f"ty: {type(ty)}")
        elif isinstance(ty, FunctionType):
            raise NotImplementedError(f"ty: {type(ty)}")
        return Seal5Type(datatype, width, lanes)

    def __init__(self, datatype, width, lanes):
        self.datatype = datatype
        self.width = width
        self.lanes = lanes

    @property
    def is_scalar(self):
        return self.lanes in [None, 1]

    @property
    def is_vector(self):
        return self.lanes is not None and self.lanes > 0

    @property
    def is_int(self):
        return self.datatype in [DataType.U, DataType.S]

    @property
    def is_unsigned_int(self):
        return self.datatype == DataType.U

    @property
    def is_signed_int(self):
        return self.datatype == DataType.S

    @property
    def is_float(self):
        return self.datatype in [DataType.F, DataType.D]

    def __repr__(self):
        sign_letter = None
        if self.datatype == DataType.U:
            sign_letter = "u"
        elif self.datatype == DataType.S:
            sign_letter = "s"
        elif self.datatype in [DataType.F, DataType.D]:
            sign_letter = "f"
        assert sign_letter is not None
        if self.lanes is None:
            lanes = 1
        else:
            lanes = self.lanes
        if self.width is None:
            width_ = "?"
        else:
            assert self.width % lanes == 0
            width_ = self.width // lanes
        ret = f"{sign_letter}{width_}"
        if lanes > 1:
            ret = f"v{lanes}{ret}"
        return ret


class Seal5Operand:
    name: str
    ty: Seal5Type
    _attributes: Dict[Seal5OperandAttribute, List[BaseNode]] = {}
    constraints: List[Seal5Constraint] = []
    # TODO: track imm, const?
    # TODO: helpers (is_float, is_int,...)

    def __repr__(self):
        return f"{type(self)}({self.name}, ty={self.ty}, attrs={self.attributes})"

    @property
    def attributes(self):
        ret = self._attributes
        if self.ty is not None:
            # if Seal5OperandAttribute.LANES not in ret:
            #     lanes = int(self.ty.lanes)
            #     ret[Seal5OperandAttribute.LANES] = lanes
            ret[Seal5OperandAttribute.TYPE] = str(self.ty)
        return ret

    def __init__(self, name, ty, attributes, constraints):
        self.name = name
        self.ty = ty
        self._attributes = attributes
        self.constraints = constraints


class Seal5ImmOperand(Seal5Operand):
    def __init__(self, name, ty, attributes, constraints):
        super().__init__(name, ty, attributes, constraints)
        if Seal5OperandAttribute.IS_IMM not in self.attributes:
            self.attributes[Seal5OperandAttribute.IS_IMM] = []
        if Seal5OperandAttribute.OUT in self.attributes or Seal5OperandAttribute.INOUT in self.attributes:
            raise RuntimeError("Imm operands can not be outputs!")

    @property
    def attributes(self):
        ret = super().attributes
        if Seal5OperandAttribute.IS_IMM not in ret:
            ret[Seal5OperandAttribute.IS_IMM] = []
        return ret


class Seal5RegOperand(Seal5Operand):
    reg_class: Seal5RegisterClass
    reg_ty: Seal5Type

    def __init__(self, name, ty, attributes, constraints, reg_class=Seal5RegisterClass.UNKNOWN, reg_ty=None):
        super().__init__(name, ty, attributes, constraints)
        self.reg_class = reg_class
        self.reg_ty = reg_ty

    @property
    def attributes(self):
        ret = super().attributes
        if Seal5OperandAttribute.IS_REG not in ret:
            ret[Seal5OperandAttribute.IS_REG] = []
        if Seal5OperandAttribute.REG_CLASS not in ret:
            ret[Seal5OperandAttribute.REG_CLASS] = self.reg_class.name
        if Seal5OperandAttribute.REG_TYPE not in ret:
            ret[Seal5OperandAttribute.REG_TYPE] = str(self.reg_ty)
        return ret


class Seal5GPROperand(Seal5RegOperand):
    def __init__(self, name, ty, attributes, constraints, reg_ty):
        super().__init__(name, ty, attributes, constraints, Seal5RegisterClass.GPR, reg_ty)


class Seal5FPROperand(Seal5RegOperand):
    def __init__(self, name, ty, attributes, constraints, reg_ty):
        super().__init__(name, ty, attributes, constraints, Seal5RegisterClass.FPR, reg_ty)


class Seal5CSROperand(Seal5RegOperand):
    def __init__(self, name, ty, attributes, constraints, reg_ty):
        super().__init__(name, ty, attributes, constraints, Seal5RegisterClass.CSR, reg_ty)


class Seal5Instruction(Instruction):
    # None preserves the legacy lowering. An empty tuple represents side effects only.
    custom_registers: Optional[tuple[str, ...]] = None
    custom_state_register: Optional[str] = None

    def __init__(
        self,
        name,
        attributes: Dict[Union[InstrAttribute, Seal5InstrAttribute], List[BaseNode]],
        encoding: "list[Union[BitField, BitVal]]",
        mnemonic: str,
        assembly: str,
        operation: Operation,
        function_info: "FunctionInfo",
        constraints: "list[Seal5Constraint]",
        operands: "dict[str, Seal5Operand]",
        m2_operands=None,
    ):
        del operands  # TODO: use
        extra = {}
        if "operands" in inspect.signature(Instruction).parameters:
            extra["operands"] = m2_operands or {}
        super().__init__(
            name=name,
            attributes=attributes,
            encoding=encoding,
            mnemonic=mnemonic,
            assembly=assembly,
            operation=operation,
            function_info=function_info,
            **extra,
        )
        self.constraints = constraints
        self.operands = {}
        self._reset_llvm_operands()
        self._process_fields()

    def _reset_llvm_operands(self):
        self._llvm_asm_str = None
        self._llvm_asm_order = None
        self._llvm_constraints = None
        self._llvm_reads = None
        self._llvm_intrin_reads = None
        self._llvm_writes = None
        self._llvm_ins_str = None
        self._llvm_intrin_ins_str = None
        self._llvm_outs_str = None
        self._llvm_imm_types = None
        self._llvm_intrin_imm_types = None

    @staticmethod
    def _assembly_tokens(to_check: str):
        cur = to_check.replace(" ", "").replace("\n", "")
        cur = re.sub(r"name\(([a-zA-Z0-9_\+]+)\)", r"\g<1>", cur)
        # remove fmt
        # cur = re.sub(r"\{(\w+):[^}]*\}", r"{\1}", cur)
        cur = re.sub(r"{([a-zA-Z0-9_\+]+):[^}]*}", r"{\g<1>}", cur)
        cur = re.sub(r"{([a-zA-Z0-9_\+]+)}", r"\g<1>", cur)
        # remove offsets
        cur = re.sub(r"[0-9]+\+([a-zA-Z0-9]+)", r"\g<1>", cur)
        cur = re.sub(r"([a-zA-Z0-9]+)\+[0-9]+", r"\g<1>", cur)

        def find_next_sep(inp):
            seps = [",", "(", ")", "!"]
            first_sep = None
            first_pos = None
            for sep in seps:
                pos = inp.find(sep)
                if pos is not None and pos >= 0:
                    if first_sep is None or pos < first_pos:
                        first_sep = sep
                        first_pos = pos
            return first_sep, first_pos

        tokens = []
        expected = None
        while True:
            if len(cur) == 0:
                break
            found = find_next_sep(cur)
            if found is None or found[0] is None:
                token = cur
                tokens.append(token)
                break
            sep, pos = found
            if expected and sep != "!":
                assert sep == expected, f"Found '{sep}', expected '{expected}'"
                expected = None
            if sep == "(":
                expected = ")"
            token = cur[:pos]
            cur = cur[pos + 1 :]
            if token:
                tokens.append(token)
        assert expected is None, f"Missing '{expected}' in asm string"
        return tokens

    def check_asm_str(self, to_check: Optional[str] = None):
        if to_check is None:
            assert self.assembly is not None
            to_check = self.assembly
        required_op_names = set(self.operands)
        tokens = self._assembly_tokens(to_check)
        unique_tokens = set(tokens)
        token_counts = {token: tokens.count(token) for token in unique_tokens}
        invalid_token_counts = {token: count for token, count in token_counts.items() if count > 1}
        if len(invalid_token_counts):
            names_str = ", ".join(invalid_token_counts.keys())
            assert False, f"Duplicate op names in asm string: {names_str}"
        missing_op_names = required_op_names - unique_tokens
        if len(missing_op_names) > 0:
            names_str = ", ".join(missing_op_names)
            assert False, f"Unknown op name(s) in asm string: {names_str}"
        unknown_op_names = unique_tokens - required_op_names
        if len(unknown_op_names) > 0:
            names_str = ", ".join(unknown_op_names)
            assert False, f"Unknown op name(s) in asm string: {names_str}"
        # input("@@@")

    def zero_unused_operands(self):
        """Fix every encoded slice of unused operands to zero and remove their assembly arguments."""
        unused = {name for name, op in self.operands.items() if Seal5OperandAttribute.UNUSED in op.attributes}
        if not unused:
            return
        if self.assembly is not None:
            kept = []
            for argument in self.assembly.split(","):
                names = set(self._assembly_tokens(argument))
                if names & unused:
                    if names - unused:
                        raise ValueError(f"{self.name}: cannot partially remove compound assembly operand {argument!r}")
                    continue
                kept.append(argument.strip())
            self.assembly = ", ".join(kept)

        self.encoding = [
            BitVal(part.range.length, 0) if isinstance(part, BitField) and part.name in unused else part
            for part in self.encoding
        ]
        for name in unused:
            del self.fields[name]
            del self.operands[name]
        self.process_encoding()
        self._reset_llvm_operands()
        if self.assembly is not None:
            self.check_asm_str()

    def get_asm_str(self):
        if self.assembly is not None:
            assert isinstance(self.assembly, str)
            self.check_asm_str(self.assembly)
            return self.assembly
        assert self.operands is not None
        # print("self.operands", self.operands)
        # TODO: detect reg/imm and in/out/inout here!
        # imm_operands = [op for op in self.operands.values() if Seal5OperandAttribute.IS_IMM in op.attributes]
        # reg_operands = [op for op in self.operands.values() if Seal5OperandAttribute.IS_REG in op.attributes]
        # sorted_operands = reg_operands + imm_operands
        # assert len(sorted_operands) == len(self.operands), "Some operands are not imm or reg"
        # TODO: only sort operands if not user-provided?
        # just sort by first use?
        sorted_operands = list(self.operands.values())

        # Fallback to automatically generated asm string
        def helper(op):
            name = op.name
            attributes = op.attributes
            is_reg = Seal5OperandAttribute.IS_REG in attributes
            is_imm = Seal5OperandAttribute.IS_IMM in attributes
            if is_reg:
                name = f"name({name})"
            else:
                assert is_imm, f"Operand {name} is not a reg or imm"
            name = "{" + name + "}"
            # print("name", name)
            return name

        asm_str = ", ".join([helper(op) for op in sorted_operands])
        # print("asm_str", asm_str)
        # input(">")
        self.check_asm_str(asm_str)
        self.assembly = asm_str
        return self.assembly

    def _process_fields(self):
        for field_name, field in self.fields.items():
            if field_name in self.operands:
                continue
            seal5_ty = Seal5Type.from_type(field.ty)
            width = seal5_ty.width
            # op_attrs = {Seal5OperandAttribute.IN: []}
            op_attrs = {}
            # check for fixed bits
            temp = [False] * width
            for enc in self.encoding:
                if isinstance(enc, BitField):
                    if enc.name == field_name:
                        rng = enc.range
                        assert rng.lower <= rng.upper
                        for pos in range(rng.lower, rng.upper + 1):
                            assert pos < len(temp)
                            temp[pos] = True
            temp = [pos for pos, val in enumerate(temp) if not val]
            temp2 = []
            cur = None
            for pos in temp:
                if cur is None:
                    cur = [pos, pos]
                else:
                    if pos == cur[1] + 1:
                        cur[1] = pos
                    else:
                        temp2.append(f"{cur[0]}:{cur[1]}")
                        cur = [pos, pos]
            if cur is not None:
                temp2.append(f"{cur[0]}:{cur[1]}")
            temp = temp2
            # input("pp")
            constraints = []
            for pos in temp:
                lower, upper = pos.split(":", 1)
                lower = int(lower)
                upper = int(upper)
                sz = upper - lower + 1
                stmt = BinaryOperation(
                    SliceOperation(NamedReference(SizedRefOrConst(field_name, sz)), Literal(upper), Literal(lower)),
                    Operator("=="),
                    Literal(0),
                )
                constraint = Seal5Constraint([stmt])
                constraints.append(constraint)
            if len(constraints) > 0:
                # input("eee")
                pass
            # if "imm" in field_name:
            #     cls = Seal5ImmOperand
            # elif field_name in ["rd", "rs1", "rs2", "rs3"]:
            #     cls = Seal5RegOperand
            cls = Seal5Operand
            op = cls(field_name, seal5_ty, op_attrs, constraints)
            self.operands[field_name] = op
        # Test:
        # self.attributes[Seal5InstrAttribute.MAY_LOAD] = []

    def _llvm_check_operands(self, allow_unused: bool = False):
        asm_order = self.llvm_asm_order
        operands = self.operands
        # check that number of operands is equal
        assert len(asm_order) == len(
            operands
        ), f"Number of operands does not match ({asm_order} vs. {list(operands.keys())})"
        # check that order of operands matches asm syntax
        # for op_idx, op_name in enumerate(operands.keys()):
        #     asm_idx = asm_order.index(f"${op_name}")
        #     assert asm_idx == op_idx, "Order of asm operands does not match CDSL operands"
        if not allow_unused:
            for op_name, op in operands.items():
                if Seal5OperandAttribute.UNUSED in op.attributes:
                    raise RuntimeError(
                        f"Found unused operand: {op_name} in {self.name}. "
                        "Set passes.overrides.detect_inouts.allow_unused_operands to true to encode it as zero."
                    )

    def is_bformat_branch_offset(self, name):
        """Recognize the full, byte-based displacement in a conditional B encoding."""
        if InstrAttribute.COND not in self.attributes:
            return False
        bits = {}
        destination = 0
        for fragment in reversed(self.encoding):
            if isinstance(fragment, BitField):
                if fragment.name == name:
                    for index in range(fragment.range.length):
                        bits[fragment.range.lower + index] = destination + index
                destination += fragment.range.length
            else:
                destination += fragment.length
        return destination == 32 and bits == {
            1: 8,
            2: 9,
            3: 10,
            4: 11,
            5: 25,
            6: 26,
            7: 27,
            8: 28,
            9: 29,
            10: 30,
            11: 7,
            12: 31,
        }

    def _llvm_process_operands(self, intrin=False):
        operands = self.operands
        reads = []
        intrin_reads = []
        writes = []
        constraints = []
        self._llvm_check_operands()
        imm_types = set()
        intrin_imm_types = set()
        # imm_prefix = None
        imm_prefix = "seal5_"
        for op_name, op in operands.items():
            intrin_pre = None
            branch_offset = self.is_bformat_branch_offset(op_name)
            if len(op.constraints) > 0 and not branch_offset:
                raise NotImplementedError
            if Seal5OperandAttribute.IS_REG in op.attributes:
                assert Seal5OperandAttribute.REG_CLASS in op.attributes
                cls = op.attributes[Seal5OperandAttribute.REG_CLASS]
                if cls == "CSR":
                    pre = "csr_sysreg"
                else:
                    assert cls in ["GPR", "GPRC", "GPRPair", "FPR"], f"Unhandled reg class: {cls}"
                    pre = cls
                if cls == "FPR":
                    assert Seal5OperandAttribute.REG_TYPE in op.attributes
                    reg_type = op.attributes[Seal5OperandAttribute.REG_TYPE]
                    assert reg_type[0] == "f"
                    flen = int(reg_type[1:])
                    pre = f"FPR{flen}"
                elif cls == "GPRPair":
                    op.attributes[Seal5OperandAttribute.LLVM_TYPE] = cls
                    pre = "GPRPairRV32"
            elif Seal5OperandAttribute.IS_IMM in op.attributes:
                if branch_offset:
                    pre = "patterngen_btarget"
                    op.attributes[Seal5OperandAttribute.LLVM_TYPE] = pre
                    reads.append(f"{pre}:${op_name}")
                    continue
                assert Seal5OperandAttribute.TYPE in op.attributes
                ty = op.attributes[Seal5OperandAttribute.TYPE]
                assert ty[0] in ["u", "s"]
                sz = int(ty[1:])
                # TODO: always add seal5 prefix?
                # TODO: differentiate between immleafs?
                pre = f"{ty[0]}imm{sz}"
                if intrin:
                    if imm_prefix is not None:
                        intrin_pre = f"{imm_prefix}t{pre}"
                    else:
                        intrin_pre = f"t{pre}"
                    intrin_imm_types.add(intrin_pre)
                if imm_prefix is not None:
                    pre = imm_prefix + pre
                imm_types.add(pre)
                if Seal5OperandAttribute.LLVM_TYPE not in op.attributes:
                    # print("add Seal5OperandAttribute.LLVM_TYPE", pre)
                    op.attributes[Seal5OperandAttribute.LLVM_TYPE] = pre
                    # print("op.attributes", op.attributes)
                    # input("%%%")
                # TODO: handle lsb0, lsb00,...
                # TODO: annotate operands via attributes

            if Seal5OperandAttribute.INOUT in op.attributes or (
                Seal5OperandAttribute.OUT in op.attributes and Seal5OperandAttribute.IN in op.attributes
            ):
                op_str2 = f"{pre}:${op_name}_wb"
                writes.append(op_str2)
                op_str = f"{pre}:${op_name}"
                reads.append(op_str)
                if intrin:
                    intrin_reads.append(op_str)
                constraint = f"${op_name} = ${op_name}_wb"
                constraints.append(constraint)

            elif Seal5OperandAttribute.OUT in op.attributes:
                op_str = f"{pre}:${op_name}"
                writes.append(op_str)
            elif Seal5OperandAttribute.IN in op.attributes:
                op_str = f"{pre}:${op_name}"
                if intrin:
                    intrin_op_str = f"{intrin_pre}:${op_name}" if intrin_pre is not None else op_str
                    intrin_reads.append(intrin_op_str)
                reads.append(op_str)
        self._llvm_constraints = constraints
        self._llvm_reads = reads
        if intrin:
            self._llvm_intrin_reads = intrin_reads
            self._llvm_intrin_imm_types = intrin_imm_types
        self._llvm_writes = writes
        self._llvm_imm_types = imm_types

    def _llvm_process_assembly(self):
        asm_str = self.get_asm_str()
        assert asm_str is not None
        asm_str = re.sub(r"name\(([a-zA-Z0-9_\+]+)\)", r"\g<1>", asm_str)
        asm_str = re.sub(r"{([a-zA-Z0-9_\+]+):[#0-9a-zA-Z\._]+}", r"{\g<1>}", asm_str)
        asm_str = re.sub(r"{([a-zA-Z0-9_\+]+)}", r"$\g<1>", asm_str)
        # remove offsets
        asm_str = re.sub(r"[0-9]+\+([a-zA-Z0-9]+)", r"\g<1>", asm_str)
        asm_str = re.sub(r"([a-zA-Z0-9]+)\+[0-9]+", r"\g<1>", asm_str)
        asm_order = re.compile(r"(\$[a-zA-Z0-9_]+)").findall(asm_str)
        for op in asm_order:
            if f"{op}(" in asm_str or f"{op})" in asm_str or f"{op}!" in asm_str or f"!{op}" in asm_str:
                asm_str = asm_str.replace(op, "${" + op[1:] + "}")
        self._llvm_asm_str = asm_str
        self._llvm_asm_order = asm_order

    @property
    def llvm_asm_str(self):
        if self._llvm_asm_str is None:
            self._llvm_process_assembly()
        return self._llvm_asm_str

    @property
    def llvm_asm_order(self):
        if self._llvm_asm_order is None:
            self._llvm_process_assembly()
        return self._llvm_asm_order

    @property
    def llvm_constraints(self):
        if self._llvm_constraints is None:
            self._llvm_process_operands()
        return self._llvm_constraints

    @property
    def llvm_reads(self):
        if self._llvm_reads is None:
            self._llvm_process_operands()
        return self._llvm_reads

    @property
    def llvm_intrin_reads(self):
        if self._llvm_intrin_reads is None:
            self._llvm_process_operands(intrin=True)
        return self._llvm_intrin_reads

    @property
    def llvm_writes(self):
        if self._llvm_writes is None:
            self._llvm_process_operands()
        return self._llvm_writes

    @property
    def llvm_imm_types(self):
        if self._llvm_imm_types is None:
            self._llvm_process_operands()
        return self._llvm_imm_types

    @property
    def llvm_intrin_imm_types(self):
        if self._llvm_intrin_imm_types is None:
            self._llvm_process_operands(intrin=True)
        return self._llvm_intrin_imm_types

    @property
    def llvm_ins_str(self):
        if self._llvm_ins_str is None:
            reads = self.llvm_reads
            reads_ = [(x.split(":", 1)[1] if ":" in x else x) for x in reads]
            ins_str = ", ".join([reads[reads_.index(x)] for x in self._llvm_asm_order if x in reads_])
            if len(ins_str) == 0:
                assert len(reads) == 0
            self._llvm_ins_str = ins_str
        return self._llvm_ins_str

    @property
    def llvm_intrin_ins_str(self):
        if self._llvm_intrin_ins_str is None:
            reads = self.llvm_intrin_reads
            reads_ = [(x.split(":", 1)[1] if ":" in x else x) for x in reads]
            ins_str = ", ".join([reads[reads_.index(x)] for x in self._llvm_asm_order if x in reads_])
            if len(ins_str) == 0:
                assert len(reads) == 0
            self._llvm_intrin_ins_str = ins_str
        return self._llvm_intrin_ins_str

    @property
    def llvm_outs_str(self):
        if self._llvm_outs_str is None:
            writes = self.llvm_writes
            writes_ = [(x.split(":", 1)[1] if ":" in x else x).replace("_wb", "") for x in writes]
            outs_str = ", ".join([writes[writes_.index(x)] for x in self._llvm_asm_order if x in writes_])
            if len(outs_str) == 0:
                assert len(writes) == 0
            self._llvm_outs_str = outs_str
        return self._llvm_outs_str

    @property
    def llvm_attributes(self):
        attrs = {}
        if Seal5InstrAttribute.HAS_SIDE_EFFECTS in self.attributes:
            attrs["hasSideEffects"] = 1
        else:
            attrs["hasSideEffects"] = 0
        if Seal5InstrAttribute.MAY_LOAD in self.attributes:
            attrs["mayLoad"] = 1
        else:
            attrs["mayLoad"] = 0
        if Seal5InstrAttribute.MAY_STORE in self.attributes:
            attrs["mayStore"] = 1
        else:
            attrs["mayStore"] = 0
        if Seal5InstrAttribute.IS_TERMINATOR in self.attributes:
            attrs["isTerminator"] = 1
        else:
            attrs["isTerminator"] = 0
        if Seal5InstrAttribute.IS_BRANCH in self.attributes:
            attrs["isBranch"] = 1
            attrs["isTerminator"] = 1
        uses = self.attributes.get(Seal5InstrAttribute.USES, [])
        if uses:
            attrs["Uses"] = "[" + ", ".join(uses) + "]"
        defs = self.attributes.get(Seal5InstrAttribute.DEFS, [])
        if defs:
            attrs["Defs"] = "[" + ", ".join(defs) + "]"
        return attrs

    def llvm_get_compressed_pat(self, set_def):
        # TODO: map metamodel instr names to llvm instr names
        uncompressed_instr = self.attributes.get(Seal5InstrAttribute.COMPRESSED, None)
        if uncompressed_instr is None or len(uncompressed_instr) == 0:
            return None
        if isinstance(uncompressed_instr, list):
            uncompressed_instr = uncompressed_instr[0]
        compressed_instr = self.name
        uncompressed_instr = uncompressed_instr.value.strip()
        uncompressed = None
        assert set_def is not None
        for _, instr_def in set_def.instructions.items():
            name = instr_def.name
            # handle SEAL5_ prefix?
            if name.startswith("SEAL5_"):
                name = name.replace("SEAL5_", "")
            if name == uncompressed_instr:
                uncompressed = instr_def
                uncompressed_instr = instr_def.name
                break
        assert uncompressed is not None, f"Could not find instr {uncompressed_instr} in set {set_def.name}"
        # TODO: rs1_wb vs. rd_wb?
        uncompressed_asm_order_ = None
        assert len(uncompressed.llvm_constraints) == 0
        if len(self.llvm_asm_order) == len(uncompressed.llvm_asm_order):
            raise NotImplementedError
        if len(self.llvm_asm_order) < len(uncompressed.llvm_asm_order):
            assert len(self.llvm_asm_order) == (len(uncompressed.llvm_asm_order) - 1)
            missing = set(uncompressed.llvm_asm_order) - set(self.llvm_asm_order)
            assert len(missing) == 1
            missing = list(missing)[0]
            assert len(self.llvm_constraints) > 0
            wb_reg = None
            for constr in self.llvm_constraints:
                m = re.compile(r"(\$[a-zA-Z0-9]*)\s*=\s*(\$[a-zA-Z0-9]*)_wb").match(constr)
                if m:
                    x, y = m.groups()
                    if x == y:
                        wb_reg = x

            def replace_helper(x):
                if x == missing:
                    return wb_reg
                # if x == wb_reg:
                #     return f"{wb_reg}_wb"
                return x

            uncompressed_asm_order_ = [replace_helper(x) for x in uncompressed.llvm_asm_order]
        else:
            raise RuntimeError("Compressed instr has more args than uncompressed one")
        assert uncompressed_asm_order_ is not None
        # compressed_args = "GPRC:$rs1, GPRC:$rs2"

        def args_helper(asm_order, ins_str, outs_str):
            ret = []
            for x in asm_order:
                for y in outs_str.split(", ") + ins_str.split(", "):
                    y_ = y.split(":", 1)[-1]
                    if y_ == x:
                        ret.append(y)
                        break
            assert len(ret) == len(asm_order)
            return ", ".join(ret)

        compressed_args = args_helper(self.llvm_asm_order, self.llvm_ins_str, self.llvm_outs_str)
        uncompressed_args = args_helper(uncompressed_asm_order_, self.llvm_ins_str, self.llvm_outs_str)
        # uncompressed_args = "GPRC:$rs1, GPRC:$rs1, GPRC:$rs2"
        uncompressed_str = f"{uncompressed_instr} {uncompressed_args}"
        compressed_str = f"{compressed_instr} {compressed_args}"
        ret = f"def : CompressPat<({uncompressed_str}), ({compressed_str})>;"

        # raise NotImplementedError
        return ret


SEAL5_METAMODEL_VERSION = 2


class Seal5Model(M2Model):
    settings: Seal5Settings = None
