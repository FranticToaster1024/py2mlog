from collections.abc import Sequence
from dataclasses import dataclass
from enum import Enum, auto
from typing import Any, Protocol


class HasPosition(Protocol):
    lineno: int
    col_offset: int
    end_lineno: int | None
    end_col_offset: int | None


class CompilerErrorType(Enum):
    UNSUPPORTED = auto()
    SYNTAX = auto()
    BAD_CALL = auto()
    BAD_ASSIGN = auto()
    BAD_IMPORT = auto()
    UNKNOWN_ATTRIBUTE = auto()
    BAD_DIRECTIVE = auto()
    INTERNAL = auto()
    INTERNAL_COMP_TGT_NEED_INPUT_EXPR = auto()


_ERR_DESCRIPTIONS = {
    CompilerErrorType.UNSUPPORTED: "Unsupported feature: {feature}.",
    CompilerErrorType.SYNTAX: "Syntax error: {err}.",
    CompilerErrorType.BAD_CALL: "Invalid function call: {err}.",
    CompilerErrorType.BAD_ASSIGN: "Invalid assignment: {err}",
    CompilerErrorType.BAD_IMPORT: "Invalid import: {err}.",
    CompilerErrorType.UNKNOWN_ATTRIBUTE: "Attempted to access an unknown attribute: {attr}.",
    CompilerErrorType.BAD_DIRECTIVE: "Invalid compiler directive: {err}.",
    CompilerErrorType.INTERNAL: "An internal error occurred: {err}.",
    CompilerErrorType.INTERNAL_COMP_TGT_NEED_INPUT_EXPR: (
        "Used internally to declare that 'compile_target' "
        "needs 'input_expr' for that value."
    ),
}


@dataclass(frozen=True)
class SourceLocation:
    line_no: int
    end_line_no: int | None
    start_col: int | None = None
    end_col: int | None = None
    line: str | None = None

    @classmethod
    def from_ast_node(
        cls, node: HasPosition, src_lines: Sequence[str]
    ) -> "SourceLocation":
        return cls(
            node.lineno,
            node.end_lineno,
            node.col_offset,
            node.end_col_offset,
            (
                "\n".join(src_lines[node.lineno - 1 : node.end_lineno])
                if node.end_lineno is not None
                else src_lines[node.lineno - 1]
            ),
        )


class CompilerError(Exception):
    def __init__(
        self,
        error: CompilerErrorType,
        location: SourceLocation | None,
        **format_args: Any,
    ) -> None:
        """Contains error type and location metadata of an error. Description format args passed as kwargs."""
        self.error = error
        self.location = location
        self.format_args = format_args

        super().__init__(self._format_message())

    def _format_message(self) -> str:
        description = (
            _ERR_DESCRIPTIONS.get(
                self.error,
                f"MISSING ERROR DESCRIPTION FOR ERROR TYPE {self.error}",
            )
            .format(**self.format_args)
            .rstrip(".")
            + "."
        )

        message = f"{description}\n"

        if self.location is None:
            return message

        single_line = (
            self.location.end_line_no is None
            or self.location.line_no == self.location.end_line_no
        )

        if single_line:
            message += f"At line {self.location.line_no}"
        else:
            message += f"At lines {self.location.line_no} to {self.location.end_line_no}"

        if self.location.line is not None:
            message += f":\n{self.location.line}"

            if self.location.start_col is not None and single_line:
                end_col = (
                    self.location.end_col
                    if self.location.end_col is not None
                    else len(self.location.line) - 1
                )

                message += (
                    "\n"
                    + " " * self.location.start_col
                    + "^" * (end_col - self.location.start_col)
                )

        return message
