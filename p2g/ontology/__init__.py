"""Preserve legacy ontology imports using the policy2knowledge modules."""

from p2g.policy2knowledge.compat import install

install(
    exact={},
    prefixes={
        "p2g.ontology.schemas": "p2g.policy2knowledge.schemas.ontology",
        "p2g.ontology": "p2g.policy2knowledge.ontology",
    },
)
