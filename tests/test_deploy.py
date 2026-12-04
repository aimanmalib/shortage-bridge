"""Deploy files for the hosted viewer (P10): staging adds cache-busting hashes; nginx and traefik config stay consistent."""
from __future__ import annotations

import importlib.util
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
DEPLOY = ROOT / "deploy"

_spec = importlib.util.spec_from_file_location("deploy_stage", DEPLOY / "stage.py")
stage_mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(stage_mod)


def _site(tmp_path: Path, css: str = "body{}") -> Path:
    src = tmp_path / "src"
    src.mkdir()
    (src / "a.css").write_text(css)
    (src / "b.js").write_text("1")
    (src / "index.html").write_text(
        '<link rel="stylesheet" href="a.css"><script src="b.js"></script>'
        '<script src="https://cdn.example/x.js"></script><link href="/abs.css"><link href="c.css?v=1">'
    )
    return src


def test_stage_versions_relative_css_and_js_only(tmp_path):
    src = _site(tmp_path)
    out = tmp_path / "out"
    assert stage_mod.stage(src, out) == ["index.html"]
    html = (out / "index.html").read_text()
    assert re.search(r'href="a\.css\?v=[0-9a-f]{10}"', html)
    assert re.search(r'src="b\.js\?v=[0-9a-f]{10}"', html)
    assert 'src="https://cdn.example/x.js"' in html and 'href="/abs.css"' in html and 'href="c.css?v=1"' in html
    assert (src / "index.html").read_text().count("?v=") == 1  # source untouched


def test_hash_changes_with_content(tmp_path):
    a = tmp_path / "a"
    b = tmp_path / "b"
    a.mkdir()
    b.mkdir()
    stage_mod.stage(_site(a, "body{}"), a / "out")
    stage_mod.stage(_site(b, "body{color:red}"), b / "out")
    ha = re.search(r'a\.css\?v=(\w+)', (a / "out/index.html").read_text())[1]
    hb = re.search(r'a\.css\?v=(\w+)', (b / "out/index.html").read_text())[1]
    assert ha != hb


def test_missing_linked_file_fails(tmp_path):
    src = _site(tmp_path)
    (src / "b.js").unlink()
    with pytest.raises(FileNotFoundError):
        stage_mod.stage(src, tmp_path / "out")


def test_real_viewer_links_get_versioned(tmp_path):
    out = tmp_path / "site"
    stage_mod.stage(ROOT / "viewer", out)
    html = (out / "index.html").read_text()
    assert re.search(r'href="viewer\.css\?v=[0-9a-f]{10}"', html)
    assert re.search(r'src="viewer\.js\?v=[0-9a-f]{10}"', html)
    for need in ("robots.txt", "og.png", "data/index.json", "locales/en.json", "locales/ms.json"):
        assert (out / need).is_file(), need


def test_every_nginx_location_keeps_shared_headers():
    # nginx drops inherited add_header lines in a location that sets its own: each location must include the snippet.
    conf = (DEPLOY / "nginx.conf").read_text()
    blocks = re.findall(r"location[^{]*\{(.*?)\n    \}", conf, re.S)
    assert len(blocks) >= 5
    for body in blocks:
        assert "include /etc/nginx/snippets/headers.conf;" in body, body
    assert "no-cache, no-transform" in conf
    assert "/etc/nginx/snippets/headers.conf" in (DEPLOY / "Dockerfile").read_text()


def test_traefik_route_matches_host_and_container():
    route = (DEPLOY / "shortage-bridge.traefik.yaml").read_text()
    script = (DEPLOY / "deploy.sh").read_text()
    assert "Host(`shortage-bridge.sasateguh.com`)" in route
    assert "http://shortage-bridge-web:8080" in route and "listen 8080;" in (DEPLOY / "nginx.conf").read_text()
    assert "NAME=shortage-bridge-web" in script and "certResolver: letsencrypt" in route
    assert 'CPUS="${SB_CPUS:-0.5}"' in script
    assert "docker build" not in script.replace("docker build`", "")  # images go through ~/bin/bina-imej.sh


def test_image_context_excludes_secrets():
    ignore = (DEPLOY / ".dockerignore").read_text().split()
    for need in (".env", "state/", "runs/"):
        assert need in ignore


def test_stage_copies_the_deck_byte_for_byte(tmp_path):
    import hashlib
    out = tmp_path / "site"
    deck = ROOT / "docs" / "deck.pdf"
    stage_mod.stage(ROOT / "viewer", out, deck)
    sha = lambda p: hashlib.sha256(p.read_bytes()).hexdigest()  # noqa: E731
    assert sha(out / "deck.pdf") == sha(deck)


def test_stage_refuses_a_deck_that_is_not_a_pdf(tmp_path):
    fake = tmp_path / "deck.pdf"
    fake.write_text("<html>404</html>")
    with pytest.raises(ValueError):
        stage_mod.stage(_site(tmp_path), tmp_path / "out", fake)
    assert not (tmp_path / "out").exists()


def test_deploy_ships_the_deck_and_nginx_serves_it_inline():
    script = (DEPLOY / "deploy.sh").read_text()
    assert "git archive HEAD viewer deploy docs/deck.pdf" in script
    assert '"$SRC/docs/deck.pdf"' in script
    conf = (DEPLOY / "nginx.conf").read_text()
    block = re.search(r"location = /deck\.pdf \{(.*?)\n    \}", conf, re.S).group(1)
    assert "default_type application/pdf;" in block and 'Content-Disposition "inline' in block
    assert 'Cache-Control "no-cache"' in block


def test_every_public_deck_link_is_the_hosted_deck():
    import json
    import tomllib
    url = tomllib.loads((ROOT / "config" / "viewer.toml").read_text(encoding="utf-8"))["links"]["deck"]
    assert url.endswith("/deck.pdf") and url.startswith("https://")
    head = "\n".join((ROOT / "README.md").read_text(encoding="utf-8").splitlines()[:12])
    assert re.search(r'<a href="([^"]+)"><b>deck', head).group(1) == url
    assert f"- Pitch deck: {url}" in (ROOT / "docs" / "submission.md").read_text(encoding="utf-8")
    film = json.loads((ROOT / "video" / "filem.json").read_text(encoding="utf-8"))
    assert film["teks"]["dek"] == "Deck: " + url.removeprefix("https://")


def test_a_missing_file_is_never_cached_long():
    # Regression: /deck.pdf was requested before it existed; the 404 carried max-age=86400 and the CDN kept it for a day.
    conf = (DEPLOY / "nginx.conf").read_text()
    blocks = dict(re.findall(r"location ([^{]*?) ?\{(.*?)\n    \}", conf, re.S))
    for where, body in blocks.items():
        if "max-age" in body or where == "= /deck.pdf":
            assert "try_files $uri @missing;" in body, where
    assert 'add_header Cache-Control "no-store" always;' in blocks["@missing"] and "return 404;" in blocks["@missing"]


def test_every_public_video_link_is_the_configured_video():
    import json
    import tomllib
    links = tomllib.loads((ROOT / "config" / "viewer.toml").read_text(encoding="utf-8"))["links"]
    url = links["video"]
    if not url:  # no upload yet: nothing may point at a video
        return
    assert re.fullmatch(r"https://(youtu\.be/|www\.youtube\.com/watch\?v=)[\w-]{11}", url)
    m, s = divmod(links["video_seconds"], 60)
    label = f"{m} min {s} s"
    head = "\n".join((ROOT / "README.md").read_text(encoding="utf-8").splitlines()[:12])
    first = re.search(r'<a href="([^"]+)"><b>([^<]+)</b></a>', head)
    assert first.groups() == (url, f"▶ demo video, {label}"), "the video is the first link under the tagline"
    assert f"- Video: {url}" in (ROOT / "docs" / "submission.md").read_text(encoding="utf-8")
    slides = json.loads((ROOT / "deck" / "kandungan.json").read_text(encoding="utf-8"))["slaid"]
    assert slides[-1]["poin"][0] == f"Demo video, {label}: {url}"
