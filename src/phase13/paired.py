"""Descriptive paired uncertainty from saved final scores, without refitting."""
import json
import numpy as np
from sklearn.metrics import average_precision_score
from .data import NAMES, write_json, SEED
from .acquire import RESEARCH
from .study import STUDIES


def main():
    output={}
    for name in NAMES:
        folder=STUDIES/name;frozen=json.loads((folder/"frozen.json").read_text());base=frozen["nominee"]
        with np.load(folder/"final-predictions.npz",allow_pickle=False) as archive:data={k:archive[k] for k in archive.files}
        y=data["y"];baseline=data[base]>=frozen["thresholds"][base];blocks=np.array_split(np.arange(len(y)),12);rows={}
        rng=np.random.default_rng(SEED);samples=[np.concatenate([blocks[j] for j in rng.integers(0,12,12)]) for _ in range(150)]
        for kind in ("simple_mean","stacking","fusion_0.1","fusion_0.25","isolation_forest","local_outlier","one_class_svm","robust_mad","autoencoder"):
            a=data[kind]>=frozen["thresholds"][kind];deltas=[]
            for ids in samples:
                yy=y[ids];pos=yy==1;neg=yy==0
                if not pos.any() or not neg.any():continue
                delta=a[ids].astype(float)-baseline[ids].astype(float)
                deltas.append([np.mean(delta[pos]),np.mean(delta[neg]),average_precision_score(yy,data[kind][ids])-average_precision_score(yy,data[base][ids])])
            bounds=np.quantile(deltas,[.025,.975],axis=0)
            rows[kind]={"recall_delta_ci95":bounds[:,0].tolist(),"fpr_delta_ci95":bounds[:,1].tolist(),"pr_auc_delta_ci95":bounds[:,2].tolist(),"reliably_positive_capture_and_nonpositive_fpr_in_this_resample":bool(bounds[0,0]>0 and bounds[1,1]<=0)}
        output[name]={"baseline":base,"paired_comparisons":rows,"interpretation":"descriptive same-observation time-block bootstrap, not multiple-comparison adjusted, not a new test or final-based model selection"}
    write_json(RESEARCH/"paired-comparisons.json",output)


if __name__=="__main__":main()
