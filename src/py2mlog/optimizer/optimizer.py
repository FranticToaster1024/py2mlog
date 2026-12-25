import logging
from time import perf_counter

from py2mlog.mlog.instruction import MlogItem
from py2mlog.optimizer.passes import ALL_PASSES

logger = logging.getLogger(__name__)


def optimize(
    _instructions: list[MlogItem], /, *, iterations: int
) -> list[MlogItem]:
    st_time = perf_counter()

    instrs = tuple(_instructions)

    changed = False
    for i in range(iterations):
        for pass_ in ALL_PASSES:
            instrs, _changed = pass_(instrs)
            if _changed:
                changed = True

        if not changed:
            logger.debug(
                "Ended optimizer on iteration #%s (no change in iteration).", i
            )
            break

    logger.debug(
        "Optimizer finished in %ss.", round(perf_counter() - st_time, 2)
    )
    return list(instrs)
