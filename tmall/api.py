"""The /tmall/* endpoint functions (route_glue's route_table calls them with
the schema's loaded kwargs). Each caches its own answer (cache.cached_call,
keyed on the validated params).

Tmall's own pages are open only to a signed-in visitor, so the answers are
joined from what a visitor can open (fetch.py):

    products/search       the public keyword page (20 products, facets and total) + the counter
    shops/details         the shop's home page + the counter (followers, exact scores)
    shops/products        the shop (the cached shops/details answer), its
                          page on the visitor site (the first 60 products;
                          the site shows nothing behind them) and the
                          counter for every row
    products/details      the product's Chinese and English page on the
                          visitor site, side by side, + the counter
    products/stats        the counter alone, for up to 50 numeric ids
    products/suggestions  the search box's Tmall suggestions

The counter is an extra everywhere but in products/stats: when it fails, the
answer comes without its figures (null) and is cached only briefly.
"""
from concurrent.futures import ThreadPoolExecutor

import config
from cache import cached_call
from scraper_utils import fanout
from tmall import cache_config as ttl
from tmall import fetch, parsers, refs

SHOP_PAGE_SIZE = 60        # the visitor site's own first page of a shop
SEARCH_PAGE_SIZE = 20      # the visitor site's own first page of keyword results

# The second page of a product and the counter's chunks are read beside the first.
_pool = ThreadPoolExecutor(max_workers=16, thread_name_prefix="tmall")


def _parse(parser, *args):
    """parser(*args). A page that is not the one asked for is the site's
    failure, not the caller's: NotThePage is a ValueError, which route_glue
    would answer as a 400."""
    try:
        return parser(*args)
    except parsers.NotThePage as e:
        raise fetch.TmallUpstreamError(str(e))


def _counts(keys):
    """{key: value} from the counter for any number of keys, asked
    config.TMALL_COUNTER_KEYS at a time, side by side."""
    keys = list(keys)
    size = config.TMALL_COUNTER_KEYS
    chunks = [keys[start:start + size] for start in range(0, len(keys), size)]
    answers = fanout.on_pool(_pool, [lambda chunk=chunk: _parse(parsers.parse_counts, fetch.fetch_counts(chunk))
                                     for chunk in chunks])
    return {key: value for answer in answers for key, value in answer.items()}


def _counts_or_none(keys):
    """_counts(), or None when the counter cannot be read."""
    try:
        return _counts(keys)
    except fetch.TmallUpstreamError:
        return None


def _item_keys(item_ids):
    return [key for item_id in item_ids for key in refs.item_keys(item_id)]


# ---- products/search ----------------------------------------------------------

def _search(query, sort):
    parsed = _parse(parsers.parse_search, fetch.fetch_search(query, refs.SEARCH_SORTS[sort]))
    products = parsed["products"]
    counts = _counts_or_none(_item_keys(row["item_id"] for row in products if row["item_id"])) if products else {}
    if counts is not None:
        products = [{**row, **parsers.product_counts(counts, row["item_id"])} for row in products]
    return {"query": query, "sort": sort, "count": len(products),
            "total_count": parsed["total_count"], "products": products,
            "brands": parsed["brands"], "properties": parsed["properties"],
            "category_path": parsed["category_path"]}


def _search_ttl(data, result):
    return ttl.SEARCH_CACHE if _has_counts(result["products"]) else ttl.PARTIAL_PRODUCT_CACHE


def products_search(**data):
    return cached_call("tmall.search", data, _search, _search_ttl)


# ---- shops/details ------------------------------------------------------------

def _shop(shop):
    url, html = fetch.fetch_shop_home(shop)
    parsed = _parse(parsers.parse_shop_home, html, url)
    counts = _counts_or_none(refs.shop_keys(parsed["id"], parsed["seller"]["id"]))
    return parsers.with_shop_counts(parsed, counts) if counts is not None else parsed


def _shop_ttl(data, result):
    return ttl.SHOP_CACHE if result.get("followers_count") is not None else ttl.PARTIAL_SHOP_CACHE


def shops_details(**data):
    return cached_call("tmall.shop", data, _shop, _shop_ttl)


# ---- shops/products -----------------------------------------------------------

def _shop_products(shop, sort):
    record = shops_details(shop=shop)
    try:
        parsed = _parse(parsers.parse_shop_products,
                        fetch.fetch_shop_products(record["id"], refs.SHOP_SORTS[sort]))
    except fetch.TmallNotFound:
        # a shop the visitor site does not know: it lists none of its products
        parsed = {"total_count": 0, "products": []}
    products = parsed["products"]
    counts = _counts_or_none(_item_keys(row["item_id"] for row in products if row["item_id"])) if products else {}
    if counts is not None:
        products = [{**row, **parsers.product_counts(counts, row["item_id"])} for row in products]
    return {"shop": record, "sort": sort, "count": len(products), "total_count": parsed["total_count"],
            "products": products}


def _has_counts(rows):
    return not rows or any(row.get("favorites_count") is not None for row in rows)


def _shop_products_ttl(data, result):
    return ttl.SHOP_PRODUCTS_CACHE if _has_counts(result["products"]) else ttl.PARTIAL_PRODUCT_CACHE


def shops_products(**data):
    return cached_call("tmall.shop_products", data, _shop_products, _shop_products_ttl)


# ---- products/details ---------------------------------------------------------

def _english_page(product):
    return parsers.parse_product_page(fetch.fetch_product(product, english=True))


def _product(product):
    english = fanout.soft(lambda: _english_page(product), None,
                          (fetch.TmallUpstreamError, fetch.TmallNotFound, parsers.NotThePage))

    def chinese():
        try:
            return parsers.parse_product_page(fetch.fetch_product(product))
        except parsers.NotThePage:
            raise fetch.TmallNotFound(f"product {product} not found")

    chinese_page, english_page = fanout.on_pool_caller_first(_pool, [chinese, english])
    merged = parsers.merge_product(product, chinese_page, english_page)
    if (merged["shop"] or {}).get("is_tmall") is False:
        raise fetch.TmallNotFound(f"product {product} is sold by a Taobao shop, not a Tmall shop")
    counts = _counts_or_none(refs.item_keys(merged["item_id"])) if merged["item_id"] else None
    return {**merged, **parsers.product_counts(counts, merged["item_id"])} if counts is not None else merged


def _product_ttl(data, result):
    whole = result.get("is_title_complete") and result.get("favorites_count") is not None
    return ttl.PRODUCT_CACHE if whole else ttl.PARTIAL_PRODUCT_CACHE


def product_details(**data):
    return cached_call("tmall.product", data, _product, _product_ttl)


# ---- products/stats -----------------------------------------------------------

def _product_stats(products):
    counts = _counts(_item_keys(products))
    rows = [{"item_id": item_id, "tmall_link": refs.tmall_link(item_id), **parsers.product_counts(counts, item_id)}
            for item_id in products]
    return {"count": len(rows), "products": rows}


def products_stats(**data):
    return cached_call("tmall.stats", data, _product_stats, ttl.STATS_CACHE)


# ---- products/suggestions -----------------------------------------------------

def _suggestions(query):
    suggestions = parsers.parse_suggestions(fetch.fetch_suggestions(query))
    return {"query": query, "count": len(suggestions), "suggestions": suggestions}


def products_suggestions(**data):
    return cached_call("tmall.suggestions", data, _suggestions, ttl.SUGGESTIONS_CACHE)
