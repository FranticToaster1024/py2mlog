import dataclasses
import logging
from collections.abc import Callable
from time import perf_counter

from py2mlog.mlog.instruction import Instruction, MlogItem
from py2mlog.mlog.mlog_expressions import MlogBoolLiteral, MlogNumberLiteral
from py2mlog.optimizer.constant_folding import constant_folding
from py2mlog.optimizer.constant_propagation import constant_propagation
from py2mlog.optimizer.dead_code_elimination import dead_code_elimination
from py2mlog.optimizer.peephole import peephole
from py2mlog.optimizer.utils import Instructions

logger = logging.getLogger(__name__)


type _OptFunc = Callable[[Instructions], Instructions]
_opts: list[_OptFunc] = []


def add_opt_func(f: _OptFunc) -> _OptFunc:
    _opts.append(f)
    return f


def optimize(
    _instructions: list[MlogItem], /, *, iterations: int
) -> list[MlogItem]:
    st_time = perf_counter()

    instrs = tuple(_instructions)

    # start_len = len(instrs)
    # last_len = start_len
    for _ in range(iterations):
        # TODO: replace this with a more scalable design
        instrs = peephole(instrs)
        instrs = dead_code_elimination(instrs)
        instrs = constant_propagation(instrs)
        instrs = constant_folding(instrs)

        instrs = _replace_bool_with_int(instrs)

        # # TODO: track change instead of instr count
        # if len(instrs) == last_len:
        #     logger.debug(
        #         "Ended optimizer on iteration #%s (no change in iteration).",
        #         i,
        #     )
        #     break

        # last_len = len(instrs)

    logger.debug(
        "Optimizer finished in %ss.", round(perf_counter() - st_time, 2)
    )
    return list(instrs)


@add_opt_func
def _replace_bool_with_int(instrs: Instructions) -> Instructions:
    new_instrs: list[MlogItem] = []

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

    return tuple(new_instrs)
