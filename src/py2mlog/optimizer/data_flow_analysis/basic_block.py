from __future__ import annotations

from collections import deque
from typing import TYPE_CHECKING

from py2mlog.compiler.error import CompilerError, CompilerErrorType
from py2mlog.mlog.instruction import Instruction, Label
from py2mlog.mlog.instruction_types import InstructionType
from py2mlog.mlog.mlog_expressions import LabelRef, MlogBuiltin
from py2mlog.mlog.mlog_store_ctx_indexes import get_store_ctx_indexes
from py2mlog.mlog.suboperations import ConditionOpSuboperation

if TYPE_CHECKING:
    from py2mlog.optimizer.utils import Instructions


class BasicBlock:
    def __init__(self, label: Label | None = None):
        self._children: tuple[BasicBlock, ...] = ()

        self._instrs: tuple[Instruction, ...] = ()

        self._label: Label | None = label

        self._id: int | None = None
        self._is_set = False

    def set(
        self, instrs: tuple[Instruction, ...], id_: int, *children: BasicBlock
    ) -> None:
        """Finalise fields. Can only be called once."""
        if self._is_set:
            raise CompilerError(
                CompilerErrorType.INTERNAL,
                None,
                err="Called '.set()' on BasicBlock multiple times.",
            )
        self._is_set = True

        self._id = id_
        self._instrs = instrs
        self._children = children

    @property
    def id(self) -> int:
        if not self._is_set or self._id is None:
            raise CompilerError(
                CompilerErrorType.INTERNAL,
                None,
                err="Accessed '.id' on BasicBlock before finalizing values with '.set()'.",
            )

        return self._id

    @property
    def label(self) -> Label | None:
        # label is set in __init__ not .set()
        # so we don't need to check ._is_set
        return self._label

    @property
    def instrs(self) -> tuple[Instruction, ...]:
        if not self._is_set:
            raise CompilerError(
                CompilerErrorType.INTERNAL,
                None,
                err="Accessed '.instrs' on BasicBlock before finalizing values with '.set()'.",
            )

        return self._instrs

    @property
    def children(self) -> tuple[BasicBlock, ...]:
        if not self._is_set:
            raise CompilerError(
                CompilerErrorType.INTERNAL,
                None,
                err="Accessed '.children' on BasicBlock before finalizing values with '.set()'.",
            )

        return self._children

    def __hash__(self) -> int:
        if not self._is_set:
            raise CompilerError(
                CompilerErrorType.INTERNAL,
                None,
                err="Attempted to hash BasicBlock before finalizing values with '.set()'.",
            )

        return super().__hash__()


def parse_to_basic_blocks(
    instrs: Instructions,
) -> BasicBlock | None:
    """
    Returns None if unable to determine basic blocks.
    Otherwise, returns the starting basic block.
    """
    label_to_block_map: dict[Label, BasicBlock] = {}
    for instr in instrs:
        if isinstance(instr, Label):
            label_to_block_map[instr] = BasicBlock(instr)

    start_block = curr_block = BasicBlock()

    instr_buf: list[Instruction] = []

    id_ = 0

    def set_curr_block(*children: BasicBlock) -> None:
        nonlocal id_, instr_buf
        curr_block.set(tuple(instr_buf), id_, *children)
        id_ += 1
        instr_buf = []

    for instr in instrs:
        if isinstance(instr, Label):
            label_block = label_to_block_map[instr]
            set_curr_block(label_block)
            curr_block = label_block
            continue

        # TODO: deal with func return
        if any(
            isinstance((arg := instr.args[i]), MlogBuiltin)
            and arg.name == "counter"
            for i in get_store_ctx_indexes(instr)
        ):
            return

        instr_buf.append(instr)

        if instr.type is InstructionType.STOP:
            set_curr_block()
            curr_block = BasicBlock()

        elif instr.type is InstructionType.END:
            set_curr_block(start_block)
            curr_block = BasicBlock()

        elif instr.type is InstructionType.JUMP:
            if not isinstance(instr.args[0], LabelRef):
                return

            new_block = BasicBlock()
            label_block = label_to_block_map[Label(instr.args[0].name)]
            set_curr_block(
                *(
                    ()
                    if instr.suboperation is ConditionOpSuboperation.ALWAYS
                    else (new_block,)
                ),
                label_block,
            )
            curr_block = new_block

    set_curr_block(start_block)

    return start_block


def collect_live_basic_blocks(start_block: BasicBlock) -> list[BasicBlock]:
    stack: deque[BasicBlock] = deque([start_block])
    visited: set[BasicBlock] = set()

    while stack:
        block = stack.pop()
        visited.add(block)
        stack.extend(c for c in block.children if c not in visited)

    out = sorted(visited, key=lambda b: b.id)
    if start_block is not out[0]:
        raise CompilerError(
            CompilerErrorType.INTERNAL,
            None,
            err="'start_block' was not first in sorted live basic blocks.",
        )

    return out


def parse_to_live_basic_blocks(
    instrs: Instructions,
) -> list[BasicBlock] | None:
    """
    Returns None if unable to determine basic blocks.
    Otherwise, returns sorted basic blocks.
    """
    blocks = parse_to_basic_blocks(instrs)
    if blocks is None:
        return None

    return collect_live_basic_blocks(blocks)
