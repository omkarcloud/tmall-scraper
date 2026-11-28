"""Offline tests for the Tmall parsers, the link builders and the value helpers."""
import gzip
import json
import os

import pytest

from tmall import parsers, refs

FIXTURES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures")
HEATTECH = "V2VtZnMrYjFBajlRaUlpRHlnZ2RVUT09"      # a Uniqlo product, item id 1058782258265

SHOP_KEYS = ["id", "slug", "name", "link", "logo", "is_international", "badge", "location", "years_on_tmall",
             "company_name", "business_license_link", "seller", "followers_count", "ratings", "peer_scores"]
ROW_KEYS = ["id", "item_id", "title", "link", "tmall_link", "image", "pricing", "is_free_shipping",
            "is_area_limited", "selling_points", "category", "shop", "review_tags", "favorites_count", "feedback_count"]
EMPTY_RATING = {"score": None, "exact_score": None, "level": None, "industry_gap_percent": None}
EMPTY_PEER = {"score": None, "peers_percent": None, "is_above_peers": None}


def raw(name):
    with open(os.path.join(FIXTURES, name), "rb") as f:
        blob = f.read()
    return gzip.decompress(blob) if name.endswith(".gz") else blob


def read(name):
    """A fixture the site sent as UTF-8."""
    return raw(name).decode("utf-8")


def read_gbk(name):
    """A shop's home page: the site sends it as GBK."""
    return raw(name).decode("gb18030")


def read_json(name):
    return json.loads(read(name))


def shop_home(name, url):
    return parsers.parse_shop_home(read_gbk(name), url)


# ---- a shop's home page, new layout -------------------------------------------

def test_new_layout_reads_the_shop_from_its_config():
    shop = shop_home("shop_home_new_xiaomi.html", "https://xiaomi.world.tmall.com/shop/view_shop.htm")
    assert list(shop) == SHOP_KEYS
    assert shop["id"] == "104736810" and shop["slug"] == "xiaomi" and shop["name"] == "小米官方旗舰店"
    assert shop["link"] == "https://xiaomi.tmall.com/"
    assert shop["logo"].startswith("https://gw.alicdn.com/")
    assert shop["is_international"] is False
    assert shop["location"] == "北京" and shop["years_on_tmall"] == 14
    assert shop["seller"] == {"id": "1714128138", "name": "小米官方旗舰店"}
    assert shop["business_license_link"].startswith("https://zhaoshang.tmall.com/maintaininfo/liangzhao.htm?xid=")
    assert shop["ratings"] == {
        "description": {"score": 4.8, "exact_score": None, "level": "lower", "industry_gap_percent": 0.55},
        "service": {"score": 4.8, "exact_score": None, "level": "equal", "industry_gap_percent": 0.48},
        "shipping": {"score": 4.9, "exact_score": None, "level": "equal", "industry_gap_percent": 0.37}}
    # the new layout carries none of these
    assert shop["badge"] is None and shop["company_name"] is None and shop["followers_count"] is None
    assert shop["peer_scores"] == {"product_quality": EMPTY_PEER, "service": EMPTY_PEER, "logistics": EMPTY_PEER}


def test_new_layout_of_a_tmall_global_shop():
    shop = shop_home("shop_home_new_swanson_hk.html", "https://swanson.tmall.hk/shop/view_shop.htm")
    assert shop["slug"] == "swanson" and shop["link"] == "https://swanson.tmall.hk/"
    assert shop["is_international"] is True and shop["location"] == "海外" and shop["years_on_tmall"] == 12
    assert shop["business_license_link"] is None            # a Tmall Global shop shows none
    assert shop["ratings"]["description"] == {"score": 4.9, "exact_score": None, "level": "higher",
                                              "industry_gap_percent": 51.28}


# ---- a shop's home page, classic layout ---------------------------------------

def test_classic_layout_with_the_header_block():
    shop = shop_home("shop_home_classic_nike.html.gz", "https://nike.world.tmall.com/")
    assert list(shop) == SHOP_KEYS
    assert shop["id"] == "71955116" and shop["slug"] == "nike" and shop["name"] == "NIKE官方旗舰店"
    assert shop["link"] == "https://nike.tmall.com/"
    assert shop["seller"] == {"id": "890482188", "name": "nike官方旗舰店"}       # the nick is URL-encoded in the page
    assert shop["badge"] == "品牌直销" and shop["company_name"] == "耐克商业(中国)有限公司"
    assert shop["location"] is None                          # the page prints "暂无" (none)
    assert shop["years_on_tmall"] is None and shop["is_international"] is False
    assert shop["ratings"] == {
        "description": {"score": 4.8, "exact_score": None, "level": "equal", "industry_gap_percent": None},
        "service": {"score": 4.8, "exact_score": None, "level": "higher", "industry_gap_percent": 0.44},
        "shipping": {"score": 4.8, "exact_score": None, "level": "higher", "industry_gap_percent": 0.11}}
    assert shop["peer_scores"] == {
        "product_quality": {"score": 4.6, "peers_percent": 50, "is_above_peers": True},
        "service": {"score": 4.9, "peers_percent": 91, "is_above_peers": True},
        "logistics": {"score": 5, "peers_percent": 99, "is_above_peers": True}}


def test_classic_layout_without_the_header_block_is_the_sparse_shop():
    shop = shop_home("shop_home_classic_apple.html.gz", "https://apple.world.tmall.com/")
    assert shop["id"] == "107922698" and shop["name"] == "Apple Store 官方旗舰店" and shop["slug"] == "apple"
    assert shop["seller"] == {"id": "1917047079", "name": "applestore官方旗舰店"}
    # the page prints its logo link twice over; the link inside is kept
    assert shop["logo"] == "https://img.alicdn.com/imgextra/i2/1917047079/O1CN01MoNvU822AEhT4545I_!!1917047079.png"
    assert shop["ratings"] == {"description": EMPTY_RATING, "service": EMPTY_RATING, "shipping": EMPTY_RATING}
    assert shop["badge"] is None and shop["company_name"] is None and shop["location"] is None
    assert shop["peer_scores"]["service"] == {"score": 4.3, "peers_percent": 81, "is_above_peers": False}
    assert shop["peer_scores"]["product_quality"] == {"score": 4.7, "peers_percent": 71, "is_above_peers": True}


@pytest.mark.parametrize("name", ["shop_not_found.html", "blocked_sign_in.html"])
def test_another_page_is_not_a_shop(name):
    with pytest.raises(parsers.NotThePage):
        parsers.parse_shop_home(read_gbk(name), "https://store.taobao.com/shop/noshop.htm")
    with pytest.raises(parsers.NotThePage):
        parsers.parse_shop_home("", None)


def test_a_taobao_shop_has_no_tmall_address():
    # fetch.check_shop_home refuses it before the parser; the parser itself gives it no slug and no link
    shop = shop_home("shop_home_taobao_shop.html.gz", "https://shop63978904.world.taobao.com/")
    assert shop["id"] == "63978904" and shop["slug"] is None and shop["link"] is None


# ---- the counter --------------------------------------------------------------

def test_counter_answer_reads_counts_and_scores():
    counts = parsers.parse_counts(read("counter_shop_and_products.js"))
    assert counts["SCCP_2_104736810"] > 50_000_000
    assert counts["ICCP_1_1058782258265"] > 20_000 and counts["ICE_3_feedcount-1058782258265"] > 2_000
    scores = counts["SM_368_dsr-1714128138"]                 # its keys are unquoted in the answer
    assert scores["m"] == 4.87104 and scores["m_g"] == 0.55 and scores["m_UFB"] == 2 and scores["hdr"] is True


@pytest.mark.parametrize("text", ["", None, "<!DOCTYPE html><html></html>", "jsonp1(oops);"])
def test_counter_answer_that_is_not_one(text):
    with pytest.raises(parsers.NotThePage):
        parsers.parse_counts(text)


def test_the_counter_s_error_page_is_not_an_answer():
    with pytest.raises(parsers.NotThePage):
        parsers.parse_counts(read("counter_error_page.html"))


def test_product_counts():
    counts = parsers.parse_counts(read("counter_shop_and_products.js"))
    figures = parsers.product_counts(counts, "1058782258265")
    assert list(figures) == ["favorites_count", "feedback_count"]
    assert figures["favorites_count"] == counts["ICCP_1_1058782258265"]
    assert figures["feedback_count"] == counts["ICE_3_feedcount-1058782258265"]
    assert parsers.product_counts(counts, "42") == {"favorites_count": None, "feedback_count": None}
    assert parsers.product_counts(None, "42") == {"favorites_count": None, "feedback_count": None}


def test_unknown_ids_count_zero():
    counts = parsers.parse_counts(read("counter_unknown.js"))
    assert parsers.product_counts(counts, "999999999999998") == {"favorites_count": 0, "feedback_count": 0}
    shop = parsers._shop("999999999999", "x", "x.tmall.com", seller_id="999999999999")
    merged = parsers.with_shop_counts(shop, counts)
    assert merged["followers_count"] == 0
    assert merged["ratings"]["description"] == EMPTY_RATING   # the counter answers 0, not scores


def test_shop_counts_add_the_exact_scores_beside_the_page_s():
    shop = shop_home("shop_home_new_xiaomi.html", "https://xiaomi.world.tmall.com/shop/view_shop.htm")
    counts = parsers.parse_counts(read("counter_shop_and_products.js"))
    merged = parsers.with_shop_counts(shop, counts)
    assert list(merged) == SHOP_KEYS
    assert merged["followers_count"] == counts["SCCP_2_104736810"]
    # the page's own score, level and gap stay; the exact figure is added
    assert merged["ratings"]["description"] == {"score": 4.8, "exact_score": 4.87104, "level": "lower",
                                                "industry_gap_percent": 0.55}
    assert merged["ratings"]["shipping"]["exact_score"] == 4.90217
    assert shop["followers_count"] is None                   # the input is not changed


def test_shop_counts_fill_the_scores_a_page_did_not_print():
    shop = parsers._shop("1", "x", "x.tmall.com", seller_id="2")
    counts = {"SCCP_2_1": 7, "SM_368_dsr-2": {"m": 4.87104, "m_g": 0.55, "m_UFB": 2, "s": 4.88287, "s_g": 0.48,
                                              "s_UFB": 1, "c": 4.99, "c_g": 12.5, "c_UFB": 0}}
    ratings = parsers.with_shop_counts(shop, counts)["ratings"]
    # cut to one decimal, as the page prints it
    assert ratings["description"] == {"score": 4.8, "exact_score": 4.87104, "level": "lower",
                                      "industry_gap_percent": 0.55}
    assert ratings["service"]["level"] == "equal" and ratings["shipping"] == {
        "score": 4.9, "exact_score": 4.99, "level": "higher", "industry_gap_percent": 12.5}
    assert parsers.with_shop_counts(shop, {})["ratings"]["description"] == EMPTY_RATING


# ---- products/search ----------------------------------------------------------

def test_search_reads_products_facets_and_the_total():
    result = parsers.parse_search(read("search_phone_case.html"))
    assert result["total_count"] == 45626 and len(result["products"]) == 20
    row = result["products"][0]
    assert list(row) == ROW_KEYS
    assert row["item_id"] == "582890145005" and row["pricing"]["price"] == 29.9
    assert row["shop"] == {"id": "67095450", "name": "绿联数码旗舰店",
                           "link": "https://shop67095450.world.taobao.com/", "description_rating": 4.87}
    assert row["selling_points"] == ["全面防护 双C大气囊防摔", "军工级认证 升级气囊防摔"]
    assert row["review_tags"][0] == {"id": "20191002", "name": "和描述的不差", "count": 83}
    assert len(result["brands"]) == 18 and result["brands"][0]["name"]
    assert [p["name"] for p in result["properties"]] == ["适用品牌", "材质", "风格"]
    assert result["properties"][0]["values"][0] == {"id": "30111", "name": "Apple/苹果"}
    assert [c["name"] for c in result["category_path"]] == ["3C数码配件市场", "手机配件", "保护套/壳"]


@pytest.mark.parametrize("name, first_price", [
    ("search_phone_case_price_asc.html", 2.3),
    ("search_phone_case_price_des.html", 9999),
])
def test_search_price_sorts(name, first_price):
    result = parsers.parse_search(read(name))
    prices = [row["pricing"]["price"] for row in result["products"]]
    assert prices[0] == first_price
    # The upstream's price ordering is approximate: promoted rows can sit out of order.
    if name.endswith("price_asc.html"):
        assert min(prices) < 10
    else:
        assert max(prices) == first_price


@pytest.mark.parametrize("name", [
    "search_phone_case_sales.html", "search_phone_case_newest.html", "search_phone_case_credit.html",
    "shop_products_uniqlo_credit.html", "shop_products_uniqlo_price_asc.html", "shop_products_uniqlo_price_des.html",
])
def test_other_sort_fixtures_have_real_rows(name):
    parser = parsers.parse_search if name.startswith("search_") else parsers.parse_shop_products
    assert parser(read(name))["products"]


# ---- shops/products -----------------------------------------------------------

def test_shop_products_reads_sixty_rows_and_the_total():
    result = parsers.parse_shop_products(read("shop_products_uniqlo.html"))
    assert result["shop_id"] == "57303596" and result["shop_name"] == "优衣库官方旗舰店"
    assert result["total_count"] == 1178 and len(result["products"]) == 60
    row = result["products"][0]
    assert list(row) == ROW_KEYS
    assert row["id"] == "dStpNCs3WG1ad0ZmMkllRFhuZjF4UT09" and row["item_id"] == "927505023488"
    assert row["title"] == "Pokémon UT印花短袖T恤优衣库男装女装亲子宝可梦鲤鱼王480859"
    assert row["link"] == "https://world.taobao.com/item/dStpNCs3WG1ad0ZmMkllRFhuZjF4UT09.htm"
    assert row["tmall_link"] == "https://detail.tmall.com/item.htm?id=927505023488"
    assert row["image"].startswith("https://img.alicdn.com/")
    assert row["pricing"] == {"price": 59, "original_price": 59, "currency": "CNY", "price_hkd": 70.1,
                              "price_twd": 294.96, "promotion": "优惠价"}
    assert row["is_free_shipping"] is False and row["is_area_limited"] is False
    assert row["category"] == {"id": "50000436", "root_id": "30"}
    assert row["favorites_count"] is None and row["feedback_count"] is None
    for product in result["products"]:
        assert refs.is_product_id(product["id"]) and product["item_id"].isdigit()
        assert isinstance(product["pricing"]["price"], (int, float))
    # a row's promotion is a name, never the bare code some rows carry
    assert {p["pricing"]["promotion"] for p in result["products"]} == {"优惠价", None}


def test_shop_products_sorted_newest_first_is_another_order():
    default = parsers.parse_shop_products(read("shop_products_uniqlo.html"))
    newest = parsers.parse_shop_products(read("shop_products_uniqlo_newest.html"))
    assert newest["total_count"] == default["total_count"]
    assert [p["id"] for p in newest["products"]] != [p["id"] for p in default["products"]]


def test_a_shop_the_visitor_site_lists_nothing_of():
    result = parsers.parse_shop_products(read("shop_products_empty_apple.html"))
    assert result == {"shop_id": "107922698", "shop_name": "Apple Stor...", "total_count": 0, "products": []}


def test_another_page_is_not_a_shop_s_products():
    with pytest.raises(parsers.NotThePage):
        parsers.parse_shop_products(read("product_zh_uniqlo.html"))
    with pytest.raises(parsers.NotThePage):
        parsers.parse_shop_products(read("blocked_sign_in.html"))


# ---- products/details ---------------------------------------------------------

def test_the_chinese_page_cuts_the_title_and_sums_up_the_reviews():
    page = parsers.parse_product_page(read("product_zh_uniqlo.html"))
    assert page["item_id"] == "1058782258265"
    assert page["title"] == "HEATTECH混纺" and page["is_title_cut"] is True
    assert page["short_title"] is None                       # the summary repeats the cut title
    assert page["review_count"] == 8000                      # "8000+用户购后写下真实评论"
    assert {"name": "质感很好", "count": 831} in page["review_tags"] and len(page["review_tags"]) == 8
    assert page["pricing"] == {"price": 129, "original_price": 129, "currency": "CNY", "has_price_range": False}
    assert page["location"] == "上海"
    assert page["category"] == {"id": "50008885", "root_id": "1625", "path": [
        {"id": "888", "name": "喵街"}, {"id": "201284029", "name": "内衣"}, {"id": "205780309", "name": "保暖内衣"}]}
    assert page["payment_methods"] == ["蚂蚁花呗", "信用卡支付", "集分宝"]
    assert page["reviews"] == [{"rating": 5, "text": "不错，柔软舒服，还可以机洗，真不错~",
                                "variant": "颜色分类:55 青绿色;尺码:M", "user_name": None,
                                "posted_at": "2026-11-14T05:03:00Z"}]      # 13:03 China time; the name is masked
    assert page["has_more_reviews"] is True
    assert page["description"] is None and page["description_images"] == []


def test_the_product_page_s_shop_block():
    shop = parsers.parse_product_page(read("product_zh_uniqlo.html"))["shop"]
    assert shop == {"id": "57303596", "name": "优衣库官方旗舰店", "link": "https://shop57303596.world.taobao.com/",
                    "logo": "https://img.alicdn.com/imgextra/i2/196993935/O1CN01NCPCZC1ewHZvwOdnz_!!196993935.jpg",
                    "seller_id": "196993935", "is_tmall": True, "credit_level": 20,
                    "opened_at": "2009-03-10T07:35:06Z", "product_count": 1873, "new_product_count": 305,
                    "ratings": {"description": 4.8, "service": 4.9, "shipping": 4.9, "overall": None}}


def test_the_english_page_has_the_full_title_and_the_description_pictures():
    page = parsers.parse_product_page(read("product_en_uniqlo.html"))
    assert page["title"] == "HEATTECH混纺高领T恤/长袖优衣库女装合作款保暖内衣9%羊绒485824"
    assert page["is_title_cut"] is False
    assert len(page["description_images"]) == 11 and all(i.startswith("https://") for i in page["description_images"])
    assert [c["name"] for c in page["category"]["path"]] == ["Meow Street", "Underwear", "Thermal underwear"]


def test_merge_takes_the_full_title_from_the_english_page_and_the_rest_from_the_chinese():
    chinese = parsers.parse_product_page(read("product_zh_uniqlo.html"))
    english = parsers.parse_product_page(read("product_en_uniqlo.html"))
    product = parsers.merge_product(HEATTECH, chinese, english)
    assert list(product)[:8] == ["id", "item_id", "title", "is_title_complete", "short_title", "link",
                                 "tmall_link", "image"]
    assert product["id"] == HEATTECH and product["item_id"] == "1058782258265"
    assert product["title"] == english["title"] and product["is_title_complete"] is True
    assert product["link"] == f"https://world.taobao.com/item/{HEATTECH}.htm"
    assert product["tmall_link"] == "https://detail.tmall.com/item.htm?id=1058782258265"
    assert len(product["images"]) == 2 and product["image"] == product["images"][0]     # one picture a page
    assert len(product["description_images"]) == 11
    assert [c["name"] for c in product["category"]["path"]] == ["喵街", "内衣", "保暖内衣"]   # the Chinese names
    assert product["review_count"] == 8000 and len(product["reviews"]) == 1
    assert product["favorites_count"] is None and product["feedback_count"] is None
    assert product["shop"]["is_tmall"] is True
    # the three scores are the Chinese page's, the overall one the English page's
    assert english["shop"]["ratings"] == {"description": 4.8, "service": 4.9, "shipping": None, "overall": 4.5}
    assert product["shop"]["ratings"] == {"description": 4.8, "service": 4.9, "shipping": 4.9, "overall": 4.5}
    assert chinese["shop"]["ratings"]["overall"] is None     # the input is not changed


def test_merge_without_the_english_page_is_a_partial_product():
    chinese = parsers.parse_product_page(read("product_zh_uniqlo.html"))
    product = parsers.merge_product(HEATTECH, chinese, None)
    assert product["title"] == "HEATTECH混纺" and product["is_title_complete"] is False
    assert product["description_images"] == [] and len(product["images"]) == 1


def test_a_taobao_seller_s_product_says_so():
    page = parsers.parse_product_page(read("product_zh_taobao_seller.html"))
    assert page["shop"]["is_tmall"] is False and page["shop"]["name"] == "优送网"


def test_another_page_is_not_a_product():
    with pytest.raises(parsers.NotThePage):
        parsers.parse_product_page(read("shop_products_uniqlo.html"))
    with pytest.raises(parsers.NotThePage):
        parsers.parse_product_page("")


# ---- products/suggestions -----------------------------------------------------

def test_suggestions_keep_the_site_s_order():
    suggestions = parsers.parse_suggestions(read_json("suggest_nike.json"))
    assert len(suggestions) == 10
    assert suggestions[0] == {"suggestion": "nike男鞋"}
    assert {"suggestion": "nike官方outlets店"} in suggestions


def test_no_suggestions():
    assert parsers.parse_suggestions(read_json("suggest_none.json")) == []
    assert parsers.parse_suggestions(None) == [] and parsers.parse_suggestions({"result": "x"}) == []
    assert parsers.parse_suggestions({"result": [["a"], ["a"], [], [None], "b"]}) == [
        {"suggestion": "a"}, {"suggestion": "b"}]


# ---- value helpers ------------------------------------------------------------

def test_links_get_a_scheme_and_a_doubled_link_is_cut():
    assert parsers._link("//img.alicdn.com/a.png") == "https://img.alicdn.com/a.png"
    assert parsers._link("https://gdp.alicdn.com/imgextra/https://img.alicdn.com/a.png") == "https://img.alicdn.com/a.png"
    assert parsers._link("https://img.alicdn.com/a.png") == "https://img.alicdn.com/a.png"
    assert parsers._link("") is None and parsers._link(None) is None


def test_levels_and_gaps():
    assert [parsers._level(w) for w in ("高于", "高於", "低于", "低於", "持平", "", None)] == [
        "higher", "higher", "lower", "lower", "equal", None, None]
    assert parsers._gap("低于0.55%") == 0.55 and parsers._gap("--------") is None and parsers._gap(None) is None


def test_times_are_china_time_returned_in_utc():
    assert parsers._utc("2026.11.14 13:03") == "2026-11-14T05:03:00Z"
    assert parsers._utc("2009-03-10 15:35:06") == "2009-03-10T07:35:06Z"
    assert parsers._utc("") is None and parsers._utc(None) is None


def test_a_masked_name_is_none():
    assert parsers._name("***") is None and parsers._name("t**1") == "t**1" and parsers._name(None) is None


# ---- refs: link builders ------------------------------------------------------

def test_link_builders():
    assert refs.shop_home_url("xiaomi.tmall.com") == "https://xiaomi.tmall.com/"
    assert refs.shop_home_url("104736810") == "https://shop104736810.world.taobao.com/"
    assert refs.shop_host("https://xiaomi.world.tmall.com/shop/view_shop.htm") == "xiaomi.tmall.com"
    assert refs.shop_host("https://swanson.tmall.hk/shop/view_shop.htm") == "swanson.tmall.hk"
    assert refs.shop_host("https://shop63978904.world.taobao.com/") is None
    assert refs.shop_host("https://store.taobao.com/shop/noshop.htm") is None
    assert refs.shop_host("https://www.tmall.com/") is None and refs.shop_host(None) is None
    assert refs.shop_products_url("57303596") == "https://www.taobao.com/list/dianpu/57303596.htm"
    assert refs.product_url("X") == "https://www.taobao.com/list/item/X.htm"
    assert refs.product_url("X", english=True) == "https://world.taobao.com/lang/en-us/item/X.htm"
    assert refs.product_link(None) is None and refs.tmall_link(None) is None and refs.shop_link(None) is None
    assert refs.item_keys("5") == ("ICCP_1_5", "ICE_3_feedcount-5")
    assert refs.shop_keys("1", "2") == ("SCCP_2_1", "SM_368_dsr-2")
