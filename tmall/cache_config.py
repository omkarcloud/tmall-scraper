"""Cache TTL per /tmall/* endpoint (cache.py, keyed on the validated params)."""
from datetime import timedelta

# Keyword results and their facets change with the catalog and promotions.
SEARCH_CACHE = timedelta(hours=3)
# A shop's name, city, years and scores move over weeks; its follower count by the hour, in the fifth digit.
SHOP_CACHE = timedelta(hours=24)
# A shop answered without the counter's figures (the counter failed) is kept
# only briefly, so the followers and the exact scores arrive with the next call.
PARTIAL_SHOP_CACHE = timedelta(minutes=10)
# A shop's first page of products: new products arrive a few times a day at most.
SHOP_PRODUCTS_CACHE = timedelta(hours=3)
# A product page: the price follows promotions, the rest is stable.
PRODUCT_CACHE = timedelta(hours=3)
# A product whose English page (the full title, the description) or whose
# counter figures could not be read is kept only briefly.
PARTIAL_PRODUCT_CACHE = timedelta(minutes=10)
# The counter's figures grow all day; an hour-old count is off by well under a percent.
STATS_CACHE = timedelta(hours=1)
# Suggestions follow search trends over days.
SUGGESTIONS_CACHE = timedelta(hours=24)
