"""Canonical public downloads only. No login, credentials, mirrors, unpickling or execution."""
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import Request, urlopen
import zipfile

ROOT = Path(__file__).resolve().parents[2]
RAW = ROOT / "data/external/phase13-20261121/raw"
RESEARCH = ROOT / "models/research/phase13-20261121"
SOURCES = {
    "ulb": ("https://www.kaggle.com/api/v1/datasets/download/mlg-ulb/creditcardfraud", "ODbL-1.0 / DbCL-1.0", "REAL_DERIVED"),
    "elliptic": ("https://www.kaggle.com/api/v1/datasets/download/ellipticco/elliptic-data-set", "CC-BY-NC-ND-4.0", "REAL_DERIVED"),
    "paysim": ("https://www.kaggle.com/api/v1/datasets/download/ealaxi/paysim1", "CC-BY-SA-4.0", "SIMULATED"),
    "baf": ("https://www.kaggle.com/api/v1/datasets/download/sgpjesus/bank-account-fraud-dataset-neurips-2022", "CC-BY-NC-SA-4.0; datasheet also says NC-ND: observe stricter local-only scope", "SYNTHETIC"),
    "aml_small": ("https://www.kaggle.com/api/v1/datasets/download/ealtman2019/ibm-transactions-for-anti-money-laundering-aml/HI-Small_Trans.csv", "CDLA-Sharing-1.0", "SIMULATED"),
}


def digest(path):
    h = sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(4*1024*1024), b""):
            h.update(block)
    return h.hexdigest()


def download(name, url, license_name, provenance):
    destination = RAW / name
    destination.mkdir(parents=True, exist_ok=False)
    suffix = ".csv" if name == "zenodo_claim" else ".zip"
    archive = destination / ("source" + suffix)
    request = Request(url, headers={"User-Agent": "Phase13AcademicResearch/1.0"})
    start = datetime.now(timezone.utc).isoformat()
    with urlopen(request, timeout=60) as response, archive.open("xb") as output:
        expected = int(response.headers.get("Content-Length", 0))
        if expected > 2_000_000_000:
            raise ValueError("Canonical artifact exceeds declared per-download resource budget")
        content_type = response.headers.get("Content-Type", "")
        if "text/html" in content_type:
            raise ValueError("Login/HTML response is not a dataset; do not bypass it")
        host = urlsplit(response.geturl()).hostname
        size = 0
        while block := response.read(4*1024*1024):
            output.write(block); size += len(block)
            if size > 2_000_000_000:
                raise ValueError("Download resource budget exceeded")
        if expected and size != expected:
            raise ValueError("Incomplete download")
    files = []
    if suffix == ".zip":
        with zipfile.ZipFile(archive) as bundle:
            if sum(info.file_size for info in bundle.infolist()) > 3_000_000_000:
                raise ValueError("Expanded archive exceeds research budget")
            for info in bundle.infolist():
                if info.is_dir():
                    continue
                target = (destination / info.filename).resolve()
                if not target.is_relative_to(destination.resolve()) or (info.external_attr >> 16) & 0o170000 == 0o120000:
                    raise ValueError("Unsafe archive path")
                if target.suffix.lower() not in {".csv", ".txt", ".md", ".pdf", ".parquet"}:
                    raise ValueError("Unexpected downloadable data file type")
                target.parent.mkdir(parents=True, exist_ok=True)
                with bundle.open(info) as stream, target.open("xb") as output:
                    for block in iter(lambda: stream.read(4*1024*1024), b""):
                        output.write(block)
                files.append({"path": target.relative_to(ROOT).as_posix(), "bytes": target.stat().st_size, "sha256": digest(target)})
    else:
        files.append({"path": archive.relative_to(ROOT).as_posix(), "bytes": size, "sha256": digest(archive)})
    manifest = {"name": name, "source_url": url, "download_started_utc": start, "download_completed_utc": datetime.now(timezone.utc).isoformat(),
                "http_status": 200, "final_host": host, "archive_bytes": size, "archive_sha256": digest(archive),
                "license": license_name, "provenance": provenance, "approved_research_scope": "Local non-commercial university benchmarking only; no raw/derived data or restricted artifacts published",
                "authentication_used": False, "files": files, "schema_and_label_audit": "Recorded separately after parsing; manifest is immutable"}
    with (destination / "manifest.json").open("x", encoding="utf-8") as stream:
        json.dump(manifest, stream, indent=2)
    print(json.dumps({"downloaded": name, "bytes": size, "files": len(files), "sha256": manifest["archive_sha256"]}), flush=True)
    return manifest


def main():
    RAW.mkdir(parents=True, exist_ok=True)
    results = {}
    for name, (url, license_name, provenance) in SOURCES.items():
        try:
            results[name] = download(name, url, license_name, provenance)
        except Exception as error:
            results[name] = {"error": type(error).__name__, "detail": str(error)[:240], "no_substitution": True}
            print(json.dumps({"blocked": name, **results[name]}), flush=True)
    # Publisher-declared CC-BY record, but production provenance is unverified until overlap checks.
    metadata = json.loads((RESEARCH / "zenodo-metadata.json").read_text())
    if metadata.get("metadata", {}).get("license", {}).get("id") == "cc-by-4.0":
        file = metadata["files"][0]
        try:
            results["zenodo_claim"] = download("zenodo_claim", file["links"]["self"], "CC-BY-4.0", "UNVERIFIED")
        except Exception as error:
            results["zenodo_claim"] = {"error": type(error).__name__, "detail": str(error)[:240]}
    with (RESEARCH / "acquisition-results.json").open("x", encoding="utf-8") as stream:
        json.dump(results, stream, indent=2)


if __name__ == "__main__":
    main()
