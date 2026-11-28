"""Configuration for the Tmall Scraper. Everything can be set with an environment
variable; the defaults work out of the box.

    PORT          port the API listens on (default 8000)
    TMALL_PROXY   proxy URL for every request, e.g. http://user:pass@host:port
                  (default: none, requests go out from your own connection)

Your own connection gets shops, search, suggestions and stats. For sorted lists
and full product titles, set TMALL_PROXY to a residential proxy in Taiwan.

Everything else below is a plain constant with a working default.
"""
import os

PORT = int(os.environ.get("PORT", "8000"))

TMALL_PROXY = os.environ.get("TMALL_PROXY") or None


# ---- what the code reads off config: defaults for a direct run ----
MAX_RETRIES = 3
RETRY_BACKOFF = 2
TMALL_ASIA_EXIT = TMALL_PROXY  # sorted lists and the English product page: the same proxy
TMALL_COUNTER_KEYS = 50
TMALL_EXIT = TMALL_PROXY      # the exit every session leaves through: your proxy, or direct
