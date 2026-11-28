"""Offline tests for tmall/api.py: how the answers are joined, and what a
failing extra or a page that is not the one asked for becomes. The fetch
calls are faked with the fixtures; nothing reaches the network.

    python -m pytest tmall/test_api.py -q
"""
import pytest

from tmall import api, cache_config, fetch
from tmall.test_parsers import HEATTECH, ROW_KEYS, SHOP_KEYS, read, read_gbk

XIAOMI = "https://xiaomi.world.tmall.com/shop/view_shop.htm"


@pytest.fixture(autouse=True)
def no_cache(monkeypatch):
    """Every call builds its answer (the response cache is off)."""
    monkeypatch.setattr(api, "cached_call", lambda namespace, params, fn, ttl: fn(**params))


def counter(keys):
    """A counter that knows every key: 7 for a count, three scores for a shop."""
    scores = "{v:0,nv:100,m_UFB:2,m:4.87104,m_g:0.55,s_UFB:1,s:4.88287,s_g:0.48,c_UFB:1,c:4.90217,c_g:0.37,hdr:true}"
    body = ",".join(f'"{key}":{scores if key.startswith("SM_") else 7}' for key in keys)
    return "jsonp1({" + body + "});"


def counter_down(keys):
    raise fetch.TmallUpstreamError("the counter answered a page, not its data")


@pytest.fixture
def site(monkeypatch):
    """The site, answering from the fixtures; `calls` notes each counter call's keys."""
    calls = []

    def counts(keys):
        calls.append(list(keys))
        return counter(keys)

    monkeypatch.setattr(fetch, "fetch_shop_home", lambda ref: (XIAOMI, read_gbk("shop_home_new_xiaomi.html")))
    monkeypatch.setattr(fetch, "fetch_shop_products", lambda shop_id, sort=None: read("shop_products_uniqlo.html"))
    monkeypatch.setattr(fetch, "fetch_product", lambda product, english=False: read(
        "product_en_uniqlo.html" if english else "product_zh_uniqlo.html"))
    monkeypatch.setattr(fetch, "fetch_counts", counts)
    return calls


# ---- products/search ----------------------------------------------------------

def test_search_joins_the_list_facets_and_counter(site, monkeypatch):
    monkeypatch.setattr(fetch, "fetch_search", lambda query, sort=None: read("search_phone_case.html"))
    result = api.products_search(query="手机壳", sort="default")
    assert list(result) == ["query", "sort", "count", "total_count", "products", "brands", "properties", "category_path"]
    assert result["count"] == 20 and result["total_count"] == 45626
    assert result["products"][0]["favorites_count"] == 7
    assert len(result["brands"]) == 18 and len(result["properties"]) == 3
    assert [len(keys) for keys in site] == [40]


def test_search_uses_the_public_sort_token(site, monkeypatch):
    asked = []
    monkeypatch.setattr(fetch, "fetch_search", lambda query, sort=None: asked.append((query, sort)) or read("search_phone_case.html"))
    api.products_search(query="手机壳", sort="price_asc")
    assert asked == [("手机壳", "price-asc")]


# ---- shops/details ------------------------------------------------------------

def test_a_shop_is_its_home_page_plus_the_counter(site):
    shop = api.shops_details(shop="xiaomi.tmall.com")
    assert list(shop) == SHOP_KEYS
    assert shop["id"] == "104736810" and shop["followers_count"] == 7
    assert shop["ratings"]["description"]["exact_score"] == 4.87104
    assert site == [["SCCP_2_104736810", "SM_368_dsr-1714128138"]]
    assert api._shop_ttl({}, shop) == cache_config.SHOP_CACHE


def test_a_shop_without_the_counter_is_still_answered_and_kept_briefly(site, monkeypatch):
    monkeypatch.setattr(fetch, "fetch_counts", counter_down)
    shop = api.shops_details(shop="xiaomi.tmall.com")
    assert shop["name"] == "小米官方旗舰店" and shop["followers_count"] is None
    assert shop["ratings"]["description"]["score"] == 4.8 and shop["ratings"]["description"]["exact_score"] is None
    assert api._shop_ttl({}, shop) == cache_config.PARTIAL_SHOP_CACHE


def test_another_page_in_place_of_a_shop_is_an_upstream_failure(site, monkeypatch):
    # a page that passed fetch.check_shop_home but holds no shop; a bare ValueError would be answered as a 400
    monkeypatch.setattr(fetch, "fetch_shop_home", lambda ref: (XIAOMI, "<html>shop_config</html>"))
    with pytest.raises(fetch.TmallUpstreamError, match="no shop in the page"):
        api.shops_details(shop="xiaomi.tmall.com")


# ---- shops/products -----------------------------------------------------------

def test_shop_products_join_the_shop_the_list_and_the_counter(site):
    result = api.shops_products(shop="uniqlo.tmall.com", sort="default")
    assert list(result) == ["shop", "sort", "count", "total_count", "products"]
    assert list(result["shop"]) == SHOP_KEYS and result["sort"] == "default"
    assert result["count"] == 60 and result["total_count"] == 1178
    assert all(list(row) == ROW_KEYS for row in result["products"])
    assert all(row["favorites_count"] == 7 and row["feedback_count"] == 7 for row in result["products"])
    # the shop's two keys, then 120 product keys in calls of 50
    assert [len(keys) for keys in site] == [2, 50, 50, 20]
    assert api._shop_products_ttl({}, result) == cache_config.SHOP_PRODUCTS_CACHE


def test_shop_products_ask_the_visitor_site_by_the_shop_s_id_and_sort_token(site, monkeypatch):
    asked = []
    monkeypatch.setattr(fetch, "fetch_shop_products",
                        lambda shop_id, sort=None: asked.append((shop_id, sort)) or read("shop_products_uniqlo.html"))
    api.shops_products(shop="xiaomi.tmall.com", sort="newest")
    api.shops_products(shop="xiaomi.tmall.com", sort="default")
    assert asked == [("104736810", "new-des"), ("104736810", None)]


def test_shop_products_without_the_counter_keep_their_rows(site, monkeypatch):
    monkeypatch.setattr(fetch, "fetch_counts", counter_down)
    result = api.shops_products(shop="uniqlo.tmall.com", sort="default")
    assert result["count"] == 60 and result["products"][0]["favorites_count"] is None
    assert api._shop_products_ttl({}, result) == cache_config.PARTIAL_PRODUCT_CACHE


def test_a_shop_the_visitor_site_lists_nothing_of_is_an_empty_list(site, monkeypatch):
    monkeypatch.setattr(fetch, "fetch_shop_products", lambda shop_id, sort=None: read("shop_products_empty_apple.html"))
    result = api.shops_products(shop="apple.tmall.com", sort="default")
    assert result["count"] == 0 and result["total_count"] == 0 and result["products"] == []
    assert len(site) == 1                                    # the shop's own counter call, none for the rows
    assert api._shop_products_ttl({}, result) == cache_config.SHOP_PRODUCTS_CACHE


def test_a_shop_the_visitor_site_does_not_know_is_an_empty_list(site, monkeypatch):
    def gone(shop_id, sort=None):
        raise fetch.TmallNotFound("the products of shop 1 not found")
    monkeypatch.setattr(fetch, "fetch_shop_products", gone)
    result = api.shops_products(shop="xiaomi.tmall.com", sort="default")
    assert result["shop"]["id"] == "104736810" and result["count"] == 0 and result["products"] == []


def test_an_unknown_shop_has_no_products_either(site, monkeypatch):
    def gone(ref):
        raise fetch.TmallNotFound("shop zzzz not found")
    monkeypatch.setattr(fetch, "fetch_shop_home", gone)
    with pytest.raises(fetch.TmallNotFound):
        api.shops_products(shop="zzzz.tmall.com", sort="default")


def test_another_page_in_place_of_the_list_is_an_upstream_failure(site, monkeypatch):
    monkeypatch.setattr(fetch, "fetch_shop_products", lambda shop_id, sort=None: read("product_zh_uniqlo.html"))
    with pytest.raises(fetch.TmallUpstreamError, match="data in the page"):
        api.shops_products(shop="xiaomi.tmall.com", sort="default")


# ---- products/details ---------------------------------------------------------

def test_a_product_is_both_pages_plus_the_counter(site):
    product = api.product_details(product=HEATTECH)
    assert product["id"] == HEATTECH and product["is_title_complete"] is True
    assert product["title"].startswith("HEATTECH混纺高领T恤")
    assert product["favorites_count"] == 7 and product["feedback_count"] == 7 and product["review_count"] == 8000
    assert site == [["ICCP_1_1058782258265", "ICE_3_feedcount-1058782258265"]]
    assert api._product_ttl({}, product) == cache_config.PRODUCT_CACHE


def test_a_product_without_its_english_page_is_partial_and_kept_briefly(site, monkeypatch):
    def pages(product, english=False):
        if english:
            raise fetch.TmallUpstreamError("apiError redirect")
        return read("product_zh_uniqlo.html")
    monkeypatch.setattr(fetch, "fetch_product", pages)
    product = api.product_details(product=HEATTECH)
    assert product["title"] == "HEATTECH混纺" and product["is_title_complete"] is False
    assert api._product_ttl({}, product) == cache_config.PARTIAL_PRODUCT_CACHE


def test_a_product_without_the_counter_is_kept_briefly(site, monkeypatch):
    monkeypatch.setattr(fetch, "fetch_counts", counter_down)
    product = api.product_details(product=HEATTECH)
    assert product["is_title_complete"] is True and product["favorites_count"] is None
    assert api._product_ttl({}, product) == cache_config.PARTIAL_PRODUCT_CACHE


def test_a_taobao_seller_s_product_is_not_found(site, monkeypatch):
    monkeypatch.setattr(fetch, "fetch_product", lambda product, english=False: read("product_zh_taobao_seller.html"))
    with pytest.raises(fetch.TmallNotFound, match="Taobao shop, not a Tmall shop"):
        api.product_details(product=HEATTECH)
    assert site == []                                        # the counter is not asked for it


def test_another_page_in_place_of_a_product_is_not_found(site, monkeypatch):
    monkeypatch.setattr(fetch, "fetch_product", lambda product, english=False: read("shop_products_uniqlo.html"))
    with pytest.raises(fetch.TmallNotFound):
        api.product_details(product=HEATTECH)


# ---- products/stats -----------------------------------------------------------

def test_stats_answer_one_row_a_product_in_the_order_asked(site):
    result = api.products_stats(products=["1081525478551", "1058782258265"])
    assert result == {"count": 2, "products": [
        {"item_id": "1081525478551", "tmall_link": "https://detail.tmall.com/item.htm?id=1081525478551",
         "favorites_count": 7, "feedback_count": 7},
        {"item_id": "1058782258265", "tmall_link": "https://detail.tmall.com/item.htm?id=1058782258265",
         "favorites_count": 7, "feedback_count": 7}]}
    assert site == [["ICCP_1_1081525478551", "ICE_3_feedcount-1081525478551",
                     "ICCP_1_1058782258265", "ICE_3_feedcount-1058782258265"]]


def test_fifty_products_are_two_counter_calls(site):
    result = api.products_stats(products=[str(1058782258265 + i) for i in range(50)])
    assert result["count"] == 50 and [len(keys) for keys in site] == [50, 50]


def test_stats_fail_when_the_counter_does(site, monkeypatch):
    monkeypatch.setattr(fetch, "fetch_counts", counter_down)
    with pytest.raises(fetch.TmallUpstreamError):
        api.products_stats(products=["1058782258265"])
    monkeypatch.setattr(fetch, "fetch_counts", lambda keys: "<!DOCTYPE html><html></html>")
    with pytest.raises(fetch.TmallUpstreamError, match="not a counter answer"):
        api.products_stats(products=["1058782258265"])


# ---- products/suggestions -----------------------------------------------------

def test_suggestions(monkeypatch):
    import json
    monkeypatch.setattr(fetch, "fetch_suggestions", lambda query: json.loads(read("suggest_nike.json")))
    result = api.products_suggestions(query="nike")
    assert result["query"] == "nike" and result["count"] == 10 and result["suggestions"][0] == {"suggestion": "nike男鞋"}
    monkeypatch.setattr(fetch, "fetch_suggestions", lambda query: {"result": []})
    assert api.products_suggestions(query="qzx") == {"query": "qzx", "count": 0, "suggestions": []}


def test_a_search_without_the_counter_keeps_its_rows_and_is_kept_briefly(site, monkeypatch):
    monkeypatch.setattr(fetch, "fetch_search", lambda query, sort=None: read("search_phone_case.html"))
    result = api.products_search(query="手机壳", sort="default")
    assert api._search_ttl({}, result) == cache_config.SEARCH_CACHE
    monkeypatch.setattr(fetch, "fetch_counts", counter_down)
    result = api.products_search(query="手机壳", sort="default")
    assert result["count"] == 20 and result["products"][0]["favorites_count"] is None
    assert api._search_ttl({}, result) == cache_config.PARTIAL_PRODUCT_CACHE
