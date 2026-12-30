import dataclasses
import logging
import re
from collections import deque
from itertools import pairwise

from py2mlog.mlog.instruction import Instruction, Label, MlogItem
from py2mlog.mlog.instruction_types import InstructionType
from py2mlog.mlog.mlog_expressions import (
    MlogLiteral,
    MlogNumberLiteral,
    MlogStringLiteral,
)
from py2mlog.mlog.mlog_store_ctx_indexes import (
    check_store_ctx_instr_has_side_effect,
    get_store_ctx_indexes,
)
from py2mlog.mlog.suboperations import (
    NEGATED_COND_OP_SUBOP_MAP,
    ConditionOpSuboperation,
    OperationSuboperation,
)
from py2mlog.optimizer.utils import (
    Instructions,
    OptFunc,
    generate_jump_label_map,
    get_jump_target_name,
    mlog_expr_as_print_str,
    mlog_item_sliding_window,
    run_opt_passes,
)

logger = logging.getLogger(__name__)


# thanks minpiler <3
_opts: list[OptFunc] = []


def _add_opt_func(f: OptFunc) -> OptFunc:
    _opts.append(f)
    return f


def peephole(instrs: Instructions) -> tuple[Instructions, bool]:
    return run_opt_passes(instrs, _opts)


# probably shitty time complexity
@_add_opt_func
def _merge_prints(instrs: Instructions) -> tuple[Instructions, bool]:
    new_instrs: list[MlogItem | None] = list(instrs)
    del instrs
    changed = False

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
        changed = True

    return (tuple(e for e in new_instrs if e is not None), changed)


@_add_opt_func
def _remove_useless_end_and_wrap_labels(
    instrs: Instructions,
) -> tuple[Instructions, bool]:
    new_instrs = deque(instrs)
    changed = False

    while new_instrs:
        last_instr = new_instrs[-1]

        if (
            isinstance(last_instr, Instruction)
            and last_instr.type == InstructionType.END
        ):
            new_instrs.pop()
            changed = True

        elif isinstance(last_instr, Label):
            # label on last line doesn't wrap properly;
            # see https://github.com/Anuken/Mindustry-Suggestions/issues/6629
            new_instrs.appendleft(new_instrs.pop())
            changed = True

        else:
            break

    return (tuple(new_instrs), changed)


@_add_opt_func
def _remove_unreferenced_labels(
    instrs: Instructions,
) -> tuple[Instructions, bool]:
    jump_label_map = generate_jump_label_map(instrs)

    new_instrs: list[MlogItem] = []
    changed = False

    for instr in instrs:
        if isinstance(instr, Label) and not jump_label_map[instr.name]:
            changed = True
            continue

        new_instrs.append(instr)

    return (tuple(new_instrs), changed)


@_add_opt_func
def _remove_jump_to_next_instr(
    instrs: Instructions,
) -> tuple[Instructions, bool]:
    """
    e.g.
    jump label ...  # <-- remove
    label:  # <-- keep
    """
    new_instrs: list[MlogItem | None] = list(instrs)
    changed = False

    for i, (instr1, instr2) in enumerate(pairwise(instrs)):
        if (
            not isinstance(instr1, Instruction)
            or instr1.type is not InstructionType.JUMP
            or instr1.is_func_call_jump
        ):
            continue

        if (
            not isinstance(instr2, Label)
            or get_jump_target_name(instr1) != instr2.name
        ):
            continue

        new_instrs[i] = None
        changed = True

    return (tuple(e for e in new_instrs if e is not None), changed)


@_add_opt_func
def _invert_jump_wrapping_unconditional_jump(
    instrs: Instructions,
) -> tuple[Instructions, bool]:
    """
    jump l1 ...  # <-- negate this condition and jump to l2 instead
    jump l2 always  # <-- skip
    l1:  # <-- keep
    """
    new_instrs: list[MlogItem | None] = list(instrs)
    changed = False

    for i, (instr1, instr2, instr3) in enumerate(
        mlog_item_sliding_window(instrs, 3)
    ):
        if (
            not isinstance(instr1, Instruction)
            or instr1.type is not InstructionType.JUMP
            or instr1.is_func_call_jump
            or not isinstance(instr1.suboperation, ConditionOpSuboperation)
        ):
            continue

        if (
            not isinstance(instr2, Instruction)
            or instr2.type is not InstructionType.JUMP
            or instr2.suboperation is not ConditionOpSuboperation.ALWAYS
            or instr2.is_func_call_jump
        ):
            continue

        if (
            not isinstance(instr3, Label)
            or get_jump_target_name(instr1) != instr3.name
        ):
            continue

        negated_cond_op_subop = NEGATED_COND_OP_SUBOP_MAP.get(
            instr1.suboperation
        )

        if negated_cond_op_subop is None:
            continue

        new_instrs[i] = dataclasses.replace(
            instr1,
            suboperation=negated_cond_op_subop,
            args=(instr2.args[0], *instr1.args[1:]),
        )
        new_instrs[i + 1] = None
        changed = True

    return (tuple(e for e in new_instrs if e is not None), changed)


@_add_opt_func
def _remove_no_op_instrs(instrs: Instructions) -> tuple[Instructions, bool]:
    """
    Does not remove literal 'noop' instructions for testing purposes.
    """
    new_instrs: list[MlogItem] = []
    changed = False

    for instr in instrs:
        if isinstance(instr, Instruction):
            # e.g.
            # set x x
            # set @counter @counter
            if (
                instr.type is InstructionType.SET
                and instr.args[0] == instr.args[1]
            ):
                changed = True
                continue

            # e.g.
            # op add 0 foo bar
            # getlink "foo" 0
            store_ctx_indexes = get_store_ctx_indexes(instr)
            if (
                store_ctx_indexes
                and not check_store_ctx_instr_has_side_effect(instr)
                and all(isinstance(arg, MlogLiteral) for arg in instr.args)
            ):
                changed = True
                continue

        new_instrs.append(instr)

    return (tuple(new_instrs), changed)


@_add_opt_func
def _simplify_ops(instrs: Instructions) -> tuple[Instructions, bool]:
    new_instrs: list[MlogItem] = []
    changed = False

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
                    changed = True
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
                changed = True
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
                    changed = True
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
                changed = True
                continue

        new_instrs.append(instr)

    return (tuple(new_instrs), changed)


# not really peephole but ¯\_(ツ)_/¯
@_add_opt_func
def _jump_threading(instrs: Instructions) -> tuple[Instructions, bool]:
    new_instrs: list[MlogItem | None] = list(instrs)
    del instrs
    changed = False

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
            new_instrs[i] = dataclasses.replace(
                instr,
                args=(next_instr.args[0], *instr.args[1:]),
            )
            changed = True

    return (tuple(e for e in new_instrs if e is not None), changed)


@_add_opt_func
def _replace_select_always(instrs: Instructions) -> tuple[Instructions, bool]:
    new_instrs: list[MlogItem] = list(instrs)
    changed = False

    for i, instr in enumerate(instrs):
        # select a always _ _ d _
        # ->
        # set a d
        if (
            isinstance(instr, Instruction)
            and instr.type is InstructionType.SELECT
            and instr.suboperation is ConditionOpSuboperation.ALWAYS
        ):
            # note that in 'select always',
            # args is a 2 element tuple, not 5
            # i.e.
            # select a always _ _ d _
            # has args=(a, d)
            # see src/py2mlog/mlog/param_map.py
            new_instrs[i] = dataclasses.replace(
                instr,
                type=InstructionType.SET,
                suboperation=None,
                selectable_args=(),
            )
            changed = True

    return (tuple(new_instrs), changed)
