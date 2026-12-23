from pathlib import Path

import pytest

from permission_aware_search.access import load_rules

RULES = Path(__file__).parent.parent / "config" / "access.yaml"


@pytest.fixture(scope="module")
def rules():
    return load_rules(RULES)


@pytest.mark.parametrize(
    ("page", "allowed"),
    [
        ("company/mission.md", {"intern", "engineer", "hr-manager", "finance-legal"}),
        ("security/incident-response.md", {"engineer"}),
        ("hiring/interviewing/index.md", {"hr-manager"}),
        ("finance/expenses.md", {"finance-legal"}),
        # The deeper folder rule wins over its parent.
        ("total-rewards/compensation/_index.md", {"hr-manager"}),
        (
            "total-rewards/benefits/modern-health.md",
            {"intern", "engineer", "hr-manager", "finance-legal"},
        ),
        # A page's own rule wins over its folder.
        ("leadership/compensation-review-conversations.md", {"hr-manager"}),
    ],
)
def test_real_rules(rules, page, allowed):
    assert {role for role in rules.roles if rules.can_see(role, page)} == allowed


@pytest.mark.parametrize(
    "page",
    [
        "marketing/plan.md",  # folder has no rule
        "company-secrets/plan.md",  # only looks like the open "company" folder
        "Company/mission.md",  # wrong case
        "_index.md",
        "company/../finance/expenses.md",
        "company\\..\\finance\\expenses.md",
        "/company/mission.md",
        "",
    ],
)
def test_page_with_no_rule_is_hidden_from_every_role(rules, page):
    assert not any(rules.can_see(role, page) for role in rules.roles)


@pytest.mark.parametrize("role", ["ceo", "Intern", "everyone", ""])
def test_unknown_role_sees_nothing(rules, role):
    assert not rules.can_see(role, "company/mission.md")


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("folders: {a: [stafff]}", "unknown groups"),
        ("folders: {a: [staff], a: [open]}", "Duplicate key"),
        ("folders: {a/../b: [open]}", "Bad path"),
        ("folders: {}\npage: {}", "Extra inputs"),
    ],
)
def test_mistakes_in_the_rules_are_rejected(tmp_path, text, message):
    path = tmp_path / "access.yaml"
    path.write_text(f"groups: [staff, open]\nroles: {{}}\n{text}\n", encoding="utf-8")
    with pytest.raises(ValueError, match=message):
        load_rules(path)
