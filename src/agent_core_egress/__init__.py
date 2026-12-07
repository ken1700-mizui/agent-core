"""The Egress Gateway (P3) logic, pre-3a (G05).

The request shape and its checks (C2 5.1-5.3 and 5.6, C1 9.2 and 9.5): the
destination registry and its data policy, CanonicalRequest, the keyed
request_hash, the sealed request, the deterministic HTTP/1.1 build, EgressCheck
and the Final Egress Inspector.

This package uses only itself, pydantic and the standard library. It has no
network, provider SDK, process or storage code, and no agent_core module imports
it (G01 designer decision 2). Nothing here sends anything.
"""
