import itertools

import pytest
from shl_operator.state import ALLOWED, IllegalTransition, State, check


def test_happy_path_is_allowed() -> None:
    path = [State.DETECTED, State.DIAGNOSED, State.MITIGATING, State.VERIFYING, State.RESOLVED]
    for a, b in itertools.pairwise(path):
        check(a, b)


@pytest.mark.parametrize(
    ("a", "b"),
    [
        (State.DETECTED, State.MITIGATING),
        (State.DIAGNOSED, State.RESOLVED),
        (State.MITIGATING, State.RESOLVED),
        (State.RESOLVED, State.DETECTED),
        (State.ESCALATED, State.MITIGATING),
    ],
)
def test_shortcuts_are_refused(a: State, b: State) -> None:
    with pytest.raises(IllegalTransition):
        check(a, b)


def test_terminal_states_have_no_exits() -> None:
    for s in State:
        assert (not ALLOWED[s]) == s.terminal


def test_retry_loop_exists() -> None:
    check(State.VERIFYING, State.MITIGATING)
