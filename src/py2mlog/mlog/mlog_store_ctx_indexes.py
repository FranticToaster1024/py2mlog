from py2mlog.compiler.error import CompilerError, CompilerErrorType
from py2mlog.mlog.instruction import Instruction
from py2mlog.mlog.instruction_types import InstructionType
from py2mlog.mlog.mlog_expressions import MlogVar
from py2mlog.mlog.suboperations import (
    CutsceneSuboperation,
    FlushMessageSuboperation,
    Suboperation,
    UnitControlSuboperation,
    UnitLocateSuboperation,
)

type _Indexes = tuple[int, ...]


MLOG_STORE_CTX_INDEXES_MAP: dict[
    InstructionType, _Indexes | dict[Suboperation, _Indexes]
] = {
    InstructionType.READ: (0,),
    InstructionType.GET_LINK: (0,),
    InstructionType.RADAR: (2,),  # subop and sel param not counted
    InstructionType.SENSOR: (0,),
    InstructionType.SET: (0,),
    InstructionType.OPERATION: (0,),
    InstructionType.LOOKUP: (0,),
    InstructionType.PACK_COLOR: (0,),
    InstructionType.UNPACK_COLOR: (0, 1, 2, 3),
    InstructionType.SELECT: (0,),
    InstructionType.UNIT_CONTROL: {
        UnitControlSuboperation.GET_BLOCK: (2, 3, 4),
        UnitControlSuboperation.WITHIN: (3,),
    },
    # filler isn't counted in args
    InstructionType.UNIT_RADAR: (1,),
    InstructionType.UNIT_LOCATE: {
        UnitLocateSuboperation.ORE: (1, 2, 3),
        UnitLocateSuboperation.BUILDING: (1, 2, 3, 4),
        UnitLocateSuboperation.SPAWN: (0, 1, 2, 3),
        UnitLocateSuboperation.DAMAGED: (0, 1, 2, 3),
    },
    InstructionType.GET_BLOCK: (0,),
    InstructionType.SPAWN_UNIT: (5,),
    InstructionType.SPAWN_BULLET: (0,),
    InstructionType.WEATHER_SENSE: (0,),
    InstructionType.FLUSH_MESSAGE: {
        FlushMessageSuboperation.NOTIFY: (0,),
        FlushMessageSuboperation.ANNOUNCE: (1,),
        FlushMessageSuboperation.TOAST: (1,),
        FlushMessageSuboperation.MISSION: (0,),
    },
    InstructionType.CUTSCENE: {
        CutsceneSuboperation.ACTIVE: (0,),
        CutsceneSuboperation.GET_HUD: (0,),
    },
    InstructionType.FETCH: (0,),
    InstructionType.GET_FLAG: (0,),
}


def get_store_ctx_indexes(instr: Instruction) -> tuple[int, ...]:
    val = MLOG_STORE_CTX_INDEXES_MAP.get(instr.type, ())
    if isinstance(val, tuple):
        return val

    if instr.suboperation is None:
        raise CompilerError(
            CompilerErrorType.INTERNAL,
            None,
            err="Bad mlog store ctx indexes map",
        )

    return val.get(instr.suboperation, ())


def get_instr_load_store(
    instr: Instruction,
) -> tuple[set[MlogVar], set[MlogVar]]:
    store_ctx_indexes = set(get_store_ctx_indexes(instr))

    # read from in this instruction
    load: set[MlogVar] = set()
    # written to in this instruction
    store: set[MlogVar] = set()
    for i, arg in enumerate(instr.args):
        if not isinstance(arg, MlogVar):
            continue

        if i not in store_ctx_indexes:
            load.add(arg)
        else:
            store.add(arg)

    return (load, store)


MLOG_STORE_CTX_INSTRS_WITH_SIDE_EFFECT: set[InstructionType] = {
    InstructionType.SPAWN_UNIT,
    InstructionType.SPAWN_BULLET,
    InstructionType.FLUSH_MESSAGE,
    InstructionType.CUTSCENE,
}


def check_store_ctx_instr_has_side_effect(instr: Instruction) -> bool:
    """
    Only for instruction types with a store ctx argument.
    """
    return instr.type in MLOG_STORE_CTX_INSTRS_WITH_SIDE_EFFECT
