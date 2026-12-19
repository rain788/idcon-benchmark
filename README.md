# IdCon: Identity-Consensus Diagnosis Benchmark

Can a system certify a requirement when several graph embeddings fit the same record?
A first-match pipeline can change its answer with the search order. IdCon distinguishes
agreement, disagreement, missing observations and the absence of a match. It provides fixed
tasks, reference labels, scoring rules and exact baselines.

[Paper](paper/pvldb/IdCon_PVLDB.pdf) · [Extended report](paper/pvldb/IdCon_PVLDB_extended.pdf) · [Reproduction guide](REPRODUCE.md) · [Data terms](DATA_LICENSE.md)

This branch covers the public snapshot of *IdCon: Identity-Consensus Diagnosis over Ambiguous Graph Embeddings*.
The paper and measurements are the ones in [44d9218](https://github.com/rain788/idcon-benchmark/tree/44d921855221092fbe54b1ae4ae9011685818d98).
The D6 design and drivers describe follow-up work. The checks cover the three benchmark stages and D1–D5.

From the repository root, run `python -B tools/check_release.py` with Python 3.10.
This offline check verifies the frozen records and the public HPRD-H labels using only the standard library.
Continue with the [quick start](#quick-start) for tables, examples and input checks.

## How the study was run

The study ran in three stages, each fixed by a design record written before that stage's runs.
The records, their amendments and the run logs are released; their times are the authors' own.
Two result folders keep their working names because the frozen records refer to them by path:

| stage | design record | adds |
|---|---|---|
| 1 | `experiment/results/{idcon_hard,idcon_hprd}/` (local hash-stamped records), Amendments 1-3 | IdCon-Hard, IdCon-HPRD; LAD, Glasgow, CP-SAT, Trad-CP, first-match; two unpublished solvers of the authors |
| 2 | `experiment/results/revision_r1/design.json`, Amendment 4 | IdCon-HPRD-X, IdCon-HPRD-H; Enum-Glasgow, Enum-VF2, ASP-cautious; 10 s reruns; re-check of reference negatives; the authors' solvers dropped from the benchmark |
| 3 | `experiment/results/revision_r2/design.json`, Amendments 5-7 | IdCon-Hard-X, IdCon-Hard-H, IdCon-Cite; SAT (CaDiCaL); independent reference check (`experiment/independent/`); 60 s reruns; sensitivity analyses |

The authors' solvers are not part of the benchmark and are used for no claim; their stage-1 predictions remain in `experiment/results/idcon_hard/`.
After stage 3, three experiments on one dedicated VM (`experiment/results/pvldb/`) were added: D1 (per-host execution-path diagnostic), D2 (single-machine rerun of every method on Hard, HPRD, HPRD-X and Cite; Amendments D2-A..D) and D3 (residency x propagation ablation on the Sun & Luo matcher). The paper's main tables come from D2. Two further experiments on the same VM followed: D4 (new baselines: incremental SAT, Kùzu Cypher and DuckDB SQL on every suite including IdCon-IFC; repeats; 10 s samples; memory rerun; Sun & Luo plain matcher; Amendment D4-A) and D5 (independent check of the IdCon-IFC references).
Deviations are listed in the paper's appendix and in each stage's `orchestrate.log`.

## Task

Input: a pattern graph of roles, a host graph of entities with coordinates, optional anchors,
metric edges and unary role domains, checked roles with `S/U/V` observation tables.
An admissible identity is an injective, anchor- and metric-respecting, edge-preserving map from
roles to entities. Outcome:

| outcome | meaning |
|---|---|
| `SATISFIES` | every admissible identity has state S |
| `VIOLATES` | every admissible identity has state V |
| `UNKNOWN` | some identity has state U, or states disagree |
| `EMPTY` | no admissible identity exists |

A method may also return no answer (budget). Scoring: correct iff the outcome equals the reference;
PAR-2 with a 2 s budget (4 s penalty), averaged per ancestor, then across ancestors. A method that
returns a certified outcome contradicting a reference is unsound and is not ranked by runtime.

## Suites

| suite | ancestors | tasks | source |
|---|---:|---:|---|
| IdCon-Hard | 72 | 504 | synthetic, 2,048-8,192 entities, 48-96 roles, metric edges, empty-space probes |
| IdCon-HPRD | 100 | 200 | HPRD graph + Sun & Luo dense-16 queries 1-100 |
| IdCon-HPRD-X | 96 | 192 | HPRD graph + CEMR artifact queries of 8, 16, 24, 32 vertices, dense and sparse |
| IdCon-Hard-X | 12 | 72 | synthetic, 16,384 entities, 128 roles |
| IdCon-Cite | 96 | 192 | Cora and PubMed citation graphs + random-walk queries of 8, 16, 24 vertices, dense and sparse |
| IdCon-HPRD-H (public test split) | 100 | 200 | HPRD graph + Sun & Luo dense-16 queries 101-200; inputs rebuilt from upstream, references released |
| IdCon-Hard-H (hidden split) | 12 | 72 | synthetic, as Hard-X with another seed; inputs and labels not distributed (65 assessed); its seed is in the stage-3 design record |
| IdCon-IFC | 257 | 1,012 | two buildingSMART IFC sample models (Duplex, Clinic) as space/door/wall graphs + room-pattern queries; models fetched by `tools/fetch_ifc.sh` (pinned commit, SHA-256 checked), derived files rebuilt by `experiment/src/external_ifc.py` |

IdCon-HPRD-H was first held out, but its labels can be recomputed by any exact solver from public inputs, and
they could be reconstructed from released logs; it is therefore a public test split, for reporting results on
queries a method was not developed on. Its references are in `experiment/data/protected/idcon_hprd_h/` and hash
to the commitment published before their release (`experiment/data/processed/idcon_hprd_h/reference_commitment.json`;
checked by `tools/verify.py`). IdCon-Hard-H is the hidden split: only `experiment/data/processed/idcon_hard_h/commitment.json`
is public. It guards against tuning or training on released labels (learned and heuristic methods), not against
regenerating its inputs from the seed in the stage-3 design record and labelling them with an exact solver.
Send predictions (or a method that we can run) to the corresponding author for scoring.

## Main results on one machine (D2; correct within 2 s / PAR-2 ms / net PAR-2 ms)

| method | Hard core (391) | HPRD (200) | HPRD-X (192) | Cite (192) |
|---|---:|---:|---:|---:|
| LAD | 286 / 1,533 / 1,168 | 200 / 647 / 3 | 191 / 677 / 6 | 96 / 2,058 / 369 |
| Glasgow | 216 / 2,098 / 1,934 | 13 / 3,861 / 3,781 | 26 / 3,692 / 3,525 | 63 / 2,948 / 2,906 |
| Glasgow-staged | 252 / 1,722 / 1,624 | 175 / 955 / 757 | 149 / 1,229 / 1,063 | 76 / 2,659 / 2,601 |
| CP-SAT | 139 / 2,808 / 2,762 | 194 / 314 / 245 | 192 / 271 / 200 | 72 / 2,683 / 2,663 |
| Trad-CP | 122 / 3,005 / 3,002 | 194 / 790 / 755 | 188 / 782 / 746 | 97 / 2,062 / 2,057 |
| Enum-Glasgow | 41 / 3,609 / -- | 190 / 1,420 / -- | 115 / 2,374 / -- | 59 / 2,944 / -- |
| Enum-VF2 | 8 / 3,928 / -- | 81 / 2,614 / -- | 64 / 2,899 / -- | 44 / 3,197 / -- |
| ASP-cautious | 25 / 3,838 / -- | 200 / 447 / -- | 192 / 459 / -- | 153 / 1,299 / -- |
| SAT | 115 / 3,125 / 3,092 | 200 / 279 / 197 | 192 / 289 / 207 | 169 / 1,032 / 878 |
| First-match (not exact) | 217 / 2,035 / 1,968 | 115 / 1,916 / 1,717 | 112 / 1,885 / 1,682 | 65 / 2,720 / 2,659 |

Net PAR-2 removes the per-call fixed cost measured on a one-role pattern on the same host (see the paper). One run per task, one process at a time on a 2-vCPU, 3.9 GB VM; 10 s reruns for LAD, Glasgow-staged, CP-SAT and SAT.

## Frozen stage results (2 s end-to-end budget, two repeats; correct runs / PAR-2 ms; columns mix stage machines, see the paper's appendix)

| method | Hard (1,008 runs) | HPRD (400) | HPRD-X (384) | Cite (384) |
|---|---:|---:|---:|---:|
| LAD (LAD2025, two-query) | 725 / **1,635** | 389 / 1,036 | 199 / 2,513 | 192 / 2,086 |
| Glasgow | 562 / 2,113 | 0 / 4,000 | 1 / 3,995 | 92 / 3,256 |
| Glasgow `--staged` (post hoc on Hard/HPRD) | 651 / 1,740 | 304 / 1,361 | 265 / 1,734 | 126 / 2,904 |
| CP-SAT | 321 / 2,998 | 384 / 455 | 360 / 830 | 124 / 2,911 |
| Traditional CP | 214 / 3,347 | 279 / 1,858 | 191 / 2,603 | 190 / 2,188 |
| Enum-Glasgow (stage 2) | 88 / 3,688 | 235 / 2,638 | 65 / 3,568 | 104 / 3,118 |
| Enum-VF2, NetworkX (stage 2) | 14 / 3,951 | 127 / 2,937 | 74 / 3,354 | 77 / 3,300 |
| ASP-cautious, clingo (stage 2) | 15 / 3,968 | 400 / 748 | 365 / 1,230 | 223 / 1,964 |
| SAT, CaDiCaL (stage 3) | 240 / 3,378 | 400 / **374** | 384 / **380** | 265 / **1,598** |
| First-match (not exact; wrong runs) | 626 (315 wrong) | 230 (170 wrong) | 224 (160 wrong) | 114 (80 wrong) |

IdCon-Hard-X (68 assessed tasks, repeat 0; tasks answered correctly within 2 / 10 / 60 s, 60 s reruns for
LAD, Glasgow-staged and SAT): LAD 1 / 30 / 64, Glasgow-staged 15 / 33 / 46, SAT 2 / 2 / 40, CP-SAT 5 / 11 / --;
no method answers 3 tasks within 60 s. IdCon-Hard at 60 s: LAD answers 498 of 504 tasks on repeat 0, all methods
together all but 4.

No exact method returned a certified answer that contradicts a reference on any suite; every positive witness
returned by any method replays against the original constraints
(`experiment/results/revision_r2/witness_replay_r2.json`). Every wrong first-match run has an `UNKNOWN` reference.
The independent check (`experiment/results/revision_r2/idcheck.w*.jsonl`) agrees with every reference it decides.
Exact figures for every table are in `paper/tables/` and `paper/results_macros*.tex`, regenerated by `tools/verify.py`.

## Release 1.5 (PVLDB submission)

- **IdCon-IFC suite.** 1,012 tasks from two public IFC building models; `tools/fetch_ifc.sh` fetches the models at a
  pinned commit and checks their SHA-256, `experiment/src/external_ifc.py` builds hosts, patterns and observation
  tables, `experiment/src/ifc_references.py` computes the references (`experiment/data/protected/idcon_ifc/`).
- **Experiment D4** (`experiment/diagnostic/d4.py`, `d4_offline.py`; design record `design_d4.json`, Amendment D4-A,
  records `d4_*.jsonl` in `experiment/results/pvldb/`): incremental SAT (`src/sat_incremental.py`, CaDiCaL 1.9.5 via
  PySAT), Kùzu 0.11.3 Cypher (`src/kuzu_baseline.py`) and DuckDB 1.5.6 SQL joins (`src/duckdb_baseline.py`), each run
  through `src/graphdb_baselines.py` with the database loaded outside the timer; three repeats; 10 s samples;
  homomorphism relaxation; memory rerun; Sun & Luo plain matcher.
- **Experiment D5** (`design_d5.json`, `d5_idcheck.jsonl`): the independent CNF check agrees with all 1,012 IdCon-IFC
  references.
- **Figures.** `experiment/src/pvldb_figures.py` draws `paper/pvldb/figures/` from `figure_data.json`;
  `python experiment/src/pvldb_analyses.py paper/pvldb` regenerates all PVLDB tables, macros and figure data.

## Release 1.3

- **ASP-cautious fix.** With an anchor outside its role's unary domain (an empty role domain) the
  adapter used for the frozen runs returned a certified `UNKNOWN` instead of `EMPTY`. Fixed in
  `experiment/src/revision_baselines.py`. No frozen ASP-cautious record carries the defect's trace
  (a certified `UNKNOWN` without a witness), so no reported number changes
  (`experiment/results/pvldb/analyses_pvldb.json`, `asp_audit`).
- **Regression inputs.** `python experiment/tests/test_minimal_cases.py` runs eight hand-checkable inputs against
  every adapter whose dependency is installed (logs: `experiment/results/pvldb/tests_*.txt`).
- **Scoring interface.** Records now carry `answered`, `outcome` and `certified` separately; an
  uncertified label from an approximate or learned method is an answer (charged as PAR-10w when wrong),
  not `NO_ANSWER`. On the frozen records both rules give identical tables (checked by `tools/verify.py`).
- **Timing.** The timed call starts after the task JSON has been read and parsed (as in every frozen
  record); parsing is reported separately by the diagnostic below.
- **Rebuilding inputs from a clean checkout.** `python tools/rebuild_inputs.py idcon_hprd|idcon_hprd_x|idcon_cite
  [--install]` regenerates a suite into a fresh directory and compares it with the released hashes;
  the generators no longer stop on the released manifests.
- **Execution-path diagnostic D1** (`experiment/diagnostic/`, design record and amendment in
  `experiment/results/pvldb/`): LAD, SAT and a resident in-memory matcher (`resident_match.cpp`) on all
  192 IdCon-Cite tasks; `python exec_path.py probe|run|probe_raw`; witnesses replayed by
  `replay_exec_path.py`.
- **Search-required core.** `experiment/results/pvldb/search_required_core.json` lists, per suite, the
  tasks whose label the observation tables decide up to existence.
- **Single-machine rerun D2** (`experiment/diagnostic/single_machine.py`, `run_d2.sh`, `retry_failures.py`;
  records, design record and Amendments D2-A..D in `experiment/results/pvldb/`): every method on IdCon-Hard,
  -HPRD, -HPRD-X and -Cite on one VM, 2 s and 10 s, per-query phase and solver-process times, per-call probes.
- **Ablation D3** (`experiment/diagnostic/ablation.py`; matcher in `experiment/third_party/subgraphmatching/`, the
  Sun & Luo framework, MIT, with `IdConDriver.cpp` and `IDCON_CHANGES.diff`; build with `build.sh`): host residency x
  GQL propagation with a fixed search strategy on IdCon-Cite, -HPRD and -HPRD-X.
- **Paper.** `paper/pvldb/` (PVLDB Vol. 20 template); `python experiment/src/pvldb_analyses.py paper/pvldb`
  regenerates its additional tables and macros; `tools/verify.py` checks them.

## Layout

```
experiment/src/                    generator, importers, method adapters, reference builder, scoring, analyses (module map: src/README.md)
experiment/data/processed/         manifests, input hashes (Hard inputs in inputs.tar.gz; HPRD inputs built locally)
experiment/data/protected/         construction maps and reference labels (read only for scoring)
experiment/data/raw/               not tracked: fetched by tools/fetch_*.sh (licences below)
experiment/results/idcon_*/        frozen predictions (stage 1 files; .r1. = stage 2, .r2. = stage 3; .b10./.b60. = 10/60 s reruns)
experiment/results/revision_r1/    stage-2 design record, Amendment 4, pilot validation, counts, overhead, analyses, logs
experiment/results/revision_r2/    stage-3 design record, Amendments 5-7, independent-check results, analyses, logs
experiment/independent/            independent reference check (CNF encoding + CaDiCaL + drat-trim); imports nothing from src/
experiment/third_party/            patched LAD2025 sources (lad2025_src/) and binary; provenance
paper/                             LaTeX source, tables and macros (generated), figures, build scripts
tools/check_release.py             offline integrity and public test label checks
tools/verify.py                    read-only comparison of generated result tables and macros
```

## Quick start

```bash
python3.10 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-replay.txt
python -B tools/smoke_method.py whole_cp traditional_cp
python -B tools/verify.py
```

The two adapters should pass eight cases each. The table check ends with `VERIFIED`.
When inputs are absent, the analysis uses archived summaries for input-dependent quantities.
For the seven public suites, follow [input setup](REPRODUCE.md#rebuild-the-inputs) before running
`python -B tools/verify.py --inputs --replay`. The guide includes Windows instructions.

### Separate timing runs

Use a disposable Linux checkout with the required inputs installed. Record the design before
collecting new results. Use a fresh output tag for each run so the frozen predictions stay intact.

```bash
python -m pip install -r requirements.txt
make -C experiment/third_party/lad2025_src                      # patched LAD2025
# Glasgow Subgraph Solver: build upstream commit 01ef6ca and place the binary at
# experiment/third_party/build/glasgow_subgraph_solver
# SAT baseline and independent check: CaDiCaL 2.1.3 and drat-trim at
# experiment/third_party/build/{cadical,drat-trim}
# A separate timed run with a fresh prediction file
cd experiment/src && IDCON_STUDY=idcon_hard IDCON_PRED_TAG=myrun python hard_benchmark.py infer --methods lad_state
```

## Adding a method

Implement `diagnose_tables(identity, tables, base, timeout) -> dict(label, reason, certificate, mappings)`
and register it in `experiment/src/hard_benchmark.py:dispatch`. Return `certificate=True` only for answers your
method has established; return every positive witness in `mappings` so it can be replayed. Report correct,
wrong and unanswered runs, PAR-2, correct runs by reference label, and the number of certified answers that
contradict a reference. Learned or approximate methods leave `certificate=False` and should beat the
learned no-search prior reported in the paper.

## Licences

Project code: MIT (`LICENSE`). Our generated data, references and predictions: CC BY 4.0 (`DATA_LICENSE.md`).
LAD2025 sources: CeCILL-B (`CECILL-B-LICENSE.txt`). HPRD is free for academic, non-commercial use only and is
not redistributed; the CEMR query files carry no licence and are not redistributed; the Planetoid citation graphs
are fetched, not redistributed. See `DATA_LICENSE.md`.

## Citation

See `CITATION.cff`.

Contact: Ru Wang (ru.wang13@bit.edu.cn), School of Mechanical Engineering, Beijing Institute of Technology.
