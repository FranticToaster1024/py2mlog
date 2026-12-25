import dataclasses

from py2mlog.mlog.instruction import Instruction, MlogItem
from py2mlog.mlog.mlog_expressions import MlogBoolLiteral, MlogNumberLiteral
from py2mlog.optimizer.utils import Instructions, OptFunc, run_opt_passes

_opts: list[OptFunc] = []


def _add_opt_func(f: OptFunc) -> OptFunc:
    _opts.append(f)
    return f


def normalization(instrs: Instructions) -> tuple[Instructions, bool]:
    return run_opt_passes(instrs, _opts)


@_add_opt_func
def _replace_bool_with_int(instrs: Instructions) -> tuple[Instructions, bool]:
    new_instrs: list[MlogItem] = []
    changed = False

    for instr in instrs:
        if not isinstance(instr, Instruction):
            new_instrs.append(instr)
            continue

        new_instrs.append(
            dataclasses.replace(
                instr,
                args=tuple(
                    MlogNumberLiteral(int(e.value))
                    if isinstance(e, MlogBoolLiteral)
                    else e
                    for e in instr.args
                ),
            )
        )
        changed = True

    return (tuple(new_instrs), changed)
