"""Tmall transport: plain curl_cffi with browser-impersonated TLS. No browser,
no token; the only cookies are the ones a shop's home page sets on its way in.

Tmall's own search, product, review and shop-list pages send a signed-out
visitor to sign in (refs.py), so every call here goes to one of the surfaces
that are open:

  * SHOP HOME      https://<slug>.tmall.com/  or  https://shop<id>.world.taobao.com/
                   The site answers with a chain of redirects (the shop's
                   world.tmall.com host, login.taobao.com/jump, pass.tmall.com/add
                   and back), each setting a cookie the next one reads, so the
                   chain is followed on a session that keeps its cookies. A
                   session that already holds them is sent straight to the page.
                   The page is GBK. It comes in two layouts (parsers.py) and
                   the same shop can answer with either.
  * COUNTER        https://count.taobao.com/counter3?keys=<key>,<key>&callback=jsonp1
                   JSONP. At most config.TMALL_COUNTER_KEYS keys a call.
  * SUGGEST        https://suggest.taobao.com/sug?code=utf-8&k=1&area=b2c&q=   (JSON)
  * SHOP PRODUCTS  https://www.taobao.com/list/dianpu/<shop id>.htm   ?sort=
  * PRODUCT        https://www.taobao.com/list/item/<id>.htm  and
                   https://world.taobao.com/lang/en-us/item/<id>.htm
                   Taobao's visitor site: server-rendered pages that carry
                   their data in `window.__ICE_APP_CONTEXT__`.

What the site answers, and what this module makes of it:

  * A shop that does not exist ends on store.taobao.com/shop/noshop.htm with
    HTTP 200: TmallNotFound. A shop id of a Taobao (not Tmall) shop stays on
    its taobao.com host: TmallNotFound as well, with a message that says so.
  * On the visitor site a record that does not exist is HTTP 301 to the home
    page, the link carrying `spm=a21wu.taglist-404-301`: TmallNotFound.
    Redirects are not followed there.
  * The visitor site's North American cache edges serve a page by its path
    alone: they drop the query string (the sort) and answer the English
    product page with HTTP 302 to the Chinese page, the link carrying
    `apiError-302`. A page whose link carries a query, and the English
    product page, therefore ride an exit the Asian edges serve
    (config.TMALL_ASIA_EXIT), and a sorted page is checked to echo its sort.
  * An address the site distrusts gets HTTP 200 with the header `bxpunish: 1`
    and a small page that sends the visitor to sign in: TmallBlocked.
  * The counter answers a call with more keys than it takes, or with a key of
    a kind it does not know, with HTTP 200 and an HTML error page:
    TmallUpstreamError (the caller keeps to the key kinds of refs.py).

Failure taxonomy (scraper_errors, mapped to HTTP by route_glue):
  TmallUpstreamError  transport failure / 5xx / an answer that is not the page  — retryable
  TmallBlocked        the sign-in page, 403 / 429                              — retryable
  TmallBadRequest     upstream 400                                             — never retried
  TmallNotFound       no such shop, no such product, 404                       — never retried
"""
import os
import re
import sys
import threading
from urllib.parse import quote

# Allow direct execution (python tmall/fetch.py): flat imports resolve
# like under the server. Idempotent when imported normally.
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import config
import egress
from scraper_errors import BadRequest, Blocked, NotFound, UpstreamError
from scraper_utils import responses, retry, sessions
from scraper_utils.pages import ice_app_context
from tmall import refs

IMPERSONATE = "chrome"
SHOP_TIMEOUT = 30        # the whole redirect chain (5 s from the server's own IP, 13 s through a proxy); the largest home page seen is 670 KB
PAGE_TIMEOUT = 15        # a visitor-site page (120 KB at most) arrives in under 3 s; an exit that hangs is given up on
COUNTER_TIMEOUT = 15
SUGGEST_TIMEOUT = 15
MAX_REDIRECTS = 12       # a shop's home page takes up to 8 hops on a session without cookies

# A page, as Chrome asks for one it navigates to (the request of a shop's
# home page, captured 2026-11-27). user-agent, the sec-ch-ua hints,
# accept-language, accept-encoding and the cookies are the session's own.
PAGE_HEADERS = {
    "accept": ("text/html,application/xhtml+xml,application/xml;q=0.9,image/jxl,image/avif,"
               "image/webp,image/apng,*/*;q=0.8,application/signed-exchange;v=b3;q=0.7"),
    "priority": "u=0, i",
    "sec-fetch-dest": "document",
    "sec-fetch-mode": "navigate",
    "sec-fetch-site": "none",
    "sec-fetch-user": "?1",
    "upgrade-insecure-requests": "1",
}
# The two services a page's script calls: the counter (JSONP) and the search
# box's suggestions.
SCRIPT_HEADERS = {
    "accept": "*/*",
    "referer": "https://www.tmall.com/",
    "sec-fetch-dest": "script",
    "sec-fetch-mode": "no-cors",
    "sec-fetch-site": "cross-site",
}

COUNTER_CALLBACK = "jsonp1"
NO_SHOP_MARK = "noshop"                              # in the link an unknown shop ends on
NOT_FOUND_MARK = "taglist-404-301"                   # in the Location of the visitor site's 301
API_ERROR_MARK = "apiError"                          # in the Location of the English page's 302
PUNISH_HEADER = "bxpunish"
PUNISH_MARKS = ("_____tmd_____", "x5secdata")        # in the body of the sign-in page
DATA_MARK = "__ICE_APP_CONTEXT__"                    # every real page of the visitor site carries it
SHOP_MARKS = ("shop_config", '"seller"')             # one of them is in each layout of a shop's home page
_CHARSET_RE = re.compile(r"charset=([\w-]+)", re.I)


class TmallUpstreamError(UpstreamError):
    """Transport failure, 5xx or an answer that is not the page — retryable."""


class TmallBlocked(TmallUpstreamError, Blocked):
    """The sign-in page in place of the page asked for, 403 / 429 — retryable."""


class TmallBadRequest(BadRequest):
    """Upstream 400 — never retried."""


class TmallNotFound(NotFound):
    """The shop or the product does not exist — never retried."""


# One session per worker thread and kind of call: a curl handle must not be
# shared across threads. `_shops` rides config.TMALL_EXIT and keeps the
# cookies a shop's home page sets (they shorten the next shop's redirect
# chain from 6 hops to 2); `_local` rides the same exit for the calls that
# carry no state (the counter, the suggestions, the visitor site's pages);
# `_asia` rides config.TMALL_ASIA_EXIT.
_shops = threading.local()
_local = threading.local()
_asia = threading.local()


def _session(local=_local):
    knob = config.TMALL_ASIA_EXIT if local is _asia else config.TMALL_EXIT
    return sessions.thread_session(local, lambda: egress.exit_session(knob, impersonate=IMPERSONATE))


def _drop_session(local=_local):
    """Close the thread's session, so a refused exit or a poisoned connection dies."""
    sessions.drop(local)


def _retrying(fn, local=_local):
    """Run fn() under the shared retry policy (TmallUpstreamError only;
    NotFound / BadRequest surface at once)."""
    return retry.run(fn, config, TmallUpstreamError, lambda e: _drop_session(local))


def _classify(resp, label):
    """Map an HTTP response to the error taxonomy; return the body text."""
    return responses.classify(resp, label, TmallNotFound, TmallBadRequest,
                              TmallBlocked, TmallUpstreamError)


def page_text(resp):
    """The body in the charset the answer's own header names (a shop's home
    page is GBK, whatever its <meta> says); UTF-8 without one."""
    content = getattr(resp, "content", None)
    if content is None:
        return resp.text
    named = _CHARSET_RE.search((resp.headers or {}).get("content-type") or "")
    charset = named.group(1).lower() if named else "utf-8"
    try:
        return content.decode("gb18030" if charset in ("gbk", "gb2312", "gb18030") else charset, "replace")
    except LookupError:
        return content.decode("utf-8", "replace")


def looks_punished(headers, text):
    """True for the page that sends a distrusted address to sign in."""
    if (headers or {}).get(PUNISH_HEADER):
        return True
    return any(mark in (text or "")[:20000] for mark in PUNISH_MARKS)


# ---- a shop's home page -------------------------------------------------------

def check_shop_home(resp, label):
    """The answer the redirect chain of a shop's home page ended on ->
    (the link it ended on, the page's HTML), or the site's error for it."""
    url = str(getattr(resp, "url", "") or "")
    if NO_SHOP_MARK in url:
        raise TmallNotFound(f"{label} not found")
    if "login." in url.split("?")[0]:
        raise TmallBlocked(f"sent to sign in for {label}")
    _classify(resp, label)
    text = page_text(resp)
    if looks_punished(resp.headers, text):
        raise TmallBlocked(f"sign-in page in place of {label}")
    if not any(mark in text for mark in SHOP_MARKS):
        raise TmallUpstreamError(f"no shop data in the answer for {label} ({len(text)} characters)")
    if not refs.shop_host(url):
        raise TmallNotFound(f"{label} is a Taobao shop, not a Tmall shop")
    return url, text


def fetch_shop_home(ref):
    """A shop's home page by its host ("xiaomi.tmall.com") or its numeric id
    -> (the link the page ended on, its HTML)."""
    url, label = refs.shop_home_url(ref), f"shop {ref.split('.')[0]}"

    def once():
        try:
            resp = _session(_shops).get(url, headers=PAGE_HEADERS, timeout=SHOP_TIMEOUT,
                                        allow_redirects=True, max_redirects=MAX_REDIRECTS)
        except Exception as e:
            raise TmallUpstreamError(f"request failed: {type(e).__name__}: {e}")
        return check_shop_home(resp, label)
    return _retrying(once, _shops)


# ---- the counter --------------------------------------------------------------

def check_counter(resp):
    """One counter answer -> its JSONP text, or the site's error for it."""
    text = _classify(resp, "counter")
    if not text.lstrip().startswith(COUNTER_CALLBACK + "("):
        raise TmallUpstreamError(f"the counter answered a page, not its data ({len(text)} characters)")
    return text


def fetch_counts(keys):
    """The counter's JSONP text for up to config.TMALL_COUNTER_KEYS keys
    (refs.item_keys, refs.shop_keys): `jsonp1({"<key>": <value>, …});`."""
    keys = list(keys)
    if len(keys) > config.TMALL_COUNTER_KEYS:
        raise ValueError(f"the counter takes {config.TMALL_COUNTER_KEYS} keys a call, not {len(keys)}")
    # a comma stays a comma: the service reads `keys=a,b`
    url = f"{refs.COUNTER}?keys={','.join(quote(key, safe='-_') for key in keys)}&callback={COUNTER_CALLBACK}"

    def once():
        try:
            resp = _session().get(url, headers=SCRIPT_HEADERS, timeout=COUNTER_TIMEOUT)
        except Exception as e:
            raise TmallUpstreamError(f"request failed: {type(e).__name__}: {e}")
        return check_counter(resp)
    return _retrying(once)


# ---- the suggestions ----------------------------------------------------------

def fetch_suggestions(query):
    """The suggestion service's JSON for a typed text, from its Tmall list:
    {"result": [[text, …], …]}."""
    def once():
        try:
            resp = _session().get(refs.SUGGEST, params={"code": "utf-8", "k": "1", "area": refs.SUGGEST_AREA,
                                                        "q": query},
                                  headers=SCRIPT_HEADERS, timeout=SUGGEST_TIMEOUT)
        except Exception as e:
            raise TmallUpstreamError(f"request failed: {type(e).__name__}: {e}")
        text = _classify(resp, "suggestions")
        try:
            payload = resp.json()
        except Exception:
            raise TmallBlocked(f"non-JSON suggestions answer: {text[:120]}")
        if not isinstance(payload, dict) or not isinstance(payload.get("result"), list):
            raise TmallUpstreamError(f"unexpected suggestions answer: {text[:120]}")
        return payload
    return _retrying(once)


# ---- the visitor site's pages -------------------------------------------------

def page_request(url, english=False):
    """The session a visitor-site page rides: the Asian exit for a link with
    a query and for the English product page, else the main exit."""
    return _asia if english or "?" in url else _local


def check_echo(text, label, sort):
    """Raise TmallUpstreamError unless the page says it applied `sort` (None =
    nothing to check). An edge that drops the query string answers the page
    in its default order, its `pageData.sort` then reading empty."""
    if not sort:
        return
    loaders = ((ice_app_context(text) or {}).get("loaderData") or {}).values()
    echoed = next(((v.get("data") or {}).get("pageData") for v in loaders if isinstance(v, dict)), None) or {}
    if echoed.get("sort") != sort:
        raise TmallUpstreamError(f"{label} came back without sort={sort} (the query was dropped)")


def check_page(resp, label):
    """One visitor-site page response -> its HTML, or the site's error for it."""
    status = resp.status_code
    if status in (301, 302, 303, 307, 308):
        location = resp.headers.get("location") or ""
        if NOT_FOUND_MARK in location:
            raise TmallNotFound(f"{label} not found")
        if API_ERROR_MARK in location:
            raise TmallUpstreamError(f"{label} was not served to this address (apiError redirect)")
        if "login." in location:
            raise TmallBlocked(f"sent to sign in for {label}")
        raise TmallUpstreamError(f"HTTP {status} to {location[:120]} for {label}")
    text = _classify(resp, label)
    if looks_punished(resp.headers, text):
        raise TmallBlocked(f"sign-in page in place of {label}")
    if DATA_MARK not in text:
        raise TmallUpstreamError(f"no page data in the answer for {label} ({len(text)} characters)")
    return text


def _get_page(url, label, english=False, sort=None):
    local = page_request(url, english)

    def once():
        try:
            resp = _session(local).get(url, headers=PAGE_HEADERS, timeout=PAGE_TIMEOUT,
                                       allow_redirects=False)
        except Exception as e:
            raise TmallUpstreamError(f"request failed: {type(e).__name__}: {e}")
        text = check_page(resp, label)
        check_echo(text, label, sort)
        return text
    return _retrying(once, local)


def fetch_shop_products(shop_id, sort=None):
    """The shop's page on the visitor site: its first 60 products and how
    many it lists in all. `sort` is a token of refs.SHOP_SORTS."""
    url = refs.shop_products_url(shop_id) + (f"?sort={quote(sort, safe='-')}" if sort else "")
    return _get_page(url, f"the products of shop {shop_id}", sort=sort)


def fetch_search(query, sort=None):
    """The public keyword-search page: its first 20 products, facets and total."""
    url = refs.search_url(query) + (f"?sort={quote(sort, safe='-')}" if sort else "")
    return _get_page(url, f"product search {query!r}", sort=sort)


def fetch_product(product_id, english=False):
    """The product's page on the visitor site, Chinese or English. The
    English page rides the Asian exit (config.TMALL_ASIA_EXIT)."""
    return _get_page(refs.product_url(product_id, english),
                     f"product {product_id}" + (" (English page)" if english else ""), english=english)
