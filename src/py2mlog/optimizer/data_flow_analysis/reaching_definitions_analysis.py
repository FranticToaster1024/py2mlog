from py2mlog.mlog.instruction import Instruction
from py2mlog.mlog.mlog_expressions import MlogVar
from py2mlog.mlog.mlog_store_ctx_indexes import get_instr_load_store
from py2mlog.optimizer.data_flow_analysis.basic_block import (
    BasicBlock,
    parse_to_live_basic_blocks,
)
from py2mlog.optimizer.utils import Instructions


class NullDefInstr:
    """
    Sentinel that represents a null definition instruction.
    Similar to 'set var null'.
    """


NULL_DEF_INSTR = NullDefInstr()


type _Use = tuple[Instruction, MlogVar]
type _Def = tuple[Instruction | NullDefInstr, MlogVar]


def run_reaching_definitions_analysis(
    instrs: Instructions,
) -> dict[_Use, tuple[_Def, ...]] | None:
    """
    Returns None if unable to determine basic blocks.
    Otherwise, returns dict[Use, tuple[Def, ...]],
    where Use = tuple[Instruction, MlogVar]
    and Def = tuple[Instruction | NullDefInstr, MlogVar].
    """
    blocks = parse_to_live_basic_blocks(instrs)
    if blocks is None:
        return None

    # defs not overwritten in this block
    block_gen_table: dict[BasicBlock, set[_Def]] = {}
    # defs overwritten in this block
    block_kill_table: dict[BasicBlock, set[_Def]] = {}

    for block in blocks:
        # here we store 'gen' as dict[MlogVar, Instruction] for fast indexing by var
        # this allows us to quickly find which defs were overwritten for building 'kill'
        # note that each MlogVar only has up to 1 def in this block at any point in time
        # hence Instruction, not list[Instruction]
        gen: dict[MlogVar, Instruction] = {}
        # kill doesn't need fast indexing by var
        kill: set[_Def] = set()

        for instr in reversed(block.instrs):
            _, vars_ = get_instr_load_store(instr)

            gen_i = dict.fromkeys(vars_, instr)
            kill_i = {(gen[var], var) for var in vars_ if var in gen}

            # i don't really need to pop killed defs from gen
            # since gen_i should overwrite them anyway
            # for _, killed_var in kill_i:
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

        for block in blocks:
            parent_reach_outs = [
                block_reach_out_table[b] for b in block.parents
            ]
            reach_in = {
                def_ for reach_out in parent_reach_outs for def_ in reach_out
            }

            # important!
            # we must add null as an option
            # for all vars that don't have a def on all branches
            vars_on_all_branches: set[MlogVar] = (
                set()
                if not parent_reach_outs
                else set[MlogVar].intersection(
                    *(
                        {v for _, v in reach_out}
                        for reach_out in parent_reach_outs
                    )
                )
            )
            # vars on any branch - vars on all branches
            for var in {v for _, v in reach_in} - vars_on_all_branches:
                reach_in.add((NULL_DEF_INSTR, var))

            reach_out = block_gen_table[block] | (
                reach_in - block_kill_table[block]
            )

            if reach_out != block_reach_out_table[block]:
                block_reach_out_table[block] = reach_out
                changed = True

    use_def_chain: dict[_Use, tuple[_Def, ...]] = {}
    for block in blocks:
        _reaching_defs = {
            def_ for b in block.parents for def_ in block_reach_out_table[b]
        }

        # we might have different defs from each parent
        # so we can't do dict[MlogVar, Instruction] like before
        _reaching_defs_map: dict[MlogVar, list[Instruction | NullDefInstr]] = {}
        for i, v in _reaching_defs:
            _reaching_defs_map.setdefault(v, []).append(i)

        reaching_defs_map = {v: tuple(i) for v, i in _reaching_defs_map.items()}

        for instr in block.instrs:
            instr_uses, instr_defs = get_instr_load_store(instr)

            for var in instr_uses:
                defs = reaching_defs_map.get(var)
                if defs is not None:
                    use_def_chain[(instr, var)] = tuple(
                        (def_, var) for def_ in defs
                    )

            gen_i = dict.fromkeys(instr_defs, (instr,))

            # no need to compute kill_i for this, we can just pop with fallback
            for def_ in instr_defs:
                reaching_defs_map.pop(def_, None)
            reaching_defs_map.update(gen_i)

    return use_def_chain
