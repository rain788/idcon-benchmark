# Reproducing IdCon

Start in the repository root. Use one checkout for the published results and separate scratch space for new timings. Record the commit with `git rev-parse HEAD`. The [paper](paper/pvldb/IdCon_PVLDB.pdf) and [extended report](paper/pvldb/IdCon_PVLDB_extended.pdf) use the same frozen trials.

| Goal | What you need | Entry point |
|---|---|---|
| Check archive integrity and two reported contrasts | Python 3.10, standard library only | [Offline check](#offline-check) |
| Exercise the four verdicts on hand-checkable cases | Python replay environment | [Small examples](#small-examples) |
| Check task inputs, replay mappings and regenerate tables | Replay environment, third-party inputs, Git, Bash and curl | [Full replay](#full-replay) |
| Rebuild plots and the two papers | Verified summaries, Matplotlib and a TeX installation | [Figures and PDFs](#figures-and-pdfs) |
| Inspect separate solver or proof runs | Linux and the relevant engines | [New measurements](#new-measurements) |

## Offline check

```bash
python -B tools/check_release.py
```

This reads the three SHA-256 indexes pinned in [release_index.json](tools/release_index.json). It checks 268 distinct files, reconstitutes the canonical labels for all 200 HPRD-H tasks and compares them with the published commitment. It then computes the following counts directly from single-worker trial logs and compares them with the analysis summary.

| Evidence | Expected result |
|---|---|
| HPRD, eager preprocessing, tasks with a decoded first map in both modes | 190 shared, 190 equal first maps, 162 streaming-only diagnoses, 0 repeat-only diagnoses |
| IFC-L on Kùzu, completed diagnoses out of 348 | Full 281, Pruned 190, Seeded 348 |
| IFC-L on DuckDB, completed diagnoses out of 348 | Full 240, Pruned 285, Seeded 348 |

The final line starts with `Offline check passed`. The HPRD comparison conditions on a shared first map. It excludes tasks that either mode failed to decode. The IFC-L comparison uses one worker across the entire suite. The four-worker sweep and the three-pass panel use different sampling or execution conditions.

## Small examples

Use 64-bit CPython 3.10. The Python environment below also supports input reconstruction and figure generation. It does not require a database server.

```bash
python3.10 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-replay.txt
python -B tools/smoke_method.py whole_cp traditional_cp
```

On Windows use `py -3.10 -m venv .venv` if the launcher is installed. In PowerShell activate with `.\.venv\Scripts\Activate.ps1` and set `$env:PYTHONUTF8 = "1"`. Use Git Bash or Linux for the download scripts. Keep Python assertions enabled.

The [eight cases](experiment/tests/test_minimal_cases.py) include an anchor outside its domain (Empty), two placements with opposite states (Unknown), and unanimous placements (Satisfies or Violates). Check the per-case outputs and `PASSED`. With no adapter names, the script lists skipped implementations. Explicitly requesting an unavailable adapter fails. Enum-VF2 uses a POSIX alarm and the timed ASP adapter requires process forking.

## Full replay

Read the [data terms](DATA_LICENSE.md) before fetching inputs. HPRD is restricted to academic non-commercial use. The CEMR query files carry no licence in the source repository. Use only inputs you have permission to use. If access is limited, the offline check, small examples and individual authorized suites remain available.

### 1. Obtain the inputs

The following commands retrieve pinned sources under `experiment/data/raw/`. The IFC script checks model hashes immediately. The graph importers check source files against the recorded hashes before generation, including before opening Planetoid pickles.

```bash
bash tools/fetch_sunluo_hprd.sh
bash tools/fetch_cemr_queries.sh
bash tools/fetch_planetoid.sh
bash tools/fetch_ifc.sh
```

| Suite argument | Tasks | Input source |
|---|---:|---|
| `idcon_hard` | 504 | Bundled synthetic archive, including sanity controls |
| `idcon_hard_x` | 72 | Bundled synthetic archive, 68 assessed references |
| `idcon_hprd` | 200 | HPRD graph and Sun–Luo queries 1–100 |
| `idcon_hprd_h` | 200 | Same host, queries 101–200, public references |
| `idcon_hprd_x` | 192 | HPRD graph and CEMR queries |
| `idcon_cite` | 192 | Cora and PubMed via Planetoid |
| `idcon_ifc` | 1,012 | Duplex and Clinic, local requirements |
| `idcon_ifc_l` | 348 | Same models, route requirements |

For existing source caches, set `HPRD_DIR` to the directory containing `HPRD.graph` and `query_graph/`, `CEMR_DIR` to the parent of its `query_graph/`, and `PLANETOID_DIR` to the directory of `ind.*` files. Place the two IFC files under `experiment/data/raw/ifc/`. Hard-H is excluded from all rebuild commands. Only its [commitment](experiment/data/processed/idcon_hard_h/commitment.json) is distributed.

### 2. Rebuild the eight suites

```bash
python -B tools/check_release.py
python -B tools/rebuild_inputs.py all --install
python -B tools/verify.py
```

The installer uses scratch directories to unpack synthetic inputs and derive the other six suites. It checks hashes before installing missing files. Existing files must match. Re-running is safe. The verifier checks 4,644 distinct input files across eight suites, including shared hosts counted once per suite. It generates tables, macros and summaries under temporary directories and compares them with the publication files. Expect the final line `VERIFIED`.

For a quick synthetic check, run `python -B tools/rebuild_inputs.py idcon_hard` with no download. With no options the scratch copy is discarded. Use `--install` to keep the verified inputs in the checkout or `--check` to validate an existing installation. `--out PATH` retains a new scratch directory for inspection. Keep scratch outputs outside the repository.

### 3. Trace a result to its evidence

All experiment paths below are relative to [experiment/results/pvldb](experiment/results/pvldb/). The [analysis entry point](experiment/src/pvldb_analyses.py) dispatches to the generators. The verifier invokes them in scratch space.

| Paper result | Records | Regeneration and output |
|---|---|---|
| Suite inventory, reference coverage | Manifests, reference records, D5 and D6 checks | [Workstation analysis](experiment/src/pvldb_r3.py) · [suites](paper/pvldb/tables/suites6.tex) · [exclusions](paper/pvldb/tables/negatives6.tex) |
| Four-worker sweep, budget sensitivity and database comparison | `d6_runs.*.w*.jsonl`, `d6_pairs_*.json` | [Main table](paper/pvldb/tables/main6.tex) · [budgets](paper/pvldb/tables/budget6.tex) · [databases](paper/pvldb/tables/db6.tex) |
| First response vs diagnosis, Clinic information loss, repeated panels | [Paired records](experiment/results/pvldb/paired/) and the D6 sweep | [Paired analysis](experiment/src/pvldb_paired.py) · [endpoints](paper/pvldb/tables/endpoints.tex) · [rewrites](paper/pvldb/tables/rewrites.tex) |
| Matched single-worker controls | [Control records](experiment/results/pvldb/controls/) | [Control analysis](experiment/src/pvldb_controls.py) · [Glasgow](paper/pvldb/tables/glasgowcontrol.tex) · [routes](paper/pvldb/tables/routecontrol.tex) · [databases](paper/pvldb/tables/dbcontrol.tex) |

The workstation check covers 68,075 trials after applying the analysis code's restart rule. It replays 46,776 returned mappings against task inputs. Paired panels replay 2,745 mappings. The control analysis checks 5,900 trials and 6,012 mappings. The verifier also inspects the archived replay summaries for earlier stages and D2, and the recorded D3 replay flags. It does not rerun timed solvers or regenerate DRAT proofs.

The [D6 design](experiment/results/pvldb/design_d6.json) and [orchestration log](experiment/results/pvldb/d6_orchestrate.log) describe the workstation phases and changes. The [paired design](experiment/results/pvldb/paired/design.json) and [control design](experiment/results/pvldb/controls/design.json) were recorded locally. Their inclusion here supplies the protocol and hashes without establishing a prior public timestamp. Each directory retains its amendments. Treat each ancestor as one sampling unit. Scenarios and repeats from the same ancestor are dependent.

## Figures and PDFs

```bash
python -B paper/make_figures.py --pvldb
cd paper/pvldb
latexmk -pdf -interaction=nonstopmode -halt-on-error IdCon_PVLDB.tex
latexmk -pdf -interaction=nonstopmode -halt-on-error IdCon_PVLDB_extended.tex
```

These commands write to the checkout. Use a disposable copy to preserve the original PDFs. Figures 2–5 and A1 use the control and workstation summaries. [Figure 1](paper/pvldb/figures/fig1_task.pdf) is supplied as vector artwork. The TeX sources use the bundled class and style, shared macros in `paper/`, and Libertine fonts from TeX Live. Font substitution can change pagination. The [paper workflow](.github/workflows/paper.yml) builds both English editions.

## New measurements

For method development, begin with the [adapter map](experiment/src/README.md), [dispatch and scoring interface](experiment/src/hard_benchmark.py) and small cases above. Report the verdict, certification flag and all positive mappings. Keep a timeout separate from a certified Unknown. Keep trial times and call counts when available. Use a new registered output location, generate predictions without access to labels and compare with independently computed references afterwards.

For timing experiments use an isolated Linux environment. [requirements.txt](requirements.txt) adds engine bindings. The workstation used an i7-14700KF with 16 GB available to WSL2. See [environment details](experiment/results/pvldb/d6_machine.txt), [phase definitions](experiment/diagnostic/d6.py) and [the database setup](experiment/diagnostic/neo4j_store.py). Native binaries, Java, a disposable Neo4j server and extensions may require separate setup. Historical orchestration scripts contain machine-specific paths and cleanup commands. Inspect them before use. The Neo4j import replaces the target store. Never point it at an existing database.

The [independent checker](experiment/independent/idcheck.py) uses CaDiCaL and drat-trim. With the IFC-L inputs installed and the two executables available, set `IDCON_CADICAL` and `IDCON_DRAT_TRIM` to their absolute paths. For a separate proof run use a new output file and compare only after it closes.

```bash
out=$(mktemp -d)
python -B experiment/independent/idcheck.py run experiment/results/pvldb/d6_ifcl_idcheck_sample.json "$out/check.jsonl"
python -B experiment/independent/idcheck.py compare "$out/check.jsonl" experiment/data/protected/idcon_ifc_l/references.w0.jsonl
```

A proof timeout can leave a state unresolved. The archived [independent results](experiment/results/pvldb/d6_ifcl_idcheck.jsonl) can also be passed directly to `compare`. Execution times depend on hardware, worker count, solver versions and memory limits.

## Troubleshooting

- **Hash mismatch on a freshly cloned repository** — Check line endings and the checkout revision. Preserve exact bytes in frozen files. Never change an expected hash to silence an error.
- **Missing source or task** — Use the table above to fetch and rebuild the named suite. Check any environment overrides. The full verifier requires every public input.
- **Different table or macro** — Use the pinned replay dependencies, a clean checkout and the matching input indexes. Keep the differing output for investigation. Do not hand-edit a paper table.

## Before sharing a checkout

Run `python -B tools/check_public_tree.py` in a Git checkout after staging files. This checks tracked paths for private Hard-H data, raw third-party files, derived input directories and local wheels. Review the staged changes as well. A local working directory with rebuilt data must never be zipped for redistribution. Use an archive of the reviewed Git commit.
