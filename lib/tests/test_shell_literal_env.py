"""shell_literal_env 的單元測試（3.11.0-W1-812）。

正向對照原則：每一類可解出的輸入旁，列出相鄰的不可解出輸入。
"""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))

from lib.shell_literal_env import expand_known, literal_assignments, statement_index  # noqa: E402


class TestLiteralAssignmentsAccepted:
    @pytest.mark.parametrize(
        "command",
        [
            "W=/a/b; git -C $W commit",
            'W="/a/b"; git -C $W commit',
            "W='/a/b'\ngit -C $W commit",
            "W=/a/b && git -C $W commit",
            "cd /x && W=/a/b && git -C $W commit",
            'W=/a/b; git -C "$W" add f && git -C "$W" commit -m x',
        ],
    )
    def test_single_literal_assignment(self, command):
        assert literal_assignments(command) == {"W": "/a/b"}

    def test_composed_from_known_variable(self):
        assert literal_assignments("M=/a; W=$M-x; git -C $W commit") == {
            "M": "/a",
            "W": "/a-x",
        }

    def test_braced_reference_in_value(self):
        assert literal_assignments("M=/a; W=${M}/b")["W"] == "/a/b"


class TestLiteralAssignmentsRejected:
    @pytest.mark.parametrize(
        "command",
        [
            "git -C $W commit",
            "W=/a; W=/b; git -C $W commit",
            "W=/a; W+=b; git -C $W commit",
            "W=$(pwd); git -C $W commit",
            'W="$(pwd)"; git -C $W commit',
            "W=`pwd`; git -C $W commit",
            "W=$UNKNOWN/b; git -C $W commit",
            "false || W=/a; git -C $W commit",
            "true | W=/a; git -C $W commit",
            "true & W=/a; git -C $W commit",
            "W=/a | cat; git -C $W commit",
            "W=/a & git -C $W commit",
            "W=/a git -C $W commit",
            "export W=/a; git -C $W commit",
            "W=/a; export W; git -C $W commit",
            "W=/a; for W in x y; do true; done; git -C $W commit",
            "W=/a; read W; git -C $W commit",
            "W=/a; unset W; git -C $W commit",
            "W=/a; printf -v W /b; git -C $W commit",
            "W=/a; printf -vW /b; git -C $W commit",
            "W=/a; (( W = 2 )); git -C $W commit",
            "W=/a; : ${W::=/b}; git -C $W commit",
            "W=/a; eval 'X=1'; git -C $W commit",
            "W=/a; source ./env.sh; git -C $W commit",
            "W=/a; . ./env.sh; git -C $W commit",
            "declare -n R=W; W=/a; R=/b; git -C $W commit",
            "if true; then\n true\n W=/a\nfi; git -C $W commit",
            "while false; do true; W=/a; done; git -C $W commit",
            "{ true; W=/a; }; git -C $W commit",
            "(true; W=/a); git -C $W commit",
            "case x in y) true ;; z) true; W=/a ;; esac; git -C $W commit",
            "true | (true; W=/a); git -C $W commit",
            "true || (true; W=/a); git -C $W commit",
            "((true); true; W=/a); git -C $W commit",
            "case a in a) true ;;\nesac; (true; W=/a); git -C $W commit",
            "(case a in a) true ;;\nesac\nW=/a\n); git -C $W commit",
            "false && time { true; W=/a; }; git -C $W commit",
            "W=(/a); git -C $W commit",
            "W='/a/*'; git -C $W commit",
            "W='/a b'; git -C $W commit",
            "W=~/a; git -C $W commit",
            "PWD=/a; cd /b; git -C $PWD commit",
        ],
    )
    def test_not_listed(self, command):
        names = literal_assignments(command)
        assert "W" not in names
        assert "PWD" not in names

    def test_unsplittable_returns_empty(self):
        assert literal_assignments('W=/a; echo "unclosed') == {}


class TestBefore:
    def test_assignment_after_use_not_listed(self):
        command = "git -C $W commit; W=/a"
        assert literal_assignments(command, before=0) == {}

    def test_assignment_before_use_listed(self):
        command = "W=/a; git -C $W commit"
        assert literal_assignments(command, before=1) == {"W": "/a"}

    def test_count_still_whole_command(self):
        assert literal_assignments("W=/a; git -C $W commit; W=/b", before=1) == {}

    def test_statement_index_returns_first_match(self):
        command = "git -C $W commit; W=/a; git -C $W commit"
        assert statement_index(command, ["git", "-C", "$W", "commit"]) == 0

    def test_statement_index_missing(self):
        assert statement_index("bash -c 'git commit'", ["git", "commit"]) is None


class TestExpandKnown:
    def test_both_forms(self):
        assert expand_known("$W/x-${W}", {"W": "/a"}) == "/a/x-/a"

    def test_plain_text_unchanged(self):
        assert expand_known("/a/b", {}) == "/a/b"

    @pytest.mark.parametrize(
        "text",
        ["$X", "$W_x", "`pwd`/$W", "~/$W", "${W:-/b}", "$W:h", "$W[1]", "$(pwd)", "$1"],
    )
    def test_unresolved_returns_none(self, text):
        assert expand_known(text, {"W": "/a"}) is None
