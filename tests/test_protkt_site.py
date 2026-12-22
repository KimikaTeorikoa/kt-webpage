import shutil
import subprocess
import tempfile
import unittest
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin, urlsplit


ROOT = Path(__file__).resolve().parents[1]
BASE = "https://example.test/chemistry/theory/"


class AssetsParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.urls = []
        self.links = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "img" and "src" in attrs:
            self.urls.append(attrs["src"])
        if tag == "link" and attrs.get("rel") == "stylesheet":
            self.urls.append(attrs["href"])
        if tag == "a" and "href" in attrs:
            self.links.append(attrs["href"])


@unittest.skipUnless(shutil.which("hugo"), "Hugo is required to test the site")
class ProtKtSiteTests(unittest.TestCase):
    def test_group_pages_and_assets_work_under_site_subpath(self):
        paths = [
            "protkt/", "protkt/members/", "protkt/publications/", "protkt/research/",
            "protkt/contact/", "protkt/research/substrate-recognition/",
            "protkt/research/enzyme-catalysis/", "protkt/research/enzyme-regulation/",
            "protkt/people/david-ruiz-rodas/", "biokt/people/jon-uranga/",
        ]
        with tempfile.TemporaryDirectory() as output:
            subprocess.run(
                ["hugo", "--source", str(ROOT), "--baseURL", BASE, "--destination", output, "--quiet"],
                check=True, capture_output=True, text=True,
            )
            site = Path(output)
            for path in paths:
                with self.subTest(page=path):
                    html = (site / path / "index.html").read_text()
                    self.assertIn("RYC2022-035790-I", html)
                    parser = AssetsParser()
                    parser.feed(html)
                    relevant = [
                        url for url in parser.urls
                        if "protkt.css" in url or "/images/protkt/" in url or "groups/protkt.webp" in url
                    ]
                    self.assertTrue(any("protkt.css" in url for url in relevant))
                    self.assertTrue(any("miciu-cofinanciado-aei.svg" in url for url in relevant))
                    for url in relevant:
                        resolved = urlsplit(urljoin(BASE + path, url))
                        self.assertEqual(resolved.netloc, "example.test")
                        self.assertTrue(resolved.path.startswith("/chemistry/theory/"), resolved.path)
                        self.assertTrue((site / resolved.path.removeprefix("/chemistry/theory/")).is_file(), resolved.path)

            home = AssetsParser()
            home.feed((site / "index.html").read_text())
            self.assertIn("/chemistry/theory/images/groups/protkt.webp", home.urls)
            group_home = AssetsParser()
            group_home.feed((site / "protkt/index.html").read_text())
            for slug in ("substrate-recognition", "enzyme-catalysis", "enzyme-regulation"):
                self.assertIn(f"/chemistry/theory/protkt/research/{slug}/", group_home.links)
            members = (site / "protkt/members/index.html").read_text()
            self.assertIn("David Ruiz Rodas", members)
            self.assertIn("Jon Uranga", members)
            catalysis = (site / "protkt/research/enzyme-catalysis/index.html").read_text()
            self.assertIn("9423-9432", catalysis)


if __name__ == "__main__":
    unittest.main()
