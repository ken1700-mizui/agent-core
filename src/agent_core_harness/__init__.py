"""S1: the skeleton of the SNS harness (Service Harness), on Fakes only.

A separate package outside ``agent_core`` (like ``agent_core_egress``): it uses the
core's parts and the core never imports it (``tests/unit/test_s1_sns_harness.py`` checks
the direction until it joins ``root_packages``). Started on the owner's instruction
(AGENTS.md section 2); the design is the design lead's SNS_HARNESS_DESIGN v1, of which
only the summary in the S1 instruction was received.

Parts: the account book (``accounts``), the checks (``checks``), the budgeted model and
the collector, planner and writer (``budget``, ``roles``), the approval desk
(``approval``), the publisher (``publisher``), the note page (``note``), the metrics
desk (``metrics``) and the emergency stop (``stop``). Every post goes out through the
send entrance (G14) and the PEP; every model call is held and charged on the spend
ledger. No real API, model or network: the platforms and the model are Fakes in tests.
"""
