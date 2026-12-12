"""Read-only integrity validation; never retrain or rescore inspected finals."""
from datetime import datetime, timezone
import argparse
import importlib.metadata
import json
from pathlib import Path
import re
from .acquire import RESEARCH, ROOT, RAW, digest
from .data import NAMES, processed_path, write_json
from .study import STUDIES, PROTOCOL, verify


def main():
    parser=argparse.ArgumentParser();parser.add_argument("--out",type=Path,default=RESEARCH/"verification.json");args=parser.parse_args()
    if not args.out.resolve().is_relative_to(RESEARCH.resolve()):raise ValueError("Verification outputs must stay in Phase13 research")
    protocol=verify();checks={};studies={};artifacts=0
    for name,version in protocol["dependencies"].items():
        if importlib.metadata.version(name)!=version:raise ValueError("Dependency version changed: "+name)
    runtime=json.loads((RESEARCH/"research-runtime-sha256.json").read_text())
    for file,h in runtime["files"].items():
        if digest(RESEARCH/"runtime"/file)!=h:raise ValueError("Research runtime bytes changed")
    for name in NAMES:
        folder=STUDIES/name;frozen=json.loads((folder/"frozen.json").read_text());marker=json.loads((folder/"FINAL_EVALUATION_STARTED").read_text())
        if marker["frozen_sha256"]!=digest(folder/"frozen.json"):raise ValueError("Final marker hash mismatch")
        for file,h in frozen["files"].items():
            if digest(folder/file)!=h:raise ValueError("Frozen research bytes changed: "+name+"/"+file)
            artifacts+=1
        result=json.loads((folder/"final-results.json").read_text())
        if result["identity"]!=frozen["identity"]:raise ValueError("Identity mismatch")
        pm=json.loads((processed_path(name)/"manifest.json").read_text())
        for file,h in pm["files"].items():
            if digest(processed_path(name)/file)!=h:raise ValueError("Processed data hash mismatch")
        raw_manifest=RAW/name/("manifest-validated-csv.json" if name=="aml_small" else "manifest.json")
        raw=json.loads(raw_manifest.read_text())
        if name=="aml_small":
            if digest(RAW/name/"source.zip")!=raw["sha256"]:raise ValueError("Raw IBM integrity failure")
        else:
            if digest(RAW/name/"source.zip")!=raw["archive_sha256"]:raise ValueError("Canonical archive changed")
            for file in raw["files"]:
                if digest(ROOT/file["path"])!=file["sha256"]:raise ValueError("Raw dataset changed")
        studies[name]={"identity":frozen["identity"],"final_complete":True,"frozen_files":len(frozen["files"]),"final_results_sha256":digest(folder/"final-results.json"),"final_predictions_sha256":digest(folder/"final-predictions.npz"),"frozen_sha256":digest(folder/"frozen.json")}
    baseline=json.loads((RESEARCH/"baseline-sha256.json").read_text());changed=[];missing=[]
    for file,h in baseline.items():
        p=ROOT/file
        if not p.exists():missing.append(file)
        elif digest(p)!=h:changed.append(file)
    allowed={"docs/HANDOFF.md","docs/STATE.md","docs/TASKS.md","docs/DECISIONS.md"}
    protected_changed=[p for p in changed if p not in allowed]
    if missing or protected_changed:raise ValueError("Protected baseline changed: "+str(missing+protected_changed))
    tests={}
    for name in ("models","models-ci-candidate","models-research-phase3-frozen-candidate"):
        path=RESEARCH/f"final-regression-{name}.txt";text=path.read_text(encoding="utf-8",errors="replace");match=re.search(r"(\d+) passed, (\d+) warnings in ([^\n]+)",text)
        if not match or " failed" in text:raise ValueError("Full regression not complete: "+name)
        tests[name]={"passed":int(match[1]),"warnings":int(match[2]),"elapsed":match[3].strip(),"log_sha256":digest(path)}
    node=(RESEARCH/"final-node.txt").read_text(encoding="utf-8",errors="replace")
    if not re.search(r"pass 40",node) or not re.search(r"fail 0",node):raise ValueError("Node tests incomplete")
    build=(RESEARCH/"build.txt").read_text(encoding="utf-8",errors="replace")
    if "built in" not in build:raise ValueError("Build incomplete")
    identities=json.loads((RESEARCH/"node-identities.json").read_text(encoding="utf-8-sig"))
    if identities!={"production":"dsi-wallet-b2c18f74b717e350","rollback":"dsi-wallet-a169563749b7caa9","challenger":"dsi-wallet-challenger-708f3ec07d0bc414"}:raise ValueError("Node identity changed")
    legacy=json.loads((RESEARCH/"phase10-identities.json").read_text())
    if not legacy["checks_passed"]:raise ValueError("Legacy identity/locks failed")
    refits=json.loads((RESEARCH/"reproducibility/results.json").read_text())
    if not all(v["passed"] and not v["final_scored"] for v in refits.values()):raise ValueError("Refit reproducibility failed")
    profiles=json.loads((RESEARCH/"resource-profiles.json").read_text());profile_count=sum(len(v) for v in profiles.values())
    if profile_count!=70 or not all(v["finite_scores"] and not v["final_scored"] for rows in profiles.values() for v in rows.values()):raise ValueError("Resource scoring failed")
    complete=json.loads((RESEARCH/"complete-artifact-index.json").read_text())
    for entry in complete["entries"]:
        path=ROOT/entry["path"]
        if digest(path)!=entry["manifest_sha256"]:raise ValueError("Artifact index hash failure")
        for file,h in entry["weights"].items():
            if digest(path.parent/file)!=h:raise ValueError("Indexed weights changed")
    docs=list((ROOT/"docs/phase13").glob("PHASE13-*.md"))
    if len(docs)!=10:raise ValueError("Expected exactly10 reports")
    broken=[]
    for p in docs:
        for link in re.findall(r"\]\(([^)]+)\)",p.read_text(encoding="utf-8")):
            if "://" not in link and not (p.parent/link).exists():broken.append((p.name,link))
    if broken:raise ValueError("Broken report links: "+str(broken))
    evidence={"created_utc":datetime.now(timezone.utc).isoformat(),"all_checks_passed":True,"git_repository_exists":(ROOT/".git").exists(),"protocol_sha256":digest(PROTOCOL),"protected_baseline_files":len(baseline),"preexisting_unchanged_files":len(baseline)-len(changed),"expected_current_doc_changes":changed,"protected_changed":protected_changed,"missing":missing,"studies":studies,"frozen_candidate_files_checked":artifacts,"indexed_model_fits":complete["count"],"python_regressions":tests,"node":{"passed":40,"failed":0,"log_sha256":digest(RESEARCH/"final-node.txt")},"build":{"passed":True,"log_sha256":digest(RESEARCH/"build.txt")},"browser":{"status":"NOT_APPLICABLE_NO_UI_CHANGE","reason":"research CLI, offline models, reports and static figures only; no serving/UI source changed, no browser/payment operation"},"node_identities":identities,"legacy_identity_check":legacy["checks_passed"],"refits":refits,"resource_process_probes":profile_count,"reports":{p.name:digest(p) for p in docs},"final_reruns":0,"serving_policy_changes":0,"real_payments":0,"independent_human_validation":"NOT_PERFORMED; developer-executed external benchmark"}
    write_json(args.out,evidence)
    print(json.dumps({k:evidence[k] for k in ("all_checks_passed","preexisting_unchanged_files","protected_changed","indexed_model_fits","resource_process_probes")},indent=2))


if __name__=="__main__":main()
