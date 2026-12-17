"""Legacy import path: the implementation moved to `p2g.policy2knowledge.kg_extraction`.

Only compatibility aliases live here (see `p2g.policy2knowledge.compat`); `result/` holds historical run output.
"""

from p2g.policy2knowledge.compat import install

NEW = "p2g.policy2knowledge"
OLD = "p2g.rule_extraction.src"
install(
    exact={
        f"{OLD}.schemas.base": f"{NEW}.schemas.common.base",
        f"{OLD}.schemas.source": f"{NEW}.schemas.common.source",
        f"{OLD}.schemas.graph": f"{NEW}.schemas.graph.graph",
    },
    prefixes={OLD: f"{NEW}.kg_extraction", f"{OLD}.schemas": f"{NEW}.schemas.kg_extraction"},
)
