"""Refit frozen nominees on identical TRAIN rows; never score final again."""
import json
import numpy as np
from threadpoolctl import threadpool_limits
from .data import NAMES, load, write_json
from .acquire import RESEARCH
from .study import verify, STUDIES, cap, train_saved, predict_bundle


def main():
    verify();out=RESEARCH/"reproducibility";out.mkdir(exist_ok=False);results={}
    with threadpool_limits(limits=2):
        for name in NAMES:
            frozen=json.loads((STUDIES/name/"frozen.json").read_text());kind=frozen["nominee"]
            x,meta,_=load(name);ids=cap(np.flatnonzero((meta.partition==0)&meta.development_eligible),80000);tx=x.iloc[ids];y=meta.y.iloc[ids].to_numpy()
            model,pp=train_saved(kind,frozen["configs"][kind]["weighted"],tx,y,out/name)
            expected=predict_bundle(STUDIES/name/"candidates"/kind,tx.iloc[:512]);actual=model.predict_proba(pp.transform(tx.iloc[:512]))[:,1]
            error=float(np.max(abs(expected-actual)));results[name]={"algorithm":kind,"train_rows":len(ids),"probe_training_rows":len(expected),"max_absolute_difference":error,"passed":error<2e-5,"final_scored":False}
            print(name,error,flush=True)
    write_json(out/"results.json",results)
    if not all(r["passed"] for r in results.values()):raise ValueError("Refit reproducibility mismatch")


if __name__=="__main__":main()
