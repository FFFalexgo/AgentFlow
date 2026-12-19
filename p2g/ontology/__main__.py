"""Run the legacy ontology command through policy2knowledge."""

from p2g.policy2knowledge.ontology.cli import main

raise SystemExit(main(prog="python -m p2g.ontology"))
