"""Generate the deterministic 50-case CCE0001 conversation suite."""

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from dispute_benchmark.policy_suite import generate_policy_suite


def main() -> None:
    paths = generate_policy_suite(
        policy_path=PROJECT_ROOT / "graph" / "cce0001" / "package" / "policy.md",
        output_dir=PROJECT_ROOT / "fixtures" / "dispute_policy_cases",
    )
    print(f"Generated {len(paths)} policy conversation cases.")


if __name__ == "__main__":
    main()
