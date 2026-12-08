"""Bounded offline QA driver: exact population, source hashes and real outcomes."""
from __future__ import annotations
import argparse
import hashlib
import json
import os
from pathlib import Path
import sys
import unittest

ROOT=Path(os.environ.get('QA_REPO',Path(__file__).resolve().parents[1])).resolve()
sys.path[:0]=[str(ROOT),str(ROOT/'tests')]
FROZEN_MODULES=['test_native_consumer','test_native_consumer_http','test_native_consumer_cleanup',
 'test_native_consumer_console','test_native_consumer_bridge_leaf','test_native_consumer_safety',
 'test_native_consumer_security','test_native_consumer_owned_runner','test_native_consumer_owned_process',
 'test_native_consumer_ax','test_native_consumer_plugin']
# This original method performs an actual AX inventory: explicitly not executed.
EXCLUDED=['test_native_consumer_ax.NativeBackendTests.test_self_process_ax_names_inventory_never_reads_attribute_values']


def flatten(suite):
    for t in suite:
        if isinstance(t,unittest.TestSuite):yield from flatten(t)
        else:yield t


class Result(unittest.TextTestResult):
    def __init__(self,*args,**kwargs):super().__init__(*args,**kwargs);self.rows=[]
    def addSuccess(self,t):super().addSuccess(t);self.rows.append(dict(id=t.id(),outcome='PASS'))
    def addFailure(self,t,err):
        super().addFailure(t,err);text=self._exc_info_to_string(err,t)
        category='PRODUCT_ASSERTION_FAILED'
        if 'BASELINE_PRODUCT_MISSING' in text:category='BASELINE_PRODUCT_MISSING_OR_INTEGRATION_INPUT_REQUIRED'
        elif 'HARNESS_' in text:category='HARNESS_ERROR'
        self.rows.append(dict(id=t.id(),outcome='FAIL',category=category))
    def addError(self,t,err):super().addError(t,err);self.rows.append(dict(id=t.id(),outcome='ERROR',category='RUNTIME_OR_HARNESS_ERROR'))
    def addSkip(self,t,reason):super().addSkip(t,reason);self.rows.append(dict(id=t.id(),outcome='SKIP',reason=reason))


def validate_task_scratch():
    """Require an explicit canonical owner-only task root and its fixed tmp child."""
    task = Path(os.environ['QA_TASK_ROOT'])
    scratch = Path(os.environ['TMPDIR'])
    assert task.is_absolute() and task == task.resolve(strict=True), 'canonical absolute task root required'
    assert len(task.parts) >= 3 and task != Path.home(), 'dedicated task root required'
    assert scratch.is_absolute() and scratch == task / 'tmp', 'TMPDIR must be the task tmp child'
    assert scratch == scratch.resolve(strict=True), 'symlink scratch forbidden'
    for directory in (task, scratch):
        st = directory.stat()
        assert directory.is_dir() and st.st_uid == os.getuid(), 'owned task directory required'
        assert st.st_mode & 0o077 == 0, 'owner-only task directory required'
    return scratch


def main():
    p=argparse.ArgumentParser();p.add_argument('--suite',choices=['acceptance','gaps','frozen'],required=True)
    p.add_argument('--evidence',type=Path,required=True);a=p.parse_args()
    scratch=validate_task_scratch()
    a.evidence.mkdir(parents=True,exist_ok=True)
    modules={'acceptance':['qa.test_team_acceptance'],'gaps':['qa.test_legacy_gaps'],'frozen':FROZEN_MODULES}[a.suite]
    discovered=list(flatten(unittest.defaultTestLoader.loadTestsFromNames(modules)))
    tests=[t for t in discovered if a.suite!='frozen' or t.id() not in EXCLUDED]
    ids=[t.id() for t in tests];assert len(ids)==len(set(ids)),'duplicate test ID'
    hashes={str(f.relative_to(ROOT)):hashlib.sha256(f.read_bytes()).hexdigest()
            for folder in ['qa','browser_credentials','tests/helpers','ui/src/lib']
            for f in (ROOT/folder).rglob('*') if f.is_file() and '__pycache__' not in str(f)}
    pre=dict(suite=a.suite,repo=str(ROOT),python=sys.version,modules=modules,discovered=[t.id() for t in discovered],collected=ids,
             source_hashes=hashes,full_pytest='NOT_RUN: forbidden other-profile snapshot and scratch audit conflict',
             actual_os_ui='NOT_RUN: excluded',excluded=EXCLUDED if a.suite=='frozen' else [])
    (a.evidence/(a.suite+'-input.json')).write_text(json.dumps(pre,indent=2))
    with (a.evidence/(a.suite+'.log')).open('w') as out:
        result=unittest.TextTestRunner(stream=out,verbosity=2,resultclass=Result).run(unittest.TestSuite(tests))
    rows=result.rows
    if len(rows)!=len(ids):raise RuntimeError('population_not_fully_accounted')
    report=dict(collected=len(ids),executed=result.testsRun,results=rows,
                passed=sum(r['outcome']=='PASS' for r in rows),failed=sum(r['outcome']=='FAIL' for r in rows),
                errors=sum(r['outcome']=='ERROR' for r in rows),skipped=sum(r['outcome']=='SKIP' for r in rows),
                exit_code=0 if result.wasSuccessful() else 1)
    (a.evidence/(a.suite+'-result.json')).write_text(json.dumps(report,indent=2))
    print(json.dumps({k:v for k,v in report.items() if k!='results'},indent=2))
    print('log:',a.evidence/(a.suite+'.log'))
    return report['exit_code']

if __name__=='__main__':raise SystemExit(main())
