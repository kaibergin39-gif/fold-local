import unittest

from assistant.web_text import extract_page


class WebTextTests(unittest.TestCase):
    def test_prefers_main_and_preserves_inline_punctuation(self):
        markup = """
            <html><head><title>Quarterly &amp;   annual reports</title></head>
            <body><header>Site banner</header><main>
              <h1>Results</h1><p>We grew <b>20%</b>, to $<span>2</span>m.</p>
              <p>Read&nbsp;the <a href="/detail">full report</a>.</p>
            </main><div>Related content</div></body></html>"""
        self.assertEqual(extract_page(markup, "TEXT/HTML; charset=utf-8"), (
            "Quarterly & annual reports", "Results\n\nWe grew 20%, to $2m.\n\nRead the full report.",
        ))

    def test_skips_hidden_subtrees_and_page_furniture(self):
        markup = """
            <main hidden>Wrong main</main><div role="main">
              <p>Visible</p><aside>Ads</aside><nav>Menu</nav><footer>Copyright</footer>
              <div aria-hidden="TRUE"><p>Invisible</p></div><i hidden>Hidden</i>
              <div style="color: red; DISPLAY : none !important">Popup</div>
              <span style="visibility:hidden">Hidden</span><span class="sr-only">Skip</span>
              <div style="opacity:0.0">Overlay</div><!-- Comment -->
              <script src="https://invalid.example/">alert(1)</script><style>body{}</style>
              <template>Template</template><iframe>Embedded</iframe>
              <button>Go</button><section role="navigation">Links</section>
              <p style="opacity:0.5">Also visible</p></div>"""
        self.assertEqual(extract_page(markup, "text/html"), ("", "Visible\n\nAlso visible"))

    def test_imperfect_article_and_table(self):
        markup = """<div>Outside</div><article><h1>Meeting <em>notes</em></h1>
                    <p>First<p>Second<br>Third
                    <table><tr><th>Plan</th><th>Owner</th></tr>
                    <tr><td>Report</td><td>Alex</td></tr></table>"""
        self.assertEqual(extract_page(markup, "application/xhtml+xml"), (
            "Meeting notes", "Meeting notes\n\nFirst\n\nSecond\n\nThird\n\nPlan Owner\n\nReport Alex",
        ))

    def test_plain_text_is_not_html(self):
        text = "\ufeffExample <tag> &amp;  x\r\nNext\r\r\rLast\x00"
        self.assertEqual(extract_page(text, "text/plain"), ("", "Example <tag> &amp; x\nNext\n\nLast"))
        self.assertEqual(extract_page(text, "application/json"), ("", ""))
        self.assertEqual(extract_page("<script>ignore()</script>", "text/html"), ("", ""))

    def test_limits_body_and_title_at_word_boundaries(self):
        markup = f"<title>{'Label ' * 60}</title><article>{'Report ' * 2000}</article>"
        title, body = extract_page(markup, "text/html")
        self.assertLessEqual(len(title), 200)
        self.assertTrue(title.endswith("Label…"))
        self.assertLessEqual(len(body), 8000)
        self.assertTrue(body.endswith("Report…"))
        self.assertEqual(len(extract_page("x" * 10000, "text/plain")[1]), 8000)

    def test_deep_markup_and_empty_main_fall_back_to_visible_text(self):
        html = "<main><style>body {}</style></main>" + "<div>" * 1500 + "Usable"
        self.assertEqual(extract_page(html, "text/html"), ("", "Usable"))

    def test_decoded_invisible_characters_and_non_page_titles(self):
        html = """<header>Site</header><svg><title>Icon</title></svg><h1>Report</h1>
                  <p>No&#x200b;tes&#x202e;</p>"""
        self.assertEqual(extract_page(html, "text/html"), ("Report", "Report\n\nNotes"))

    def test_wiki_lead_precedes_infobox_without_language_menu_or_inline_source_numbers(self):
        html = f"""<title>North Pier - Wikipedia</title><main>
          <header><h1>North Pier</h1>{'<li>Language</li>' * 1500}</header>
          <div class="mw-parser-output"></div>
          <div id="mw-content-text"><div class="mw-content-ltr mw-parser-output">
            <section><div class="hatnote">For the film, see North Pier (film).</div>
            <table class="infobox vcard">
              <tr><th>Opened</th><td><div>15 March 1902</div></td></tr>
              <tr><th>Length</th><td>210 m<sup class="reference">[1]</sup></td></tr>
            </table>
            <p><b>North Pier</b> was a <a>railway</a> pier<sup class="mw-ref">[7]</sup>.</p></section>
            <section><h2 id="Development">Development<span class="mw-editsection">[edit]</span></h2>
            <p>The pier was extended in 1932.<sup typeof="mw:Extension/ref">[12]</sup></p></section>
            <h2 id="References">References</h2><ol class="references"><li>Footnote</li></ol>
            <h2 id="External_links">External links</h2><ul><li>Website</li></ul>
          </div><div class="printfooter">Retrieved from URL</div></div>
          <div>Page footer</div></main>"""
        self.assertEqual(extract_page(html, "text/html"), (
            "North Pier - Wikipedia",
            "North Pier was a railway pier.\n\nOpened 15 March 1902\nLength 210 m"
            "\n\nDevelopment\n\nThe pier was extended in 1932.",
        ))

    def test_wiki_older_markup_and_math_preserve_meaning(self):
        html = """<div class="mw-parser-output">
          <p>Area is measured in m<sup>2</sup>. The index is [3].</p>
          <span hidden>Wrong</span><table class="navbox"><tr><td>More topics</td></tr></table>
          <h2><span class="mw-headline" id="See_also">See also</span></h2><p>Unrelated</p>
          <h2><span class="mw-headline" id="History">History</span></h2>
          <p>Further details.</p><div class="reflist">Bibliographic clutter</div></div>"""
        self.assertEqual(extract_page(html, "text/html")[1],
                         "Area is measured in m². The index is [3].\n\nHistory\n\nFurther details.")

    def test_prefers_substantial_article_inside_main_but_preserves_listings(self):
        prose = "This is the body of a substantial article. " * 10
        html = f"""<main>Repository controls<article><p>{prose}</p></article>Comments</main>
                    <article>Other news</article>"""
        self.assertEqual(extract_page(html, "text/html")[1], prose.strip())
        listing = f"<main><h1>Books</h1><article>{prose}</article><article>More books</article></main>"
        self.assertTrue(extract_page(listing, "text/html")[1].startswith("Books\n\n"))

    def test_publisher_description_fallback_is_labeled_and_never_uses_hidden_transcript(self):
        description = "Learn how to build a presentation with speaker notes, charts and tables that respond to page size changes."
        head = f'<head><meta property="og:description" content="{description}"></head>'
        sparse = """<main><p>More videos</p><p>About</p><p>Transcript</p>
                   <div class="hidden"><p>Hidden transcript</p></div></main>"""
        self.assertEqual(extract_page(head + sparse, "text/html")[1],
                         "Page description (metadata only)\n\n" + description)
        self.assertEqual(extract_page(head + "<main>Last update in 2024.</main>", "text/html")[1],
                         "Last update in 2024.")
        self.assertEqual(extract_page('<head><meta name="description" content="Sign up"></head>', "text/html"),
                         ("", ""))
        self.assertEqual(extract_page(f'<body><meta name="description" content="{description}"></body>', "text/html"),
                         ("", ""))

    def test_extended_extraction_keeps_later_sections_with_a_hard_upper_bound(self):
        html = f"<article><p>{'Report ' * 2000}</p><h2>Appendix</h2><p>Late evidence.</p></article>"
        self.assertNotIn("Late evidence", extract_page(html, "text/html")[1])
        self.assertIn("\n\nAppendix\n\nLate evidence.", extract_page(html, "text/html", limit=120_000)[1])
        self.assertEqual(len(extract_page("x" * 150_000, "text/plain", limit=120_000)[1]), 120_000)
        for invalid in [True, 123.5, 0, -1, 120_001]:
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                extract_page(html, "text/html", limit=invalid)
