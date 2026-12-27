import logging
from time import perf_counter

from py2mlog.mlog.instruction import MlogItem
from py2mlog.optimizer.passes import ALL_PASSES
from py2mlog.optimizer.utils import run_opt_passes

logger = logging.getLogger(__name__)


def optimize(
    _instructions: list[MlogItem], /, *, iterations: int
) -> list[MlogItem]:
    st_time = perf_counter()

    instrs = tuple(_instructions)

    changed = False
    for i in range(iterations):
        instrs, changed = run_opt_passes(instrs, ALL_PASSES)

        if not changed:
            logger.debug(
                "Ended optimizer on iteration #%s (no change in iteration).",
                i + 1,
            )
            break

    logger.debug(
        "Optimizer finished in %ss.", round(perf_counter() - st_time, 2)
    )
    return list(instrs)
