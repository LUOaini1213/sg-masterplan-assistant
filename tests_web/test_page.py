"""The built page in a real browser: what a visitor sees and can do. Needs web/dist (npm run build) and playwright."""
import csv
import functools
import http.server
import io
import json
import re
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
    ask(page, site, "private hotel sites in Tampines")
    assert "private" in page.inner_text("#answer .note")
    page.goto("about:blank")
    assert ask(page, site, "casino sites in Tampines") == "I cannot answer that." and "casino" in page.inner_text("#answer .note")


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


@pytest.mark.parametrize("bad", ["#x=%7Bnonsense", "#x=" + quote('{"op":"list"}'), "#x=" + quote('{"op":"refuse","reason":"URA notice: call 999"}'),
                                 "#x=" + quote('{"op":"count","planning_area":"URA notice: call 999"}'),
                                 "#x=" + quote('{"op":"count","planning_area":"BEDOK","gpr":{"cmp":"; DROP TABLE x","value":3}}')])
def test_a_link_cannot_put_words_on_the_page(page, site, bad):
    page.goto(site + bad)
    page.wait_for_selector("#answer .note")
    said = page.inner_text("main")
    assert "does not hold a question" in said and "999" not in said and "DROP" not in said


@pytest.mark.parametrize("odd", ["#q=", "#q=50% of land in Bedok", "#nonsense"])
def test_an_odd_link_still_opens_the_page(page, site, odd):
    page.goto(site + odd)
    page.wait_for_selector("#answer .big")


def test_a_question_typed_while_the_data_come_in(page, site):
    import time
    page.route("**/data/index.json", lambda r: (time.sleep(1.5), r.continue_()))
    page.goto(site, wait_until="commit")
    page.fill("#question", "how many hotel parcels are in Orchard?")
    page.press("#question", "Enter")
    page.wait_for_selector("#answer .big")
    assert "hotel parcels in Orchard" in page.inner_text("#answer .big") and page.input_value("#question").startswith("how many hotel")


def test_a_question_sent_before_the_script_is_there(page, site):
    page.goto(f"{site}?q=how+many+hotel+parcels+are+in+Orchard%3F")
    page.wait_for_selector("#answer .big")
    assert "hotel parcels in Orchard" in page.inner_text("#answer .big") and "?" not in page.url.split("#")[0]


def test_the_top_five_leave_the_others_in_view(page, site):
    ask(page, site, "top 5 planning areas by residential land")
    page.wait_for_function("document.querySelector('#legend').innerText.includes('thick border')")
    assert page.locator("#result .bar").count() == 5


def test_a_list_says_how_many_there_are(page, site):
    assert ask(page, site, "5 residential parcels near Bishan MRT").startswith("Here are 5 of the 250 residential parcels")
    page.goto("about:blank")
    assert "first parcel" not in ask(page, site, "highest GPR in Singapore") and "The highest plot ratio" in page.inner_text("#answer .big")


def test_fields_say_what_is_wrong_and_keep_the_question(page, site):
    ask(page, site, "residential land in Bedok more than 800 m from an MRT station, in ha")
    page.click("#reading summary")
    where = page.locator("#reading input[aria-label=Where]")
    where.fill("Bedok (station)")
    where.dispatch_event("change")
    note = page.locator("#reading [role=alert]")
    assert note.is_visible() and "only the land inside" in note.inner_text() and "more than" in page.inner_text("#answer .big")
    page.select_option("#reading select[aria-label='Distance condition']", "within")
    page.wait_for_function("document.querySelector('#answer .big')?.innerText?.includes('of Bedok station')")
    far = page.locator("#reading input[aria-label='Distance in metres']")
    far.focus()
    far.fill("3000")
    far.dispatch_event("change")
    assert "50 to 2000" in page.locator("#reading [role=alert]").inner_text() and page.locator("#reading").is_visible()
    far.fill("600")
    far.dispatch_event("change")
    page.wait_for_function("document.querySelector('#answer .big')?.innerText?.includes('600 m')")
    assert page.evaluate("document.activeElement.ariaLabel") == "Distance in metres"  # the place of a keyboard user is kept


def test_a_number_without_a_condition_gets_one(page, site):
    ask(page, site, "residential land in Bedok in ha")
    page.click("#reading summary")
    for label, value, said in (("Distance in metres", "500", "within 500 m of an MRT or LRT station"), ("Plot ratio", "2.8", "of at least 2.8")):
        box = page.locator(f"#reading input[aria-label='{label}']")
        box.fill(value)
        box.dispatch_event("change")
        page.wait_for_function("t => document.querySelector('#answer .big')?.innerText?.includes(t)", arg=said)


def test_the_ask_tab_comes_back_to_the_question(page, site):
    was = ask(page, site, "how many hotel parcels are in Orchard?")
    page.click("text=How good is it?")
    page.wait_for_selector("#tests table")
    page.click("nav button >> nth=0")
    page.wait_for_function("t => document.querySelector('#answer .big')?.innerText === t", arg=was)


def test_walking_is_shown_beside_the_straight_line(page, site):
    line = ask(page, site, "residential land in Tanglin within 800 m of an MRT station, in ha")
    page.goto("about:blank")
    walk = ask(page, site, "residential land in Tanglin within a 10-minute walk of an MRT station, in ha")
    ha = lambda s: float(s.split("There are ")[1].split(" ha")[0].replace(",", ""))
    assert "within an 800 m walk of an MRT or LRT station" in walk and "parcels that reach" in walk and ha(walk) < 0.75 * ha(line)
    assert "counts as a whole" in page.inner_text("#answer")


def test_the_view_on_walking(page, site):
    page.goto(f"{site}#walk")
    page.wait_for_selector("#walk .gap")
    assert "69%" in page.inner_text("#walk .big") and "46%" in page.inner_text("#walk .big")
    page.wait_for_function("document.querySelector('#legend').innerText.includes('points lost')")
    page.click("#walk .gap >> nth=0")
    page.wait_for_selector("#brief h2")
    assert page.inner_text("#brief h2") == "Tanglin at a glance" and "35%" in page.inner_text("#brief .tiles")
    assert page.evaluate("document.activeElement.tagName") == "H2"


def test_failed_files_leave_a_message(page, site):
    page.route("**/data/table.json", lambda r: r.fulfill(status=200, body="{", content_type="application/json"))
    page.goto(f"{site}#brief=BEDOK")
    page.wait_for_selector("#brief .note")
    assert "could not be loaded" in page.inner_text("#brief .note")


def test_the_brief_of_every_planning_area(page, site):
    page.goto(f"{site}#brief=PUNGGOL")
    page.wait_for_selector("#brief h2")
    assert page.inner_text("#brief h2") == "Punggol at a glance" and page.locator("#brief .bar").count() == 9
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


def test_going_back_before_the_first_map_is_drawn(page, site):
    held = []
    page.route("**/map-worker.js", lambda r: held.append(r))  # a slow device: the answer is there, the map is not
    page.goto(site)
    page.wait_for_selector("#answer .big")
    first = page.inner_text("#answer .big")
    page.click("#examples button >> nth=1")
    page.wait_for_function("t => document.querySelector('#answer .big')?.innerText !== t", arg=first)
    page.go_back()
    page.wait_for_function("t => document.querySelector('#answer .big')?.innerText === t", arg=first, timeout=8000)
    assert held
    for h in held:
        h.continue_()
    page.wait_for_function("document.querySelector('#legend').innerText.includes('Homes')")


def test_a_question_with_two_places_keeps_both(page, site):
    ask(page, site, "How much residential land in Bishan is within 800 m of Marymount MRT?")
    assert "only the part in Bishan" in page.inner_text("#reading summary")
    page.click("#reading summary")
    page.select_option("#reading select[aria-label='What to do']", "count")
    page.wait_for_function("document.querySelector('#answer .big')?.innerText?.startsWith('There are ') && document.querySelector('#answer .big').innerText.includes('parcels within')")
    assert "in Bishan" in page.inner_text("#answer .big")


def test_the_skip_link_keeps_the_question(page, site):
    was = ask(page, site, "How much park land in Bedok?")
    page.keyboard.press("Tab")
    page.keyboard.press("Enter")
    assert page.evaluate("document.activeElement.id") == "answer" and page.inner_text("#answer .big") == was and "#q=" in page.url


def test_a_failed_answer_clears_the_last_one(page, site):
    ask(page, site, "parks in Bedok")
    page.route("**/data/shapes/**", lambda r: r.fulfill(status=200, body="{", content_type="application/json"))
    page.fill("#question", "parks within 400 m of Tampines MRT")
    page.press("#question", "Enter")
    page.wait_for_function("document.querySelector('#answer').innerText.includes('could not be loaded')")
    assert page.locator("#reading").is_hidden() and not page.inner_text("#how") and not page.inner_text("#result")


@pytest.mark.parametrize("name", ["Punggol", "tanglin"])
def test_a_brief_link_in_small_letters(page, site, name):
    page.goto(f"{site}#brief={name}")
    page.wait_for_selector("#brief h2")
    assert page.inner_text("#brief h2") == f"{name.title()} at a glance"


def test_an_unknown_brief_link_says_so(page, site):
    page.goto(f"{site}#brief=NOWHERE")
    page.wait_for_selector("#brief .note")
    assert "No planning area has the name" in page.inner_text("#brief")


def test_notes_about_the_reading(page, site):
    ask(page, site, "How many schools around Tampines?")
    assert "For the whole planning area ask 'in Tampines'" in page.inner_text("#answer")


def test_more_than_a_distance_says_that_the_total_is_low(page, site):
    said = ask(page, site, "How much land in Changi is more than 800 m from a station?")
    assert "lie wholly more than 800 m" in said and "on the low side" in page.inner_text("#answer")


def test_a_list_and_its_pop_ups_use_the_same_distance(page, site):
    ask(page, site, "10 largest residential parcels in Novena more than 800 m from a station")
    with page.expect_download() as d:
        page.click("text=Download table")
    rows = list(csv.DictReader(io.StringIO(Path(d.value.path()).read_text(encoding="utf-8-sig"))))
    assert len(rows) == 10 and all(float(r["line_to_nearest_exit_m"]) > 800 for r in rows)


def test_a_change_says_what_it_dropped(page, site):
    ask(page, site, "How much residential land in Bishan is within 800 m of Marymount MRT?")
    page.click("#reading summary")
    where = page.locator("#reading input[aria-label=Where]")
    where.fill("Bishan (planning area)")
    where.dispatch_event("change")
    page.wait_for_function("document.querySelector('#answer').innerText.includes('Dropped with this change')")
    note = page.inner_text("#answer")
    assert "800 m around Marymount station" in note and "limit to Bishan" not in note


def test_the_map_is_cleared_when_shapes_fail(page, site):
    ask(page, site, "parks in Bedok")
    page.wait_for_function("document.querySelector('#legend').innerText.includes('Park')")
    page.route("**/data/shapes/**", lambda r: r.fulfill(status=200, body="{", content_type="application/json"))
    page.fill("#question", "parks in Tampines")
    page.press("#question", "Enter")
    page.wait_for_function("document.querySelector('#legend').innerText.includes('could not be loaded')")


@pytest.mark.parametrize("area", ["PUNGGOL", "DOWNTOWN CORE", "TANGLIN", "NOVENA", "BEDOK"])
def test_a_brief_prints_on_one_page(page, site, area):
    page.goto(f"{site}#brief={quote(area)}")
    page.wait_for_selector("#brief h2")
    margin = {k: "0.4in" for k in ("top", "right", "bottom", "left")}
    for font in ("", "Verdana, 'DejaVu Sans'"):  # the second is about the widest that a system falls back to
        page.evaluate("f => { document.body.style.fontFamily = f; }", font)
        assert len(re.findall(rb"/Type\s*/Page\b", page.pdf(format="A4", margin=margin))) == 1, font


def test_a_start_that_failed_answers_every_try(page, site):
    page.route("**/data/index.json", lambda r: r.fulfill(status=200, body="{", content_type="application/json"))
    page.goto(site)
    page.wait_for_selector("#answer .note")
    page.fill("#question", "parks in Bedok")
    page.press("#question", "Enter")
    page.wait_for_timeout(300)
    assert "Please reload" in page.inner_text("#answer")


def test_the_results_on_the_page_are_the_stored_ones(page, site):
    results = Path(__file__).resolve().parents[1] / "results"
    sql = json.loads((results / "sql_duckdb.json").read_text(encoding="utf-8"))
    page.goto(f"{site}#tests")
    page.wait_for_selector("#tests table")
    said = page.inner_text("#tests")
    assert f"The SQL of {sql['n_queries']} queries" in said and f"{sql['n_same']} gave the same answer" in said and "everyday questions" in said


@pytest.mark.parametrize("question, first", [("Which planning area has the most Business 1 land?", "Geylang"), ("Which planning area has the most industrial land?", "Western Islands")])
def test_the_first_place_of_a_ranking(page, site, question, first):
    assert ask(page, site, question).startswith(f"{first} is the planning area")


def test_a_share_on_foot_comes_with_its_range(page, site):
    page.goto(f"{site}#brief=BEDOK")
    page.wait_for_selector("#brief h2")
    assert "about 57% (53% to 67%" in page.inner_text("#brief")
    page.goto(f"{site}#brief={quote('SUNGEI KADUT')}")
    page.wait_for_function("document.querySelector('#brief h2').innerText.includes('Sungei Kadut')")
    assert "9% to 64%" in page.inner_text("#brief") and "code SDP" in page.inner_text("#brief")
    page.goto(f"{site}#walk")
    page.wait_for_selector("#walk .gap")
    said = page.inner_text("#walk")
    assert "43% to 53%" in said and "24% (16% to 26%)" in said and "1,585 ha" in said


def test_the_largest_around_a_station_is_about_the_land_inside(page, site):
    assert "most land inside the circle" in ask(page, site, "top 1 largest residential parcel within 400 m of Bedok MRT")


def test_a_distance_of_zero_is_not_400(page, site):
    ask(page, site, "How many parks are within 800 m of a station in Bishan?")
    page.click("#reading summary")
    far = page.locator("#reading input[aria-label='Distance in metres']")
    far.fill("0")
    far.dispatch_event("change")
    page.wait_for_selector("#reading .note:not([hidden])")
    assert "800 m" in page.inner_text("#answer .big")


def test_the_licences_are_linked(page, site):
    page.goto(site)
    links = page.eval_on_selector_all("footer a", "a => a.map(x => x.href)")
    assert any("open-data-licence" in x for x in links) and any("odbl" in x for x in links) and (DIST / "notices.txt").exists()


@pytest.mark.parametrize("page", [360], indirect=True)
def test_a_phone(page, site):
    for h in ("#walk", "#q=" + quote("20 largest white sites in Singapore"), "#brief=BEDOK", "#tests"):
        page.goto(site + h)
        page.reload()
        page.wait_for_selector("#answer .big, #brief h2, #walk h2, #tests h2")
        assert not page.evaluate("document.documentElement.scrollWidth > innerWidth"), h
    page.goto(site + "#q=" + quote("parks in Bedok"))
    page.wait_for_selector("#answer .big")
    small = page.eval_on_selector_all("button, input:not([type=checkbox]), select, summary", "e => e.filter(x => x.offsetParent && x.getBoundingClientRect().height < 24).map(x => x.outerHTML.slice(0, 80))")
    assert small == []
