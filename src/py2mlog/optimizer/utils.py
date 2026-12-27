import logging
from collections import deque
from collections.abc import Callable, Generator, Iterable
from itertools import islice

from py2mlog.compiler.error import CompilerError, CompilerErrorType
from py2mlog.mlog import codegen
from py2mlog.mlog.instruction import Instruction, Label, MlogItem
from py2mlog.mlog.instruction_types import InstructionType
from py2mlog.mlog.mlog_expressions import (
    LabelRef,
    MlogArg,
    MlogBoolLiteral,
    MlogBuiltin,
    MlogColorLiteral,
    MlogNumberLiteral,
    MlogStringLiteral,
    MlogVar,
)

type Instructions = tuple[MlogItem, ...]


type OptFunc = Callable[[Instructions], tuple[Instructions, bool]]
"""'bool' in return value represents whether the optimization pass made any changes."""


logger = logging.getLogger(__name__)


def run_opt_passes(
    instrs: Instructions, passes: Iterable[OptFunc]
) -> tuple[Instructions, bool]:
    """Returns (instrs, changed)."""
    changed = False
    for pass_ in passes:
        instrs, _changed = pass_(instrs)
        if _changed:
            changed = _changed
            logger.debug("Pass '%s' reported changes.", pass_.__name__)

    return (instrs, changed)


# Function adapted from python itertools docs "sliding_window()" recipe
# https://docs.python.org/3/library/itertools.html#itertools-recipes
def mlog_item_sliding_window(
    iterable: Iterable[MlogItem], n: int
) -> Generator[tuple[MlogItem, ...], None, None]:
    "Collect Ml into overlapping fixed-length chunks or blocks."
    # sliding_window('ABCDEFG', 3) → ABC BCD CDE DEF EFG
    iterator = iter(iterable)
    window = deque(islice(iterator, n - 1), maxlen=n)
    for x in iterator:
        window.append(x)
        yield tuple(window)


# https://github.com/Anuken/Mindustry/blob/19a0f40d44514f4802a8b79770456e7e32e34da0/core/src/mindustry/logic/LExecutor.java#L1072
PRINT_FLOAT_EPSILON = 0.00001


def mlog_expr_as_print_str(e: MlogArg) -> str | None:
    if isinstance(e, LabelRef):
        raise CompilerError(
            CompilerErrorType.INTERNAL,
            None,
            err=f"Called 'mlog_expr_as_print_str' with 'LabelRef': '{e}'",
        )

    # TODO: do something about the color literals
    if isinstance(e, (MlogVar, MlogColorLiteral)):
        return None
    if isinstance(e, MlogBoolLiteral):
        return str(int(e.value))
    if isinstance(e, MlogBuiltin):
        return e.name
    # generate str instead of 'str'
    if isinstance(e, MlogStringLiteral):
        return e.value

    if (
        isinstance(e, MlogNumberLiteral)
        and isinstance(e.value, float)
        and abs(e.value - round(e.value)) < PRINT_FLOAT_EPSILON
    ):
        return str(round(e.value))
    return codegen.arg_to_str(e)


def get_jump_target_name(instr: Instruction) -> str:
    if instr.type != InstructionType.JUMP:
        raise CompilerError(
            CompilerErrorType.INTERNAL,
            None,
            err="Called 'get_jump_target_name()' with non-jump instruction.",
        )

    if not isinstance(instr.args[0], LabelRef):
        raise CompilerError(
            CompilerErrorType.INTERNAL,
            None,
            err=f"Unlabelled jump '{instr}'. "
            f"First arg not instance of '{LabelRef.__name__}'",
        )

    return instr.args[0].name


def generate_jump_label_map(
    instrs: Instructions,
) -> dict[str, list[Instruction]]:
    """
    Returns a dict with label name as key,
    and list of jumps pointing to that label as value.
    """
    jump_label_map: dict[str, list[Instruction]] = {}

    # fill labels
    for instr in instrs:
        if isinstance(instr, Label):
            if instr.name in jump_label_map:
                raise CompilerError(
                    CompilerErrorType.INTERNAL,
                    None,
                    err=f"Duplicate labels in generated mlog with name '{instr.name}'.",
                )

            jump_label_map[instr.name] = []

    # fill jumps
    for instr in instrs:
        if (
            isinstance(instr, Instruction)
            and instr.type == InstructionType.JUMP
        ):
            label_name = get_jump_target_name(instr)

            jump_label_map_entry = jump_label_map.get(label_name)
            if jump_label_map_entry is None:
                raise CompilerError(
                    CompilerErrorType.INTERNAL,
                    None,
                    err=f"Jump to '{label_name}' with no matching label.",
                )
            jump_label_map_entry.append(instr)

    return jump_label_map
