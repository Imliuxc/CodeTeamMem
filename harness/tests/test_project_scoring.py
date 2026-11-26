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


from benchmark4.harness.project_exam import source_score
from benchmark4.harness.memory_adapters.baselines import render_event


def score_fragments(text, fragments, *, spans=None, fact_sets=None):
    event = dict(event_id='e', kind='dialogue', role='pm', text=text)
    label = dict(event_id='e', case_id='case', evidence=['current', 'proposal'])
    if spans is not None:
        label['evidence_spans'] = spans
    return source_score('case', dict(text='\n'.join(f['text'] for f in fragments), sources=fragments),
                        [event], [label], {'current', 'proposal'}, fact_sets=fact_sets)


def test_split_complete_event_covers_same_facts_as_whole():
    fragments = [dict(event_id='e', text='earlier ', start=0, end=8),
                 dict(event_id='e', text='decision', start=8, end=16)]
    result = score_fragments('earlier decision', fragments,
                            fact_sets={'current_rule': ['current'], 'historical_process': ['proposal']})
    assert result['supported_rate'] == 1 and result['known_fragments'] == 2
    assert result['current_rule']['covered'] == ['current']
    assert result['historical_process']['covered'] == ['proposal']
    assert score_fragments('earlier decision', [dict(event_id='e', text='earlier decision')])['covered'] == result['covered']


def test_rendered_chunk_spans_and_fact_specific_spans():
    event = dict(event_id='e', kind='dialogue', role='pm', text='old new')
    rendered = render_event(event)
    fragments = [dict(event_id='e', text=rendered[:10], start=0, end=10, source_chars=len(rendered)),
                 dict(event_id='e', text=rendered[10:], start=10, end=len(rendered), source_chars=len(rendered))]
    assert score_fragments('old new', fragments)['supported_rate'] == 1
    result = score_fragments('old new', [dict(event_id='e', text='new', start=4, end=7)],
                            spans={'current': [4, 7], 'proposal': [0, 3]},
                            fact_sets={'current_rule': ['current'], 'historical_process': ['proposal']})
    assert result['current_rule']['supported_rate'] == 1
    assert result['historical_process']['supported_rate'] == 0


def test_gaps_forged_offsets_duplicates_and_ambiguous_text_get_no_credit():
    for fragments in ([dict(event_id='e', text='abc', start=0, end=3),
                       dict(event_id='e', text='ef', start=4, end=6)],
                      [dict(event_id='e', text='abcdef', start=1, end=7)],
                      [dict(event_id='e', text='abc', start=0, end=3)] * 2):
        result = score_fragments('abcdef', fragments)
        assert result['covered'] == [] and result['supported_rate'] == 0
    result = score_fragments('abcabc', [dict(event_id='e', text='abc')])
    assert result['unknown_fragments'] == 1 and result['covered'] == []


def test_missing_classification_is_unknown_and_invalid_annotations_fail_closed():
    fragments = [dict(event_id='e', text='old new')]
    result = score_fragments('old new', fragments)
    assert result['supported_rate'] == 1
    assert result['current_rule']['status'] == result['historical_process']['status'] == 'unavailable'
    assert result['current_rule']['required'] is None
    result = score_fragments('old new', fragments, spans={'current': [0, 99]},
                            fact_sets={'current_rule': ['unknown'], 'historical_process': []})
    assert result['covered'] == ['proposal']
    assert result['current_rule']['supported_rate'] is None
