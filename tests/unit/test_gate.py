from roadguard.gate import GateFinding, GateSettings, evaluate_gate


def test_gate_pass_warn_and_fail_precedence() -> None:
    assert evaluate_gate(()).status == "PASS"

    warning = evaluate_gate((GateFinding("graph", "RG302_ROUTE_STRETCH", "warning", 2),))
    assert warning.status == "WARN"
    assert warning.triggered_rules[0]["action"] == "WARN"

    mapping_loss = evaluate_gate((GateFinding("graph", "RG304_SAMPLE_MAPPING_LOSS", "warning", 1),))
    assert mapping_loss.status == "WARN"
    assert mapping_loss.triggered_rules[0]["rule_id"] == "RG304_SAMPLE_MAPPING_LOSS"

    failed = evaluate_gate(
        (
            GateFinding("graph", "RG302_ROUTE_STRETCH", "warning", 2),
            GateFinding("graph", "RG303_SMALL_EDIT_LARGE_IMPACT", "error", 1),
        )
    )
    assert failed.status == "FAIL"
    assert [item["rule_id"] for item in failed.triggered_rules] == [
        "RG302_ROUTE_STRETCH",
        "RG303_SMALL_EDIT_LARGE_IMPACT",
    ]


def test_gate_policy_is_hashed_and_configurable() -> None:
    settings = GateSettings(fail_on_graph_error=False, warn_on_graph_warning=False)
    decision = evaluate_gate(
        (
            GateFinding("graph", "RG302_ROUTE_STRETCH", "warning", 1),
            GateFinding("graph", "RG303_SMALL_EDIT_LARGE_IMPACT", "error", 1),
        ),
        settings,
    )

    assert decision.status == "PASS"
    assert decision.triggered_rules == ()
    assert len(decision.settings_sha256) == 64
