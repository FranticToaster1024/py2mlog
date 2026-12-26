from py2mlog.optimizer.passes.constant_folding import constant_folding
from py2mlog.optimizer.passes.constant_propagation import constant_propagation
from py2mlog.optimizer.passes.copy_propagation import copy_propagation
from py2mlog.optimizer.passes.dead_code_elimination import dead_code_elimination
from py2mlog.optimizer.passes.normalization import normalization
from py2mlog.optimizer.passes.peephole import peephole
from py2mlog.optimizer.utils import OptFunc

ALL_PASSES: tuple[OptFunc, ...] = (
    normalization,
    peephole,
    dead_code_elimination,
    constant_folding,
    constant_propagation,
    copy_propagation,
)
