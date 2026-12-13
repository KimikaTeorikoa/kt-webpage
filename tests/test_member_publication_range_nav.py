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


if __name__ == "__main__":
    unittest.main()
