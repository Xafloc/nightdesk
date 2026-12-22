"""Print one version's section of CHANGELOG.md, for its GitHub Release entry (owner, item 514).

    python3 scripts/release_notes.py 0.1.77 --repo https://github.com/Xafloc/nightdesk > notes.md
    gh release create v0.1.77 --verify-tag --title "Nightdesk 0.1.77" --notes-file notes.md

--repo makes links to files in the repository (`[SPEC.md](SPEC.md)`) absolute, at that version's tag, since a
Release page does not resolve them. Exit 1 when CHANGELOG.md has no section for that version, or the section is empty.
"""
import re
import sys
from pathlib import Path

CHANGELOG = Path(__file__).resolve().parent.parent / "CHANGELOG.md"


def notes(text: str, version: str) -> str | None:
    """The body under "## <version>" (a suffix such as "(first public release)" is allowed), up to the next "## "."""
    head = re.compile(r"^## " + re.escape(version) + r"(?:\s.*)?$", re.M)
    m = head.search(text)
    if not m:
        return None
    rest = text[m.end():]
    nxt = re.search(r"^## ", rest, re.M)
    body = (rest[:nxt.start()] if nxt else rest).strip()
    return body or None


def absolute(body: str, repo: str, tag: str) -> str:
    """Links to repository files point at the tag; web links and anchors are left alone."""
    return re.sub(r"\]\((?![a-z][a-z0-9+.-]*:|#)([^)\s]+)\)",
                  lambda m: "](" + repo.rstrip("/") + "/blob/" + tag + "/" + m.group(1).lstrip("./") + ")", body)


def main(argv: list[str]) -> int:
    repo = None
    if len(argv) == 3 and argv[1] == "--repo":
        repo = argv[2]
    elif len(argv) != 1:
        print(__doc__.strip(), file=sys.stderr)
        return 2
    version = argv[0].removeprefix("v")
    body = notes(CHANGELOG.read_text(), version)
    if body is None:
        print(f"CHANGELOG.md has no notes for {version}.", file=sys.stderr)
        return 1
    print(absolute(body, repo, "v" + version) if repo else body)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
