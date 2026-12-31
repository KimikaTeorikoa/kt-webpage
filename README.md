# Donostia Kimika Teorikoa — Hugo site

This repository contains the Hugo prototype/site for the Donostia Kimika Teorikoa (KT) research groups.

Building the site requires Hugo 0.169.0 or later.

## How research groups are defined

Each group is a Hugo section under `content/<group>/`. The main source of truth for a group is its landing page:

```
content/<group>/_index.md
```

This file contains the group metadata, research lines and optional resources. The generator script reads this file and creates the per-research-line pages, the research index page and the resources page automatically.

### Minimal example: `content/biokt/_index.md`

```yaml
---
title: "Bio-KT Group"
hide_hero: true
home_title: "Welcome to the Bio-KT Group"
weight: 3
header:
  variant: "subgroup"
  menu: "biokt"
  accent: "biokt"
  brand_name: "Bio-KT Group"
  brand_note: "Euskal Herriko Unibertsitatea & DIPC"
  brand_url: "/biokt/"
research_group_card:
  key: "biokt"
  label: "Bio-KT"
  logo: "/images/groups/biokt.png"
  summary: "Electronic structure and modelling strategies aimed at biologically relevant molecules, processes and interactions"
  leadership_label: "co-led by"
  leaders:
    - page: "/people/xabier-lopez"
      name: "Xabier Lopez"
    - page: "/people/david-de-sancho"
      name: "David de Sancho"
research_intro: false
research_lines:
  - slug: "protein-metal-interactions"
    eyebrow: "Protein Metal Interactions"
    title: "Quantum mechanics of protein-metal interactions"
    summary: "Aluminum is the third most abundant element..."
    dois:
      - "10.1039/d3cp03179a"
resources:
  title: "Software and Data Repositories"
  items:
    - name: MasterMSM
      summary: "Code for building master equation (Markov state) models of molecular kinetics."
      link: "https://github.com/daviddesancho/MasterMSM"
---

Bio-KT Group operates within the Donostia Kimika Teorikoa Laboratory...
```

### Key front-matter fields

| Field | Purpose |
|-------|---------|
| `header` | Navigation header: `menu`, `accent`, `brand_name`, `brand_url`. |
| `research_group_card` | Group card shown on the research-groups overview page. |
| `research_lines` | List of research lines. Each line becomes a page under `content/<group>/research/<slug>/`. |
| `research_intro` | Optional intro text above the grid; `false` suppresses it. |
| `resources` | Optional software/data list. Creates a `Resources` menu item and a page at `/resources/`. |

### Canonical content sources

Keep each kind of information in one place:

- A group is defined by `content/<group>/_index.md`. Its `research_group_card`
  supplies the public group label and logo to templates and maintenance scripts.
- A person is defined by `content/people/<person>.md`. Set `groups` with group
  keys such as `matcat` or `polkt`; labels are derived automatically.
- Published articles live in `data/publications/years/<year>.yaml`, while
  submissions live in `data/publications/submitted.yaml`.
- News, gallery, seminars and theses use their respective `content/news/` or
  `data/` sources. Do not create backups or templates under `content/`, because
  Hugo publishes every content file.

Add a published article from its DOI with:

```bash
python3 scripts/add_publication.py
```

The helper checks the DOI in OpenAlex and uses its open-access status. If
OpenAlex cannot provide a status, it asks you to enter one manually. Authors
matching group members are shown in bold; recognized author-name variants are
listed in `data/publication_member_authors.yaml`.

To update a preprint or submitted publication after publication:

```bash
~/MyTools/publish_preprint
```

Enter all or part of the title, then select a matching unpublished work. The
search ignores case and accents and includes preprints in yearly files and
entries in `data/publications/submitted.yaml`. Alternatively, pass the existing
ID directly to the wrapper or run `python3 scripts/publish_preprint.py` from
the repository. Enter `0` to cancel the title search.

The helper preserves the ID, authors, groups, tags and existing metadata. After
the repository URL, enter the published DOI to retrieve the journal, year,
volume, issue and pages or article number from Crossref. It asks for missing
metadata and displays a preview before saving. If lookup fails, no changes are
saved; retry when Crossref is available. If there is no DOI, leave it blank and
enter the publication details and required article URL manually. The previous preprint URL (or DOI)
is offered as a separate repository link, displayed next to the citation with
the repository name when recognized. If the year changes, the entry moves
to the corresponding yearly file. OpenAlex supplies the open-access status for
a DOI when available; otherwise, set or retain it manually. Also
review existing citation metrics manually: they may describe the preprint rather
than the published article. Journal metrics are shown when the journal and year match the registry;
automatic citation lookup requires a DOI. A published submission is moved to
the yearly file, with group keys derived from its existing group tags.

When adding a group, use its `_index.md` as the only source for its key, label,
logo, leaders, research lines and contact data. Navigation and scripts derive
the public label from that definition.

Create a standard internal group interactively:

```bash
python3 scripts/add_group.py
```

The command can also be scripted:

```bash
python3 scripts/add_group.py --slug new-kt --label New-KT --title "New-KT Group"
```

It creates the group landing page, members, publications, research and contact
pages, plus its local navigation. The landing page and its subsections are
configured to use that menu. Add the requested logo beneath `static/` and run
`make validate`. The global menus and home constellation pick up the new group
automatically.

## Generating research pages

The main generator script is:

```bash
scripts/generate_research_pages.py
```

### Basic usage

Generate pages for a single group:

```bash
python3 scripts/generate_research_pages.py -g biokt
```

Regenerate everything for a group, overwriting existing pages and persisting short excerpts:

```bash
python3 scripts/generate_research_pages.py -g biokt --force --update-index --excerpt-words 4
```

Run the generator for every group that has `research_lines` or `resources`:

```bash
python3 scripts/generate_research_pages.py --all-groups --update-index --force --excerpt-words 4
```

### Common options

| Option | Meaning |
|--------|---------|
| `-g, --group <name>` | Group to process (e.g. `biokt`, `isom`, `polkt`). |
| `--all-groups` | Process every group in `content/`. |
| `--dry-run` | Preview changes without writing files. |
| `--force` | Overwrite existing research-line pages and index pages. |
| `--update-index` | Write `card_excerpt` and `card_tone` back into `content/<group>/_index.md`. |
| `--excerpt-words <n>` | Number of words used for the grid card excerpt (default: 4). |
| `--slug <slug>` | Process only one research line. |

### What the script creates

For each group it creates/updates:

- `content/<group>/research/<slug>/_index.md` — one page per research line.
- `content/<group>/research/_index.md` — the research index page (like MatCat's).
- `content/<group>/resources/_index.md` — if a `resources:` section exists.
- `data/navigation/<group>.yaml` — adds a `Resources` menu item if needed.

### MatCat English and Basque pages

MatCat has English pages at `/matcat/` and Basque translations at
`/eu/matcat/`. Translated content lives alongside the English files as
`*.eu.md`; keep corresponding research-line slugs and links in sync when
editing them. The language switch links corresponding translated pages.
Publication records, selected research-line publications, contacts and member
data are shared with the English site. Basque profile translations are stored
alongside the English profiles in `content/people/*.eu.md`; keep translated
projects and teaching in sync with their English counterparts. Untranslated
profiles remain in English.
Interface translations used by these pages live in `i18n/en.yaml` and
`i18n/eu.yaml`. Other groups have not yet been translated.

## TOC images for research lines

The generator tries to populate a TOC image for each publication:

1. It queries the Crossref API for each DOI listed under a research line.
2. If Crossref advertises an image link, it downloads it.
3. If not, it tries to resolve the DOI landing page and looks for `og:image`, `twitter:image`, `image_src` or other heuristic image hints.
4. Downloaded images are saved to:

   ```
   static/images/publications/toc/<safe-doi>.<ext>
   ```

Many publishers block programmatic access (HTTP 403/404), so automatic downloads often fail. If you already have a TOC image, place it in the directory above and run:

```bash
python3 scripts/attach_found_toc_images.py
```

This script scans the existing images in `static/images/publications/toc/` and attaches them to the matching publication entries by DOI. It preserves any manually added `toc_image` fields.

## Adding submitted publications

Use the interactive helper to add a publication that has been submitted but does not yet have publication metadata:

```bash
python3 scripts/add_submitted_publication.py
```

Enter an optional DOI first. The helper looks it up through Crossref and DataCite, then offers the retrieved title and author list as editable defaults. It also suggests the archive/source and year when available; review these fields, select research-group tags, and confirm the entry. DOI resolver URLs and `doi:` prefixes are accepted. A supplied DOI links the title and is included with a BibTeX entry; citations show the source and year (for example, `ChemRxiv, 2026`) instead of the submission date when that metadata is available.

The script compares author names with profile `publication_names`, assigns exact matches automatically, and asks whether to associate unmatched authors with a team member. The saved profile IDs determine which profiles display the entry; group tags also make the submission appear on that group's publications page, but not in the site-wide publications directory. Review the preview and confirm before writing.

To provide a non-default date:

```bash
python3 scripts/add_submitted_publication.py --date 2026-09-29
```

Group tags can be passed directly as well:

```bash
python3 scripts/add_submitted_publication.py --tags MatCat-KT
```

Build and deploy the site to publish the updated profile pages.

## Updating selected research publications

To replace one DOI selected for a research line:

```bash
python3 scripts/update_research_publication.py
```

The helper asks for the group, research line, current selected publication and replacement DOI. It validates the DOI, prevents selecting the same DOI twice in one line, and automatically regenerates the selected research-line page. Use `--no-regenerate` only when regeneration should be done separately. The equivalent MyTools wrappers are `update_research_pub` and `update_selected`; use `--group matcat` to skip the group selection.

To regenerate research-line pages interactively:

```bash
generate_research_pages
```

It asks for the group and line (or all lines). Command-line options remain available, for example `generate_research_pages --group matcat --slug polymers --force`.

When you later add the published article with `scripts/add_publication.py`, the script checks for submitted entries with the same normalized title. It shows the submitted and published authors and asks before removing each possible match; the default is to keep the submitted entry for manual review.

In TX1 profiles, **All Publications** provides year and best-quartile filters
and descending citation sorting by OpenAlex, Scopus, or Web of Science.
Publications without a count for the selected source appear after those with
counts, including zero. Submitted works use their submission year and have no
quartile or citation count in this view. Filtered or sorted results are numbered
from one; restoring the default view restores the original numbering.

## Testing Scopus API access

To check whether Scopus Search API access is available from the current network:

```bash
python3 scripts/test_scopus_api.py
```

The script makes a read-only query for a known DOI and prompts for the Elsevier
API key without echoing or saving it. A successful response includes the DOI's
Scopus cited-by count. An HTTP 401/403 may indicate an invalid key, missing API
entitlement, or an unrecognized institutional network; HTTP 429 indicates a
quota or request-rate limit. Run it from the university network or VPN when
checking institutional access. Never put the key in this repository or share it.

## Updating citation counts

`scripts/update_citation_metrics.py` checks linked publications and refreshes
only counts that are due: every 7 days for publications aged 0–4 years,
every 14 days for those aged 5–14 years, every 21 days for those aged 15–29
years, and once per calendar month for those aged 30 years or more. Age is
the current calendar year minus the publication year. OpenAlex, Scopus and WoS
check dates are stored separately.
The command is a dry run unless `--write` is supplied. Every run records its
start, results/errors and exit status in
`~/LANA/Web/LOGs/citation-update.log`; logs rotate daily and retain
30 days. Use `--log-file` to choose another path.
Each run also logs the earliest eligible check for OpenAlex and Scopus, based
on the saved per-publication dates. A value of zero means at least one linked
publication is already due. These are eligibility dates, not guaranteed cron
execution dates: weekends, sleep and errors can delay updates.
Dry-run results are not used in the countdown.
Changes to citation counts for Jose M. Mercero's publications are also logged
with source, DOI, title and old and new counts. Matches use the author's
`publication_names` in `content/people/jose-m-mercero.md` and `profile_ids`;
`None` means no previous count. Dry-run changes are explicitly labelled and
are not saved. Cron's `--log-file` determines where these messages are written.

For a one-DOI pilot that calls both APIs but does not write data:

```bash
python3 scripts/update_citation_metrics.py --force --limit 1
```

Add `--write` to save the successful result for that DOI. The updater reads the
Scopus key from the macOS login Keychain item whose service is
`kt-hugoblox-prototype-scopus-api`; create a **Generic Password** item with
that service name and the new key as its password. Alternatively,
`--scopus-key-file /absolute/path/to/key` reads a private, user-owned file
outside the repository (permissions `600`). This file contains the key in
plaintext and is less secure than the Keychain; protect it from backups and
other exposure. The updater never prompts for or writes the key. Run Scopus
updates while connected to a network that has institutional access, and keep
the Mac awake; Keychain access also requires the login Keychain to be unlocked.

To run the due checks on weekdays at 13:00 local time, add a crontab entry,
replacing both paths with the actual repository and Python executable paths:

```cron
0 13 * * 1-5 cd "/absolute/path/to/repository" && "/absolute/path/to/python3" scripts/update_citation_metrics.py --write --quiet --scopus-key-file "/absolute/path/to/key"
```

Cron does not run while the Mac is asleep. On the next weekday run, the updater
will catch up records whose source-specific check dates are overdue. The job
updates the local sidecar only; review and publish those changes through the
normal Git workflow.

### Web of Science citations

The updater supports the **Web of Science Starter API** with a plan that returns
times cited. The Free Trial plan does not include them. It searches each DOI in
the Core Collection and stores an exact match's count, date and record link;
ambiguous or missing results are reported, not treated as zero. WoS uses the
same age-based schedule described above, independently of OpenAlex and Scopus.
The default `--source both` still selects only OpenAlex and Scopus.
For a manually verified match, `wos_uid` in the metrics sidecar pins the WoS
record for subsequent refreshes, including records without a DOI.
Set `citation_updates_excluded: true` on a publication to exclude its DOI
from automatic citation updates from all sources; existing counts are retained.
WoS updates also skip preprints from arXiv, bioRxiv, medRxiv and ChemRxiv.

Store the key locally without displaying it:

```bash
python3 scripts/store_wos_key.py
```

The script writes `~/LANA/Web/wos-api.key` with permissions `600`, refuses to
overwrite an existing key and does not put it in Git. It is plaintext: protect
it from backups, cloud synchronization and unauthorized access. Alternatively, create a macOS
Keychain Generic Password with service `kt-hugoblox-prototype-wos-api`.
Never share the key or commit it to the repository.

Test one DOI without writing:

```bash
python3 scripts/update_citation_metrics.py --source wos --force --limit 1 --wos-key-file "$HOME/LANA/Web/wos-api.key"
```

After confirming access and results, add `--write` to store successful
counts. To check for due WoS updates daily, add the following to the existing
crontab, using the actual absolute
paths and leaving other jobs intact:

```cron
30 9 * * * cd "/absolute/path/to/repository" && "/absolute/path/to/python3" scripts/update_citation_metrics.py --source wos --write --quiet --wos-key-file "/absolute/path/to/wos-api.key"
```

The script stops on authentication, quota, server, network or missing-entitlement
errors and retains successful results. Runs are locked to avoid overlapping
sidecar writes. A 404 or unmatched DOI is reported and retried on the next
scheduled run, including daily retries for records without a match. The daily
cron check refreshes only records due under the age-based schedule. The old
`--wos-thursday-schedule` option remains accepted for existing cron jobs,
but no longer selects a Thursday cycle. The Mac must be awake for cron to run;
the job does not publish or commit changes automatically.
Each WoS run ends with a log summary of DOIs whose citation counts changed,
including newly retrieved counts (`None` indicates no previous value).
The summary covers successful results only; any errors are reported separately.

## Local preview and deploy

A `Makefile` is provided for common tasks. Configure the variables in a local
`.env` file or supply them on the make command line. Command-line values take
precedence over `.env`.

### Variables

| Variable | Example | Purpose |
|----------|---------|---------|
| `PROD_BASEURL` | `https://www.ehu.eus/chemistry/theory/` | Base URL used for the production build. |
| `SFTP_USER` | `scwtcg` | SFTP username. |
| `SFTP_HOST` | `alweb.ehu.eus` | SFTP server host. |
| `REMOTE_PATH` | `/users/scwtcg/public_html` | Destination directory on the server. |

### Makefile targets

```bash
# Local development server
make serve

# Validate data and produce the production build (uses PROD_BASEURL)
make validate

# Deploy the public/ folder via SFTP using lftp
make deploy

# Remove the generated public/ folder
make clean
```

### Example: deploy after migration preparation

```bash
# 1. Validate and build for production
make validate

# 2. Only after WordPress is backed up, moved to /old/, and the document root
#    has been confirmed, deploy using your configured SFTP authentication
make deploy
```

### Local `.env` file

Create a `.env` file in the repository root (it is already ignored by git):

```bash
PROD_BASEURL=https://www.ehu.eus/chemistry/theory/
SFTP_USER=scwtcg
SFTP_HOST=alweb.ehu.eus
REMOTE_PATH=/users/scwtcg/public_html
```

`make build` requires `PROD_BASEURL`; deployment also requires `SFTP_USER`,
`SFTP_HOST`, and `REMOTE_PATH`. `make serve` does not require these settings.

The production path is being prepared for the migration from the `new/`
prototype directory to the public site root. Do not run `make deploy` until
the document root is confirmed and WordPress has been backed up and moved out
of the document root as described in [HOWTO-WEB-Migration.md](./HOWTO-WEB-Migration.md).

After the migration prerequisites are complete, run:

```bash
make validate
make deploy
```

> **Security note:** never commit `.env` or any file containing passwords. The repository already ignores `.env`.

## Adding gallery photos

Add one or more local images to an event with:

```bash
python3 scripts/add_gallery.py "Group dinner (17.09.2026)" photos/*.jpg
```

The command also accepts directories, copies the images into
`static/images/gallery/`, updates `data/gallery.yaml`, reuses an event with
the same title, and sorts events from newest to oldest using the last date
found in each title. Use `--dry-run` to preview the operation.

## Adding news

Create a news post interactively:

```bash
python3 scripts/add_news.py
```

Enter a date (`DD.MM.YYYY`, or press Enter to use today's date), title, and
whether the news item has a banner photo (default: no). If yes, enter its image
path. The script then asks if the article has additional photos (default: no);
if yes, enter the number of photos and each image path. If any photos were
provided, choose whether to add them to the photo gallery (default: no).
Finish by entering the Markdown text, ending with a single `.` on its own line.
After creating the item, the script can optionally run Git checks and
`make validate`; if they pass, it offers to commit only the files created by
that run. The default is not to run the checks or create a commit.
The script creates a dated post under `content/news/` and copies any media into
`static/images/news/`. If you opt in, it also copies the provided photos to
`static/images/gallery/` and creates a gallery event. News posts are shown
newest first on `/news/`; the home-page ticker also includes upcoming seminars
and recent news. The local `make serve` target
includes future-dated news so scheduled items can be previewed; normal
production builds still publish them
on their date. For a banner, edit its `banner_scale` front-matter value to
control its width on the news article page (percentage, 1–100; default: 100).
Use `--dry-run` to walk through the prompts without writing files, or
`--help` to see the available option.

## Adding seminars

Add an upcoming seminar with:

```bash
python3 scripts/add_seminar.py
```

Enter its date (`DD.MM.YYYY`), time, optional place, talk title and speaker.
Upcoming seminars accumulate under `next.entries` in `data/seminars.yaml`
(shown as "Next seminars", each with an `iso` date). Every time the script
runs it moves the seminars whose date has passed to the past-seminar archive;
`python3 scripts/add_seminar.py --archive-only` does only that. Use
`--dry-run` to preview a change.
After updating the seminar data, the script can optionally run Git checks and
`make validate`; if they pass, it offers to commit the seminar data file. The
default is not to run the checks or create a commit.

After saving, the script also offers to validate and publish only the home and
seminars pages via SCP. This replaces both remote pages with the current local
versions, including any other local changes reflected on them. It requires the
build and SFTP settings in `.env` and SSH access to the server. Publication is
optional and is never performed during a dry run. To publish existing seminar
data without adding another entry, run `python3 scripts/add_seminar.py
--publish-only`; the script still asks for confirmation.

The site also classifies seminars by date at build time: a seminar is "next"
until its day is over, then it appears as the latest/past seminar. Because the
site is static, that switch happens on the next `make build`/deploy, so deploy
again (or schedule a daily deploy) after a seminar date passes. Past seminars
remain in the seminar archive but no longer appear in the home-page ticker. Do not run
`scripts/import_seminars.py`: it was a one-time import and is disabled to
protect the seminar data.

## Adding a thesis

Add a thesis interactively with:

```bash
python3 scripts/add_thesis.py
```

Enter its defense date (`DD.MM.YYYY`), title, author, supervisor(s) separated
by commas, and choose a local PDF, an external PDF URL, or no PDF. Local PDFs
are copied into `static/files/theses/`; external URLs are stored directly.
The entry is added to `data/theses.yaml`. The
thesis list sorts by the full defense date when available, falling back to
year for older records, from newest to oldest. Entries are numbered
automatically in descending order: the newest thesis appears first with the
highest number, and the oldest appears last with number 1. Use `--dry-run` to
preview without copying or writing. The `~/MyTools/add_thesis` wrapper runs
the same script. Supervised theses also appear on matching people profiles,
using the profile name and its `publication_names` aliases.

Current theses are stored in the relevant member's front matter instead of the
defended-thesis catalog. Add them under `theses_in_progress` in
`content/people/<member>.md`:

```yaml
theses_in_progress:
  - author: "Student name"
    title: "Thesis title"
    start_year: 2025
```

The tx1 profile displays these under **Supervised theses → In Progress**.

## Typical workflow

1. Add or edit `content/<group>/_index.md` with research lines and/or resources.
2. Run the generator:
   ```bash
   python3 scripts/generate_research_pages.py -g <group> --update-index --force --excerpt-words 4
   ```
3. Optionally attach TOC images:
   ```bash
   python3 scripts/attach_found_toc_images.py
   ```
4. Preview locally:
   ```bash
   make serve
   ```
5. Build and deploy:
   ```bash
   make validate
   make deploy
   ```

## Validation

Run the following before deploying manually edited YAML or generated content:

```bash
make validate
```

It validates every data YAML file, verifies person and publication group keys,
builds the production site, and rejects generated localhost links.

## Header themes

Two header layouts are available:

- `default`: the current multi-band header.
- `classic`: a compact one-row header with the KT logo and subgroup logo on the
  left, and the navigation on the right. The footer is unchanged.

Switch theme and build the site:

```bash
scripts/change_theme.sh classic
scripts/change_theme.sh default
```

Running `change_theme` without an argument opens an interactive selection. The
same command is available from any directory through:

```bash
~/MyTools/change_theme classic
```

---

## Legacy prototype notes

This folder started as a Hugo-based migration scaffold focused on structure first.

- Content already lives in Hugo-friendly files under `content/`
- subgroup landing pages are modeled as sections, which maps well to HugoBlox landing pages
- navigation is externalized in `data/navigation/`
- header behavior is isolated in reusable partials
