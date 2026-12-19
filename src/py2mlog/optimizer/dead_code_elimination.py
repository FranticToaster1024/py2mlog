from collections.abc import Callable

from py2mlog.mlog.instruction import Instruction, MlogItem
from py2mlog.mlog.mlog_store_ctx_indexes import get_store_ctx_indexes
from py2mlog.optimizer.data_flow_analysis.basic_block import (
    parse_to_live_basic_blocks,
)
from py2mlog.optimizer.data_flow_analysis.liveness_analysis import (
    run_liveness_analysis,
)
from py2mlog.optimizer.utils import Instructions

type _OptFunc = Callable[[Instructions], Instructions]

_opts: list[_OptFunc] = []


def _add_opt_func(f: _OptFunc) -> _OptFunc:
    _opts.append(f)
    return f


def dead_code_elimination(instrs: Instructions) -> Instructions:
    for opt in _opts:
        instrs = opt(instrs)

    return instrs


@_add_opt_func
def _remove_unreachable_code(
    instrs: Instructions,
) -> Instructions:
    blocks = parse_to_live_basic_blocks(instrs)
    if blocks is None:
        return instrs

    new_instrs: list[MlogItem] = []
    for block in blocks:
        if block.label:
            new_instrs.append(block.label)

        new_instrs.extend(block.instrs)

    return tuple(new_instrs)


@_add_opt_func
def _remove_useless_store(instrs: Instructions) -> Instructions:
    live_vars_after_table = run_liveness_analysis(instrs)

    if live_vars_after_table is None:
        return instrs

    new_instrs: list[MlogItem | None] = list(instrs)

    for i, (instr, live_vars_after) in enumerate(live_vars_after_table):
        if not isinstance(instr, Instruction):
            continue

        store_ctx_indexes = get_store_ctx_indexes(instr)
        if store_ctx_indexes and not any(
            instr.args[i] in live_vars_after for i in store_ctx_indexes
        ):
            new_instrs[i] = None

    return tuple(e for e in new_instrs if e is not None)
