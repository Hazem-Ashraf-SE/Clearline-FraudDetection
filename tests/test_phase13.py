"""Research safety, causal partitions, train-only transforms and portable artifacts."""
import json
from pathlib import Path
import numpy as np
import pandas as pd
import pytest
from threadpoolctl import threadpool_limits
from src.phase13 import models
from src.phase13.data import adapt, partition
from src.phase13.metrics import threshold, calibration_fit, calibrate
from src.phase13.study import cv_indices


def test_preprocessing_cannot_learn_future_categories_or_imputation():
    train=pd.DataFrame({"amount":[1.,3.,np.nan],"kind":["A","B","A"],"constant":[7,7,7]})
    future=pd.DataFrame({"amount":[np.nan,100000.],"kind":["FUTURE","FUTURE"],"constant":[9,9]})
    pp=models.Preprocessor().fit(train);before=json.dumps(pp.state(),sort_keys=True)
    a=pp.transform(future)
    assert before==json.dumps(pp.state(),sort_keys=True)
    assert pp.median[0]==2 and "FUTURE" not in pp.categories["kind"]
    assert a.shape[1]==3 and np.isfinite(a).all()
    with pytest.raises(ValueError,match="schema"):pp.transform(future[["kind","amount","constant"]])


def test_authentic_schema_drops_paysim_post_outcome_columns():
    frame=pd.DataFrame({"step":[1],"type":["TRANSFER"],"amount":[10.],"nameOrig":["C1"],"nameDest":["C2"],"isFraud":[1],"isFlaggedFraud":[1],"oldbalanceOrg":[10],"newbalanceOrig":[0],"oldbalanceDest":[0],"newbalanceDest":[10]})
    x,y,t,o,d,a=adapt("paysim",frame)
    assert list(x)==["type","amount"] and y.iloc[0]==1 and o[0]=="C1"
    assert partition("elliptic",np.array([25,26,30,31,34,35,39,40])).tolist()==[0,1,1,2,2,3,3,4]


def test_policy_point_respects_ties_and_budget():
    y=np.array([1,0,0,0]);p=np.array([.9,.9,.1,.1]);t=threshold(y,p,.0,.3)
    assert t>1
    y=np.r_[np.ones(2),np.zeros(998)];p=np.r_[.99,.98,np.zeros(998)]
    t=threshold(y,p);assert np.sum(p>=t)==2
    state=calibration_fit(np.array([0,0,1,1]),np.array([.1,.2,.7,.9]));assert np.all(np.diff(calibrate(np.array([.1,.2,.8]),state))>0)


def test_time_group_folds_exclude_future_and_shared_accounts():
    n=1200;meta=pd.DataFrame({"time":np.arange(n),"origin":[f"c{i%61}" for i in range(n)],"y":np.arange(n)%2})
    for train,val in cv_indices(meta):
        assert meta.time.iloc[train].max()<meta.time.iloc[val].min()
        assert not(set(meta.origin.iloc[train])&set(meta.origin.iloc[val]))


@pytest.mark.parametrize("kind",[*models.SUPERVISED,"mlp",*models.ANOMALIES])
def test_nonpickle_native_artifact_roundtrip(kind,tmp_path,monkeypatch):
    monkeypatch.setattr(models,"RESEARCH",tmp_path)
    rng=np.random.default_rng(123);x=rng.normal(size=(180,5)).astype("float32");y=(x[:,0]+.5*x[:,1]>1).astype(int)
    with threadpool_limits(limits=2):
        if kind in models.ANOMALIES:
            model=models.fit_anomaly(kind,x);expected=models.anomaly_score(kind,model,x[150:])
        else:
            model=models.fit_model(kind,x,y,True);expected=model.predict_proba(x[150:])[:,1]
        models.save_model(kind,model,tmp_path/kind);actual=models.load_predictor(tmp_path/kind)(x[150:])
    np.testing.assert_allclose(actual,expected,atol=3e-4,rtol=3e-4)
    assert not list((tmp_path/kind).glob("*.joblib"))
    manifest=json.loads((tmp_path/kind/"manifest.json").read_text());artifact=tmp_path/kind/next(iter(manifest["files"]))
    with artifact.open("ab") as f:f.write(b"tamper")
    with pytest.raises(ValueError,match="hash"):models.load_predictor(tmp_path/kind)


def test_same_seed_reproduces_and_external_paths_rejected(tmp_path):
    rng=np.random.default_rng(17);x=rng.normal(size=(100,3));y=(x[:,0]>0).astype(int)
    a=models.fit_model("decision_tree",x,y);b=models.fit_model("decision_tree",x,y)
    np.testing.assert_array_equal(a.predict_proba(x),b.predict_proba(x))
    with pytest.raises(ValueError,match="trusted"):models.load_predictor(tmp_path)


def test_configuration_records_nan_sentinel_without_invalid_json(tmp_path):
    from src.phase13.data import write_json
    p=tmp_path/"config.json";write_json(p,{"missing":float("nan")})
    assert json.loads(p.read_text())["missing"]=={"nonfinite_sentinel":"nan"}


def test_final_marker_and_hash_fail_before_any_data_read(tmp_path,monkeypatch):
    from src.phase13 import study
    from src.phase13.acquire import digest
    from src.phase13.data import write_json
    folder=tmp_path/"ulb";folder.mkdir();protocol=tmp_path/"protocol.json";protocol.write_text('{}')
    artifact=folder/"weights";artifact.write_bytes(b'original')
    write_json(folder/"frozen.json",{"protocol_sha256":digest(protocol),"files":{"weights":digest(artifact)}})
    monkeypatch.setattr(study,"verify",lambda:None);monkeypatch.setattr(study,"STUDIES",tmp_path);monkeypatch.setattr(study,"PROTOCOL",protocol)
    def forbidden_read(*args):raise AssertionError("Final data read despite consumed marker or bad hash")
    monkeypatch.setattr(study,"load",forbidden_read)
    (folder/"FINAL_EVALUATION_STARTED").write_text('{}')
    with pytest.raises(FileExistsError):study.evaluate("ulb")
    artifact.write_bytes(b'tampered')
    with pytest.raises(ValueError,match="integrity"):study.evaluate("ulb")


def test_research_is_not_imported_by_serving_paths():
    root=Path(__file__).resolve().parents[1]
    for directory in ("app","web"):
        for file in (root/directory).rglob('*'):
            if file.suffix in ('.py','.js','.jsx','.ts','.tsx'):
                assert 'src.phase13' not in file.read_text(encoding='utf-8')
