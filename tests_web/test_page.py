"""The built page in a real browser: what a visitor sees and can do. Needs web/dist (npm run build) and playwright."""
import csv
import functools
import http.server
import io
import threading
from pathlib import Path
from urllib.parse import quote

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
DIST = Path(__file__).resolve().parents[1] / "web" / "dist"
pytestmark = pytest.mark.skipif(not (DIST / "index.html").exists(), reason="web/dist is not built")


class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def handle(self):
        try:
            super().handle()
        except ConnectionError:
            pass


@pytest.fixture(scope="module")
def site():
    s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=str(DIST)))
    threading.Thread(target=s.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{s.server_port}/"
    s.shutdown()


@pytest.fixture(scope="module")
def browser():
    with sync_api.sync_playwright() as p:
        b = p.chromium.launch(args=["--use-gl=angle", "--use-angle=swiftshader", "--enable-webgl", "--ignore-gpu-blocklist"])
        yield b
        b.close()


@pytest.fixture()
def page(browser, site, request):
    width = getattr(request, "param", 1280)
    c = browser.new_context(viewport={"width": width, "height": 800}, is_mobile=width < 500, has_touch=width < 500)
    c.route("**/onemap.gov.sg/**", lambda r: r.abort())  # the page must work when the base map is out of reach
    pg, bad = c.new_page(), []
    pg.on("pageerror", lambda e: bad.append(str(e)))
    pg.on("console", lambda m: bad.append(m.text) if m.type == "error" and "onemap" not in m.location.get("url", "") else None)
    yield pg
    assert bad == []
    c.close()


def ask(page, site, question):
    page.goto(f"{site}#q={quote(question)}")
    page.wait_for_selector("#answer .big")
    return page.inner_text("#answer .big")


def test_the_first_visit_shows_an_answer(page, site):
    page.goto(site)
    page.wait_for_selector("#answer .big")
    assert page.input_value("#question") and page.locator("#result .bar").count() > 5
    assert page.locator("#examples button").count() == 6


def test_typing_a_question(page, site):
    page.goto(site)
    page.wait_for_selector("#answer .big")
    page.fill("#question", "how many hotel parcels are in Orchard?")
    page.press("#question", "Enter")
    page.wait_for_function("document.querySelector('#answer .big')?.innerText?.includes('hotel')")
    assert "in Orchard" in page.inner_text("#answer .big") and "#q=how%20many" in page.url


def test_every_example_has_an_answer(page, site):
    page.goto(site)
    page.wait_for_selector("#answer .big")
    for b in page.locator("#examples button").all():
        q = b.get_attribute("title")
        b.click()
        page.wait_for_function("q => document.querySelector('#question').value === q && document.querySelector('#result').children.length", arg=q)
        assert "cannot" not in page.inner_text("#answer") and not page.locator("#answer .note").count(), q


def test_a_wrong_reading_can_be_changed(page, site):
    ask(page, site, "how much residential land is there in Novena in ha")
    assert "in Novena" in page.inner_text("#answer .big") and "Novena (planning area)" in page.inner_text("#reading summary")
    page.click("#reading summary")
    page.fill("#reading input[aria-label=Where]", "Novena (station)")
    page.locator("#reading input[aria-label=Where]").dispatch_event("change")
    page.wait_for_function("document.querySelector('#answer .big')?.innerText?.includes('Novena station')")
    assert "within 400 m of Novena station" in page.inner_text("#answer .big") and "#x=" in page.url
    page.fill("#reading input[aria-label='Distance in metres']", "800")
    page.locator("#reading input[aria-label='Distance in metres']").dispatch_event("change")
    page.wait_for_function("document.querySelector('#answer .big')?.innerText?.includes('800 m')")
    page.reload()  # the changed query is in the address
    page.wait_for_selector("#answer .big")
    assert "within 800 m of Novena station" in page.inner_text("#answer .big")


def test_it_says_no_and_why(page, site):
    assert ask(page, site, "what is the price of land in Bedok?") == "I cannot answer that."
    assert "Out of scope" in page.inner_text("#answer .note") and page.locator("#reading").is_hidden() and not page.inner_text("#result")


def test_words_that_were_not_used_are_named(page, site):
    ask(page, site, "casino sites in Tampines")
    assert "casino" in page.inner_text("#answer .note")


def test_the_evidence_and_the_table(page, site):
    ask(page, site, "which planning area has the most Business 2 land?")
    page.click("#how summary")
    assert "GROUP BY planning_area ORDER BY area_m2 DESC" in page.inner_text("#how pre")
    with page.expect_download() as d:
        page.click("text=Download table")
    rows = list(csv.reader(io.StringIO(Path(d.value.path()).read_text(encoding="utf-8-sig"))))
    assert rows[0] == ["planning_area", "parcels", "area_m2"] and rows[1][0] == "WESTERN ISLANDS" and len(rows) > 10


def test_a_name_in_the_address_is_text_not_code(page, site):
    page.goto(f"{site}#q={quote('<img src=x onerror=window.bad=1> parks in Bedok')}")
    page.wait_for_selector("#answer .big")
    assert page.evaluate("window.bad") is None and page.locator("#answer img").count() == 0


@pytest.mark.parametrize("bad", ["#x=%7Bnonsense", "#x=%7B%22op%22%3A%22list%22%7D", "#brief=NOWHERE", "#q="])
def test_a_broken_link_still_opens_the_page(page, site, bad):
    page.goto(site + bad)
    page.wait_for_selector("#answer .big")


def test_the_brief_of_every_planning_area(page, site):
    page.goto(f"{site}#brief=PUNGGOL")
    page.wait_for_selector("#brief h2")
    assert page.inner_text("#brief h2") == "Punggol at a glance" and page.locator("#brief .bar").count() == 12
    names = page.eval_on_selector_all("#brief select option", "o => o.map(x => x.value)")
    assert len(names) == 55
    for n in ("NORTH-EASTERN ISLANDS", "DOWNTOWN CORE", "STRAITS VIEW"):  # no homes at all, many uses, very small
        page.select_option("#brief select", n)
        page.wait_for_function("n => document.querySelector('#brief select').value === n && location.hash.includes(encodeURIComponent(n))", arg=n)
        assert "NaN" not in page.inner_text("#brief") and "Infinity" not in page.inner_text("#brief")


def test_going_back(page, site):
    page.goto(site)
    page.wait_for_selector("#answer .big")
    first = page.inner_text("#answer .big")
    page.click("#examples button >> nth=2")
    page.wait_for_function("t => document.querySelector('#answer .big')?.innerText !== t", arg=first)
    page.click("text=How good is it?")
    page.wait_for_selector("#tests table")
    page.go_back()
    page.go_back()
    page.wait_for_function("t => document.querySelector('#answer .big')?.innerText === t", arg=first)


@pytest.mark.parametrize("page", [360], indirect=True)
def test_a_phone(page, site):
    for h in ("#q=" + quote("20 largest white sites in Singapore"), "#brief=BEDOK", "#tests"):
        page.goto(site + h)
        page.reload()
        page.wait_for_selector("#answer .big, #brief h2, #tests h2")
        assert not page.evaluate("document.documentElement.scrollWidth > innerWidth"), h
    page.goto(site + "#q=" + quote("parks in Bedok"))
    page.wait_for_selector("#answer .big")
    small = page.eval_on_selector_all("button, input:not([type=checkbox]), select, summary", "e => e.filter(x => x.offsetParent && x.getBoundingClientRect().height < 24).map(x => x.outerHTML.slice(0, 80))")
    assert small == []
