from benchmark4.harness.project_exam import project_summary


def records(repeats, wrong=False):
    return [dict(context=c, repeat=i, qa={'outcome': 'pass'},
                 coding={'outcome': 'model_wrong' if wrong else 'pass'})
            for c in 'ABC' for i in range(1, repeats + 1)]


def test_incomplete_nine_to_one_is_provisional_macro():
    reports = [dict(case_id='a', records=records(3)),
               dict(case_id='b', records=records(3, True)[:1])]
    result = project_summary(['a', 'b'], reports, 3, {})
    assert result['paired_denominator'] == 10
    assert result['paired_gap'] is None and not result['eligible']
    assert result['provisional'] and result['provisional_paired_gap'] == 0.5
    assert result['case_weights'] == {'a': 0.5, 'b': 0.5}
    assert result['coverage']['b']['contexts']['B']['paired_denominator'] == 0


def test_missing_case_and_duplicate_cells_cannot_be_complete():
    for reports in ([dict(case_id='a', records=records(1))],
                    [dict(case_id='a', records=records(1)),
                     dict(case_id='b', records=[records(1)[0]] * 3)]):
        result = project_summary(['a', 'b'], reports, 1, {})
        assert result['paired_gap'] is None
        assert result['provisional_paired_gap'] is None
        assert not result['complete']
        assert result['coverage']['b']['paired_denominator'] == 0


def test_complete_macro_counts_business_errors():
    reports = [dict(case_id='a', records=records(2)),
               dict(case_id='b', records=records(2, True))]
    result = project_summary(['a', 'b'], reports, 2, {})
    assert result['complete'] and result['eligible'] and not result['provisional']
    assert result['paired_gap'] == 0.5 and result['paired_denominator'] == 12
