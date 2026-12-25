from py2mlog.mlog.instruction import Instruction, MlogItem
from py2mlog.mlog.mlog_store_ctx_indexes import get_store_ctx_indexes
from py2mlog.optimizer.data_flow_analysis.basic_block import (
    parse_to_live_basic_blocks,
)
from py2mlog.optimizer.data_flow_analysis.liveness_analysis import (
    run_liveness_analysis,
)
from py2mlog.optimizer.utils import Instructions, OptFunc, run_opt_passes

_opts: list[OptFunc] = []


def _add_opt_func(f: OptFunc) -> OptFunc:
    _opts.append(f)
    return f


def dead_code_elimination(instrs: Instructions) -> tuple[Instructions, bool]:
    return run_opt_passes(instrs, _opts)


@_add_opt_func
def _remove_unreachable_code(instrs: Instructions) -> tuple[Instructions, bool]:
    blocks = parse_to_live_basic_blocks(instrs)
    if blocks is None:
        return (instrs, False)

    new_instrs: list[MlogItem] = []
    for block in blocks:
        if block.label:
            new_instrs.append(block.label)

        new_instrs.extend(block.instrs)

    # removing unreachable code only removes, doesn't modify
    # so checking len should be ok
    return (tuple(new_instrs), len(instrs) == len(new_instrs))


@_add_opt_func
def _remove_dead_store(instrs: Instructions) -> tuple[Instructions, bool]:
    live_vars_after_table = run_liveness_analysis(instrs)

    if live_vars_after_table is None:
        return (instrs, False)

    new_instrs: list[MlogItem | None] = [i for i, _ in live_vars_after_table]
    changed = False

    for i, (instr, live_vars_after) in enumerate(live_vars_after_table):
        if not isinstance(instr, Instruction):
            continue

        store_ctx_indexes = get_store_ctx_indexes(instr)
        if store_ctx_indexes and not any(
            instr.args[j] in live_vars_after for j in store_ctx_indexes
        ):
            new_instrs[i] = None
            changed = True

    return (tuple(e for e in new_instrs if e is not None), changed)
