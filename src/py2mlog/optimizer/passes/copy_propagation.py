import dataclasses
from collections import Counter
from typing import cast

from py2mlog.mlog.instruction import Instruction
from py2mlog.mlog.instruction_types import InstructionType
from py2mlog.mlog.mlog_expressions import MlogVar
from py2mlog.mlog.mlog_store_ctx_indexes import (
    get_instr_load_store,
    get_store_ctx_indexes,
)
from py2mlog.optimizer.data_flow_analysis.reaching_definitions_analysis import (
    EntryDefInstr,
    run_reaching_definitions_analysis,
)
from py2mlog.optimizer.utils import Instructions


def copy_propagation(instrs: Instructions) -> tuple[Instructions, bool]:
    defs_reaching_mlog_items = run_reaching_definitions_analysis(instrs)
    if defs_reaching_mlog_items is None:
        return (instrs, False)

    copy_instr_idx_val_reaching_defs_map: dict[
        Instruction, tuple[Instruction | EntryDefInstr, ...]
    ] = {}
    for instr, defs_map in defs_reaching_mlog_items:
        if (
            not isinstance(instr, Instruction)
            or instr.type is not InstructionType.SET
        ):
            continue

        val = instr.args[1]
        if not isinstance(val, MlogVar):
            continue

        copy_instr_idx_val_reaching_defs_map[instr] = defs_map[val]

    new_instrs = [i for i, _ in defs_reaching_mlog_items]
    changed = False

    for i, (instr, defs_map) in enumerate(defs_reaching_mlog_items):
        if not isinstance(instr, Instruction):
            continue

        used_vars, _ = get_instr_load_store(instr)

        substituted_vars: dict[MlogVar, MlogVar] = {}

        for used_var in used_vars:
            defs = defs_map.get(used_var)
            # explicit is not None
            if defs is None or not defs:
                continue

            if any(isinstance(def_i, EntryDefInstr) for def_i in defs):
                continue
            defs = cast("tuple[Instruction, ...]", defs)

            if not all(
                def_i.type is InstructionType.SET and used_var == def_i.args[0]
                for def_i in defs
            ):
                continue

            values = {def_i.args[1] for def_i in defs}
            if len(values) != 1:
                continue

            val = values.pop()
            if not isinstance(val, MlogVar):
                continue

            if not all(
                _unordered_tuple_equal_by_element_identity(
                    defs_map[val], copy_instr_idx_val_reaching_defs_map[def_]
                )
                for def_ in defs
            ):
                continue

            substituted_vars[used_var] = val

        store_ctx_indexes = set(get_store_ctx_indexes(instr))
        new_args = tuple(
            # consts.get(arg, arg) should be sufficient
            # but pyright is being pyright so
            substituted_vars.get(arg, arg)
            # don't replace store ctx:
            # e.g. with
            # set x 10
            # op add x x 20
            # propagate x and get:
            # -> op add x 10 20
            # instead of
            # -> op add 10 10 20
            if isinstance(arg, MlogVar) and i not in store_ctx_indexes
            else arg
            for i, arg in enumerate(instr.args)
        )

        if instr.args != new_args:
            new_instrs[i] = dataclasses.replace(instr, args=new_args)
            changed = True

    return (tuple(new_instrs), changed)


def _unordered_tuple_equal_by_element_identity[T](
    a: tuple[T, ...], b: tuple[T, ...]
) -> bool:
    if len(a) != len(b):
        return False
    return Counter(id(e) for e in a) == Counter(id(e) for e in b)
