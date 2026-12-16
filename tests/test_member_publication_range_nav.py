import shutil
import subprocess
import tempfile
import unittest
from html.parser import HTMLParser
from pathlib import Path


class NavigationParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.section = None
        self.label = ""
        self.links = {}
        self.active_tag = None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "section":
            self.section = attrs["id"]
            self.links[self.section] = []
        if tag == "span":
            self.label = ""
            self.active_tag = tag
        if tag == "a":
            self.links[self.section].append([self.label, attrs["href"], ""])
            self.active_tag = tag

    def handle_endtag(self, tag):
        if tag == self.active_tag:
            self.active_tag = None

    def handle_data(self, data):
        if self.active_tag == "span":
            self.label += data
        if self.active_tag == "a":
            self.links[self.section][-1][2] += data


@unittest.skipUnless(shutil.which("hugo"), "Hugo is required to test the template")
class MemberPublicationRangeNavTests(unittest.TestCase):
    def test_links_follow_relative_periods_and_single_range_has_no_navigation(self):
        root = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as directory:
            site = Path(directory)
            (site / "layouts" / "partials").mkdir(parents=True)
            (site / "hugo.toml").write_text('baseURL = "https://example.test/"\n', encoding="utf-8")
            shutil.copy(root / "layouts" / "partials" / "member-publication-range-nav.html",
                        site / "layouts" / "partials")
            (site / "layouts" / "index.html").write_text(
                '{{ $ranges := slice (dict "id" "old" "start" 1997 "label" "1997–2006") '
                '(dict "id" "middle" "start" 2007 "label" "2007–2016") '
                '(dict "id" "new" "start" 2017 "label" "2017–") }}'
                '<section id="latest">{{ partial "member-publication-range-nav.html" (dict "ranges" $ranges) }}</section>'
                '<section id="middle">{{ partial "member-publication-range-nav.html" (dict "ranges" $ranges "current" (index $ranges 1)) }}</section>'
                '<section id="single">{{ partial "member-publication-range-nav.html" (dict "ranges" (slice (index $ranges 0)) "current" (index $ranges 0)) }}</section>',
                encoding="utf-8",
            )
            subprocess.run(["hugo", "--source", str(site), "--quiet"], check=True, capture_output=True)
            parser = NavigationParser()
            parser.feed((site / "public" / "index.html").read_text(encoding="utf-8"))
        self.assertEqual(parser.links["latest"], [
            ["Publication periods:", "#new", "2017–"],
            ["Publication periods:", "#middle", "2007–2016"],
            ["Publication periods:", "#old", "1997–2006"],
        ])
        self.assertEqual(parser.links["middle"], [
            ["Previous:", "#old", "1997–2006"],
            ["Later:", "#new", "2017–"],
        ])
        self.assertEqual(parser.links["single"], [])


@unittest.skipUnless(shutil.which("node"), "Node.js is required to test the filters")
class MemberPublicationFilterTests(unittest.TestCase):
    def test_filter_and_citation_sorting(self):
        root = Path(__file__).resolve().parents[1]
        template = (root / "layouts" / "partials" / "member-publications-block.html").read_text()
        script = template.split("<script>", 1)[1].split("</script>", 1)[0]
        harness = r"""
const vm = require('node:vm');
const assert = require('node:assert/strict');
function control(value) {
  return {value, addEventListener(event, callback) { this.change = callback; }};
}
function item(name, year, quartile, counts, originalNumber) {
  return {
    name, dataset: {year}, hidden: false,
    number: {textContent: originalNumber},
    querySelector(selector) {
      if (selector === '.publication-entry__number') return this.number;
      if (selector === '[data-publication-best-quartile]') {
        return quartile ? {dataset: {publicationBestQuartile: quartile}} : null;
      }
      const source = selector.match(/^\[data-citation-source="(.*)"\]$/)?.[1];
      return Object.hasOwn(counts, source) ? {dataset: {citationCount: counts[source]}} : null;
    }
  };
}
const original = [
  item('submitted', '2026', '', {}, '4.'),
  item('a', '2025', 'Q1', {openalex: 0, scopus: 8, wos: 2}, '3.'),
  item('b', '2025', 'Q2', {openalex: 7, scopus: 0, wos: 9}, '2.'),
  item('c', '2024', 'Q1', {openalex: 2, wos: 2}, '1.')
];
let ordered = [...original];
const list = {
  querySelectorAll: () => ordered,
  appendChild(entry) { ordered = ordered.filter(item => item !== entry); ordered.push(entry); }
};
const year = control('all'), quartile = control('all'), sort = control('default');
const empty = {hidden: true};
const selectors = {
  '[data-member-publication-list]': list, '[data-member-year-filter]': year,
  '[data-member-quartile-filter]': quartile, '[data-member-sort]': sort,
  '[data-member-publications-empty]': empty
};
const root = {
  matches: () => true, querySelector: selector => selectors[selector],
  querySelectorAll: () => [], addEventListener: () => {}
};
vm.runInNewContext(require('node:fs').readFileSync(0, 'utf8'), {
  document: {currentScript: {previousElementSibling: root}}
});
const names = () => ordered.map(entry => entry.name).join(',');
for (const [source, expected] of [
  ['openalex', 'b,c,a,submitted'], ['scopus', 'a,b,submitted,c'],
  ['wos', 'b,a,c,submitted']
]) {
  sort.value = source; sort.change();
  assert.equal(names(), expected);
  assert.deepEqual(ordered.map(entry => entry.number.textContent), ['1.', '2.', '3.', '4.']);
}
sort.value = 'default'; sort.change();
assert.equal(names(), 'submitted,a,b,c');
assert.deepEqual(ordered.map(entry => entry.number.textContent), ['4.', '3.', '2.', '1.']);
year.value = '2025'; quartile.value = 'Q1'; year.change();
assert.deepEqual(ordered.filter(entry => !entry.hidden).map(entry => entry.name), ['a']);
assert.equal(ordered.find(entry => entry.name === 'a').number.textContent, '1.');
quartile.value = 'Q4'; quartile.change();
assert.equal(empty.hidden, false);
year.value = 'all'; quartile.value = 'all'; quartile.change();
assert.equal(empty.hidden, true);
assert.equal(ordered.filter(entry => !entry.hidden).length, 4);
assert.deepEqual(ordered.map(entry => entry.number.textContent), ['4.', '3.', '2.', '1.']);
"""
        result = subprocess.run(["node", "-e", harness], input=script, text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
    unittest.main()
