"""Verify the real native Blood-generated preview as a local artifact."""
import pathlib
import sys
from html.parser import HTMLParser

class Document(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.ids = set()
        self.urls = []
        self.robots = None
        self.scripts = []
        self.images = []
    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if "id" in attrs:
            assert attrs["id"] not in self.ids, attrs["id"]
            self.ids.add(attrs["id"])
        assert not any(k.startswith("on") for k in attrs), tag
        if tag == "meta" and attrs.get("name") == "robots":
            self.robots = attrs.get("content")
        if tag in ("a", "link", "script", "img", "iframe"):
            url = attrs.get("href", attrs.get("src", ""))
            if url:
                self.urls.append(url)
        if tag == "script":
            self.scripts.append(attrs.get("src"))
        if tag == "img":
            assert "alt" in attrs
            self.images.append(attrs.get("src"))
        assert tag != "form", "preview must not submit forms"

def check(root):
    root = pathlib.Path(root)
    paths = {str(p.relative_to(root)) for p in root.rglob("*") if p.is_file()}
    expected = {"index.html", "theme.css", "portal.js", "blog/index.html",
                "recognizing-the-reality-even-when-its-hard/index.html"}
    assert paths == expected, paths
    for p in root.rglob("*.html"):
        doc = Document()
        data = p.read_text(encoding="utf-8")
        doc.feed(data)
        assert doc.robots == "noindex,nofollow"
        assert doc.scripts == ["/portal.js"]
        assert "wp-admin" not in data and "wp-json" not in data
        for url in doc.urls:
            if url.startswith("/"):
                assert not url.startswith("//"), url
                target = root / url.removeprefix("/")
                if url.endswith("/"):
                    target /= "index.html"
                assert target.is_file(), url
            else:
                assert url.startswith(("https://", "mailto:", "#")), url
        if p == root / "index.html":
            assert {"main", "hero", "socials", "writings", "support", "crypto", "church",
                    "consultation", "contact", "about", "mail", "important-pages"} <= doc.ids
            assert "https://sami-ahmed.net/wp-content/uploads/2022/09/Sami-Ahmed-WEBSITE-CARD-2.png" in doc.images
            assert "https://sami-ahmed.net/wp-content/uploads/2021/09/mom-close-1.jpg" in doc.images
            assert "live Beep feed and message delivery have not been connected" in data
    assert "@media(prefers-reduced-motion:reduce)" in (root / "theme.css").read_text()
    print("Native preview: five expected artifacts, all local links, preview guard and section checks passed.")

if __name__ == "__main__":
    check(sys.argv[1])
