"""Generate the CRM controllers without loading the native harness."""

from benchmark.integrations.controller import main

DOMAINS = (
    "retail", "customer_support", "field_service", "itsm", "payments",
    "travel", "onboarding", "sales", "marketing",
)
LOOKUP = "search_policy"


if __name__ == "__main__":
    main(DOMAINS, LOOKUP)
