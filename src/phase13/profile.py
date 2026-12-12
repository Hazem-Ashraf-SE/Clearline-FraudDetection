"""Isolated Windows process-memory probes on TRAIN observations only."""
import argparse
import ctypes
from ctypes import wintypes
import gc
import json
import subprocess
import sys
import time
import numpy as np
from threadpoolctl import threadpool_limits
from .acquire import RESEARCH, ROOT
from .data import NAMES, load, write_json
from .study import STUDIES
from .models import SUPERVISED, ANOMALIES, Preprocessor, load_predictor


def memory():
    class Counters(ctypes.Structure):
        _fields_=[("cb",wintypes.DWORD),("faults",wintypes.DWORD)]+[(k,ctypes.c_size_t) for k in ("peak","working","quota_peak_paged","quota_paged","quota_peak_nonpaged","quota_nonpaged","pagefile","peak_pagefile")]
    c=Counters();c.cb=ctypes.sizeof(c)
    kernel=ctypes.WinDLL("kernel32");kernel.GetCurrentProcess.restype=wintypes.HANDLE
    psapi=ctypes.WinDLL("psapi");psapi.GetProcessMemoryInfo.argtypes=[wintypes.HANDLE,ctypes.POINTER(Counters),wintypes.DWORD]
    if not psapi.GetProcessMemoryInfo(kernel.GetCurrentProcess(),ctypes.byref(c),c.cb):raise ctypes.WinError()
    return {"working_set_bytes":int(c.working),"peak_working_set_bytes":int(c.peak),"private_commit_bytes":int(c.pagefile)}


def child(name,kind):
    x,m,_=load(name);probe=x.loc[(m.partition==0)&m.development_eligible].iloc[:256].copy();del x,m;gc.collect()
    folder=STUDIES/name;is_anomaly=kind in ANOMALIES
    pre=folder/"anomaly-preprocessor.json" if is_anomaly else folder/"candidates"/kind/"preprocessor.json"
    modelpath=folder/"anomalies"/kind if is_anomaly else folder/"candidates"/kind/"model"
    before=memory();predict=load_predictor(modelpath);pp=Preprocessor.restore(json.loads(pre.read_text()));a=pp.transform(probe)
    with threadpool_limits(limits=2):
        prediction=predict(a);times=[]
        for _ in range(3):
            tick=time.perf_counter();predict(a);times.append((time.perf_counter()-tick)*1000/len(a))
    after=memory()
    return {"baseline_after_imports_and_training_probe":before,"after_model_load_and_scoring":after,"working_set_delta_bytes":after["working_set_bytes"]-before["working_set_bytes"],"private_commit_delta_bytes":after["private_commit_bytes"]-before["private_commit_bytes"],"warm_batch256_ms_per_training_row":float(np.median(times)),"finite_scores":bool(np.isfinite(prediction).all()),"final_scored":False,"caveat":"Windows process working set/commit; library/import/probe baseline included, deltas affected by allocator/cache; peak is whole process, not isolated model bytes"}


def main():
    p=argparse.ArgumentParser();p.add_argument("--dataset",choices=NAMES);p.add_argument("--kind",choices=(*SUPERVISED,"mlp",*ANOMALIES));args=p.parse_args()
    if args.dataset:
        print(json.dumps(child(args.dataset,args.kind)));return
    rows={}
    for n in NAMES:
        rows[n]={}
        for k in (*SUPERVISED,"mlp",*ANOMALIES):
            result=subprocess.run([sys.executable,"-m","src.phase13.profile","--dataset",n,"--kind",k],cwd=ROOT,capture_output=True,text=True,check=True)
            rows[n][k]=json.loads(result.stdout.strip().splitlines()[-1])
        print("PROFILE_COMPLETE",n,flush=True)
    write_json(RESEARCH/"resource-profiles.json",rows)


if __name__=="__main__":main()
