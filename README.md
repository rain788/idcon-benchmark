# IdCon

**Identity-Consensus Diagnosis over Ambiguous Pattern Matches**

Yulin Liu, Zhiyu Liu and Ru Wang · Experiment, Analysis & Benchmark

[Read the paper](paper/pvldb/IdCon_PVLDB.pdf) · [Extended report](paper/pvldb/IdCon_PVLDB_extended.pdf) · [Reproduce the results](REPRODUCE.md) · [Data terms](DATA_LICENSE.md)

If a record loses its identifier, several graph matches can still fit the description. Can we decide whether the intended object satisfies a rule? In the Clinic example, an office shares the conference room’s alarm zone and a corridor does not. Both match the record. Finding one neighbour gives a plausible answer. Finding both certifies **Unknown**.

![Two neighbouring spaces fit the same partial record. Their alarm zones disagree, so the intended neighbour's verdict is unknown.](paper/pvldb/figures/fig1_task.svg)

IdCon measures time to a first positive response, a decoded mapping where available, and a certified verdict under the same deadline. The seven evaluation suites cover synthetic stress tests, labelled graphs and building models.

| Evidence across admissible matches | Verdict |
|---|---|
| At least one match, all satisfy | **Satisfies** |
| At least one match, all violate | **Violates** |
| A match has an undetermined state or two matches disagree | **Unknown** |
| No admissible match exists | **Empty** |

The reference protocol first finds a match, then searches for a different state if the first state is decisive. A timeout without a verdict counts as unanswered.

## Check two results offline

From the root of a clean checkout, run this standard-library check with Python 3.10.

```bash
python -B tools/check_release.py
```

The script verifies 268 indexed files and the public HPRD-H label commitment, then reads two sets of trial logs and compares the counts with the [paper analysis](paper/pvldb/analysis_summary_controls.json). It requires no solver, network access or third-party input downloads.

- **[HPRD](paper/pvldb/tables/glasgowcontrol.tex)** · Under eager preprocessing, the two Glasgow modes decode the same first map on all 190 tasks where both reach that point. Within this subset, streaming certifies 162 additional verdicts under the two-second deadline. The gap narrows when preprocessing is staged.
- **[IFC-L](paper/pvldb/tables/dbcontrol.tex)** · On a single worker, dropping redundant inequalities reduces completions in Kùzu and increases them in DuckDB. The seeded formulation completes all 348 tasks in each engine. It combines an anchor-first order with explicit connected prefixes. The [four-worker sweep](paper/pvldb/tables/db6.tex) uses a different execution setting.

Next, [try the eight small examples](REPRODUCE.md#small-examples), [rebuild the inputs](REPRODUCE.md#full-replay) or [trace a table to its trial logs](REPRODUCE.md#3-trace-a-result-to-its-evidence). Timed runs require a separate Linux environment.

## Explore the benchmark

| Question | Workloads | Starting point |
|---|---|---|
| What changes with broad domains, metric constraints or anchors? | Hard and Hard-X | [Generator](experiment/src/hard_benchmark.py) |
| When does one admissible mapping conceal disagreement? | HPRD, HPRD-X and Cite | [First-match results](paper/pvldb/tables/firstmatch6.tex) |
| Which missing facts can change a verdict? | IFC | [Door and neighbour choices](experiment/diagnostic/control_bindings.py) |
| How expensive is it to certify a predictable answer? | IFC-L | [Route controls](paper/pvldb/tables/routecontrol.tex) |

See the [suite inventory](paper/pvldb/tables/suites6.tex) for task counts, reference coverage and unresolved negatives. The ancestor is the sampling unit. Repeated trials and scenarios within an ancestor are dependent. Building checks are constructed on two public sample models. The alarm-zone example concerns Clinic. The synthetic stress tests do not establish deployment performance.

HPRD-H is a public test split with references checked against a prior commitment. Hard-H is held out. Only its [commitment](experiment/data/processed/idcon_hard_h/commitment.json) is provided.

## Reuse

Start with the [small regression cases](experiment/tests/test_minimal_cases.py), [scoring code](experiment/src/score_idcon.py) and [independent checker](experiment/independent/idcheck.py). See [CITATION.cff](CITATION.cff) for attribution. IdCon code uses the [MIT licence](LICENSE). Original benchmark data use CC BY 4.0. [Third-party terms and download instructions](DATA_LICENSE.md) apply separately.
