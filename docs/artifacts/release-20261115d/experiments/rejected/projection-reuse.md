Q1 projection reuse: DEFERRED, NOT ADOPTED

The unchanged production Docker ELF completed all18 original native JSONL trials, three distributions and fresh seeds18151/18152/18153. Every original result is retained; there were no correctness failures, retries or removed samples. No Docker36 resource matrix was run.

|Distribution|Query paired median change|Query median ratio change|Write paired median change|Write median ratio change|
|---|---:|---:|---:|---:|
|default|-0.8878%|-0.2238%|-0.7901%|+1.3936%|
|normal|-0.7500%|-0.7500%|-2.6343%|-2.2764%|
|uniform64|-9.2650%|-10.0305%|+0.7177%|+0.3465%|

Negative means faster. These are local native elapsed times, not cgroup B/M and not official E.

default query paired samples: 18151: -8.6367%, 18152: -0.8878%, 18153: +0.9279%. Write paired samples: 18151: -0.7901%, 18152: -4.0584%, 18153: +1.3936%.
normal query paired samples: 18151: -6.1871%, 18152: -0.7500%, 18153: -0.3159%. Write paired samples: 18151: -2.6343%, 18152: +1.0512%, 18153: -11.4688%.
uniform64 query paired samples: 18151: -9.2650%, 18152: -15.2258%, 18153: +4.0820%. Write paired samples: 18151: +3.5852%, 18152: +0.7177%, 18153: -0.3023%.

Decision: default and normal paired query medians improved less than1%; uniform64 improved in2/3 samples but one sample regressed4.0820%. This does not establish a stable material gain across the tested workloads, so parent chose to defer the candidate, skip resource-matrix expansion and keep canonical5ec unchanged. The old deferred Q1 result is not substituted for current evidence.

Correctness and source identities are in validation-status.md/ready.json. The original failed general oracle fixture, identical baseline failure, and checks2 fixture correction remain archived. Runtime source was not changed by that correction. No commit or push was made.
