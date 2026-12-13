import logging
from textwrap import dedent

import pytest

from py2mlog.compiler import config
from py2mlog.compiler.error import SourceLocation
from py2mlog.mlog.codegen import generate_mlog
from py2mlog.mlog.parser import parse_mlog
from py2mlog.optimizer.optimizer import optimize

OPTIMIZER_SNIPPET_TESTCASES = [
    pytest.param(
        """
        jump l1 always
        l1:
        jump l2 equal x true
        l2:
        # no-op so that label doesn't wrap to top
        noop
        """,
        """
        noop
        """,
        id="jump-to-next-line",
    ),
    pytest.param(
        """
        jump l1 equal x true
        jump l2 always
        l1:
        noop
        l2:
        noop
        """,
        """
        jump l2 notEqual x 1
        noop
        l2:
        noop
        """,
        id="wrapped-jump-always",
    ),
    pytest.param(
        """
        jump l1 equal x true
        set a 1
        jump l2 always
        set b 1
        l1:
        set c 1
        l2:
        set d 1
        """,
        """
        jump l1 equal x 1
        set a 1
        jump l2 always
        l1:
        set c 1
        l2:
        set d 1
        """,
        id="unreachable-code-after-end",
    ),
    pytest.param(
        """
        jump l1 equal x true
        set a 1
        end
        set b 1
        l1:
        set c 1
        """,
        """
        jump l1 equal x 1
        set a 1
        end
        l1:
        set c 1
        """,
        id="unreachable-code-after-end",
    ),
    pytest.param(
        """
        jump l1 equal x true
        set a 1
        stop
        set b 1
        l1:
        set c 1
        """,
        """
        jump l1 equal x 1
        set a 1
        stop
        l1:
        set c 1
        """,
        id="unreachable-code-after-stop",
    ),
    pytest.param(
        """
        print "foo"
        print "bar"
        noop
        print "foo"
        print "bar"
        print "baz"
        print 123
        """,
        """
        print "foobar"
        noop
        print "foobarbaz123"
        """,
        id="print-merge",
    ),
    pytest.param(
        r"""
        print "A"
        print " "
        print 42
        print " "
        print 4.2
        print " "
        print true
        print " "
        print %ffffff
        print " "
        print @copper
        print " "
        print null
        """,
        r"""
        print "A 42 4.2 1 "
        print %ffffff
        print " copper null"
        """,
        id="print-merge-literals",
    ),
    pytest.param(
        """
        print 0.0000001
        print 0.9999999
        """,
        r"""
        print "01"
        """,
        id="check-print-merge-float-rounding",
    ),
    pytest.param(
        """
        print "{0}"
        print a
        print "bar"
        """,
        """
        print "{0}"
        print a
        print "bar"
        """,
        id="vars-no-print-merge",
    ),
    pytest.param(
        """
        print "foo{0}{1}{0}foo"
        format a
        format b
        format c
        """,
        """
        print "foo{0}{1}{0}foo"
        format a
        format b
        format c
        """,
        id="format-no-modification",
    ),
    pytest.param(
        """
        print "foo{1}"
        format a
        print "foo{0}"
        format b
        """,
        """
        print "foo{1}"
        format a
        print "foo{0}"
        format b
        """,
        id="formats-no-print-merge",
    ),
    pytest.param("print a", "print a", id="print-var-no-pessimization"),
    pytest.param(
        'print "literal"', 'print "literal"', id="print-str-no-pessimization"
    ),
    pytest.param(
        'print "literal"\nnoop',
        'print "literal"\nnoop',
        id="multiple-print-str-pessimization",
    ),
    pytest.param(
        "print a\nprint b\nprint c",
        "print a\nprint b\nprint c",
        id="multiple-print-var-no-pessimization",
    ),
    pytest.param(
        'print "foo"\nprint a',
        'print "foo"\nprint a',
        id="mixed-print-no-pessimization",
    ),
    pytest.param(
        'print "{0}foo"', 'print "{0}foo"', id="missing-format-instr-no-crash"
    ),
    pytest.param(
        """
        set 1 2
        set x x
        set @counter @counter
        set x 1
        set x y
        op add 0 x 1
        op abs "abc" -5
        op add x 0 x
        op add x x 0
        op sub x x 0
        op mul x x 1
        op mul x 1 x
        op div x x 1
        op idiv x x 1
        op add x y 1
        op sub x 0 x
        op mul x y 2
        op div x 1 y
        """,
        """
        set x 1
        set x y
        op add x y 1
        op sub x 0 x
        op mul x y 2
        op div x 1 y
        """,
        id="remove-useless-instrs",
    ),
    pytest.param(
        """
        # l3 so that dead code elimination
        # doesn't delete the jump always
        jump l3 equal foo true

        jump l1 equal x true

        noop
        l1:
        jump l2 always
        l3:
        noop
        l2:
        noop
        """,
        """
        jump l3 equal foo 1

        jump l2 equal x 1

        noop
        jump l2 always
        l3:
        noop
        l2:
        noop
        """,
        id="unconditional-jump-threading",
    ),
    pytest.param(
        """
        op add x 1 2
        op add x 1 "foo"  # string coerced to num
        op div x 1 0
        op mod x -10 3  # ends up being float as a side effect of math.fmod()
        op pow x 10 500
        op log x 0
        op equal x "foo" @copper
        """,
        """
        set x 3
        set x 2
        op div x 1 0
        set x -1
        op pow x 10 500
        op log x 0
        op equal x "foo" @copper
        """,
        id="constant-folding",
    ),
]


@pytest.mark.parametrize(("src", "expected"), OPTIMIZER_SNIPPET_TESTCASES)
def test_snippet(
    src: str, expected: str, caplog: pytest.LogCaptureFixture
) -> None:
    src = dedent(src).strip()
    expected_str = "\n".join(
        s for e in dedent(expected).split("\n") if (s := e.strip())
    )
    parsed_src = parse_mlog(src, SourceLocation(-1, None))

    assert (
        generate_mlog(
            optimize(parsed_src, iterations=config.DEFAULT_OPTIMIZER_ITERATIONS)
        )
        == expected_str
    )
    assert not [r for r in caplog.records if r.levelno >= logging.WARNING]
