from py2mlog.mlog.instruction import Instruction, MlogItem
from py2mlog.mlog.mlog_expressions import MlogVar
from py2mlog.mlog.mlog_store_ctx_indexes import get_store_ctx_indexes
from py2mlog.optimizer.data_flow_analysis.basic_block import (
    BasicBlock,
    parse_to_live_basic_blocks,
)
from py2mlog.optimizer.utils import Instructions


def run_liveness_analysis(
    instrs: Instructions,
) -> list[tuple[MlogItem, set[MlogVar]]] | None:
    """
    Returns None if unable to determine basic blocks.
    Otherwise, returns list[tuple[mlog_item, live_vars_after_mlog_item]].
    """
    blocks = parse_to_live_basic_blocks(instrs)
    if blocks is None:
        return None

    # vars read form before being written to in this block
    # i.e. vars that this block needs
    block_gen_table: dict[BasicBlock, set[MlogVar]] = {}
    # vars written to in this block
    block_kill_table: dict[BasicBlock, set[MlogVar]] = {}

    for block in blocks:
        gen: set[MlogVar] = set()
        kill: set[MlogVar] = set()

        for instr in reversed(block.instrs):
            gen_i, kill_i = _get_instr_gen_kill(instr)
            gen = gen_i | (gen - kill_i)
            kill.update(kill_i)

        block_gen_table[block] = gen
        block_kill_table[block] = kill

    # vars read from before being written to in this block or its children
    # i.e. vars that this block needs
    # + vars that this block's children need which this block doesn't supply
    block_live_in_table: dict[BasicBlock, set[MlogVar]] = {
        b: set() for b in blocks
    }
    # no need to track live_out for all blocks;
    # it is easily computable based on the live_in of its children

    changed = True
    while changed:
        changed = False

        for block in blocks:
            live_out = {
                var for b in block.children for var in block_live_in_table[b]
            }
            live_in = block_gen_table[block] | (
                live_out - block_kill_table[block]
            )

            if live_in != block_live_in_table[block]:
                block_live_in_table[block] = live_in
                changed = True

    live_vars_after_mlog_item: list[tuple[MlogItem, set[MlogVar]]] = []
    for block in blocks:
        live_vars = {
            var for b in block.children for var in block_live_in_table[b]
        }

        _reversed_live_vars_after: list[tuple[MlogItem, set[MlogVar]]] = []
        for instr in reversed(block.instrs):
            _reversed_live_vars_after.append((instr, live_vars.copy()))

            gen_i, kill_i = _get_instr_gen_kill(instr)
            live_vars = gen_i | (live_vars - kill_i)

        if block.label is not None:
            _reversed_live_vars_after.append((block.label, live_vars))

        live_vars_after_mlog_item.extend(reversed(_reversed_live_vars_after))

    # could be bug but usually caused by removing dead basic blocks
    # if instrs != tuple(e[0] for e in live_vars_after_mlog_item):
    #     pass

    return live_vars_after_mlog_item


def _get_instr_gen_kill(
    instr: Instruction,
) -> tuple[set[MlogVar], set[MlogVar]]:
    store_ctx_indexes = set(get_store_ctx_indexes(instr))

    # read from in this instruction
    gen: set[MlogVar] = set()
    # written to in this instruction
    kill: set[MlogVar] = set()
    for i, arg in enumerate(instr.args):
        if not isinstance(arg, MlogVar):
            continue

        if i not in store_ctx_indexes:
            gen.add(arg)
        else:
            kill.add(arg)

    return (gen, kill)
