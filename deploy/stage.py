"""Stage the static viewer for the image: copy viewer/ and version its local CSS and JS links.

Cloudflare overrides Cache-Control on .css/.js and keeps them for four hours, so index.html links them as
`viewer.css?v=<hash>`: a new file is a new URL. JSON (data, locales) is fetched with `cache: "no-cache"` by viewer.js.

    python3 deploy/stage.py <src viewer dir> <out dir>
"""
from __future__ import annotations

import hashlib
import re
import shutil
import sys
from pathlib import Path

HASH_CHARS = 10
# href="x.css" / src="x.js" with a relative path and no query string yet.
LINK = re.compile(r'''(?P<attr>\b(?:href|src))="(?P<path>(?![a-z]+:|//|/)[^"?#]+\.(?:css|js))"''')


def file_hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()[:HASH_CHARS]


def version_links(html: str, root: Path) -> str:
    def repl(m: re.Match[str]) -> str:
        target = root / m["path"]
        if not target.is_file():
            raise FileNotFoundError(f"index.html links {m['path']}, which is not in {root}")
        return f'{m["attr"]}="{m["path"]}?v={file_hash(target)}"'

    return LINK.sub(repl, html)


def stage(src: Path, out: Path) -> list[str]:
    if out.exists():
        raise FileExistsError(f"{out} exists; stage into a new folder")
    shutil.copytree(src, out)
    changed = []
    for page in sorted(out.glob("*.html")):
        old = page.read_text(encoding="utf-8")
        new = version_links(old, out)
        if new != old:
            page.write_text(new, encoding="utf-8")
            changed.append(page.name)
    return changed


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print(__doc__.strip().splitlines()[-1].strip(), file=sys.stderr)
        return 2
    changed = stage(Path(argv[0]), Path(argv[1]))
    print(f"staged {argv[0]} -> {argv[1]}; versioned links in: {', '.join(changed) or 'none'}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
