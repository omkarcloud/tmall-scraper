"""Reference resolvers and the token tables for /tmall/*.

Tmall's own pages (search, product, a shop's item list, reviews) send a
signed-out visitor to sign in. What a visitor can open, and what this API
is built from:

    a shop's home page      https://<slug>.tmall.com/   (Tmall Global: <slug>.tmall.hk)
    the counter service     https://count.taobao.com/counter3
    the suggestion service  https://suggest.taobao.com/sug   (its Tmall list)
    Taobao's visitor site   https://www.taobao.com/list   (zh-CN) and
                            https://world.taobao.com/lang/en-us   (English),
                            which lists a Tmall shop's products and opens a
                            Tmall product

A SHOP is addressed by its slug (the name its own host starts with: `xiaomi`
for xiaomi.tmall.com), by its numeric shop id (`104736810`) or by any link of
it. resolve_shop() returns the slug's host ("xiaomi.tmall.com") or the id.

A PRODUCT PAGE is addressed by the visitor site's own id, a 32-character
token (`V2VtZnMrYjFBajlRaUlpRHlnZ2RVUT09`): base64 of base64 of one 16-byte
cipher block. The visitor site does not open a product by its numeric Tmall
id, and the token cannot be computed from it; every row of
/tmall/shops/products carries both (`id` and `item_id`). The counter service
takes the numeric id (resolve_item).
"""
import base64
import binascii
import re
from urllib.parse import parse_qs, unquote, urlsplit

WORLD = "https://world.taobao.com"
LIST = "https://www.taobao.com/list"
ENGLISH = WORLD + "/lang/en-us"
SUGGEST = "https://suggest.taobao.com/sug"
COUNTER = "https://count.taobao.com/counter3"
SUGGEST_AREA = "b2c"                # the search box's Tmall list

# public sort value -> the `sort` token of the visitor site's list pages (None = the page without the param)
SORTS = {
    "default": None,
    "sales": "sales-des",
    "newest": "new-des",
    "credit": "credit-des",
    "price_asc": "price-asc",
    "price_desc": "price-des",
}
SHOP_SORTS = SORTS
SEARCH_SORTS = SORTS

MAX_STATS_PRODUCTS = 50             # two counter keys a product, 100 keys across two calls (config.TMALL_COUNTER_KEYS)

# hosts of tmall.com / tmall.hk that are not a shop's own
NOT_A_SHOP = frozenset((
    "www", "detail", "list", "chaoshi", "pages", "rate", "dsr-rate", "brand", "login", "pass", "world",
    "m", "h5api", "s", "item", "shop", "store", "cart", "buy", "mdskip", "aldcdn", "fragment", "zhaoshang",
    "umdc", "umdcv4", "service", "vip", "car", "book", "miao", "ju", "main", "trade", "sale", "temai",
    "pre-wormhole", "wormhole", "huodong", "equity", "survey", "content", "food", "jia", "3c", "nvzhuang",
))

_SITE_HOST_RE = re.compile(r"(^|\.)(taobao\.com|tmall\.com|tmall\.hk)$")
_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,62}$")
_SHOP_HOST_RE = re.compile(r"^([a-z0-9][a-z0-9-]{0,62})(?:\.world|\.m)?\.(tmall\.com|tmall\.hk)$")
_SHOP_ID_HOST_RE = re.compile(r"^shop(\d{1,15})\.(?:world\.|m\.)?(?:taobao\.com|tmall\.com)$")
_SHOP_PATH_RE = re.compile(r"/dianpu/(\d{1,15})\.htm$")
_ITEM_PATH_RE = re.compile(r"/item/([^/?#]+?)\.htm$")
_TOKEN_RE = re.compile(r"^[A-Za-z0-9+/]{20,64}={0,2}$")
_ITEM_ID_RE = re.compile(r"^\d{6,15}$")

_NUMERIC_HELP = (
    "Tmall's product page is open only to a signed-in visitor, and the visitor site that is open "
    "does not take the numeric id: pass the `id` of a row from /tmall/shops/products (a 32-character "
    "token) or that row's `link`. /tmall/products/stats takes the numeric id")


def _split(value):
    """A link's (host, path, query); (None, None, None) for a value that is not one."""
    text = value.strip()
    if "://" not in text and not re.match(r"^[\w.-]+\.(com|hk)(/|\?|$)", text):
        return None, None, None
    parts = urlsplit(text if "://" in text else "https://" + text)
    return (parts.hostname or "").lower(), unquote(parts.path or ""), parts.query


def _site_link(host):
    if not _SITE_HOST_RE.search(host or ""):
        raise ValueError("this is not a tmall.com link")


# ---- shops --------------------------------------------------------------------

def is_shop_id(ref):
    """True when resolve_shop() returned a numeric shop id, False for a shop host."""
    return (ref or "").isdigit()


def resolve_shop(value):
    """A shop slug ("xiaomi"), a numeric shop id ("104736810") or a link of
    the shop -> the shop's host ("xiaomi.tmall.com", "swanson.tmall.hk") or
    its id. Links read: <slug>.tmall.com, <slug>.world.tmall.com,
    <slug>.m.tmall.com, <slug>.tmall.hk, shop<id>.taobao.com and the visitor
    site's /dianpu/<id>.htm."""
    text = (value or "").strip()
    host, path, _ = _split(text)
    if host is None:
        slug = text.lower()
        if slug.isdigit() and len(slug) <= 15:
            return slug
        if _SLUG_RE.match(slug) and slug not in NOT_A_SHOP:
            return slug + ".tmall.com"
        raise ValueError("must be a shop's slug (xiaomi, from xiaomi.tmall.com), its numeric shop id "
                         "or a link of the shop")
    _site_link(host)
    by_id = _SHOP_ID_HOST_RE.match(host) or _SHOP_PATH_RE.search(path)
    if by_id:
        return by_id.group(1)
    by_slug = _SHOP_HOST_RE.match(host)
    if by_slug and by_slug.group(1) not in NOT_A_SHOP:
        return f"{by_slug.group(1)}.{by_slug.group(2)}"
    raise ValueError("this is not a shop link (https://<shop>.tmall.com/)")


def shop_home_url(ref):
    """The page a shop reference opens: the shop's own host, or for a shop id
    the address that leads to it."""
    return shop_id_link(ref) if is_shop_id(ref) else f"https://{ref}/"


def shop_host(url):
    """The shop's own host from the link its home page ended on
    ("https://xiaomi.world.tmall.com/shop/view_shop.htm" -> "xiaomi.tmall.com");
    None for a link that is not a Tmall shop's."""
    match = _SHOP_HOST_RE.match((urlsplit(url or "").hostname or "").lower())
    if not match or match.group(1) in NOT_A_SHOP:
        return None
    return f"{match.group(1)}.{match.group(2)}"


def shop_link(host):
    return f"https://{host}/" if host else None


def shop_id_link(shop_id):
    """The address that leads to a shop's home page when only its id is known."""
    return f"https://shop{shop_id}.world.taobao.com/" if shop_id else None


def shop_products_url(shop_id):
    """The shop's page on the visitor site (zh-CN): its first 60 products."""
    return f"{LIST}/dianpu/{shop_id}.htm"


def search_url(query):
    """The public keyword-search page (zh-CN): its first 20 products."""
    from urllib.parse import quote
    return f"{LIST}/product/{quote(query, safe='')}.htm"


# ---- products -----------------------------------------------------------------

def is_product_id(value):
    """True for the visitor site's product id: base64 text of base64 text of
    whole 16-byte blocks."""
    if not isinstance(value, str) or not _TOKEN_RE.match(value):
        return False
    try:
        inner = base64.b64decode(value, validate=True).decode("ascii")
        block = base64.b64decode(inner, validate=True)
    except (binascii.Error, UnicodeDecodeError, ValueError):
        return False
    return bool(block) and len(block) % 16 == 0


def _item_id_of(path, query):
    """The numeric id a detail.tmall.com / item.taobao.com link carries, or None."""
    ids = parse_qs(query or "").get("id") or []
    if ids and _ITEM_ID_RE.match(ids[0]):
        return ids[0]
    match = _ITEM_PATH_RE.search(path or "")
    return match.group(1) if match and _ITEM_ID_RE.match(match.group(1)) else None


def resolve_product(value):
    """A product id of the visitor site, or a product link of it, -> the id.
    A numeric Tmall id (or a detail.tmall.com link) is refused with the way
    to get the id."""
    text = (value or "").strip()
    host, path, query = _split(text)
    if host is None:
        if text.isdigit():
            raise ValueError(_NUMERIC_HELP)
        if is_product_id(text):
            return text
        raise ValueError("must be the `id` of a /tmall/shops/products row, or that row's `link`")
    _site_link(host)
    match = _ITEM_PATH_RE.search(path)
    if match and is_product_id(match.group(1)):
        return match.group(1)
    if _item_id_of(path, query):
        raise ValueError(_NUMERIC_HELP)
    raise ValueError("this is not a product link of the visitor site "
                     "(https://world.taobao.com/item/<id>.htm)")


def resolve_item(value):
    """A numeric Tmall product id ("1058782258265") or a detail.tmall.com /
    detail.tmall.hk / item.taobao.com link of the product -> the id."""
    text = (value or "").strip()
    if _ITEM_ID_RE.match(text):
        return text
    host, path, query = _split(text)
    if host is not None:
        _site_link(host)
        item_id = _item_id_of(path, query)
        if item_id:
            return item_id
    raise ValueError(f"{value!r} is not a numeric product id (1058782258265, the `item_id` of a "
                     "/tmall/shops/products row) or a detail.tmall.com product link")


def product_url(product_id, english=False):
    """The product's page on the visitor site: zh-CN, or the English page."""
    return f"{ENGLISH if english else LIST}/item/{product_id}.htm"


def product_link(product_id):
    """The product's page on the visitor site (the address open to a visitor)."""
    return f"{WORLD}/item/{product_id}.htm" if product_id else None


def tmall_link(item_id):
    """The product's page on tmall.com itself (it asks a visitor to sign in)."""
    return f"https://detail.tmall.com/item.htm?id={item_id}" if item_id else None


# ---- the counter service ------------------------------------------------------

def item_keys(item_id):
    """The counter keys of one product: (people who saved it, its feedback count)."""
    return f"ICCP_1_{item_id}", f"ICE_3_feedcount-{item_id}"


def shop_keys(shop_id, seller_id):
    """The counter keys of one shop: (its followers, its three scores)."""
    return f"SCCP_2_{shop_id}", f"SM_368_dsr-{seller_id}"
