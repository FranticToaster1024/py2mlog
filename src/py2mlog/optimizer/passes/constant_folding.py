import dataclasses
import math
import operator
from collections.abc import Callable
from ctypes import c_int64
from decimal import ROUND_HALF_UP, Decimal
from typing import cast

from py2mlog.compiler.error import CompilerError, CompilerErrorType
from py2mlog.mlog.instruction import Instruction, MlogItem
from py2mlog.mlog.instruction_types import InstructionType
from py2mlog.mlog.mlog_expressions import (
    MlogBoolLiteral,
    MlogExpr,
    MlogLiteral,
    MlogNullLiteral,
    MlogNumberLiteral,
)
from py2mlog.mlog.suboperations import (
    ConditionOpSuboperation,
    OperationSuboperation,
)
from py2mlog.optimizer.utils import Instructions, OptFunc, run_opt_passes

_opts: list[OptFunc] = []


def _add_opt_func(f: OptFunc) -> OptFunc:
    _opts.append(f)
    return f


def constant_folding(instrs: Instructions) -> tuple[Instructions, bool]:
    return run_opt_passes(instrs, _opts)


# ----------------------------------------
# Utils/Helpers
# ----------------------------------------
_EPSILON = 0.000001


type _Num = float


# https://github.com/Anuken/Mindustry/blob/19a0f40d44514f4802a8b79770456e7e32e34da0/core/src/mindustry/logic/LVar.java#L56
def _to_num(n: MlogLiteral) -> _Num:
    if isinstance(n, MlogNumberLiteral):
        return float(n.value) if math.isfinite(n.value) else 0.0

    return math.nan if isinstance(n, MlogNullLiteral) else 1.0


def _is_obj(n: MlogLiteral) -> bool:
    """Mimics LVar's .isobj attribute."""
    return not isinstance(n, MlogNumberLiteral)


# ----------------------------------------
# OperationSuboperation
# ----------------------------------------
# Reference:
# https://github.com/Anuken/Mindustry/blob/master/core/src/mindustry/logic/LogicOp.java


# 'long' here refers to java's long
_MIN_SIGNED_LONG = -(2**63)
_MAX_SIGNED_LONG = 2**63 - 1


def _to_long(n: _Num) -> int:
    """Mimics java long cast."""
    if math.isnan(n):
        return 0
    return int(max(_MIN_SIGNED_LONG, min(_MAX_SIGNED_LONG, n)))


def _wrap_long(n: int) -> int:
    """Mimics java long overflow."""
    return c_int64(n).value


def _jround(n: _Num) -> _Num:
    """Mimics java Math.round()."""
    if math.isnan(n):
        return 0

    if math.isinf(n):
        return _MAX_SIGNED_LONG if n > 0 else _MIN_SIGNED_LONG

    return float(Decimal(str(n)).quantize(Decimal(1), rounding=ROUND_HALF_UP))


type _NumOpReturnValue = bool | int | float
type _NumOp = (
    Callable[[_Num], _NumOpReturnValue]
    | Callable[[_Num, _Num], _NumOpReturnValue]
)
_NUM_OP_MAP: dict[OperationSuboperation, _NumOp] = {
    OperationSuboperation.ADD: operator.add,
    OperationSuboperation.SUB: operator.sub,
    OperationSuboperation.MUL: operator.mul,
    OperationSuboperation.DIV: operator.truediv,  # type: ignore
    # 1 // 0.1 == 9.0, math.floor(1 / 0.1) == 10
    OperationSuboperation.INTEGER_DIV: lambda a, b: math.floor(a / b),
    OperationSuboperation.MOD: math.fmod,
    # -1e-20 % 1 == 1.0, this gives 0.0
    OperationSuboperation.TRUE_MOD: lambda a, b: math.fmod(
        (math.fmod(a, b) + b), b
    ),
    # logic-related ops
    OperationSuboperation.POW: operator.pow,  # type: ignore
    OperationSuboperation.EQUAL: lambda a, b: abs(a - b) < _EPSILON,
    OperationSuboperation.NOT_EQUAL: lambda a, b: not abs(a - b) < _EPSILON,
    OperationSuboperation.LOGICAL_AND: lambda a, b: a != 0 and b != 0,
    OperationSuboperation.LESS_THAN: operator.lt,
    OperationSuboperation.LESS_THAN_OR_EQ: operator.le,
    OperationSuboperation.GREATER_THAN: operator.gt,
    OperationSuboperation.GREATER_THAN_OR_EQ: operator.ge,
    OperationSuboperation.STRICT_EQUAL: operator.eq,
    # bitwise ops
    OperationSuboperation.BITSHIFT_LEFT: lambda a, b: (
        # java bounds the shift count i think
        _to_long(a) << (_to_long(b) & 63)
    ),
    OperationSuboperation.BITSHIFT_RIGHT: lambda a, b: (
        _to_long(a) >> (_to_long(b) & 63)
    ),
    OperationSuboperation.UNSIGNED_BITSHIFT_RIGHT: lambda a, b: (
        (_to_long(a) & (2**64 - 1)) >> (_to_long(b) & 63)
    ),
    OperationSuboperation.BITWISE_OR: lambda a, b: _to_long(a) | _to_long(b),
    OperationSuboperation.BITWISE_AND: lambda a, b: _to_long(a) & _to_long(b),
    OperationSuboperation.BITWISE_XOR: lambda a, b: _to_long(a) ^ _to_long(b),
    OperationSuboperation.BITWISE_NOT: lambda a: ~_to_long(a),
    # remaining ops
    OperationSuboperation.MAX: max,
    OperationSuboperation.MIN: min,
    OperationSuboperation.ANGLE: lambda x, y: (
        math.degrees(math.atan2(y, x)) % 360
    ),
    # not an exact replica of
    # https://github.com/Anuken/Arc/blob/2f367c89060e89f743982012fba27c932736b050/arc-core/src/arc/math/Angles.java#L23
    # but i see no reason not to implement it this way
    OperationSuboperation.ANGLE_DIFF: lambda a, b: min(
        (a - b) % 360, (b - a) % 360
    ),
    # fix the number of args at 2, in case something goes wrong
    OperationSuboperation.LEN: lambda x, y: math.hypot(x, y),
    # no thanks im not implementing simplex noise
    # OperationSuboperation.NOISE
    OperationSuboperation.ABS: abs,
    # preserve the sign of 0.0 and -0.0
    OperationSuboperation.SIGN: lambda x: (
        1.0 if x > 0.0 else (-1.0 if x < 0.0 else x)
    ),
    OperationSuboperation.LOG: lambda a: math.log(a),
    OperationSuboperation.LOGN: lambda a, b: math.log(a, b),
    OperationSuboperation.LOG10: math.log10,
    OperationSuboperation.FLOOR: math.floor,
    OperationSuboperation.CEIL: math.ceil,
    OperationSuboperation.ROUND: _jround,
    OperationSuboperation.SQRT: math.sqrt,
    # idk if rand has a fixed seed
    # and im not implementing java's prng either way
    # OperationSuboperation.RAND
    # trig ops
    OperationSuboperation.SIN: lambda d: math.sin(math.radians(d)),
    OperationSuboperation.COS: lambda d: math.cos(math.radians(d)),
    OperationSuboperation.TAN: lambda d: math.tan(math.radians(d)),
    OperationSuboperation.ASIN: lambda x: math.degrees(math.asin(x)),
    OperationSuboperation.ACOS: lambda x: math.degrees(math.acos(x)),
    OperationSuboperation.ATAN: lambda x: math.degrees(math.atan(x)),
}


def _apply_num_op(op: _NumOp, *args: MlogLiteral) -> MlogExpr:
    result = op(*(_to_num(arg) for arg in args))

    if isinstance(result, int):
        result = _wrap_long(result)

    return _convert_num_op_return_value(result)


def _convert_num_op_return_value(
    val: _NumOpReturnValue,
) -> MlogExpr:
    if isinstance(val, bool):
        return MlogBoolLiteral(val)

    return MlogNumberLiteral(_try_convert_float_to_equivalent_int(val))


# mostly aesthetic since mlog numbers are always doubles
def _try_convert_float_to_equivalent_int(n: float) -> int | float:
    return int(n) if n == int(n) else n


type _ObjOpReturnValue = MlogLiteral
type _ObjOp = (
    Callable[[MlogLiteral], _ObjOpReturnValue]
    | Callable[[MlogLiteral, MlogLiteral], _ObjOpReturnValue]
)
_OBJ_OP_MAP: dict[OperationSuboperation, _ObjOp | None] = {
    # TODO: equal, notEqual, strictEqual
    # for accuracy reasons, keys must be present even if not implemented
    OperationSuboperation.EQUAL: None,
    OperationSuboperation.NOT_EQUAL: None,
    OperationSuboperation.STRICT_EQUAL: None,
}


def _apply_obj_op(op: _ObjOp, *args: MlogLiteral):
    return op(*args)


# https://github.com/Anuken/Mindustry/blob/19a0f40d44514f4802a8b79770456e7e32e34da0/core/src/mindustry/logic/LExecutor.java#L863
def _try_fold_op(
    subop: OperationSuboperation, args: list[MlogLiteral]
) -> MlogExpr | None:
    """
    Returns None if unable to fold the operation,
    otherwise returns the folded result as MlogExpr.
    """
    num_op = _NUM_OP_MAP.get(subop)
    obj_op = _OBJ_OP_MAP.get(subop, ...)

    if subop is OperationSuboperation.STRICT_EQUAL:
        if obj_op is ...:
            raise CompilerError(
                CompilerErrorType.INTERNAL,
                None,
                err="Op obj op missing for strictEqual",
            )

        a, b = args
        if _is_obj(a) != _is_obj(b):
            return MlogBoolLiteral(False)

        if _is_obj(a):
            if obj_op is None:
                return None
            return _apply_obj_op(obj_op, a, b)

        if not _is_obj(a):
            if num_op is None:
                return None
            return _apply_num_op(num_op, a, b)

        return MlogBoolLiteral(False)

    # len(args) is unreliable
    if len(args) == 1 and num_op is None:
        return None

    if num_op is not None:
        try:
            return _apply_num_op(num_op, args[0])
        except TypeError:
            pass

    a, b = args

    if obj_op is not ... and _is_obj(a) and _is_obj(b):
        if obj_op is None:
            return None
        return _apply_obj_op(obj_op, a, b)

    if num_op is None:
        return None
    return _apply_num_op(num_op, a, b)


@_add_opt_func
def _op_fold_constants(instrs: Instructions) -> tuple[Instructions, bool]:
    """Fold constants for the operation ('op') instruction."""
    new_instrs = list(instrs)
    changed = False

    for i, instr in enumerate(instrs):
        if (
            not isinstance(instr, Instruction)
            or instr.type is not InstructionType.OPERATION
            or not isinstance(instr.suboperation, OperationSuboperation)
        ):
            continue

        args = instr.args[1:]
        if not all(isinstance(arg, MlogLiteral) for arg in args):
            continue
        args = cast("list[MlogLiteral]", args)

        try:
            result = _try_fold_op(instr.suboperation, args)

        except (ZeroDivisionError, OverflowError, ValueError):
            # some of them can probably be replaced with null
            # but whatever, these are edge cases anyway
            continue

        if result is None:
            continue

        new_instrs[i] = dataclasses.replace(
            instr,
            type=InstructionType.SET,
            suboperation=None,
            selectable_args=(),
            args=(instr.args[0], result),
        )
        changed = True

    return (tuple(new_instrs), changed)


# ----------------------------------------
# ConditionOpSuboperation
# ----------------------------------------
# Reference:
# https://github.com/Anuken/Mindustry/blob/master/core/src/mindustry/logic/ConditionOp.java
type _NumCondOpReturnValue = bool
type _NumCondOp = Callable[[_Num, _Num], _NumCondOpReturnValue]
_NUM_COND_OP_MAP: dict[ConditionOpSuboperation, _NumCondOp] = {
    ConditionOpSuboperation.EQUAL: lambda a, b: abs(a - b) < _EPSILON,
    ConditionOpSuboperation.NOT_EQUAL: lambda a, b: not abs(a - b) < _EPSILON,
    ConditionOpSuboperation.LESS_THAN: operator.lt,
    ConditionOpSuboperation.LESS_THAN_OR_EQ: operator.le,
    ConditionOpSuboperation.GREATER_THAN: operator.gt,
    ConditionOpSuboperation.GREATER_THAN_OR_EQ: operator.ge,
    ConditionOpSuboperation.STRICT_EQUAL: operator.eq,
    ConditionOpSuboperation.ALWAYS: lambda _a, _b: True,
}


def _apply_num_cond_op(op: _NumCondOp, *args: MlogLiteral) -> bool:
    return op(*(_to_num(arg) for arg in args))


type _ObjCondOpReturnValue = bool
type _ObjCondOp = Callable[[MlogLiteral, MlogLiteral], _ObjCondOpReturnValue]
_OBJ_COND_OP_MAP: dict[ConditionOpSuboperation, _ObjCondOp | None] = {
    # TODO: equal, notEqual, strictEqual
    # for accuracy reasons, keys must be present even if not implemented
    ConditionOpSuboperation.EQUAL: None,
    ConditionOpSuboperation.NOT_EQUAL: None,
    ConditionOpSuboperation.STRICT_EQUAL: None,
}


def _apply_obj_cond_op(op: _ObjCondOp, *args: MlogLiteral):
    return op(*args)


# https://github.com/Anuken/Mindustry/blob/40da0047a1b78bd11d384ca5ea82e5722b84e0b5/core/src/mindustry/logic/ConditionOp.java#L31
def _try_fold_cond_op(
    subop: ConditionOpSuboperation, a: MlogLiteral, b: MlogLiteral
) -> bool | None:
    """
    Returns None if unable to fold the condition,
    otherwise returns the folded result as MlogBoolLiteral.
    """
    num_cond_op = _NUM_COND_OP_MAP.get(subop)
    obj_cond_op = _OBJ_COND_OP_MAP.get(subop, ...)

    if subop is ConditionOpSuboperation.STRICT_EQUAL:
        if obj_cond_op is ...:
            raise CompilerError(
                CompilerErrorType.INTERNAL,
                None,
                err="Op obj op missing for strictEqual",
            )

        if _is_obj(a) != _is_obj(b):
            return False

        if _is_obj(a):
            if obj_cond_op is None:
                return None
            return _apply_obj_cond_op(obj_cond_op, a, b)

        if not _is_obj(a):
            if num_cond_op is None:
                return None
            return _apply_num_cond_op(num_cond_op, a, b)

        return False

    if obj_cond_op is not ... and _is_obj(a) and _is_obj(b):
        if obj_cond_op is None:
            return None
        return _apply_obj_cond_op(obj_cond_op, a, b)

    if num_cond_op is None:
        return None
    return _apply_num_cond_op(num_cond_op, a, b)


@_add_opt_func
def _cond_op_fold_constants(instrs: Instructions) -> tuple[Instructions, bool]:
    """Fold constants for instructions with ConditionOpSuboperation."""
    new_instrs: list[MlogItem | None] = list(instrs)
    changed = False

    for i, instr in enumerate(instrs):
        if not isinstance(instr, Instruction) or not isinstance(
            instr.suboperation, ConditionOpSuboperation
        ):
            continue

        if instr.type is InstructionType.JUMP:
            if instr.suboperation is ConditionOpSuboperation.ALWAYS:
                continue
            args = instr.args[1:]
        elif instr.type is InstructionType.SELECT:
            args = instr.args[1:3]
        else:
            continue

        if not all(isinstance(arg, MlogLiteral) for arg in args):
            continue
        args = cast("tuple[MlogLiteral, ...]", args)

        a, b = args

        result = _try_fold_cond_op(instr.suboperation, a, b)
        if result is None:
            continue

        if instr.type is InstructionType.JUMP:
            if result:
                new_instrs[i] = dataclasses.replace(
                    instr,
                    suboperation=ConditionOpSuboperation.ALWAYS,
                    selectable_args=(),
                    args=(instr.args[0],),
                )
            else:
                new_instrs[i] = None
            changed = True

        elif instr.type is InstructionType.SELECT:
            new_instrs[i] = dataclasses.replace(
                instr,
                type=InstructionType.SET,
                suboperation=None,
                selectable_args=(),
                args=(
                    instr.args[0],
                    instr.args[3] if result else instr.args[4],
                ),
            )
            changed = True

    return (tuple(e for e in new_instrs if e is not None), changed)
