"""Research models and non-pickle, hash-checked local artifact formats."""
import json
from pathlib import Path
import sys
import warnings
import numpy as np
import pandas as pd
from scipy.special import expit
from sklearn.linear_model import LogisticRegression
from sklearn.tree import DecisionTreeClassifier
from sklearn.ensemble import RandomForestClassifier, ExtraTreesClassifier, HistGradientBoostingClassifier, IsolationForest
from sklearn.neural_network import MLPClassifier, MLPRegressor
from sklearn.neighbors import LocalOutlierFactor, NearestNeighbors
from sklearn.svm import OneClassSVM
from sklearn.metrics import average_precision_score
from xgboost import XGBClassifier
from .acquire import digest, RESEARCH
from .data import write_json, SEED

sys.path.insert(0, str((RESEARCH / "runtime").resolve()))
from lightgbm import LGBMClassifier, Booster
from catboost import CatBoostClassifier

SUPERVISED = ("logistic", "decision_tree", "random_forest", "extra_trees", "xgboost", "lightgbm", "catboost", "hist_gradient")
ANOMALIES = ("isolation_forest", "local_outlier", "one_class_svm", "robust_mad", "autoencoder")


class Preprocessor:
    def fit(self, frame):
        self.columns = list(frame.columns)
        self.numeric = list(frame.select_dtypes(include=np.number).columns)
        self.categorical = [c for c in self.columns if c not in self.numeric]
        values = frame[self.numeric].replace([np.inf,-np.inf], np.nan)
        self.median = values.median().fillna(0).to_numpy()
        a = values.fillna(pd.Series(self.median, index=self.numeric)).to_numpy()
        self.mean = a.mean(axis=0); self.scale = a.std(axis=0); self.scale[self.scale < 1e-12] = 1
        self.categories = {c: sorted(frame[c].fillna("__MISSING__").astype(str).unique().tolist()) for c in self.categorical}
        self.mask = None
        full = self.transform(frame)
        self.mask = np.ptp(full, axis=0) > 1e-12
        return self

    def transform(self, frame):
        if list(frame.columns) != self.columns: raise ValueError("External feature schema mismatch; wallet schemas unsupported")
        a = frame[self.numeric].replace([np.inf,-np.inf], np.nan).to_numpy(dtype=float)
        a = np.where(np.isnan(a), self.median, a)
        pieces = [np.clip((a-self.mean)/self.scale, -20, 20).astype("float32")]
        for c in self.categorical:
            v = frame[c].fillna("__MISSING__").astype(str).to_numpy()
            pieces.append(np.column_stack([v == cat for cat in self.categories[c]]).astype("float32"))
        full = np.column_stack(pieces)
        return np.ascontiguousarray(full if self.mask is None else full[:,self.mask], dtype="float32")

    def state(self):
        return {"columns": self.columns, "numeric": self.numeric, "categorical": self.categorical, "median": self.median.tolist(), "mean": self.mean.tolist(), "scale": self.scale.tolist(), "categories": self.categories, "mask": self.mask.tolist(), "clip_scaled_values": [-20,20], "unknown_categories": "all-zero; no future category fitting"}

    @classmethod
    def restore(cls, state):
        obj = cls()
        for k in ("columns","numeric","categorical","categories"): setattr(obj,k,state[k])
        for k in ("median","mean","scale","mask"): setattr(obj,k,np.array(state[k]))
        return obj


def fit_model(kind, x, y, weighted=False):
    ratio = float((y==0).sum()/max((y==1).sum(),1))
    weight = "balanced" if weighted else None
    common = {"random_state": SEED}
    factories = {
        "logistic": lambda: LogisticRegression(C=.2, class_weight=weight, max_iter=350, **common),
        "decision_tree": lambda: DecisionTreeClassifier(max_depth=6, min_samples_leaf=20, class_weight=weight, **common),
        "random_forest": lambda: RandomForestClassifier(n_estimators=60, max_depth=10, min_samples_leaf=10, class_weight=weight, n_jobs=2, **common),
        "extra_trees": lambda: ExtraTreesClassifier(n_estimators=60, max_depth=10, min_samples_leaf=10, class_weight=weight, n_jobs=2, **common),
        "xgboost": lambda: XGBClassifier(n_estimators=100,max_depth=3,learning_rate=.06,min_child_weight=8,reg_lambda=10,subsample=.85,colsample_bytree=.85,scale_pos_weight=ratio if weighted else 1,n_jobs=2,tree_method="hist",**common),
        "lightgbm": lambda: LGBMClassifier(n_estimators=100,num_leaves=15,max_depth=5,min_child_samples=30,learning_rate=.06,reg_lambda=10,class_weight=weight,n_jobs=2,verbosity=-1,**common),
        "catboost": lambda: CatBoostClassifier(iterations=120,depth=4,learning_rate=.06,l2_leaf_reg=10,auto_class_weights="Balanced" if weighted else None,thread_count=2,verbose=False,allow_writing_files=False,random_seed=SEED),
        "hist_gradient": lambda: HistGradientBoostingClassifier(max_iter=100,max_depth=4,max_leaf_nodes=15,l2_regularization=10,min_samples_leaf=30,learning_rate=.06,class_weight=weight,early_stopping=False,**common),
    }
    if kind in factories:
        model = factories[kind](); model.fit(x,y); return model
    if kind == "mlp": return fit_network(x,y,weighted)
    raise ValueError(kind)


def fit_network(x, y, weighted=False):
    # Chronological early stopping uses only an internal training tail.
    n = min(len(x), 40000); ids = np.linspace(0,len(x)-1,n).astype(int); x=x[ids];y=y[ids]
    split = int(n*.8); train = np.arange(split)
    if weighted:
        rng=np.random.default_rng(SEED); pos=train[y[:split]==1]; neg=train[y[:split]==0]
        if len(pos): train=np.concatenate([neg,rng.choice(pos,len(neg),replace=True)])
    model = MLPClassifier(hidden_layer_sizes=(64,32),alpha=.01,batch_size=256,learning_rate_init=.001,shuffle=True,random_state=SEED,max_iter=1)
    best=-1.; patience=0; best_weights=None
    for epoch in range(35):
        model.partial_fit(x[train],y[train],classes=[0,1])
        score=average_precision_score(y[split:],model.predict_proba(x[split:])[:,1])
        if score>best+1e-5:
            best=score; patience=0;best_weights=([a.copy() for a in model.coefs_],[a.copy() for a in model.intercepts_])
        else: patience+=1
        if patience>=6: break
    model.coefs_,model.intercepts_=best_weights; model.research_epochs_=epoch+1
    return model


def fit_anomaly(kind,x):
    caps={"isolation_forest":50000,"local_outlier":5000,"one_class_svm":2000,"robust_mad":50000,"autoencoder":20000}
    ids=np.linspace(0,len(x)-1,min(caps[kind],len(x))).astype(int);a=x[ids]
    if kind=="isolation_forest": return IsolationForest(n_estimators=100,max_samples=256,contamination="auto",random_state=SEED,n_jobs=2).fit(a)
    if kind=="local_outlier": return LocalOutlierFactor(n_neighbors=20,novelty=True,n_jobs=2).fit(a)
    if kind=="one_class_svm": return OneClassSVM(nu=.01,gamma="scale",cache_size=128).fit(a)
    if kind=="robust_mad":
        center=np.median(a,axis=0); scale=1.4826*np.median(abs(a-center),axis=0);scale[scale<.05]=.05
        return {"center":center,"scale":scale}
    model=MLPRegressor(hidden_layer_sizes=(32,8,32),alpha=.01,batch_size=256,random_state=SEED,max_iter=1)
    n=int(len(a)*.8);best=float("inf");wait=0;weights=None
    for epoch in range(30):
        model.partial_fit(a[:n],a[:n]);loss=float(np.mean((model.predict(a[n:])-a[n:])**2))
        if loss<best-1e-5:
            best=loss;wait=0;weights=([b.copy() for b in model.coefs_],[b.copy() for b in model.intercepts_])
        else: wait+=1
        if wait>=5: break
    model.coefs_,model.intercepts_=weights;model.research_epochs_=epoch+1
    return model


def anomaly_score(kind,model,x):
    if kind=="robust_mad": return np.mean(np.log1p(abs((x-model["center"])/model["scale"])),axis=1)
    if kind=="autoencoder": return np.mean((model.predict(x)-x)**2,axis=1)
    if kind=="isolation_forest": return -model.score_samples(x)
    return -model.decision_function(x)


def save_model(kind, model, path):
    """Save native formats or primitive arrays; never pickle/unpickle."""
    path=Path(path);path.mkdir(parents=True,exist_ok=False)
    arrays={};info={"kind":kind,"format":"primitive-npz-v1"}
    if kind=="xgboost": model.save_model(path/"model.ubj");info["format"]="xgboost-ubj"
    elif kind=="lightgbm": model.booster_.save_model(str(path/"model.txt"));info["format"]="lightgbm-text"
    elif kind=="catboost": model.save_model(str(path/"model.cbm"));info["format"]="catboost-native"
    elif kind=="logistic": arrays={"coef":model.coef_,"intercept":model.intercept_}
    elif kind in ("decision_tree","random_forest","extra_trees","isolation_forest"):
        trees=[model] if kind=="decision_tree" else model.estimators_
        info["trees"]=len(trees)
        if kind=="isolation_forest": info["max_samples"]=model.max_samples_
        for i,t in enumerate(trees):
            for k,v in {"left":t.tree_.children_left,"right":t.tree_.children_right,"feature":t.tree_.feature,"threshold":t.tree_.threshold,"value":t.tree_.value,"samples":t.tree_.n_node_samples}.items(): arrays[f"{i}_{k}"]=v
    elif kind=="hist_gradient":
        info["baseline"]=float(model._baseline_prediction[0,0]);info["trees"]=len(model._predictors)
        for i,p in enumerate(model._predictors): arrays[f"{i}_nodes"]=p[0].nodes
    elif kind in ("mlp","autoencoder"):
        info["layers"]=len(model.coefs_);info["epochs"]=model.research_epochs_
        for i,(w,b) in enumerate(zip(model.coefs_,model.intercepts_)): arrays[f"{i}_w"]=w;arrays[f"{i}_b"]=b
    elif kind=="robust_mad": arrays=model
    elif kind=="one_class_svm": arrays={"support":model.support_vectors_,"dual":model.dual_coef_,"intercept":model.intercept_,"gamma":np.array(model._gamma)}
    elif kind=="local_outlier": arrays={"fit":model._fit_X,"lrd":model._lrd,"distance":model._distances_fit_X_[:,-1],"neighbors":np.array(model.n_neighbors_),"offset":np.array(model.offset_)}
    else: raise ValueError(kind)
    if arrays: np.savez_compressed(path/"weights.npz",**arrays)
    info["files"]={p.name:digest(p) for p in path.iterdir()}
    write_json(path/"manifest.json",info)
    return info


def _tree(arr,i,x):
    left=arr[f"{i}_left"];right=arr[f"{i}_right"];feature=arr[f"{i}_feature"];threshold=arr[f"{i}_threshold"]
    nodes=np.zeros(len(x),dtype=int);depth=np.zeros(len(x),dtype=int)
    active=left[nodes]>=0
    while active.any():
        ids=np.flatnonzero(active);n=nodes[ids];nodes[ids]=np.where(x[ids,feature[n]]<=threshold[n],left[n],right[n]);depth[ids]+=1;active=left[nodes]>=0
    return nodes,depth


def _path_length(n):
    n=np.asarray(n);return np.where(n>2,2*(np.log(np.maximum(n-1,1))+.5772156649015329)-2*(n-1)/np.maximum(n,1),np.where(n==2,1.,0.))


def load_predictor(path):
    path=Path(path).resolve()
    if not path.is_relative_to(RESEARCH.resolve()): raise ValueError("Only trusted Phase13 local artifacts are allowed")
    info=json.loads((path/"manifest.json").read_text())
    for name,h in info["files"].items():
        if Path(name).name!=name or digest(path/name)!=h: raise ValueError("Artifact hash mismatch")
    kind=info["kind"]
    if kind=="xgboost":
        model=XGBClassifier(n_jobs=2);model.load_model(path/"model.ubj");return lambda x:model.predict_proba(x)[:,1]
    if kind=="lightgbm":
        model=Booster(model_file=str(path/"model.txt"));return lambda x:model.predict(x,num_threads=2)
    if kind=="catboost":
        model=CatBoostClassifier(thread_count=2);model.load_model(str(path/"model.cbm"));return lambda x:model.predict_proba(x,thread_count=2)[:,1]
    with np.load(path/"weights.npz",allow_pickle=False) as archive: arr={k:archive[k] for k in archive.files}
    def predict(x):
        if kind=="logistic": return expit(x@arr["coef"].ravel()+arr["intercept"][0])
        if kind in ("decision_tree","random_forest","extra_trees","isolation_forest"):
            p=np.zeros(len(x))
            for i in range(info["trees"]):
                nodes,depth=_tree(arr,i,x)
                if kind=="isolation_forest": p+=depth+_path_length(arr[f"{i}_samples"][nodes])
                else:
                    values=arr[f"{i}_value"][nodes,0];p+=values[:,1]/np.maximum(values.sum(axis=1),1e-20)
            if kind=="isolation_forest": return 2**(-p/(info["trees"]*_path_length(info["max_samples"])))
            return p/info["trees"]
        if kind=="hist_gradient":
            p=np.full(len(x),info["baseline"])
            for i in range(info["trees"]):
                tree=arr[f"{i}_nodes"];nodes=np.zeros(len(x),dtype=int);active=~tree["is_leaf"][nodes].astype(bool)
                while active.any():
                    ids=np.flatnonzero(active);n=nodes[ids];nodes[ids]=np.where(x[ids,tree["feature_idx"][n]]<=tree["num_threshold"][n],tree["left"][n],tree["right"][n]);active=~tree["is_leaf"][nodes].astype(bool)
                p+=tree["value"][nodes]
            return expit(p)
        if kind in ("mlp","autoencoder"):
            a=x
            for i in range(info["layers"]):
                a=a@arr[f"{i}_w"]+arr[f"{i}_b"]
                if i<info["layers"]-1: a=np.maximum(a,0)
            return expit(a.ravel()) if kind=="mlp" else np.mean((a-x)**2,axis=1)
        if kind=="robust_mad": return np.mean(np.log1p(abs((x-arr["center"])/arr["scale"])),axis=1)
        if kind=="one_class_svm":
            out=[]
            sv=arr["support"];s2=np.sum(sv**2,axis=1)
            for start in range(0,len(x),256):
                a=x[start:start+256];dist=np.maximum(np.sum(a**2,axis=1)[:,None]+s2[None,:]-2*a@sv.T,0);out.append(-(np.exp(-arr["gamma"]*dist)@arr["dual"].ravel()+arr["intercept"][0]))
            return np.concatenate(out)
        if kind=="local_outlier":
            nn=NearestNeighbors(n_neighbors=int(arr["neighbors"]),n_jobs=2).fit(arr["fit"]);dist,ids=nn.kneighbors(x)
            lrd=1/(np.mean(np.maximum(dist,arr["distance"][ids]),axis=1)+1e-10)
            return np.mean(arr["lrd"][ids],axis=1)/lrd+arr["offset"]
        raise ValueError(kind)
    return predict
