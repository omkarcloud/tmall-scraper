"""HTML / JSON -> clean dicts for every /tmall/* endpoint. Pure functions, no I/O.

Four kinds of answer are read here.

A SHOP'S HOME PAGE (GBK, decoded by fetch.page_text) comes in two layouts,
and the same shop can answer with either:

    new      a 6 KB shell: `window.g_config = {"seller": {…}, …}` holds the
             shop (name, ids, logo, city, years on Tmall, its three scores
             with their standing against the industry)
    classic  the shop's own decorated page (100 to 700 KB): the ids are in
             `window.shop_config`, the name in the <meta> tags; some shops add
             a header block with the three scores and the company's name; the
             meta description gives three scores "against peers"

THE COUNTER answers JSONP whose inner objects have unquoted keys:
`jsonp1({"SCCP_2_<shop id>":52280711,"SM_368_dsr-<seller id>":{m:4.87104,m_g:0.55,m_UFB:2,…}});`

THE VISITOR SITE'S PAGES carry their data in one script
(`window.__ICE_APP_CONTEXT__`): `loaderData.<route>.data.httpData`.

    shop-pc   a shop's page      shopListModuleResponse + itemListModuleResponse
    pdp-pc    a product page     normalItemResponse

THE SUGGESTIONS are JSON: {"result": [[text, …], …]}.

Fixtures (fixtures/, raw answers as the site sent them through a Taiwan
residential exit, 2026-11-27; the shop home pages are GBK bytes):

    shop_home_new_xiaomi.html             a shop's home page, new layout
    shop_home_new_swanson_hk.html         the same of a Tmall Global shop (swanson.tmall.hk)
    shop_home_classic_nike.html.gz        classic layout with the header block
    shop_home_classic_apple.html.gz       classic layout without it (the sparse shop)
    shop_home_taobao_shop.html.gz         a Taobao shop's home page (not a Tmall shop)
    shop_not_found.html                   where an unknown shop ends (store.taobao.com/shop/noshop.htm)
    blocked_sign_in.html                  the page a distrusted address gets
    counter_shop_and_products.js          one shop's two keys and two products' four
    counter_unknown.js                    the same keys for ids that do not exist
    counter_error_page.html               the answer to a key of an unknown kind (HTTP 200)
    suggest_nike.json, suggest_none.json
    search_phone_case.html                keyword search, 20 products, facets and total
    search_phone_case_{sales,newest,credit,price_asc,price_des}.html
                                          the same search in each approved order
    shop_products_uniqlo.html             a shop's page on the visitor site, 60 of 1,178 products
    shop_products_uniqlo_{newest,credit,price_asc,price_des}.html
                                          the same shop in each approved order
    shop_products_empty_apple.html        a shop the visitor site lists no product of
    product_not_found.html                the visitor site's answer for an unknown product token
    product_zh_uniqlo.html / product_en_uniqlo.html
                                          one Tmall product, Chinese and English page
    product_zh_taobao_seller.html         a product of a Taobao (not Tmall) seller

Units: prices are CNY in whole yuan. Scores are out of 5. Times are written
in China time without an offset and returned in UTC.
"""
import json
import re
from urllib.parse import unquote

from scraper_utils.dates import wall_clock_utc
from scraper_utils.pages import assigned_json, ice_app_context
from scraper_utils.text import clean, html_to_text, multiline, text_list
from scraper_utils.values import as_dict, as_list, bool_or_none, g, number, scaled_number, to_int
from tmall import refs

SITE_ZONE = "Asia/Shanghai"
TMALL_SELLER = "B"                  # `sellerType` of a Tmall shop on a product page ("C" = a Taobao seller)

# the three scores a shop is rated on, under the names each source gives them
RATING_NAMES = {"desc": "description", "serv": "service", "post": "shipping"}
# a product page's shop block: the Chinese page gives the three, the English page one overall "Store Rating"
SELLER_RATING_NAMES = {**RATING_NAMES, "store": "overall"}
_RATING_LABELS = (("描述", "description"), ("服务", "service"), ("服務", "service"),
                  ("物流", "shipping"), ("发货", "shipping"), ("發貨", "shipping"))
_COUNTER_SCORES = {"m": "description", "s": "service", "c": "shipping"}
_LEVEL_WORDS = (("高", "higher"), ("低", "lower"), ("持平", "equal"))
_COUNTER_LEVELS = {0: "higher", 1: "equal", 2: "lower"}
# the classic layout's meta description: "宝贝质量评分为4.7分， 超过71%同行 服务保障评分为4.3分， 落后81%同行 物流速度评分为4.9分 超过99%同行"
_PEER_NAMES = {"宝贝质量": "product_quality", "寶貝質量": "product_quality", "服务保障": "service",
               "服務保障": "service", "物流速度": "logistics"}
_PEER_SCORE_RE = re.compile(r"(宝贝质量|寶貝質量|服务保障|服務保障|物流速度)[评評]分[为為]\s*([\d.]+)\s*分"
                            r"[，,\s]*(超[过過]|落[后後])\s*([\d.]+)\s*%")

_META_RE = re.compile(r'<meta\s+(?:name|property)="([^"]+)"\s+content="([^"]*)"', re.S)
_CONFIG_VALUE_RE = r'["\']?%s["\']?\s*:\s*["\']([^"\']*)["\']'
_SCORE_BLOCK_RE = re.compile(r'<dl class="tb-shop-score-state">(.*?)</dl>', re.S)
_SCORE_ROW_RE = re.compile(r"<dd[^>]*>\s*<label>\s*([^<]+?)\s*<a[^>]*>\s*<b>([\d.]+)</b>.*?"
                           r"<span[^>]*>([^<]*)</span>\s*<em>([^<]*)</em>", re.S)
_BADGE_RE = re.compile(r'class="flagship-icon-font">([^<]+)<')
_COMPANY_RE = re.compile(r"公司名[:：]\s*([^<]+?)\s*<")
_LOCATION_RE = re.compile(r"所在地[:：]\s*([^<]+?)\s*<")
_NO_VALUE = ("暂无", "暫無")           # how the classic layout prints an empty line
_PERCENT_RE = re.compile(r"([\d.]+)\s*%")
_JSONP_RE = re.compile(r"^\s*[\w$.]+\(\s*(\{.*\})\s*\)\s*;?\s*$", re.S)
_BARE_KEY_RE = re.compile(r"([{,])\s*([A-Za-z_]\w*)\s*:")

_CATEGORY_HREF_RE = re.compile(r"/category/(\d+)\.htm")
_IMG_SRC_RE = re.compile(r'<img\b[^>]*?\bsrc=["\']([^"\']+)["\']', re.I)
_SPACER = "spaceball.gif"           # the 1-pixel anchor a description marks its sections with
_DATE_DOTS_RE = re.compile(r"^(\d{4})\.(\d{2})\.(\d{2})")
# The Chinese product page sums its reviews up in one sentence (its meta description):
# "…，选购<short name>，8000+用户购后写下真实评论，其中178人说它尺寸合适，333人说它颜色耐看…"
_SHORT_NAME_RE = re.compile(r"[选選][购購]([^，,]+)[，,]")
_REVIEW_COUNT_RE = re.compile(r"([\d,.]+[万萬]?\+?)\s*用[户戶][购購]后")
_REVIEW_TAG_RE = re.compile(r"(\d+)人[说說]它([^，,。]+)")
_ELLIPSIS = "..."


class NotThePage(ValueError):
    """The HTML is not the page the parser was written for."""


# ---- small value helpers ------------------------------------------------------

def _id(value):
    """An id as text ("72104903"); None for nothing."""
    if value is None or isinstance(value, bool) or value == "":
        return None
    return str(value).strip() or None


def _link(value):
    """A link with a scheme: the site writes many as `//img.alicdn.com/…`. A
    logo the classic layout prints twice over (`https://…/imgextra/https://…`)
    is cut to the link inside."""
    text = clean(value)
    if not text:
        return None
    if text.startswith("//"):
        text = "https:" + text
    return text[text.rfind("https://"):] if text.rfind("https://") > 0 else text


def _utc(value):
    """'2026.11.14 13:03' / '2009-03-10 15:35:06' (China time) -> '2026-11-14T05:03:00Z'."""
    text = clean(value)
    if not text:
        return None
    return wall_clock_utc(_DATE_DOTS_RE.sub(r"\1-\2-\3", text), SITE_ZONE)


def _name(value):
    """A person's name; None for the mask the site prints instead of it."""
    text = clean(value)
    return None if not text or set(text) == {"*"} else text


def _label(value):
    """A promotion's name ("优惠价"); None for the bare code ("0") some rows carry instead."""
    text = clean(value)
    return None if not text or text.isdigit() else text


def _score(value):
    """A 0-5 score; None for 0 (the site's "no score yet") and for junk."""
    score = number(value)
    return score if score else None


def _level(word):
    """高于 / 高於 -> "higher", 低于 -> "lower", 持平 -> "equal"; None for anything else."""
    word = word or ""
    return next((level for mark, level in _LEVEL_WORDS if mark in word), None)


def _gap(text):
    """The percent in "低于0.55%" / "0.44%" -> 0.55; None for "--------"."""
    match = _PERCENT_RE.search(text or "")
    return number(match.group(1)) if match else None


def _rating(score=None, level=None, gap=None, exact=None):
    """One of a shop's three scores: the score as the page prints it (one
    decimal), the counter's exact figure, and where it stands against the
    shop's industry (`level` higher / equal / lower, by `industry_gap_percent`)."""
    return {"score": score, "exact_score": exact, "level": level, "industry_gap_percent": gap}


def _ratings(found=None):
    return {name: (found or {}).get(name) or _rating() for name in ("description", "service", "shipping")}


def _peer(score=None, percent=None, above=None):
    return {"score": score, "peers_percent": percent, "is_above_peers": above}


# ---- a shop's home page -------------------------------------------------------

def _shop(shop_id=None, name=None, host=None, **more):
    """One shop, the same keys from either layout of its home page."""
    slug = host.split(".")[0] if host else None
    return {
        "id": _id(shop_id),
        "slug": slug,
        "name": clean(name),
        "link": refs.shop_link(host),
        "logo": _link(more.get("logo")),
        "is_international": more.get("is_international"),
        "badge": clean(more.get("badge")),
        "location": more.get("location"),
        "years_on_tmall": more.get("years_on_tmall"),
        "company_name": more.get("company_name"),
        "business_license_link": _link(more.get("business_license_link")),
        "seller": {"id": _id(more.get("seller_id")), "name": clean(more.get("seller_name"))},
        "followers_count": None,
        "ratings": _ratings(more.get("ratings")),
        "peer_scores": {"product_quality": _peer(), "service": _peer(), "logistics": _peer(),
                        **(more.get("peer_scores") or {})},
    }


def _new_layout(html, host):
    """The shop of the new layout's `window.g_config`, or None when the page is not that layout."""
    conf = as_dict(assigned_json(html, "window.g_config"))
    seller = as_dict(conf.get("seller"))
    if not seller.get("shopId"):
        return None
    ratings = {}
    for score in map(as_dict, as_list(seller.get("evaluates"))):
        key = RATING_NAMES.get(score.get("type"))
        if key:
            ratings[key] = _rating(_score(score.get("score")), clean(score.get("level")),
                                   _gap(score.get("levelText")))
    international = bool_or_none(conf.get("isInternational"))
    return _shop(seller.get("shopId"), seller.get("shopName"), host,
                 logo=seller.get("shopIcon"),
                 is_international=international if international is not None else _is_hk(host),
                 location=clean(seller.get("shopLocation")),
                 years_on_tmall=to_int(seller.get("shopDurationNum")),
                 business_license_link=seller.get("businessLicense"),
                 seller_id=seller.get("sellerId"), seller_name=seller.get("wangwang"),
                 ratings=ratings)


def _config_value(html, key):
    match = re.search(_CONFIG_VALUE_RE % re.escape(key), html)
    return match.group(1) if match else None


def _stated(match):
    """The text of a "公司名: …" line; None for the line the page leaves empty."""
    text = clean(match.group(1)) if match else None
    return None if not text or text in _NO_VALUE else text


def _classic_layout(html, host):
    """The shop of the classic layout (`window.shop_config`, the <meta> tags
    and, where the shop has one, the header block), or None."""
    conf = as_dict(assigned_json(html, "window.shop_config"))
    shop_id = conf.get("shopId") or _config_value(html, "shopId")
    if not shop_id or "shop_config" not in html:
        return None
    meta = dict(_META_RE.findall(html))
    ratings = {}
    block = _SCORE_BLOCK_RE.search(html)
    for label, score, word, gap in _SCORE_ROW_RE.findall(block.group(1) if block else ""):
        key = next((name for mark, name in _RATING_LABELS if mark in label), None)
        if key:
            ratings[key] = _rating(_score(score), _level(word), _gap(gap))
    peers = {_PEER_NAMES[name]: _peer(_score(score), number(percent), word.startswith("超"))
             for name, score, word, percent in _PEER_SCORE_RE.findall(meta.get("description") or "")}
    badge = _BADGE_RE.search(html)
    nick = conf.get("user_nick") or _config_value(html, "user_nick")
    return _shop(shop_id, meta.get("og:title") or meta.get("keywords"), host,
                 logo=meta.get("og:image"),
                 is_international=_is_hk(host),
                 badge=badge.group(1) if badge else None,
                 location=_stated(_LOCATION_RE.search(html)),
                 company_name=_stated(_COMPANY_RE.search(html)),
                 seller_id=conf.get("userId") or _config_value(html, "sellerId"),
                 seller_name=unquote(nick) if nick else None,
                 ratings=ratings, peer_scores=peers)


def _is_hk(host):
    return host.endswith(".tmall.hk") if host else None


def parse_shop_home(html, url=None):
    """A shop's home page, in either layout, -> the shop as
    /tmall/shops/details answers it, the counter's figures still empty
    (with_shop_counts fills them). `url` is the link the page ended on: the
    shop's `slug` and `link` come from it. NotThePage for any other page."""
    host = refs.shop_host(url)
    shop = _new_layout(html or "", host) or _classic_layout(html or "", host)
    if not shop or not shop["id"]:
        raise NotThePage("no shop in the page")
    return shop


# ---- the counter --------------------------------------------------------------

def parse_counts(text):
    """The counter's JSONP -> {key: value}: a number for a count, a dict for
    a shop's scores. NotThePage for an answer that is not the counter's."""
    match = _JSONP_RE.match(text or "")
    if not match:
        raise NotThePage("not a counter answer")
    try:
        return as_dict(json.loads(_BARE_KEY_RE.sub(r'\1"\2":', match.group(1))))
    except ValueError:
        raise NotThePage("the counter answer does not read as JSON")


def _count(value):
    """A count as the counter gives it; None for anything that is not a whole number."""
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None


def product_counts(counts, item_id):
    """One product's two counter figures. `favorites_count`: how many people
    saved the product. `feedback_count`: the counter's own tally of its
    reviews, which runs below the figure the product page rounds ("8000+").
    The counter answers 0 for a product without any and for an id it does not
    know alike."""
    saved, feedback = refs.item_keys(item_id)
    return {"favorites_count": _count(as_dict(counts).get(saved)),
            "feedback_count": _count(as_dict(counts).get(feedback))}


def with_shop_counts(shop, counts):
    """The shop with the counter's figures added: its followers, the exact
    figure of each score, and for a score the page did not print (the classic
    layout without a header block) the score, its level and its gap."""
    counts = as_dict(counts)
    followers_key, scores_key = refs.shop_keys(shop["id"], shop["seller"]["id"])
    scores = as_dict(counts.get(scores_key))
    ratings = {}
    for letter, name in _COUNTER_SCORES.items():
        rating = dict(shop["ratings"][name])
        exact = _score(scores.get(letter))
        if exact is not None:
            rating["exact_score"] = exact
            if rating["score"] is None:
                rating["score"] = int(exact * 10) / 10          # the page cuts, it does not round: 4.87104 is "4.8"
                rating["level"] = _COUNTER_LEVELS.get(scores.get(letter + "_UFB"))
                rating["industry_gap_percent"] = number(scores.get(letter + "_g"))
        ratings[name] = rating
    return {**shop, "followers_count": _count(counts.get(followers_key)), "ratings": ratings}


# ---- the visitor site's pages -------------------------------------------------

def page(html, route):
    """The httpData of the page's `route`; NotThePage when the HTML is another
    page (the home page, a sign-in page)."""
    context = ice_app_context(html) or {}
    http = as_dict(g(context, "loaderData", route, "data", "httpData", default=None))
    if not http:
        raise NotThePage(f"no {route} data in the page")
    return http


def product_row(raw):
    """One product of a shop's list. `favorites_count` and `feedback_count`
    are the counter's (api.py fills them)."""
    raw = as_dict(raw)
    product_id = clean(raw.get("itemIdStr"))
    item_id = _id(raw.get("itemId"))
    price = number(raw.get("discntPriceYuan"))
    if price is None:
        price = number(raw.get("priceZKYuanDouble"))
    return {
        "id": product_id,
        "item_id": item_id,
        "title": clean(raw.get("itemName")),
        "link": refs.product_link(product_id),
        "tmall_link": refs.tmall_link(item_id),
        "image": _link(raw.get("picUrlFull") or raw.get("picUrl")),
        "pricing": {
            "price": price,
            "original_price": number(raw.get("priceYuanDouble")),
            # Always yuan: the row's `priceCurrency` names the visitor's own
            # currency ("TWD" from Taiwan) while the amount stays CNY.
            "currency": "CNY",
            "price_hkd": number(raw.get("priceZKDoubleHKD")),
            "price_twd": number(raw.get("priceZKDoubleTWD")),
            "promotion": _label(raw.get("discntType")),
        },
        "is_free_shipping": bool_or_none(raw.get("freeShipping")),
        "is_area_limited": bool_or_none(raw.get("areaLimit")),
        "selling_points": text_list([v for _, v in sorted(as_dict(raw.get("sellPointMap")).items())]),
        "category": {"id": _id(raw.get("backCatId")), "root_id": _id(raw.get("backCatIdL1"))},
        "shop": {"id": _id(raw.get("shopId")), "name": clean(raw.get("shopName")),
                 "link": refs.shop_id_link(_id(raw.get("shopId"))),
                 "description_rating": _score(raw.get("descriptionMatchScore"))},
        "review_tags": [{"id": _id(tag.get("id")), "name": clean(tag.get("tagWord")),
                         "count": to_int(tag.get("count"))}
                        for tag in map(as_dict, as_list(raw.get("commentTagDOList")))],
        "favorites_count": None,
        "feedback_count": None,
    }


def parse_shop_products(html):
    """A shop's page on the visitor site -> {shop_id, shop_name, total_count,
    products}: its first 60 products and how many the site lists in all (0
    and an empty list for a shop it lists none of)."""
    http = page(html, "shop-pc")
    shop = as_dict(next(iter(as_list(g(http, "shopListModuleResponse", "shopList", default=None))), None))
    if not shop.get("shopId"):
        raise NotThePage("no shop in the page")
    rows = as_list(g(http, "itemListModuleResponse", "itemList", default=None))
    return {
        "shop_id": _id(shop.get("shopId")),
        "shop_name": clean(shop.get("shopName")),
        "total_count": to_int(g(http, "itemListModuleResponse", "page", "totalCount", default=None)) or 0,
        "products": [product_row(raw) for raw in rows if as_dict(raw).get("itemIdStr")],
    }


def parse_search(html):
    """The public keyword-search page -> products, facets, breadcrumbs and total."""
    http = page(html, "taglist-pc")
    listing = as_dict(http.get("itemListModuleResponse"))
    rows = as_list(listing.get("itemList"))
    navigator = as_dict(http.get("navigatorModuleResponse"))
    properties = []
    for prop in map(as_dict, as_list(navigator.get("propertyList"))):
        properties.append({
            "id": _id(prop.get("propertyId")),
            "name": clean(prop.get("propertyName")),
            "values": [{"id": _id(value.get("valueId")), "name": clean(value.get("valueName"))}
                       for value in map(as_dict, as_list(prop.get("valueList")))],
        })
    return {
        "total_count": to_int(g(listing, "page", "totalCount", default=None)) or 0,
        "products": [product_row(raw) for raw in rows if as_dict(raw).get("itemIdStr")],
        "brands": [{"id": _id(brand.get("brandId")), "name": clean(brand.get("brandName")),
                    "product_count": to_int(brand.get("count"))}
                   for brand in map(as_dict, as_list(navigator.get("brandList")))],
        "properties": properties,
        "category_path": category_path(http),
    }


def category_path(http):
    """The category crumbs of a product or search page, root first: [{id, name}]."""
    path = []
    for crumb in as_list(g(http, "breadcrumbModuleResponse", "breadcrumbList", default=None)):
        match = _CATEGORY_HREF_RE.search(as_dict(crumb).get("href") or "")
        if match:
            path.append({"id": match.group(1), "name": clean(crumb.get("name"))})
    return path


def _seller(raw):
    """The shop block of a product page."""
    raw = as_dict(raw)
    ratings = {}
    for score in map(as_dict, as_list(raw.get("evaluates"))):
        key = SELLER_RATING_NAMES.get(score.get("type"))
        if key:
            ratings[key] = _score(score.get("score"))
    shop_id = _id(raw.get("shopId"))
    return {
        "id": shop_id,
        "name": clean(raw.get("shopName")),
        "link": refs.shop_id_link(shop_id),
        "logo": _link(raw.get("shopIcon")),
        "seller_id": _id(raw.get("userId")),
        "is_tmall": raw.get("sellerType") == TMALL_SELLER if raw.get("sellerType") else None,
        "credit_level": to_int(raw.get("creditLevel")),
        "opened_at": _utc(raw.get("starts")),
        "product_count": to_int(raw.get("allItemCount")),
        "new_product_count": to_int(raw.get("newItemCount")),
        "ratings": {"description": None, "service": None, "shipping": None, "overall": None, **ratings},
    }


def _reviews(raw):
    reviews = []
    for review in map(as_dict, as_list(as_dict(raw).get("rateList"))):
        text = multiline(review.get("content"))
        if text:
            reviews.append({"rating": number(review.get("commentScore")), "text": text,
                            "variant": clean(review.get("skuInfo")),
                            "user_name": _name(review.get("userName")),
                            "posted_at": _utc(review.get("dateTime"))})
    return reviews


def _review_summary(text):
    """(short title, review count, review tags) from the sentence the Chinese
    product page sums its reviews up in; (None, None, []) for a page without
    it. A count the site rounds ("8000+") is returned as its floor."""
    text = clean(text) or ""
    name = _SHORT_NAME_RE.search(text)
    short = clean(name.group(1)) if name else None
    if short and short.endswith(_ELLIPSIS):
        short = None                                        # the cut title again, not a name
    count = _REVIEW_COUNT_RE.search(text)
    total = None
    if count:
        figure = count.group(1).rstrip("+")
        # rounded: 1.13 * 10000 is 11299.999… as a float, and to_int() cuts
        total = round((scaled_number(figure[:-1]) or 0) * 10000) if figure[-1] in "万萬" else scaled_number(figure)
    tags = [{"name": clean(word), "count": to_int(number_)} for number_, word in _REVIEW_TAG_RE.findall(text)]
    return short, to_int(total), tags


def description_images(description_html):
    """The pictures of a product's description HTML, in order, without the
    1-pixel section anchors (`<img class="desc_anchor" src="…/spaceball.gif">`)."""
    return text_list([_link(src) for src in _IMG_SRC_RE.findall(description_html or "")
                      if _SPACER not in src])


def parse_product_page(html):
    """One product page of the visitor site (Chinese or English) -> the
    fields that page carries. The Chinese page cuts the title after 10
    characters (`is_title_cut`) and carries the first review and the review
    summary; the English page carries the full title (in English where the
    site has a translation, else as the seller wrote it), the description
    and a second picture. merge_product() joins the two."""
    http = page(html, "pdp-pc")
    normal = as_dict(http.get("normalItemResponse"))
    item = as_dict(normal.get("item"))
    if normal.get("itemExist") is False or not item:
        raise NotThePage("no product in the page")
    title = clean(item.get("title"))
    is_cut = bool(title) and title.endswith(_ELLIPSIS)
    description_html = item.get("itemDesc") or normal.get("itemDesc") or ""
    price = as_dict(normal.get("itemPrice"))
    rate = as_dict(normal.get("rate"))
    short_title, review_count, review_tags = _review_summary(g(http, "metaModuleResponse", "description", default=None))
    return {
        "item_id": _id(item.get("itemId")),
        "short_title": short_title,
        "review_count": review_count,
        "review_tags": review_tags,
        "title": title[:-len(_ELLIPSIS)].rstrip() if is_cut else title,
        "is_title_cut": is_cut,
        "images": text_list([_link(image) for image in as_list(item.get("images"))]),
        "description": html_to_text(description_html) if description_html else None,
        "description_images": description_images(description_html),
        "pricing": {
            "price": number(price.get("promotionPrice")),
            "original_price": number(price.get("originalPrice")),
            "currency": "CNY",
            "has_price_range": bool_or_none(price.get("hasRangePrice")),
        },
        "is_free_shipping": bool_or_none(normal.get("freeShipping")),
        "is_area_limited": bool_or_none(normal.get("areaLimit")),
        "location": clean(item.get("location")),
        "category": {"id": _id(item.get("categoryId")), "root_id": _id(item.get("rootCategoryId")),
                     "path": category_path(http)},
        "payment_methods": text_list([as_dict(p).get("name") for p in as_list(g(normal, "itemTrade", "paymentList", default=None))]),
        "reviews": _reviews(rate),
        "has_more_reviews": bool_or_none(rate.get("hasNextPage")),
        "shop": _seller(normal.get("seller")),
    }


def merge_product(product_id, chinese, english=None):
    """The product as /tmall/products/details answers it, from the Chinese
    page's fields and (when it could be read) the English page's.

    From the English page: the full title, the description and a second
    picture. From the Chinese page: everything else (the short title, the
    review count and tags its summary sentence gives, the category names,
    the ships-from city, the payment methods, the first review, the shop
    with its three scores; the English page adds the shop's overall score).
    Where one page lacks a value the other's is used. `favorites_count` and
    `feedback_count` are the counter's (api.py fills them)."""
    english = english or {}

    def pick(key, first=chinese, second=english):
        value = first.get(key)
        return value if value not in (None, [], "") else second.get(key)

    full = english if english.get("title") and not english.get("is_title_cut") else chinese
    item_id = chinese.get("item_id") or english.get("item_id")
    pricing = dict(chinese.get("pricing") or english.get("pricing") or {})
    category = dict(chinese.get("category") or english.get("category") or {})
    # each page shows one picture, and not always the same one
    images = list(dict.fromkeys((chinese.get("images") or []) + (english.get("images") or [])))
    shop = chinese.get("shop") or english.get("shop")
    if shop:
        other = as_dict(as_dict(english.get("shop")).get("ratings"))
        shop = {**shop, "ratings": {key: value if value is not None else other.get(key)
                                    for key, value in shop["ratings"].items()}}
    return {
        "id": product_id,
        "item_id": item_id,
        "title": full.get("title"),
        "is_title_complete": bool(full.get("title")) and not full.get("is_title_cut"),
        "short_title": pick("short_title"),
        "link": refs.product_link(product_id),
        "tmall_link": refs.tmall_link(item_id),
        "image": next(iter(images), None),
        "images": images,
        "description": pick("description", english, chinese),
        "description_images": pick("description_images", english, chinese) or [],
        "pricing": {"price": pricing.get("price"), "original_price": pricing.get("original_price"),
                    "currency": pricing.get("currency") or "CNY",
                    "has_price_range": pricing.get("has_price_range")},
        "is_free_shipping": pick("is_free_shipping"),
        "is_area_limited": pick("is_area_limited"),
        "location": pick("location"),
        "category": {"id": category.get("id"), "root_id": category.get("root_id"),
                     "path": category.get("path") or []},
        "payment_methods": pick("payment_methods") or [],
        "favorites_count": None,
        "feedback_count": None,
        "review_count": pick("review_count"),
        "review_tags": pick("review_tags") or [],
        "reviews": pick("reviews") or [],
        "has_more_reviews": pick("has_more_reviews"),
        "shop": shop,
    }


# ---- products/suggestions -----------------------------------------------------

def parse_suggestions(payload):
    """The suggestion service's answer -> [{suggestion}], in the site's
    order: keywords and the names of Tmall shops."""
    seen, suggestions = set(), []
    for row in as_list(as_dict(payload).get("result")):
        text = clean(row[0] if isinstance(row, list) and row else row if isinstance(row, str) else None)
        if text and text not in seen:
            seen.add(text)
            suggestions.append({"suggestion": text})
    return suggestions
