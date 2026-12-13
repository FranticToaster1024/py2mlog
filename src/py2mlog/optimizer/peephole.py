import logging
import math
import operator
import re
from collections import deque
from collections.abc import Callable
from ctypes import c_int64
from decimal import ROUND_HALF_UP, Decimal
from typing import cast

from py2mlog.compiler.error import CompilerError, CompilerErrorType
from py2mlog.mlog.instruction import Instruction, Label, MlogItem
from py2mlog.mlog.instruction_types import InstructionType
from py2mlog.mlog.mlog_expressions import (
    MlogBoolLiteral,
    MlogExpr,
    MlogLiteral,
    MlogNumberLiteral,
    MlogStringLiteral,
)
from py2mlog.mlog.suboperations import (
    NEGATED_COND_OP_SUBOP_MAP,
    ConditionOpSuboperation,
    OperationSuboperation,
)
from py2mlog.optimizer.utils import get_jump_target_name, mlog_expr_as_print_str

logger = logging.getLogger(__name__)


type _OptFunc = Callable[[tuple[MlogItem, ...]], tuple[MlogItem, ...]]

# thanks minpiler <3
_opts: list[_OptFunc] = []


def _add_opt_func(f: _OptFunc) -> _OptFunc:
    _opts.append(f)
    return f


type JumpLabelMap = dict[str, list[Instruction]]


def peephole(instrs: tuple[MlogItem, ...], /) -> tuple[MlogItem, ...]:
    for opt in _opts:
        instrs = opt(instrs)

    return instrs


# probably shitty time complexity
@_add_opt_func
def _merge_prints(instrs: tuple[MlogItem, ...]) -> tuple[MlogItem, ...]:
    new_instrs: list[MlogItem | None] = list(instrs)
    del instrs

    # enumerate() is lazy
    for i, instr in enumerate(new_instrs):
        if (
            not isinstance(instr, Instruction)
            or instr.type is not InstructionType.PRINT
        ):
            continue

        print_str = mlog_expr_as_print_str(instr.args[0])
        if print_str is None:
            continue
        if re.search(r"\{\d\}", print_str) is not None:
            continue

        if i + 1 >= len(new_instrs):
            continue

        next_instr = new_instrs[i + 1]
        if (
            not isinstance(next_instr, Instruction)
            or next_instr.type is not InstructionType.PRINT
        ):
            continue
        next_instr_print_str = mlog_expr_as_print_str(next_instr.args[0])

        if next_instr_print_str is None:
            continue

        new_instrs[i + 1] = Instruction(
            InstructionType.PRINT,
            None,
            (),
            (MlogStringLiteral(print_str + next_instr_print_str),),
        )
        new_instrs[i] = None

    return tuple(e for e in new_instrs if e is not None)


@_add_opt_func
def _remove_useless_end_and_wrap_labels(
    instrs: tuple[MlogItem, ...],
) -> tuple[MlogItem, ...]:
    new_instrs = deque(instrs)

    while new_instrs:
        last_instr = new_instrs[-1]

        if (
            isinstance(last_instr, Instruction)
            and last_instr.type == InstructionType.END
        ):
            new_instrs.pop()

        elif isinstance(last_instr, Label):
            # label on last line doesn't wrap properly;
            # see https://github.com/Anuken/Mindustry-Suggestions/issues/6629
            new_instrs.appendleft(new_instrs.pop())

        else:
            break

    return tuple(new_instrs)


@_add_opt_func
def _simplify_adjacent_jumps(
    instrs: tuple[MlogItem, ...], /
) -> tuple[MlogItem, ...]:
    jump_label_map = _generate_jump_label_map(instrs)

    new_instrs: list[MlogItem] = []

    # build new_instrs
    i = 0
    while i < len(instrs):
        instr = instrs[i]

        # skip useless label
        if isinstance(instr, Label) and not jump_label_map[instr.name]:
            i += 1
            continue

        if (
            isinstance(instr, Instruction)
            and instr.type is InstructionType.JUMP
        ):
            # mostly to please the type checker
            if not isinstance(instr.suboperation, ConditionOpSuboperation):
                raise CompilerError(
                    CompilerErrorType.INTERNAL,
                    None,
                    err=f"Jump instruction with non-{ConditionOpSuboperation.__name__} "
                    f"suboperation: {instr!r}",
                )

            label_name = get_jump_target_name(instr)

            next_i = i + 1
            if next_i < len(instrs):
                next_instr = instrs[next_i]

                # check for
                # jump label ...  # <-- skip
                # label:  # <-- keep in case other jumps point here
                if (
                    isinstance(next_instr, Label)
                    and next_instr.name == label_name
                ):
                    i = next_i
                    continue

                # check for
                # jump l1 ...  # <-- negate this condition and jump to l2 instead
                # jump l2 always  # <-- skip
                # l1:  # <-- keep
                negated_cond_op_subop = NEGATED_COND_OP_SUBOP_MAP.get(
                    instr.suboperation
                )
                if (
                    negated_cond_op_subop is not None
                    and isinstance(next_instr, Instruction)
                    and next_instr.type is InstructionType.JUMP
                    and next_instr.suboperation
                    == ConditionOpSuboperation.ALWAYS
                ):
                    # wow nice naming convention
                    next_next_i = next_i + 1
                    if next_next_i < len(instrs):
                        next_next_instr = instrs[next_next_i]
                        if (
                            isinstance(next_next_instr, Label)
                            and next_next_instr.name == label_name
                        ):
                            new_instrs.append(
                                Instruction(
                                    InstructionType.JUMP,
                                    negated_cond_op_subop,
                                    (),
                                    (next_instr.args[0], *instr.args[1:]),
                                )
                            )
                            i = next_next_i
                            continue

        new_instrs.append(instr)
        i += 1

    return tuple(new_instrs)


def _generate_jump_label_map(
    instrs: tuple[MlogItem, ...],
) -> JumpLabelMap:
    jump_label_map: JumpLabelMap = {}

    # fill labels
    for instr in instrs:
        if isinstance(instr, Label):
            if instr.name in jump_label_map:
                raise CompilerError(
                    CompilerErrorType.INTERNAL,
                    None,
                    err=f"Duplicate labels in generated mlog with name '{instr.name}'.",
                )

            jump_label_map[instr.name] = []

    # fill jumps
    for instr in instrs:
        if (
            isinstance(instr, Instruction)
            and instr.type == InstructionType.JUMP
        ):
            label_name = get_jump_target_name(instr)

            jump_label_map_entry = jump_label_map.get(label_name)
            if jump_label_map_entry is None:
                logger.warning(
                    "Jump to '%s' with no matching label.", label_name
                )
            else:
                jump_label_map_entry.append(instr)

    return jump_label_map


@_add_opt_func
def _remove_no_op_instrs(
    instrs: tuple[MlogItem, ...],
) -> tuple[MlogItem, ...]:
    """
    Does not remove literal 'noop' instructions for testing purposes.
    """
    new_instrs: list[MlogItem] = []

    for instr in instrs:
        if isinstance(instr, Instruction):
            if instr.type is InstructionType.SET:
                # e.g.
                # set 0 foo
                # set "abc" foo
                if isinstance(instr.args[0], MlogLiteral):
                    continue

                # e.g.
                # set x x
                # set @counter @counter
                if instr.args[0] == instr.args[1]:
                    continue

            # e.g.
            # op add 0 foo bar
            # op abs "abc" foo
            elif instr.type is InstructionType.OPERATION and isinstance(
                instr.args[0], MlogLiteral
            ):
                continue

        new_instrs.append(instr)

    return tuple(new_instrs)


@_add_opt_func
def _simplify_ops(instrs: tuple[MlogItem, ...]) -> tuple[MlogItem, ...]:
    new_instrs: list[MlogItem] = []

    for instr in instrs:
        if (
            isinstance(instr, Instruction)
            and instr.type is InstructionType.OPERATION
        ):
            # op add foo bar 0
            # op add foo 0 bar
            if instr.suboperation is OperationSuboperation.ADD:
                val = None
                if instr.args[1] == MlogNumberLiteral(0):
                    val = instr.args[2]

                elif instr.args[2] == MlogNumberLiteral(0):
                    val = instr.args[1]

                if val is not None:
                    new_instrs.append(
                        Instruction(
                            InstructionType.SET, None, (), (instr.args[0], val)
                        )
                    )
                    continue

            # op sub foo bar 0
            if instr.suboperation is OperationSuboperation.SUB and instr.args[
                2
            ] == MlogNumberLiteral(0):
                new_instrs.append(
                    Instruction(
                        InstructionType.SET,
                        None,
                        (),
                        (instr.args[0], instr.args[1]),
                    )
                )
                continue

            # op mul foo bar 1
            # op mul foo 1 bar
            if instr.suboperation is OperationSuboperation.MUL:
                val = None
                if instr.args[1] == MlogNumberLiteral(1):
                    val = instr.args[2]

                elif instr.args[2] == MlogNumberLiteral(1):
                    val = instr.args[1]

                if val is not None:
                    new_instrs.append(
                        Instruction(
                            InstructionType.SET, None, (), (instr.args[0], val)
                        )
                    )
                    continue

            # op div foo bar 1
            # op idiv foo bar 1
            if instr.suboperation in (
                OperationSuboperation.DIV,
                OperationSuboperation.INTEGER_DIV,
            ) and instr.args[2] == MlogNumberLiteral(1):
                new_instrs.append(
                    Instruction(
                        InstructionType.SET,
                        None,
                        (),
                        (instr.args[0], instr.args[1]),
                    )
                )
                continue

        new_instrs.append(instr)

    return tuple(new_instrs)


# not really peephole but ¯\_(ツ)_/¯
@_add_opt_func
def _jump_threading(instrs: tuple[MlogItem, ...]) -> tuple[MlogItem, ...]:
    new_instrs: list[MlogItem | None] = list(instrs)
    del instrs

    for i, instr in enumerate(new_instrs):
        if (
            not isinstance(instr, Instruction)
            or instr.type is not InstructionType.JUMP
        ):
            continue

        label1 = Label(get_jump_target_name(instr))

        next_instr_idx = new_instrs.index(label1) + 1
        if next_instr_idx >= len(new_instrs):
            continue

        next_instr = new_instrs[next_instr_idx]
        if (
            not isinstance(next_instr, Instruction)
            or next_instr.type is not InstructionType.JUMP
        ):
            continue

        # jump l1 ...
        # ...
        # l1:
        # jump l2 always
        # ...
        # l2:
        if next_instr.suboperation is ConditionOpSuboperation.ALWAYS:
            new_instrs[i] = Instruction(
                InstructionType.JUMP,
                instr.suboperation,
                instr.selectable_args,
                (next_instr.args[0], *instr.args[1:]),
            )

    return tuple(e for e in new_instrs if e is not None)


# this should be based on
# https://github.com/Anuken/Mindustry/blob/master/core/src/mindustry/logic/LogicOp.java
# 'long' here refers to java's long
_EPSILON = 0.000001
_MIN_SIGNED_LONG = -(2**63)
_MAX_SIGNED_LONG = 2**63 - 1

type _Num = int | float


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


type _PythonOpReturnValue = bool | int | float
type _PythonOp = (
    Callable[[_Num], _PythonOpReturnValue]
    | Callable[[_Num, _Num], _PythonOpReturnValue]
)
MLOG_TO_PY_OP_MAP: dict[OperationSuboperation, _PythonOp] = {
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
    OperationSuboperation.POW: operator.pow,  # type: ignore
    # comparison ops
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
    OperationSuboperation.SIN: lambda d: math.sin(math.radians(d)),
    OperationSuboperation.COS: lambda d: math.cos(math.radians(d)),
    OperationSuboperation.TAN: lambda d: math.tan(math.radians(d)),
    OperationSuboperation.ASIN: lambda x: math.degrees(math.asin(x)),
    OperationSuboperation.ACOS: lambda x: math.degrees(math.acos(x)),
    OperationSuboperation.ATAN: lambda x: math.degrees(math.atan(x)),
}


def _apply_python_op(op: _PythonOp, *args: MlogNumberLiteral):
    result = op(*(arg.value for arg in args))

    if isinstance(result, int):
        result = _wrap_long(result)

    return _python_op_return_value_to_mlog_expr(result)


def _python_op_return_value_to_mlog_expr(val: _PythonOpReturnValue) -> MlogExpr:
    if isinstance(val, bool):
        return MlogBoolLiteral(val)

    return MlogNumberLiteral(val)


@_add_opt_func
def _fold_constants(instrs: tuple[MlogItem, ...]) -> tuple[MlogItem, ...]:
    new_instrs = list(instrs)
    for i, instr in enumerate(instrs):
        if (
            not isinstance(instr, Instruction)
            or instr.type is not InstructionType.OPERATION
            or not isinstance(instr.suboperation, OperationSuboperation)
        ):
            continue

        args = instr.args[1:]
        if not all(isinstance(arg, MlogNumberLiteral) for arg in args):
            continue
        args = cast("list[MlogNumberLiteral]", args)

        python_op = MLOG_TO_PY_OP_MAP.get(instr.suboperation)
        if python_op is None:
            continue

        try:
            result = _apply_python_op(python_op, *args)
        except (ZeroDivisionError, OverflowError, ValueError):
            # some of them can probably be replaced with null
            # but whatever, these are edge cases anyway
            continue

        new_instr = Instruction(
            InstructionType.SET, None, (), (instr.args[0], result)
        )

        new_instrs[i] = new_instr

    return tuple(new_instrs)
