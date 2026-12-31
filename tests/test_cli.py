import json

from botwalk.cli import main

SHOP = "examples.broken_shop:dp"


def test_example_shows_all_four_bugs(capsys, tmp_path):
    chart = tmp_path / "map.md"
    args = [SHOP, "--input", "Order:address=Main st. 1", "--json", "--map", str(chart)]
    assert main(args) == 1
    data = json.loads(capsys.readouterr().out)
    assert sorted(i["code"] for i in data["issues"]) == [
        "crash",
        "crash",
        "dead-button",
        "no-answer",
    ]
    assert chart.read_text(encoding="utf-8").startswith("```mermaid\nflowchart LR")


def test_usage_errors(capsys):
    for target in ("examples.broken_shop", "no_such_mod:dp", "examples.broken_shop:PRICES"):
        assert main([target]) == 2
    assert main([SHOP, "--input", "oops"]) == 2
