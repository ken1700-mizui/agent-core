"""The composition root of the evaluation side (WP2-12; U13 decision 8).

It wires the SQLite adapters (the home chain, the Results Store) to the pure
Controller of ``agent_core.evaluation``. The agent path (``agent_core``'s
runtime, tools, safety, and the CLI ``agent_core_cli``) never imports it
(import contracts). The evaluation command's entry point needs the owner's
approval (``PHASE_2_IMPLEMENTATION_PLAN.md`` WP2-12) and is not here yet (U15a).
"""
