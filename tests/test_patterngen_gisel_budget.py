# SPDX-License-Identifier: Apache-2.0
"""An optional import budget retains DAG rules and scopes exclusions per rule."""

import pytest
from seal5.tools.cdsl2llvm import limit_gisel_expansion


def rule(selects):
    expression = "GPR:$a"
    for _ in range(selects):
        expression = f"(select GPR:$c, {expression}, GPR:$b)"
    return f"def : Pat<{expression}, (TEST GPR:$a)>;\n"


def test_expansion_budget_preserves_smaller_rules_and_helpers():
    helper = "def Helper : PatFrag<(ops node:$a), (select node:$a, node:$a, node:$a)>;\n"
    small, large = rule(2), rule(4)
    result, count = limit_gisel_expansion(helper + small + large, 2)
    assert count == 1
    assert result.startswith(helper + small)
    assert result.endswith("let GISelShouldIgnore = 1 in " + large)
    assert limit_gisel_expansion(result, 2) == (result, 0)


def test_zero_budget_only_excludes_select_rules():
    result, count = limit_gisel_expansion(rule(0) + rule(1), 0)
    assert count == 1
    assert result.startswith(rule(0))
    with pytest.raises(ValueError):
        limit_gisel_expansion(rule(1), -1)


def test_commutative_expansion_is_budgeted_without_counting_output():
    expression = "GPR:$a"
    for _ in range(9):
        expression = f"(or {expression}, GPR:$b)"
    contents = f"def : Pat<{expression},\n (TEST GPR:$a)>;\n"
    result, count = limit_gisel_expansion(contents, 8)
    assert count == 1
    assert "GISelShouldIgnore = 1" in result


def test_output_tree_does_not_consume_the_input_budget():
    output = "GPR:$a"
    for _ in range(9):
        output = f"(or {output}, GPR:$b)"
    contents = f"def : Pat<GPR:$a, {output}>;\n"
    assert limit_gisel_expansion(contents, 0) == (contents, 0)


def test_multiline_input_is_counted_through_its_nested_commas():
    contents = "def : Pat<(or GPR:$a,\n (or GPR:$a, GPR:$b)),\n (TEST GPR:$a)>;\n"
    assert limit_gisel_expansion(contents, 1)[1] == 1
