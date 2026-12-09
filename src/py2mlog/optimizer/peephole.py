import logging
import re
from collections import deque
from collections.abc import Callable

from py2mlog.compiler.error import CompilerError, CompilerErrorType
from py2mlog.mlog.instruction import Instruction, Label, MlogItem
from py2mlog.mlog.instruction_types import InstructionType
from py2mlog.mlog.mlog_expressions import (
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
