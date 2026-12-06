"""Render the site's pages from content/*.toml into static HTML."""
import hashlib
import html
import json
import re
import sys
from datetime import date
from pathlib import Path
from string import Template

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:  # lets `python tools/build.py` import the tools package
    sys.path.insert(0, str(ROOT))

from tools.content import (  # noqa: E402
    LICENSES, PLACEHOLDER, NewsItem, OtherPub, Paper, Site, check_news, check_topics, credit_line, home_order,
    load_news, load_papers, load_site, movie_file, poster_file,
)

TEMPLATES = ROOT / "templates"
# The hero's buttons and the footer's links, in order; the CV opens from the menu bar.
CONTACTS = (("email", "Email"), ("scholar", "Google Scholar"), ("linkedin", "LinkedIn"), ("orcid", "ORCID"))
ICONS = {
    "email": '<svg viewBox="0 0 24 24" aria-hidden="true"><rect x="3" y="5" width="18" height="14" rx="2"/>'
             '<path d="m3 7 9 6 9-6"/></svg>',
    "scholar": '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M2 9.5 12 5l10 4.5L12 14z"/>'
               '<path d="M6 11.5V16c0 1.4 2.7 3 6 3s6-1.6 6-3v-4.5"/></svg>',
    "linkedin": '<svg viewBox="0 0 24 24" aria-hidden="true"><rect x="3" y="3" width="18" height="18" rx="3"/>'
                '<path d="M8 10.5V17M8 7.5v.01M12 17v-6.5M12 13.5a2.5 2.5 0 0 1 5 0V17"/></svg>',
    # A plain ID card, not ORCID's own iD logo, which its brand rules ask to keep unaltered.
    "orcid": '<svg viewBox="0 0 24 24" aria-hidden="true"><rect x="3" y="5" width="18" height="14" rx="2"/>'
             '<circle cx="9" cy="11" r="2"/><path d="M6 16c.7-1.3 1.7-2 3-2s2.3.7 3 2M15 10h3M15 13.5h2.5"/></svg>',
    # The research highlights' arrows on a phone.
    "prev": '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M14.5 6 8.5 12l6 6"/></svg>',
    "next": '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="m9.5 6 6 6-6 6"/></svg>',
}
# The font files a page may set text in: the font as a browser asks for it, and the file under assets/fonts.
FONTS = {"inter": ("16px Inter", "inter/inter-latin-wght-normal.woff2"),
         "inter italic": ("italic 16px Inter", "inter/inter-latin-wght-italic.woff2"),
         "serif": ("16px 'Source Serif 4'", "source-serif-4/source-serif-4-latin-normal.woff2"),
         "serif italic": ("italic 16px 'Source Serif 4'", "source-serif-4/source-serif-4-latin-italic.woff2")}


def esc(text: str) -> str:
    return html.escape(text, quote=True)


def _template(name: str) -> Template:
    return Template((TEMPLATES / name).read_text(encoding="utf-8"))


def _versioned(path: str) -> str:
    """A stylesheet's or script's address (from the site's root) with its file's hash. GitHub Pages lets a browser
    keep a file ten minutes, so a changed file needs a new address to arrive with the page that needs it (Tianyu saw
    the new page in the old stylesheet)."""
    data = (ROOT / path).read_bytes().replace(b"\r\n", b"\n")  # the hash of the file as committed
    return f"{path}?v={hashlib.sha256(data).hexdigest()[:8]}"


def _badge(status: str) -> str:
    return ' <span class="draft">draft</span>' if status == "draft" else ""


def _is_placeholder(value: str) -> bool:
    return value.startswith(PLACEHOLDER)


LINK = re.compile(r"\[([^\]]+)\]\((https?://[^)\s]+)\)")


def _with_links(text: str) -> str:
    """Escaped text in which [label](https://...) becomes a link."""
    return LINK.sub(lambda m: f'<a href="{m.group(2)}">{m.group(1)}</a>', esc(text))


def _text_or_placeholder(value: str) -> str:
    return f'<span class="placeholder">{esc(value)}</span>' if _is_placeholder(value) else esc(value)


def author_html(authors: list[str], me: int, equal: list[str]) -> str:
    """Comma-separated authors, Tianyu in bold, equal contributors marked with a dagger."""
    parts = []
    for i, name in enumerate(authors, 1):
        label = esc(name) + ("†" if name in equal else "")
        parts.append(f"<strong>{label}</strong>" if i == me else label)
    return ", ".join(parts)


SECTION = re.compile(r'<section id="([^"]+)"[^>]*>\s*<h2[^>]*>(.*?)</h2>', re.S)
VENUE = re.compile(r"^(.*?) (\d.*)$")


EXTERNAL_LINK = re.compile(r'<a\b([^>]*?)\bhref="(https?://[^"]*)"([^>]*)>')


def _new_tabs(text: str, own: str = "") -> str:
    """Links that leave the site open in a new tab (Tianyu: "for link outside my own site, open in new tab");
    noopener keeps the opened page from reaching back into this one. Links already given a target stay as they are."""
    def tab(m: re.Match) -> str:
        if "target=" in m.group(0) or (own and m.group(2).startswith(own)):
            return m.group(0)
        return f'<a{m.group(1)}href="{m.group(2)}" target="_blank" rel="noopener"{m.group(3)}>'
    return EXTERNAL_LINK.sub(tab, text)


def read_body(root: Path, slug: str) -> str:
    """A paper page's own text and figures, written for papers/<slug>/index.html."""
    return _new_tabs((Path(root) / "content" / "pages" / f"{slug}.html").read_text(encoding="utf-8"))


def _toc(html_text: str) -> str:
    """One contents entry per section, labeled as its heading reads, "1&nbsp; Working principle"."""
    items = []
    for sid, heading in SECTION.findall(html_text):
        label = re.sub(r'<a class="anchor".*?</a>', "", heading, flags=re.S)
        label = re.sub(r'<span class="num">(\d+)</span>\s*', r"\1&nbsp; ", label)
        label = re.sub(r"<[^>]+>", "", label).strip()
        items.append(f'        <li><a href="#{sid}">{label}</a></li>')
    return "\n".join(items)


def _article_authors(paper: Paper) -> str:
    """Names kept whole on one line; superscripts give affiliation numbers (when there are several), † for equal
    contribution and * for the corresponding author."""
    numbered = len(paper.affiliations) > 1
    parts = []
    for i, name in enumerate(paper.authors):
        label = esc(name).replace(" ", "&nbsp;")
        if i + 1 == paper.me:
            label = f'<span class="me">{label}</span>'
        marks = [str(n) for n in paper.affiliation_of[i]] if numbered else []
        if name in paper.equal_contribution:
            marks.append("†")
        if name in paper.corresponding:
            marks.append("*")
        parts.append(label + (f"<sup>{','.join(marks)}</sup>" if marks else ""))
    return ", ".join(parts)


def _affiliations(paper: Paper) -> str:
    if len(paper.affiliations) == 1:
        return esc(paper.affiliations[0])
    return "<br>\n          ".join(f"<sup>{n}</sup>{esc(a)}" for n, a in enumerate(paper.affiliations, 1))


def _contact(paper: Paper) -> str:
    """The corresponding author's email, the only one a page shows."""
    lines = ["<sup>†</sup>Equal contribution"] if paper.equal_contribution else []
    label = "Corresponding author" if len(paper.corresponding) == 1 else "Corresponding authors"
    emails = ", ".join(f'<a href="mailto:{esc(e)}">{esc(e)}</a>' for e in paper.corresponding.values())
    lines.append(f"<sup>*</sup>{label}: {emails}")
    return "<br>".join(lines)


def venue_html(citation: str) -> str:
    """The journal's name in italics, then volume, pages and year."""
    match = VENUE.match(citation)
    return f"<i>{esc(match.group(1))}</i> {esc(match.group(2))}" if match else esc(citation)


def _movies_section(paper: Paper, body: str) -> str:
    """The paper's published movies that the page's text does not already show, in full."""
    media = f"../../media/{paper.slug}/"
    movies = [m for m in paper.movies if m.publish and f"{media}{movie_file(m)}" not in body]
    if not movies:
        return ""
    head = ('      <section id="movies">\n'
            '        <h2>Movies <a class="anchor" href="#movies" aria-label="Link to this section">#</a></h2>\n')
    if paper.media_mode == "link":
        items = "\n".join(f"          <li>{esc(m.caption)}</li>" for m in movies)
        return (head + f'        <p>The paper’s movies are on <a href="{esc(paper.supplementary_url)}" target="_blank" '
                f'rel="noopener">the journal’s site</a>.</p>\n        <ul>\n{items}\n        </ul>\n      </section>\n')
    figures = "\n".join(
        f'          <figure class="fig">\n'
        f'            <video controls preload="none" playsinline poster="{media}{poster_file(m)}">'
        f'<source src="{media}{movie_file(m)}" type="video/mp4"></video>\n'
        f'            <figcaption>{esc(m.caption)} <span class="credit">{esc(m.credit or credit_line(paper))}</span>'
        f'</figcaption>\n'
        f'          </figure>'
        for m in movies)
    return (head + "        <p>The paper’s movies in full.</p>\n"
            f'        <div class="demo-grid">\n{figures}\n        </div>\n      </section>\n')


def _pdf_button(paper: Paper) -> str:
    """The top bar's button to the hosted PDF of an open-access paper."""
    if not paper.pdf:
        return ""
    return f'\n        <a class="btn" href="../../{esc(paper.pdf)}" target="_blank" rel="noopener">PDF</a>'


def _font_loading(names: list[str], root: str = "") -> dict[str, str]:
    """A page's fonts, fetched first and waited for (Tianyu: "can we make all the font load before appearing?"): past
    3 s a browser draws text it has held back in a stand-in and swaps it when the font comes, so the page stays hidden
    until its fonts are in. The script follows the stylesheet, whose fonts it asks for. After 5 s the page shows
    whatever happens, by this timer and by the stylesheet's own animation, should the script never run."""
    preloads = "".join(f'  <link rel="preload" href="{root}assets/fonts/{FONTS[n][1]}" as="font" type="font/woff2" '
                       'crossorigin>\n' for n in names)
    asked = ", ".join(f'"{FONTS[n][0]}"' for n in names)
    wait = ('  <script>(function (d) {\n'
            '    var h = d.documentElement, show = function () { h.classList.remove("fonts-wait"); };\n'
            '    if (!d.fonts || !d.fonts.load) return;\n'
            '    h.classList.add("fonts-wait");\n'
            f'    Promise.all([{asked}].map(function (f) {{ return d.fonts.load(f); }})).then(show, show);\n'
            '    setTimeout(show, 5000);\n'
            '  })(document);</script>\n')
    return {"font_preloads": preloads, "font_wait": wait}


def _sans_fonts(html_text: str) -> list[str]:
    """Inter, and its italic where the text has any (journal names)."""
    return ["inter", "inter italic"] if "<em>" in html_text else ["inter"]


def render_paper(paper: Paper, site: Site, body: str) -> str:
    movies = _movies_section(paper, body)
    toc = _toc(body + movies) + '\n        <li><a href="#bibtex">BibTeX</a></li>'
    description = paper.title if _is_placeholder(paper.one_line) else paper.one_line
    # The paragraphs are in the serif, with symbols in its italic on some pages; captions, authors and the journal's
    # italic name are in Inter.
    in_serif = re.sub(r"<figcaption.*?</figcaption>", "", body + movies, flags=re.S)
    fonts = ["serif", "serif italic"] if "<em>" in in_serif else ["serif"]
    return _new_tabs(_template("article.html").substitute(
        **_font_loading([*fonts, "inter", "inter italic"], "../../"),
        page_title=esc(f"{paper.title} | {site.name}"),
        description=esc(description),
        home_name=esc(site.name),
        page_url=esc(f"{site.url}/papers/{paper.slug}/index.html"),
        image_url=esc(f"{site.url}/media/{paper.slug}/loop-poster.jpg" if paper.tile else
                      f"{site.url}/assets/img/social-card.jpg"),
        short_title=esc(paper.short_title),
        doi_url=esc(f"https://doi.org/{paper.doi}"),
        pdf_button=_pdf_button(paper),
        toc=toc,
        title=esc(paper.title),
        authors=_article_authors(paper),
        affiliations=_affiliations(paper),
        contact=_contact(paper),
        venue=venue_html(paper.citation) + _badge(paper.summary_status),
        body=body.rstrip("\n"),
        movies=movies,
        bibtex=esc(paper.bibtex.strip()),
        footer_contact=_footer_contact(site).rstrip("\n"),
        counter=_counter(site, "../../", "  "),
        article_css="../../" + _versioned("assets/css/article.css"),
        article_js="../../" + _versioned("assets/js/article.js"),
    ), site.url)


_TIDY_ADDRESS = """<script>(function (d, url) {
  // count.js sends GoatCounter the campaign tag (?campaign=cv) from the address when it counts the visit; once it
  // has, or has failed to load, the tag leaves the address bar, with no reload and no step added to Back.
  if (!url.searchParams.has("campaign")) return;
  var seen = function () { return !("visibilityState" in d) || d.visibilityState === "visible"; };
  var tidy = function () {
    url.searchParams.delete("campaign");
    try { history.replaceState(history.state, "", url.pathname + url.search + location.hash); } catch (e) {}
  };
  var counted = function (e) {
    if (!e.target.dataset || !e.target.dataset.goatcounter) return;
    d.removeEventListener("load", counted, true);
    d.removeEventListener("error", counted, true);
    if (e.type === "error" || seen()) return tidy();
    // A tab opened out of sight is counted when it comes into view, by count.js's listener, which comes first.
    d.addEventListener("visibilitychange", function wait() {
      if (!seen()) return;
      d.removeEventListener("visibilitychange", wait);
      tidy();
    });
  };
  d.addEventListener("load", counted, true);
  d.addEventListener("error", counted, true);
})(document, new URL(location.href));</script>"""


def _counter(site: Site, root: str = "", indent: str = "") -> str:
    """GoatCounter's script, the site's own reviewed copy, once its count address is set (Tianyu chose it). Before it,
    a script that takes the campaign tag out of the address bar once count.js has read it (Tianyu, 2026-11-24): it
    listens from before count.js can load or fail, so it never misses either."""
    if not site.goatcounter:
        return ""
    return (_TIDY_ADDRESS.replace("\n", "\n" + indent) + f'\n{indent}<script data-goatcounter="{esc(site.goatcounter)}" '
            f'async src="{root}{_versioned("assets/js/count.js")}"></script>')


def _link(key: str, value: str, label: str, cls: str = "") -> str:
    """An anchor to one of the site's links, or a placeholder that says what is still missing."""
    if _is_placeholder(value):
        return f'<a class="{(cls + " placeholder").strip()}" href="#" title="{esc(value)}">{label}</a>'
    href = f"mailto:{value}" if key == "email" else value
    attr = f' class="{cls}"' if cls else ""
    return f'<a{attr} href="{esc(href)}">{label}</a>'


def _row_media(paper: Paper | OtherPub) -> str:
    """The row's tile, or its figure for a paper without one; Tianyu wants no label on either."""
    media = f"media/{paper.slug}/"
    if paper.tile is None:
        return f'<img src="{media}thumb.jpg" alt="Figure from {esc(paper.title)}" loading="lazy">'
    # Loaded only as it nears the screen (home.js), not all 20 clips at once.
    return (f'<video muted loop playsinline preload="none" poster="{media}loop-poster.jpg">'
            f'<source src="{media}loop.mp4" type="video/mp4"></video>')


def _title_of(pub: Paper | OtherPub) -> str:
    return pub.short_title or pub.title


def _named(href: str, text: str, title: str) -> str:
    """A link whose visible words stay short ("Paper", "PDF") while a screen reader also hears which paper."""
    return f'<a href="{href}" aria-label="{esc(text)}: {esc(title)}">{text}</a>'


def _hosted(pub: Paper | OtherPub) -> str:
    """An open-access paper's hosted PDF, supplement and license, as links after its others."""
    if not pub.pdf:
        return ""
    links = _named(esc(pub.pdf), "PDF", _title_of(pub))
    if pub.supplement_pdf:
        links += _named(esc(pub.supplement_pdf), "Supplementary", _title_of(pub))
    return links + f'<a class="license" href="{LICENSES[pub.license]}">{esc(pub.license)}</a>'


def _row_authors(paper: Paper | OtherPub) -> str:
    """The row's author list, Tianyu in bold and equal contributors marked, as the paper marks them."""
    authors = author_html(paper.authors, paper.me, paper.equal_contribution)
    return authors + (" (†&nbsp;equal contribution)" if paper.equal_contribution else "")


def _description(site: Site) -> str:
    """What search results and link previews quote for Home, since the site has no slogan (Tianyu, 2026-11-30): the
    bio's first paragraph, its links as plain words."""
    first = re.split(r"\n\s*\n", site.bio.strip())[0]
    return " ".join(LINK.sub(r"\1", first).split())


def _card_alt(site: Site) -> str:
    """The link preview card's alternative text: the name and role written on it."""
    return f"{site.name}, {site.role}" if site.role else site.name


# The menu's tabs, each a page of its own (Tianyu: "i would expect all the tabs has their own page"); a CV button
# follows only if site.toml links one, which it no longer does (2026-12-06).
PAGES = (("index.html", "Home"), ("publications.html", "Publications"), ("experience.html", "About me"))


def _nav(site: Site, here: str = "index.html") -> str:
    """The menu bar, its tab for the page shown marked."""
    cv = _link("cv", site.links["cv"], "CV", "cv") if "cv" in site.links else ""
    current = ' aria-current="page"'
    tabs = "".join(f'<a href="{page}"{current if page == here else ""}>{label}</a>' for page, label in PAGES)
    return ('<header class="nav">\n'
            '  <div class="wrap">\n'
            f'    <a class="brand" href="index.html">{esc(site.name)}</a>\n'
            f'    <nav aria-label="Main">{tabs}</nav>\n'
            f'    {cv}\n'
            '  </div>\n'
            '</header>')


def _button_label(label: str) -> str:
    """A hero button's words. On a phone the three buttons share one row and show only their last word ("Scholar");
    the first words stay for screen readers."""
    first, _, last = label.rpartition(" ")
    return f'<span><span class="first-words">{esc(first)} </span>{esc(last)}</span>' if first else esc(label)


def _hero(site: Site) -> str:
    """The intro Tianyu chose (2026-10-30, option A): the photo large and round with the contact buttons under it;
    beside them the name as the page's heading and the bio, with no slogan, as on other researchers' sites (Tianyu,
    2026-11-30). The bio opens by saying the role, so the role's own lines left the intro (Tianyu, 2026-12-06: "yes,
    remove both lines"); site.role still names the page's tab, link preview and search data. A blank line in the bio
    starts a new paragraph."""
    bio = _text_or_placeholder(site.bio) if _is_placeholder(site.bio) else _with_links(site.bio) + _badge(site.bio_status)
    paragraphs = "".join(f"<p>{text}</p>" for text in re.split(r"\n\s*\n", bio.strip()))
    buttons = "".join(_link(key, site.links[key], ICONS[key] + _button_label(label),
                            "btn primary" if key == "email" else "btn")
                      for key, label in CONTACTS if key in site.links)
    return ('<section id="hero" class="wrap hero">\n'
            '  <div class="side">\n'
            f'    <img class="portrait" src="{esc(site.photo)}" alt="Photo of {esc(site.name)}">\n'
            f'    <p class="links">{buttons}</p>\n'
            '  </div>\n'
            '  <div class="about">\n'
            f'    <h1>{esc(site.name)}</h1>\n'
            f'    <div class="bio" id="bio">{paragraphs}</div>'
            '<button type="button" class="bio-more" aria-expanded="false" aria-controls="bio">Read more</button>\n'
            '  </div>\n'
            '</section>')


def _slide(n: int, pub: Paper | OtherPub, own: bool) -> str:
    """One highlight: its clip or figure and its title link to the paper's page (the explainer for Tianyu's own
    papers, the publisher's for co-authored ones), then the summary, the authors and the paper."""
    title = pub.short_title or pub.title
    link = f"papers/{pub.slug}/index.html" if own else f"https://doi.org/{esc(pub.doi)}"
    media_dir = f"media/{pub.slug}/"
    clip = pub.highlight_clip or ("loop" if pub.tile else "")  # a slide may have a clip of its own (Tianyu, 2026-11-01)
    if not clip:
        media = f'<img src="{media_dir}thumb.jpg" alt="" loading="lazy">'
        kind = "hl-media still"
    else:  # no clip plays on its own: the script starts the first once the page is scrolled or the slideshow used
        # (Tianyu, 2026-12-06: "otherwise after reading the bio the first clip already passed"), so the first comes
        # loaded, and each other one loads as its slide nears
        play = 'preload="auto"' if n == 1 else 'preload="none"'
        # That clip is long enough to set the slide's time: it plays once and holds its last frame until the roll moves
        # on, since repeating would show its first frame (Tianyu: "why the last frame ... is the hook again?").
        repeat = " loop" if clip == "loop" else ""
        # The poster again as an image over the clip, which the script lifts once the clip plays: a phone that has not
        # loaded the clip yet, or will not play it, shows the still rather than a black frame. Its controls make the clip
        # something a screen reader stops on, so it is named; it has no picture in picture, a window the roll would
        # pause on moving on.
        media = (f'<video controls disablepictureinpicture aria-label="{esc(title)}" {play} muted{repeat} playsinline '
                 f'poster="{media_dir}{clip}-poster.jpg">'
                 f'<source src="{media_dir}{clip}.mp4" type="video/mp4"></video>'
                 f'<img class="hl-poster" src="{media_dir}{clip}-poster.jpg" alt="">')
        kind = "hl-media"
    label = '<p class="label">Co-authored</p>' if not own else ""
    more = ((_named(link, "Read the explainer", title) if own else "")
            + _named(f"https://doi.org/{esc(pub.doi)}", "Paper", title))
    # A clip carries the browser's own controls (Tianyu, 2026-12-06: "how about making it like this"), so it is no
    # link: a click on its controls must not open the paper. A still figure links to it; the title is the named link.
    box = (f'<div class="{kind}">{media}</div>' if clip else
           f'<a class="{kind}" href="{link}" tabindex="-1" aria-hidden="true">{media}</a>')
    return (f'      <article class="slide{" on" if n == 1 else ""}" id="hl-{n}" data-slug="{pub.slug}">'
            f'{box}\n'
            f'        <div class="hl-text">{label}<h3><a href="{link}">{esc(title)}</a></h3>'
            f'<p class="one">{esc(pub.one_line)}</p>'
            f'<p class="authors">{_row_authors(pub)}</p>'
            f'<p class="venue"><em>{esc(pub.citation)}</em></p>'
            f'<p class="more">{more}{_hosted(pub)}</p></div>\n'
            f'      </article>')


def _highlights(site: Site, papers: list[Paper], others: list[OtherPub]) -> str:
    """Research highlights, like hyunwooyuk.com's (Tianyu, 2026-10-30): one captioned slide at a time with numbered
    tabs and a pause button, and on a phone arrows over the clip (2026-10-31), on a full-width black band (2026-11-04).
    Without the script every slide shows, one under another, and the tabs jump to them."""
    if not site.highlights:
        return ""
    own = {p.slug: p for p in papers}
    pubs = {**{o.slug: o for o in others}, **own}
    slides = "\n".join(_slide(n, pubs[slug], slug in own) for n, slug in enumerate(site.highlights, 1))
    tabs = "".join(f'<a class="hl-tab" href="#hl-{n}" aria-label="{n}: {esc(pubs[slug].short_title or pubs[slug].title)}">'
                   f'{n}</a>' for n, slug in enumerate(site.highlights, 1))
    arrows = (f'<button type="button" class="hl-prev" aria-label="Previous highlight">{ICONS["prev"]}</button>'
              f'<button type="button" class="hl-next" aria-label="Next highlight">{ICONS["next"]}</button>')
    return ('<div class="hl-band"><section id="highlights" class="wrap highlights">\n'
            '  <div class="hl-head"><h2>Research highlights</h2>'
            '<button type="button" class="hl-pause" aria-pressed="false">Pause</button></div>\n'
            '  <div class="hl">\n'
            '    <div class="hl-stage">\n'
            f'    <div class="hl-slides">\n{slides}\n    </div>\n'
            f'    <div class="hl-arrows">{arrows}</div>\n'
            '    </div>\n'
            f'    <nav class="hl-tabs" aria-label="Highlights">{tabs}</nav>\n'
            '  </div>\n'
            '</section></div>')


MONTHS = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()


def _covers(slugs: list[str], own: dict[str, Paper], others: dict[str, OtherPub]) -> str:
    """The papers a story covers, in its order, each linked to the publisher's page (Tianyu: "add the url also for
    coauthor papers", "my own paper on the news section also link to publisher directly"); co-authored ones say so."""
    def named(slug: str) -> str:
        pub = own.get(slug) or others[slug]
        title = esc(_title_of(pub))
        link = title if _is_placeholder(pub.doi) else f'<a href="https://doi.org/{esc(pub.doi)}">{title}</a>'
        return link if slug in own else f"{link} (co-authored)"
    return " and ".join(named(slug) for slug in slugs)


def _news_item(item: NewsItem, own: dict[str, Paper], others: dict[str, OtherPub]) -> str:
    year, month, _ = item.date.split("-")
    lang = f' lang="{esc(item.lang)}"' if item.lang else ""
    translation = f'<span class="tr">{esc(item.translation)}</span>' if item.translation else ""
    links = [f'<a href="{esc(p.url)}">{esc(p.outlet)}</a>' for p in item.also]
    also = (f'<p class="also">Also on {", ".join(links[:-1]) + " and " + links[-1] if len(links) > 1 else links[0]}</p>'
            if links else "")  # the same story republished: one item, a link per site (Tianyu, 2026-10-30)
    return (f'      <li class="news-item"><p class="when">{MONTHS[int(month) - 1]} {year}</p>'
            f'<div><a class="headline" href="{esc(item.url)}"{lang}>{esc(item.headline)}</a>{translation}'
            f'<p class="where">{esc(item.outlet)} · on {_covers(item.papers, own, others)}</p>{also}</div></li>')


def _news(news: list[NewsItem], papers: list[Paper], others: list[OtherPub]) -> str:
    """Press coverage, newest first (Tianyu, 2026-10-30): the six newest stories and any marked featured, which
    Tianyu wants in view whatever their date (2026-10-31); the rest under All coverage."""
    if not news:
        return ""
    own = {p.slug: p for p in papers}
    other = {o.slug: o for o in others}
    stories = sorted(news, key=lambda n: n.date, reverse=True)
    shown = [n for i, n in enumerate(stories) if i < 6 or n.featured]
    rest = [_news_item(n, own, other) for n in stories if n not in shown]
    more = ('  <details class="news-more"><summary>All coverage (' + str(len(stories)) + ')</summary>\n'
            '    <ol class="news-list">\n' + "\n".join(rest) + '\n    </ol>\n  </details>\n') if rest else ""
    return ('<section id="news" class="wrap news">\n'
            '  <h2>In the news</h2>\n'
            '  <ol class="news-list">\n' + "\n".join(_news_item(n, own, other) for n in shown) + '\n  </ol>\n'
            + more + '</section>')


def _cv_list(heading: str, items: list[str]) -> str:
    """A titled list in one of the About me page's columns; nothing without items."""
    if not items:
        return ""
    rows = "\n".join(f"        <li>{item}</li>" for item in items)
    return f'      <h3 class="edu-h">{heading}</h3>\n      <ul class="edu">\n{rows}\n      </ul>\n'


def _experience(site: Site) -> str:
    """The About me page: the roles as a timeline beside the degrees, the skills, the talks, then the awards beside the
    teaching."""
    if not (site.experience or site.education or site.skills):
        return ""
    roles = "\n".join(f'      <li><p class="when">{esc(r.years)}</p><h3>{esc(r.role)} <span class="org">· {esc(r.org)}</span>'
                      f'</h3><p>{esc(r.text)}</p></li>' for r in site.experience)
    degrees = [f"<b>{esc(d.degree)}</b><span>{esc(d.school)}, {esc(d.year)}</span>" for d in site.education]
    skills = "\n".join(f'    <div class="skill"><h4>{esc(g.name)}</h4>'
                       + "".join(f"<span>{esc(item)}</span>" for item in g.items) + "</div>" for g in site.skills)
    awards = [f'<b>{esc(a.name)}</b><span>{esc(a.org)}, <span class="nb">{esc(a.year)}</span></span>' for a in site.awards]
    teaching = [f'<b>{esc(t.role)}</b><span>{esc(t.org)}, <span class="nb">{esc(t.years)}</span></span>'
                f'<p class="courses">{esc("; ".join(t.courses))}</p>' for t in site.teaching]
    talks = [f'<p class="when">{esc(t.year)} · {esc(t.kind)}</p><b>{esc(t.title)}</b>'
             f'<span>{"<br>".join(esc(v) for v in t.venues)}</span>' for t in site.talks]
    pair = "".join(f"      <div>\n{block}      </div>\n" for block in (_cv_list("Awards", awards), _cv_list("Teaching", teaching))
                   if block)
    more = ('  <div class="cv-more">\n'
            f'{_cv_list("Talks and posters", talks)}'
            + (f'    <div class="cv-pair">\n{pair}    </div>\n' if pair else "")
            + '  </div>\n') if awards or teaching or talks else ""
    return ('<section id="experience" class="wrap">\n'
            '  <div class="split">\n'
            '    <div class="side">\n'
            f'      <h1>About me{_badge(site.cv_status)}</h1>\n'
            f'{_cv_list("Education", degrees)}'
            '    </div>\n'
            '    <div class="xp-col">\n'
            f'      <h3 class="edu-h">Experience</h3>\n      <ol class="xp">\n{roles}\n      </ol>\n'
            '    </div>\n'
            '  </div>\n'
            f'  <div class="skills">\n{skills}\n  </div>\n'
            f'{more}'
            '</section>')


def _pub_entry(paper: Paper) -> str:
    """One of Tianyu's own papers in the Publications list; it links to its explainer page and the paper."""
    page = f"papers/{paper.slug}/index.html"
    one_line = _text_or_placeholder(paper.one_line) + _badge(paper.summary_status)
    return (f'      <li class="pub" data-slug="{paper.slug}">\n'
            f'        <a class="thumb" href="{page}" tabindex="-1" aria-hidden="true">{_row_media(paper)}</a>\n'
            f'        <div class="txt">\n'
            f'          <a class="title" href="{page}">{esc(paper.title)}</a>\n'
            f'          <p class="authors">{_row_authors(paper)}</p>\n'
            f'          <p class="venue"><em>{esc(paper.citation)}</em></p>\n'
            f'          <p class="one">{one_line}</p>\n'
            f'          <p class="more">{_named(page, "Explainer", paper.short_title)}'
            f'{_named(f"https://doi.org/{esc(paper.doi)}", "Paper", paper.short_title)}{_hosted(paper)}</p>\n'
            f'        </div>\n'
            f'      </li>')


def _other_entry(pub: OtherPub) -> str:
    """A co-authored paper in the Publications list: its figure, title and link all go to the publisher."""
    if pub.tile is not None:
        media = _row_media(pub)
    elif _is_placeholder(pub.thumb):
        media = f'<span class="placeholder">{esc(pub.thumb)}</span>'
    else:
        media = f'<img src="media/{pub.slug}/thumb.jpg" alt="Figure from {esc(pub.title)}" loading="lazy">'
    if _is_placeholder(pub.doi):
        thumb = f'<span class="thumb">{media}</span>'
        title = f'<span class="title">{esc(pub.title)}</span> <span class="placeholder">{esc(pub.doi)}</span>'
        more = ""
    else:
        doi = f"https://doi.org/{esc(pub.doi)}"
        thumb = f'<a class="thumb" href="{doi}" tabindex="-1" aria-hidden="true">{media}</a>'
        title = f'<a class="title" href="{doi}">{esc(pub.title)}</a>'
        more = f'\n          <p class="more">{_named(doi, "Paper", _title_of(pub))}{_hosted(pub)}</p>'
    one_line = _text_or_placeholder(pub.one_line) + _badge(pub.summary_status)
    return (f'      <li class="pub" data-slug="{pub.slug}">\n'
            f'        {thumb}\n'
            f'        <div class="txt">\n'
            f'          {title}\n'
            f'          <p class="authors">{_row_authors(pub)}</p>\n'
            f'          <p class="venue"><em>{esc(pub.citation)}</em></p>\n'
            f'          <p class="one">{one_line}</p>{more}\n'
            f'        </div>\n'
            f'      </li>')


def _publications(site: Site, papers: list[Paper], others: list[OtherPub]) -> str:
    """The Publications page's list, all papers by topic: Tianyu's own first, then the co-authored ones, under a
    filter that works without JS."""
    chips = ['<a class="chip on" href="#publications" data-topic="all">All</a>'] + [
        f'<a class="chip" href="#topic-{t.id}" data-topic="{t.id}">{esc(t.label)}</a>' for t in site.topics]
    order = home_order(papers)
    groups = []
    for t in site.topics:
        items = [_pub_entry(p) for p in order if p.topic == t.id]
        co = [_other_entry(o) for o in others if o.topic == t.id]
        if co:
            items += ['      <li class="co-label">Co-authored</li>', *co]
        groups.append(f'    <div class="topic" id="topic-{t.id}" data-topic="{t.id}">\n'
                      f'      <h3>{esc(t.heading)}</h3>\n'
                      f'      <ul class="pubs">\n' + "\n".join(items) + '\n      </ul>\n'
                      f'    </div>')
    return ('<section id="publications" class="band">\n'
            '  <div class="wrap">\n'
            '    <div class="head"><div><h1>Publications</h1></div>\n'
            f'      <nav class="filters" aria-label="Topics">{"".join(chips)}</nav></div>\n'
            + "\n".join(groups) + '\n'
            '  </div>\n'
            '</section>')


def _footer_contact(site: Site) -> str:
    """An invitation that shows the address itself, which a reader without a mail app can copy, then the other links."""
    email = site.links.get("email", "")
    shown = email and not _is_placeholder(email)
    contact = f'    <p class="contact">Get in touch: {_link("email", email, esc(email))}</p>\n' if shown else ""
    links = " · ".join(_link(key, site.links[key], label) for key, label in CONTACTS
                       if key in site.links and not (shown and key == "email"))
    return contact + f'    <p>© {date.today().year} {esc(site.name)} · {links}</p>\n'


def _footer(site: Site) -> str:
    """The page ends with a way to reach Tianyu."""
    return ('<footer>\n'
            '  <div class="wrap">\n'
            + _footer_contact(site) +
            '  </div>\n'
            '</footer>')


def _home_title(site: Site) -> str:
    """The title a search result shows: the name, then the role and place (Tianyu, 2026-11-09: "attract more people to visit")."""
    return site.name if not site.role or _is_placeholder(site.role) else f"{site.name} | {site.role}"


def _person_data(site: Site) -> str:
    """Tells search engines that this site and the profiles it links to are one person; no contact details."""
    job, _, place = site.role.partition(", ")
    data = {"@context": "https://schema.org", "@type": "Person", "name": site.name, "url": f"{site.url}/",
            "image": f"{site.url}/{site.photo}", "jobTitle": job, "worksFor": {"@type": "Organization", "name": place},
            "sameAs": [site.links[key] for key in ("scholar", "linkedin", "orcid")
                       if key in site.links and not _is_placeholder(site.links[key])]}
    text = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
    return f'  <script type="application/ld+json">{text}</script>'


def render_home(site: Site, papers: list[Paper], others: list[OtherPub], news: list[NewsItem] = ()) -> str:
    check_topics(site, papers, others)
    check_news(list(news), papers, others)
    hero, highlights, stories = _hero(site), _highlights(site, papers, others), _news(list(news), papers, others)
    return _new_tabs(_template("home.html").substitute(
        **_font_loading(_sans_fonts(hero + highlights + stories)),
        name=esc(site.name),
        page_title=esc(_home_title(site)),
        person_data=_person_data(site),
        site_url=esc(site.url),
        description=esc(_description(site)),
        card_alt=esc(_card_alt(site)),
        nav=_nav(site),
        hero=hero,
        highlights=highlights,
        news=stories,
        footer=_footer(site),
        counter=_counter(site),
        home_css=_versioned("assets/css/home.css"),
        home_js=_versioned("assets/js/home.js"),
    ), site.url)


def _page(site: Site, page: str, title: str, description: str, main: str, script: str = "") -> str:
    """One of the menu's pages besides Home, under the same menu, styles and footer."""
    return _new_tabs(_template("page.html").substitute(
        **_font_loading(_sans_fonts(main)),
        name=esc(site.name),
        site_url=esc(site.url),
        card_alt=esc(_card_alt(site)),
        page=page,
        title=esc(title),
        description=esc(description),
        nav=_nav(site, page),
        main=main,
        footer=_footer(site),
        script=f'<script src="{_versioned(script)}" defer></script>' if script else "",
        counter=_counter(site),
        home_css=_versioned("assets/css/home.css"),
    ), site.url)


def render_publications(site: Site, papers: list[Paper], others: list[OtherPub]) -> str:
    """The Publications page: every paper by topic, with the filters and clips home.js runs."""
    check_topics(site, papers, others)
    return _page(site, "publications.html", "Publications", f"Papers by {site.name}, grouped by topic.",
                 _publications(site, papers, others), "assets/js/home.js")


def render_experience(site: Site) -> str:
    """The About me page: roles, degrees, skills, awards, teaching and talks; its address is still experience.html, so
    that links already shared keep working."""
    return _page(site, "experience.html", "About me", f"{site.name}’s roles, education, skills, awards, teaching and talks.",
                 _experience(site))


def render_sitemap(site: Site, papers: list[Paper]) -> str:
    """Every page for search engines, each by the address its canonical link names."""
    addresses = [f"{site.url}/", f"{site.url}/publications.html", f"{site.url}/experience.html",
                 *(f"{site.url}/papers/{paper.slug}/index.html" for paper in papers)]
    urls = "".join(f"  <url><loc>{esc(address)}</loc></url>\n" for address in addresses)
    return f'<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n{urls}</urlset>\n'


def render_robots(site: Site) -> str:
    return f"User-agent: *\nAllow: /\n\nSitemap: {site.url}/sitemap.xml\n"


def build(root: Path = ROOT) -> list[Path]:
    """Write the menu's pages (index.html, publications.html, experience.html), papers/<slug>/index.html, the sitemap
    and robots.txt under root; return the written paths."""
    site = load_site(root / "content" / "site.toml")
    papers, others = load_papers(root / "content" / "papers.toml")
    news_file = root / "content" / "news.toml"
    news = load_news(news_file) if news_file.exists() else []
    pages = {root / "index.html": render_home(site, papers, others, news),
             root / "publications.html": render_publications(site, papers, others),
             root / "experience.html": render_experience(site)}
    for paper in papers:
        pages[root / "papers" / paper.slug / "index.html"] = render_paper(paper, site, read_body(root, paper.slug))
    pages[root / "sitemap.xml"] = render_sitemap(site, papers)
    pages[root / "robots.txt"] = render_robots(site)
    for path, text in pages.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")
    return list(pages)


if __name__ == "__main__":
    for written in build(ROOT):
        print(written.relative_to(ROOT).as_posix())
