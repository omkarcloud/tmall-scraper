"""Offline tests for the Tmall transport: what each kind of answer becomes,
and which exit each call rides."""
import pytest

from tmall import fetch
from tmall.test_parsers import raw, read, read_gbk

GBK = {"content-type": "text/html;charset=GBK"}
XIAOMI = "https://xiaomi.world.tmall.com/shop/view_shop.htm"


class Answer:
    def __init__(self, status=200, text="", headers=None, url="", content=None):
        self.status_code, self.text, self.headers, self.url, self.content = status, text, headers or {}, url, content

    def json(self):
        import json
        return json.loads(self.text)


def shop_answer(name, url):
    body = raw(name)
    return Answer(200, body.decode("utf-8", "replace"), GBK, url, body)


# ---- the charset --------------------------------------------------------------

def test_a_shop_page_is_read_as_gbk_whatever_its_meta_says():
    answer = shop_answer("shop_home_new_xiaomi.html", XIAOMI)
    assert '<meta charSet="utf-8"' in answer.text            # the page's own claim
    assert "小米官方旗舰店" in fetch.page_text(answer) and "小米官方旗舰店" not in answer.text


def test_page_text_without_a_charset_or_without_bytes():
    assert fetch.page_text(Answer(200, "x", {"content-type": "text/html"}, content="é".encode())) == "é"
    assert fetch.page_text(Answer(200, "é", {"content-type": "text/html; charset=utf-8"}, content="é".encode())) == "é"
    assert fetch.page_text(Answer(200, "as text")) == "as text"
    assert fetch.page_text(Answer(200, "", {"content-type": "text/html; charset=no-such"}, content=b"ok")) == "ok"


# ---- a shop's home page -------------------------------------------------------

def test_a_shop_home_page_is_returned_with_the_link_it_ended_on():
    url, html = fetch.check_shop_home(shop_answer("shop_home_new_xiaomi.html", XIAOMI), "shop xiaomi")
    assert url == XIAOMI and html == read_gbk("shop_home_new_xiaomi.html")
    url, html = fetch.check_shop_home(shop_answer("shop_home_classic_apple.html.gz", "https://apple.world.tmall.com/"),
                                      "shop apple")
    assert "shop_config" in html


def test_an_unknown_shop_is_not_found():
    answer = shop_answer("shop_not_found.html", "https://store.taobao.com/shop/noshop.htm")
    with pytest.raises(fetch.TmallNotFound, match="shop zzzz not found"):
        fetch.check_shop_home(answer, "shop zzzz")


def test_a_taobao_shop_is_not_found_and_says_why():
    answer = shop_answer("shop_home_taobao_shop.html.gz", "https://shop63978904.world.taobao.com/")
    with pytest.raises(fetch.TmallNotFound, match="Taobao shop, not a Tmall shop"):
        fetch.check_shop_home(answer, "shop 63978904")


def test_the_sign_in_page_in_place_of_a_shop_is_a_block():
    body = raw("blocked_sign_in.html")
    with pytest.raises(fetch.TmallBlocked):
        fetch.check_shop_home(Answer(200, body.decode(), GBK, XIAOMI, body), "shop xiaomi")
    with pytest.raises(fetch.TmallBlocked):                 # the header alone
        fetch.check_shop_home(Answer(200, "x", {"bxpunish": "1"}, XIAOMI, b"x"), "shop xiaomi")
    login = "https://login.taobao.com/member/login.jhtml?redirectURL=https%3a%2f%2fxiaomi.tmall.com"
    with pytest.raises(fetch.TmallBlocked, match="sign in"):
        fetch.check_shop_home(Answer(200, "x", GBK, login, b"x"), "shop xiaomi")


@pytest.mark.parametrize("answer, error", [
    (Answer(200, "short", GBK, XIAOMI, b"<html>a 520-byte answer</html>"), fetch.TmallUpstreamError),
    (Answer(500, "oops", GBK, XIAOMI, b"oops"), fetch.TmallUpstreamError),
    (Answer(403, "", GBK, XIAOMI, b""), fetch.TmallBlocked),
    (Answer(429, "", GBK, XIAOMI, b""), fetch.TmallBlocked),
    (Answer(404, "", GBK, XIAOMI, b""), fetch.TmallNotFound),
])
def test_other_shop_answers(answer, error):
    with pytest.raises(error):
        fetch.check_shop_home(answer, "shop xiaomi")


# ---- the counter --------------------------------------------------------------

def test_the_counter_s_answer_is_returned_as_it_is():
    text = read("counter_shop_and_products.js")
    assert fetch.check_counter(Answer(200, text)) is text


def test_the_counter_s_error_page_is_retryable():
    with pytest.raises(fetch.TmallUpstreamError, match="a page, not its data"):
        fetch.check_counter(Answer(200, read("counter_error_page.html")))
    with pytest.raises(fetch.TmallBlocked):
        fetch.check_counter(Answer(403, ""))


# ---- the visitor site's pages -------------------------------------------------

def test_a_real_page_is_returned_as_it_is():
    html = read("shop_products_uniqlo.html")
    assert fetch.check_page(Answer(200, html), "the products of shop 57303596") is html


def test_the_redirect_to_the_home_page_is_not_found():
    home = "https://world.taobao.com?spm=a21wu.taglist-404-301.0&a=tmg-wormhole-n.62b6b4fe.21987.1"
    with pytest.raises(fetch.TmallNotFound, match="product X not found"):
        fetch.check_page(Answer(301, "", {"location": home}), "product X")
    with pytest.raises(fetch.TmallNotFound):
        fetch.check_page(Answer(301, read("product_not_found.html"), {"location": home}), "product X")


def test_the_sign_in_page_is_a_block():
    punish = read("blocked_sign_in.html")
    with pytest.raises(fetch.TmallBlocked):
        fetch.check_page(Answer(200, punish, {"bxpunish": "1"}), "product x")
    with pytest.raises(fetch.TmallBlocked):                 # also without the header
        fetch.check_page(Answer(200, punish), "product x")
    with pytest.raises(fetch.TmallBlocked):
        fetch.check_page(Answer(302, "", {"location": "https://login.taobao.com/member/login.jhtml?redirectURL=x"}), "x")


def test_the_english_page_s_api_error_redirect_is_retryable():
    location = "https://world.taobao.com/item/X.htm?spm=a21wu.12321156-en.apiError-302.0"
    with pytest.raises(fetch.TmallUpstreamError, match="apiError") as caught:
        fetch.check_page(Answer(302, "", {"location": location}), "product X (English page)")
    assert not isinstance(caught.value, fetch.TmallNotFound)


@pytest.mark.parametrize("answer, error", [
    (Answer(302, "", {"location": "https://my.world.taobao.com/lang/ms-my/item/x.htm"}), fetch.TmallUpstreamError),
    (Answer(200, "<html><body>maintenance</body></html>"), fetch.TmallUpstreamError),
    (Answer(500, "oops"), fetch.TmallUpstreamError),
    (Answer(429, ""), fetch.TmallBlocked),
    (Answer(403, ""), fetch.TmallBlocked),
    (Answer(404, ""), fetch.TmallNotFound),
    (Answer(400, "bad"), fetch.TmallBadRequest),
])
def test_other_page_answers(answer, error):
    with pytest.raises(error):
        fetch.check_page(answer, "page")


def test_check_echo():
    newest = read("shop_products_uniqlo_newest.html")
    fetch.check_echo(newest, "the products", "new-des")
    fetch.check_echo(newest, "the products", None)           # nothing asked, nothing checked
    with pytest.raises(fetch.TmallUpstreamError, match="without sort=sales-des"):
        fetch.check_echo(newest, "the products", "sales-des")
    with pytest.raises(fetch.TmallUpstreamError, match="without sort=new-des"):
        fetch.check_echo(read("shop_products_uniqlo.html"), "the products", "new-des")    # the query was dropped


def test_blocks_are_retryable_and_missing_records_are_not():
    assert issubclass(fetch.TmallBlocked, fetch.TmallUpstreamError)
    assert not issubclass(fetch.TmallNotFound, fetch.TmallUpstreamError)
    assert not issubclass(fetch.TmallBadRequest, fetch.TmallUpstreamError)


def test_headers_leave_the_browser_s_own_headers_to_the_session():
    for name in ("user-agent", "accept-language", "accept-encoding", "cookie", "sec-ch-ua"):
        assert name not in fetch.PAGE_HEADERS and name not in fetch.SCRIPT_HEADERS


# ---- which exit a call rides --------------------------------------------------

@pytest.fixture
def sessions_used(monkeypatch):
    """Fake sessions that answer every call from the fixtures and note (exit, link, kwargs)."""
    used = []
    pages = {
        "/list/dianpu/": "shop_products_uniqlo_newest.html",
        "/lang/en-us/item/": "product_en_uniqlo.html",
        "/list/item/": "product_zh_uniqlo.html",
        "counter3": "counter_shop_and_products.js",
        "suggest.taobao.com": "suggest_nike.json",
    }

    class Session:
        def __init__(self, knob):
            self.knob = knob

        def get(self, url, **kwargs):
            used.append((self.knob, url, kwargs))
            if "tmall.com" in url or "shop" in url.split("/")[2]:
                return shop_answer("shop_home_new_xiaomi.html", XIAOMI)
            return Answer(200, read(next(name for mark, name in pages.items() if mark in url)), url=url)

        def close(self):
            pass

    monkeypatch.setattr(fetch.config, "TMALL_EXIT", "direct")
    monkeypatch.setattr(fetch.config, "TMALL_ASIA_EXIT", "tw")
    monkeypatch.setattr(fetch.config, "MAX_RETRIES", 2)
    monkeypatch.setattr(fetch.config, "RETRY_BACKOFF", 0)
    monkeypatch.setattr(fetch.egress, "exit_session", lambda knob, **kw: Session(knob))
    for local in (fetch._shops, fetch._local, fetch._asia):
        fetch._drop_session(local)
    yield used
    for local in (fetch._shops, fetch._local, fetch._asia):
        fetch._drop_session(local)


def test_a_shop_home_follows_its_redirects_on_the_main_exit(sessions_used):
    assert fetch.fetch_shop_home("xiaomi.tmall.com")[0] == XIAOMI
    fetch.fetch_shop_home("104736810")
    assert [(knob, url) for knob, url, _ in sessions_used] == [
        ("direct", "https://xiaomi.tmall.com/"), ("direct", "https://shop104736810.world.taobao.com/")]
    assert all(kwargs["allow_redirects"] is True for _, _, kwargs in sessions_used)
    assert sessions_used[0][2]["headers"] is fetch.PAGE_HEADERS


def test_the_shop_session_is_its_own(sessions_used):
    fetch.fetch_shop_home("xiaomi.tmall.com")
    fetch.fetch_product("X")
    assert fetch._shops.session is not fetch._local.session   # the cookies of a shop page stay off the other calls


def test_the_english_page_and_a_sorted_list_ride_the_asian_exit(sessions_used):
    fetch.fetch_product("X", english=True)
    fetch.fetch_product("X")
    fetch.fetch_shop_products("57303596", "new-des")
    assert [(knob, url) for knob, url, _ in sessions_used] == [
        ("tw", "https://world.taobao.com/lang/en-us/item/X.htm"),
        ("direct", "https://www.taobao.com/list/item/X.htm"),
        ("tw", "https://www.taobao.com/list/dianpu/57303596.htm?sort=new-des")]
    assert all(kwargs["allow_redirects"] is False for _, _, kwargs in sessions_used)


def test_a_list_that_dropped_its_sort_is_retried_then_refused(sessions_used):
    # the fixture echoes sort=new-des, never sales-des
    with pytest.raises(fetch.TmallUpstreamError, match="without sort=sales-des"):
        fetch.fetch_shop_products("57303596", "sales-des")
    assert len(sessions_used) == 2                           # one retry, on a fresh session


def test_the_counter_call_keeps_its_commas_and_its_limit(sessions_used, monkeypatch):
    monkeypatch.setattr(fetch.config, "TMALL_COUNTER_KEYS", 4)
    text = fetch.fetch_counts(["ICCP_1_5", "ICE_3_feedcount-5", "SCCP_2_1", "SM_368_dsr-2"])
    assert text.startswith("jsonp1(")
    knob, url, kwargs = sessions_used[0]
    assert knob == "direct" and kwargs["headers"] is fetch.SCRIPT_HEADERS
    assert url == ("https://count.taobao.com/counter3?keys=ICCP_1_5,ICE_3_feedcount-5,SCCP_2_1,SM_368_dsr-2"
                   "&callback=jsonp1")
    with pytest.raises(ValueError, match="4 keys a call"):
        fetch.fetch_counts(["a"] * 5)


def test_the_suggestions_ask_for_the_tmall_list(sessions_used):
    payload = fetch.fetch_suggestions("nike")
    assert payload["result"][0][0] == "nike男鞋"
    knob, url, kwargs = sessions_used[0]
    assert knob == "direct" and url == "https://suggest.taobao.com/sug"
    assert kwargs["params"] == {"code": "utf-8", "k": "1", "area": "b2c", "q": "nike"}
