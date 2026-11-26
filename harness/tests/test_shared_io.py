"""Regression coverage for helpers retained after single-case retirement."""
import sys
import pytest
from benchmark4.harness.common import load_stream, save_stream
from benchmark4.harness import factory, project_factory


def test_jsonl_roundtrip_preserves_unicode_order_and_raw_evidence(tmp_path):
    path = tmp_path / 'events.jsonl'
    rows = [{'raw_answer': '格式错\n```', 'outcome': 'parse_error'}, {'sequence': 1, 'text': '退款'}]
    save_stream(path, rows)
    assert load_stream(path) == rows
    assert path.read_text().endswith('\n')
    path.write_text(path.read_text() + '\n')
    assert load_stream(path) == rows
    path.write_text('{broken}\n')
    with pytest.raises(ValueError):
        load_stream(path)


@pytest.mark.parametrize('arguments', [['--project', 'project.yaml'], ['--project=project.yaml']])
def test_factory_dispatches_project_cli_forms(monkeypatch, arguments):
    observed = []
    monkeypatch.setattr(sys, 'argv', ['factory'] + arguments)
    monkeypatch.setattr(project_factory, 'main', lambda args: observed.append(args) or 7)
    assert factory.main() == 7
    assert observed == [arguments]


def test_factory_rejects_retired_single_case_cli(monkeypatch):
    monkeypatch.setattr(sys, 'argv', ['factory', '--dataset', 'old', '--case', 'C01'])
    monkeypatch.setattr(project_factory, 'main', lambda args: pytest.fail('unexpected project dispatch'))
    with pytest.raises(SystemExit, match='requires --project'):
        factory.main()
