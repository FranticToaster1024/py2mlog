from __future__ import annotations

from collections import deque
from typing import TYPE_CHECKING, Self, overload

from py2mlog.compiler.error import CompilerError, CompilerErrorType
from py2mlog.mlog.instruction import Instruction, Label
from py2mlog.mlog.instruction_types import InstructionType
from py2mlog.mlog.mlog_expressions import LabelRef, MlogBuiltin
from py2mlog.mlog.mlog_store_ctx_indexes import get_store_ctx_indexes
from py2mlog.mlog.suboperations import ConditionOpSuboperation

if TYPE_CHECKING:
    from py2mlog.optimizer.utils import Instructions


class _Deferred[T]:
    def __set_name__(self, _: type[BasicBlock], name: str) -> None:
        self.public_name = name
        self.private_name = f"_{name}"

    @overload
    def __get__(self, obj: None, _: type[BasicBlock]) -> Self: ...
    @overload
    def __get__(
        self, obj: BasicBlock, _: type[BasicBlock] | None = None
    ) -> T: ...

    def __get__(
        self, obj: BasicBlock | None, _: type[BasicBlock] | None = None
    ) -> Self | T:
        if obj is None:
            return self

        if not hasattr(obj, self.private_name):
            raise CompilerError(
                CompilerErrorType.INTERNAL,
                None,
                err=f"Attempted to access attribute '{self.public_name}' before setting it",
            )

        return getattr(obj, self.private_name)

    def __set__(self, obj: BasicBlock, value: T) -> None:
        if hasattr(obj, self.private_name):
            raise CompilerError(
                CompilerErrorType.INTERNAL,
                None,
                err=f"Attempted to set attribute '{self.public_name}' multiple times",
            )

        setattr(obj, self.private_name, value)


class BasicBlock:
    parents = _Deferred[tuple[Self, ...]]()
    children = _Deferred[tuple[Self, ...]]()

    instrs = _Deferred[tuple[Instruction, ...]]()

    id = _Deferred[int]()

    def __init__(self, *, label: Label | None = None) -> None:
        self._label = label

    @property
    def label(self) -> Label | None:
        return self._label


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
            label_to_block_map[instr] = BasicBlock(label=instr)

    start_block = curr_block = BasicBlock()

    instr_buf: list[Instruction] = []

    id_ = 0

    def set_curr_block(*children: BasicBlock) -> None:
        nonlocal id_, instr_buf
        curr_block.instrs = tuple(instr_buf)
        curr_block.id = id_
        curr_block.children = children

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
            label = Label(instr.args[0].name)
            label_block = label_to_block_map[label]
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

    # derive parents
    block_parents: dict[BasicBlock, set[BasicBlock]] = {start_block: set()}
    stack: deque[BasicBlock] = deque([start_block])
    queued: set[BasicBlock] = {start_block}
    while stack:
        block = stack.pop()

        for child in block.children:
            block_parents.setdefault(child, set()).add(block)

        new_children = [c for c in block.children if c not in queued]
        queued.update(new_children)
        stack.extend(new_children)

    for block in queued:
        block.parents = tuple(block_parents[block])

    return start_block


def collect_live_basic_blocks(start_block: BasicBlock) -> list[BasicBlock]:
    stack: deque[BasicBlock] = deque([start_block])
    queued: set[BasicBlock] = {start_block}

    while stack:
        block = stack.pop()
        children = [c for c in block.children if c not in queued]
        queued.update(children)
        stack.extend(children)

    out = sorted(queued, key=lambda b: b.id)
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
