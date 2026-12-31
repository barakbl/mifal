"""Issue #1581: `lanes:` and `built:` of the contract file are read and checked, each error with its line."""

from __future__ import annotations

import pytest

from mifal.runtime import umbrella_contract as uc

PROMISE = '  - id: C1\n    text: It holds\n    kind: new\n    check: "tests/test_x.py"\n    tickets: [72]\n'


def row(key: str) -> str:
    return f"  - key: {key}\n    title: Ticket {key}\n    text: Do {key}\n    promises: [C1]\n"


def lane(key: str, owns: str = '["web/a/**"]', steps: str = "[T1]", blocked: str = "[]", title: str = "Lane") -> str:
    return f"  - {{key: {key}, title: {title}, owns: {owns}, steps: {steps}, blocked_by: {blocked}}}\n"


def text(lanes: str = "", built: str = "", tickets: tuple[str, ...] = ("T1", "T2", "T3")) -> str:
    out = "promises:\n" + PROMISE + "new_tickets:\n" + "".join(row(k) for k in tickets)
    if lanes:
        out += "lanes:\n" + lanes
    return out + built


def errors(src: str) -> list[str]:
    with pytest.raises(uc.ContractError) as exc:
        uc.parse(src)
    return exc.value.errors


def line_of(src: str, needle: str) -> int:
    return next(i for i, ln in enumerate(src.splitlines(), 1) if needle in ln)


def test_a_good_file_is_read_with_its_lines() -> None:
    src = text(lane("L1", steps="[T1, 72]", blocked="[L2]") + lane("L2", owns='["api/**"]', steps="[T2]"), built='built: ["web/dist/**"]\n')
    c = uc.parse(src)
    assert [ln.key for ln in c.lanes] == ["L1", "L2"]
    assert c.lanes[0].steps == ["T1", 72] and c.lanes[0].blocked_by == ["L2"] and c.lanes[0].owns == ["web/a/**"]
    assert c.lanes[0].line == line_of(src, "key: L1") and c.built == ["web/dist/**"]
    assert uc.check_rules(c, [72]) == []


def test_a_file_without_lanes_and_built_is_as_before() -> None:
    c = uc.parse(text())
    assert c.lanes == [] and c.built == []
    assert uc.UmbrellaContract.model_validate(c.model_dump(exclude={"lanes", "built"})).lanes == []
    assert uc.check_rules(c, [72]) == []


def test_an_unknown_step() -> None:
    src = text(lane("L1", steps="[T1, T9]"))
    assert errors(src) == [f"contract.yaml line {line_of(src, 'key: L1')}: lane L1 has the step T9, which is not a key of new_tickets. Use a key from new_tickets or an issue number"]


def test_a_step_in_two_lanes() -> None:
    src = text(lane("L1") + lane("L2", owns='["api/**"]'))
    errs = errors(src)
    assert len(errs) == 1 and errs[0].startswith(f"contract.yaml line {line_of(src, 'key: L2')}: the step T1 is in lane L1 and in lane L2")


def test_a_lane_without_owns_or_steps() -> None:
    src = text(lane("L1", owns="[]") + lane("L2", steps="[]", owns='["api/**"]'))
    errs = errors(src)
    assert errs[0].startswith(f"contract.yaml line {line_of(src, 'key: L1')}: lane L1 has no owns")
    assert errs[1].startswith(f"contract.yaml line {line_of(src, 'key: L2')}: lane L2 has no steps")


def test_an_unknown_blocker() -> None:
    src = text(lane("L1", blocked="[L9]"))
    assert errors(src)[0].startswith(f"contract.yaml line {line_of(src, 'key: L1')}: lane L1 is blocked by L9, which is not a lane")


def test_a_blocker_that_is_a_step_of_a_lane() -> None:
    src = text(lane("L1") + lane("L2", owns='["api/**"]', steps="[T2]", blocked="[T1]"))
    assert errors(src)[0].startswith(f"contract.yaml line {line_of(src, 'key: L2')}: lane L2 is blocked by T1, which is a step of lane L1")


def test_a_blocker_that_is_a_ticket_in_no_lane_is_fine() -> None:
    assert uc.parse(text(lane("L1", blocked="[T3, 80]"))).lanes[0].blocked_by == ["T3", 80]


def test_a_cycle_between_lanes() -> None:
    src = text(lane("L1", blocked="[L2]") + lane("L2", owns='["api/**"]', steps="[T2]", blocked="[L1]"))
    errs = errors(src)
    assert errs == [
        f"contract.yaml line {line_of(src, 'key: L1')}: lane L1 waits for itself through blocked_by. Remove one link of the cycle",
        f"contract.yaml line {line_of(src, 'key: L2')}: lane L2 waits for itself through blocked_by. Remove one link of the cycle",
    ]


def test_a_self_block_and_a_repeated_key() -> None:
    src = text(lane("L1", blocked="[L1]") + lane("L1", owns='["api/**"]', steps="[T2]"))
    errs = errors(src)
    assert len(errs) == 2
    assert errs[0].startswith(f"contract.yaml line {line_of(src, 'steps: [T2]')}") and "used twice" in errs[0]
    assert errs[1].startswith(f"contract.yaml line {line_of(src, 'key: L1')}: lane L1 cannot block itself")


def test_a_bad_built_entry() -> None:
    src = text(built='built: ["/etc/**"]\n')
    assert errors(src)[0].startswith(f"contract.yaml line {line_of(src, 'built:')}: built must be a list")


@pytest.mark.parametrize(("a", "b"), [
    ("web/**", "web/src/post/**"),
    ("**/*.ts", "web/**"),
    ("web/src/main.ts", "web/src/**"),
    ("web/src/*.ts", "web/src/post/**"),
])
def test_two_lanes_with_the_same_files(a: str, b: str) -> None:
    src = text(lane("L1", owns=f'["{a}"]') + lane("L2", owns=f'["{b}"]', steps="[T2]"))
    errs = errors(src)
    assert len(errs) == 1
    assert errs[0].startswith(f"contract.yaml line {line_of(src, 'key: L2')}: lanes L1 and L2 own the same files") and a in errs[0] and b in errs[0]


def test_near_names_do_not_clash() -> None:
    src = text(lane("L1", owns='["web/post"]') + lane("L2", owns='["web/poster/**"]', steps="[T2]"))
    assert len(uc.parse(src).lanes) == 2


def test_the_same_files_are_fine_when_one_waits_for_the_other() -> None:
    same = '["web/**"]'
    direct = text(lane("L1", owns=same) + lane("L2", owns=same, steps="[T2]", blocked="[L1]"))
    assert len(uc.parse(direct).lanes) == 2
    through = text(
        lane("L1", owns=same) + lane("L2", owns='["api/**"]', steps="[T2]", blocked="[L1]") + lane("L3", owns=same, steps="[T3]", blocked="[L2]"))
    assert len(uc.parse(through).lanes) == 3


def test_check_rules_names_a_number_outside_the_umbrella() -> None:
    src = text(lane("L1", steps="[T1, 72]", blocked="[90]"))
    c = uc.parse(src)
    n = line_of(src, "key: L1")
    assert uc.check_rules(c, [72, 90]) == []
    lane_errors = lambda nums: [e for e in uc.check_rules(c, nums) if "lane L1" in e]  # noqa: E731
    assert lane_errors([90]) == [f"contract.yaml line {n}: lane L1 has the step #72, which is not a ticket of this umbrella"]
    assert lane_errors([72]) == [f"contract.yaml line {n}: lane L1 is blocked by #90, which is not a ticket of this umbrella"]


def test_helpers_of_a_lane_are_read_and_a_bad_list_is_an_error_with_its_line() -> None:
    good = text('  - {key: L1, title: Lane, owns: ["web/a/**"], steps: [T1], helpers: ["web/lib/date.ts (ticket T2)"]}\n')
    assert uc.parse(good).lanes[0].helpers == ["web/lib/date.ts (ticket T2)"]
    assert uc.parse(text(lane("L1"))).lanes[0].helpers == []
    bad = text('  - {key: L1, title: Lane, owns: ["web/a/**"], steps: [T1], helpers: [""]}\n')
    assert errors(bad)[0].startswith(f"contract.yaml line {line_of(bad, 'key: L1')}: lane L1 helpers must be a list of texts")
    worse = text('  - {key: L1, title: Lane, owns: ["web/a/**"], steps: [T1], helpers: nope}\n')
    assert "helpers must be a list" in errors(worse)[0]


def test_the_example_in_the_contract_ticket_text_parses_and_names_lanes_owns_helpers_and_built() -> None:
    import re

    from mifal import autonomous

    body = autonomous._contract_body("a goal", [5], 9)  # noqa: SLF001
    for word in ("Lanes", "`owns`", "1,000 changed lines", "Shared helpers come first", "`helpers:`", "`built:`", "no lane"):
        assert word in body
    example = re.search(r"```yaml\n(.*?)```", body, re.S)
    assert example is not None
    parsed = uc.parse("promises:\n" + PROMISE + example.group(1))
    assert [ln.key for ln in parsed.lanes] == ["posts"] and parsed.lanes[0].helpers and parsed.built == ["web/dist/**"]
