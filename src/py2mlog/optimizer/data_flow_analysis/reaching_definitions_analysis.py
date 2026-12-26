from collections.abc import Generator, Iterable

from py2mlog.mlog.instruction import Instruction, MlogItem
from py2mlog.mlog.mlog_expressions import MlogVar
from py2mlog.mlog.mlog_store_ctx_indexes import get_instr_load_store
from py2mlog.optimizer.data_flow_analysis.basic_block import (
    BasicBlock,
    parse_to_live_basic_blocks,
)
from py2mlog.optimizer.utils import Instructions


class EntryDefInstr:
    """
    Sentinel that represents an uninitialized variable on program entry.
    Treat as definition with unknown value.
    """


ENTRY_DEF_INSTR = EntryDefInstr()


type _Def = tuple[Instruction | EntryDefInstr, MlogVar]
type _DefsMap = dict[MlogVar, tuple[Instruction | EntryDefInstr, ...]]


def run_reaching_definitions_analysis(
    instrs: Instructions,
) -> Generator[tuple[MlogItem, _DefsMap], None, None] | None:
    """
    Returns None if unable to determine basic blocks.
    Otherwise, returns Generator[tuple[MlogItem, _DefsMap], None, None],
    where _DefsMap = dict[MlogVar, tuple[Instruction | EntryDefInstr, ...]].
    Do not mutate the yielded '_DefsMap's.
    """
    blocks = parse_to_live_basic_blocks(instrs)
    if blocks is None:
        return None

    all_null_defs: set[_Def] = {
        (ENTRY_DEF_INSTR, v) for v in _collect_used_vars(instrs)
    }

    # defs in this block that were not overwritten
    block_gen_table: dict[BasicBlock, set[_Def]] = {}
    # vars overwritten in this block
    block_kill_table: dict[BasicBlock, set[MlogVar]] = {}

    for block in blocks:
        # here we store 'gen' as dict[MlogVar, Instruction] for fast indexing by var
        # this allows us to quickly find which defs were overwritten for building 'kill'
        # note that each MlogVar only has up to 1 def in this block at any point in time
        # hence Instruction, not list[Instruction]
        gen: dict[MlogVar, Instruction | EntryDefInstr] = {}
        # kill doesn't need fast indexing by var
        kill: set[MlogVar] = set()

        for instr in block.instrs:
            _, defined_vars = get_instr_load_store(instr)

            gen_i = dict.fromkeys(defined_vars, instr)
            kill_i = defined_vars

            # i don't really need to pop killed defs from gen
            # since gen_i should overwrite them anyway
            # for killed_var in kill_i:
            #     gen.pop(killed_var)
            gen.update(gen_i)
            kill.update(kill_i)

        block_gen_table[block] = {(i, v) for v, i in gen.items()}
        block_kill_table[block] = kill

    # reaching defs in this block and its predecessors
    # i.e. defs not overwritten in this block
    # + defs not overwritten in this block's predecssors that this block doesn't overwrite
    block_reach_out_table: dict[BasicBlock, set[_Def]] = {
        b: set() for b in blocks
    }

    changed = True
    while changed:
        changed = False

        for i, block in enumerate(blocks):
            reach_in = {
                def_
                for parent in block.parents
                for def_ in block_reach_out_table[parent]
            }
            if i == 0:
                # reach_in of start_block should include null defs
                reach_in.update(all_null_defs)

            reach_out = block_gen_table[block] | (
                {
                    (i, v)
                    for i, v in reach_in
                    if v not in block_kill_table[block]
                }
            )

            if reach_out != block_reach_out_table[block]:
                block_reach_out_table[block] = reach_out
                changed = True

    return _build_defs_reaching_instr(blocks, block_reach_out_table)


def _build_defs_reaching_instr(
    blocks: Iterable[BasicBlock],
    block_reach_out_table: dict[BasicBlock, set[_Def]],
) -> Generator[tuple[MlogItem, _DefsMap], None, None]:
    for block in blocks:
        _reaching_defs = {
            def_ for b in block.parents for def_ in block_reach_out_table[b]
        }

        # we might have different defs from each parent
        # so we can't do dict[MlogVar, Instruction] like before
        _reaching_defs_map: dict[
            MlogVar, list[Instruction | EntryDefInstr]
        ] = {}
        for i, v in _reaching_defs:
            _reaching_defs_map.setdefault(v, []).append(i)

        reaching_defs_map = {v: tuple(i) for v, i in _reaching_defs_map.items()}

        if block.label is not None:
            yield (block.label, reaching_defs_map)

        for instr in block.instrs:
            yield (instr, reaching_defs_map)

            _, instr_defs = get_instr_load_store(instr)

            gen_i = dict.fromkeys(instr_defs, (instr,))

            # no need to compute kill_i for this, we can just pop with fallback
            for def_ in instr_defs:
                reaching_defs_map.pop(def_, None)
            reaching_defs_map.update(gen_i)


def _collect_used_vars(instrs: Instructions) -> set[MlogVar]:
    uses: set[MlogVar] = set()
    for instr in instrs:
        if not isinstance(instr, Instruction):
            continue

        used_vars, _ = get_instr_load_store(instr)
        uses.update(used_vars)

    return uses
