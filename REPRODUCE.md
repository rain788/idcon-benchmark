# Reproducing the public IdCon results

Run commands from the repository root. Record the checkout with `git rev-parse HEAD`.
This guide covers the [paper](paper/pvldb/IdCon_PVLDB.pdf) and [extended report](paper/pvldb/IdCon_PVLDB_extended.pdf)
in this checkout. Both use the public data snapshot in [44d9218](https://github.com/rain788/idcon-benchmark/tree/44d921855221092fbe54b1ae4ae9011685818d98).
The [D6 design](experiment/results/pvldb/design_d6.json) describes a subsequent experiment.

| Goal | Requirements | Expected result |
|---|---|---|
| [Check the archive](#check-the-archive) | Python 3.10 standard library | 161 frozen files and 200 public test labels match |
| [Run small examples](#run-small-examples) | Python replay environment | Two adapters pass eight cases each |
| [Compare the tables](#compare-the-tables) | Same environment, no input downloads required | 36 generated table files and 5 macro files match |
| [Rebuild the inputs](#rebuild-the-inputs) | Upstream data, Git, Bash, curl and sha256sum | 3,946 verified files across seven suites |
| [Replay witnesses](#replay-witnesses) | Installed task inputs | 20,342 mappings checked across five suites, zero failures |

## Check the archive

```bash
python -B tools/check_release.py
```

The script checks the [frozen index](experiment/results/records_sha256.json) and its entries by SHA-256.
It reconstructs the ordered HPRD-H labels and checks the [published commitment](experiment/data/processed/idcon_hprd_h/reference_commitment.json).
The last line should say `Offline check passed.` A missing or modified file stops the check.

## Run small examples

Use 64-bit CPython 3.10. On Linux or macOS, create a clean environment with the following commands.

```bash
python3.10 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-replay.txt
```

On Windows, use PowerShell and the Python launcher.

```powershell
py -3.10 -m venv .venv
.\.venv\Scripts\Activate.ps1
$env:PYTHONUTF8 = "1"
python -m pip install -r requirements-replay.txt
```

Then run the same command on either platform.

```bash
python -B tools/smoke_method.py whole_cp traditional_cp
```

The [eight cases](experiment/tests/test_minimal_cases.py) exercise all four verdicts.
For example, an anchor outside its domain gives Empty. Two admissible placements with opposite
states give Unknown. Check the expected verdict on each row and the final `PASSED`.
With no adapter names the runner lists skipped adapters. Requesting an unavailable adapter
explicitly causes an error. Enum-VF2 needs POSIX alarms.

## Compare the tables

```bash
python -B tools/verify.py
```

This check runs in temporary directories. It compares the outputs of
[analysis_tables.py](experiment/src/analysis_tables.py) and [pvldb_analyses.py](experiment/src/pvldb_analyses.py)
with the committed LaTeX files. Only CRLF and LF line endings are treated as equivalent in generated LaTeX.
The registration tables are outside this comparison. The final line should say `VERIFIED`.

Without installed inputs, the generators use archived summaries for quantities that depend on
the task files, such as candidate-domain sizes. The verifier inspects saved witness reports
and the D2 and D3 replay results. Use the next two steps to verify task files and rerun
the stage-3 witness checks.

| Evidence | Source | Output |
|---|---|---|
| Benchmark stages 1–3 | [Stage records](experiment/results/) | [Shared tables](paper/tables/) |
| D1 execution paths | [Diagnostic data](experiment/results/pvldb/) | [Execution paths](paper/pvldb/tables/execpath.tex) |
| D2 single-machine measurements | [Reanalysis](experiment/src/pvldb_reanalysis.py) | [Main table](paper/pvldb/tables/single.tex) and [query counts](paper/pvldb/tables/queries.tex) |
| D3 propagation and residency | [Ablation records](experiment/results/pvldb/ablation_runs.jsonl) | [Ablation table](paper/pvldb/tables/ablation.tex) |
| D4 methods and D5 independent IFC checks | [IFC check log](experiment/results/pvldb/d5_idcheck.jsonl) | [IFC results](paper/pvldb/tables/ifc.tex) and [method comparison](paper/pvldb/tables/ifcmethods.tex) |

## Rebuild the inputs

Both synthetic archives are bundled. For a self-contained test, run
`python -B tools/rebuild_inputs.py idcon_hard`. The command should report 648 matching files.
It discards the scratch copy when finished.

Read the [data terms](DATA_LICENSE.md) before downloading external sources. HPRD is limited to
academic, non-commercial use. The CEMR query source has no licence file. Fetch only sources
you have permission to use. A partial setup can still check individual suites.

| Suite | Required source | Verified files |
|---|---|---:|
| `idcon_hard` | Bundled synthetic archive | 648 |
| `idcon_hard_x` | Bundled synthetic archive | 96 |
| `idcon_hprd` | HPRD host and Sun–Luo queries 1–100 | 300 |
| `idcon_hprd_x` | HPRD host and CEMR queries | 288 |
| `idcon_hprd_h` | HPRD host and Sun–Luo queries 101–200 | 300 |
| `idcon_cite` | Cora and PubMed via Planetoid | 288 |
| `idcon_ifc` | Duplex and Clinic models from buildingSMART | 2,026 |

For a full setup, use Bash for the fetch scripts. On Windows, Git Bash can run these commands.

```bash
bash tools/fetch_sunluo_hprd.sh
bash tools/fetch_cemr_queries.sh
bash tools/fetch_planetoid.sh
bash tools/fetch_ifc.sh
```

The scripts retrieve pinned versions under `experiment/data/raw/`. For existing caches,
set `HPRD_DIR` to the directory containing `HPRD.graph` and `query_graph/`,
`CEMR_DIR` to the parent of its `query_graph/`, and `PLANETOID_DIR` to the directory
containing the `ind.*` files. Keep both IFC models under `experiment/data/raw/ifc/`.

Return to the activated Python environment and run the following command.

```bash
python -B tools/rebuild_inputs.py all --install
```

The installer checks upstream hashes before import, including before reading Planetoid pickles.
It builds each suite in scratch space and verifies the generated files before installing missing
inputs. An existing file with a different hash stops installation. Replace `all` with a suite
name to build a single suite. Use `--check` in place of `--install` to check installed files.
Hard-H is excluded. Its [commitment](experiment/data/processed/idcon_hard_h/commitment.json) is public.

## Replay witnesses

```bash
python -B tools/verify.py --inputs --replay
```

`--inputs` requires all seven suites. `--replay` checks recorded mappings against the original
constraints in Hard, HPRD, HPRD-X, Hard-X and Cite. The expected counts are 8,063, 5,364,
3,446, 428 and 3,041 respectively. The script compares the fresh report with the
[archived report](experiment/results/revision_r2/witness_replay_r2.json) in temporary storage.
The last line should say `VERIFIED`. Timing runs and CNF/DRAT proof generation are separate experiments.

For optional stage-2 and stage-3 statistical analyses, use `--analyses` or `--analyses-r2`
with the full [dependencies](requirements.txt) and the original source directory layout.
These options recompute and compare the summaries in scratch space. When interpreting the results,
count each ancestor once. Related scenarios and repeated executions share that ancestor.

## Troubleshooting

- **Hash mismatch.** Check the revision and line endings in a clean checkout. Preserve the original index and records.
- **Missing input.** Run `python -B tools/rebuild_inputs.py SUITE --check` with the suite name from the table, then check its source directory.
- **Different generated table.** Verify the environment and input hashes first. Regenerate through the analysis scripts and keep the differing output for diagnosis.
- **Before sharing a fork.** Run `python -B tools/check_public_tree.py` in a Git checkout to flag tracked raw inputs or hidden split paths. Review the staged diff separately.
