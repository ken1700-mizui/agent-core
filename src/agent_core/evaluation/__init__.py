"""The evaluation side of WP2-12 (Benchmark Runner), stage 1 (U15a; U13 design).

Pure orchestration over ports: the Controller (``controller``), the analysis plan
document bound to ``ExperimentSpec.analysis_plan_ref`` (``plan``, U13 decision
3), the censoring rule of D 12.2 (``rules``, decision 2), the trial order
(``order``), the hidden tests checked at their use (``grading``, decision 5) and
the trial executor port (``ports``). No adapter, SQLite or CLI is imported here
(import contracts); the composition root is the separate ``agent_core_eval``.
The agent path never imports this package.
"""
