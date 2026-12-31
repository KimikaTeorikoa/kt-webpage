import re
import shutil
import subprocess
import tempfile
import unittest
from datetime import date
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
BASE = "https://example.test/chemistry/theory/"
PAGES = (
    "matcat/",
    "matcat/members/",
    "matcat/publications/",
    "matcat/research/",
    "matcat/contact/",
    "matcat/research/heterogeneous-catalysis-and-electrocatalysis/",
    "matcat/research/metal-nanoclusters-on-surfaces/",
    "matcat/research/exotic-matter/",
)


@unittest.skipUnless(shutil.which("hugo"), "Hugo is required to test the site")
class MatcatI18nTests(unittest.TestCase):
    def test_translations_navigation_and_shared_data(self):
        with tempfile.TemporaryDirectory() as output:
            before_build = date.today()
            subprocess.run(
                ["hugo", "--source", str(ROOT), "--baseURL", BASE, "--destination", output, "--quiet"],
                check=True, capture_output=True, text=True,
            )
            after_build = date.today()
            site = Path(output)
            home = (site / "index.html").read_text()
            updated = re.search(r'<p class="footer-updated">Last updated: <time datetime="([^"]+)">([^<]+)</time></p>', home)
            self.assertIsNotNone(updated)
            self.assertIn(date.fromisoformat(updated.group(1)), (before_build, after_build))
            updated_date = date.fromisoformat(updated.group(1))
            self.assertEqual(updated.group(2), f"{updated_date.day} {updated_date:%B %Y}")
            self.assertNotIn('class="footer-updated"', (site / "matcat/index.html").read_text())
            for path in PAGES:
                english = (site / path / "index.html").read_text()
                basque = (site / "eu" / path / "index.html").read_text()
                with self.subTest(page=path):
                    self.assertIn('<html lang="en">', english)
                    self.assertIn('<html lang="eu">', basque)
                    self.assertIn(f'href="/chemistry/theory/eu/{path}" hreflang="eu"', english)
                    self.assertIn(f'href="/chemistry/theory/{path}" hreflang="en"', basque)
                    self.assertIn('class="nav-item nav-item--language"', english)
                    self.assertIn('class="nav-item nav-item--language"', basque)
                    self.assertIn(f'{BASE}eu/matcat/research/', basque)

            en_members = (site / "matcat/members/index.html").read_text()
            eu_members = (site / "eu/matcat/members/index.html").read_text()
            self.assertIn("Elisa Jimenez-Izal", eu_members)
            self.assertEqual(en_members.count('class="member-card member-card--'), eu_members.count('class="member-card member-card--'))
            self.assertIn('href="/chemistry/theory/eu/matcat/people/jose-m-mercero/"', eu_members)
            self.assertIn('href="/chemistry/theory/eu/matcat/people/elisa-jimenez-izal/"', eu_members)
            en_pubs = (site / "matcat/publications/index.html").read_text()
            eu_pubs = (site / "eu/matcat/publications/index.html").read_text()
            self.assertGreater(en_pubs.count("data-publication-item"), 0)
            self.assertEqual(en_pubs.count("data-publication-item"), eu_pubs.count("data-publication-item"))
            self.assertIn("Iragazi argitalpenak", eu_pubs)
            self.assertIn("Aipamenak", eu_pubs)
            self.assertIn("Times cited", en_pubs)
            self.assertEqual(
                en_pubs.count("publication-entry__journal-metrics"),
                eu_pubs.count("publication-entry__journal-metrics"),
            )
            for path in PAGES[-3:]:
                english = (site / path / "index.html").read_text()
                basque = (site / "eu" / path / "index.html").read_text()
                self.assertIn("Hautatutako argitalpenak", basque)
                self.assertEqual(
                    set(re.findall(r'https://doi.org/[^" ]+', english)),
                    set(re.findall(r'https://doi.org/[^" ]+', basque)),
                )
                self.assertIn('class="research-publication-entry"', basque)

            profile_path = "matcat/people/jose-m-mercero/index.html"
            en_profile = (site / profile_path).read_text()
            eu_profile = (site / "eu" / profile_path).read_text()
            self.assertIn('hreflang="eu" lang="eu">Eu</a>', en_profile)
            self.assertIn('hreflang="en" lang="en">Eng</a>', eu_profile)
            self.assertIn('class="nav-item nav-item--language"', en_profile)
            self.assertIn('class="nav-item nav-item--language"', eu_profile)
            css_files = list((site / "css").glob("site.*.css"))
            self.assertEqual(len(css_files), 1)
            self.assertRegex(css_files[0].read_text(), r"\.nav-item--language>a\{[^}]*text-decoration:underline")
            self.assertIn("MatCat-KT taldeko zuzendarikidea", eu_profile)
            self.assertIn("Metal-nanokatalizatzaileen diseinu teorikoa", eu_profile)
            self.assertIn("Funtzioen integrazioa eta optimizazioa", eu_profile)
            self.assertIn("Argitalpen guztiak", eu_profile)
            self.assertIn("Abian dauden tesiak", eu_profile)
            self.assertIn("Ramon Bergua", eu_profile)
            self.assertIn("txema.png", eu_profile)
            self.assertIn("jm.mercero", eu_profile)
            self.assertGreater(en_profile.count("data-member-publication "), 0)
            self.assertEqual(en_profile.count("data-member-publication "), eu_profile.count("data-member-publication "))
            self.assertEqual(
                set(re.findall(r'https://doi.org/[^" ]+', en_profile)),
                set(re.findall(r'https://doi.org/[^" ]+', eu_profile)),
            )
            profiles = (
                ("people/jesus-m-ugalde/", "KT laborategiko zuzendaria", "Kimika kuantikoak"),
                ("matcat/people/elisa-jimenez-izal/", "MatCat-KT taldeko zuzendarikidea", "katalisi heterogeneoan"),
                ("isom/people/elixabete-rezabal/", "ISoM-KT taldeko zuzendaria", "Irakasle titularra"),
            )
            for path, role, content in profiles:
                with self.subTest(profile=path):
                    english = (site / path / "index.html").read_text()
                    basque = (site / "eu" / path / "index.html").read_text()
                    self.assertIn(f'href="/chemistry/theory/eu/{path}" hreflang="eu" lang="eu">Eu</a>', english)
                    self.assertIn(f'href="/chemistry/theory/{path}" hreflang="en" lang="en">Eng</a>', basque)
                    self.assertIn('class="nav-item nav-item--language"', english)
                    self.assertIn('class="nav-item nav-item--language"', basque)
                    self.assertIn(role, basque)
                    self.assertIn(content, basque)
                    self.assertIn("Argitalpenak", basque)
                    en_dois = set(re.findall(r'https://doi.org/[^" ]+', english))
                    self.assertTrue(en_dois)
                    self.assertEqual(en_dois, set(re.findall(r'https://doi.org/[^" ]+', basque)))
                    self.assertEqual(english.count('class="publication-entry"'), basque.count('class="publication-entry"'))
                    self.assertIn("ISoM-KT" if "elixabete" in path else "EHU", basque)


if __name__ == "__main__":
    unittest.main()
