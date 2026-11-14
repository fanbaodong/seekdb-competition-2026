# Complete stdin-poll local resource matrix (72 phases)

All 72 phases passed: three distributions × three fresh seeds × four immutable images × separate write/query phases. Every completed sample is retained, including regressions. No official E conversion or 5500-point claim is made.

The prior matrix72-01 attempt failed before Docker or timing because of a Windows receipt-path separator. Its evidence remains intact. V2 file/path preflight and the separate 200-row observer smoke passed; the smoke is excluded from every value below.

CPU figures are cumulative container-lifetime observations taken after T/B/M capture through an independent observer. They include load, query warmup and some post-timing idle; they are not timed-query CPU deltas. No CPU figure is divided by query T.

## All T/B/M medians

| Distribution | Variant | Phase | T seconds | T change vs baseline | B bytes (local proxy) | M peak bytes |
|---|---|---|---:|---:|---:|---:|
| default | baseline | write | 0.658767264 | +0.000% | 4788224 | 5791744 |
| default | baseline | query | 0.457377319 | +0.000% | 4792320 | 6778880 |
| default | poll32 | write | 0.689978047 | +4.738% | 4788224 | 5910528 |
| default | poll32 | query | 0.448132687 | -2.021% | 4792320 | 6660096 |
| default | poll128 | write | 0.686001080 | +4.134% | 4788224 | 5959680 |
| default | poll128 | query | 0.445212990 | -2.660% | 4792320 | 6664192 |
| default | poll512 | write | 0.658550874 | -0.033% | 4788224 | 5853184 |
| default | poll512 | query | 0.417166958 | -8.792% | 4792320 | 6692864 |
| normal | baseline | write | 0.682122257 | +0.000% | 6066176 | 7065600 |
| normal | baseline | query | 0.457918781 | +0.000% | 6070272 | 8560640 |
| normal | poll32 | write | 0.689140945 | +1.029% | 6066176 | 7294976 |
| normal | poll32 | query | 0.451624438 | -1.375% | 6070272 | 8511488 |
| normal | poll128 | write | 0.697927295 | +2.317% | 6066176 | 7127040 |
| normal | poll128 | query | 0.459265782 | +0.294% | 6070272 | 8695808 |
| normal | poll512 | write | 0.679298623 | -0.414% | 6066176 | 7081984 |
| normal | poll512 | query | 0.418054099 | -8.706% | 6070272 | 8679424 |
| uniform64 | baseline | write | 0.702526145 | +0.000% | 6066176 | 7151616 |
| uniform64 | baseline | query | 0.464484369 | +0.000% | 6070272 | 7827456 |
| uniform64 | poll32 | write | 0.704745353 | +0.316% | 6066176 | 7237632 |
| uniform64 | poll32 | query | 0.459255747 | -1.126% | 6070272 | 8019968 |
| uniform64 | poll128 | write | 0.696546440 | -0.851% | 6066176 | 7110656 |
| uniform64 | poll128 | query | 0.460357918 | -0.888% | 6070272 | 8003584 |
| uniform64 | poll512 | write | 0.698036220 | -0.639% | 6066176 | 7004160 |
| uniform64 | poll512 | query | 0.406517377 | -12.480% | 6070272 | 7909376 |

## Every per-seed local proxy

The unchanged original aggregator compares each candidate seed to the three-seed baseline median. It reports a local 0–1 proxy with 0.5 denoting equal baseline metrics, not a platform score.

| Distribution | Variant | Seed | Write component | Query component | E local proxy |
|---|---|---:|---:|---:|---:|
| default | poll32 | 19151 | 0.496110650 | 0.504975604 | 0.502020619 |
| default | poll32 | 19152 | 0.492207308 | 0.503082214 | 0.499457245 |
| default | poll32 | 19153 | 0.491088168 | 0.501776069 | 0.498213435 |
| default | poll128 | 19151 | 0.498301171 | 0.506813397 | 0.503975988 |
| default | poll128 | 19152 | 0.492720860 | 0.505764304 | 0.501416490 |
| default | poll128 | 19153 | 0.489154841 | 0.500807531 | 0.496923301 |
| default | poll512 | 19151 | 0.498268908 | 0.517823396 | 0.511305233 |
| default | poll512 | 19152 | 0.500351982 | 0.486743687 | 0.491279785 |
| default | poll512 | 19153 | 0.499602111 | 0.515492225 | 0.510195520 |
| normal | poll32 | 19151 | 0.495728758 | 0.497929864 | 0.497196162 |
| normal | poll32 | 19152 | 0.497715210 | 0.504026013 | 0.501922412 |
| normal | poll32 | 19153 | 0.500660507 | 0.500912919 | 0.500828781 |
| normal | poll128 | 19151 | 0.492894803 | 0.497681235 | 0.496085758 |
| normal | poll128 | 19152 | 0.497000143 | 0.499945480 | 0.498963701 |
| normal | poll128 | 19153 | 0.496726067 | 0.500879164 | 0.499494798 |
| normal | poll512 | 19151 | 0.502817985 | 0.507029535 | 0.505625685 |
| normal | poll512 | 19152 | 0.500520440 | 0.517024547 | 0.511523178 |
| normal | poll512 | 19153 | 0.495160589 | 0.513007334 | 0.507058419 |
| uniform64 | poll32 | 19151 | 0.498485096 | 0.508814325 | 0.505371249 |
| uniform64 | poll32 | 19152 | 0.506718191 | 0.500621599 | 0.502653796 |
| uniform64 | poll32 | 19153 | 0.498513987 | 0.500036840 | 0.499529222 |
| uniform64 | poll128 | 19151 | 0.498519964 | 0.502856730 | 0.501411141 |
| uniform64 | poll128 | 19152 | 0.508250139 | 0.487980901 | 0.494737314 |
| uniform64 | poll128 | 19153 | 0.501858129 | 0.498970251 | 0.499932877 |
| uniform64 | poll512 | 19151 | 0.501893064 | 0.520061800 | 0.514005555 |
| uniform64 | poll512 | 19152 | 0.503406166 | 0.519896821 | 0.514399936 |
| uniform64 | poll512 | 19153 | 0.499456164 | 0.515469698 | 0.510131854 |

## Every paired timing change

Negative values are faster; comparison is against the same distribution and seed. Slow samples are included.

| Distribution | Variant | Seed | Write change | Query change |
|---|---|---:|---:|---:|
| default | poll32 | 19151 | -4.394% | -3.095% |
| default | poll32 | 19152 | +6.641% | -2.021% |
| default | poll32 | 19153 | +6.005% | +1.653% |
| default | poll128 | 19151 | -4.745% | -4.565% |
| default | poll128 | 19152 | +6.026% | -2.660% |
| default | poll128 | 19153 | +5.724% | +2.295% |
| default | poll512 | 19151 | -5.202% | -11.377% |
| default | poll512 | 19152 | -0.091% | +9.671% |
| default | poll512 | 19153 | -0.033% | -6.655% |
| normal | poll32 | 19151 | +1.806% | +1.581% |
| normal | poll32 | 19152 | +2.132% | -3.269% |
| normal | poll32 | 19153 | -7.735% | -0.970% |
| normal | poll128 | 19151 | +4.334% | +0.905% |
| normal | poll128 | 19152 | +3.434% | -0.509% |
| normal | poll128 | 19153 | -4.634% | -0.642% |
| normal | poll512 | 19151 | -1.715% | -5.470% |
| normal | poll512 | 19152 | +0.673% | -11.830% |
| normal | poll512 | 19153 | -4.378% | -8.331% |
| uniform64 | poll32 | 19151 | +2.941% | -3.735% |
| uniform64 | poll32 | 19152 | -5.716% | -1.126% |
| uniform64 | poll32 | 19153 | +0.316% | -1.561% |
| uniform64 | poll128 | 19151 | +2.798% | +0.237% |
| uniform64 | poll128 | 19152 | -6.193% | +7.721% |
| uniform64 | poll128 | 19153 | -0.851% | -2.532% |
| uniform64 | poll512 | 19151 | +1.439% | -10.493% |
| uniform64 | poll512 | 19152 | -2.683% | -12.480% |
| uniform64 | poll512 | 19153 | +0.922% | -11.596% |

## Cumulative container CPU medians

| Distribution | Variant | Phase | Usage ms | User ms | System ms | Quota periods | Throttled periods | Throttled us |
|---|---|---|---:|---:|---:|---:|---:|---:|
| default | baseline | write | 70.555 | 48.193 | 21.906 | 10 | 0 | 0 |
| default | baseline | query | 193.432 | 154.733 | 39.675 | 15 | 0 | 0 |
| default | poll32 | write | 81.472 | 52.642 | 26.321 | 10 | 0 | 0 |
| default | poll32 | query | 238.482 | 182.772 | 57.442 | 15 | 0 | 0 |
| default | poll128 | write | 110.146 | 67.712 | 40.627 | 10 | 0 | 0 |
| default | poll128 | query | 365.323 | 242.021 | 125.044 | 16 | 0 | 0 |
| default | poll512 | write | 195.420 | 107.505 | 85.111 | 10 | 0 | 0 |
| default | poll512 | query | 658.472 | 327.619 | 332.651 | 14 | 0 | 0 |
| normal | baseline | write | 78.548 | 49.529 | 34.670 | 10 | 0 | 0 |
| normal | baseline | query | 193.376 | 133.215 | 60.161 | 15 | 0 | 0 |
| normal | poll32 | write | 88.422 | 55.263 | 33.158 | 10 | 0 | 0 |
| normal | poll32 | query | 238.700 | 183.287 | 55.412 | 15 | 0 | 0 |
| normal | poll128 | write | 118.917 | 74.653 | 43.472 | 10 | 0 | 0 |
| normal | poll128 | query | 367.391 | 212.046 | 159.498 | 16 | 0 | 0 |
| normal | poll512 | write | 203.784 | 90.571 | 113.213 | 10 | 0 | 0 |
| normal | poll512 | query | 651.592 | 309.453 | 325.322 | 15 | 0 | 0 |
| uniform64 | baseline | write | 73.363 | 44.017 | 29.345 | 10 | 0 | 0 |
| uniform64 | baseline | query | 192.915 | 157.477 | 37.193 | 16 | 0 | 0 |
| uniform64 | poll32 | write | 83.958 | 47.829 | 38.750 | 10 | 0 | 0 |
| uniform64 | poll32 | query | 231.400 | 167.890 | 68.877 | 15 | 0 | 0 |
| uniform64 | poll128 | write | 111.414 | 51.904 | 57.671 | 11 | 0 | 0 |
| uniform64 | poll128 | query | 360.954 | 235.627 | 141.376 | 15 | 0 | 0 |
| uniform64 | poll512 | write | 197.108 | 115.133 | 88.564 | 10 | 0 | 0 |
| uniform64 | poll512 | query | 629.222 | 283.748 | 361.219 | 14 | 0 | 0 |

Throttled samples: 0/72. Observed cpu.max: ['200000 100000']; effective cpusets: ['0-27']; PID counts: [1]. All 54 candidate/base B comparisons equal: True.

## All raw phase observations, in original execution order

| Distribution | Variant | Phase | Seed | T seconds | B bytes | M bytes | Cumulative CPU us | Throttled us |
|---|---|---|---:|---:|---:|---:|---:|---:|
| default | baseline | write | 19151 | 0.702291070 | 4788224 | 5791744 | 71642 | 0 |
| default | baseline | query | 19151 | 0.459051202 | 4792320 | 6811648 | 193432 | 0 |
| default | poll32 | write | 19151 | 0.671433443 | 4788224 | 5935104 | 78963 | 0 |
| default | poll32 | query | 19151 | 0.444845164 | 4792320 | 6651904 | 236503 | 0 |
| default | poll128 | write | 19151 | 0.668967388 | 4788224 | 5709824 | 110146 | 0 |
| default | poll128 | query | 19151 | 0.438094392 | 4792320 | 6721536 | 360209 | 0 |
| default | poll512 | write | 19151 | 0.665760788 | 4788224 | 5812224 | 198721 | 0 |
| default | poll512 | query | 19151 | 0.406824523 | 4792320 | 6729728 | 643979 | 0 |
| default | poll32 | write | 19152 | 0.689978047 | 4788224 | 5910528 | 84646 | 0 |
| default | poll32 | query | 19152 | 0.448132687 | 4792320 | 6774784 | 238482 | 0 |
| default | poll128 | write | 19152 | 0.686001080 | 4788224 | 5959680 | 108340 | 0 |
| default | poll128 | query | 19152 | 0.445212990 | 4792320 | 6512640 | 367065 | 0 |
| default | poll512 | write | 19152 | 0.646419864 | 4788224 | 6139904 | 189137 | 0 |
| default | poll512 | query | 19152 | 0.501610967 | 4792320 | 6692864 | 679210 | 0 |
| default | baseline | write | 19152 | 0.647010979 | 4788224 | 5926912 | 70555 | 0 |
| default | baseline | query | 19152 | 0.457377319 | 4792320 | 6778880 | 194409 | 0 |
| default | poll128 | write | 19153 | 0.696475743 | 4788224 | 6144000 | 110574 | 0 |
| default | poll128 | query | 19153 | 0.457164916 | 4792320 | 6664192 | 365323 | 0 |
| default | poll512 | write | 19153 | 0.658550874 | 4788224 | 5853184 | 195420 | 0 |
| default | poll512 | query | 19153 | 0.417166958 | 4792320 | 6512640 | 658472 | 0 |
| default | baseline | write | 19153 | 0.658767264 | 4788224 | 5767168 | 70099 | 0 |
| default | baseline | query | 19153 | 0.446908755 | 4792320 | 6656000 | 193121 | 0 |
| default | poll32 | write | 19153 | 0.698328331 | 4788224 | 5816320 | 81472 | 0 |
| default | poll32 | query | 19153 | 0.454296708 | 4792320 | 6660096 | 240214 | 0 |
| normal | poll512 | write | 19151 | 0.670426585 | 6066176 | 7028736 | 205209 | 0 |
| normal | poll512 | query | 19151 | 0.432871049 | 6070272 | 8830976 | 664814 | 0 |
| normal | baseline | write | 19151 | 0.682122257 | 6066176 | 7036928 | 77280 | 0 |
| normal | baseline | query | 19151 | 0.457918781 | 6070272 | 8634368 | 196039 | 0 |
| normal | poll32 | write | 19151 | 0.694444693 | 6066176 | 7327744 | 90136 | 0 |
| normal | poll32 | query | 19151 | 0.465158974 | 6070272 | 8507392 | 244046 | 0 |
| normal | poll128 | write | 19151 | 0.711684008 | 6066176 | 7188480 | 118917 | 0 |
| normal | poll128 | query | 19151 | 0.462061211 | 6070272 | 8749056 | 373385 | 0 |
| normal | baseline | write | 19152 | 0.674757647 | 6066176 | 7127040 | 78548 | 0 |
| normal | baseline | query | 19152 | 0.461617376 | 6070272 | 8482816 | 190774 | 0 |
| normal | poll32 | write | 19152 | 0.689140945 | 6066176 | 7188480 | 88422 | 0 |
| normal | poll32 | query | 19152 | 0.446528956 | 6070272 | 8511488 | 238700 | 0 |
| normal | poll128 | write | 19152 | 0.697927295 | 6066176 | 6995968 | 120275 | 0 |
| normal | poll128 | query | 19152 | 0.459265782 | 6070272 | 8486912 | 367391 | 0 |
| normal | poll512 | write | 19152 | 0.679298623 | 6066176 | 7081984 | 201638 | 0 |
| normal | poll512 | query | 19152 | 0.407007749 | 6070272 | 8675328 | 634775 | 0 |
| normal | poll32 | write | 19153 | 0.672830589 | 6066176 | 7294976 | 86845 | 0 |
| normal | poll32 | query | 19153 | 0.451624438 | 6070272 | 8785920 | 237765 | 0 |
| normal | poll128 | write | 19153 | 0.695443177 | 6066176 | 7127040 | 115926 | 0 |
| normal | poll128 | query | 19153 | 0.453117499 | 6070272 | 8695808 | 362858 | 0 |
| normal | poll512 | write | 19153 | 0.697311840 | 6066176 | 7319552 | 203784 | 0 |
| normal | poll512 | query | 19153 | 0.418054099 | 6070272 | 8679424 | 651592 | 0 |
| normal | baseline | write | 19153 | 0.729239317 | 6066176 | 7065600 | 84199 | 0 |
| normal | baseline | query | 19153 | 0.456046654 | 6070272 | 8560640 | 193376 | 0 |
| uniform64 | poll128 | write | 19151 | 0.707385462 | 6066176 | 7225344 | 111414 | 0 |
| uniform64 | poll128 | query | 19151 | 0.452721179 | 6070272 | 8003584 | 360954 | 0 |
| uniform64 | poll512 | write | 19151 | 0.698036220 | 6066176 | 7000064 | 196194 | 0 |
| uniform64 | poll512 | query | 19151 | 0.404260076 | 6070272 | 7950336 | 629222 | 0 |
| uniform64 | baseline | write | 19151 | 0.688132371 | 6066176 | 7151616 | 70449 | 0 |
| uniform64 | baseline | query | 19151 | 0.451650461 | 6070272 | 8101888 | 185965 | 0 |
| uniform64 | poll32 | write | 19151 | 0.708370506 | 6066176 | 7196672 | 88265 | 0 |
| uniform64 | poll32 | query | 19151 | 0.434781239 | 6070272 | 8019968 | 221851 | 0 |
| uniform64 | poll512 | write | 19152 | 0.690902650 | 6066176 | 7004160 | 197108 | 0 |
| uniform64 | poll512 | query | 19152 | 0.406517377 | 6070272 | 7831552 | 629090 | 0 |
| uniform64 | baseline | write | 19152 | 0.709948606 | 6066176 | 7004160 | 73363 | 0 |
| uniform64 | baseline | query | 19152 | 0.464484369 | 6070272 | 7815168 | 192915 | 0 |
| uniform64 | poll32 | write | 19152 | 0.669369776 | 6066176 | 7237632 | 83958 | 0 |
| uniform64 | poll32 | query | 19152 | 0.459255747 | 6070272 | 8019968 | 231400 | 0 |
| uniform64 | poll128 | write | 19152 | 0.665980386 | 6066176 | 7110656 | 109575 | 0 |
| uniform64 | poll128 | query | 19152 | 0.500344913 | 6070272 | 7987200 | 377003 | 0 |
| uniform64 | baseline | write | 19153 | 0.702526145 | 6066176 | 7225344 | 76567 | 0 |
| uniform64 | baseline | query | 19153 | 0.472316361 | 6070272 | 7827456 | 200784 | 0 |
| uniform64 | poll32 | write | 19153 | 0.704745353 | 6066176 | 7319552 | 83701 | 0 |
| uniform64 | poll32 | query | 19153 | 0.464944148 | 6070272 | 7794688 | 236768 | 0 |
| uniform64 | poll128 | write | 19153 | 0.696546440 | 6066176 | 7057408 | 112560 | 0 |
| uniform64 | poll128 | query | 19153 | 0.460357918 | 6070272 | 8257536 | 357931 | 0 |
| uniform64 | poll512 | write | 19153 | 0.709004168 | 6066176 | 7016448 | 203697 | 0 |
| uniform64 | poll512 | query | 19153 | 0.417545209 | 6070272 | 7909376 | 648568 | 0 |

## Interpretation limits

Poll512 has the strongest query-time signal in this matrix, with 8 of 9 paired queries faster. Default seed 19152 is a counterexample (slower); it remains in every median, proxy and raw table. Polling consumes materially more cumulative CPU. No throttling was observed under this local 2-CPU quota; that does not establish performance under other loads, quotas or scheduler conditions. Poll32/poll128 provide smaller or inconsistent local gains. This report selects no release and makes no guarantee of an online gain.

Runtime/AP/source identities are recorded in result.json and the immutable preparation manifest. The raw default.json, normal.json, uniform64.json, logs and lifecycle records are preserved; summary.json records their SHA-256 digests.
