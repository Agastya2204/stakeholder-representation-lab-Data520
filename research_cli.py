"""Operational CLI for preflight, resumable experiments, and exports."""
import argparse, json
from research.db import Database
from research.evaluation import AnalysisService, ExportService
from research.ai_evaluation import AIEvaluator, ai_summary
from research.experiment import CONDITIONS, ExperimentRunner

def main():
    p=argparse.ArgumentParser(); p.add_argument("--database",default=None,help="SQLite DB path; use a separate evaluation copy for v1")
    sub=p.add_subparsers(dest="command",required=True)
    q=sub.add_parser("preflight"); q.add_argument("scenario"); q.add_argument("--version",type=int,default=1)
    q=sub.add_parser("run"); q.add_argument("scenario"); q.add_argument("condition",choices=CONDITIONS); q.add_argument("--version",type=int,default=1); q.add_argument("--repetition",type=int,choices=(1,2,3),required=True)
    q=sub.add_parser("matrix"); q.add_argument("scenarios",nargs="+",help="ID:version values")
    q=sub.add_parser("final"); q.add_argument("scenarios",nargs="+",help="exactly five final ID:version values")
    sub.add_parser("results"); sub.add_parser("export")
    sub.add_parser("ai-evaluate"); sub.add_parser("ai-results")
    a=p.parse_args(); db=Database(a.database)
    if a.command=="preflight": value=ExperimentRunner(db).preflight(a.scenario,a.version)
    elif a.command=="run": value=ExperimentRunner(db).run(a.scenario,a.version,a.condition,a.repetition)
    elif a.command in {"matrix","final"}: value=ExperimentRunner(db).run_matrix([(x.rsplit(":",1)[0],int(x.rsplit(":",1)[1])) for x in a.scenarios],final=a.command=="final")
    elif a.command=="results": value=AnalysisService(db).summary()
    elif a.command=="ai-evaluate": value=AIEvaluator(db).evaluate_all()
    elif a.command=="ai-results": value=ai_summary(db)
    else: value={"export":str(ExportService(db).create())}
    print(json.dumps(value,indent=2,default=str))
if __name__=="__main__": main()

