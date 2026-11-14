# Independent poll512 confirmation

The unchanged release helpers completed all 18 native trials and all 36 Docker write/query phases. The actual image/runtime/source/AP bindings match the passed full final-gates report. No release helper was edited, no completed sample was removed, and neither timing suite was retried.

Docker uses fresh seeds 20151/20152/20153; native uses independent fresh seeds 21151/21152/21153. These results are local comparisons, with no conversion to an official E score and no promise of 5500+.

## Docker T/B/M medians

| Distribution | Phase | Baseline T s | Poll512 T s | T change | Baseline B bytes | Poll512 B bytes | Baseline M bytes | Poll512 M bytes |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| default | write | 0.693342556 | 0.677814053 | -2.240% | 4788224 | 4788224 | 5836800 | 5865472 |
| default | query | 0.486366166 | 0.429228962 | -11.748% | 4792320 | 4792320 | 6709248 | 6713344 |
| normal | write | 0.757487900 | 0.738371996 | -2.524% | 6066176 | 6066176 | 7061504 | 7143424 |
| normal | query | 0.528892727 | 0.459300064 | -13.158% | 6070272 | 6070272 | 8667136 | 8695808 |
| uniform64 | write | 0.736242171 | 0.709780127 | -3.594% | 6066176 | 6066176 | 7155712 | 7118848 |
| uniform64 | query | 0.519027543 | 0.458738943 | -11.616% | 6070272 | 6070272 | 7970816 | 8019968 |

## All paired Docker changes and per-seed proxies

| Distribution | Seed | Paired write change | Paired query change | Write component | Query component | Local E proxy |
|---|---:|---:|---:|---:|---:|---:|
| default | 20151 | +0.567% | -12.111% | 0.503184808 | 0.519268616 | 0.513907347 |
| default | 20152 | -4.896% | -9.623% | 0.505648754 | 0.518627757 | 0.514301423 |
| default | 20153 | +2.484% | -8.939% | 0.496503868 | 0.510345805 | 0.505731826 |
| normal | 20151 | -0.320% | -8.900% | 0.502464732 | 0.513797207 | 0.510019715 |
| normal | 20152 | -5.270% | -18.630% | 0.506518596 | 0.521635813 | 0.516596740 |
| normal | 20153 | -2.524% | -10.000% | 0.503326131 | 0.521550484 | 0.515475700 |
| uniform64 | 20151 | +0.692% | -8.799% | 0.501413689 | 0.519960159 | 0.513778002 |
| uniform64 | 20152 | -3.594% | -14.390% | 0.505109342 | 0.516678091 | 0.512821841 |
| uniform64 | 20153 | -5.244% | -11.616% | 0.506978895 | 0.518916297 | 0.514937163 |

All nine paired Docker queries are faster. All nine local per-seed proxies exceed 0.5. The proxy uses baseline metric medians and remains on the local 0–1 scale. All 18 candidate/baseline B comparisons are equal: True.

## Native regression observations

The native polling gate is disabled. This suite verifies actual-binary answers, restart durability and native timing behavior; it does not measure enabled polling. The observed native regressions remain visible and must not be presented as a universal no-regression result.

| Distribution | Metric | Baseline s | Candidate s | Median change | Candidate faster pairs |
|---|---|---:|---:|---:|---:|
| default | write_seconds | 0.565981195 | 0.532981901 | -5.830% | 2/3 |
| default | query_seconds | 0.099232276 | 0.098916947 | -0.318% | 2/3 |
| normal | write_seconds | 0.598785675 | 0.594848205 | -0.658% | 3/3 |
| normal | query_seconds | 0.093690410 | 0.096091180 | +2.562% | 0/3 |
| uniform64 | write_seconds | 0.576129153 | 0.593196973 | +2.962% | 1/3 |
| uniform64 | query_seconds | 0.088040269 | 0.095618728 | +8.608% | 1/3 |

## Complete Docker observations, original execution order

| Distribution | Variant | Phase | Seed | T seconds | B bytes | M bytes |
|---|---|---|---:|---:|---:|---:|
| default | baseline | write | 20151 | 0.673995248 | 4788224 | 5836800 |
| default | baseline | query | 20151 | 0.486366166 | 4792320 | 6725632 |
| default | candidate | write | 20151 | 0.677814053 | 4788224 | 5865472 |
| default | candidate | query | 20151 | 0.427463059 | 4792320 | 6713344 |
| default | candidate | write | 20152 | 0.664915409 | 4788224 | 5922816 |
| default | candidate | query | 20152 | 0.429228962 | 4792320 | 6717440 |
| default | baseline | write | 20152 | 0.699146196 | 4788224 | 5722112 |
| default | baseline | query | 20152 | 0.474932764 | 4792320 | 6709248 |
| default | baseline | write | 20153 | 0.693342556 | 4788224 | 5959680 |
| default | baseline | query | 20153 | 0.498953147 | 4792320 | 6475776 |
| default | candidate | write | 20153 | 0.710564526 | 4788224 | 5812224 |
| default | candidate | query | 20153 | 0.454354031 | 4792320 | 6684672 |
| normal | baseline | write | 20151 | 0.747521242 | 6066176 | 7012352 |
| normal | baseline | query | 20151 | 0.528892727 | 6070272 | 8548352 |
| normal | candidate | write | 20151 | 0.745126333 | 6066176 | 7061504 |
| normal | candidate | query | 20151 | 0.481820002 | 6070272 | 8695808 |
| normal | candidate | write | 20152 | 0.720995506 | 6066176 | 7204864 |
| normal | candidate | query | 20152 | 0.456956979 | 6070272 | 8708096 |
| normal | baseline | write | 20152 | 0.761109139 | 6066176 | 7102464 |
| normal | baseline | query | 20152 | 0.561579862 | 6070272 | 8671232 |
| normal | baseline | write | 20153 | 0.757487900 | 6066176 | 7061504 |
| normal | baseline | query | 20153 | 0.510332496 | 6070272 | 8667136 |
| normal | candidate | write | 20153 | 0.738371996 | 6066176 | 7143424 |
| normal | candidate | query | 20153 | 0.459300064 | 6070272 | 8577024 |
| uniform64 | baseline | write | 20151 | 0.725893569 | 6066176 | 7069696 |
| uniform64 | baseline | query | 20151 | 0.496976509 | 6070272 | 8085504 |
| uniform64 | candidate | write | 20151 | 0.730913449 | 6066176 | 7102464 |
| uniform64 | candidate | query | 20151 | 0.453249318 | 6070272 | 8024064 |
| uniform64 | candidate | write | 20152 | 0.709780127 | 6066176 | 7217152 |
| uniform64 | candidate | query | 20152 | 0.463407520 | 6070272 | 8019968 |
| uniform64 | baseline | write | 20152 | 0.736242171 | 6066176 | 7155712 |
| uniform64 | baseline | query | 20152 | 0.541298654 | 6070272 | 7847936 |
| uniform64 | baseline | write | 20153 | 0.742725334 | 6066176 | 7290880 |
| uniform64 | baseline | query | 20153 | 0.519027543 | 6070272 | 7970816 |
| uniform64 | candidate | write | 20153 | 0.703778787 | 6066176 | 7118848 |
| uniform64 | candidate | query | 20153 | 0.458738943 | 6070272 | 7888896 |

## Evidence and remaining limits

Exploratory matrix72-02 remains a separate experiment: 8/9 poll512 paired queries were faster, with default seed 19152 slower by 9.67%. That counterexample is not erased by this confirmation. The exploratory CPU snapshots showed materially greater cumulative CPU use and zero throttling in 72 phases. They include preparation/warmup and are not isolated query CPU; no CPU snapshots were added to the unchanged confirmation driver.

All raw matrix, native and final-gates reports remain in perf-20261115d-release; their hashes are recorded in confirmation-results.json. Native full-sort answers and bitwise restart checks passed in all 18 trials. The confirmed Docker gain is specific to this local enabled route; it does not guarantee gains on other quotas, scheduler loads or official hardware. Publication selection remains the parent agent's decision.
