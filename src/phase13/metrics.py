"""Policy-separated calibration, operating points and descriptive uncertainty."""
import numpy as np
from scipy.special import expit, logit
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, roc_auc_score, brier_score_loss


def calibration_fit(y, score):
    z=logit(np.clip(score,1e-6,1-1e-6)).reshape(-1,1)
    model=LogisticRegression(C=1.,max_iter=300).fit(z,y)
    return {"slope":float(model.coef_[0,0]),"intercept":float(model.intercept_[0]),"fit_partition":"calibration only","method":"regularized Platt on clipped log-odds"}


def calibrate(score, state): return expit(state["slope"]*logit(np.clip(score,1e-6,1-1e-6))+state["intercept"])


def threshold(y,p,fpr=.001,alert=.01):
    # Ties are indivisible. No final-label oracle is used to freeze this point.
    order=np.argsort(-p,kind="stable");yy=np.asarray(y)[order];pp=p[order]
    ends=np.r_[np.flatnonzero(pp[:-1]!=pp[1:]),len(p)-1]
    tp=np.cumsum(yy)[ends];fp=(ends+1)-tp
    valid=(fp/max((yy==0).sum(),1)<=fpr)&((ends+1)/len(y)<=alert)
    if not valid.any(): return 1.00000001
    return float(pp[ends[np.flatnonzero(valid)[np.argmax(tp[valid])]]])


def basic(y,p,t,amount=None):
    y=np.asarray(y,dtype=int);p=np.asarray(p,dtype=float);a=p>=t;n=len(y)
    tp=int(np.sum(a&(y==1)));fp=int(np.sum(a&(y==0)));fn=int(np.sum(~a&(y==1)));tn=n-tp-fp-fn
    recall=tp/max(tp+fn,1);precision=tp/max(tp+fp,1);fpr=fp/max(fp+tn,1)
    result={"n":n,"positives":int(y.sum()),"prevalence":float(y.mean()),"pr_auc":float(average_precision_score(y,p)),"roc_auc":float(roc_auc_score(y,p)) if len(np.unique(y))==2 else None,"threshold":float(t),"tp":tp,"fp":fp,"fn":fn,"tn":tn,"precision":precision,"recall":recall,"f1":2*precision*recall/max(precision+recall,1e-15),"f2":5*precision*recall/max(4*precision+recall,1e-15),"fpr":fpr,"fnr":1-recall,"alert_rate":float(a.mean()),"brier":float(brier_score_loss(y,p)),"expected_cost_per_1000_FP1_FN100":float((fp+100*fn)/n*1000)}
    bins=[];ece=0.
    for low in np.linspace(0,.9,10):
        mask=(p>=low)&(p<(low+.1000001 if low>.89 else low+.1))
        if mask.any():
            prediction=float(p[mask].mean());observed=float(y[mask].mean());ece+=mask.mean()*abs(prediction-observed);bins.append({"low":float(low),"n":int(mask.sum()),"prediction":prediction,"observed":observed})
    result["ece10"]=float(ece);result["calibration_bins"]=bins
    result["prevalence_sensitivity"]={str(pi):{"precision_at_same_tpr_fpr":float(pi*recall/max(pi*recall+(1-pi)*fpr,1e-15)),"alert_rate":float(pi*recall+(1-pi)*fpr)} for pi in (.001,.005,.01,.05)}
    result["oracle_ranking_diagnostics_NOT_deployable"]={}
    for label,f,a_budget in (("fpr0.1pct",.001,1.),("alerts1pct",1.,.01)):
        point=threshold(y,p,f,a_budget);alerts=p>=point
        result["oracle_ranking_diagnostics_NOT_deployable"][label]={"precision":float(y[alerts].mean()) if alerts.any() else 0.,"recall":float(np.sum(y[alerts])/max(y.sum(),1)),"fpr":float(np.sum(alerts&(y==0))/max(np.sum(y==0),1)),"alert_rate":float(alerts.mean())}
    if amount is not None and np.isfinite(amount).all() and np.all(amount>=0):
        result["fraud_value_interception_ratio"]=float(np.sum(amount[a&(y==1)])/max(np.sum(amount[y==1]),1e-15))
        result["legitimate_value_disrupted_ratio"]=float(np.sum(amount[a&(y==0)])/max(np.sum(amount[y==0]),1e-15))
    else:
        result["fraud_value_interception_ratio"]=None;result["legitimate_value_disrupted_ratio"]=None
    return result


def intervals(y,p,t,time,seed=131121):
    # Resample chronological blocks; public datasets lack independent custodians.
    y=np.asarray(y);blocks=np.array_split(np.arange(len(y)),min(12,len(y)))
    rng=np.random.default_rng(seed);rows=[]
    for _ in range(150):
        ids=np.concatenate([blocks[i] for i in rng.integers(0,len(blocks),len(blocks))]);yy=y[ids];aa=p[ids]>=t
        if yy.sum()==0 or (yy==0).sum()==0: continue
        rows.append([average_precision_score(yy,p[ids]),np.sum(aa& (yy==1))/yy.sum(),np.sum(aa&(yy==0))/(yy==0).sum()])
    if not rows:return {}
    a=np.quantile(rows,[.025,.975],axis=0)
    return {k:[float(a[0,i]),float(a[1,i])] for i,k in enumerate(("pr_auc","recall","fpr"))}
