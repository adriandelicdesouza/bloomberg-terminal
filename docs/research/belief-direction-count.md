# Belief direction count and hull-volume stability (issue #66)

Carried from options-pricing-model #41. Reproduce with
`scripts/research/belief_direction_study.py`; raw results in
`docs/research/belief-direction-count.json`. Runtime of the full study is about 9 minutes on the
shared venv.

## Setup

- Model: offline synthetic company (driver ranges from `tests/nd_fixtures.py`), valued through
  `company_model` with the default `EngineValuator` (erp_engine, trace=False). No network.
- Outputs: `implied_price`, `tv_share`, `exit_multiple` (3-D hull).
- Variants: `base` (10 inputs; the belief density uses box corners) and `wacc_build` (14 inputs;
  the belief density switches to the support hull, so the direction count matters there).
- Direction counts 50 to 1000. Seeds 0 to 4 for counts up to 300, seeds 0 and 1 above that (runtime
  cap). `wacc_build` uses counts 50, 100, 200 with 2 seeds.
- Volume is reported raw (output units, which mix $/share, a percentage and a multiple) and
  normalised (outputs divided by a fixed per-variant scale, so it is dimensionless).

## Findings (verified by the study)

1. **The direction count does not affect the belief density when there are 12 or fewer inputs.**
   `belief_density` uses box corners for n <= 12, so the `directions` argument is inert there.
   It matters only for models with more inputs (for example `wacc_build`, 14 inputs).
2. **`implied_price` bounds are stable.** They are identical in every run
   (-2.40 to 71.26) regardless of direction count or seed.
3. **`tv_share` bounds are not stable.** The upper end is 28.8 at 300 directions for both seeds, but
   70.4 at 500 (seed 1), 266.2 at 1000 (seed 0). The upper tail is the region where WACC approaches
   terminal growth. `tv_share` is not capped by the engine there, so the search only reaches it
   with enough directions.
4. **Hull volume is unstable at every count, and rises with the count.** The normalised volume
   (base variant) is 0.026 to 0.029 for counts 50 to 300 (except one seed at 200 and one at 100
   and 50 that vary by about 10%), then 0.030 to 0.044 at 500 and 0.046 to 0.122 at 1000.
   The `wacc_build` variant is worse: 0.010 to 0.023 at 50 and 0.089 to 0.114 at 100 to 200, with
   seed-to-seed spread of about 2.4x at 50.
5. **Vertex count grows with directions** (base: 11.6 mean at 50, 16.4 at 300, 20.5 at 1000), so
   the hull is an inner approximation that has not converged even at 1000 directions. The
   1000-direction reference is therefore not a true value, and "bias vs reference" in the JSON
   measures distance from that reference, not from the truth.
6. **Cost** grows roughly linearly with the count: base 6 to 26 s per run, `wacc_build` 5 to 15 s
   per run at counts up to 200.

## Recommendation

- **Do not report hull volume as a number.** Its value depends on the direction count, on the seed,
  and on rare tail vertices, and it mixes units. This confirms the OPM decision (#41).
  The current code already keeps volume out of the UI. Keep it out of the payload too, and if
  `hull_report` keeps the field, label it as not comparable across runs.
- **Report the per-output bounds**, which are stable for `implied_price`. Treat `tv_share` and
  `exit_multiple` bounds as lower bounds on what the model can produce.
- **Keep the existing direction defaults** (`hull_directions=200` in `company_analysis`,
  `directions=300` in `belief_density`) for now. Do not move to the legacy 100: it has the largest
  seed spread among the counts that are not inert. If a volume is ever shown, fix the count at 300 and
  the seeds at 0 to 4, and show the spread.
- **Open item, out of scope here:** the unbounded `tv_share` near WACC = terminal growth. A guard
  (a floor on WACC minus growth, or a cap on the TV share) belongs in the belief model work (#51) or a
  new issue. It is the cause of the volume tail. Changing it changes engine output, so it needs its own
  decision.

## Limitations

- Synthetic stub company, not a real filing set. Real driver ranges can move the tails.
- Two seeds above 300 directions and two seeds for `wacc_build`: the spread estimates are rough.
- Timings were measured on a shared 4-core machine; treat them as relative.
