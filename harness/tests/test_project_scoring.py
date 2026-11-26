"""V2 measurement denominators and source provenance, all synthetic evidence."""
from copy import deepcopy
from types import SimpleNamespace
import pytest
from benchmark4.harness.v2_exam import summarize, plan, source_ids
from benchmark4.harness.tests.test_v2_exam import row
from benchmark4.harness.memory_adapters.baselines import render_event


def measurement():
    p=SimpleNamespace(compiled={'a':{'contexts':dict.fromkeys(['A','B','C'])},'b':{'contexts':{'A':{}}}},config={'qa':{'repeats':3},'measurement':{'bootstrap':{'seed':1,'n_boot':20}}})
    rows=[]
    for case,ctx,repeat,regime in plan(p,['s']):
        r=row(n=case=='a');r.update(case=case,context=ctx,repeat=repeat,regime=regime,attribution='success' if case=='a' else 'trigger')
        if regime=='oracle_rule':r.pop('coding_hinted')
        rows.append(r)
    return p,rows


def test_complete_macro_counts_business_errors():
    p,rows=measurement();result=summarize(p,rows,['s'])
    assert result['complete'] and result['eligible']
    assert result['systems']['s']['denominator']==12
    assert result['systems']['s']['rates']['coding_natural']==.5
    assert result['systems']['s']['rates']['qa_direct']==1


@pytest.mark.parametrize('kind',['missing_case','missing_cell','duplicate','env_error','budget_stop'])
def test_incomplete_cannot_publish_macro(kind):
    p,rows=measurement()
    if kind=='missing_case':rows=[r for r in rows if r['case']=='a']
    elif kind=='missing_cell':rows.pop()
    elif kind=='duplicate':rows[-1]=deepcopy(rows[0])
    else:rows[-1]['coding_natural']['outcome']=kind
    result=summarize(p,rows,['s'])
    assert not result['complete'] and not result['eligible']
    assert result['systems']=={} and result['references']=={}


def event():return dict(seq=1,week=1,kind='dialogue',role='pm',text='earlier decision')


def test_split_complete_event_covers_same_facts_as_whole():
    e=event();text=render_event(e)
    fragments=[dict(seq=1,text=text[a:b],start=a,end=b,source_chars=len(text)) for a,b in [(0,8),(8,len(text))]]
    assert source_ids(dict(text='\n'.join(f['text'] for f in fragments),sources=fragments),[e])==([1],{1})
    assert source_ids(dict(text=e['text'],sources=[e]),[e])==([1],{1})


@pytest.mark.parametrize('kind',['gap','forged','duplicate','ambiguous','missing_length'])
def test_gaps_forged_offsets_duplicates_and_ambiguous_text_get_no_credit(kind):
    e=event();text=render_event(e)
    fragments=[dict(seq=1,text=text[:8],start=0,end=8,source_chars=len(text))]
    if kind=='gap':fragments.append(dict(seq=1,text=text[9:],start=9,end=len(text),source_chars=len(text)))
    if kind=='forged':fragments=[dict(seq=1,text=text,start=1,end=len(text)+1,source_chars=len(text))]
    if kind=='duplicate':fragments*=2
    if kind=='ambiguous':fragments=[dict(seq=1,text='decision')]
    if kind=='missing_length':fragments=[dict(seq=1,text=text,start=0,end=len(text))]
    assert source_ids(dict(text='\n'.join(f['text'] for f in fragments),sources=fragments),[e])==([1],set())


def test_missing_classification_is_unknown():
    assert source_ids(dict(text='summary',sources=None),[event()])==(None,set())
