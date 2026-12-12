"""One-shot, offline external benchmark. No API, policy or wallet imports."""
import argparse
from datetime import datetime, timezone
import importlib.metadata
import json
from pathlib import Path
import time
import warnings
import numpy as np
import pandas as pd
from scipy.special import expit
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score
from threadpoolctl import threadpool_limits
from .acquire import RESEARCH, ROOT, digest
from .data import NAMES, SEED, load, write_json, row_hash, processed_path
from .models import SUPERVISED, ANOMALIES, Preprocessor, fit_model, fit_anomaly, anomaly_score, save_model, load_predictor
from .metrics import calibration_fit, calibrate, threshold, basic, intervals

STUDIES = RESEARCH / "studies-v2"
PROTOCOL = RESEARCH / "protocol-v2.json"
SOURCES = ["src/phase13/"+p for p in ("__init__.py","acquire.py","data.py","models.py","metrics.py","study.py","requirements-research.txt")]


def freeze():
    protocol={"created_utc":datetime.now(timezone.utc).isoformat(),"seed":SEED,"scope":"OFFLINE_EXTERNAL_BENCHMARK_ONLY; no wallet-compatible model", "sources":{p:digest(ROOT/p) for p in SOURCES},"datasets":{n:digest(processed_path(n)/"manifest.json") for n in NAMES},"split_order":["train","tune/diagnostics","calibration","policy selection","one-shot final"],"final_status":{"ulb":"retrospective; previously inspected in Phase4", "other":"new model-selection holdout; same developer, not independent custodian; raw schema/label totals audited"},"train_cap":80000,"cv_train_cap":30000,"tuning":"two fixed weighting settings x two expanding-time folds, primary mean PR-AUC, same per-family trial count; bounded fixed estimator complexity, no claim of equal compute", "supervised":list(SUPERVISED),"neural":"MLP(64,32), two weighting settings, chronological internal early stopping; resampling restricted to inner training", "anomalies":list(ANOMALIES),"anomaly_fit":"unlabeled training only (may contain fraud); empirical train-score CDF; calibration/threshold uses separately labelled partitions", "policy_gate":{"fpr":.001,"alert_rate":.01,"objective":"maximum recall within BOTH constraints on policy partition; ties indivisible; no feasible alert means threshold>1"},"hybrids":"mean of best 2 CV models; top3 OOF logistic stacking; supervised + IF CDF weights .1/.25 fixed comparisons; none automatically promoted", "diagnostics":"25/50/100% prefix learning curves; three train-label shuffles; raw feature-family ablation; train/final feature shift; actual entity stress if available", "bootstrap":"150 resamples of 12 chronological blocks, descriptive 95% intervals; not multiple-comparison corrected", "label_maturity":"unknown in public retrospective labels; chronological rows do not prove online label availability", "cost":"FP=1, FN=100 abstract units; no actual financial loss inference", "resampling":"MLP inner training only; no SMOTE; validation retains sampled natural prevalence", "quantile_clipping":"training mean/std, scaled numeric clip [-20,20]; train-only one-hot vocabulary and constant mask", "deep_not_trained":"TabNet/FTTransformer/ResNet/foundation/sequence/fullGNN not justified in bounded CPU research; investigate separately without superiority claims", "dependencies":{k:importlib.metadata.version(k) for k in ("numpy","pandas","scipy","scikit-learn","xgboost","lightgbm","catboost","six")}}
    write_json(PROTOCOL,protocol)
    print("PROTOCOL_FROZEN",digest(PROTOCOL),flush=True)


def verify():
    p=json.loads(PROTOCOL.read_text())
    for name,h in p["sources"].items():
        if digest(ROOT/name)!=h: raise ValueError("Frozen source changed: "+name)
    for n,h in p["datasets"].items():
        if digest(processed_path(n)/"manifest.json")!=h: raise ValueError("Dataset manifest changed")
    return p


def cap(ids,n):
    ids=np.asarray(ids)
    return ids if len(ids)<=n else ids[np.linspace(0,len(ids)-1,n).astype(int)]


def cv_indices(meta):
    n=len(meta)
    for fold,(train_end,val_end) in enumerate(((.45,.65),(.65,.85))):
        cut=int(n*train_end);end=int(n*val_end);t0=float(meta.time.iloc[cut]);t1=float(meta.time.iloc[min(end,n-1)])
        train=np.flatnonzero(meta.time.to_numpy()<t0);val=np.flatnonzero((meta.time.to_numpy()>=t0)&(meta.time.to_numpy()<t1))
        if meta.origin.ne("").any() and meta.origin.nunique()<len(meta)*.98:
            # Real account groups, rather than fabricated identifiers.
            groups=row_hash(meta[["origin"]])%3
            train=train[groups[train]!=fold];val=val[groups[val]==fold]
        train=cap(train,30000);val=cap(val,15000)
        if len(train)<100 or len(val)<30 or meta.y.iloc[train].nunique()<2 or meta.y.iloc[val].nunique()<2:
            raise ValueError("Insufficient causal/group-fold labels; no random fallback")
        yield train,val


def cdf_fit(scores): return np.sort(np.asarray(scores))
def cdf_score(reference,scores): return np.clip(np.searchsorted(reference,scores,side="right")/len(reference),1e-6,1-1e-6)


def predict_bundle(folder,x):
    pp=Preprocessor.restore(json.loads((folder/"preprocessor.json").read_text()))
    return load_predictor(folder/"model")(pp.transform(x))


def train_saved(kind,weighted,x,y,folder):
    folder.mkdir(parents=True,exist_ok=False)
    pp=Preprocessor().fit(x);a=pp.transform(x)
    start=time.perf_counter();model=fit_model(kind,a,np.asarray(y),weighted);seconds=time.perf_counter()-start
    info=save_model(kind,model,folder/"model");write_json(folder/"preprocessor.json",pp.state())
    write_json(folder/"training.json",{"kind":kind,"weighted":weighted,"seed":SEED,"rows":len(x),"positives":int(np.sum(y)),"fit_seconds":seconds,"params":model.get_params(),"epochs":getattr(model,"research_epochs_",None)})
    native=load_predictor(folder/"model");probe=a[:min(len(a),256)];original=model.predict_proba(probe)[:,1]
    delta=float(np.max(abs(native(probe)-original)))
    if delta>2e-5: raise ValueError(f"Artifact parity failure {kind}: {delta}")
    write_json(folder/"native-parity.json",{"n":len(probe),"max_absolute_difference":delta,"tolerance":2e-5})
    return model,pp


def develop(name):
    verify()
    folder=STUDIES/name;folder.mkdir(parents=True,exist_ok=False)
    x,meta,manifest=load(name)
    # Development does not score or summarize final observations/labels.
    keep=meta.partition<4;x=x.loc[keep].reset_index(drop=True);meta=meta.loc[keep].reset_index(drop=True)
    ids=cap(np.flatnonzero((meta.partition==0)&meta.development_eligible),80000)
    tx=x.iloc[ids].reset_index(drop=True);tm=meta.iloc[ids].reset_index(drop=True);ty=tm.y.to_numpy()
    cal=np.flatnonzero((meta.partition==2)&meta.development_eligible);policy=np.flatnonzero((meta.partition==3)&meta.development_eligible);tune=np.flatnonzero((meta.partition==1)&meta.development_eligible)
    for part in (cal,policy,tune):
        if meta.y.iloc[part].nunique()<2: raise ValueError("Partition lacks both classes; no label-aware rescue")
    folds=list(cv_indices(tm));cv=[];oof={};configs={}
    for kind in (*SUPERVISED,"mlp"):
        trials=[]
        for weighted in (False,True):
            predictions=np.full(len(tx),np.nan);scores=[]
            for j,(train,val) in enumerate(folds):
                model,pp=train_saved(kind,weighted,tx.iloc[train],ty[train],folder/"cv"/f"{kind}-{int(weighted)}-{j}")
                p=model.predict_proba(pp.transform(tx.iloc[val]))[:,1];predictions[val]=p;scores.append(float(average_precision_score(ty[val],p)))
                del model,pp
            score=float(np.mean(scores));trials.append((score,weighted,predictions))
            cv.append({"algorithm":kind,"weighted":weighted,"fold_pr_auc":scores,"mean_pr_auc":score})
        score,weighted,predictions=max(trials,key=lambda r:r[0]);configs[kind]={"weighted":weighted,"cv_pr_auc":score};oof[kind]=predictions
        print(json.dumps({"developing":name,"family":kind,"cv_pr_auc":score,"weighted":weighted}),flush=True)
    write_json(folder/"search.json",cv)
    top=sorted(SUPERVISED,key=lambda k:configs[k]["cv_pr_auc"],reverse=True)
    nominee=top[0]
    raw={};calibrations={};thresholds={};policy_results={}
    all_ids=np.concatenate([cal,policy]);splits={"cal":slice(0,len(cal)),"policy":slice(len(cal),len(all_ids))}
    for kind in (*SUPERVISED,"mlp"):
        model,pp=train_saved(kind,configs[kind]["weighted"],tx,ty,folder/"candidates"/kind)
        raw[kind]=model.predict_proba(pp.transform(x.iloc[all_ids]))[:,1]
        del model,pp
    # Honest chronological OOF meta-learner; full-fit predictions never train it.
    stack_kinds=top[:3];mask=np.logical_and.reduce([np.isfinite(oof[k]) for k in stack_kinds]);stack_x=np.column_stack([oof[k][mask] for k in stack_kinds])
    stack=LogisticRegression(C=1,max_iter=300,random_state=SEED).fit(stack_x,ty[mask])
    save_model("logistic",stack,folder/"stack-model")
    write_json(folder/"stack-configuration.json",{"components":stack_kinds,"rows":int(mask.sum()),"label_source":"strict expanding-time OOF training rows only","model_input":"base probabilities, no labels/features from calibration/policy/final"})
    np.savez_compressed(folder/"oof.npz",y=ty,**oof)
    raw["stacking"]=stack.predict_proba(np.column_stack([raw[k] for k in stack_kinds]))[:,1]
    raw["simple_mean"]=np.mean([raw[k] for k in top[:2]],axis=0)
    basepp=Preprocessor().fit(tx);a=basepp.transform(tx);b=basepp.transform(x.iloc[all_ids]);write_json(folder/"anomaly-preprocessor.json",basepp.state())
    for kind in ANOMALIES:
        start=time.perf_counter();model=fit_anomaly(kind,a);native=save_model(kind,model,folder/"anomalies"/kind)
        reference=cdf_fit(anomaly_score(kind,model,a[:min(len(a),20000)]));np.save(folder/"anomalies"/kind/"cdf.npy",reference,allow_pickle=False)
        scores=anomaly_score(kind,model,b);raw[kind]=cdf_score(reference,scores)
        probe=b[:min(100,len(b))];original=anomaly_score(kind,model,probe);portable=load_predictor(folder/"anomalies"/kind)(probe);difference=float(np.max(abs(original-portable)))
        if not np.allclose(original,portable,atol=3e-4,rtol=3e-4):raise ValueError(f"Anomaly parity failed {kind}: {difference}")
        write_json(folder/"anomalies"/kind/"fit.json",{"fit_seconds":time.perf_counter()-start,"native_parity_max":difference,"labels_used_for_fit":False,"score_cdf_reference":"first 20,000 or fewer training observations; no final reference normalization"})
        del model
    for weight in (.1,.25):raw[f"fusion_{weight}"]=(1-weight)*raw[nominee]+weight*raw["isolation_forest"]
    for kind,p in raw.items():
        state=calibration_fit(meta.y.iloc[cal],p[splits["cal"]]);calibrations[kind]=state
        pred=calibrate(p[splits["policy"]],state);t=threshold(meta.y.iloc[policy],pred);thresholds[kind]=t
        policy_results[kind]=basic(meta.y.iloc[policy],pred,t,meta.amount.iloc[policy].to_numpy())
    # Diagnostics operate on tune data only and cannot select the final winner.
    diagnostics={"nominee":nominee,"learning_curves":[],"label_shuffle":[],"ablations":[],"bias_variance":{},"folds":[{"train":len(t),"validation":len(v),"train_last_time":float(tm.time.iloc[t].max()),"validation_first_time":float(tm.time.iloc[v].min()),"origin_overlap":len(set(tm.origin.iloc[t])-{""}&(set(tm.origin.iloc[v])-{""}))} for t,v in folds]}
    for fraction in (.25,.5,1.):
        n=max(100,int(len(tx)*fraction));m,p=train_saved(nominee,configs[nominee]["weighted"],tx.iloc[:n],ty[:n],folder/"diagnostics"/f"learning-{fraction}")
        tr=m.predict_proba(p.transform(tx.iloc[:n]))[:,1];v=m.predict_proba(p.transform(x.iloc[tune]))[:,1]
        diagnostics["learning_curves"].append({"fraction":fraction,"n":n,"train_pr_auc":float(average_precision_score(ty[:n],tr)),"tune_pr_auc":float(average_precision_score(meta.y.iloc[tune],v))});del m,p
    for seed in (SEED,SEED+1,SEED+2):
        ix=cap(np.arange(len(tx)),20000);shuffled=np.random.default_rng(seed).permutation(ty[ix]);m,p=train_saved(nominee,False,tx.iloc[ix],shuffled,folder/"diagnostics"/f"shuffle-{seed}")
        v=m.predict_proba(p.transform(x.iloc[tune]))[:,1];diagnostics["label_shuffle"].append({"seed":seed,"tune_pr_auc":float(average_precision_score(meta.y.iloc[tune],v)),"tune_prevalence":float(meta.y.iloc[tune].mean())});del m,p
    families=feature_families(name,tx.columns)
    for family,removed in families.items():
        remaining=[c for c in tx if c not in removed]
        if not remaining:continue
        m,p=train_saved(nominee,configs[nominee]["weighted"],tx[remaining],ty,folder/"diagnostics"/f"ablate-{family}")
        v=m.predict_proba(p.transform(x.iloc[tune][remaining]))[:,1];diagnostics["ablations"].append({"removed_family":family,"removed":removed,"tune_pr_auc":float(average_precision_score(meta.y.iloc[tune],v))});del m,p
    diagnostics["bias_variance"]=diagnostics["learning_curves"][-1]
    write_json(folder/"diagnostics.json",diagnostics)
    frozen={"name":name,"dataset_sha256":manifest["raw_sha256"],"protocol_sha256":digest(PROTOCOL),"nominee":nominee,"configs":configs,"stack_components":stack_kinds,"mean_components":top[:2],"calibrations":calibrations,"thresholds":thresholds,"policy_results":policy_results,"train_rows":len(tx),"train_positive":int(ty.sum()),"calibration_rows":len(cal),"policy_rows":len(policy),"scope":"EXTERNAL_BENCHMARK_ONLY", "files":{str(p.relative_to(folder)).replace('\\','/'):digest(p) for p in folder.rglob("*") if p.is_file()}}
    identity=digest_json({k:v for k,v in frozen.items() if k!="policy_results"});frozen["identity"]="external-phase13-"+identity[:16]
    write_json(folder/"frozen.json",frozen)
    print("DEVELOPMENT_FROZEN",name,frozen["identity"],flush=True)


def digest_json(obj):
    from hashlib import sha256
    return sha256(json.dumps(obj,sort_keys=True,separators=(",",":"),default=str).encode()).hexdigest()


def feature_families(name,columns):
    columns=list(columns)
    if name=="ulb":return {"amount":["Amount"],"first_pca":[f"V{i}" for i in range(1,8)]}
    if name=="elliptic":return {"first_local":[f"local_{i}" for i in range(20)],"last_local":[f"local_{i}" for i in range(73,93)]}
    if name=="baf":return {"age_address":[c for c in columns if "age" in c or "address" in c],"velocity":[c for c in columns if "velocity" in c],"credit":[c for c in columns if "credit" in c]}
    if name=="paysim":return {"amount":["amount"],"type":["type"]}
    return {"amount":[c for c in columns if "Amount" in c],"currency":[c for c in columns if "Currency" in c]}


def evaluate(name):
    verify();folder=STUDIES/name;frozen=json.loads((folder/"frozen.json").read_text())
    if digest(PROTOCOL)!=frozen["protocol_sha256"]:raise ValueError("Protocol integrity failure")
    for file,h in frozen["files"].items():
        if digest(folder/file)!=h:raise ValueError("Frozen candidate integrity failure: "+file)
    # The exclusive marker precedes all final scoring; failure consumes this run.
    write_json(folder/"FINAL_EVALUATION_STARTED",{"utc":datetime.now(timezone.utc).isoformat(),"frozen_sha256":digest(folder/"frozen.json")})
    x,meta,manifest=load(name);final=np.flatnonzero(meta.partition==4);fx=x.iloc[final];fm=meta.iloc[final].reset_index(drop=True);y=fm.y.to_numpy()
    raw={};latencies={}
    for kind in (*SUPERVISED,"mlp"):
        start=time.perf_counter();raw[kind]=predict_bundle(folder/"candidates"/kind,fx);seconds=time.perf_counter()-start
        # Includes native load and transform; warm 256-observation batch separately.
        pp=Preprocessor.restore(json.loads((folder/"candidates"/kind/"preprocessor.json").read_text()));a=pp.transform(fx.iloc[:256]);predict=load_predictor(folder/"candidates"/kind/"model");predict(a)
        samples=[]
        for _ in range(5):
            tick=time.perf_counter();predict(a);samples.append((time.perf_counter()-tick)*1000/len(a))
        latencies[kind]={"final_load_transform_score_seconds":seconds,"warm_batch256_ms_per_row_median":float(np.median(samples)),"artifact_bytes":sum(p.stat().st_size for p in (folder/"candidates"/kind).rglob("*") if p.is_file())}
    stack=load_predictor(folder/"stack-model");raw["stacking"]=stack(np.column_stack([raw[k] for k in frozen["stack_components"]]));raw["simple_mean"]=np.mean([raw[k] for k in frozen["mean_components"]],axis=0)
    pp=Preprocessor.restore(json.loads((folder/"anomaly-preprocessor.json").read_text()));a=pp.transform(fx)
    for kind in ANOMALIES:
        start=time.perf_counter();score=load_predictor(folder/"anomalies"/kind)(a);reference=np.load(folder/"anomalies"/kind/"cdf.npy",allow_pickle=False);raw[kind]=cdf_score(reference,score);latencies[kind]={"final_load_transform_score_seconds":time.perf_counter()-start,"artifact_bytes":sum(p.stat().st_size for p in (folder/"anomalies"/kind).iterdir() if p.is_file())}
    for w in (.1,.25):raw[f"fusion_{w}"]=(1-w)*raw[frozen["nominee"]]+w*raw["isolation_forest"]
    predictions={k:calibrate(v,frozen["calibrations"][k]) for k,v in raw.items()}
    results={};base=predictions[frozen["nominee"]]>=frozen["thresholds"][frozen["nominee"]]
    masks={"origin_unseen":fm.origin_stress.to_numpy(),"recipient_unseen":fm.recipient_stress.to_numpy(),"neither_reserved":fm.development_eligible.to_numpy()}
    for kind,p in predictions.items():
        t=frozen["thresholds"][kind];row=basic(y,p,t,fm.amount.to_numpy());row["ci95_chronological_blocks"]=intervals(y,p,t,fm.time.to_numpy());row["latency"]=latencies.get(kind,{"note":"composition of base models; see component timings"})
        a=p>=t;row["incremental_vs_supervised_nominee"]={"new_confirmed_tp":int(np.sum(a&~base&(y==1))),"additional_fp":int(np.sum(a&~base&(y==0))),"lost_tp":int(np.sum(~a&base&(y==1))),"removed_fp":int(np.sum(~a&base&(y==0))),"equal_or_lower_fpr":bool(row["fpr"]<=np.sum(base&(y==0))/max(np.sum(y==0),1))}
        row["entity_stress"]={}
        if name in ("paysim","aml_small"):
            for label,mask in masks.items():
                if len(np.unique(y[mask]))==2:row["entity_stress"][label]=basic(y[mask],p[mask],t,fm.amount.to_numpy()[mask])
        results[kind]=row
    # Train/final shift uses authentic feature distributions, not target remapping.
    train=np.flatnonzero((meta.partition==0)&meta.development_eligible);shift={}
    for c in x.select_dtypes(include=np.number):
        tr=x[c].iloc[train];te=fx[c];std=max(float(tr.std()),1e-8);shift[c]={"standardized_mean_shift":float((te.mean()-tr.mean())/std),"train_missing":float(tr.isna().mean()),"final_missing":float(te.isna().mean())}
    write_json(folder/"final-results.json",{"identity":frozen["identity"],"nominee_selected_before_final":frozen["nominee"],"models":results,"numeric_shift":shift,"interpretation":"final inspected once; no automatic wallet transfer, selection or promotion", "final_time_min":float(fm.time.min()),"final_time_max":float(fm.time.max()),"completed_utc":datetime.now(timezone.utc).isoformat()})
    np.savez_compressed(folder/"final-predictions.npz",y=y,time=fm.time.to_numpy(),**predictions)
    print("FINAL_COMPLETE",name,json.dumps({k:{"ap":r["pr_auc"],"recall":r["recall"],"fpr":r["fpr"]} for k,r in results.items()}),flush=True)


def main():
    parser=argparse.ArgumentParser();parser.add_argument("action",choices=("freeze","develop","evaluate","verify"));parser.add_argument("name",nargs="?",choices=NAMES);args=parser.parse_args()
    with threadpool_limits(limits=2):
        if args.action=="freeze":freeze()
        elif args.action=="verify":verify();print("FROZEN_INPUTS_OK")
        elif args.name is None:parser.error("dataset required")
        elif args.action=="develop":develop(args.name)
        else:evaluate(args.name)


if __name__=="__main__":main()
