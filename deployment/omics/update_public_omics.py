#!/usr/bin/env python3
"""Build a deduplicated public omics catalogue for the 13 TFruitLLM species.

ENA is used as the INSDC metadata endpoint because it exposes records submitted
through NCBI SRA, ENA and DDBJ DRA in one schema.  Runs are grouped by study so
mirrored records are not counted repeatedly.
"""
from __future__ import annotations

import json
import re
import time
import urllib.parse
import urllib.request
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUTPUT = ROOT / "dist" / "data" / "public-omics.json"
SPECIES = {
    "pineapple": "Ananas comosus",
    "passionfruit": "Passiflora edulis",
    "avocado": "Persea americana",
    "sugarapple": "Annona squamosa",
    "guava": "Psidium guajava",
    "rambutan": "Nephelium lappaceum",
    "wampee": "Clausena lansium",
    "dragonfruit": "Selenicereus undatus",
    "litchi": "Litchi chinensis",
    "durian": "Durio zibethinus",
    "longan": "Dimocarpus longan",
    "mango": "Mangifera indica",
    "cashew": "Anacardium occidentale",
}
VERIFIED_GSA = {
    "passionfruit": [{
        "theme": "development", "omicsType": "RNA-seq transcriptome",
        "bioproject": "PRJCA004232", "studyAccession": "CRA003773",
        "title": "De novo RNA sequencing of different organs from Passiflora edulis",
        "platform": "Illumina HiSeq X Ten", "context": "leaf; flower; root; seed; stem; fruit",
        "runs": ["CRR242633", "CRR242634"], "runCount": 6,
        "repositories": ["CNCB GSA"], "status": "Verified CNCB GSA project",
        "url": "https://ngdc.cncb.ac.cn/gsa/browse/CRA003773",
    }],
    "durian": [{
        "theme": "development", "omicsType": "RNA-seq transcriptome",
        "bioproject": "PRJCA023599", "studyAccession": "CRA024309",
        "title": "Durian RNA-Seq for stem", "platform": "Illumina HiSeq 2000",
        "context": "stem", "runs": ["CRR1712701"], "runCount": 1,
        "repositories": ["CNCB GSA"], "status": "Verified CNCB GSA project",
        "url": "https://ngdc.cncb.ac.cn/gsa/browse/CRA024309",
    }],
    "longan": [{
        "theme": "development", "omicsType": "RNA-seq transcriptome",
        "bioproject": "PRJCA024894", "studyAccession": "CRA015692",
        "title": "Longan continuous flowering", "platform": "Illumina RNA-Seq",
        "context": "continuous-flowering and once-flowering cultivars; mature leaf",
        "runs": [], "runCount": 9, "repositories": ["CNCB GSA"],
        "status": "Verified CNCB GSA project",
        "url": "https://ngdc.cncb.ac.cn/gsa/browse/CRA015692",
    }],
    "mango": [{
        "theme": "stress", "omicsType": "RNA-seq transcriptome",
        "bioproject": "PRJCA025947", "studyAccession": "CRA016366",
        "title": "RNA-seq data of cold tolerant and non-cold tolerant mango varieties under cold stress",
        "platform": "Illumina RNA-Seq", "context": "leaf; 4 C cold treatment; tolerant and susceptible cultivars",
        "runs": [], "runCount": 30, "repositories": ["CNCB GSA"],
        "status": "Verified CNCB GSA project",
        "url": "https://ngdc.cncb.ac.cn/gsa/browse/CRA016366",
    }],
}
FIELDS = [
    "run_accession", "study_accession", "secondary_study_accession",
    "study_title", "experiment_title", "sample_title", "sample_description",
    "library_strategy", "library_source", "library_selection",
    "instrument_platform", "scientific_name", "first_public",
]
OMICS_STRATEGIES = {
    "RNA-SEQ", "MIRNA-SEQ", "NCRNA-SEQ", "CHIP-SEQ", "BISULFITE-SEQ",
    "ATAC-SEQ", "RIP-SEQ", "CLIP-SEQ", "FAIRE-SEQ", "DNASE-HYPERSENSITIVITY",
    "CAGE", "FL-CDNA", "EST", "OTHER",
}
STRESS = re.compile(
    r"stress|drought|dehydrat|salt|salinity|cold|chill|freez|heat|temperature|"
    r"flood|waterlog|hypoxi|oxidative|disease|pathogen|infect|fung|virus|"
    r"bacter|anthracnose|\bwilt\b|\brot\b|\bpest\b|herbiv|defen[cs]e|immune|toxic|uv[- ]|"
    r"aluminum|cadmium|arsenic|copper|iron deficiency",
    re.I,
)
FUNCTIONAL_OTHER = re.compile(
    r"\brna\b|rna[- ]?seq|transcript|iso[- ]?seq|cdna|expression|epigen|methyl|bisulfite|"
    r"atac|chip[- ]?seq|chromatin|small rna|mirna|ncrna|full[- ]length",
    re.I,
)
GENOME_ONLY_TITLE = re.compile(r"genome sequencing|genome assembly|whole[- ]genome|\bwgs\b|resequencing", re.I)


def fetch_json(url: str, attempts: int = 4):
    request = urllib.request.Request(url, headers={"User-Agent": "TFruitLLM-omics-curator/1.0"})
    for attempt in range(attempts):
        try:
            with urllib.request.urlopen(request, timeout=120) as response:
                return json.load(response)
        except Exception:
            if attempt + 1 == attempts:
                raise
            time.sleep(2 ** attempt)


def ena_runs(scientific_name: str):
    query = f'scientific_name="{scientific_name}"'
    params = urllib.parse.urlencode({
        "result": "read_run", "query": query, "fields": ",".join(FIELDS),
        "format": "json", "limit": "0",
    })
    return fetch_json("https://www.ebi.ac.uk/ena/portal/api/search?" + params)


def normalize_strategy(value: str):
    return (value or "").strip().upper().replace("_", "-")


def omics_type(strategy: str, selection: str):
    combined = f"{strategy} {selection}".upper()
    if "ATAC" in combined: return "ATAC-seq"
    if "CHIP" in combined: return "ChIP-seq"
    if "BISULFITE" in combined or "METHYL" in combined: return "DNA methylation sequencing"
    if "MIRNA" in combined: return "miRNA-seq"
    if "NCRNA" in combined: return "ncRNA-seq"
    if "RNA" in combined or "TRANSCRIPT" in combined or "CDNA" in combined: return "RNA-seq transcriptome"
    return "Other functional sequencing"


def repository_for_run(run: str):
    if run.startswith("SRR"): return "NCBI SRA"
    if run.startswith("ERR"): return "ENA"
    if run.startswith("DRR"): return "DDBJ DRA"
    return "INSDC"


def build_species(scientific_name: str):
    projects = defaultdict(list)
    for row in ena_runs(scientific_name):
        strategy = normalize_strategy(row.get("library_strategy", ""))
        if strategy not in OMICS_STRATEGIES:
            continue
        metadata_text = " ".join(str(row.get(field, "")) for field in (
            "study_title", "experiment_title", "sample_title", "sample_description",
            "library_source", "library_selection",
        ))
        if strategy == "OTHER" and not FUNCTIONAL_OTHER.search(metadata_text):
            continue
        title_text = f"{row.get('study_title', '')} {row.get('experiment_title', '')}"
        if strategy == "OTHER" and GENOME_ONLY_TITLE.search(title_text):
            continue
        study = row.get("study_accession") or row.get("secondary_study_accession")
        if study:
            projects[study].append(row)

    records = []
    for study, rows in sorted(projects.items()):
        first = rows[0]
        runs = sorted({row.get("run_accession", "") for row in rows if row.get("run_accession")})
        text = " ".join(
            str(row.get(field, ""))
            for row in rows
            for field in ("study_title", "experiment_title", "sample_title", "sample_description")
        )
        repositories = sorted({repository_for_run(run) for run in runs})
        secondary = first.get("secondary_study_accession", "")
        bioproject = study if study.startswith("PRJ") else secondary or study
        records.append({
            "theme": "stress" if STRESS.search(text) else "development",
            "classification": "keyword-supported" if STRESS.search(text) else "development/default-review",
            "omicsType": omics_type(first.get("library_strategy", ""), first.get("library_selection", "")),
            "bioproject": bioproject,
            "studyAccession": study,
            "title": first.get("study_title") or first.get("experiment_title") or study,
            "platform": ", ".join(sorted({r.get("instrument_platform", "") for r in rows if r.get("instrument_platform")})),
            "context": "; ".join(dict.fromkeys(r.get("sample_title", "") for r in rows if r.get("sample_title")))[:600],
            "runs": runs,
            "runCount": len(runs),
            "repositories": repositories,
            "firstPublic": first.get("first_public", ""),
            "status": "Public INSDC metadata",
            "url": f"https://www.ebi.ac.uk/ena/browser/view/{urllib.parse.quote(study)}",
        })
    return records


def main():
    catalogue = {
        "sourceDate": time.strftime("%Y-%m-%d"),
        "sources": ["NCBI SRA", "ENA", "DDBJ DRA", "CNCB GSA"],
        "note": "INSDC records are harvested through ENA and deduplicated by study accession. CNCB GSA additions are maintained separately when verified.",
        "species": {},
    }
    for key, scientific_name in SPECIES.items():
        print(f"Fetching {scientific_name}...", flush=True)
        catalogue["species"][key] = build_species(scientific_name) + VERIFIED_GSA.get(key, [])
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(json.dumps(catalogue, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    for key, records in catalogue["species"].items():
        development = sum(r["theme"] == "development" for r in records)
        stress = sum(r["theme"] == "stress" for r in records)
        print(f"{key}: {len(records)} projects ({development} development, {stress} stress)")


if __name__ == "__main__":
    main()
