"""Generate the Banking controllers without loading the native harness."""

from benchmark.integrations.controller import main

DOMAINS = ("banking_knowledge",)
LOOKUP = "KB_search"


if __name__ == "__main__":
    main(DOMAINS, LOOKUP)
