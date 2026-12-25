import dataclasses
from typing import cast

from py2mlog.compiler.error import CompilerError, CompilerErrorType
from py2mlog.mlog.instruction import Instruction, MlogItem
from py2mlog.mlog.instruction_types import InstructionType
from py2mlog.mlog.mlog_expressions import MlogLiteral, MlogVar
from py2mlog.mlog.mlog_store_ctx_indexes import (
    get_instr_load_store,
    get_store_ctx_indexes,
)
from py2mlog.optimizer.data_flow_analysis.reaching_definitions_analysis import (
    EntryDefInstr,
    run_reaching_definitions_analysis,
)
from py2mlog.optimizer.utils import Instructions


def constant_propagation(instrs: Instructions) -> tuple[Instructions, bool]:
    use_def_chain = run_reaching_definitions_analysis(instrs)
    if use_def_chain is None:
        return (instrs, False)

    new_instrs: list[MlogItem] = list(instrs)
    changed = False

    for i, instr in enumerate(instrs):
        if not isinstance(instr, Instruction):
            continue

        used_vars, _ = get_instr_load_store(instr)

        consts: dict[MlogVar, MlogLiteral | None] = {}

        for used_var in used_vars:
            defs = use_def_chain.get((instr, used_var))
            # explicit is not None
            if defs is None or not defs:
                continue

            if not all(def_v == used_var for _, def_v in defs):
                raise CompilerError(
                    CompilerErrorType.INTERNAL,
                    None,
                    err="Matching 'def's of 'use' have mismatching vars.",
                )

            if any(isinstance(def_i, EntryDefInstr) for def_i, _ in defs):
                continue
            defs = cast("tuple[tuple[Instruction, MlogVar]]", defs)

            if not all(
                def_i.type is InstructionType.SET and def_v == def_i.args[0]
                for def_i, def_v in defs
            ):
                continue

            values = {def_i.args[1] for def_i, _ in defs}
            if len(values) != 1:
                continue

            const = values.pop()
            if not isinstance(const, MlogLiteral):
                continue

            consts[used_var] = const

        store_ctx_indexes = set(get_store_ctx_indexes(instr))
        new_args = tuple(
            # consts.get(arg, arg) should be sufficient
            # but pyright is being pyright so
            consts.get(arg, arg)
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
