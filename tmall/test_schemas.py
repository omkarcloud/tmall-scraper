"""Offline tests for the /tmall/* request schemas and the reference resolvers."""
import pytest

from schema_fields import load_query
from tmall import refs, schemas

HEATTECH = "V2VtZnMrYjFBajlRaUlpRHlnZ2RVUT09"


def ok(schema, **query):
    data, error = load_query(schema, query)
    assert error is None, error
    return data


def bad(schema, field, **query):
    data, error = load_query(schema, query)
    assert data is None and field in error["errors"], error
    return " ".join(error["errors"][field])


def test_every_field_has_a_description():
    for name in dir(schemas):
        schema = getattr(schemas, name)
        if isinstance(schema, type) and issubclass(schema, schemas.BaseSchema) and schema is not schemas.BaseSchema:
            for field_name, field in schema().fields.items():
                assert field.metadata.get("description"), f"{name}.{field_name}"


def test_an_unknown_param_is_refused():
    data, error = load_query(schemas.ShopSchema, {"shop": "xiaomi", "zz": "1"})
    assert data is None and "zz" in error["errors"]


# ---- shop ---------------------------------------------------------------------

@pytest.mark.parametrize("value, ref", [
    ("xiaomi", "xiaomi.tmall.com"),
    ("  Xiaomi ", "xiaomi.tmall.com"),
    ("pola-global", "pola-global.tmall.com"),
    ("104736810", "104736810"),
    ("https://xiaomi.tmall.com/", "xiaomi.tmall.com"),
    ("xiaomi.tmall.com", "xiaomi.tmall.com"),
    ("https://xiaomi.world.tmall.com/shop/view_shop.htm?spm=a1z10", "xiaomi.tmall.com"),
    ("https://xiaomi.m.tmall.com/", "xiaomi.tmall.com"),
    ("https://swanson.tmall.hk/shop/view_shop.htm", "swanson.tmall.hk"),
    ("https://shop104736810.taobao.com/", "104736810"),
    ("https://shop104736810.world.taobao.com/", "104736810"),
    ("https://www.taobao.com/list/dianpu/104736810.htm", "104736810"),
    ("https://world.taobao.com/dianpu/104736810.htm?sort=new-des", "104736810"),
])
def test_shop_takes_a_slug_an_id_or_a_link(value, ref):
    assert ok(schemas.ShopSchema, shop=value) == {"shop": ref}


@pytest.mark.parametrize("value, message", [
    ("https://www.amazon.com/shop", "not a tmall.com link"),
    ("not a shop!", "must be a shop's slug"),
    ("www", "must be a shop's slug"),
    ("https://detail.tmall.com/item.htm?id=1058782258265", "not a shop link"),
    ("https://www.tmall.com/", "not a shop link"),
    ("https://s.taobao.com/search?q=x", "not a shop link"),
])
def test_shop_refuses_what_is_not_a_shop(value, message):
    assert message in bad(schemas.ShopSchema, "shop", shop=value)


def test_shop_is_required():
    assert "Missing" in bad(schemas.ShopSchema, "shop")
    assert "empty" in bad(schemas.ShopSchema, "shop", shop="  ")


# ---- shops/products -----------------------------------------------------------

def test_shop_products_defaults_and_sorts():
    assert ok(schemas.ShopProductsSchema, shop="uniqlo") == {"shop": "uniqlo.tmall.com", "sort": "default"}
    assert ok(schemas.ShopProductsSchema, shop="uniqlo", sort="")["sort"] == "default"     # sent empty = absent
    for sort in refs.SHOP_SORTS:
        assert ok(schemas.ShopProductsSchema, shop="uniqlo", sort=sort)["sort"] == sort
        assert ok(schemas.ShopProductsSchema, shop="uniqlo", sort=sort.upper())["sort"] == sort
    message = bad(schemas.ShopProductsSchema, "sort", shop="uniqlo", sort="price")
    assert "default" in message and "newest" in message and "price_asc" in message
    assert set(refs.SHOP_SORTS) == {"default", "sales", "newest", "credit", "price_asc", "price_desc"}
    assert refs.SHOP_SORTS["default"] is None and refs.SHOP_SORTS["newest"] == "new-des"


def test_product_search_query_and_sorts():
    assert ok(schemas.ProductSearchSchema, query=" 手机壳 ") == {"query": "手机壳", "sort": "default"}
    for sort in refs.SEARCH_SORTS:
        assert ok(schemas.ProductSearchSchema, query="手机壳", sort=sort)["sort"] == sort
    assert "price_desc" in bad(schemas.ProductSearchSchema, "sort", query="手机壳", sort="unknown")
    assert bad(schemas.ProductSearchSchema, "query", query="")
    assert bad(schemas.ProductSearchSchema, "query", query="x" * 101)


# ---- product ------------------------------------------------------------------

@pytest.mark.parametrize("value", [
    HEATTECH,
    f"https://world.taobao.com/item/{HEATTECH}.htm",
    f"https://www.taobao.com/list/item/{HEATTECH}.htm?spm=x",
    f"https://world.taobao.com/lang/en-us/item/{HEATTECH}.htm",
    f"world.taobao.com/item/{HEATTECH}.htm",
])
def test_product_takes_the_visitor_site_s_id_or_link(value):
    assert ok(schemas.ProductSchema, product=value) == {"product": HEATTECH}


@pytest.mark.parametrize("value", [
    "1058782258265",
    "https://detail.tmall.com/item.htm?id=1058782258265",
    "https://item.taobao.com/item.htm?id=1058782258265&spm=x",
    "https://world.taobao.com/item/1058782258265.htm",
])
def test_product_refuses_a_numeric_id_with_the_way_to_get_the_id(value):
    message = bad(schemas.ProductSchema, "product", product=value)
    assert "/tmall/shops/products" in message and "/tmall/products/stats" in message


@pytest.mark.parametrize("value, message", [
    ("hello", "must be the `id`"),
    ("QUJD", "must be the `id`"),                             # base64, but not of a cipher block
    ("https://www.amazon.com/dp/B0", "not a tmall.com link"),
    ("https://world.taobao.com/category/50064014.htm", "not a product link"),
])
def test_product_refuses_other_values(value, message):
    assert message in bad(schemas.ProductSchema, "product", product=value)


def test_product_ids_are_recognised():
    assert refs.is_product_id(HEATTECH)
    assert not refs.is_product_id("1058782258265") and not refs.is_product_id("") and not refs.is_product_id(None)


# ---- products/stats -----------------------------------------------------------

def test_stats_takes_ids_and_links_in_the_order_given():
    data = ok(schemas.ProductStatsSchema,
              products="1058782258265, https://detail.tmall.com/item.htm?id=1081525478551&spm=a,1058782258265")
    assert data == {"products": ["1058782258265", "1081525478551"]}          # deduped
    assert ok(schemas.ProductStatsSchema, products="https://detail.tmall.hk/hk/item.htm?id=1078907312106") == {
        "products": ["1078907312106"]}
    assert ok(schemas.ProductStatsSchema, products="https://item.taobao.com/item.htm?id=1078907312106") == {
        "products": ["1078907312106"]}


def test_stats_refuses_other_values():
    assert "numeric product id" in bad(schemas.ProductStatsSchema, "products", products="abc")
    assert "numeric product id" in bad(schemas.ProductStatsSchema, "products", products=f"1058782258265,{HEATTECH}")
    assert "empty" in bad(schemas.ProductStatsSchema, "products", products=" , ")
    assert "Missing" in bad(schemas.ProductStatsSchema, "products")
    many = ",".join(str(1058782258265 + i) for i in range(refs.MAX_STATS_PRODUCTS + 1))
    assert "At most 50" in bad(schemas.ProductStatsSchema, "products", products=many)
    assert len(ok(schemas.ProductStatsSchema, products=many.rsplit(",", 1)[0])["products"]) == 50


# ---- products/suggestions -----------------------------------------------------

def test_suggestions_query():
    assert ok(schemas.SuggestionsSchema, query=" 手机 ") == {"query": "手机"}
    assert bad(schemas.SuggestionsSchema, "query", query="x" * 101)
    assert bad(schemas.SuggestionsSchema, "query", query="")
