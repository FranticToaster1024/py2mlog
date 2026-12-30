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
        noop
        jump l2 always
        noop
        l1:
        noop
        l2:
        noop
        """,
        """
        jump l1 equal x 1
        noop
        jump l2 always
        l1:
        noop
        l2:
        noop
        """,
        id="unreachable-code-after-jump-always",
    ),
    pytest.param(
        """
        jump l1 equal x true
        noop
        end
        noop
        l1:
        noop
        """,
        """
        jump l1 equal x 1
        noop
        end
        l1:
        noop
        """,
        id="unreachable-code-after-end",
    ),
    pytest.param(
        """
        jump l1 equal x true
        noop
        stop
        noop
        l1:
        noop
        """,
        """
        jump l1 equal x 1
        noop
        stop
        l1:
        noop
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
        """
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
        # have to add 'print x' everywhere
        # so that useless assignments are not removed
        set 1 2
        set x x
            print x
        set @counter @counter
        set x 1
            print x
        read x cell1 0
        op add 0 x 1
        op abs "abc" -5
        getlink "foo" 0

        op add x 0 x
            print x
        op add x x 0
            print x
        op sub x x 0
            print x
        op mul x x 1
            print x
        op mul x 1 x
            print x
        op div x x 1
            print x
        op idiv x x 1
            print x
        op add x y 1
            print x
        op sub x 0 x
            print x
        op mul x y 2
            print x
        op div x 1 y
            print x
        """,
        """
        print x
        print 1
        read x cell1 0
        print x
        print x
        print x
        print x
        print x
        print x
        print x
        op add x y 1
        print x
        op sub x 0 x
        print x
        op mul x y 2
        print x
        op div x 1 y
        print x
        """,
        id="remove-no-op-instrs",
    ),
    pytest.param(
        """
        # l3, l6, l7 so that dead code elimination
        # doesn't delete the jump always
        read x cell1 0
        jump l3 equal x true
        jump l6 equal x true
        jump l7 equal x true


        jump l1 equal x true
            noop
        l1:
        jump l2 always
            l3:
            noop
        l2:
        noop


        jump l4 always
            l6:
            noop
        l4:
        jump l5 always
            l7:
            noop
        l5:
        noop
        """,
        """
        read x cell1 0
        jump l3 equal x 1
        jump l6 equal x 1
        jump l7 equal x 1

        jump l2 equal x 1
            noop
        jump l2 always
            l3:
            noop
        l2:
        noop

        jump l5 always
            l6:
            noop
        jump l5 always
            l7:
            noop
        l5:
        noop
        """,
        id="unconditional-jump-threading",
    ),
    pytest.param(
        """
        op add x 1 2
            print x
        op add x 1 "foo"  # string coerced to num
            print x
        op div x 1 0
            print x
        op mod x -10 3
            print x
        op pow x 10 500
            print x
        op log x 0
            print x
        op equal x "foo" @copper
            print x
        op strictEqual x 10 10
            print x
        printflush message1


        select x equal 1 0 1 2
            print x
        select x lessThan 10 20 1 2
            print x
        select x greaterThan 10 20 1 2
            print x
        select x always 10 20 1 2
            print x
        printflush message1


        jump l1 equal 1 0
            set x 10
            jump l2 lessThan 10 20
        l1:
            set x 20
        l2:
        print x
        printflush message1
        """,
        """
        print "32"
        op div x 1 0
        print x
        print -1
        op pow x 10 500
        print x
        op log x 0
        print x
        op equal x "foo" @copper
        print x
        print 1
        printflush message1

        print "2121"
        printflush message1

        print 10
        printflush message1
        """,
        id="constant-folding",
    ),
    pytest.param(
        """
        set x 1
        set x 2
        jump l1 equal z 1
            print x
        l1:
        noop
        """,
        """
        jump l1 equal z 1
            print 2
        l1:
        noop
        """,
        id="dead-store-elimination",
    ),
    pytest.param(
        """
        jump l1 equal z 1
            set x 1
            op add y x 2
            jump l2 always
        l1:
            set y 3
        l2:
        print y


        jump l3 equal z 1
            set a 10
        l3:
        print a


        jump l4 equal z 1
            set b 10
            jump l5 always
        l4:
            set b 20
        l5:
        print b


        set c 10
        jump l6 equal z 1
            set d c
            l7:
            jump l7 equal z 1
        l6:
        print d


        l8:
        set e 10
        jump l8 equal z 1

        set f e
        op add e f 10
        print e
        printflush message1


        set g -5
        op add g g 10
        print g


        noop
        """,
        """
        print 3

        jump l3 equal z 1
            set a 10
        l3:
        print a

        jump l4 equal z 1
            set b 10
            jump l5 always
        l4:
            set b 20
        l5:
        print b

        jump l6 equal z 1
            set d 10
            l7:
            jump l7 equal z 1
        l6:
        print d

        l8:
        jump l8 equal z 1
        print 20
        printflush message1

        print 5

        noop
        """,
        id="constant-propagation",
    ),
    pytest.param(
        """
        read y cell1 0
        jump l1 equal z 1
            set x y
            jump l2 always
        l1:
            set x y
        l2:
        print x


        jump l3 equal z 1
            set a y
        l3:
        print a


        jump l4 equal z 1
            set b y
            jump l5 always
        l4:
            set b z
        l5:
        print b


        set c y
        jump l6 equal z 1
            set d c
            l7:
            jump l7 equal z 1
        l6:
        print d


        l8:
        set e y
        jump l8 equal z 1

        set f e
        op add e f y
        print e
        printflush message1


        set g y
        op add g g z
        print g


        noop
        """,
        """
        read y cell1 0
        print y

        jump l3 equal z 1
            set a y
        l3:
        print a

        jump l4 equal z 1
            set b y
            jump l5 always
        l4:
            set b z
        l5:
        print b

        jump l6 equal z 1
            set d y
            l7:
            jump l7 equal z 1
        l6:
        print d

        l8:
        jump l8 equal z 1
        op add e y y
        print e
        printflush message1

        op add g y z
        print g

        noop
        """,
        id="copy-propagation",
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
            optimize(
                parsed_src, iterations=config.DEFAULT_OPTIMIZER_MAX_ITERATIONS
            )
        )
        == expected_str
    )
    assert not [r for r in caplog.records if r.levelno >= logging.WARNING]
