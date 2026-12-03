"""Regression checks for scenario identity, auditable validation, and full-prompt budgets."""
import json
import pytest
from research.db import Database
from research.managers import ScenarioManager, DocumentManager, ChecklistManager
from research.experiment import ExperimentRunner
from research.model import ModelConfig
from research.schemas import SimulationOutput


class FakeModel:
    def __init__(self, responses=None):
        self.calls=[]
        self.responses=list(responses or [])
    def preflight(self, config):
        return {'model':'qwen3:8b','model_digest':'sha:1','base_model_digest':'sha:1','ollama_version':'mock'}
    def chat(self, **kwargs):
        self.calls.append(kwargs)
        if self.responses:
            response=self.responses.pop(0)
        else:
            stakeholders=([kwargs['user'].split('ASSIGNED STAKEHOLDER: ')[1].splitlines()[0]]
                          if 'ASSIGNED STAKEHOLDER: ' in kwargs['user']
                          else json.loads(kwargs['user'].split('STAKEHOLDER ORDER: ')[1].splitlines()[0]))
            response={'scenario_id':'SC001','stakeholders':[{'stakeholder_id':s,'statements':[
                {'id':'position_'+s,'type':'documented_position','text':'Position','citation_ids':['DOC1:P001']}]} for s in stakeholders]}
        return {'content':json.dumps(response),'prompt_tokens':100,'completion_tokens':35}


@pytest.fixture
def study(tmp_path):
    db=Database(tmp_path/'db.sqlite')
    ScenarioManager(db).create({'id':'SC001','title':'Synthetic pilot', 'description':'Synthetic data',
        'policy_decision':'Decision', 'decision_date':'1962-01-02', 'study_role':'pilot',
        'stakeholders':[{'id':'A'},{'id':'B'}]})
    path=tmp_path/'evidence.txt'; path.write_text('Synthetic evidence for A and B.')
    DocumentManager(db).add('SC001',1,path,{'id':'DOC1','title':'Synthetic evidence',
        'original_date':'1962-01-01','validation_status':'approved','authorization_confirmed':True})
    ScenarioManager(db).freeze('SC001',1)
    cm=ChecklistManager(db); version=cm.create('SC001',1)
    cm.add_item('SC001',1,version,{'item_id':'CHECK1','stakeholder_id':'A',
        'documented_position':'Synthetic position', 'passage_ids':['DOC1:P001'],'review_status':'approved'})
    cm.freeze('SC001',1,version)
    return db


def test_scenario_id_is_verified():
    output=SimulationOutput.model_validate({'scenario_id':'WRONG','stakeholders':[{'stakeholder_id':'A','statements':[]}]})
    with pytest.raises(ValueError,match='scenario_id'):
        output.validate_experiment(['A'],set(),'SC001')


def test_bad_response_is_logged_then_retried(study):
    wrong={'scenario_id':'WRONG','stakeholders':[{'stakeholder_id':'A','statements':[]},{'stakeholder_id':'B','statements':[]}]}
    fake=FakeModel([wrong])
    result=ExperimentRunner(study,fake).run('SC001',1,'unstructured',1,max_retries=1)
    assert result['status']=='complete'
    attempts=study.rows('SELECT error,raw_response FROM attempts ORDER BY id')
    assert len(attempts)==2 and 'scenario_id' in attempts[0]['error']
    assert attempts[0]['raw_response'] and attempts[1]['error'] is None


def test_unknown_citation_is_logged(study):
    invalid={'scenario_id':'SC001','stakeholders':[{'stakeholder_id':s,'statements':[
        {'id':s,'type':'documented_position','text':'X','citation_ids':['FAKE']}]} for s in ('A','B')]}
    with pytest.raises(RuntimeError,match='unknown citation'):
        ExperimentRunner(study,FakeModel([invalid])).run('SC001',1,'unstructured',1,max_retries=0)
    assert study.row('SELECT status FROM experiments')['status']=='incomplete'
    assert 'unknown citation' in study.row('SELECT error FROM attempts')['error']


def test_three_conditions_use_full_evidence(study):
    for condition,n_calls in [('unstructured',1),('structured',1),('multi_agent',2)]:
        fake=FakeModel(); result=ExperimentRunner(study,fake,ModelConfig(tokens_per_stakeholder=512)).run('SC001',1,condition,1)
        assert result['status']=='complete' and len(fake.calls)==n_calls
        assert all('[DOC1:P001]' in c['user'] for c in fake.calls)
        assert sum(c['max_tokens'] for c in fake.calls)==1024
        assert all('CHECK1' not in c['user'] for c in fake.calls)
