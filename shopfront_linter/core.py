"""Deterministic checks for how a repository presents itself.

Everything here reads local files plus metadata the caller supplies
(description, topics, homepage). GitHub settings such as the uploaded
social preview cannot be read from a checkout, so those checks look
for the source image in the repo and say so plainly.
"""
from __future__ import annotations

from html import unescape as _html_unescape
import ipaddress
import json
import os
import re
import stat
import struct
import zlib
from urllib.parse import unquote, urlsplit
from dataclasses import asdict, dataclass, field
from datetime import date
from pathlib import Path

SEVERITIES = ("error", "warning", "info")

KNOWN_CHECKS = frozenset({
    "readme.exists", "readme.title", "readme.length", "readme.install",
    "readme.install-name",
    "readme.example", "readme.licence", "readme.placeholder",
    "readme.image-alt", "readme.local-links",
    "readme.secrets",
    "readme.unsafe-links", "stale.year",
    "stale.version-claim", "licence.exists", "licence.recognised",
    "licence.year", "licence.holder",
    "licence.mismatch",
    "metadata.description", "metadata.topics",
    "metadata.project-files",
    "metadata.homepage", "stale.version-mismatch", "badges.repo",
    "badges.ci", "social-preview.exists", "social-preview.size",
    "social-preview.uploaded", "community.contributing",
    "community.issue-templates", "community.ci",
})

LICENCE_MARKERS = {
    "MIT": "MIT License",
    "Apache-2.0": "Apache License",
    "GPL": "GNU GENERAL PUBLIC LICENSE",
    "LGPL": "GNU LESSER GENERAL PUBLIC LICENSE",
    "BSD": "Redistribution and use in source and binary forms",
    "MPL-2.0": "Mozilla Public License",
    "ISC": "ISC License",
    "Unlicense": "free and unencumbered software released into the public domain",
    # AGPL/EPL/CC0/Boost/EUPL/CDDL/Artistic texts read as
    # unrecognised beside MIT/Apache/GPL, so a correctly
    # licensed repo was told to replace its licence.
    "AGPL": "GNU AFFERO GENERAL PUBLIC LICENSE",
    "EPL": "Eclipse Public License",
    "CC0": "CC0 1.0 Universal",
    "Boost": "Boost Software License",
    "EUPL": "European Union Public Licence",
    "CDDL": "COMMON DEVELOPMENT AND DISTRIBUTION LICENSE",
    "Artistic": "Artistic License",
    # Zlib/WTFPL/CC-BY/GFDL/MS-PL/OFL/UPL and the
    # source-available texts read as unrecognised beside
    # MIT/Apache, so a correctly licensed repo was told
    # to replace its licence. Recognised is not endorsed:
    # SSPL/Elastic/BSL are named so the file is read as
    # the licence it is.
    "Zlib": "zlib license",
    "WTFPL": "DO WHAT THE FUCK YOU WANT TO PUBLIC LICENSE",
    "CC-BY": "Creative Commons Attribution",
    "GFDL": "GNU Free Documentation License",
    "MS-PL": "Microsoft Public License",
    "OFL": "SIL OPEN FONT LICENSE",
    "UPL": "Universal Permissive License",
    "SSPL": "Server Side Public License",
    "Elastic": "Elastic License",
    "BSL": "Business Source License",
    "MIT-0": "MIT No Attribution",
    "Blue Oak": "Blue Oak Model License",
    "PostgreSQL": "PostgreSQL License",
    "PSF": "Python Software Foundation License",
    "0BSD": "Permission to use, copy, modify, and/or "
            "distribute this software for any purpose",
    # Short titles beside the full texts: a LICENSE
    # carrying only "BSD 3-Clause License", "The
    # Unlicense" or "WTFPL" read as unrecognised.
    "Unlicense (title)": "The Unlicense",
    "WTFPL (acronym)": "WTFPL",
    # Short titles without the full text: a LICENSE
    # carrying only "BSD 3-Clause", "X11 License",
    # "GPLv3", "PSF License", "zlib/libpng license",
    # "Creative Commons Zero", "BSD Zero Clause
    # License" or "CDDL" read as unrecognised beside
    # the long titles above.
    "BSD (3-clause short)": "BSD 3-Clause",
    "BSD (2-clause short)": "BSD 2-Clause",
    "BSD (zero clause)": "BSD Zero Clause License",
    "X11": "X11 License",
    "GPL (v2 short)": "GPLv2",
    "GPL (v3 short)": "GPLv3",
    "LGPL (v3 short)": "LGPLv3",
    "AGPL (v3 short)": "AGPLv3",
    "PSF (short)": "PSF License",
    "Zlib (libpng)": "zlib/libpng license",
    "CC0 (zero)": "Creative Commons Zero",
    "CDDL (acronym)": "CDDL",
    "CPL": "Common Public License",
    # More short titles beside the long ones: a LICENSE
    # carrying only "Apache 2.0", "BSD License",
    # "MPL 2.0", "GPL License", "CC BY 4.0",
    # "MIT/X11", "NCSA License", "Microsoft Reciprocal
    # License", "Academic Free License", "Open
    # Software License", "Python License 2.0" or the
    # Lesser/Affero names without GNU read as
    # unrecognised, and "LGPLv2.1" read as GPL.
    "Apache-2.0 (short)": "Apache 2.0",
    "BSD (license)": "BSD License",
    "MPL-2.0 (spaced)": "MPL 2.0",
    "GPL (license)": "GPL License",
    "LGPL (license)": "LGPL License",
    "AGPL (license)": "AGPL License",
    "LGPL (v2 short)": "LGPLv2",
    "CC-BY (spaced)": "CC BY",
    "CC-BY (id)": "CC-BY",
    "X11 (mit)": "MIT/X11",
    "NCSA": "NCSA License",
    "MS-RL": "Microsoft Reciprocal License",
    "AFL": "Academic Free License",
    "OSL": "Open Software License",
    "PSF (python)": "Python License",
    "LGPL (no gnu)": "Lesser General Public License",
    "AGPL (no gnu)": "Affero General Public License",
    # Short titles of licences whose full texts or ids
    # were already read, and the source-available
    # titles beside SSPL/Elastic/BSL: a LICENSE
    # carrying only "Hippocratic License", "Open
    # Database License", "Zope Public License",
    # "Functional Source License" or "CC0 1.0" read
    # as unrecognised. "FreeBSD License" needs its
    # own marker: the BSD marker inside it sits in a
    # longer word and no longer counts.
    "Hippocratic": "Hippocratic License",
    "ODbL": "Open Database License",
    "ZPL": "Zope Public License",
    "APSL": "Apple Public Source License",
    "LPPL": "LaTeX Project Public License",
    "CAL": "Cryptographic Autonomy License",
    "FSL": "Functional Source License",
    "RSAL": "Redis Source Available License",
    "PolyForm": "PolyForm Noncommercial License",
    "PolyForm (small business)":
        "PolyForm Small Business License",
    "Sustainable Use": "Sustainable Use License",
    "Commons Clause": "Commons Clause",
    "OpenSSL": "OpenSSL License",
    "Expat": "Expat License",
    "PHP": "PHP License",
    "Ruby": "Ruby License",
    "IBM": "IBM Public License",
    "ICU": "ICU License",
    "Vim": "Vim License",
    "FreeBSD": "FreeBSD License",
    "NetBSD": "NetBSD License",
    "OpenBSD": "OpenBSD License",
    "CC0 (short)": "CC0 1.0",
}

# A short LICENSE carrying only its SPDX identifier is a
# recognised licence statement, not an unrecognised text.
_SPDX_IDS = {
    "mit", "mit-0", "apache-2.0", "gpl-2.0", "gpl-3.0",
    "lgpl-2.1", "lgpl-3.0", "agpl-3.0", "bsd-2-clause",
    "bsd-3-clause", "mpl-2.0", "isc", "unlicense", "cc0-1.0",
    "epl-1.0", "epl-2.0", "eupl-1.2", "cddl-1.0",
    "artistic-2.0", "zlib", "wtfpl", "0bsd", "bsl-1.0",
    "ofl-1.1", "upl-1.0", "ms-pl", "postgresql",
    "python-2.0", "cc-by-4.0", "cc-by-sa-4.0",
    # Blue Oak, GFDL, the CC-NC/ND variants and
    # LGPL-2.0 are the same statement under ids the
    # set did not carry; their full texts recognised.
    "blueoak-1.0.0", "gfdl-1.3", "gfdl-1.2",
    "cc-by-nc-4.0", "cc-by-nd-4.0", "cc-by-nc-sa-4.0",
    "cc-by-nc-nd-4.0", "lgpl-2.0", "mpl-1.1", "x11", "cpl-1.0",
    # The reciprocal/academic/open-software ids, the
    # one-clause BSD, Apache 1.1 and PSF 2.0 are the
    # same statement under ids the set did not carry.
    "ms-rl", "afl-3.0", "osl-3.0", "ncsa",
    "bsd-1-clause", "apache-1.1", "psf-2.0",
    # The versioned ids of licences already read by
    # full text or bare acronym: a LICENSE carrying
    # only "SSPL-1.0", "Elastic-2.0", "BUSL-1.1" or
    # "Hippocratic-2.1" read as unrecognised beside
    # "SSPL"/"Elastic License"/"Business Source
    # License", in the SPDX-prefixed form too.
    "sspl-1.0", "elastic-2.0", "busl-1.1",
    "hippocratic-2.1", "odbl-1.0", "zpl-2.1",
    "apsl-2.0", "lppl-1.3c", "cal-1.0",
    "fsl-1.1-mit", "fsl-1.1-alv2", "rsalv2",
    "polyform-noncommercial-1.0.0",
    "polyform-small-business-1.0.0",
    "openssl", "php-3.01", "ruby", "ibm-ppl",
    "vim", "icu",
}


def _licence_recognised(text):
    # A marker inside an HTML comment is not the licence:
    # "<!-- MIT License -->" over a proprietary text read
    # as MIT and passed every licence check.
    text = _strip_html_comments(text)
    # The British spelling is the same licence name: a
    # LICENSE carrying "MIT Licence", "Apache Licence
    # 2.0" or "GNU General Public Licence" read as
    # unrecognised beside its License twin. Fold both
    # the text and the markers (the EUPL marker is
    # spelled Licence) to one spelling.
    lowered = text.lower().replace("licence", "license")
    # A marker named only to deny it is not the licence:
    # "This is NOT the MIT License. All rights reserved"
    # and "Formerly released under the MIT License; now
    # proprietary" both read as MIT and passed every
    # licence check. A name counts only when at least one
    # occurrence is not negated in its own sentence.
    def _marker_counts(marker):
        start = 0
        while True:
            index = lowered.find(marker, start)
            if index == -1:
                return False
            # A marker inside a longer word is that word,
            # not this licence: "LGPLv2.1" read as GPL
            # because "GPLv2" sits inside it, and "LGPL
            # License" read as GPL the same way.
            if index and lowered[index - 1].isalnum():
                start = index + len(marker)
                continue
            # A comma ends the clause too: "Formerly MIT
            # License, now Apache License" negates only
            # the first name.
            before = lowered[max(
                lowered.rfind(mark, 0, index)
                for mark in (".", ";", "\n", ",")) + 1:index]
            # A "but" ends the denied clause too: "Not MIT
            # License but Apache License" read as neither,
            # because the negation reached across it.
            before = re.split(r"\bbut\b", before)[-1]
            after = lowered[index + len(marker):]
            after = after[:min(
                (after.find(mark) for mark in (".", ";", "\n")
                 if after.find(mark) != -1),
                default=len(after))]
            if not re.search(
                    r"\b(?:not|never|no longer|formerly|"
                    r"previously|isn'?t|wasn'?t)\b[^.]{0,60}$",
                    before) and not re.search(
                    r"^\W{0,20}(?:no longer|does not apply|"
                    r"has been (?:revoked|withdrawn|replaced)|"
                    r"is (?:revoked|withdrawn))\b", after):
                return True
            start = index + len(marker)

    names = [name for name, marker in LICENCE_MARKERS.items()
             if _marker_counts(
                 marker.lower().replace("licence", "license"))]
    # A parenthesised expression ("(MIT OR Apache-2.0)")
    # is the same identifier statement.
    match = re.search(
        r"spdx-license-identifier:\s*\(?([A-Za-z0-9.+-]+)",
        lowered)
    if match:
        # GPL-3.0-only / LGPL-3.0-or-later are the current
        # SPDX spellings; the bare ids alone read as
        # unrecognised.
        spdx = re.sub(r"-(?:only|or-later)$", "", match.group(1))
        if spdx in _SPDX_IDS:
            names.append("SPDX " + spdx)
        # An expression names every licence in it:
        # "MIT OR Apache-2.0" recognised only MIT, so a
        # declared Apache-2.0 read as a mismatch.
        rest = lowered[match.end():].splitlines()[0] \
            if lowered[match.end():] else ""
        tokens = re.findall(r"[a-z0-9.+-]+", rest)
        unknown = False
        skip_next = False
        for extra in tokens:
            if skip_next:
                # A WITH exception id is part of the
                # licence it follows, not a second grant.
                skip_next = False
                continue
            if extra == "with":
                skip_next = True
                continue
            if extra in ("or", "and"):
                continue
            extra = re.sub(r"-(?:only|or-later)$", "", extra)
            if extra in _SPDX_IDS:
                names.append("SPDX " + extra)
            else:
                unknown = True
        if unknown:
            # Half the expression names terms this reader
            # cannot see; the known half alone is not the
            # licence.
            return []
    # A LICENSE carrying only its identifier ("MIT",
    # "License: Apache-2.0") is the same statement with
    # no prefix; whole-file only, so prose stays prose.
    bare = re.sub(r"(?i)^licen[cs]e\s*[:=]\s*", "",
                  text.strip().strip("()")).strip().lower()
    bare = re.sub(r"-(?:only|or-later)$", "", bare)
    # A bare acronym is the same statement: a LICENSE
    # carrying only "GPL", "LGPL", "MPL", "BSD" or
    # "SSPL" read as unrecognised beside its versioned
    # identifier. Whole-file only, family name returned
    # so the mismatch check reads it as that family.
    bare_family = {
        "gpl": "GPL", "lgpl": "LGPL", "agpl": "AGPL",
        "mpl": "MPL-2.0", "epl": "EPL", "eupl": "EUPL",
        "sspl": "SSPL", "ofl": "OFL", "upl": "UPL",
        "bsd": "BSD", "cddl": "CDDL", "cpl": "CPL",
        "cc0": "CC0",
    }.get(bare)
    if bare_family:
        names.append(bare_family)
    elif bare in _SPDX_IDS:
        names.append("SPDX " + bare)
    else:
        # The bare expression is the same statement:
        # a LICENSE carrying only "MIT OR Apache-2.0"
        # (or "License: MIT OR Apache-2.0") read as
        # unrecognised beside its SPDX-prefixed twin.
        # Whole-file only, every token an identifier or
        # an operator, so prose stays prose.
        tokens = [re.sub(r"-(?:only|or-later)$", "",
                         token.strip("()"))
                  for token in bare.split()]
        ids = [token for token in tokens
               if token not in ("or", "and", "with")]
        if len(ids) > 1 and all(
                token in _SPDX_IDS for token in ids):
            names.extend("SPDX " + token for token in ids)
    return names

PLACEHOLDER_PATTERNS = [
    (r"\bTODO\b", "TODO left in the README"),
    (r"\bFIXME\b", "FIXME left in the README"),
    (r"\bTBD\b", "TBD left in the README"),
    (r"\bTBC\b", "TBC left in the README"),
    (r"under construction", "'Under construction' claim"),
    (r"\[insert[^\]]*\]", "Unfilled [insert ...] placeholder"),
    (r"lorem ipsum", "Lorem ipsum placeholder text"),
    (r"coming soon", "'Coming soon' claim — check it is still true"),
    (r"example\.com", "example.com placeholder link"),
    (r"<your[-_ ]", "Unfilled <your-...> placeholder"),
    (r"\bXXX+\b", "XXX placeholder"),
    # Template and fill-in placeholders beside TODO:
    # {{ project_name }}, YOUR_NAME_HERE, changeme,
    # replace-me and [Your Name] all shipped unflagged.
    (r"\{\{[^}]{1,500}\}\}", "Unfilled {{...}} template placeholder"),
    (r"(?-i:\bYOUR_[A-Z0-9_]+\b)", "Unfilled YOUR_... placeholder"),
    (r"\byour[-_][a-z0-9_-]*[-_]here\b",
     "Unfilled your-...-here placeholder"),
    (r"\bchange ?me\b", "'changeme' placeholder"),
    (r"\breplace[- ]me\b", "'replace-me' placeholder"),
    (r"\[your[^\]]*\]", "Unfilled [Your ...] placeholder"),
    (r"\binsert\b[^.\n]{0,40}\bhere\b",
     "'Insert ... here' placeholder"),
    # The other template spellings: ${NAME}, %NAME%,
    # __NAME__, your_name, your-username in a URL,
    # OWNER/REPO, example.org and fill-in prose all
    # shipped unflagged beside {{...}}.
    (r"\$\{[A-Za-z_][A-Za-z0-9_]*\}",
     "Unfilled ${...} template placeholder"),
    (r"(?-i:%[A-Z][A-Z0-9_]{2,}%)",
     "Unfilled %NAME% template placeholder"),
    (r"(?-i:__[A-Z][A-Z0-9_]*__)",
     "Unfilled __NAME__ template placeholder"),
    (r"\byour[_-](?:name|username|org|repo|project|site|"
     r"email|domain)\b", "Unfilled your-... placeholder"),
    (r"\byour name here\b", "'Your name here' placeholder"),
    (r"example\.(?:org|net)\b",
     "example.org/net placeholder link"),
    (r"(?-i:\bOWNER/REPO\b)", "OWNER/REPO placeholder"),
    (r"<insert\b[^>]{0,500}>", "Unfilled <insert ...> placeholder"),
    (r"\bfill in\b", "'Fill in' placeholder prose"),
    (r"\breplace this\b", "'Replace this' placeholder prose"),
    (r"\badd your\b[^.\n]{0,40}\bhere\b",
     "'Add your ... here' placeholder"),
    (r"\b(?:placeholder|sample|dummy) (?:text|content)\b",
     "Placeholder/sample text left in the README"),
    (r"\bwork in progress\b", "'Work in progress' claim"),
    (r"(?-i:\bWIP\b)", "WIP claim left in the README"),
]


@dataclass
class Finding:
    check: str
    severity: str
    message: str
    fix: str = ""


@dataclass
class Report:
    root: str
    findings: list = field(default_factory=list)
    checks_run: int = 0
    disabled: list = field(default_factory=list)
    evaluated: set = field(default_factory=set, repr=False)

    def ran(self, *checks):
        # Named, not counted by hand: the hand count said 20
        # checks on a repo where all 26 known checks ran, and
        # disabled checks still counted as run.
        self.evaluated.update(checks)
        self.checks_run = len(self.evaluated)

    def add(self, check, severity, message, fix=""):
        assert severity in SEVERITIES
        self.findings.append(Finding(check, severity, message, fix))

    @property
    def errors(self):
        return [f for f in self.findings if f.severity == "error"]

    @property
    def warnings(self):
        return [f for f in self.findings if f.severity == "warning"]

    @property
    def score(self):
        """100 minus weighted findings, floored at 0. A guide, not a grade."""
        # No check ran and nothing was found is not a clean
        # 100: disabling every check that would have run
        # scored a bare repository 100/100 and passed a
        # --min-score gate on checks nobody performed.
        if not self.checks_run and not self.findings:
            return 0
        penalty = len(self.errors) * 15 + len(self.warnings) * 5
        penalty += len([f for f in self.findings if f.severity == "info"])
        score = max(0, 100 - penalty)
        # Keeping one passing check and disabling the other
        # 31 scored 100/100 and passed a --min-score 99 gate:
        # the headline claimed the whole shopfront on the
        # strength of one check. Cap the score at the share
        # of evaluated checks that actually ran, so switching
        # checks off cannot buy points. Disabling a check that
        # never evaluated for this repo costs nothing.
        if self.disabled and self.evaluated:
            cap = 100 * self.checks_run // len(self.evaluated)
            score = min(score, cap)
        return score

    def to_dict(self):
        return {
            "root": self.root,
            "score": self.score,
            "checks_run": self.checks_run,
            "disabled": list(self.disabled),
            "errors": len(self.errors),
            "warnings": len(self.warnings),
            "findings": [asdict(f) for f in self.findings],
        }


def _is_private_ip(host: str) -> bool:
    """A homepage on a private, loopback or documentation IP
    is a link no visitor can use, like localhost — and
    192.168.x.x passed in silence."""
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        # inet_aton spellings are the same address to a
        # browser: 0x7f.0.0.1 and 2130706433 are loopback,
        # and both passed as public hostnames.
        if not re.fullmatch(r"[0-9a-fx.]+", host) \
                or not any(char.isdigit() for char in host):
            return False
        import socket

        try:
            address = ipaddress.ip_address(
                socket.inet_ntoa(socket.inet_aton(host)))
        except (OSError, ValueError):
            return False
    # is_global is False for the CGNAT shared range
    # (100.64.0.0/10) that is_private does not cover: a
    # homepage there is no more reachable than 192.168.x.x.
    return (address.is_private or address.is_loopback
            or address.is_link_local or address.is_reserved
            or address.is_unspecified
            or not address.is_global)


def _read(path: Path) -> str:
    # Regular files only, bounded: a FIFO named
    # pyproject.toml (or linked from the README as a .md
    # anchor target) blocked the lint forever on open, and
    # a huge README was held whole in memory before any
    # bounded regex ran. O_NONBLOCK plus the fstat check
    # covers a swap between any earlier is_file test and
    # this open. No shopfront file needs more than the cap
    # to judge; past it the head is what is checked.
    try:
        fd = os.open(path, os.O_RDONLY
                     | getattr(os, "O_NONBLOCK", 0))
    except OSError:
        return ""
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            return ""
        with os.fdopen(fd, "rb") as handle:
            fd = None
            return handle.read(8_000_000).decode(
                "utf-8", errors="replace")
    except OSError:
        return ""
    finally:
        if fd is not None:
            os.close(fd)


def _inside(root: Path, path: Path) -> bool:
    """True when path resolves inside the checkout. A README
    symlinked to a file outside the repo renders on this
    machine and is a broken link for every GitHub visitor;
    it counted as present."""
    try:
        resolved = path.resolve()
        root_resolved = root.resolve()
    except OSError:
        return False
    return resolved == root_resolved or root_resolved in resolved.parents


def _strip_html_comments(text: str) -> str:
    """Remove HTML comments in one linear pass.

    The regex form rescanned to end of file from every
    unclosed "<!--": a README of repeated comment openers
    took seconds per check that stripped them. An unclosed
    comment quotes the rest of the file, as GitHub renders
    it, so it is dropped whole."""
    parts = []
    start = 0
    while True:
        open_at = text.find("<!--", start)
        if open_at == -1:
            parts.append(text[start:])
            return "".join(parts)
        parts.append(text[start:open_at])
        close_at = text.find("-->", open_at + 4)
        if close_at == -1:
            return "".join(parts)
        start = close_at + 3


def _prose(text: str) -> str:
    """Markdown with fenced code and HTML comments removed.

    Only ``` fences were stripped: a badge, title, TODO or
    broken link quoted in a ~~~ fence or an HTML comment
    counted as prose a visitor sees, flagging tidy READMEs
    and satisfying checks the page never shows. An unclosed
    fence quotes the rest of the file, as GitHub renders it."""
    text = _strip_html_comments(text)
    lines = []
    fence_char = None
    fence_len = 0
    prev_blank = True
    prev_indented_code = False
    in_list = False
    for line in text.splitlines():
        match = re.match(r"^\s{0,3}(`{3,}|~{3,})", line)
        if fence_char is None:
            if match:
                fence_char = match.group(1)[0]
                fence_len = len(match.group(1))
                prev_blank = False
                prev_indented_code = False
                continue
            # An indented code block (four spaces after a
            # blank line) renders as code exactly like a
            # fence: a TODO or broken link quoted in one
            # flagged a tidy README. Indented list content
            # is prose and stays.
            indented = line.startswith(("    ", "\t"))
            if indented and line.strip() and not in_list \
                    and (prev_blank or prev_indented_code):
                prev_indented_code = True
                prev_blank = False
                continue
            if re.match(r"^\s{0,3}(?:[-*+]|\d+[.)])\s", line):
                in_list = True
            elif line.startswith("#") or (
                    prev_blank and line.strip() and not indented):
                in_list = False
            prev_blank = not line.strip()
            prev_indented_code = False
            lines.append(line)
        elif match and match.group(1)[0] == fence_char \
                and len(match.group(1)) >= fence_len:
            fence_char = None
            prev_blank = False
    return "\n".join(lines)


def _first(root: Path, names):
    for name in names:
        candidate = root / name
        if candidate.is_file() and _inside(root, candidate):
            return candidate
    # GitHub renders readme.md and contributing.md: the exact
    # capitalised names only were found on a case-sensitive
    # filesystem, so Linux CI called those repos README-less.
    wanted = {name.lower(): name for name in names}
    for directory in (root, root / ".github", root / "docs"):
        try:
            entries = list(directory.iterdir())
        except OSError:
            continue
        for entry in sorted(entries, key=lambda e: e.name.lower()):
            relative = entry.relative_to(root).as_posix()
            if relative.lower() in wanted and entry.is_file() \
                    and _inside(root, entry):
                return entry
    return None


def _png_size(path: Path):
    """(width, height) from a PNG header, or None. No image library needed.

    The first chunk must actually be a 13-byte IHDR with a
    matching CRC: the signature plus eight junk bytes and two
    numbers at the dimension offsets read as a 1280x640 preview
    that no browser would render."""
    try:
        # The header only: read_bytes() held a huge preview
        # whole in memory to look at its first 33 bytes,
        # beside the bounded JPEG/GIF reads.
        with path.open("rb") as handle:
            head = handle.read(33)
    except OSError:
        return None
    if len(head) < 33 or head[:8] != b"\x89PNG\r\n\x1a\n":
        return None
    if struct.unpack(">I", head[8:12])[0] != 13 \
            or head[12:16] != b"IHDR":
        return None
    if zlib.crc32(head[12:29]) & 0xFFFFFFFF \
            != struct.unpack(">I", head[29:33])[0]:
        return None
    width, height = struct.unpack(">II", head[16:24])
    # The rest of IHDR must be a PNG a browser would render:
    # bit depth 99 / colour type 99 with a correct CRC read as
    # a 1280x640 preview. Valid depth/colour pairs per spec,
    # compression and filter methods are 0, interlace 0 or 1.
    bit_depth, colour, compression, filter_method, interlace = head[24:29]
    valid_depths = {0: (1, 2, 4, 8, 16), 2: (8, 16), 3: (1, 2, 4, 8),
                    4: (8, 16), 6: (8, 16)}
    if bit_depth not in valid_depths.get(colour, ()) \
            or compression != 0 or filter_method != 0 \
            or interlace not in (0, 1):
        return None
    if not (0 < width < 2**31 and 0 < height < 2**31):
        return None
    # A header is not an image: IHDR+IEND with no IDAT (33-45
    # bytes) read as a perfect 1280x640 preview and renders as
    # nothing. Walk the chunks — seeking past their data, so a
    # huge file costs no memory — and require image data and
    # the terminating IEND inside the file.
    try:
        file_size = path.stat().st_size
        offset = 8
        idat = bytearray()
        with path.open("rb") as handle:
            while offset + 8 <= file_size:
                handle.seek(offset)
                header = handle.read(8)
                if len(header) < 8:
                    return None
                length = struct.unpack(">I", header[:4])[0]
                kind = header[4:8]
                if offset + 12 + length > file_size:
                    return None
                if kind == b"IDAT" and length > 0:
                    # An empty IDAT is no image data: IHDR,
                    # a zero-length IDAT and IEND read as a
                    # perfect preview and render as nothing.
                    # Garbage IDAT bytes, a bad IDAT CRC and
                    # a valid zlib stream for a 1x1 image
                    # under a 1280x640 IHDR read the same
                    # way: the header was trusted and the
                    # image data never read.
                    if len(idat) + length > 16 * 1024 * 1024:
                        return None
                    handle.seek(offset + 8)
                    data = handle.read(length)
                    crc = handle.read(4)
                    if len(data) != length or len(crc) != 4 \
                            or zlib.crc32(kind + data) \
                            & 0xFFFFFFFF != struct.unpack(
                                ">I", crc)[0]:
                        return None
                    idat += data
                elif kind == b"IEND":
                    if not idat:
                        return None
                    channels = {0: 1, 2: 3, 3: 1, 4: 2,
                                6: 4}[colour]
                    row = (width * channels * bit_depth
                           + 7) // 8
                    expected = height * (1 + row)
                    cap = min(expected + 1, 64 * 1024 * 1024)
                    try:
                        stream = zlib.decompressobj()
                        out = stream.decompress(
                            bytes(idat), cap)
                    except zlib.error:
                        return None
                    if not interlace and expected <= cap:
                        if len(out) != expected \
                                or not stream.eof:
                            return None
                    elif not out:
                        return None
                    return (width, height)
                offset += 12 + length
    except OSError:
        return None
    return None


def _jpeg_size(path: Path):
    """(width, height) from a JPEG start-of-frame marker, or None."""
    try:
        with path.open("rb") as handle:
            data = handle.read(2_000_000)
    except OSError:
        return None
    if data[:2] != b"\xff\xd8":
        return None
    i = 2
    size = None
    while i + 9 < len(data):
        if data[i] != 0xFF:
            return None
        marker = data[i + 1]
        length = struct.unpack(">H", data[i + 2:i + 4])[0]
        # A segment length under 2, or one running past the end
        # of the file, is not a JPEG header to trust dimensions
        # from — a truncated SOF still carried plausible numbers.
        if length < 2 or i + 2 + length > len(data):
            return None
        if marker in (0xC0, 0xC1, 0xC2):
            if length < 8:
                return None
            height, width = struct.unpack(">HH", data[i + 5:i + 9])
            if not width or not height:
                return None
            size = (width, height)
        elif marker == 0xDA:  # start of scan: actual image data
            # A start-of-frame plus a scan header and an
            # immediate end-of-image marker read as a
            # perfect preview with no image in it. The
            # entropy-coded data must exist and the scan
            # must terminate at EOI (FF00 is a stuffed FF,
            # FFD0-D7 are restart markers).
            if size is None:
                return None
            scan = data[i + 2 + length:]
            pos = 0
            while pos + 1 < len(scan):
                if scan[pos] != 0xFF:
                    pos += 1
                    continue
                following = scan[pos + 1]
                if following == 0x00 or \
                        0xD0 <= following <= 0xD7:
                    pos += 2
                    continue
                if following == 0xD9:
                    return size if pos > 0 else None
                if following == 0xFF:
                    pos += 1
                    continue
                return None
            return None
        elif marker == 0xD9:  # end of image before any scan
            return None
        i += 2 + length
    return None


def _gif_size(path: Path):
    """(width, height) from a GIF header with an image in it."""
    try:
        # Bounded read: a social preview over GitHub's 1 MB
        # upload limit is already flagged, and reading a
        # huge file whole to find its header is memory a
        # lint should not spend.
        with path.open("rb") as handle:
            data = handle.read(2_000_000)
    except OSError:
        return None
    if len(data) < 14 or data[:6] not in (b"GIF87a", b"GIF89a"):
        return None
    width, height = struct.unpack("<HH", data[6:10])
    if not width or not height:
        return None
    # Walk the blocks: a comma byte inside a comment
    # extension is not an image descriptor, and a header
    # plus comment read as a perfect preview.
    offset = 13
    if data[10] & 0x80:  # global colour table
        offset += 3 * (2 ** ((data[10] & 0x07) + 1))
    while offset < len(data):
        marker = data[offset]
        if marker == 0x2C:  # image descriptor
            # A descriptor and a trailer with no image
            # data read as a perfect preview. The LZW
            # minimum code size and at least one data
            # sub-block must follow the descriptor.
            if offset + 10 > len(data):
                return None
            packed = data[offset + 9]
            pos = offset + 10
            if packed & 0x80:
                pos += 3 * (2 ** ((packed & 0x07) + 1))
            if pos >= len(data) or not 2 <= data[pos] <= 8:
                return None
            pos += 1
            seen_data = False
            while pos < len(data):
                block = data[pos]
                pos += 1
                if block == 0:
                    return (width, height) if seen_data \
                        else None
                if pos + block > len(data):
                    return None
                seen_data = True
                pos += block
            return None
        if marker == 0x3B:  # trailer before any image
            return None
        if marker != 0x21:  # not an extension either
            return None
        offset += 2  # extension introducer and label
        while offset < len(data):
            block = data[offset]
            offset += 1
            if block == 0:
                break
            offset += block
    return None


def _image_size(path: Path):
    return _png_size(path) or _jpeg_size(path) or _gif_size(path)


def _project_metadata(root: Path):
    """(metadata, problems) from pyproject.toml / package.json.

    A project file that cannot be parsed was silently
    treated as no metadata: the description, version and
    licence checks that read it simply did not run, and a
    repository with a broken package.json scored exactly
    like a sound one. The caller reports the problem.
    """
    meta = {}
    problems = []
    pyproject_path = root / "pyproject.toml"
    if pyproject_path.exists() or pyproject_path.is_symlink():
        if not pyproject_path.is_file() \
                or not _inside(root, pyproject_path):
            problems.append("pyproject.toml")
        else:
            try:
                import tomllib
            except ImportError:  # Python 3.10
                try:
                    import tomli as tomllib
                except ImportError:
                    tomllib = None
            if tomllib is not None:
                try:
                    tomllib.loads(_read(pyproject_path))
                except (OSError, ValueError):
                    problems.append("pyproject.toml")
            else:
                for raw in _read(pyproject_path).splitlines():
                    line = raw.strip()
                    if line and not line.startswith('#') and ((line.startswith('[') and not line.endswith(']')) or re.match(r"[A-Za-z0-9_.-]+\s*=\s*(#.*)?$", line)):
                        problems.append("pyproject.toml")
                        break
    pyproject = _read(pyproject_path) \
        if _inside(root, pyproject_path) else ""
    # Section-aware: a version under [tool.other] or a
    # description under [build-system] is not the project's,
    # and reading it invented a version mismatch against the
    # README. Single-quoted TOML strings count too.
    section = ""
    for line in pyproject.splitlines():
        header = re.match(r"^\s*\[([^\]]+)\]\s*$", line)
        if header:
            section = header.group(1).strip()
            continue
        if section in ("project.urls", "tool.poetry.urls"):
            # The standard PEP 621 home for a homepage is
            # [project.urls] Homepage = "..."; reading only a
            # bare homepage key called those projects
            # homepage-less.
            match = re.match(
                r"""^\s*homepage\s*=\s*(?:"([^"]+)"|'([^']+)')""",
                line, re.I)
            if match:
                meta.setdefault(
                    "homepage", match.group(1) or match.group(2))
            continue
        if section not in ("project", "tool.poetry"):
            continue
        match = re.match(
            r"""^\s*(description|version|homepage)\s*=\s*"""
            r"""(?:"([^"]+)"|'([^']+)')""", line)
        if match:
            meta.setdefault(match.group(1),
                            match.group(2) or match.group(3))
        # The distribution name, so the README install
        # command can be read against it.
        match = re.match(
            r"""^\s*name\s*=\s*(?:"([^"]+)"|'([^']+)')""",
            line)
        if match:
            meta.setdefault(
                "python_name",
                match.group(1) or match.group(2))
        # license = "MIT" and license = {text = "MIT"} are
        # the declared licence beside the LICENSE file.
        match = re.match(
            r"""^\s*licen[cs]e\s*=\s*(?:\{[^}]*text\s*=\s*)?"""
            r"""(?:"([^"]+)"|'([^']+)')""", line)
        if match:
            meta.setdefault("licence",
                            match.group(1) or match.group(2))
    package = root / "package.json"
    if (package.exists() or package.is_symlink()) and (
            not package.is_file()
            or not _inside(root, package)):
        problems.append("package.json")
    if package.is_file() and _inside(root, package):
        def _no_duplicates(pairs):
            obj = {}
            for key, value in pairs:
                if key in obj:
                    raise ValueError(f"duplicate key {key!r}")
                obj[key] = value
            return obj

        def _no_constants(name):
            raise ValueError(f"non-JSON constant {name}")

        try:
            data = json.loads(
                _read(package), object_pairs_hook=_no_duplicates,
                parse_constant=_no_constants)
        except ValueError:
            # Duplicate version keys kept the last copy and
            # invented a README mismatch from it; the file
            # is reported unreadable instead of read as
            # no metadata at all.
            problems.append("package.json")
            data = {}
        if not isinstance(data, dict):
            # A package.json holding a list or a string
            # crashed the whole lint on data.get.
            problems.append("package.json")
            data = {}
        for key in ("description", "version", "homepage"):
            if isinstance(data.get(key), str):
                meta.setdefault(key, data[key])
        if isinstance(data.get("license"), str):
            meta.setdefault("licence", data["license"])
        if isinstance(data.get("name"), str):
            meta.setdefault("node_name", data["name"])
    return meta, problems


def _visible(text: str) -> str:
    """Text a visitor actually reads: image alt and link
    text count, the markup and invisible characters do not.
    An image-only "# ![](x.png)" heading and a description
    of zero-width spaces both read as present and show
    nothing."""
    text = re.sub(r"!\[([^\]]{0,500})\]\([^)]{0,2000}\)", r"\1", text)
    text = re.sub(r"\[([^\]]{0,500})\]\([^)]{0,2000}\)", r"\1", text)
    text = re.sub(r"<[^>]{1,2000}>", "", text)
    text = "".join(
        char for char in text
        if ord(char) not in (0x200B, 0x200E, 0x200F, 0x00AD,
                             0x180E, 0xFEFF, 0x061C)
        and not 0x2060 <= ord(char) <= 0x2064
        and not 0x202A <= ord(char) <= 0x202E
        and not 0x2066 <= ord(char) <= 0x2069)
    return text.strip()


def check_readme(root: Path, report: Report, today: date):
    # GitHub renders a README from the root, .github/ or docs/;
    # looking only at the root called a repo with a perfectly
    # visible .github/README.md README-less.
    # GitHub also renders AsciiDoc, Org, Creole, Textile,
    # MediaWiki, Pod and RDoc READMEs: a repo whose only
    # README was README.adoc read as README-less.
    readme_names = [
        f"{prefix}README{ext}"
        for prefix in ("", ".github/", "docs/")
        for ext in (".md", ".markdown", ".rst", ".txt", "",
                    ".adoc", ".asciidoc", ".org", ".creole",
                    ".textile", ".mediawiki", ".pod", ".rdoc")]
    readme = _first(root, readme_names)
    report.ran("readme.exists")
    if readme is None:
        report.add("readme.exists", "error", "No README found",
                   "Add README.md saying what this is and how to use it.")
        return ""
    text = _read(readme)
    report.ran("readme.title", "readme.length", "readme.install",
               "readme.install-name",
               "readme.example", "readme.licence",
               "readme.placeholder", "readme.image-alt",
               "readme.secrets")
    # A credential pasted into the README publishes to
    # every visitor and every clone: a ghp_ token, an
    # AKIA key id, a private-key block and an
    # API_KEY=... line in a fenced example all scored
    # as a tidy shopfront, because only links carrying
    # credentials were read. High-confidence shapes
    # and labelled assignments only, placeholder
    # values stay documentation, and the finding never
    # quotes the secret back.
    secret_shapes = (
        r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY(?: BLOCK)?-----"
        r"|\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9_\-]{20,}\b"
        r"|\bgithub_pat_[A-Za-z0-9_]{20,}\b"
        r"|\bglpat-[A-Za-z0-9_\-]{16,}\b"
        r"|\bxox[baprs]-[A-Za-z0-9\-]{10,}\b"
        r"|\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"
        r"|\bAIza[A-Za-z0-9_\-]{20,}\b"
        r"|\bsk-(?:proj-|ant-)?[A-Za-z0-9_\-]{20,}\b"
        r"|\bnpm_[A-Za-z0-9]{20,}\b"
        # A Stripe secret/restricted key and a webhook
        # signing secret are the same pasted credential
        # as the shapes above (the publishable pk_ form
        # is not a secret and stays clean), and a Slack
        # or Discord webhook URL pasted as plain text —
        # not as a link the unsafe-link check reads —
        # is a posting credential in the README.
        r"|\b(?:sk|rk)_(?:live|test)_[A-Za-z0-9]{16,}\b"
        r"|\bwhsec_[A-Za-z0-9]{16,}\b"
        r"|hooks\.slack(?:-gov)?\.com/services/"
        r"[A-Za-z0-9/_\-]{16,}"
        r"|discord(?:app)?\.com/api/(?:v\d+/)?webhooks/"
        r"[A-Za-z0-9/_\-]{16,}"
        # A bare JWT is a bearer credential with no
        # label: an eyJ header, payload and signature
        # pasted into the README scored as a tidy
        # shopfront beside the shapes above. The
        # signature segment is required, so an unsigned
        # alg=none example stays documentation.
        r"|\beyJ[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}"
        r"\.[A-Za-z0-9_\-]{8,}\b"
        # Encrypted blocks and bech32 secret keys have
        # no PRIVATE KEY wording: an age identity or
        # encrypted file, a git-crypt key block, an
        # OpenVPN static key, an Ansible Vault header,
        # a SOPS encrypted value, a Nostr nsec and a
        # WireGuard PrivateKey/PresharedKey assignment
        # all scored as a tidy shopfront. The public
        # twins (age1 recipient, npub, WireGuard
        # PublicKey) are meant to be shared and stay
        # clean, as does a placeholder value.
        r"|(?i:-----BEGIN (?:AGE ENCRYPTED FILE"
        r"|GITCRYPTKEY|OPENVPN STATIC KEY V1)-----)"
        r"|(?i:\bAGE-SECRET-KEY-1[0-9A-Z]{50,}\b)"
        r"|(?i:\bAGE-PLUGIN-[A-Z0-9]+-1[0-9A-Z]{40,}\b)"
        r"|(?i:\bnsec1"
        r"[qpzry9x8gf2tvdw0s3jn54khce6mua7l]{58}\b)"
        r"|(?i:\bncryptsec1"
        r"[qpzry9x8gf2tvdw0s3jn54khce6mua7l]{50,}\b)"
        r"|\$ANSIBLE_VAULT;[0-9.]+;AES256\b"
        r"|\bENC\[AES256_GCM,data:[^\]]+\]"
        r"|\b(?:PrivateKey|PresharedKey)\s*=\s*"
        r"[A-Za-z0-9+/]{42,44}={0,2}\b"
        # An extended private key is the whole wallet
        # tree, under any of its script-type or coin
        # prefixes; it scored as a tidy shopfront beside
        # the bech32 keys above. The public twins
        # (xpub, zpub) are watch-only and stay clean.
        r"|\b(?:xprv|yprv|zprv|Yprv|Zprv|tprv|uprv|vprv"
        r"|Ltpv|Mtpv|dgpv)[1-9A-HJ-NP-Za-km-z]{50,}\b")
    secrets_found = len([
        match for match in re.findall(secret_shapes, text)
        if not any(word in match.lower() for word in (
            "example", "your", "placeholder"))
        # The documented webhook example (T00000000/
        # B00000000/XXXX...) is a placeholder, not a
        # posting credential; a real key shape that
        # happens to contain XXXX still counts.
        and not (".com/" in match and any(
            word in match.lower()
            for word in ("xxxx", "00000000")))
        # The jwt.io example token is documentation,
        # not a credential to rotate; any other signed
        # JWT still counts.
        and match != (
            "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9"
            ".eyJzdWIiOiIxMjM0NTY3ODkwIiwibmFtZSI6"
            "IkpvaG4gRG9lIiwiaWF0IjoxNTE2MjM5MDIyfQ"
            ".SflKxwRJSMeKKF2QT4fwpMeJf36POk6yJV_"
            "adQssw5c")])
    # A payment card number pasted into the README is
    # the same publication as a key, and scored tidy
    # beside the shapes above. Luhn plus a card-scheme
    # prefix only, so order numbers and dates stay
    # prose, and the documented test cards (4242...,
    # 4111..., the Amex/Discover/JCB test numbers) are
    # examples, not a credential to rotate. The finding
    # counts them; it never quotes the number back.
    _test_cards = {
        "4242424242424242", "4111111111111111",
        "4012888888881881", "4000056655665556",
        "5555555555554444", "5105105105105100",
        "5500005555555559", "2223003122003222",
        "378282246310005", "371449635398431",
        "378734493671000", "6011111111111117",
        "6011000990139424", "3530111333300000",
        "3566002020360505", "6759649826438453",
        "3056930009020004", "36227206271667",
        "6200000000000005"}
    for candidate in re.findall(
            r"(?<!\d)(?:\d[ -]?){12,18}\d(?!\d)", text):
        digits = re.sub(r"[ -]", "", candidate)
        if digits in _test_cards or not 13 <= len(digits) <= 19:
            continue
        scheme = (
            (digits.startswith("4")
             and len(digits) in (13, 16, 19))
            or (len(digits) == 16 and (
                51 <= int(digits[:2]) <= 55
                or 2221 <= int(digits[:4]) <= 2720))
            or (digits[:2] in ("34", "37")
                and len(digits) == 15)
            or (len(digits) in (16, 19) and (
                digits.startswith(("6011", "65", "35", "62"))
                or 644 <= int(digits[:3]) <= 649))
            or (len(digits) == 14 and (
                digits[:2] in ("36", "38")
                or 300 <= int(digits[:3]) <= 305))
            or (digits.startswith(
                ("6759", "6761", "6762", "6763"))
                and 16 <= len(digits) <= 19))
        if not scheme:
            continue
        total = 0
        for index, char in enumerate(reversed(digits)):
            value = int(char)
            if index % 2:
                value = value * 2 - 9 if value * 2 > 9 \
                    else value * 2
            total += value
        if total % 10 == 0:
            secrets_found += 1
    # An IBAN pasted into the README is the same
    # publication as a card number and scored tidy
    # beside it. Mod-97 plus the country/check-digit
    # shape only, so order references stay prose, and
    # the documented example IBANs are examples, not
    # an account to rotate. The finding counts them;
    # it never quotes the number back.
    _example_ibans = {
        "GB29NWBK60161331926819",
        "DE89370400440532013000",
        "FR1420041010050500013M02606",
        "CH9300762011623852957",
        "ES9121000418450200051332",
        "IT60X0542811101000000123456",
        "NL91ABNA0417164300",
        "BE68539007547034"}
    for candidate in re.findall(
            r"\b[A-Za-z]{2}\d{2}"
            r"(?: ?[A-Za-z0-9]{4}){2,7}"
            r"(?: ?[A-Za-z0-9]{1,3})?\b", text):
        compact = candidate.replace(" ", "").upper()
        if compact in _example_ibans or not (
                15 <= len(compact) <= 34):
            continue
        rearranged = compact[4:] + compact[:4]
        remainder = 0
        for char in rearranged:
            digits = (char if char.isdigit()
                      else str(ord(char) - 55))
            for digit in digits:
                remainder = (remainder * 10
                             + int(digit)) % 97
        if remainder == 1:
            secrets_found += 1
    for value in re.findall(
            r"(?i)\b(?:api[_-]?key|client[_-]?secret|"
            r"access[_-]?token|auth[_-]?token|password|"
            r"passwd|secret|token)\s*[:=]\s*[\"']?"
            r"([^\s\"'`<>]{8,})", text):
        lowered = value.lower()
        if re.fullmatch(secret_shapes, value):
            continue  # already counted as a shape
        if any(word in lowered for word in (
                "example", "your", "changeme",
                "placeholder", "dummy", "fake",
                "sample", "redacted", "xxxx",
                "process.env", "environ", "getenv",
                "secrets.", "vars.", "${", "{{")):
            continue
        if any(char.isdigit() for char in value) or (
                any(char.isupper() for char in value)
                and any(char.islower() for char in value)):
            secrets_found += 1
    if secrets_found:
        report.add(
            "readme.secrets", "error",
            f"README appears to publish a secret "
            f"({secrets_found} found)",
            "Remove it and rotate the credential; "
            "deleting the line does not unpublish it.")
    # A heading inside a fenced code block renders as code,
    # not as the title: it counted, so a README whose only
    # "# Title" was a quoted example read as titled.
    prose_only = _prose(text)
    # A setext H1 (Title over ===) and an HTML <h1> render as
    # the same top-level title on GitHub; only the ATX form
    # counted, so those READMEs read as title-less.
    title_candidates = (
        re.findall(r"^#\s+(.*)$", prose_only, re.M)
        + re.findall(r"^(\S[^\n]*)\n=+\s*$", prose_only, re.M)
        + re.findall(r"<h1\b(?:(?!<h1\b)[^>]){0,2000}>(.{0,500}?)</h1>", prose_only,
                     re.I | re.S))
    if not any(any(char.isalnum() for char in _visible(candidate))
               for candidate in title_candidates):
        report.add("readme.title", "warning", "README has no top-level '# Title'",
                   "Start with the project name as an H1.")
    words = len(text.split())
    if words < 80:
        report.add("readme.length", "warning",
                   f"README is only {words} words — thin for a first impression",
                   "Add what it does, install, and one worked example.")
    # Install/licence words in a code block are evidence a
    # visitor sees; in an HTML comment they are not.
    lower = _strip_html_comments(text).lower()
    # Word boundaries: "how to uninstall" satisfied the install
    # check by substring, and "unlicensed" the licence one.
    # "Quickstart" and a "Setup" heading are the same
    # section under the names half of GitHub uses.
    if not re.search(
            r"\b(install\w*|quick ?start|getting started|"
            r"set[ -]?up|usage)\b",
                     lower):
        report.add("readme.install", "warning",
                   "No install / quick start / usage section found",
                   "Show the shortest path from clone to first result.")
    # The install command is the one line every visitor
    # copies: "pip install other-pkg" in a project whose
    # pyproject names it "widget" installs somebody
    # else's package, and scored as a tidy shopfront
    # because only the section heading was read. Flag
    # only when no install command names the project
    # and at least one names a different plain package;
    # flags, paths, URLs and requirements files are not
    # package names.
    project = _project_metadata(root)[0]
    install_text = _strip_html_comments(text)
    for ecosystem, declared, commands in (
            ("python_name", project.get("python_name"),
             r"(?:pip3?|pipx|uv\s+pip|python3?\s+-m\s+pip)"
             r"\s+install\s+([^\s`]+)"),
            ("node_name", project.get("node_name"),
             r"(?:npm\s+(?:install|i|add)|yarn\s+add|"
             r"pnpm\s+(?:add|install)|bun\s+(?:add|install))"
             r"\s+([^\s`]+)")):
        if not declared:
            continue
        def _normalise(name):
            if name.startswith("@"):
                # Scoped npm name; a version follows the
                # second @.
                name = "@" + name[1:].split("@")[0]
            else:
                name = name.split("@")[0]
            name = re.split(r"[\[<>=!~;]", name)[0]
            return re.sub(r"[-_.]+", "-", name.lower())
        named = []
        for raw in re.findall(commands, install_text):
            candidate = raw.strip("'\".,)")
            if candidate.startswith(("-", ".", "/")) \
                    or "://" in candidate \
                    or ("/" in candidate
                        and not candidate.startswith("@")):
                continue
            named.append(_normalise(candidate))
        if named and _normalise(declared) not in named:
            report.add(
                "readme.install-name", "warning",
                "README install command names "
                + ", ".join(sorted(set(named)))
                + " but the project is named " + declared,
                "Make the install command name this "
                "project's own package.")
    # An empty fence, or one holding only a comment, is not
    # an example a visitor can copy.
    example_lines = []
    fence_char = None
    fence_len = 0
    prev_blank = True
    prev_indented_code = False
    for line in text.splitlines():
        match = re.match(r"^\s{0,3}(`{3,}|~{3,})", line)
        if fence_char is None:
            if match:
                fence_char = match.group(1)[0]
                fence_len = len(match.group(1))
                prev_blank = False
                prev_indented_code = False
            elif line.startswith(("    ", "\t")) and line.strip() \
                    and (prev_blank or prev_indented_code):
                # An indented code block is the same example
                # a fence holds.
                example_lines.append(line.strip())
                prev_indented_code = True
                prev_blank = False
            else:
                prev_blank = not line.strip()
                prev_indented_code = False
        elif match and match.group(1)[0] == fence_char \
                and len(match.group(1)) >= fence_len:
            fence_char = None
            prev_blank = False
        else:
            example_lines.append(line.strip())
    if not any(line and not line.startswith(("#", "//", "<!--"))
               and any(char.isalnum() for char in line)
               for line in example_lines):
        report.add("readme.example", "warning", "No code block or example in README",
                   "Add a copy-pasteable example with its output.")
    if not re.search(r"\blicen[cs]\w*", lower):
        report.add("readme.licence", "info", "README never mentions the licence",
                   "Name the licence near the end, e.g. 'MIT licensed.'")
    # Quoting a placeholder in code — documenting a check, showing an
    # example — is not leaving one behind.
    prose = re.sub(r"`[^`]{0,2000}`", "", prose_only)
    for pattern, label in PLACEHOLDER_PATTERNS:
        if re.search(pattern, prose, re.I):
            report.add("readme.placeholder", "warning", label,
                       "Finish it or remove the claim.")
    # A home-directory path naming a real username
    # (/home/tehj/..., C:\Users\tehj\...) publishes who
    # the author is on their own machine, in prose or in
    # a fenced example a visitor copies; only the
    # placeholder and shared-account spellings are
    # documentation. Scanned in the full text, comments
    # aside, because the fenced install block is where
    # the path usually sits.
    if re.search(
            r"(?:/home/|/Users/|[A-Za-z]:[\\/]Users[\\/])"
            r"(?!(?:user|username|your[-_]?name|you|name|"
            r"admin|administrator|runner|shared|public|"
            r"default|linuxbrew|pi|ubuntu|debian|root|"
            r"home|me|owner)\b)[A-Za-z][\w.-]*",
            _strip_html_comments(text), re.I):
        report.add(
            "readme.placeholder", "warning",
            "Home-directory path names a real username",
            "Replace it with ~ or a placeholder path.")
    # Images without alt text read as nothing to screen readers and
    # as a broken icon when the image fails to load. Quoted in
    # code, an image or link is an example being documented, not
    # one a visitor can click: the placeholder check already
    # reads prose only, and the link check flagging a fenced
    # example as a broken link was an error on a tidy README.
    # Reference-style and HTML images are images too: an
    # empty-alt ![ ][img] or <img src> read as nothing to a
    # screen reader and passed because only the inline form
    # was read.
    alts = [alt for alt, _src in
            re.findall(r"!\[([^\]]{0,500})\]\(([^)]{1,2000})\)", prose)]
    alts += re.findall(r"!\[([^\]]{0,500})\]\[[^\]]{0,500}\]", prose)
    html_images = re.findall(r"<img\b(?:(?!<img\b)[^>]){0,2000}>", prose, re.I)
    # An <input type="image"> and an image-map <area> are
    # images to a screen reader too; neither carried alt
    # text in the check.
    html_images += [
        tag for tag in re.findall(r"<input\b(?:(?!<input\b)[^>]){0,2000}>", prose, re.I)
        if re.search(r"""\stype\s*=\s*["']?image\b""", tag, re.I)]
    html_images += re.findall(r"<area\b(?:(?!<area\b)[^>]){0,2000}>", prose, re.I)
    html_alts = []
    for tag in html_images:
        # An unquoted alt=logo is alt text a screen reader
        # reads; only the quoted forms counted, so it
        # flagged as empty.
        match = re.search(
            r"""\salt\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s>]{1,2000}))""",
            tag, re.I)
        html_alts.append(
            (match.group(1) or match.group(2)
             or match.group(3) or "") if match else "")
    # An entity-only alt ("&nbsp;") reads as nothing to a
    # screen reader exactly like an empty one.
    import html as _html

    if any(not any(char.isalnum()
                   for char in _visible(_html.unescape(alt)))
           for alt in alts + html_alts):
        report.add("readme.image-alt", "info", "Image with empty alt text",
                   "Describe the image in the ![...] text.")
    _check_local_links(root, readme, prose, report)
    _check_stale_claims(text, report, today)
    return text


def _heading_slugs(text: str):
    """GitHub anchor slugs for a Markdown document's headings,
    plus explicit HTML id/name anchors."""
    slugs = set()

    def add(heading):
        # Inline markup is not heading text: "[Install](x)"
        # slugged as "installx" and the real #install anchor
        # read as broken.
        heading = re.sub(r"!\[([^\]]{0,500})\]\([^)]{0,2000}\)", r"\1", heading)
        heading = re.sub(r"\[([^\]]{0,500})\]\([^)]{0,2000}\)", r"\1", heading)
        heading = re.sub(r"<[^>]{1,2000}>", "", heading)
        heading = heading.replace("`", "")
        slug = re.sub(r"[^\w\- ]", "", heading.strip().lower())
        slug = slug.replace(" ", "-")
        # GitHub suffixes until free: Foo, Foo, Foo-1 slug
        # foo, foo-1, foo-1-1 — counting per base slug gave
        # foo-1 twice and called #foo-1-1 broken.
        candidate, suffix = slug, 0
        while candidate in slugs:
            suffix += 1
            candidate = f"{slug}-{suffix}"
        slugs.add(candidate)

    text = _prose(text)
    doc_lines = text.splitlines()
    for i, line in enumerate(doc_lines):
        match = re.match(r"^#{1,6}\s+(.*?)\s*#*\s*$", line)
        if match:
            add(match.group(1))
        elif line.strip() and i + 1 < len(doc_lines) \
                and re.fullmatch(r"=+|-+", doc_lines[i + 1].strip()):
            add(line)
    for anchor in re.findall(
            r"""<(?:a|h[1-6])\b(?:(?!<(?:a|h[1-6])\b)[^>]){0,2000}\s(?:id|name)\s*=\s*["']([^"']{1,2000})["']""",
            text, re.I):
        slugs.add(anchor)
    return slugs


def _unsafe_link_reason(target: str):
    """Why a README link is unsafe to publish, or None.

    The homepage checks already refuse credentials and
    localhost in the sidebar; the same URL pasted into the
    README published in silence, as did javascript:/file:
    links. The target is never quoted back: it may carry
    the credential being flagged."""
    # An HTML entity is decoded before the browser reads
    # the link: href="&#106;avascript:..." and
    # https&colon;//localhost ran beside their plain
    # spellings. A backslash is a slash to a browser for
    # the special schemes: https:\\localhost and
    # \\localhost reached loopback beside https://, and
    # extra slashes after the scheme collapse the same way.
    target = _html_unescape(target)
    stripped = target.strip()
    # A UNC path is a local-network file share, not a web
    # link: \\server\share published beside file://.
    if re.match(r"^\\\\[^\\/\s]+[\\/]", stripped):
        return "a script or local-file scheme"
    if re.match(r"(?i)(?:https?|wss?|ftp):", stripped) \
            or re.match(r"^[\\/]{2}", stripped):
        target = stripped.replace("\\", "/")
        target = re.sub(r"(?i)^((?:https?|wss?|ftp):)/{3,}",
                        r"\1//", target)
        target = re.sub(r"^/{3,}", "//", target)
    # Browsers strip tabs/newlines anywhere in a URL and
    # leading control characters before reading the
    # scheme: "java\tscript:" and a control-prefixed
    # "javascript:" ran beside the plain spelling. An
    # SVG or XHTML data URI carries script like
    # data:text/html does.
    lowered = re.sub(r"[\t\r\n]", "", target).strip(
        " \x00\x01\x02\x03\x04\x05\x06\x07\x08\x0b\x0c"
        "\x0e\x0f\x10\x11\x12\x13\x14\x15\x16\x17\x18"
        "\x19\x1a\x1b\x1c\x1d\x1e\x1f").lower()
    if lowered.startswith(("javascript:", "vbscript:", "file:",
                           "data:text/html", "data:image/svg+xml",
                           "data:application/xhtml+xml",
                           "blob:", "about:",
                           "chrome:", "view-source:",
                           # The Windows handler schemes and
                           # the archive/container schemes run
                           # local code or read local files
                           # exactly like file: does; none is
                           # a legitimate README link.
                           "ms-msdt:", "search-ms:", "shell:",
                           "mhtml:", "jar:", "res:",
                           # The Office handler schemes open a
                           # remote document in a desktop app
                           # (ms-word:ofe|u|https://...), and
                           # filesystem:/intent:/android-app:
                           # reach local files and installed
                           # apps like file: does.
                           "ms-word:", "ms-excel:",
                           "ms-powerpoint:", "ms-visio:",
                           "ms-access:", "ms-project:",
                           "ms-publisher:", "ms-infopath:",
                           "filesystem:", "intent:",
                           "android-app:",
                           # A wrapper scheme re-opens whatever
                           # it wraps in a desktop browser:
                           # microsoft-edge:file:///etc/passwd
                           # and microsoft-edge:javascript:...
                           # published beside file:/javascript:.
                           # The Windows app schemes open local
                           # settings/apps the same way
                           # (ms-settings:, ms-calculator:,
                           # ms-screenclip:, ms-search:).
                           "microsoft-edge:", "ms-settings:",
                           "ms-calculator:", "calculator:",
                           "ms-screenclip:", "ms-search:",
                           "ms-actioncenter:",
                           "ms-availablenetworks:",
                           # The other browser wrappers and
                           # extension/devtools schemes re-open
                           # local pages the same way, and
                           # livescript/mocha are javascript:
                           # under their old names. feed: wraps
                           # whatever URL follows it.
                           "googlechrome:", "firefox:", "edge:",
                           "ms-edge:", "devtools:",
                           "livescript:", "mocha:", "feed:",
                           "jscript:", "onenote:")):
        return "a script or local-file scheme"
    # Every ms-* scheme opens a Windows app or setting
    # (ms-teams:, ms-windows-store:, ms-photos:,
    # ms-officecmd:ofe|u|https://...), and every
    # *-extension: scheme reaches inside a browser
    # extension; naming them one by one left the next
    # spelling publishing beside ms-settings:.
    if re.match(r"(?:ms-[a-z][a-z0-9-]*|"
                r"[a-z][a-z0-9-]*-extension):", lowered):
        return "a script or local-file scheme"
    # An editor scheme pointing at a local path opens
    # the reader's filesystem (vscode://file/etc/passwd,
    # idea://open?file=...); an extension/marketplace
    # link on the same scheme stays clean.
    # Sublime/TextMate/Atom/Zed/JetBrains spell the same
    # local-file open differently (subl://open?url=file:,
    # atom://core/open/file?filename=, jetbrains://...
    # ?path=) and published beside vscode://file/.
    # The VS Code forks spell it the same way
    # (windsurf://file/..., trae://file/...,
    # positron://file/...), and the scheme without the
    # slashes (vscode:file:///etc/passwd) opens the same
    # local path beside vscode://file/.
    if re.match(r"(?:vscode(?:-insiders)?|cursor|idea|"
                r"phpstorm|webstorm|pycharm|goland|rider|"
                r"clion|datagrip|rubymine|android-studio|"
                r"subl|atom|txmt|zed|jetbrains|windsurf|"
                r"trae|positron|void):"
                r"(?://)?(?:file[:/]|open\?file=|open\?url=file:|"
                r"core/open/file\?filename=|"
                r"[^?\s]*\?[^ \s]*\bpath=/)", lowered):
        return "a script or local-file scheme"
    # The next editor fork spells it the same way, so the
    # shape is the flag, not the name: any scheme pointing
    # at file:/ or carrying an absolute local path in a
    # file/path/filename parameter opens the reader's
    # filesystem (kiro://file/..., fleet://open?file=/...,
    # obsidian://open?path=/..., mvim://open?url=file:...).
    # A relative vault note (obsidian://open?file=note)
    # and an extension/marketplace link stay clean.
    decoded = unquote(lowered)
    if re.match(r"[a-z][a-z0-9+.-]*:(?://)?file[:/]",
                decoded) or (
            re.match(r"[a-z][a-z0-9+.-]*:", decoded)
            and not decoded.startswith(
                ("http:", "https:", "ws:", "wss:", "ftp:"))
            and re.search(
                r"[?&](?:file|path|filename|url)="
                r"(?:file:|/|[a-z]:[\\/]|~/)", decoded)):
        return "a script or local-file scheme"
    # A ws/wss/ftp URL carries the same credentials and
    # localhost as https: "ws://localhost:8080" and
    # "ftp://user:pass@host" published in silence.
    if not lowered.startswith(("http://", "https://", "ws://",
                               "wss://", "ftp://", "//")):
        # A database or queue connection string pasted as a
        # link publishes its password exactly like an https
        # URL with user:pass@ did: postgres://, redis://,
        # mongodb:// and friends passed in silence. A bare
        # username is not flagged — ssh://git@github.com is
        # an ordinary clone address.
        if "://" in lowered:
            try:
                other = urlsplit(target)
            except ValueError:
                return None
            if other.password:
                return "embedded credentials"
            # The same password rides in the query string:
            # postgres://host/db?password=... and
            # redis://host?auth=... published beside the
            # userinfo form. authSource and ssl-mode are
            # settings, not credentials, and stay clean.
            if re.search(
                    r"(?i)(?:^|[?&#;])(?:password|passwd|pwd|"
                    r"pass|auth|token|secret|api[_-]?key|"
                    r"access[_-]?token|client[_-]?secret|"
                    r"sslpassword|sslkey)=",
                    "?" + other.query + "#" + other.fragment):
                return "embedded credentials"
            return None
        if not re.match(r"^[a-z][a-z0-9+.-]*:", lowered):
            # A relative or site-absolute link to a
            # credential file publishes it exactly like
            # the https form: [setup](.env), [key](id_rsa)
            # and [state](terraform.tfstate) passed in
            # silence (and were not even broken links when
            # the file sat in the checkout). Run the same
            # check the https spelling gets.
            return _unsafe_link_reason(
                "https://example.org/"
                + target.strip().lstrip("/"))
        return None
    try:
        parts = urlsplit(target if not target.startswith("//")
                         else "https:" + target)
        # A percent-encoded host is decoded by the browser:
        # local%68ost and 127%2e0%2e0%2e1 reached loopback
        # beside their plain spellings.
        host = unquote(parts.hostname or "").lower().rstrip(".")
        # www. is the same host to a browser:
        # www.putsreq.com and www.bit.ly evaded every
        # exact-host check below.
        host = host.removeprefix("www.")
    except ValueError:
        return None
    # An invalid port or a space in the host is a link no
    # browser can follow; the homepage check already
    # refuses both, the README check passed them.
    try:
        port = parts.port
    except ValueError:
        return "an invalid host or port"
    if port == 0 or not host or " " in host:
        return "an invalid host or port"
    if parts.username or parts.password:
        return "embedded credentials"
    # Webhook URLs are posting credentials in path form,
    # whatever host shape they take.
    # The office365 and slack-gov hosts and an uppercase
    # webhook path are the same posting credential: an
    # outlook.office365.com webhook, a hooks.slack-gov.com
    # URL and HTTPS://DISCORD.COM/API/WEBHOOKS/... all
    # published beside their plain spellings.
    if host in ("hooks.slack.com", "hooks.slack-gov.com",
                "maker.ifttt.com") \
            or host.endswith(".make.com") \
            or ((host in ("discord.com", "discordapp.com")
                 or host.endswith((".discord.com",
                                   ".discordapp.com")))
                # The canary/ptb hosts and the versioned
                # /api/v10/webhooks/ path are the same
                # posting credential.
                and re.search(r"(?i)/api/(?:v\d+/)?webhooks/",
                              parts.path)) \
            or host == "hooks.zapier.com" \
            or host.endswith((".webhook.office.com",
                              ".webhook.office365.com")) \
            or (host in ("outlook.office.com",
                         "outlook.office365.com")
                and "/webhook/" in parts.path.lower()) \
            or re.search(r"/bot\d+:[A-Za-z0-9_-]{8,}",
                         parts.path) \
            or host in ("webhook.site", "requestbin.com",
                        "requestbin.net", "pipedream.net",
                        "beeceptor.com",
                        # PostBin, PutsReq, RequestCatcher,
                        # Hookbin, Smee, Webhook Inbox and
                        # UltraHook are the same request
                        # catchers; Burp Collaborator, oastify
                        # and interact.sh are callback servers
                        # that phone home when clicked.
                        "postb.in", "putsreq.com",
                        "requestcatcher.com", "hookbin.com",
                        "smee.io", "webhookinbox.com",
                        "ultrahook.com") \
            or host.endswith((".burpcollaborator.net",
                              ".oastify.com",
                              ".interact.sh",
                              # A Gradio share link, a Loophole
                              # tunnel and Cloudflare's older
                              # argotunnel domain are the same
                              # borrowed hostname pointing at a
                              # laptop beside ngrok's.
                              ".gradio.live",
                              ".loophole.site",
                              ".loophole.cloud",
                              ".argotunnel.com")) \
            or host in (
                        # Mocky, ptsv2 and webhook-test are
                        # the same request-catcher endpoints.
                        "mocky.io", "ptsv2.com",
                        "webhook-test.com") \
            or host.endswith(".mocky.io") \
            or host.endswith((".pipedream.net", ".ngrok.io",
                              ".ngrok-free.app",
                              ".trycloudflare.com",
                              # The other tunnel services are
                              # the same borrowed hostname
                              # pointing at a laptop.
                              ".serveo.net", ".loca.lt",
                              ".localtunnel.me",
                              ".pagekite.me",
                              # Dev tunnels, zrok, pinggy,
                              # bore, expose and beeceptor
                              # endpoints are the same.
                              ".devtunnels.ms", ".zrok.io",
                              ".pinggy.link", ".bore.pub",
                              ".expose.sh",
                              # Pinggy's .io, ngrok's free
                              # .dev, expose.dev and a bare
                              # Codespaces .github.dev host
                              # are the same borrowed names.
                              ".pinggy.io", ".ngrok-free.dev",
                              ".expose.dev", ".github.dev",
                              ".beeceptor.com",
                              # ngrok's other domains, a
                              # Cloudflare tunnel hostname and
                              # the localhost.run/localxpose/
                              # tunnelmole/telebit/portmap
                              # tunnels are the same borrowed
                              # hostname pointing at a laptop.
                              ".ngrok.app", ".ngrok.dev",
                              ".cfargotunnel.com",
                              ".localhost.run", ".lhr.life",
                              ".localxpose.io", ".loclx.io",
                              ".tunnelmole.net", ".telebit.io",
                              ".portmap.io", ".tunnelto.dev",
                              ".cpolar.io", ".natapp.cc",
                              ".instatunnel.my",
                              # Serveo's current domain, a
                              # Tailscale Funnel, a Codespaces
                              # or Gitpod preview and a Replit
                              # dev address are the same
                              # borrowed hostname pointing at
                              # a laptop or a dying workspace.
                              ".serveousercontent.com",
                              ".ts.net", ".app.github.dev",
                              ".githubpreview.dev",
                              ".gitpod.io", ".replit.dev",
                              ".repl.co",
                              # Inlets, Expose's shared domain,
                              # Pinggy's .net and a CodeSandbox
                              # preview are the same borrowed
                              # hostname beside ngrok's.
                              ".inlets.dev",
                              ".sharedwithexpose.com",
                              ".pinggy.net", ".csb.app")):
        # Teams and Telegram webhook/bot URLs are posting
        # credentials in path form, like Slack/Discord.
        return "embedded credentials"
    # A link shortener hides its destination and can be
    # retargeted after publication: the README link text
    # says one thing and the click goes wherever the
    # shortener now points. A real hosting domain
    # (workers.dev, vercel.app) stays clean.
    if host in ("bit.ly", "tinyurl.com", "rb.gy",
                "cutt.ly", "t.co", "goo.gl", "ow.ly",
                "buff.ly", "is.gd", "v.gd", "tiny.cc",
                "shorturl.at", "rebrand.ly", "bl.ink",
                "s.id", "short.io", "x.co", "qr.ae",
                "lnkd.in", "dlvr.it", "ift.tt", "trib.al",
                "su.pr", "shorte.st", "ouo.io", "bc.vc"):
        return "a link shortener that hides its destination"
    credential_text = unquote(
        "?" + parts.query + "#" + parts.fragment
        + ";" + parts.path)
    if re.search(
            r"(?i)(?:^|[?&#;/])(?:api[_-]?key|access[_-]?token|"
            r"refresh[_-]?token|client[_-]?secret|auth|token|"
            r"secret|password|passwd|pwd|signature|sig|code|"
            r"x-amz-signature|x-goog-signature|"
            r"x-amz-credential|x-goog-credential|"
            r"x-amz-security-token|"
            r"key|session|sessionid|session[_-]?id|sid|"
            # ?credentials= and a SAMLResponse/SAMLart
            # callback parameter published beside
            # ?credential= and ?assertion=.
            r"otp|credentials?|saml[_-]?(?:response|art)|"
            r"private[_-]?key|auth[_-]?token|id[_-]?token|"
            r"product[_-]?key|access[_-]?code|invite[_-]?code|"
            # The homepage list already refused these
            # names; the same URL in the README published:
            # ?csrf=, ?bearer=, ?jwt=, ?webhook=, ?pin=,
            # ?passcode=, ?cookie=, ?totp= and friends.
            r"seed[_-]?phrase|mnemonic|csrf|xsrf|bearer|jwt|"
            r"webhook(?:[_-]?url)?|pin|cvv2?|cvc|passcode|"
            r"pass|refresh|assertion|verification[_-]?code|"
            r"security[_-]?code|auth[_-]?code|totp|"
            r"passphrase|cookie|authorization|mfa|sso|psk|"
            # Compound names are the same credential:
            # ?private_token=, ?secret_key=,
            # ?session_token=, ?reset_token= and
            # ?x-api-key= published beside ?token=.
            r"private[_-]?token|secret[_-]?key|"
            # Camel-case compounds are the same credential:
            # ?signingKey=, ?masterKey=, ?licenseKey=,
            # ?hashedPassword= and ?passwordHash= published
            # beside ?private_key=. publicKey/sortKey stay.
            r"(?:signing|master|encryption|decryption|"
            r"licen[cs]e|activation|deploy|app|application|"
            r"client|server|auth|shared|product|serial|"
            r"subscription|registration)[_-]?key|"
            r"[a-z]+password|password(?:hash|digest)|"
            r"session[_-]?(?:token|key)|remember[_-]?token|"
            r"reset[_-]?token|confirmation[_-]?token|"
            r"access[_-]?key|api[_-]?secret|app[_-]?secret|"
            r"x-api-key|"
            # The homepage list already refused the general
            # compound/camel forms; the same URL in the
            # README published: ?consumer_secret=,
            # ?webhook_secret=, ?apiToken=, ?_token=,
            # ?hmac=, ?ssh_key= and ?PHPSESSID=.
            r"[a-z0-9_-]*_(?:secret|token|password)"
            r"(?:_[a-z0-9]+)*|[a-z]+(?:token|secret)|"
            r"hmac|ssh[_-]?key|phpsessid|jsessionid|"
            r"magic[_-]?link)=", credential_text) \
            or re.search(
                r"(?i)/(?:webhooks?|hooks|magic|magic[-_]?link|"
                r"reset-password|password-reset|reset|verify|"
                r"verify-email|email-verify|confirm-email|"
                r"activate-account|signin|sign-in|sso|oauth|"
                r"invite|share|download|confirm|activate|"
                r"login|auth|unsubscribe)/[A-Za-z0-9._-]{12,}",
                parts.path):
        return "embedded credentials"
    # A link to a credential file publishes it: .env,
    # .git/config, a private key or credentials.json
    # linked from the README, while .env.example (the
    # template) stays clean.
    # The encoded spelling is the same file: /%2eenv
    # published beside /.env, and the backup copies
    # (.env.bak, .env.backup) beside the original, as
    # did .aws/credentials, .netrc, .git-credentials
    # and wp-config.php.
    if re.search(
            r"(?i)/(?:\.env(?:\.(?:local|production|prod|"
            r"staging|development|dev|test|backup|bak|old|"
            r"save|swp|orig))?|\.git/"
            r"(?:config|credentials)|\.aws/credentials|"
            r"\.netrc|_netrc|\.git-credentials|wp-config\.php|"
            # A security-key private key (id_ed25519_sk)
            # published beside id_ed25519; the .pub form
            # stays clean via the end anchor below.
            r"id_(?:rsa|dsa|ecdsa|"
            r"ed25519)(?:_sk)?|[^/]+\.(?:pem|key|p12|pfx|ppk|kdbx|"
            r"keystore|jks|p8)|"
            r"[^/]*credentials\.json|"
            r"credentials\.tfrc\.json|"
            r"service[-_]?account[^/]*"
            # The other credential files publish the same
            # way: .npmrc/.pypirc/auth.json/.htpasswd/.envrc
            # carry registry and basic-auth secrets, a
            # kubeconfig or .docker/config.json carries
            # cluster/registry credentials, a wp-config
            # backup copy beside the original, and a named
            # database dump (backup.sql, db.sqlite3) beside
            # credentials.json. A schema/migration .sql and
            # id_rsa.pub stay clean.
            r"\.json|\.npmrc|\.pypirc|auth\.json|"
            r"\.htpasswd|\.envrc|kubeconfig|"
            r"\.kube/config|\.docker/config\.json|"
            r"wp-config\.php\.(?:bak|backup|old|save|swp|orig)|"
            r"(?:backup|dump|database|db)[^/]*"
            r"\.(?:sql|sqlite3?|dump|bak|rdb|bson|zip|7z|"
            r"tar(?:\.gz|\.bz2|\.xz)?)(?:\.gz)?|"
            # A .pgpass/.my.cnf, the gh CLI hosts file, a
            # Vault token file, a wallet/keychain/password
            # store and the cloud CLI credential files
            # publish the same way.
            r"\.pgpass|\.my\.cnf|\.config/gh/hosts\.yml|"
            r"\.vault-token|wallet\.dat|keystore\.json|"
            r"\.oci/config|\.boto|\.s3cfg|\.curlrc|"
            r"[^/]+\.keychain(?:-db)?|"
            r"\.password-store/[^?#]+|"
            # A Terraform state file holds secrets in
            # plaintext, a .terraformrc/.dockercfg holds
            # registry credentials, and .gnupg/.azure/
            # gcloud credential stores and a secrets/vault
            # file publish the same way. The .example
            # template forms stay clean: the end anchor
            # below does not match them.
            r"terraform\.tfstate(?:\.backup)?|"
            r"\.terraformrc|\.dockercfg|"
            r"\.gnupg/[^?#]+|\.azure/[^/]+\.json|"
            r"credentials\.db|"
            r"(?:ansible-vault|secrets?|vault)"
            r"\.(?:yml|yaml|json|toml)|"
            # A Streamlit secrets.toml, a credentials
            # file in YAML/TOML beside the JSON form, a
            # Firebase admin key, a Talos/kubeconfig
            # variant and the VCS internals publish the
            # same way.
            r"credentials\.(?:yml|yaml|toml)|"
            r"firebase-adminsdk[^/]*\.json|"
            r"\.talos/config|kubeconfig\.(?:yml|yaml)|"
            r"\.git/index|\.svn/entries|\.hg/hgrc|"
            # The same stores under their other names: a
            # credentials.ini/.txt, an auth.yaml, a
            # tokens/api-keys JSON, the gem/cargo/glab/
            # rclone credential files, a Docker config
            # under .config, a Terraform plan, a GnuPG
            # secret ring, an age key, a passwords/secrets
            # text file, a deploy/private key with no
            # extension and an .env~ editor backup all
            # published beside credentials.json. The
            # .env.example/.dist templates stay clean.
            r"credentials\.(?:ini|cfg|conf|txt)|"
            r"auth\.(?:yml|yaml|toml)|"
            r"(?:tokens?|api[-_]?keys?|private[-_]?keys?)"
            r"\.json|\.gem/credentials|"
            r"\.cargo/credentials(?:\.toml)?|"
            r"(?:\.config/|\.)?glab-cli/config\.yml|"
            r"(?:\.config/rclone/)?rclone\.conf|"
            r"\.config/docker/config\.json|"
            r"\.mylogin\.cnf|"
            r"[^/]+\.tfplan|secring\.gpg|"
            r"\.age/key\.txt|age-key\.txt|"
            r"(?:passwords?|secrets?|tokens?)\.txt|"
            r"(?:deploy[-_]?key|private[-_]?key|"
            r"insecure[-_]?private[-_]?key|api[-_]?key)"
            r"(?:\.txt)?|\.env~|"
            # Rails encrypted credentials and the Unix
            # account files publish beside credentials.yml
            # and .htpasswd.
            r"credentials\.(?:yml|yaml)\.enc|"
            # An OpenVPN profile carries its keys, a
            # password-manager export is the vault, and a
            # browser login store / production database /
            # Kerberos keytab / provisioning profile
            # publish the same way beside credentials.json.
            # A sample/schema database stays clean: only
            # production-shaped names are read.
            r"[^/]+\.ovpn|[^/]+\.1pux|"
            r"bitwarden[^/]*\.json|logins\.json|"
            r"key4\.db|cookies[^/]*\.(?:sqlite3?|db|txt)|"
            r"login data|\.ssh/config|[^/]+\.keytab|"
            r"[^/]+\.mobileprovision|"
            r"(?:production|prod|app|main|users?|accounts?|"
            r"customers?)[^/]*\.(?:db|sqlite3?)|"
            # The same stores under their other names: a
            # suffixed env file (prod.env), Google's
            # client_secret JSON, token/mnemonic/seed/
            # backup-code text files, a password-manager
            # CSV export, cookies/session JSON, Terraform
            # state/tfvars under any name, an age key list,
            # an SSH host key, a WireGuard config (private
            # key inside), a production-shaped SQL dump, a
            # Redis AOF, a site-backup archive, ASP.NET
            # production settings, Rails' database.yml,
            # an Ethereum UTC-- keystore and
            # a bare .keystore/.secrets/.api-key file all
            # published beside credentials.json. The
            # .env.example template and a schema/seed .sql
            # stay clean via the end anchor and name gates.
            r"[^/]+\.env|client[-_]?secret[^/]*\.json|"
            r"[\w-]*token\.txt|(?:bearer|jwt|session)\.txt|"
            r"(?:mnemonic|seed|backup[-_]?codes?|"
            r"recovery[-_]?codes?)\.txt|"
            r"passwords?\.(?:csv|xlsx)|"
            r"(?:lastpass|dashlane|nordpass)[^/]*\.csv|"
            r"(?:keeper|enpass)[^/]*\.json|"
            r"cookies\.json|session\.json|"
            r"[^/]+\.tfstate(?:\.backup)?|[^/]+\.tfvars|"
            r"age[-_]?keys\.txt|ssh_host_\w+_key|"
            r"(?:wireguard|wg\d*|wg-[^/]*)\.conf|"
            r"(?:prod|production|users?|accounts?|"
            r"customers?)[^/]*\.sql|appendonly\.aof|"
            r"mongodump[^/]*|"
            r"[^/]*[-_]backup\.(?:zip|7z|tar(?:\.gz)?)|"
            r"appsettings\.(?:production|staging)[^/]*"
            r"\.json|database\.yml|"
            r"aws[-_]?credentials|utc--[^/]+|"
            r"\.keystore|\.secrets|\.api[-_]?key|"
            r"oauth2?\.json|"
            r"(?:shadow|passwd)"
            r"(?:\.(?:bak|backup|old|save|orig))?|"
            # The next credential stores published beside
            # credentials.json: a two-segment env file
            # (.env.production.local; the .env.example
            # template stays clean via the name gate), a
            # tfvars JSON, a gzipped production dump, an
            # Emacs authinfo, a Kerberos credential cache,
            # a Solana keypair, a Bitcoin RPC cookie, the
            # Maven/sbt/NuGet/bundle/yarn/pip/R user
            # configs that carry registry passwords, the
            # cloud CLI token caches (AWS SSO, gcloud,
            # doctl, hcloud, Fly, Netlify, Supabase,
            # Wrangler, Rancher, Helm registry), a browser
            # Cookies/Local State store and a mail archive.
            # Root gradle.properties/.yarnrc.yml/
            # nuget.config/.bundle/config are committed
            # legitimately and stay clean; only their
            # user-level spellings are read.
            r"\.env\.(?:local|production|prod|staging|"
            r"development|dev|test)(?:\.[\w-]+)?|"
            r"[^/]+\.tfvars\.json|"
            r"(?:prod|production|users?|accounts?|"
            r"customers?)[^/]*\.sql\.gz|"
            r"\.authinfo(?:\.gpg)?|krb5cc_[^/]+|"
            r"\.config/solana/id\.json|"
            r"\.(?:bitcoin|elements)/\.cookie|"
            r"\.m2/settings\.xml|"
            r"\.gradle/gradle\.properties|"
            r"\.sbt/\.credentials|"
            r"\.nuget/[^/]+/nuget\.config|"
            r"\.config/pip/pip\.conf|\.pip/pip\.conf|"
            r"\.renviron|"
            r"\.aws/(?:sso|cli)/cache/[^/]+\.json|"
            r"\.config/gcloud/access_tokens\.db|"
            r"\.config/doctl/config\.yaml|"
            r"\.config/hcloud/cli\.toml|"
            r"\.fly/config\.yml|"
            r"\.config/netlify/config\.json|"
            r"\.supabase/access-token|"
            r"\.config/\.wrangler/config/[^/]+\.toml|"
            r"\.rancher/cli2\.json|"
            r"\.config/helm/registry/config\.json|"
            r"cookies|local state|"
            # A Cloudflare .dev.vars, a Flask .flaskenv,
            # Android signing properties and the git
            # credential store publish beside .env.
            r"\.dev\.vars(?:\.[\w-]+)?|\.flaskenv|"
            r"(?:key|signing|keystore)\.properties|"
            r"\.config/git/credentials|"
            r"[^/]+\.(?:pst|ost|mbox))"
            # A trailing slash, a matrix parameter or a
            # NUL suffix is the same file to the server
            # that serves it: /.env/, /.env;.png and
            # /.env%00.png published beside /.env. The
            # .example template still stays clean.
            r"(?:$|[?#;/\x00])", unquote(parts.path)):
        return "embedded credentials"
    # Wildcard-DNS loopback resolves to the reader's own
    # machine: the homepage check already refuses
    # lvh.me/localtest.me/vcap.me and the embedded-IP
    # nip.io/sslip.io/traefik.me forms, but the same URL
    # pasted into the README published in silence.
    # A single-label host (https://intranet/, //wiki/)
    # resolves on the reader's own network, like the
    # .internal/.lan suffixes below. An IPv6 literal has
    # no dot either: a public one read as a single-label
    # intranet name here while the homepage check (which
    # already excluded colon hosts) passed it.
    if ("." not in host and ":" not in host) \
            or host in ("localhost", "localhost.localdomain",
                # The cloud metadata aliases and a
                # Kubernetes service name resolve inside
                # the reader's own network, like .internal.
                "instance-data") \
            or host.endswith((".localhost", ".local",
                              ".internal", ".test", ".invalid",
                              ".example", ".lan", ".corp",
                              ".home", ".arpa", ".intranet",
                              ".localdomain",
                              ".svc", ".cluster.local")) \
            or _is_private_ip(host) \
            or host in ("lvh.me", "localtest.me", "vcap.me",
                        "localhost.direct", "backloop.dev") \
            or host.endswith((".lvh.me", ".localtest.me",
                              ".vcap.me", ".localhost.direct",
                              ".backloop.dev", ".xip.io",
                              ".localcan.dev")) \
            or (host.endswith((".nip.io", ".sslip.io",
                               ".traefik.me"))
                and any(_is_private_ip(candidate)
                        for candidate in re.findall(
                            r"\d{1,3}(?:[.-]\d{1,3}){3}", host)
                        for candidate in
                        [candidate.replace("-", ".")])):
        return "a localhost or private address"
    return None


def _check_local_links(root: Path, readme: Path, text: str, report: Report):
    report.ran("readme.local-links", "readme.unsafe-links")
    # Inline links and images, reference-style definitions, and raw
    # HTML href/src. A broken demo image is the first thing a visitor
    # sees, so images count exactly like links here. The
    # angle-bracket form [x](<docs/my file.md>) is how a path
    # with a space is written; it matched nothing and a broken
    # one passed.
    # Nested brackets in the link text and a parenthesised
    # title are the same link: [a [b]](missing.md) and
    # [x](missing.md (title)) matched nothing.
    # Link text, labels and targets are length-bounded: an
    # unbounded span rescanned to end of file from every
    # unclosed bracket, and a 120KB README of them took
    # ~28s. No real link text runs past 500 characters.
    targets = re.findall(
        r"!?\[(?:[^\[\]]|\[[^\]]{0,500}\]){0,500}\]\(([^)\s]{1,2000})"
        r"(?:\s+(?:[\"'][^\"']{0,500}[\"']|\([^)]{0,2000}\)))?\)", text)
    targets += re.findall(r"!?\[[^\]]{0,500}\]\(<([^>]{1,2000})>"
                          r"(?:\s+[\"'][^\"']{0,500}[\"'])?\)", text)
    targets += re.findall(r"^\s{0,3}\[(?!\^)[^\]]{1,500}\]:\s*<([^>]{1,2000})>",
                          text, re.M)
    targets += re.findall(r"^\s{0,3}\[(?!\^)[^\]]{1,500}\]:\s*(\S+)", text, re.M)
    # Embedded content loads a local file exactly like an
    # image: a broken iframe/audio/form target passed.
    # The tag scan stops at the next tag opener: [^>]{0,2000}
    # backtracked a character at a time from every unclosed
    # "<img ", and a README of them hung the lint. The
    # attribute is whitespace-anchored with optional spaces
    # around "=": data-src= matched as src (a lazy-load
    # placeholder counted as the loaded image, and as a CI
    # badge), while src = "x" with spaces matched nothing.
    targets += re.findall(
        r"<" + "(?:a|img|iframe|embed|audio|video|source|track|input|form|link|script|object|area|blockquote|q|del|ins|button|use|image)" + r"\b"
        + r"(?:(?!<(?:a|img|iframe|embed|audio|video|source|track|input|form|link|script|object|area|blockquote|q|del|ins|button|use|image)\b)[^>]){0,2000}"
        + r"\s(?:href|xlink:href|src|poster|action|data|cite|"
        r"formaction)\s*=\s*[\"']([^\"']{1,2000})[\"']",
        text, re.I)
    # An unquoted href/src, a srcset candidate and a video
    # poster load the same local file a quoted src does;
    # each broken one passed as no link at all.
    targets += re.findall(
        r"<" + "(?:a|img|iframe|embed|audio|video|source|track|input|form|link|script|object|area|blockquote|q|del|ins|button|use|image)" + r"\b"
        + r"(?:(?!<(?:a|img|iframe|embed|audio|video|source|track|input|form|link|script|object|area|blockquote|q|del|ins|button|use|image)\b)[^>]){0,2000}"
        + r"\s(?:href|xlink:href|src|poster|action|data|cite|"
        r"formaction)\s*=\s*(?!['\"])([^\s>]{1,2000})",
        text, re.I)
    targets += re.findall(
        r"""<(?:img|source|video)\b(?:(?!<(?:img|source|video)\b)[^>]){0,2000}\sposter\s*=\s*["']([^"']{1,2000})["']""",
        text, re.I)
    for srcset in re.findall(
            r"""<(?:img|source)\b(?:(?!<(?:img|source)\b)[^>]){0,2000}\ssrcset\s*=\s*["']([^"']{1,2000})["']""",
            text, re.I):
        for candidate in srcset.split(","):
            url = candidate.strip().split()
            if url and not url[0].startswith("data:"):
                targets.append(url[0])
    # Bare URLs in prose publish exactly like linked ones.
    targets += re.findall(
        r"(?:https?|wss?|ftp|postgres(?:ql)?|mysql|mongodb"
        r"(?:\+srv)?|redis|rediss|amqps?|mssql|sqlserver|"
        r"ldaps?|smtps?|sftp|ssh)://[^\s<>\"')]{1,2000}",
        text)
    unsafe = {}
    unsafe_targets = set()
    for target in set(targets):
        reason = _unsafe_link_reason(target)
        if reason:
            unsafe.setdefault(reason, 0)
            unsafe[reason] += 1
            unsafe_targets.add(target)
    # Inline event handlers and srcdoc carry script
    # exactly like a javascript: link: <svg onload=...>,
    # <details ontoggle=...> and <iframe srcdoc=...>
    # published in silence beside it. Quoted examples
    # are already out of the prose this reads.
    handlers = len(re.findall(
        r"<[A-Za-z][^>]{0,2000}\s(?:on[a-z]+|srcdoc)"
        r"\s*=", text, re.I))
    if handlers:
        report.add(
            "readme.unsafe-links", "warning",
            f"README carries inline event handlers or "
            f"srcdoc ({handlers} found)",
            "Remove the handler; script in a README is "
            "stripped or unsafe wherever it renders.")
    for reason, count in sorted(unsafe.items()):
        report.add(
            "readme.unsafe-links", "warning",
            f"README links carry {reason} ({count} link(s))",
            "Remove the credential or local address from "
            "the README.")
    broken = []
    own_slugs = None
    for target in targets:
        # An unsafe target is one finding, not two:
        # "&#106;avascript:..." and ".git/config" were
        # flagged unsafe and then again as a missing
        # local file, double-charging the score.
        if target in unsafe_targets:
            continue
        # An in-page anchor can be checked from the checkout:
        # #no-such-heading is a link that goes nowhere, and it
        # was skipped with the external schemes.
        if target.startswith("#"):
            if len(target) > 1:
                if own_slugs is None:
                    own_slugs = _heading_slugs(text)
                if unquote(target[1:]) not in own_slugs:
                    broken.append(target)
            continue
        # Any scheme (https, mailto, tel, data...), a
        # protocol-relative URL, or a site-absolute path is not a
        # file in this checkout and cannot be checked from one.
        if re.match(r"^([a-z][a-z0-9+.-]*:|//|/)", target, re.I):
            continue
        path_part = unquote(target.split("#")[0].split("?")[0]).strip("<>")
        if not path_part:
            continue
        resolved = (readme.parent / path_part).resolve()
        # A link climbing out of the checkout can exist on this
        # machine and still be broken for every GitHub visitor.
        if root.resolve() not in resolved.parents \
                and resolved != root.resolve():
            broken.append(target)
        elif not resolved.exists():
            broken.append(target)
        elif "#" in target and resolved.suffix.lower() in (
                ".md", ".markdown"):
            # The file existing is not the anchor existing:
            # docs/guide.md#no-such-heading lands at the top
            # of the guide and passed as a working link.
            fragment = unquote(target.split("#", 1)[1])
            if fragment and fragment not in _heading_slugs(
                    _read(resolved)):
                broken.append(target)
    for target in sorted(set(broken))[:5]:
        report.add("readme.local-links", "error",
                   f"README links to missing file: {target}",
                   "Fix the path or remove the link.")
    # A reference link with no definition renders as literal
    # bracketed text, not a link: [guide][missing] passed
    # because only definitions were read as targets.
    def _label(value):
        return " ".join(value.split()).casefold()

    defined = {_label(label) for label in re.findall(
        r"^\s{0,3}\[([^\]]{1,500})\]:", text, re.M)}
    undefined = set()
    for text_part, label in re.findall(
            r"!?\[([^\]]{0,500})\]\[([^\]]{0,500})\]", text):
        wanted = _label(label or text_part)
        if wanted and not wanted.startswith("^") \
                and wanted not in defined:
            undefined.add(label or text_part)
    for label in sorted(undefined)[:5]:
        report.add(
            "readme.local-links", "error",
            f"README reference link has no definition: [{label}]",
            "Add the reference definition or use an inline link.")


def _check_stale_claims(text: str, report: Report, today: date):
    report.ran("stale.year", "stale.version-claim")
    years = [int(y) for y in re.findall(r"\b(20\d{2})\b", text)]
    old = [y for y in years if y < today.year - 1]
    if old and today.year not in years:
        report.add("stale.year", "info",
                   f"README mentions {min(old)} but not {today.year} — "
                   "check dated claims still hold",
                   "Update or date-stamp time-sensitive claims.")
    if re.search(r"\b(latest|newest|current) version\b", text, re.I) and \
            not re.search(r"\bv?\d+\.\d+\.\d+\b", text):
        report.add("stale.version-claim", "info",
                   "'Latest version' claim with no version number to check it against",
                   "Name the version so readers can tell if it is stale.")


def check_licence(root: Path, report: Report, today: date,
                  readme_text=""):
    report.ran("licence.exists")
    # LICENSE-MIT, COPYING.LESSER, UNLICENSE and friends are
    # licence files GitHub recognises; an exact-name list
    # called those repos unlicensed.
    candidates = [
        candidate for candidate in sorted(root.iterdir())
        if candidate.is_file() and _inside(root, candidate)
        and re.match(
            r"(?i)(licen[cs]e|copying|unlicense)([._-].*)?$",
            candidate.name)
    ] if root.is_dir() else []
    if not candidates:
        report.add("licence.exists", "error", "No licence file",
                   "Add a LICENSE file — without one, nobody may reuse the code.")
        return
    # An empty LICENSE sorted before LICENSE-MIT and shadowed
    # it: the repo read as unrecognised-licence while GitHub
    # detected the MIT file beside it. Read the recognised
    # candidate when there is one, else the first with text.
    licence = candidates[0]
    text = _read(licence)
    for candidate in candidates:
        candidate_text = _read(candidate)
        if _licence_recognised(candidate_text):
            licence, text = candidate, candidate_text
            break
        if candidate_text.strip() and not text.strip():
            licence, text = candidate, candidate_text
    report.ran("licence.recognised", "licence.year",
               "licence.holder", "licence.mismatch")
    recognised = _licence_recognised(text)
    # A permissive licence carrying a contradictory
    # restriction ("MIT License ... you may not use this
    # commercially or redistribute it") leaves reusers
    # with two opposite grants; it read as plain MIT.
    # Copyleft and non-commercial texts restrict by
    # design and are not flagged.
    permissive = {"MIT", "MIT-0", "Apache-2.0", "BSD",
                  "ISC", "Unlicense", "Zlib", "0BSD"}
    if permissive.intersection(
            name.split(" (")[0] for name in recognised) \
            and re.search(
                r"(?i)\byou may not (?:use|copy|redistribute|"
                r"modify)\b|\bno (?:use|copying|"
                r"redistribution|modification) (?:is )?"
                r"permitted\b|\bnot (?:licensed|permitted) "
                r"for commercial use\b|\bfor (?:personal|"
                r"non-?commercial) use only\b|"
                r"\bproprietary\b[^.]{0,80}\ball rights "
                r"reserved\b|"
                # "MIT License ... All rights reserved. No
                # copying, no distribution, no use without
                # written permission" read as plain MIT:
                # the list form and the permission form
                # are the same contradictory restriction.
                r"\bno (?:copying|distribution|use|"
                r"modification)(?:\s*,\s*no (?:copying|"
                r"distribution|use|modification))+\b|"
                r"\bmay not be (?:copied|distributed|used|"
                r"modified)\b|\bnot be (?:copied|"
                r"distributed) without\b|"
                r"\bno (?:use|copying|distribution) "
                r"without (?:prior )?written permission\b|"
                # The list and grant forms are the same
                # restriction: "No use, copying or
                # distribution is permitted", "no licence
                # is granted to use..." and "All rights
                # reserved. This software is proprietary"
                # (the reserved-first order) read as plain
                # MIT beside the forms above.
                r"\bno (?:use|copying|distribution|"
                r"modification)(?:\s*,\s*(?:or\s+)?"
                r"(?:use|copying|distribution|modification)"
                r"|\s+or\s+(?:use|copying|distribution|"
                r"modification))+\s+is permitted\b|"
                r"\bno licen[cs]e is granted\b|"
                r"\ball rights reserved\b[^.]{0,80}"
                r"\bproprietary\b|"
                r"\bnot permitted to (?:use|copy|"
                r"distribute|modify)\b|"
                r"\b(?:use|copying|distribution) "
                r"(?:is )?(?:strictly )?"
                r"(?:prohibited|forbidden)\b|"
                # "MIT License ... This software is not
                # open source. You must obtain written
                # permission before any use" read as
                # plain MIT beside the forms above.
                r"\bnot open[ -]source\b|"
                r"\bmust obtain (?:prior )?written "
                r"permission\b|"
                r"\bwritten permission is required\b|"
                r"\bpermission (?:is )?required before "
                r"(?:any )?use\b|"
                r"\bmay not be used without\b",
                _strip_html_comments(text)):
        report.add(
            "licence.mismatch", "warning",
            "Licence file reads as "
            + ", ".join(recognised)
            + " but also carries a contradictory restriction",
            "Remove the extra restriction or use the "
            "licence that matches the terms you mean.")
    if not recognised:
        report.add("licence.recognised", "warning",
                   "Licence file does not match a recognised licence text",
                   "Use the standard text for MIT/Apache/GPL etc. so GitHub detects it.")
    # A declared licence that disagrees with the LICENSE
    # file (pyproject says Apache-2.0, the file is MIT)
    # leaves reusers guessing which terms apply.
    declared = _project_metadata(root)[0].get("licence", "")
    declared_id = re.sub(
        r"-(?:only|or-later)$", "",
        declared.strip().lower())
    if declared_id in _SPDX_IDS and recognised:
        families = {
            "MIT": {"mit", "mit-0"},
            "Apache-2.0": {"apache-2.0"},
            "GPL": {"gpl-2.0", "gpl-3.0"},
            "LGPL": {"lgpl-2.0", "lgpl-2.1", "lgpl-3.0"},
            "AGPL": {"agpl-3.0"},
            "BSD": {"bsd-2-clause", "bsd-3-clause", "0bsd"},
            "MPL-2.0": {"mpl-2.0"},
            "ISC": {"isc"},
            "Unlicense": {"unlicense"},
            "EPL": {"epl-1.0", "epl-2.0"},
            "CC0": {"cc0-1.0"},
            "Blue Oak": {"blueoak-1.0.0"},
            "GFDL": {"gfdl-1.3", "gfdl-1.2"},
            "CC-BY": {"cc-by-4.0", "cc-by-sa-4.0",
                      "cc-by-nc-4.0", "cc-by-nd-4.0",
                      "cc-by-nc-sa-4.0", "cc-by-nc-nd-4.0"},
            # Families the mismatch check could not read:
            # a declared MIT beside a Zlib/WTFPL/MS-PL file
            # passed as agreeing.
            "Zlib": {"zlib"}, "WTFPL": {"wtfpl"},
            "MS-PL": {"ms-pl"}, "OFL": {"ofl-1.1"},
            "UPL": {"upl-1.0"}, "MIT-0": {"mit-0"},
            "PostgreSQL": {"postgresql"},
            "PSF": {"python-2.0", "psf-2.0"},
            "Artistic": {"artistic-2.0"},
            "CDDL": {"cddl-1.0"}, "EUPL": {"eupl-1.2"},
            "0BSD": {"0bsd"}, "X11": {"x11"},
            "CPL": {"cpl-1.0"},
            "NCSA": {"ncsa"}, "MS-RL": {"ms-rl"},
            "AFL": {"afl-3.0"}, "OSL": {"osl-3.0"},
        }
        known = set()
        for name in recognised:
            if name.startswith("SPDX "):
                known.add(name[5:])
            known.update(families.get(
                name.split(" (")[0], set()))
        if known and declared_id not in known:
            report.add(
                "licence.mismatch", "warning",
                f"Project metadata declares {declared} but "
                "the licence file reads as "
                + ", ".join(recognised),
                "Make the declared licence and the LICENSE "
                "file agree.")
    # The README's own licence claim is the one readers
    # believe: "MIT licensed" over a GPL LICENSE file
    # scored as agreeing, because only project metadata
    # was cross-checked. Strong claim shapes only, so a
    # dependency's licence mentioned in prose stays prose.
    if recognised and readme_text:
        claim_families = {
            "mit": {"MIT", "MIT-0"},
            "apache": {"Apache-2.0"},
            "gpl": {"GPL"}, "lgpl": {"LGPL"},
            "agpl": {"AGPL"}, "bsd": {"BSD", "0BSD"},
            "isc": {"ISC"}, "unlicense": {"Unlicense"},
            "mpl": {"MPL-2.0"}, "cc0": {"CC0"},
            "zlib": {"Zlib"},
            "gnu general public": {"GPL"},
            "gnu lesser general public": {"LGPL"},
            "gnu affero general public": {"AGPL"},
        }
        # The versioned spellings are the same claim:
        # "GPL-3.0 licensed", "Apache-2.0 licensed",
        # "GPLv3 licensed", "BSD-3-Clause licensed",
        # "released under the GPLv3" and a bare
        # "License: GPL-3.0" field all scored as agreeing
        # with an MIT LICENSE file, because only the
        # unversioned family name was read.
        claim_pattern = (
            r"(?i)\b(mit|apache|gpl|lgpl|agpl|bsd|isc|"
            r"unlicense|mpl|cc0|zlib)"
            r"(?:[- ]?v?\d+(?:\.\d+)?(?:[- ]clause)?)?"
            r"[ -]licen[cs]ed\b"
            r"|\blicen[cs]ed under (?:the )?"
            r"(mit|apache|gpl|lgpl|agpl|bsd|isc|unlicense|"
            r"mpl|cc0|zlib|gnu (?:lesser |affero )?"
            r"general public)(?:v\d+)?\b"
            r"|\breleased under (?:the )?"
            r"(mit|apache|gpl|lgpl|agpl|bsd|isc|unlicense|"
            r"mpl|cc0|zlib)(?:v\d+)?\b"
            r"|(?m:^\s*#{0,6}\s*licen[cs]e\s*(?::|\n)"
            r"\s*(mit|apache|gpl|lgpl|agpl|bsd|isc|"
            r"unlicense|mpl|cc0|zlib)"
            r"(?:[- ]?v?\d+(?:\.\d+)?)?\b)")
        readme_claim_text = _strip_html_comments(
            readme_text)
        # Every claim, not just the first: "Dual-licensed
        # under MIT or Apache-2.0" over a lone MIT file
        # read as agreeing because the MIT half matched
        # and the Apache half was never read, and a
        # second contradicting claim after a correct
        # first one was the same hole. The "or/and X"
        # continuation of a claim is a claim too.
        claim_matches = list(re.finditer(
            claim_pattern, readme_claim_text))
        # A static licence badge is the same claim in
        # picture form: /badge/license-GPL--3.0-blue over
        # an MIT LICENSE file scored as agreeing, because
        # only prose claims were cross-checked. Both are
        # checked: a correct prose claim does not excuse
        # a contradicting badge beside it.
        badge = re.search(
            r"(?i)(?:img\.shields\.io/badge/licen[cs]e-"
            r"|badgen\.net/badge/licen[cs]e/"
            # The /static/v1 spelling is the same claim:
            # label=license&message=MIT over a GPL file
            # scored as agreeing.
            r"|img\.shields\.io/static/v1\?[^)\s]*"
            r"label=licen[cs]e[^)\s]*message=)"
            r"(mit|apache|gpl|lgpl|agpl|bsd|isc|"
            r"unlicense|mpl|cc0|zlib)\b",
            _strip_html_comments(readme_text))
        claimed_names = []
        for found in claim_matches:
            claimed_names.append(next(
                group for group in found.groups() if group))
            tail = readme_claim_text[found.end():
                                     found.end() + 60]
            continuation = re.match(
                r"(?i)(?:[- ]?\d+(?:\.\d+)?)?\s*"
                r"(?:or|and)\s+(?:the\s+)?"
                r"(mit|apache|gpl|lgpl|agpl|bsd|isc|"
                r"unlicense|mpl|cc0|zlib)\b", tail)
            if continuation:
                claimed_names.append(
                    continuation.group(1))
        if badge:
            claimed_names.append(badge.group(1))
        # A dual-licensed repo carries both files: the
        # claim agrees when any licence file in the
        # checkout reads as the claimed family, not only
        # the first recognised candidate.
        all_recognised = set(recognised)
        for candidate in candidates:
            all_recognised.update(_licence_recognised(
                _read(candidate)))
        for claimed in dict.fromkeys(
                name.lower() for name in claimed_names):
            if claimed.startswith("gnu lesser"):
                claimed = "gnu lesser general public"
            elif claimed.startswith("gnu affero"):
                claimed = "gnu affero general public"
            elif claimed.startswith("gnu"):
                claimed = "gnu general public"
            present = {name.split(" (")[0]
                       for name in all_recognised}
            present.update(
                name[5:].split("-")[0].upper()
                for name in all_recognised
                if name.startswith("SPDX "))
            if not claim_families.get(claimed, set()) & present:
                report.add(
                    "licence.mismatch", "warning",
                    "README claims "
                    + claimed.upper()
                    + " but the licence file reads as "
                    + ", ".join(recognised),
                    "Make the README licence claim and the "
                    "LICENSE file agree.")
    # A range (Copyright 2020-2026) is current at its end year;
    # taking the first year found called it six years stale. A
    # list (Copyright 2020, 2024, 2026) is the same shape: every
    # year on the copyright line counts, not just the first.
    years = []
    for line in text.splitlines():
        # "© 2019" and "(c) 2019" are the same copyright
        # line without the word: both read as no year at
        # all, so a stale licence passed as current.
        if "copyright" in line.lower() or "©" in line \
                or "(c)" in line.lower():
            # A pre-2000 copyright is the stalest of all;
            # a 20xx-only pattern read it as no year.
            years.extend(int(y) for y in re.findall(
                r"\b((?:19|20)\d{2})\b", line))
    if years and max(years) < today.year - 1:
        report.add("licence.year", "info",
                   f"Copyright year is {max(years)}; current year is {today.year}",
                   "Refresh the copyright year if the project is active.")
    # A copyright year in the future and a template holder
    # ("Copyright (c) 2026 Your Name") are the licence
    # nobody finished filling in; both passed as current.
    if years and max(years) > today.year:
        report.add("licence.year", "warning",
                   f"Copyright year is {max(years)}, in the future",
                   "Use the year the work was published.")
    for line in text.splitlines():
        if ("copyright" in line.lower() or "©" in line
                or "(c)" in line.lower()) and re.search(
                    # TODO/XXX/TBD/changeme holders and a
                    # bracketed [year] are the same
                    # unfinished template beside
                    # "Your Name".
                    r"(?i)\b(?:your name|your_name|full ?name|"
                    r"name here|holder name|todo|tbd|xxx+|"
                    r"changeme|change me|insert name)\b"
                    r"|\[(?:year|yyyy|name|holder)\]"
                    r"|<\s*(?:year|yyyy)\s*>"
                    r"|<(?:(?!<)[^>]){0,2000}name(?:(?!<)[^>]){0,2000}>|\[[^\]]{0,500}name[^\]]{0,500}\]",
                    line):
            report.add(
                "licence.holder", "warning",
                "Licence copyright holder is a placeholder",
                "Name the actual copyright holder.")
            break


def check_metadata(root: Path, report: Report, metadata: dict, readme_text: str):
    project, project_problems = _project_metadata(root)
    description = _visible(
        metadata.get("description")
        or project.get("description") or "")
    report.ran("metadata.description", "metadata.topics",
               "metadata.homepage", "metadata.project-files")
    for name in project_problems:
        report.add("metadata.project-files", "warning",
                   f"{name} could not be read, so the "
                   "description, version and licence checks "
                   "that read it did not run",
                   f"Fix {name} so it parses.")
    if not description or not any(
            char.isalnum() for char in description):
        # Twenty-five emoji or punctuation marks passed the
        # length check and described nothing.
        report.add("metadata.description", "warning",
                   "No repository description supplied or found in project files",
                   "Set the GitHub description: one line, what it does, for whom.")
    elif any(re.search(pattern, description, re.I)
             for pattern, _ in PLACEHOLDER_PATTERNS):
        # "TODO add description later please" is long
        # enough and described nothing; the placeholder
        # patterns only read the README.
        report.add("metadata.description", "warning",
                   "Description is a placeholder",
                   "Set the GitHub description: one line, "
                   "what it does, for whom.")
    elif len(description) < 20:
        report.add("metadata.description", "warning",
                   f"Description is very short ({len(description)} characters)",
                   "Say what it does and who it is for in one line.")
    elif len(description) > 160:
        report.add("metadata.description", "info",
                   f"Description is {len(description)} characters; "
                   "search results will truncate it",
                   "Keep the first 160 characters self-contained.")

    topics = metadata.get("topics") or []
    if isinstance(topics, str):
        topics = [t.strip() for t in topics.split(",") if t.strip()]
    if not topics:
        report.add("metadata.topics", "warning", "No topics supplied",
                   "Add 3-8 topics so the repo is findable by subject.")
    else:
        if len(topics) < 3:
            report.add("metadata.topics", "info",
                       f"Only {len(topics)} topic(s) — 3-8 is a good range",
                       "Add topics for language, domain and audience.")
        if len(topics) > 8:
            report.add("metadata.topics", "info",
                       f"{len(topics)} topics — past 8 they stop helping "
                       "anyone find the repo",
                       "Keep the 3-8 topics a searcher would actually use.")
        if len(set(topics)) != len(topics):
            report.add("metadata.topics", "warning",
                       "Duplicate topics supplied",
                       "List each topic once.")
        # GitHub also rejects trailing/consecutive hyphens and
        # topics over 50 characters; those passed as valid here.
        bad = [t for t in topics if not re.fullmatch(
            r"[a-z0-9]+(?:-[a-z0-9]+)*", t) or len(t) > 50]
        if bad:
            report.add("metadata.topics", "warning",
                       f"Topics must be lowercase with hyphens: {', '.join(bad)}",
                       "Use lowercase words joined by single hyphens, 50 characters at most.")

    homepage = (metadata.get("homepage") or project.get("homepage") or "").strip()
    if not homepage:
        report.add("metadata.homepage", "info", "No homepage URL supplied",
                   "Link the live demo or docs from the repo sidebar.")
    elif not re.fullmatch(r"(?i)https://[^\s/]+(?:/\S*)?",
                          homepage):
        # "https://" alone, or a host with a space in it, passed
        # the prefix test and linked nowhere. Never quote a
        # credential back into the report.
        shown = re.sub(r"(://)[^/@\s]+@", r"\1[redacted]@", homepage)
        # The query/fragment can carry the credential too:
        # an http homepage with ?token=... quoted it whole
        # into the report that was warning about the URL.
        shown = re.sub(r"([?#]).*", r"\1[redacted]", shown)
        report.add("metadata.homepage", "warning",
                   f"Homepage is not an https URL: {shown}",
                   "Use the https address.")
    else:
        # A homepage with embedded credentials, or pointing at
        # localhost / example.com, is a link no visitor can
        # use — and the credential is published in the sidebar.
        parts = urlsplit(homepage)
        # A trailing dot is the same host to DNS:
        # localhost. and example.com. passed as public.
        host = (parts.hostname or "").lower().rstrip(".")
        # Percent-encoded keys (%74oken=) and a path
        # parameter (;token=, /token=) publish the same
        # credential as ?token=; decode before matching.
        credential_text = unquote(
            "?" + parts.query + "#" + parts.fragment
            + ";" + parts.path)
        # A host no browser can resolve is not a homepage:
        # foo_bar.com, example..com and -bad-.com passed as
        # public, as did ports 0 and 99999.
        try:
            port = parts.port
        except ValueError:
            port = -1
        labels = host.split(".")
        # An IDN host (münchen.de) resolves in every
        # browser; an ASCII-only label pattern called it
        # invalid. Unicode letters/digits are label text,
        # underscore and edge hyphens still are not.
        invalid_host = (
            port == 0 or port == -1 or len(host) > 253
            or (":" not in host and any(
                not re.fullmatch(
                    r"[^\W_](?:[^\W_]|-(?=[^\W_])){0,62}",
                    label)
                for label in labels)))
        if invalid_host:
            report.add("metadata.homepage", "warning",
                       f"Homepage host is not a valid public "
                       f"host: {host}",
                       "Use the public https address.")
        elif parts.username or parts.password or re.search(
                r"(?i)(?:^|[?&#;/])(?:api[_-]?key|access[_-]?token|"
                r"refresh[_-]?token|client[_-]?secret|auth|token|"
                # auth_token/passwd/session/code/key/sig and
                # the signed-URL forms published in the
                # sidebar exactly like api_key did.
                r"secret|password|passwd|pwd|signature|sig|code|"
            r"x-amz-signature|x-goog-signature|"
            r"x-amz-credential|x-goog-credential|"
            r"x-amz-security-token|"
                r"key|session|sessionid|otp|credential|"
                r"private[_-]?key|auth[_-]?token|id[_-]?token|"
                # Camel-case and signed-URL spellings:
                # secretKey, jwt, bearer and the
                # X-Amz-Credential of a presigned URL
                # published exactly like api_key did.
                r"secret[_-]?key|signing[_-]?key|"
                r"access[_-]?key|jwt|bearer|"
                r"x-amz-signature|x-goog-signature|"
                r"x-amz-credential|x-goog-credential|"
                r"x-amz-security-token|session[_-]?id|sid|"
                r"account[_-]?key|"
                # Short credential names and the OAuth
                # callback spellings published exactly like
                # token= did: ?pin=, ?cvv=,
                # ?verification_code=, ?pass=, ?refresh=,
                # ?code_verifier= and ?client_assertion=
                # all passed in silence.
                r"pin|cvv2?|cvc|pass|refresh|assertion|"
                r"verification[_-]?code|security[_-]?code|"
                r"auth[_-]?code|otp[_-]?code|login[_-]?code|"
                r"one[_-]?time[_-]?code|mfa[_-]?code|2fa|"
                r"code[_-]?verifier|client[_-]?assertion|"
                # The unseparated and suffixed spellings of
                # the same names: ?sessionkey=, ?masterkey=,
                # ?totp=, ?passphrase=, ?recovery_code=,
                # ?x_api_key=, ?passwd2=, ?token_value= and
                # ?sessionToken= published unflagged.
                r"session[_-]?(?:key|token)|master[_-]?key|"
                r"encryption[_-]?key|auth[_-]?key|totp|"
                r"passphrase|passcode|recovery[_-]?code|"
                r"backup[_-]?code|x[_-]?api[_-]?key|"
                r"(?:token|secret|api[_-]?key|passwd|password)"
                r"(?:\d+|[_-][a-z0-9_-]+)|"
                r"[a-z0-9_-]*_(?:secret|token|password)"
                r"(?:_[a-z0-9]+)*|x-api-key|"
                # Camel-case and header names: ?privateToken=,
                # ?apiSecret=, ?dbPassword=, ?authorization=,
                # ?cookie=, ?mfa= and ?x-auth-token= published
                # in the sidebar unflagged.
                r"private[_-]?token|api[_-]?secret|"
                r"encryption[_-]?password|authorization|"
                r"cookie|mfa|x[_-]?auth[_-]?token|"
                # CSRF/session-cookie/SAML/HMAC spellings
                # publish the same credential in the sidebar.
                r"csrf|xsrf|session[_-]?cookie|"
                r"auth[_-]?cookie|ticket|samlresponse|"
                r"oauth[_-]?verifier|hmac|salt|appkey|"
                r"consumerkey|dbpass|"
                r"sharedaccesssignature|remember[_-]?me|"
                r"sso|verifier|"
                # App/deploy/licence/WireGuard keys, a PSK
                # and a webhook parameter publish the same
                # credential as ?api_key= did.
                r"psk|wpa[_-]?psk|preshared[_-]?key|"
                r"pre[_-]?shared[_-]?key|shared[_-]?key|"
                r"client[_-]?key|app[_-]?key|"
                r"application[_-]?key|licen[cs]e[_-]?key|"
                r"activation[_-]?key|deploy[_-]?key|"
                r"ssh[_-]?key|server[_-]?key|webhook|"
                r"webhook[_-]?url|magic[_-]?link|"
                # Product/serial/subscription keys, access/
                # door/alarm/unlock/reset/invite codes, a
                # seed phrase and client-key-data publish
                # the same credential in the sidebar.
                r"product[_-]?key|serial[_-]?key|"
                r"subscription[_-]?key|registration[_-]?key|"
                r"access[_-]?code|door[_-]?code|alarm[_-]?code|"
                r"unlock[_-]?code|reset[_-]?code|"
                r"confirmation[_-]?code|activation[_-]?code|"
                r"invite[_-]?code|seed[_-]?phrase|"
                r"recovery[_-]?phrase|mnemonic|"
                r"client[_-]?key[_-]?data)=",
                credential_text) or re.search(
                # A webhook/magic/reset path segment is the
                # credential with no ?name= at all:
                # /webhook/<token> published in the sidebar.
                r"(?i)/(?:webhooks?|hooks|magic|magic[-_]?link|"
                r"reset-password|password-reset|reset|verify|"
                r"verify-email|email-verify|confirm-email|"
                r"activate-account|signin|sign-in|sso|oauth|"
                r"invite|share|download|confirm|activate|"
                r"login|auth|unsubscribe)/"
                r"[A-Za-z0-9._-]{12,}",
                parts.path) or re.search(
                r"[?&#;/][a-z][a-z0-9]*"
                r"(?:Password|Secret|Token|Cookie|Pass|Key)=",
                credential_text):
            # A credential in the query is published in the
            # sidebar exactly like user:password@.
            report.add("metadata.homepage", "warning",
                       "Homepage URL carries embedded credentials",
                       "Remove the credential from the URL.")
        elif host in ("webhook.site", "requestbin.com",
                      "requestbin.net", "pipedream.net",
                      "beeceptor.com", "mocky.io",
                      "ptsv2.com", "webhook-test.com",
                      "hooks.slack.com", "hooks.slack-gov.com",
                      "hooks.zapier.com", "maker.ifttt.com") \
                or ((host in ("discord.com", "discordapp.com")
                     or host.endswith((".discord.com",
                                       ".discordapp.com")))
                    and re.search(
                        r"(?i)/api/(?:v\d+/)?webhooks/",
                        parts.path)) \
                or (host in ("outlook.office.com",
                             "outlook.office365.com")
                    and "/webhook/" in parts.path.lower()) \
                or re.search(r"/bot\d+:[A-Za-z0-9_-]{8,}",
                             parts.path) \
                or host.endswith(
                    (".pipedream.net", ".ngrok.io",
                     ".ngrok-free.app", ".trycloudflare.com",
                     ".serveo.net", ".loca.lt",
                     ".localtunnel.me", ".pagekite.me",
                     ".devtunnels.ms", ".zrok.io",
                     ".pinggy.link", ".bore.pub",
                     ".expose.sh", ".beeceptor.com",
                     ".pinggy.io", ".ngrok-free.dev",
                     ".expose.dev", ".github.dev",
                     ".webhook.office.com",
                     ".webhook.office365.com", ".make.com",
                     # The README list already refused
                     # these tunnels and dev previews; the
                     # same address in the sidebar passed.
                     ".ngrok.app", ".ngrok.dev",
                     ".cfargotunnel.com", ".localhost.run",
                     ".lhr.life", ".localxpose.io",
                     ".loclx.io", ".tunnelmole.net",
                     ".telebit.io", ".portmap.io",
                     ".tunnelto.dev", ".cpolar.io",
                     ".natapp.cc", ".instatunnel.my",
                     ".serveousercontent.com", ".ts.net",
                     ".app.github.dev", ".githubpreview.dev",
                     ".gitpod.io", ".replit.dev",
                     ".repl.co", ".inlets.dev",
                     ".sharedwithexpose.com", ".pinggy.net",
                     ".csb.app", ".mocky.io")):
            # A tunnel or webhook-catcher homepage is a
            # borrowed hostname pointing at a laptop; the
            # README check already refuses both.
            report.add("metadata.homepage", "warning",
                       "Homepage is a tunnel or webhook "
                       "catcher address",
                       "Link the public https address.")
        # Wildcard-DNS loopback (127-0-0-1.sslip.io,
        # 192.168.1.1.nip.io, *.localtest.me) resolves to
        # the embedded private address, not a public site.
        elif host in ("localhost", "example.com", "example.org",
                      "example.net", "lvh.me", "localtest.me",
                      "vcap.me",
                      "localhost.localdomain") \
                or host.endswith(".localdomain") \
                or host in ("localhost.direct", "backloop.dev") \
                or host.endswith((".lvh.me", ".localtest.me",
                                  ".vcap.me", ".localhost.direct",
                                  ".backloop.dev", ".xip.io",
                                  ".localcan.dev")) \
                or (host.endswith((".nip.io", ".sslip.io",
                                   ".traefik.me"))
                    and any(_is_private_ip(candidate)
                            for candidate in re.findall(
                                r"\d{1,3}(?:[.-]\d{1,3}){3}",
                                host)
                            for candidate in
                            [candidate.replace("-", ".")])) \
                or host.startswith("127.") \
                or host.endswith((".example.com", ".example.org",
                                  ".example.net", ".localhost",
                                  ".local", ".internal",
                                  # Reserved TLDs resolve for
                                  # nobody: .test, .invalid and
                                  # .example are documentation
                                  # names, .arpa is infrastructure.
                                  ".test", ".invalid", ".example",
                                  ".arpa", ".lan", ".corp",
                                  ".home")) \
                or host == "::1" \
                or ("." not in host and ":" not in host) \
                or _is_private_ip(host):
            report.add("metadata.homepage", "warning",
                       f"Homepage points at {host}, which visitors "
                       "cannot reach",
                       "Link the public https address.")
        elif _unsafe_link_reason(homepage):
            # A homepage pointing at a credential file
            # (https://acme.dev/.env) publishes it in the
            # sidebar exactly like the README link the
            # unsafe-links check already refuses.
            report.add("metadata.homepage", "warning",
                       "Homepage URL carries embedded credentials",
                       "Remove the credential from the URL.")

    version = project.get("version")
    if version and readme_text:
        report.ran("stale.version-mismatch")
        # "v1.2.3" in package.json is version 1.2.3: the
        # prefix alone invented a mismatch against a README
        # claiming the same release.
        if re.fullmatch(r"v\d+\.\d+\.\d+", version):
            version = version[1:]
        claimed = set(re.findall(r"\bv(\d+\.\d+\.\d+)\b", readme_text))
        if claimed and version not in claimed:
            report.add("stale.version-mismatch", "warning",
                       f"Project version is {version} but README mentions "
                       f"{', '.join(sorted(claimed))}",
                       "Update the README version claim.")


def _normalise_repo(repo: str) -> str:
    # owner/name arrives as a URL or an SSH remote as often
    # as bare: every other form read as a badge pointing at
    # the wrong repository. ssh://git@github.com/owner/name
    # is the same remote; unstripped, every own-repo badge
    # flagged as wrong.
    repo = repo.strip().strip("/")
    repo = re.sub(r"^(?:https?://)?(?:www\.)?github\.com/",
                  "", repo, flags=re.I)
    repo = re.sub(r"^git@github\.com:", "", repo, flags=re.I)
    repo = re.sub(r"^(?:ssh|git)://(?:git@)?github\.com/",
                  "", repo, flags=re.I)
    return repo.removesuffix(".git").strip("/")


def check_badges(readme_text: str, report: Report, metadata: dict,
                 root=None):
    report.ran("badges.repo", "badges.ci")
    # A badge quoted in a code block is documentation, not a
    # badge: it flagged a wrong-repository error on a README
    # showing an example, and satisfied the CI check alone.
    readme_text = re.sub(r"`[^`]{0,2000}`", "", _prose(readme_text))
    badges = re.findall(r"!\[[^\]]{0,500}\]\((https?://[^)\s]{1,2000})",
                        readme_text, re.I)
    # The angle-bracket form is the same badge; it was
    # invisible to both badge checks.
    badges += re.findall(r"!\[[^\]]{0,500}\]\(<(https?://[^>\s]{1,2000})>",
                         readme_text, re.I)
    # An HTML <img> badge is the same badge; only the
    # Markdown form was read.
    badges += re.findall(
        r"""<img\b(?:(?!<img\b)[^>]){0,2000}\ssrc\s*=\s*["'](https?://[^"']{1,2000})["']""",
        readme_text, re.I)
    # An unquoted src is the same badge to a browser.
    badges += re.findall(
        r"<img\b(?:(?!<img\b)[^>]){0,2000}\ssrc\s*=\s*(https?://[^\s>]{1,2000})",
        readme_text, re.I)
    # A srcset-only badge renders the same image; each
    # candidate URL is a badge a visitor loads. A
    # <picture><source srcset=...> badge is the same image
    # again and was invisible to both badge checks, as was
    # a plain <source src=...>.
    badges += re.findall(
        r"""<source\b(?:(?!<source\b)[^>]){0,2000}\ssrc\s*=\s*["'](https?://[^"']{1,2000})["']""",
        readme_text, re.I)
    for srcset in re.findall(
            r"""<(?:img|source)\b(?:(?!<(?:img|source)\b)[^>]){0,2000}\ssrcset\s*=\s*["']([^"']{1,2000})["']""",
            readme_text, re.I):
        for candidate in srcset.split(","):
            url = candidate.strip().split()
            if url and re.match(r"https?://", url[0], re.I):
                badges.append(url[0])
    # Reference-style badges render the same image:
    # ![CI][ci] with the URL in a definition below was
    # invisible to the wrong-repository check.
    definitions = {
        label.strip().lower(): url
        for label, url in re.findall(
            r"(?m)^\s{0,3}\[([^\]]{1,500})\]:\s*<?(https?://[^\s>]{1,2000})>?",
            readme_text, re.I)}
    for alt, label in re.findall(
            r"!\[([^\]]{0,500})\]\[([^\]]{0,500})\]", readme_text):
        url = definitions.get((label or alt).strip().lower())
        if url:
            badges.append(url)
    # A badge wrapped in a link: the image can name this
    # repository while the click goes to another one's
    # actions page. Keep the link beside its image.
    badge_links = {}
    for image, link in re.findall(
            r"\[!\[[^\]]{0,500}\]\((https?://[^)\s]{1,2000})\)\]"
            r"\((https?://[^)\s]{1,2000})\)",
            readme_text, re.I):
        badge_links[image] = link
    for link, image in re.findall(
            r"""<a\b(?:(?!<a\b)[^>]){0,2000}\shref\s*=\s*["'](https?://[^"']{1,2000})["']"""
            r"""(?:(?!<(?:a|img)\b)[^>]){0,2000}>\s*<img\b(?:(?!<img\b)[^>]){0,2000}\ssrc\s*=\s*["']"""
            r"""(https?://[^"']{1,2000})["']""",
            readme_text, re.I):
        badge_links[image] = link
    # Alt text is a claim a screen reader (and a visitor
    # whose image fails to load) believes: keep it beside
    # its image so "tests passing" over a static python
    # badge can be read against the image behind it.
    badge_alts = {}
    for alt, url in re.findall(
            r"!\[([^\]]{0,500})\]\(<?(https?://[^)>\s]{1,2000})",
            readme_text, re.I):
        badge_alts.setdefault(url, []).append(alt)
    for alt, label in re.findall(
            r"!\[([^\]]{0,500})\]\[([^\]]{0,500})\]",
            readme_text):
        url = definitions.get((label or alt).strip().lower())
        if url:
            badge_alts.setdefault(url, []).append(alt)
    for tag in re.findall(r"<img\b[^>]{0,2000}>",
                          readme_text, re.I):
        src = re.search(
            r"""\ssrc\s*=\s*["'](https?://[^"']{1,2000})["']""",
            tag, re.I)
        alt = re.search(
            r"""\salt\s*=\s*(?:"([^"]*)"|'([^']*)')""",
            tag, re.I)
        if src and alt:
            badge_alts.setdefault(src.group(1), []).append(
                alt.group(1) or alt.group(2) or "")
    repo = _normalise_repo(metadata.get("repo") or "")
    ci_hosts = {"github.com", "img.shields.io", "codecov.io",
                "circleci.com", "dl.circleci.com",
                "travis-ci.com", "travis-ci.org",
                "app.travis-ci.com", "coveralls.io",
                # A GitLab/Azure/AppVeyor/Buildkite/Woodpecker
                # badge read as no build status at all, and a
                # wrong-repository one passed in silence.
                "gitlab.com", "dev.azure.com",
                "ci.appveyor.com", "badge.buildkite.com",
                "ci.codeberg.org", "cloud.drone.io",
                "badgen.net", "api.travis-ci.com",
                "api.travis-ci.org",
                # Cirrus and SourceHut badges read as no
                # build status, and a wrong-repository one
                # passed in silence.
                "api.cirrus-ci.com", "builds.sr.ht",
                # Codefresh, Buddy and Bitrise badges read
                # as no build status beside AppVeyor's.
                "g.codefresh.io", "app.buddy.works",
                "app.bitrise.io"}
    has_ci = False
    for url in badges:
        badge_is_ci = False
        # The host must be the badge service itself:
        # github.com.evil.com/.../actions and
        # evilgithub.com/... passed as this repo's CI badge
        # (and satisfied the build-status check) because the
        # patterns matched a substring anywhere in the URL.
        parts = urlsplit(url)
        # A trailing dot and a www. prefix are the same
        # host to a browser: github.com./other/proj/... and
        # www.github.com/other/proj/... evaded the
        # wrong-repository check entirely, and an own-repo
        # badge in that spelling read as no CI at all.
        host = (parts.hostname or "").lower().rstrip(".")
        host = host.removeprefix("www.")
        path = unquote(parts.path)
        # The path must be the service's CI badge shape,
        # not merely contain its vocabulary: a static
        # shields badge labelled "actions-passing" and a
        # github.com blob link to docs/actions.md both
        # satisfied the build-status check with no build
        # behind them, as did any codecov.io page. An
        # incomplete shape is the same spoof: the actions
        # page itself, a shields status with no workflow
        # behind it, and codecov/coveralls/circleci paths
        # naming no repository all counted as build status.
        ci_shapes = {
            "github.com": (
                r"/[\w.-]+/[\w.-]+/actions/workflows/"
                r"[^/]+/badge\.svg(?:[/?#]|$)"),
            "img.shields.io": (
                r"/(?:github/(?:actions/workflow/status|"
                r"workflow/status)/[\w.-]+/[\w.-]+/[^/]+"
                r"|gitlab/(?:pipeline-status|coverage)"
                r"/[\w.-]+/[\w.-]+"
                r"|appveyor/(?:ci|build)/[\w.-]+/[\w.-]+"
                r"|azure-devops/build/[\w.-]+/[\w.-]+/[^/]+"
                # The shields spellings of the other CI
                # services read as no build status at all:
                # bitbucket pipelines, circleci/travis/
                # codecov/coveralls via shields.
                r"|bitbucket/pipelines/[\w.-]+/[\w.-]+"
                r"|circleci/build/(?:github|bitbucket)"
                r"/[\w.-]+/[\w.-]+"
                r"|travis/(?:com/)?[\w.-]+/[\w.-]+"
                r"|codecov/c/(?:github|gitlab|bitbucket)"
                r"/[\w.-]+/[\w.-]+"
                r"|coveralls/(?:github|gitlab|bitbucket)"
                r"/[\w.-]+/[\w.-]+"
                r"|cirrus/github/[\w.-]+/[\w.-]+"
                r"|github/check-runs/[\w.-]+/[\w.-]+)"),
            # Codecov's GitLab/Bitbucket spellings (gl/bb)
            # read as no build status beside gh.
            "codecov.io": (
                r"/(?:gh|gl|bb)/[\w.-]+/[\w.-]+"
                r"(?:\.svg|/|$)"),
            # CircleCI's Bitbucket spelling (bb) likewise.
            "circleci.com": (
                r"/(?:gh|bb|pipelines/(?:github|bitbucket))/"
                r"[\w.-]+/[\w.-]+(?:\.svg|/|$)"),
            "dl.circleci.com": (
                r"/status-badge/img/(?:gh|bb)/"
                r"[\w.-]+/[\w.-]+(?:\.svg|/|$)"),
            "travis-ci.com": r"/[\w.-]+/[\w.-]+(?:\.svg|/|$)",
            "travis-ci.org": r"/[\w.-]+/[\w.-]+(?:\.svg|/|$)",
            "app.travis-ci.com": r"/[\w.-]+/[\w.-]+(?:\.svg|/|$)",
            "coveralls.io": (
                r"/(?:repos/)?(?:github|gitlab|bitbucket)/"
                r"[\w.-]+/[\w.-]+(?:\.svg|/|$)"),
            "api.cirrus-ci.com": (
                r"/(?:github|gitlab)/[\w.-]+/[\w.-]+"
                r"(?:\.svg|/|$)"),
            "builds.sr.ht": (
                r"/~[\w.-]+/[\w.-]+(?:\.svg|/|$)"),
            "gitlab.com": (
                # GitLab's own badge URL carries a /-/
                # segment before badges/; without it the
                # capture below read the project as
                # owner/repo/- and flagged a correct badge
                # as pointing at another repository.
                r"/[\w.-]+(?:/[\w.-]+)+/(?:-/)?badges/[^/]+/"
                r"(?:pipeline|coverage)\.svg(?:[/?#]|$)"),
            # Azure/Buildkite badge URLs name a pipeline, not
            # a repository: they prove a build runs, and no
            # wrong-repository claim is read from them.
            "dev.azure.com": (
                r"/[\w.-]+/[\w.-]+/_apis/(?:build/status/[^/]+"
                r"|test/coveragebadge)"),
            # The opaque project-id form is AppVeyor's
            # commonest badge; only the github/owner/repo
            # spelling counted, so a real build read as no
            # build status. The id names no repository, so
            # no wrong-repository claim is read from it.
            "ci.appveyor.com": (
                r"/api/projects/status/(?:github/"
                r"[\w.-]+/[\w.-]+|[\w-]+)(?:[/?#]|$)"),
            "g.codefresh.io": (
                r"/api/badges/pipeline/[\w.-]+/[\w.-]+"
                r"(?:[/?#]|$)"),
            "app.buddy.works": (
                r"/[\w.-]+/[\w.-]+/pipelines/pipeline/"
                r"\d+/badge\.svg(?:[/?#]|$)"),
            "app.bitrise.io": (
                r"/app/[\w-]+/status\.svg(?:[/?#]|$)"),
            "badge.buildkite.com": r"/[\w.-]+\.svg(?:[/?#]|$)",
            "ci.codeberg.org": (
                r"/api/badges/[\w.-]+/[\w.-]+/status\.svg"
                r"(?:[/?#]|$)"),
            "cloud.drone.io": (
                r"/api/badges/[\w.-]+/[\w.-]+/status\.svg"
                r"(?:[/?#]|$)"),
            "badgen.net": (
                r"/github/checks/[\w.-]+/[\w.-]+"
                r"(?:[/?#]|$)"),
            "api.travis-ci.com": (
                r"/[\w.-]+/[\w.-]+(?:\.svg|/|$)"),
            "api.travis-ci.org": (
                r"/[\w.-]+/[\w.-]+(?:\.svg|/|$)"),
        }
        if host in ci_hosts and re.match(
                ci_shapes[host], path, re.I):
            has_ci = True
            badge_is_ci = True
        # Self-hosted CI badges carry the service's shape
        # on the owner's host: a Drone/Woodpecker
        # /api/badges/owner/repo/status.svg, a Gitea/
        # Forgejo/Codeberg actions badge, a Jenkins
        # buildStatus icon, a TeamCity statusIcon and a
        # Semaphore project badge all read as no build
        # status, and a wrong-repository Drone/forge one
        # passed in silence.
        if re.match(r"/api/badges/[\w.-]+/[\w.-]+/"
                    r"status\.svg(?:[/?#]|$)", path, re.I) \
                or re.match(
                    r"/[\w.-]+/[\w.-]+/actions/workflows/"
                    r"[^/]+/badge\.svg(?:[/?#]|$)", path, re.I) \
                or re.match(r"/buildStatus/icon(?:[/?#]|$)",
                            path, re.I) \
                or re.search(r"/statusIcon(?:[/?#]|$)",
                             path, re.I) \
                or (host.endswith(".semaphoreci.com")
                    and re.match(r"/badges/[\w.-]+\.svg"
                                 r"(?:[/?#]|$)", path, re.I)) \
                or (re.fullmatch(
                        r"codebuild\.[\w-]+\.amazonaws\.com",
                        host)
                    and re.match(r"/badges(?:[/?#]|$)",
                                 path, re.I)) \
                or re.match(
                    r"/api/v1/teams/[^/]+/pipelines/[^/]+"
                    r"(?:/jobs/[^/]+)?/badge(?:[/?#]|$)",
                    path, re.I) \
                or re.match(r"/badges/[^/]+\.svg(?:[/?#]|$)",
                            path, re.I) \
                or re.match(
                    r"/go/api/pipelines/[^/]+/badge"
                    r"(?:[/?#]|$)", path, re.I) \
                or re.match(
                    r"/plugins/servlet/wittified/"
                    r"build-status/[^/]+(?:[/?#]|$)",
                    path, re.I):
            # CodeBuild, Concourse, Buildbot, GoCD and
            # Bamboo badges read as no build status beside
            # Jenkins/TeamCity; the shape is the service's
            # own, on whatever host serves it.
            has_ci = True
            badge_is_ci = True
        # Case is spelling in the path too: an uppercase
        # /ACTIONS/ or /GH/ counted as CI (the shape check
        # is case-insensitive) while the wrong-repository
        # match below it was not, so the badge satisfied
        # the check and named another repo in silence.
        match = None
        if host == "github.com":
            match = re.match(
                r"/([\w.-]+/[\w.-]+)/actions", path, re.I)
        elif host == "img.shields.io":
            match = (
                re.match(
                    r"/(?:github/(?:actions/workflow/status|"
                    r"workflow/status)|gitlab/(?:pipeline-status|"
                    r"coverage)|appveyor/(?:ci|build)"
                    r"|bitbucket/pipelines"
                    r"|circleci/build/(?:github|bitbucket)"
                    r"|travis(?:/com)?"
                    r"|codecov/c/(?:github|gitlab|bitbucket)"
                    r"|coveralls/(?:github|gitlab|bitbucket)"
                    r"|cirrus/github|github/check-runs)"
                    r"/([\w.-]+/[\w.-]+?)"
                    r"(?:\.svg)?(?:[/?#]|$)", path, re.I)
                # A shields metric badge names its repository
                # too; a trailing .svg is the image format,
                # not part of the repo name (own-repo
                # stars/me/proj.svg flagged as wrong repo).
                or re.match(
                    r"/github/(?:stars|forks|watchers|issues|"
                    r"pulls|license|downloads|last-commit|"
                    r"repo-size|release|v/release|contributors|"
                    r"commit-activity|v/tag|"
                    r"languages/top)/([\w.-]+/[\w.-]+?)"
                    r"(?:\.svg)?(?:[/?#]|$)", path, re.I))
        elif host == "codecov.io":
            # The plain badge URL ends at the repo name
            # (…/gh/owner/repo.svg): requiring a trailing
            # slash missed the wrong-repository check on
            # the commonest form.
            match = re.match(
                r"/(?:gh|gl|bb)/([\w.-]+/[\w.-]+?)"
                r"(?:\.svg|[/?#]|$)",
                path, re.I)
        elif host == "circleci.com":
            match = re.match(
                r"/(?:gh|bb|pipelines/(?:github|bitbucket))/"
                r"([\w.-]+/[\w.-]+?)(?:\.svg|[/?#]|$)",
                path, re.I)
        elif host == "dl.circleci.com":
            match = re.match(
                r"/status-badge/img/(?:gh|bb)/"
                r"([\w.-]+/[\w.-]+?)(?:\.svg|[/?#]|$)",
                path, re.I)
        elif host in ("travis-ci.com", "travis-ci.org",
                      "app.travis-ci.com",
                      "api.travis-ci.com",
                      "api.travis-ci.org"):
            match = re.match(
                r"/([\w.-]+/[\w.-]+?)(?:\.svg|[/?#]|$)",
                path, re.I)
        elif host == "gitlab.com":
            # The whole namespace path is the project: a
            # subgroup project is not the owner/name repo.
            match = re.match(
                r"/([\w.-]+(?:/[\w.-]+)+?)(?:/-)?/badges/",
                path, re.I)
        elif host == "ci.appveyor.com":
            match = re.match(
                r"/api/projects/status/github/"
                r"([\w.-]+/[\w.-]+?)(?:[/?#]|$)", path, re.I)
        elif host in ("ci.codeberg.org", "cloud.drone.io"):
            match = re.match(
                r"/api/badges/([\w.-]+/[\w.-]+)/status\.svg",
                path, re.I)
        elif host == "badgen.net":
            # A badgen metric badge names its repository
            # like the checks badge: stars/license/release
            # for another repo passed in silence.
            match = re.match(
                r"/github/(?:checks|stars|forks|watchers|"
                r"license|release|issues|pulls|"
                r"contributors)/([\w.-]+/[\w.-]+?)"
                r"(?:\.svg)?(?:[/?#]|$)", path, re.I)
        elif host == "coveralls.io":
            match = re.match(
                r"/(?:repos/)?(?:github|gitlab|bitbucket)/"
                r"([\w.-]+/[\w.-]+?)"
                r"(?:\.svg|[/?#]|$)", path, re.I)
        elif host == "api.cirrus-ci.com":
            match = re.match(
                r"/(?:github|gitlab)/([\w.-]+/[\w.-]+?)"
                r"(?:\.svg|[/?#]|$)", path, re.I)
        elif host == "builds.sr.ht":
            # The tilde is SourceHut's user marker, not
            # part of the repository name.
            match = re.match(
                r"/~([\w.-]+/[\w.-]+?)"
                r"(?:\.svg|[/?#]|$)", path, re.I)
        elif host == "g.codefresh.io":
            match = re.match(
                r"/api/badges/pipeline/([\w.-]+/[\w.-]+?)"
                r"(?:[/?#]|$)", path, re.I)
        elif host == "app.buddy.works":
            match = re.match(
                r"/([\w.-]+/[\w.-]+)/pipelines/pipeline/",
                path, re.I)
        elif re.match(r"/api/badges/[\w.-]+/[\w.-]+/"
                      r"status\.svg", path, re.I):
            # A self-hosted Drone/Woodpecker badge names
            # its repository on any host.
            match = re.match(
                r"/api/badges/([\w.-]+/[\w.-]+)/status\.svg",
                path, re.I)
        elif host != "github.com" and re.match(
                r"/[\w.-]+/[\w.-]+/actions/workflows/",
                path, re.I):
            # A Gitea/Forgejo/Codeberg actions badge names
            # its repository the same way GitHub's does.
            match = re.match(
                r"/([\w.-]+/[\w.-]+)/actions", path, re.I)
        elif host == "snyk.io":
            # Not build status, but a badge naming another
            # repository is the same wrong-repository claim.
            match = re.match(
                r"/test/github/([\w.-]+/[\w.-]+?)"
                r"(?:\.svg|[/?#]|$)", path, re.I)
        elif host == "deepsource.io":
            match = re.match(
                r"/gh/([\w.-]+/[\w.-]+?)"
                r"(?:\.svg|[/?#]|$)", path, re.I)
        elif host == "scrutinizer-ci.com":
            match = re.match(
                r"/g/([\w.-]+/[\w.-]+?)"
                r"(?:/badges/|[/?#]|$)", path, re.I)
        elif host == "codeclimate.com":
            match = re.match(
                r"/github/([\w.-]+/[\w.-]+?)(?:/|$)",
                path, re.I)
        elif host == "codefactor.io":
            match = re.match(
                r"/repository/github/([\w.-]+/[\w.-]+?)"
                r"(?:/|$)", path, re.I)
        elif host == "api.scorecard.dev":
            match = re.match(
                r"/projects/github\.com/([\w.-]+/[\w.-]+?)"
                r"(?:/|$)", path, re.I)
        elif host == "api.reuse.software":
            match = re.match(
                r"/badge/github\.com/([\w.-]+/[\w.-]+?)"
                r"(?:/|$)", path, re.I)
        elif host == "requires.io":
            match = re.match(
                r"/github/([\w.-]+/[\w.-]+?)(?:/|$)",
                path, re.I)
        elif host == "pyup.io":
            match = re.match(
                r"/repos/github/([\w.-]+/[\w.-]+?)(?:/|$)",
                path, re.I)
        elif host == "app.fossa.com":
            # The repository rides percent-encoded in the
            # path (git%2Bgithub.com%2Fowner%2Frepo.svg);
            # the path is already unquoted above.
            match = re.match(
                r"/api/projects/git\+github\.com/"
                r"([\w.-]+/[\w.-]+?)(?:\.svg|/|$)",
                path, re.I)
        if match and repo and match.group(1).lower() != repo.lower():
            report.add("badges.repo", "error",
                       f"Badge points at {match.group(1)}, not {repo}",
                       "Point the badge at this repository.")
        # A CI badge naming a workflow file that is not in
        # the checkout shows no status at all: the badge
        # was copied, or the workflow was deleted, and the
        # build-status check passed on the picture alone.
        workflow = re.match(
            r"/[\w.-]+/[\w.-]+/actions/workflows/"
            r"([^/]+\.ya?ml)/badge\.svg(?:[/?#]|$)",
            path, re.I)
        if workflow is None and host == "img.shields.io":
            workflow = re.match(
                r"/github/(?:actions/workflow/status|"
                r"workflow/status)/[\w.-]+/[\w.-]+/"
                r"([^/]+\.ya?ml)(?:[/?#]|$)", path, re.I)
        if workflow and root is not None and repo and match \
                and match.group(1).lower() == repo.lower():
            name = workflow.group(1)
            if not any(
                    (Path(root) / directory / name).is_file()
                    and _inside(Path(root),
                                Path(root) / directory / name)
                    for directory in (".github/workflows",
                                      ".gitea/workflows",
                                      ".forgejo/workflows")):
                report.add(
                    "badges.ci", "warning",
                    f"CI badge names workflow {name}, which "
                    f"is not in the repository",
                    "Point the badge at a workflow that "
                    "exists, or add the workflow.")
        # A static badge claiming a measured result is a
        # claim with nothing behind it: shields
        # /badge/tests-passing-green, /badge/coverage-100%
        # and /badge/downloads-1M (and the badgen and
        # /static/v1 spellings) scored as tidy beside a
        # real CI badge, because only the CI-satisfying
        # shape was checked, never the extra fake ones.
        # A static label that is not a measurement
        # (python-3.12, license-MIT, status-stable) stays.
        static = None
        if host == "img.shields.io" and path.startswith(
                "/badge/"):
            body = path[len("/badge/"):]
            body = re.sub(r"\.svg$", "", body, flags=re.I)
            segments = re.split(r"(?<!-)-(?!-)", body)
            if len(segments) >= 2:
                static = (segments[0], "-".join(
                    segments[1:-1] if len(segments) > 2
                    else segments[1:]))
        elif host == "img.shields.io" and path == "/static/v1":
            query = dict(
                pair.split("=", 1) for pair in
                parts.query.split("&") if "=" in pair)
            if "label" in query and "message" in query:
                static = (unquote(query["label"]),
                          unquote(query["message"]))
        elif host == "badgen.net" and path.startswith(
                "/badge/"):
            segments = path[len("/badge/"):].split("/")
            if len(segments) >= 2:
                static = (segments[0], segments[1])
        if static:
            label = static[0].replace("--", "-") \
                .replace("_", " ").strip().lower()
            message = static[1].replace("--", "-") \
                .replace("_", " ").strip().lower()
            label = label.strip(" :.")
            measured = {
                "build", "tests", "test", "ci", "coverage",
                "codecov", "coveralls", "downloads",
                "download", "stars", "forks", "issues",
                "checks", "pipeline", "actions", "workflow",
                "pull requests", "prs", "test results",
                "test result", "build status", "ci status",
                "test status", "coverage status",
                "code coverage", "unit tests", "status",
                "health", "quality"}
            result = re.fullmatch(
                r"passing|passed|failing|failed|success|"
                r"successful|green|ok|\d+(?:\.\d+)?\s*%|"
                r"\d+(?:\.\d+)?[km]?(?:\+|/month|/day)?|"
                r"\d+/\d+|\u2713|\u2714|"
                r"(?:all|\d+)\s+(?:passing|passed|tests?|"
                r"checks?)|\d+(?:\.\d+)?\s*%\s*"
                r"(?:passing|passed)|[a-f][+-]?", message)
            # The claim can sit in the label with only a
            # colour behind it: coverage_100%-brightgreen
            # is a two-segment badge whose message is the
            # colour, so the label/message split above
            # read no measurement at all.
            colours = {
                "brightgreen", "green", "yellowgreen",
                "yellow", "orange", "red", "blue",
                "lightgrey", "lightgray", "grey", "gray",
                "success", "important", "critical",
                "informational", "inactive"}
            label_claim = message in colours and re.search(
                r"\b(?:tests?|build|ci|coverage|checks?|"
                r"downloads?|stars?)\b[^a-z0-9]{0,3}"
                r"(?:\d|passing|passed|\u2713|\u2714)",
                label)
            if (label in measured and result) or label_claim:
                report.add(
                    "badges.ci", "warning",
                    f"Static badge claims {label} "
                    f"{message} with no live service "
                    "behind it",
                    "Use the live CI/coverage badge, or "
                    "drop the static claim.")
        # Alt text claiming a result the image does not
        # show is the same fake in words: "tests passing"
        # or "coverage 100%" over a static python badge
        # scored clean beside a real CI badge. A live CI
        # or dynamic metric badge behind the alt text
        # backs the claim; a plain "CI" or "tests" alt
        # claims nothing and stays.
        dynamic = re.match(
            r"/(?:github|gitlab|pypi|npm|docker|crates|"
            r"gem|nuget|homebrew|conda)/", path, re.I)
        if not badge_is_ci and not dynamic:
            for alt in badge_alts.get(url, []):
                claim = alt.strip().lower()
                if re.search(
                        r"\b(?:tests?|build|ci|coverage|"
                        r"checks?|pipeline|actions)\b"
                        r"[^\]]*?\b(?:passing|passed|"
                        r"failing|failed|success|"
                        r"\d+(?:\.\d+)?\s*%)"
                        r"|\b(?:passing|passed|"
                        r"\d+(?:\.\d+)?\s*%)\s+"
                        r"(?:tests?|build|coverage|checks?)\b"
                        r"|\b\d+(?:\.\d+)?[km]?\+?\s*"
                        r"(?:stars?|forks?|downloads?)\b"
                        r"|\b(?:stars?|downloads?)\s*[:\-]?\s*"
                        r"\d", claim):
                    report.add(
                        "badges.ci", "warning",
                        f"Badge alt text claims "
                        f"{alt.strip()!r} with no live "
                        "service behind it",
                        "Use the live CI/coverage badge, "
                        "or drop the alt-text claim.")
                    break
        # The click target is part of the claim: an
        # own-repository badge linking to another
        # repository's actions page passed in silence.
        link = badge_links.get(url)
        if link and repo and (match or badge_is_ci):
            link_parts = urlsplit(link)
            link_host = (link_parts.hostname or "").lower() \
                .rstrip(".").removeprefix("www.")
            link_match = re.match(
                r"/([\w.-]+/[\w.-]+?)(?:/|$)",
                unquote(link_parts.path), re.I) \
                if link_host == "github.com" else None
            if link_match and \
                    link_match.group(1).lower() != repo.lower():
                report.add(
                    "badges.repo", "error",
                    f"Badge links to {link_match.group(1)}, "
                    f"not {repo}",
                    "Point the badge link at this "
                    "repository.")
    # A licence badge contains the word "badge" — it satisfied
    # the build-status check on its own. Only a badge that
    # actually reports a build or coverage run counts.
    if badges and not has_ci:
        report.add("badges.ci", "info", "Badges present but none shows build status",
                   "Add the CI workflow badge so health is visible at a glance.")


def check_social_preview(root: Path, report: Report):
    report.ran("social-preview.exists")
    found = _first(root, ["docs/social-preview.png",
                          ".github/social-preview.png",
                          "social-preview.png",
                          "docs/social-preview.jpg",
                          ".github/social-preview.jpg",
                          "docs/social-preview.jpeg",
                          ".github/social-preview.jpeg",
                          "social-preview.jpg",
                          "social-preview.jpeg",
                          "docs/social-preview.gif",
                          ".github/social-preview.gif",
                          "social-preview.gif"])
    if found is None:
        report.add("social-preview.exists", "warning",
                   "No social preview image in the repo "
                   "(docs/social-preview.png)",
                   "Add a 1280x640 image and upload it in "
                   "Settings > Social preview — links shared elsewhere "
                   "otherwise use GitHub's default card.")
        return
    report.ran("social-preview.size", "social-preview.uploaded")
    size = _image_size(found)
    if size is None:
        report.add("social-preview.size", "warning",
                   "Social preview image could not be read as PNG, "
                   "JPEG or GIF",
                   "Use a 1280x640 PNG, JPEG or GIF.")
    try:
        file_size = found.stat().st_size
    except OSError:
        file_size = 0
    if file_size > 1024 * 1024:
        # GitHub refuses a social preview over 1 MB at upload
        # time, however perfect its dimensions.
        report.add("social-preview.size", "warning",
                   f"Social preview is {file_size / 1024 / 1024:.1f} MB; "
                   "GitHub will not upload one over 1 MB",
                   "Compress it under 1 MB.")
    if size is not None and size != (1280, 640):
        report.add("social-preview.size", "warning",
                   f"Social preview is {size[0]}x{size[1]}, GitHub wants 1280x640",
                   "Resize to 1280x640 so it is not cropped.")
    report.add("social-preview.uploaded", "info",
               "Social preview source found; whether it is uploaded in "
               "GitHub Settings cannot be checked from a checkout",
               "Confirm Settings > Social preview shows this image.")


def _indirect_noop(part, root, depth):
    """Whether a make/npm step only runs a no-op target.

    "make test" over a Makefile whose test recipe is
    "echo ok", and "npm test" over a package.json whose
    test script is "echo ok", counted as CI: the step
    cannot fail however broken the code is. A missing
    target/script fails the step, so it still counts;
    a recipe line make is told to ignore ("-pytest")
    cannot fail either."""
    if root is None or depth > 3:
        return False
    part = part.strip()
    make = re.fullmatch(
        r"(?:make|gmake)(?:\s+-\w+)*\s+([\w.-]+)", part)
    if make:
        for name in ("Makefile", "makefile", "GNUmakefile"):
            path = Path(root) / name
            if not path.is_file() or not _inside(
                    Path(root), path):
                continue
            lines = _read(path).splitlines()
            for index, line in enumerate(lines):
                target = re.match(
                    r"^([\w. -]+?)\s*:(?!=)(.*)$", line)
                if not target or make.group(1) not in \
                        target.group(1).split():
                    continue
                if target.group(2).strip():
                    # Prerequisites do the work, or not;
                    # not read here, so keep the benefit.
                    return False
                recipe = []
                for follow in lines[index + 1:]:
                    if follow.startswith("\t"):
                        recipe.append(follow.strip())
                    elif follow.strip():
                        break
                if not recipe:
                    return True
                # Make runs each recipe line in its own
                # shell (a trailing backslash joins lines
                # into one), so an "exit 0" or "set +e"
                # line does not swallow the lines after
                # it the way it does in a workflow script.
                shells = []
                for line in recipe:
                    line = line.lstrip("@")
                    if line.startswith("-"):
                        line = "true"
                    if shells and shells[-1].endswith("\\"):
                        shells[-1] = shells[-1][:-1] + line
                    else:
                        shells.append(line)
                return not any(
                    _script_can_fail(shell, root, depth + 1)
                    for shell in shells)
            return False
        return False
    npm = re.fullmatch(
        r"(?:npm|yarn|pnpm|bun)(\s+run)?\s+([\w:-]+)"
        r"(?:\s+--\s+.*)?", part)
    if npm and (npm.group(1) or npm.group(2) not in (
            "install", "ci", "exec", "dlx", "create")):
        path = Path(root) / "package.json"
        if not path.is_file() or not _inside(
                Path(root), path):
            return False
        try:
            scripts = json.loads(_read(path)).get(
                "scripts") or {}
        except (ValueError, AttributeError):
            return False
        script = scripts.get(npm.group(2))
        if not isinstance(script, str):
            return False
        return not _script_can_fail(script, root, depth + 1)
    return False


def _script_can_fail(script, root=None, _depth=0,
                     pipefail=True):
    """Whether a run script holds a command whose failure
    can fail the step. GitHub runs bash -e, so a plain
    command (even followed by "; exit 0") can fail; a
    command guarded by "|| true" / "|| echo ..." / "|| :"
    cannot, an inverted "! pytest" passes exactly when
    the tests fail, and after "set +e" only the last
    command's status is the step's.

    The same theatre in other spellings counted too:
    "exit 0; pytest" and a leading "exit 0" line never
    reach the tests, "if pytest; then echo ok; fi" is
    exempt from bash -e and has no failing branch,
    "pytest & echo done" backgrounds the failure away,
    ": pytest" / "true pytest" pass the test command as
    an ignored argument, "exec echo hi" replaces the
    shell, a one-line "set +e; pytest; echo done" hid
    the set from the line reader, and "node --version"
    or "command -v pytest" runs no tests at all. The
    mirror bug: "echo ok && pytest" read as a no-op
    because the whole chain matched "echo.*", so real
    CI was called theatre."""
    noop = r"(?:echo\b.*|printf\b.*|true|:|exit\s+0|pwd)"
    # Collecting is not testing: "pytest --collect-only"
    # (and --co / --version / --help) runs zero tests and
    # counted as CI beside a green badge. A real run in
    # the same script still counts. A version print or a
    # PATH lookup is the same non-run for other tools.
    collect_only = (
        r"(?:[A-Za-z_]\w*=\S+\s+)*"
        r"(?:python3?(?:\.\d+)?\s+-m\s+)?pytest\b"
        r"(?:\s+[^&|;]*)?\s(?:--collect-only|--co|"
        r"--setup-plan|--setup-only|--fixtures|--markers|"
        r"--trace-config)"
        r"(?:\s[^&|;]*)?"
        r"|(?:python3?(?:\.\d+)?\s+-m\s+)?pytest\b"
        r"(?:\s+[^&|;]*)?\s-o\s*addopts=\S*"
        r"(?:--collect-only|--co|--setup-plan)"
        r"(?:\s[^&|;]*)?"
        r"|(?:env\s+)?PYTEST_ADDOPTS=\S*"
        r"(?:--collect-only|--co|--setup-plan)\S*\s+"
        r"(?:python3?(?:\.\d+)?\s+-m\s+)?pytest\b"
        r"(?:\s[^&|;]*)?"
        r"|(?:make|gmake)\b[^&|;]*\s"
        r"(?:-\w*n\w*|--dry-run|--just-print|--recon)"
        r"(?:\s[^&|;]*)?"
        r"|go\s+test\b(?:\s+[^&|;]*)?\s-run[= ]"
        r"(?:'\^\$'|\"\^\$\"|\^\$)(?:\s[^&|;]*)?"
        r"|go\s+test\b(?:\s+[^&|;]*)?\s-exec[= ]"
        r"(?:true|echo|:|cat)\b(?:\s[^&|;]*)?"
        r"|(?:npx\s+)?jest\b(?:\s+[^&|;]*)?"
        r"\s--showConfig(?:\s[^&|;]*)?"
        # A selector that matches nothing runs zero
        # tests and exits green: jest/vitest name
        # pattern "^$", and pytest -k "not test"
        # (every test item carries "test" in its
        # nodeid) counted beside --collect-only.
        r"|(?:npx\s+)?(?:jest|vitest)\b(?:\s+[^&|;]*)?"
        r"\s(?:--testNamePattern|-t)[= ]"
        r"(?:'\^\$'|\"\^\$\"|\^\$)(?:\s[^&|;]*)?"
        r"|(?:python3?(?:\.\d+)?\s+-m\s+)?pytest\b"
        r"(?:\s+[^&|;]*)?\s-k\s*"
        r"(?:'not\s+test'|\"not\s+test\")"
        r"(?:\s[^&|;]*)?"
        r"|(?:python3?(?:\.\d+)?\s+-m\s+)?pytest\s+"
        r"(?:--version|--help|-h)"
        r"|(?:node|npm|yarn|pnpm|bun|deno|ruby|go|java|"
        r"dotnet|cargo|rustc|gcc|g\+\+|clang|make|cmake|"
        r"php|perl)\s+(?:--version|-version|version|-v|-V)"
        r"|python3?(?:\.\d+)?\s+(?:--version|-V)"
        r"|(?:command\s+-v|which|type)\s+\S+"
        # Listing tests is collecting by another name:
        # "jest --listTests", "go test -list .",
        # "cargo test -- --list", "dotnet test
        # --list-tests" and "phpunit --list-tests" run
        # zero tests and counted as CI beside the
        # pytest collect-only form above.
        r"|(?:npx\s+)?(?:jest|vitest)\b(?:\s+[^&|;]*)?"
        r"\s--listTests(?:\s[^&|;]*)?"
        r"|go\s+test\b(?:\s+[^&|;]*)?\s-list\b"
        r"(?:\s[^&|;]*)?"
        r"|cargo\s+test\b(?:\s+[^&|;]*)?\s--\s+--list\b"
        r"(?:\s[^&|;]*)?"
        r"|dotnet\s+test\b(?:\s+[^&|;]*)?"
        r"\s--list-tests(?:\s[^&|;]*)?"
        r"|(?:vendor/bin/)?phpunit\b(?:\s+[^&|;]*)?"
        r"\s--list-tests(?:\s[^&|;]*)?"
        r"|wait")
    text = "\n".join(
        line for line in str(script).splitlines()
        if line.strip()
        and not line.strip().startswith("#"))
    for definition in list(re.finditer(
            r"(?m)^[ \t]*(?:function\s+)?"
            r"([A-Za-z_]\w*)\s*(?:\(\s*\))?\s*"
            r"\{[^{}]*\}", text)):
        rest = text[:definition.start()] + \
            text[definition.end():]
        if not re.search(
                r"\b" + re.escape(definition.group(1))
                + r"\b", rest):
            text = text[:definition.start()] + "true" + \
                text[definition.end():]
    if re.search(r"(?m)^\s*set\s+(?:-\w+\s+)*"
                 r"(?:-o\s+pipefail|pipefail\b)", text) \
            or re.search(r"(?m)^\s*set\s+-\w*o\s+pipefail",
                         text):
        pipefail = True
    # An if/while condition is exempt from bash -e: only
    # the branches can fail the step, so read those and
    # drop the condition. Iterated for nesting.
    for _ in range(5):
        folded = re.sub(
            r"\bif\s+[^;\n]+(?:;|\n)\s*then\b(.*?)(?:(?:;|\n)"
            r"\s*else\b(.*?))?(?:;|\n)\s*fi\b",
            lambda m: (m.group(1) or "") + ";"
            + (m.group(2) or ""),
            text, flags=re.S)
        if folded == text:
            break
        text = folded
    # A subshell or a shell wrapper is read by what runs
    # inside it: "(exit 0; pytest)", "(pytest || true)"
    # and "bash -c 'pytest || true'" counted as CI that
    # can fail, because the outer command was unknown
    # and unknown counted. Fold each to a placeholder
    # that counts exactly when the inner script can.
    if _depth <= 5:
        def _inner_counts(inner):
            return "pytest" if _script_can_fail(
                inner, root, _depth + 1) else "true"

        for _ in range(5):
            folded = re.sub(
                r"\b(?:bash|sh|zsh)(?:\s+-\w+)*\s+-c\s+"
                r"(['\"])(.*?)\1",
                lambda m: _inner_counts(m.group(2)),
                text, flags=re.S)
            folded = re.sub(
                r"\beval\s+(['\"])(.*?)\1",
                lambda m: _inner_counts(m.group(2)),
                folded, flags=re.S)
            folded = re.sub(
                r"\(([^()]*)\)",
                lambda m: _inner_counts(m.group(1))
                if m.group(1).strip() else "()",
                folded)
            if folded == text:
                break
            text = folded
    set_plus_e = False
    err_trap = False
    last_counts = False
    terminated = False

    def _segment_counts(segment):
        segment = segment.strip()
        if not segment or segment.startswith("!"):
            return False
        if re.fullmatch(
                r"(?:then|else|fi|do|done|esac)", segment) \
                or re.match(
                    r"(?:elif|while|until|for|case|select)\b",
                    segment):
            # A condition or loop header: its failure
            # does not fail the step.
            return False
        # A loop/branch body rides on the same segment as
        # its keyword: "until pytest; do break; done" and
        # "while pytest; do echo ok; done" counted because
        # "do break"/"do echo" matched no no-op, although
        # the condition is exempt from -e and the body
        # cannot fail. Read the body, not the keyword.
        body = re.match(r"(?:do|then|else)\s+(.+)$", segment,
                        re.S)
        if body:
            segment = body.group(1).strip()
        if re.fullmatch(r"(?:break|continue)(?:\s+\d+)?",
                        segment):
            return False
        if re.fullmatch(noop, segment) \
                or re.fullmatch(collect_only, segment) \
                or segment.startswith("coproc ") \
                or _indirect_noop(segment, root, _depth):
            return False
        if re.match(r"trap\b", segment):
            return False
        if re.fullmatch(r"(?:true|:)(?:\s+[^&|]*)?",
                        segment):
            # ": pytest" runs the colon builtin with the
            # test command as an ignored argument.
            return False
        return True

    def _chain_counts(chain):
        return any(
            _segment_counts(segment)
            for segment in re.split(r"&&", chain))

    def _part_counts(part):
        guarded = re.split(r"\|\|", part)
        if len(guarded) > 1 and all(
                not _chain_counts(rhs)
                for rhs in guarded[1:]):
            # Every failure path lands on a no-op: the
            # command cannot fail the step.
            return False
        head = guarded[0]
        if not pipefail:
            # Without pipefail only the last pipe
            # segment's status is the step's: under a
            # plain "bash {0}" shell (no -eo pipefail),
            # "pytest | tee log" goes green exactly
            # when the tests fail.
            segments = re.split(r"(?<!\|)\|(?!\|)", head)
            head = segments[-1]
            if len(segments) > 1 and re.match(
                    r"\s*(?:tee|cat|head|tail)\b", head) \
                    and not re.search(
                        r"&&\s*(?!(?:echo|true|:)\b)",
                        head):
                # The pipe tail only copies the output;
                # its success says nothing about the
                # tests feeding it.
                return False
        return _chain_counts(head)

    # Parts in shell order, split on ";" / newline and on
    # a single "&" (the part before it is backgrounded;
    # its failure is nobody's exit status unless a later
    # "wait <job>" collects it, and that wait counts).
    tokens = re.split(r"(;|\n|(?<!&)&(?!&))", text + "\n")
    for index in range(0, len(tokens) - 1, 2):
        part = tokens[index].strip()
        separator = tokens[index + 1]
        if not part:
            continue
        if re.fullmatch(r"set\s+\+e(?:\s.*)?", part):
            set_plus_e = True
            continue
        if re.fullmatch(r"set\s+-[a-z]*e[a-z]*(?:\s.*)?",
                        part):
            set_plus_e = False
            continue
        if terminated:
            continue
        exit_match = re.fullmatch(
            r"exit(?:\s+(\d+))?", part)
        if exit_match:
            if exit_match.group(1) in (None, "0"):
                terminated = True
                last_counts = False
                continue
            return True
        exec_match = re.fullmatch(r"exec\s+(.+)", part,
                                  re.S)
        if exec_match:
            terminated = True
            if _part_counts(exec_match.group(1)) \
                    and separator != "&":
                if not set_plus_e:
                    return True
                last_counts = True
            else:
                last_counts = False
            continue
        # "trap 'exit 0' ERR; pytest" exits 0 on the
        # first failure (an EXIT trap the same), so no
        # later command can fail the step until the
        # trap is removed. It counted as CI beside
        # "pytest || true".
        if re.fullmatch(
                r"trap\s+(['\"])exit\s+0\1\s+"
                r"(?:(?:SIG)?(?:ERR|EXIT)|0)"
                r"(?:\s+(?:(?:SIG)?(?:ERR|EXIT)|0))*",
                part):
            err_trap = True
            last_counts = False
            continue
        if re.fullmatch(
                r"trap\s+(?:-|''|\"\")\s+"
                r"(?:(?:SIG)?(?:ERR|EXIT)|0)"
                r"(?:\s+(?:(?:SIG)?(?:ERR|EXIT)|0))*",
                part):
            err_trap = False
            continue
        counts = separator != "&" and not err_trap \
            and _part_counts(part)
        if counts and not set_plus_e:
            return True
        last_counts = counts
    return last_counts if set_plus_e else False


def _is_setup_use(use):
    # A job whose steps only check out the code, install a
    # toolchain or restore a cache tests nothing: checkout
    # alone was already theatre, but checkout plus
    # setup-python (or cache alone) counted as CI beside
    # it, and the badge went green on an empty promise.
    name = use.strip().strip("\"'").lower().split("@")[0]
    return name.startswith((
        "actions/checkout", "actions/setup-",
        "actions/cache", "actions/upload-artifact",
        "actions/download-artifact",
        "actions/configure-pages",
        "actions/upload-pages-artifact",
        "docker/setup-"))


def _const_expr(value):
    """A constant GitHub expression's truth, or None.

    "if: ${{ !true }}", "if: ${{ 1 == 0 }}" and
    "continue-on-error: ${{ !false }}" are the same
    switches as false/true spelled with an operator;
    only the literal spellings were read, so each counted
    as CI that can fail. Literals, !, &&, ||, ==, != and
    parentheses only: anything naming a context is not
    constant and keeps the benefit of the doubt."""
    text = str(value).strip().strip("\"'")
    match = re.fullmatch(r"\$\{\{(.*)\}\}", text, re.S)
    if match:
        text = match.group(1).strip()
    tokens = re.findall(
        r"true|false|\d+(?:\.\d+)?|&&|\|\||==|!=|!|\(|\)",
        text.lower())
    if not tokens or "".join(tokens) != re.sub(
            r"\s+", "", text.lower()):
        return None
    pos = 0

    def peek():
        return tokens[pos] if pos < len(tokens) else None

    def parse_or():
        nonlocal pos
        value = parse_and()
        while peek() == "||":
            pos += 1
            value = bool(value) or bool(parse_and())
        return value

    def parse_and():
        nonlocal pos
        value = parse_cmp()
        while peek() == "&&":
            pos += 1
            value = bool(value) and bool(parse_cmp())
        return value

    def parse_cmp():
        nonlocal pos
        value = parse_unary()
        while peek() in ("==", "!="):
            op = tokens[pos]
            pos += 1
            other = parse_unary()
            value = (value == other) if op == "==" \
                else (value != other)
        return value

    def parse_unary():
        nonlocal pos
        if peek() == "!":
            pos += 1
            return not parse_unary()
        if peek() == "(":
            pos += 1
            value = parse_or()
            if peek() != ")":
                raise ValueError
            pos += 1
            return value
        token = peek()
        if token is None:
            raise ValueError
        pos += 1
        if token == "true":
            return True
        if token == "false":
            return False
        return float(token)

    try:
        value = parse_or()
    except (ValueError, IndexError):
        return None
    if pos != len(tokens):
        return None
    return bool(value)


def _if_never(value):
    """An if: that cannot be true where it stands.

    A constant-false expression, and failure()/
    cancelled() on a step (or a job with no needs):
    nothing has failed yet when the only test step is
    reached, so it is skipped and the job goes green."""
    if _const_expr(value) is False:
        return True
    text = str(value).strip().strip("\"'")
    match = re.fullmatch(r"\$\{\{(.*)\}\}", text, re.S)
    if match:
        text = match.group(1).strip()
    # A status function combined with a constant is
    # the same switch: "always() && false" and
    # "failure() || false" counted as CI beside the
    # bare failure() form. Where the step stands,
    # always()/success() hold and failure()/
    # cancelled() do not, so fold them and re-read.
    folded = re.sub(
        r"\b(?:always|success)\s*\(\s*\)", "true",
        text.lower())
    folded = re.sub(
        r"\b(?:failure|cancelled)\s*\(\s*\)", "false",
        folded)
    if folded != text.lower() and \
            _const_expr(folded) is False:
        return True
    return bool(re.fullmatch(
        r"(?:failure|cancelled)\s*\(\s*\)"
        r"|!\s*success\s*\(\s*\)"
        r"|success\s*\(\s*\)\s*==\s*false",
        text.lower()))


def check_community_files(root: Path, report: Report):
    report.ran("community.contributing",
               "community.issue-templates", "community.ci")
    # An empty root CONTRIBUTING.md shadowed the real guide
    # in .github/: any recognised location with text counts.
    # GitHub renders CONTRIBUTING.rst/.txt/.adoc and the
    # extensionless form too; only .md counted.
    contributing = any(
        (candidate := _first(root, [name])) is not None
        and _read(candidate).strip()
        for name in (
            f"{prefix}CONTRIBUTING{ext}"
            for prefix in ("", ".github/", "docs/")
            for ext in (".md", ".rst", ".txt", ".adoc",
                        ".org", "")))
    if not contributing:
        report.add("community.contributing", "info", "No CONTRIBUTING guide",
                   "Tell contributors how to run tests and open a pull request.")
    # config.yml only configures the template chooser, and an
    # empty file is not a template: either alone passed as
    # "issue templates present".
    template_dir = root / ".github" / "ISSUE_TEMPLATE"
    templates = [path for path in template_dir.glob("*")
                 if path.is_file() and _inside(root, path)
                 and path.suffix.lower() in (".md", ".yml", ".yaml")
                 and path.name.lower() not in ("config.yml", "config.yaml")
                 and _read(path).strip()] \
        if template_dir.is_dir() else []
    # The single-file form is the same template GitHub
    # offers from the root, .github/ or docs/: only the
    # directory form counted, so a repo with
    # .github/ISSUE_TEMPLATE.md was told it had none.
    if not templates:
        templates = [
            candidate for name in (
                "ISSUE_TEMPLATE.md", ".github/ISSUE_TEMPLATE.md",
                "docs/ISSUE_TEMPLATE.md")
            if (candidate := _first(root, [name])) is not None
            and _read(candidate).strip()]
    if not templates:
        report.add("community.issue-templates", "info", "No issue templates",
                   "Add bug/feature templates so reports arrive usable.")
    # An empty file, or one holding only a name, runs nothing:
    # it passed as CI present. A workflow needs jobs.
    workflow_dir = root / ".github" / "workflows"
    def _has_jobs(path, reusable=False, depth=0):
        text = _read(path)
        # Tab indentation is invalid YAML and GitHub
        # rejects the workflow outright; the line reader
        # below counted its jobs and steps as CI present.
        if re.search(r"(?m)^[ ]*\t", text):
            return False
        # A no-op custom shell ("shell: 'true {0}'", at
        # step, job-defaults or workflow-defaults level)
        # never executes the script and always exits 0,
        # however real the run line under it looks; a
        # plain "bash {0}" shell drops the -eo pipefail
        # GitHub adds by default, so "; exit 0" and a
        # pipe into tee mask the failure again. Each
        # counted as CI beside a real test job.
        # PYTEST_ADDOPTS=--collect-only in a workflow-,
        # job- or step-level env turns "run: pytest" into
        # a collection with no tests run; no env block
        # was read at all, so each level counted as CI.
        # The flow spelling ("env: {PYTEST_ADDOPTS:
        # '--collect-only'}") counted at every level
        # beside the block form, and a step/job override
        # back to a real run was ignored: any level
        # saying collect-only neutered the step even
        # when a nearer level replaced the value. Each
        # level is tri-state (unset / collect / set to
        # something else) and the nearest set level wins,
        # as GitHub env precedence does.
        def _addopts_collect(value):
            return bool(re.search(
                r"--collect-only|--co\b|--setup-plan",
                value or ""))

        workflow_env_collect = None
        env_match = re.search(
            r"(?m)^env\s*:\s*(.*)$", text)
        if env_match:
            flow = env_match.group(1).strip()
            candidates = [flow] if flow else []
            if not flow:
                for env_line in text[env_match.end():] \
                        .splitlines():
                    if env_line.strip() and \
                            not env_line[0].isspace():
                        break
                    candidates.append(env_line)
            for candidate in candidates:
                addopts = re.search(
                    r"PYTEST_ADDOPTS\s*:\s*([^,}\n]*)",
                    candidate)
                if addopts:
                    workflow_env_collect = \
                        _addopts_collect(addopts.group(1))
                    break
        workflow_shell = None
        defaults_match = re.search(
            r"(?m)^defaults\s*:\s*(?:#.*)?$", text)
        if defaults_match:
            for line in text[defaults_match.end():] \
                    .splitlines():
                if line.strip() and \
                        not line[0].isspace():
                    break
                shell_line = re.match(
                    r"\s*shell\s*:\s*(.+?)\s*$", line)
                if shell_line:
                    workflow_shell = shell_line.group(1) \
                        .strip("\"'")
                    break

        def _shell_mode(shell):
            # (runs, errexit, pipefail) for a step shell.
            if not shell:
                return (True, True, True)
            value = shell.strip().strip("\"'")
            if value == "sh":
                # GitHub runs sh -e with no pipefail.
                return (True, True, False)
            if value in ("bash", "pwsh", "powershell",
                         "cmd", "python"):
                return (True, True, True)
            if "{0}" not in value:
                return (True, True, True)
            head = value.split("{0}")[0].split()
            if not head:
                return (True, True, True)
            command = head[0].rsplit("/", 1)[-1]
            if command in ("true", ":", "echo", "printf",
                           "cat", "exit"):
                return (False, True, True)
            if command in ("bash", "sh", "zsh"):
                flags = [token for token in head[1:]
                         if token.startswith("-")
                         and not token.startswith("--")]
                errexit = any("e" in token[1:]
                              for token in flags) \
                    or "errexit" in head
                pipefail = "pipefail" in head
                return (True, errexit, pipefail)
            return (True, True, True)
        # A workflow with jobs but no trigger never runs:
        # GitHub rejects a file with no "on:", and "on: []"
        # is the same empty promise. It passed as CI
        # present beside a badge showing no status.
        # [ \t] not \s: \s* after the colon ate the
        # newline and captured the first event ("push:")
        # as the trigger value, so the block form was
        # never read as a block at all.
        trigger = re.search(
            r"""(?m)^["']?on["']?[ \t]*:[ \t]*(.*)$""",
            text)
        if not trigger:
            return False
        value = trigger.group(1).strip()
        if value[:1] in ("{", "["):
            # A flow trigger wrapped over several lines
            # ("on: {\n  workflow_dispatch: {}\n}") read
            # as the bare "{" and counted as CI present,
            # because no event name was ever seen. Read
            # to the closing bracket.
            depth = value.count("{") + value.count("[") \
                - value.count("}") - value.count("]")
            rest_lines = text[trigger.end():].splitlines()
            index = 0
            while depth > 0 and index < len(rest_lines) \
                    and index < 50:
                line = rest_lines[index]
                if re.match(r"jobs[ \t]*:", line):
                    break
                value += " " + line.strip()
                depth += line.count("{") + line.count("[") \
                    - line.count("}") - line.count("]")
                index += 1
        if value in ("[]", "{}", "null", "~"):
            return False
        # Only a trigger that fires on a change gates
        # it. A manual-only or nightly-only trigger
        # ("workflow_dispatch", "schedule", a reusable
        # "workflow_call") never does, and neither does
        # an event about something else entirely:
        # "on: [issues]", "on: [release]", "on: [watch]"
        # and "on: [fork]" all counted as CI present
        # beside a badge that never moves on a push.
        # A pull_request filtered to types that never
        # carry new code ("types: [closed]", "[labeled]")
        # is the same promise. Push, an unfiltered
        # pull_request(_target) or merge_group beside
        # them is CI.
        gating = {"push", "pull_request",
                  "pull_request_target", "merge_group"}
        gating_types = {"opened", "synchronize",
                        "reopened", "ready_for_review"}

        def _pr_types_neutered(types):
            return bool(types) and not (
                set(types) & gating_types)

        if value:
            inline = set(re.findall(
                r"(?:^|[\[{,\s])[\"']?([a-z][a-z_]*)"
                r"[\"']?\s*(?::|,|\]|}|$)", value))
            if reusable:
                # A reusable-workflow call to a file with
                # no workflow_call trigger is rejected by
                # GitHub; the target existing was enough.
                if "workflow_call" not in inline:
                    return False
            elif inline and not (inline & gating):
                return False
            if inline and not (inline & {"push",
                                         "merge_group"}):
                flow_types = re.search(
                    r"\btypes\s*:\s*\[([^\]]*)\]", value)
                if flow_types and _pr_types_neutered(
                        re.findall(r"[a-z_]+",
                                   flow_types.group(1))):
                    return False
            # A flow trigger filtered to tags only
            # ("on: {push: {tags: ['v*']}}") runs on
            # releases, never on a branch push or pull
            # request: it gates nothing.
            if re.search(r"\bpush\s*:", value) \
                    and re.search(r"\btags\s*:", value) \
                    and not re.search(
                        r"\bbranches\s*:", value) \
                    and "pull_request" not in value:
                return False
            # A flow filter with no surviving positive
            # pattern ("{push: {branches: ['!main']}}")
            # never fires: GitHub requires a positive
            # pattern, and one negated later cancels
            # itself. It counted as CI beside the block
            # form fixed below.
            if "pull_request" not in value \
                    and "merge_group" not in value:
                for flow in re.finditer(
                        r"\b(?:branches|tags|paths)\s*:\s*"
                        r"\[([^\]]*)\]", value):
                    patterns = [
                        item.strip(" \t\"'")
                        for item in flow.group(1).split(",")
                        if item.strip()]
                    if patterns and not any(
                            not pattern.startswith("!")
                            and "!" + pattern not in
                            patterns[patterns.index(pattern):]
                            for pattern in patterns):
                        return False
            # A flow event filtered to nothing never
            # fires, as the block form below already
            # knew: "on: {push: {branches-ignore:
            # ['**']}}", the paths-ignore twin and an
            # empty "branches: []" all counted as CI
            # present, and a push so filtered beside a
            # closed-only pull_request counted too. Read
            # each top-level event segment on its own: a
            # surviving gating event beside a filtered
            # one is still CI.
            if not reusable and value.startswith("{"):
                segments = []
                depth = 0
                start = 1
                quote = ""
                for pos, char in enumerate(value):
                    if quote:
                        if char == quote:
                            quote = ""
                    elif char in "\"'":
                        quote = char
                    elif char in "{[":
                        depth += 1
                    elif char in "}]":
                        depth -= 1
                        if depth == 0:
                            segments.append(value[start:pos])
                    elif char == "," and depth == 1:
                        segments.append(value[start:pos])
                        start = pos + 1

                def _flow_patterns(segment, key):
                    flow = re.search(
                        r"\b" + key + r"\s*:\s*\[([^\]]*)\]",
                        segment)
                    if not flow:
                        return None
                    return [
                        item.strip(" \t\"'")
                        for item in flow.group(1).split(",")
                        if item.strip()]

                def _segment_neutered(name, segment):
                    for key in ("branches-ignore",
                                "paths-ignore"):
                        patterns = _flow_patterns(
                            segment, key)
                        if patterns and "**" in patterns:
                            return True
                    for key in ("branches", "tags",
                                "paths"):
                        patterns = _flow_patterns(
                            segment, key)
                        if patterns is not None \
                                and not patterns:
                            return True
                        if patterns and not any(
                                not pattern.startswith("!")
                                for pattern in patterns):
                            return True
                    if name in ("pull_request",
                                "pull_request_target"):
                        types = _flow_patterns(
                            segment, "types")
                        if types and _pr_types_neutered(
                                types):
                            return True
                    if name == "push" and re.search(
                            r"\btags\s*:", segment) \
                            and not re.search(
                                r"\bbranches\s*:", segment):
                        return True
                    return False

                gating_segments = []
                for segment in segments:
                    name_match = re.match(
                        r"\s*[\"']?([a-z][a-z_]*)[\"']?"
                        r"\s*:", segment)
                    if name_match and \
                            name_match.group(1) in gating:
                        gating_segments.append(
                            (name_match.group(1), segment))
                if gating_segments and all(
                        _segment_neutered(name, segment)
                        for name, segment
                        in gating_segments):
                    return False
        if not value:
            rest = text[trigger.end():]
            if not re.search(r"(?m)^[ \t]+\S", rest):
                return False
            # A trigger filtered to nothing never fires:
            # branches-ignore/paths-ignore/tags-ignore of
            # "**" (or an empty branches/tags/paths list)
            # on every event counted as CI present beside
            # a badge that never updates.
            block = []
            for line in rest.splitlines():
                if line.strip() and not line[0].isspace():
                    break
                block.append(line)
            events = []
            event_indent = None
            for line in block:
                if not line.strip() \
                        or line.lstrip().startswith("#"):
                    continue
                indent = len(line) - len(line.lstrip())
                if event_indent is None:
                    event_indent = indent
                if indent == event_indent and re.match(
                        r"\s*[\w-]+\s*:", line):
                    events.append([line])
                elif events:
                    events[-1].append(line)
            checkout_files = None

            def _paths_match_nothing(event_lines):
                # A paths filter naming only files the
                # checkout does not hold ("paths:
                # ['nope/**']") never fires on any change
                # this repo can make. A pattern shape this
                # reader cannot evaluate (braces, negation)
                # keeps the benefit of the doubt.
                nonlocal checkout_files
                patterns = []
                lines = event_lines
                for i, line in enumerate(lines):
                    flow = re.match(
                        r"\s*paths\s*:\s*\[([^\]]*)\]",
                        line)
                    if flow:
                        patterns.extend(
                            item.strip(" \t\"'")
                            for item in
                            flow.group(1).split(",")
                            if item.strip())
                        continue
                    if re.match(
                            r"\s*paths\s*:\s*(?:#.*)?$",
                            line):
                        indent = len(line) - len(
                            line.lstrip())
                        for follow in lines[i + 1:]:
                            if not follow.strip():
                                continue
                            findent = len(follow) - len(
                                follow.lstrip())
                            if findent <= indent:
                                break
                            item = re.match(
                                r"\s*-\s*(.+?)\s*$",
                                follow)
                            if item:
                                patterns.append(
                                    item.group(1).strip(
                                        "\"'"))
                if not patterns or any(
                        pattern.startswith("!")
                        or "{" in pattern
                        for pattern in patterns):
                    return False
                if checkout_files is None:
                    checkout_files = []
                    for path in sorted(root.rglob("*")):
                        if len(checkout_files) >= 5000:
                            break
                        if ".git" in path.parts:
                            continue
                        if path.is_file() and _inside(
                                root, path):
                            checkout_files.append(
                                path.relative_to(root)
                                .as_posix())
                def _matches(pattern, path):
                    if not re.search(r"[*?\[]", pattern):
                        plain = pattern.rstrip("/")
                        return path == plain or \
                            path.startswith(plain + "/")
                    regex = ""
                    index = 0
                    while index < len(pattern):
                        if pattern.startswith("**/", index):
                            regex += "(?:.*/)?"
                            index += 3
                        elif pattern.startswith(
                                "/**", index) and \
                                index + 3 == len(pattern):
                            regex += "(?:/.*)?"
                            index += 3
                        elif pattern.startswith(
                                "**", index):
                            regex += ".*"
                            index += 2
                        elif pattern[index] == "*":
                            regex += "[^/]*"
                            index += 1
                        elif pattern[index] == "?":
                            regex += "[^/]"
                            index += 1
                        else:
                            regex += re.escape(
                                pattern[index])
                            index += 1
                    return re.fullmatch(regex, path) \
                        is not None
                return not any(
                    _matches(pattern, path)
                    for pattern in patterns
                    for path in checkout_files)

            def _neutered(event_lines):
                body = "\n".join(event_lines)
                # A push filtered to tags only runs on
                # releases and gates no change; beside a
                # pull_request event the other event is
                # the CI and this one is just neutered.
                name = re.match(
                    r"\s*[\"']?([\w-]+)[\"']?\s*:",
                    event_lines[0])
                if name and name.group(1) == "push" \
                        and re.search(
                            r"(?m)^\s*tags\s*:", body) \
                        and not re.search(
                            r"(?m)^\s*branches\s*:", body):
                    return True
                if _paths_match_nothing(event_lines):
                    return True
                # A branches/tags/paths filter with no
                # surviving positive pattern never fires:
                # "branches: ['!main']" (GitHub requires a
                # positive pattern) and "['main', '!main']"
                # (the negation cancels the only positive)
                # counted as CI beside the "**"-ignore
                # form. A surviving positive ("['*',
                # '!main']") still gates.
                for key in ("branches", "tags", "paths"):
                    patterns = []
                    for i, line in enumerate(event_lines):
                        flow = re.match(
                            r"\s*" + key +
                            r"\s*:\s*\[([^\]]*)\]", line)
                        if flow:
                            patterns.extend(
                                item.strip(" \t\"'")
                                for item in
                                flow.group(1).split(",")
                                if item.strip())
                            continue
                        if re.match(
                                r"\s*" + key +
                                r"\s*:\s*(?:#.*)?$", line):
                            indent = len(line) - len(
                                line.lstrip())
                            for follow in \
                                    event_lines[i + 1:]:
                                if not follow.strip():
                                    continue
                                if len(follow) - len(
                                        follow.lstrip()) \
                                        <= indent:
                                    break
                                item = re.match(
                                    r"\s*-\s*(.+?)\s*$",
                                    follow)
                                if item:
                                    patterns.append(
                                        item.group(1).strip(
                                            "\"'"))
                    if patterns and not any(
                            not pattern.startswith("!")
                            and "!" + pattern not in
                            patterns[patterns.index(pattern):]
                            for pattern in patterns):
                        return True
                if re.search(
                        r"(?m)^\s*(?:branches|tags|paths)"
                        r"-ignore\s*:\s*\[[^\]]*"
                        r"['\"]\*\*['\"]", body):
                    return True
                if re.search(
                        r"(?m)^\s*(?:branches|tags|paths)"
                        r"\s*:\s*\[\s*\]", body):
                    return True
                lines = event_lines
                for i, line in enumerate(lines):
                    if re.match(
                            r"\s*(?:branches|tags|paths)"
                            r"-ignore\s*:\s*(?:#.*)?$", line):
                        indent = len(line) - len(
                            line.lstrip())
                        for follow in lines[i + 1:]:
                            if not follow.strip():
                                continue
                            findent = len(follow) - len(
                                follow.lstrip())
                            if findent <= indent:
                                break
                            if re.match(
                                    r"\s*-\s*['\"]\*\*"
                                    r"['\"]\s*(?:#.*)?$",
                                    follow):
                                return True
                return False
            def _gating(event_lines):
                name = re.match(
                    r"\s*[\"']?([\w-]+)[\"']?\s*:",
                    event_lines[0])
                if not name or name.group(1) not in gating:
                    return False
                if name.group(1) in ("pull_request",
                                     "pull_request_target"):
                    types = []
                    for i, line in enumerate(event_lines):
                        flow = re.match(
                            r"\s*types\s*:\s*\[([^\]]*)\]",
                            line)
                        if flow:
                            types.extend(re.findall(
                                r"[a-z_]+", flow.group(1)))
                            continue
                        if re.match(
                                r"\s*types\s*:\s*(?:#.*)?$",
                                line):
                            indent = len(line) - len(
                                line.lstrip())
                            for follow in \
                                    event_lines[i + 1:]:
                                if not follow.strip():
                                    continue
                                if len(follow) - len(
                                        follow.lstrip()) \
                                        <= indent:
                                    break
                                item = re.match(
                                    r"\s*-\s*[\"']?"
                                    r"([a-z_]+)", follow)
                                if item:
                                    types.append(
                                        item.group(1))
                    if _pr_types_neutered(types):
                        return False
                return True

            if reusable:
                if not any(
                        re.match(
                            r"\s*[\"']?workflow_call[\"']?\s*:",
                            event[0])
                        for event in events):
                    return False
            elif not events or not any(
                    _gating(event) and not _neutered(event)
                    for event in events):
                return False
        # "jobs: {}" runs nothing, and a bare "jobs:" with no
        # job under it is the same empty promise. A flow
        # mapping with a job in it runs that job.
        if re.search(r"(?m)^jobs\s*:\s*\{\s*[^}\s]",
                     text):
            # Flow form is still a job that must do
            # something: {steps: [{run: 'true'}]} and a
            # checkout-only flow job are CI theatre. The
            # unquoted spelling is the same step: only
            # run: 'pytest' was read, so a real
            # {steps: [{run: pytest}]} job was called
            # no CI at all.
            runs = [quoted or bare.strip()
                    for quoted, bare in re.findall(
                        r"run\s*:\s*(?:['\"]([^'\"]*)['\"]"
                        r"|([^,}\]\n]+))", text)]
            uses = re.findall(
                r"uses\s*:\s*['\"]?([^,'\"}\]]+)", text)
            if runs and not re.search(
                    r"runs-on\s*:\s*[^,}\]\s]", text):
                # No runs-on is rejected by GitHub in flow
                # form too; a reusable-workflow uses job
                # legitimately has none and no run steps.
                return False
            if re.search(
                    r"(?<![\w-])if\s*:\s*['\"]?(?:false|no|off"
                    r"|\$\{\{\s*(?:false|!true)\s*\}\})",
                    text):
                return False
            # The expression spelling is the same switch:
            # "continue-on-error: ${{ true }}" (job, step
            # and flow forms) counted as CI that can fail.
            if re.search(r"continue-on-error\s*:\s*['\"]?(?:true|yes|on|\$\{\{\s*(?:true|!false|1\s*==\s*1)\s*\}\})",
                         text):
                return False
            return any(
                _script_can_fail(run, root)
                for run in runs) or any(
                    not _is_setup_use(use)
                    for use in uses)
        match = re.search(r"(?m)^jobs\s*:\s*(\{\})?\s*(?:#.*)?$",
                          text)
        if not match or match.group(1):
            return False
        rest = text[match.end():]
        if not re.search(r"(?m)^[ \t]+\S", rest):
            return False
        # Every job switched off with "if: false" runs
        # nothing, however real the steps under it look.
        # A job with neither steps nor uses is rejected by
        # GitHub, steps: [] runs nothing, and a reusable
        # workflow call to a local file that is not in the
        # checkout is rejected too; each counted as CI.
        # A job whose only steps check out the code or
        # echo, a job or step that cannot fail
        # (continue-on-error), a disabled only step and
        # a job with no runs-on are CI theatre: the badge
        # goes green and nothing was tested. Each counted
        # as CI present beside a real test job.
        jobs = []
        job_indent = None
        key_indent = None
        step_indent = None
        in_steps = False
        run_block_indent = None

        def _step_key(step, text):
            if text.strip().startswith("{"):
                # A flow step ("- {run: pytest}") is the
                # same step as the block spelling.
                for quoted, bare in re.findall(
                        r"run\s*:\s*(?:['\"]([^'\"]*)['\"]"
                        r"|([^,}\]\n]+))", text):
                    step["run"].append(quoted or bare.strip())
                use = re.search(
                    r"uses\s*:\s*['\"]?([^,'\"}\]]+)", text)
                if use:
                    step["uses"] = use.group(1).strip()
                if re.search(
                        r"(?<![\w-])if\s*:\s*['\"]?"
                        r"(?:false|no|off)\b", text):
                    step["off"] = True
                if re.search(
                        r"continue-on-error\s*:\s*['\"]?"
                        r"(?:true|yes|on)\b", text):
                    step["coe"] = True
                return
            pair = re.match(
                r"\s*(run|uses|if|continue-on-error|name"
                r"|shell)\s*:\s*(.*?)\s*$", text)
            if not pair:
                return
            key, value = pair.group(1), pair.group(2)
            # Only a paired quote is YAML quoting:
            # stripping every trailing quote unbalanced
            # "run: pytest -k 'not test'" into a script
            # no selector pattern could read.
            if len(value) >= 2 and value[0] == value[-1] \
                    and value[0] in "\"'":
                value = value[1:-1]
            if key == "run":
                if value in ("|", ">", "|-", ">-", "|+",
                             ">+"):
                    step["run_block"] = True
                elif value:
                    step["run"].append(value)
            elif key == "uses":
                step["uses"] = value
            elif key == "shell":
                step["shell"] = value
            elif key == "if" and _if_never(value):
                step["off"] = True
            elif key == "continue-on-error" and (
                    value.lower() in ("true", "yes", "on")
                    or _const_expr(value) is True):
                step["coe"] = True

        for line in rest.splitlines():
            if not line.strip() or line.lstrip().startswith("#"):
                continue
            indent = len(line) - len(line.lstrip())
            if indent == 0:
                break
            if job_indent is None:
                job_indent = indent
            job_line = re.match(r"\s*([\w-]+)\s*:", line)
            if indent == job_indent and job_line:
                jobs.append({"off": False, "steps": False,
                             "uses": None, "runs_on": False,
                             "shell": None,
                             "defaults": False,
                             "runs_on_block": False,
                             "coe": False, "step_list": [],
                             "env_collect": None,
                             "matrix_empty": False,
                             "strategy_indent": None,
                             "matrix_indent": None,
                             "matrix_key_indent": None,
                             "id": job_line.group(1),
                             "needs": [], "needs_block": False,
                             "matrix_dims": {},
                             "matrix_excludes": [],
                             "matrix_include": False,
                             "matrix_dim": None,
                             "exclude_indent": None})
                # A whole job in flow form on its own line
                # ("test: {runs-on: ubuntu-latest, steps:
                # [{run: pytest}]}") is the same job: only
                # the block spelling was read, so real CI
                # was called missing.
                if "{" in line:
                    job = jobs[-1]
                    if re.search(
                            r"runs-on\s*:\s*[^,}\]\s]", line):
                        job["runs_on"] = True
                    if re.search(
                            r"(?<![\w-])if\s*:\s*['\"]?"
                            r"(?:false|no|off)\b", line):
                        job["off"] = True
                    if re.search(
                            r"continue-on-error\s*:\s*['\"]?"
                            r"(?:true|yes|on)\b", line):
                        job["coe"] = True
                    flow_runs = [
                        quoted or bare.strip()
                        for quoted, bare in re.findall(
                            r"run\s*:\s*(?:['\"]([^'\"]*)['\"]"
                            r"|([^,}\]\n]+))", line)]
                    flow_uses = [
                        use for use in re.findall(
                            r"uses\s*:\s*['\"]?"
                            r"([^,'\"}\]]+)", line)
                        if not _is_setup_use(use)]
                    if flow_runs or flow_uses or re.search(
                            r"steps\s*:\s*\[\s*[^\]\s]", line):
                        job["steps"] = True
                        job["step_list"].append({
                            "off": False, "coe": False,
                            "uses": (flow_uses[0]
                                     if flow_uses else None),
                            "run": flow_runs,
                            "shell": None,
                            "env_collect": None})
                key_indent = None
                step_indent = None
                in_steps = False
                run_block_indent = None
                continue
            if not jobs or indent <= job_indent:
                continue
            job = jobs[-1]
            if key_indent is None:
                key_indent = indent
            if run_block_indent is not None and \
                    indent > run_block_indent and \
                    job["step_list"]:
                job["step_list"][-1]["run"].append(
                    line.strip())
                continue
            run_block_indent = None
            # An empty matrix dimension (or include list)
            # spawns no job at all: the workflow is green
            # because nothing ran. An empty exclude list
            # excludes nothing and is not empty.
            if job["matrix_key_indent"] is not None:
                if indent <= job["matrix_key_indent"]:
                    job["matrix_empty"] = True
                job["matrix_key_indent"] = None
            if job["needs_block"] and indent > key_indent:
                needed = re.match(
                    r"\s*-\s*([\w-]+)\s*(?:#.*)?$", line)
                if needed:
                    job["needs"].append(needed.group(1))
                    continue
            if indent == key_indent:
                job["needs_block"] = False
            if indent == key_indent and re.match(
                    r"\s*strategy\s*:", line):
                job["strategy_indent"] = indent
            elif job["strategy_indent"] is not None \
                    and indent > job["strategy_indent"]:
                matrix_line = re.match(
                    r"\s*matrix\s*:\s*(.*)$", line)
                if matrix_line:
                    job["matrix_indent"] = indent
                    if re.search(
                            r"(?<!exclude)\w[\w-]*\s*:"
                            r"\s*\[\s*\]",
                            matrix_line.group(1)):
                        job["matrix_empty"] = True
                elif job["matrix_indent"] is not None \
                        and indent > job["matrix_indent"]:
                    # A matrix whose exclude list removes
                    # every combination spawns no job, like
                    # the empty dimension: read the values
                    # and the excludes to tell. An include
                    # list can add combinations back, so it
                    # keeps the benefit of the doubt.
                    def _value(raw):
                        return raw.strip().strip("\"'").split(
                            " #")[0].strip()
                    if job["exclude_indent"] is not None \
                            and indent > \
                            job["exclude_indent"]:
                        entry = re.match(
                            r"\s*-\s*([\w-]+)\s*:\s*(.+)$",
                            line)
                        pair = re.match(
                            r"\s*([\w-]+)\s*:\s*(.+)$",
                            line)
                        if entry:
                            job["matrix_excludes"].append(
                                {entry.group(1):
                                 _value(entry.group(2))})
                        elif pair and \
                                job["matrix_excludes"]:
                            job["matrix_excludes"][-1][
                                pair.group(1)] = _value(
                                    pair.group(2))
                    elif job["matrix_dim"] is not None \
                            and indent > \
                            job["matrix_dim"][1]:
                        item = re.match(
                            r"\s*-\s*(.+?)\s*$", line)
                        if item:
                            job["matrix_dims"].setdefault(
                                job["matrix_dim"][0],
                                []).append(
                                    _value(item.group(1)))
                    else:
                        job["exclude_indent"] = None
                        job["matrix_dim"] = None
                        dimension = re.match(
                            r"\s*([\w-]+)\s*:\s*(.*)$",
                            line)
                        if dimension:
                            name = dimension.group(1)
                            rest = dimension.group(2)
                            if name == "include":
                                job["matrix_include"] = True
                                if re.fullmatch(
                                        r"\[\s*\]\s*"
                                        r"(?:#.*)?", rest):
                                    job["matrix_empty"] = \
                                        True
                                elif not rest.strip():
                                    job["matrix_key_indent"] \
                                        = indent
                            elif name == "exclude":
                                flow = re.findall(
                                    r"\{([^}]*)\}", rest)
                                for body in flow:
                                    job["matrix_excludes"] \
                                        .append({
                                            k.strip():
                                            _value(v)
                                            for k, v in (
                                                part.split(
                                                    ":", 1)
                                                for part in
                                                body.split(",")
                                                if ":" in part)})
                                if not rest.strip():
                                    job["exclude_indent"] \
                                        = indent
                            elif re.fullmatch(
                                    r"\[\s*\]\s*(?:#.*)?",
                                    rest):
                                job["matrix_empty"] = True
                            elif not rest.strip():
                                job["matrix_key_indent"] \
                                    = indent
                                job["matrix_dim"] = (
                                    name, indent)
                                job["matrix_dims"] \
                                    .setdefault(name, [])
                            else:
                                flow = re.match(
                                    r"\[(.*)\]\s*"
                                    r"(?:#.*)?$", rest)
                                if flow:
                                    job["matrix_dims"][
                                        name] = [
                                        _value(item)
                                        for item in
                                        flow.group(1)
                                        .split(",")
                                        if item.strip()]
            addopts_line = re.search(
                r"(?:^|\{)\s*PYTEST_ADDOPTS\s*:\s*"
                r"([^,}\n]*)", line)
            if addopts_line and (
                    "env" in line.split(
                        "PYTEST_ADDOPTS")[0]
                    or re.match(
                        r"\s*PYTEST_ADDOPTS\s*:", line)):
                collect = _addopts_collect(
                    addopts_line.group(1))
                if in_steps and job["step_list"]:
                    job["step_list"][-1]["env_collect"] = \
                        collect
                elif not in_steps:
                    job["env_collect"] = collect
            if indent == key_indent:
                in_steps = False
                job["defaults"] = bool(re.match(
                    r"\s*defaults\s*:\s*(?:#.*)?$", line))
                if job["runs_on_block"]:
                    job["runs_on_block"] = False
                if job["steps"] == "pending" and \
                        re.match(r"\s*-\s", line):
                    job["steps"] = True
                    in_steps = True
                    step_indent = indent
                elif (job_if := re.match(
                        r"\s*if\s*:\s*(.+?)\s*(?:#.*)?$",
                        line)) and _if_never(job_if.group(1)):
                    job["off"] = True
                elif re.match(
                        r"\s*steps\s*:\s*\[\s*[^\]\s]",
                        line):
                    job["steps"] = True
                    # Flow steps on the steps line itself:
                    # [{run: pytest}] / [{uses: ...}].
                    step = {"off": False, "coe": False,
                            "uses": None, "run": [],
                            "shell": None,
                            "env_collect": None}
                    for quoted, bare in re.findall(
                            r"run\s*:\s*(?:['\"]([^'\"]*)['\"]"
                            r"|([^,}\]\n]+))", line):
                        step["run"].append(
                            quoted or bare.strip())
                    for use in re.findall(
                            r"uses\s*:\s*['\"]?"
                            r"([^,'\"}\]]+)", line):
                        if not _is_setup_use(use):
                            step["uses"] = use
                    if re.search(
                            r"continue-on-error\s*:\s*['\"]?(?:true|yes|on|\$\{\{\s*(?:true|!false|1\s*==\s*1)\s*\}\})",
                            line):
                        step["coe"] = True
                    job["step_list"].append(step)
                elif re.match(
                        r"\s*steps\s*:\s*(?:#.*)?$", line):
                    job["steps"] = "pending"
                    in_steps = True
                runs_on = re.match(
                    r"\s*runs-on\s*:\s*(.*?)\s*$", line)
                if runs_on:
                    value = runs_on.group(1).split(
                        " #")[0].strip()
                    if value in ("[]", "{}", "''", '""',
                                 "null", "~"):
                        # An empty runs-on is rejected by
                        # GitHub like a missing one; the
                        # bracket alone read as a runner.
                        job["runs_on"] = False
                    elif value:
                        job["runs_on"] = True
                    else:
                        job["runs_on_block"] = True
                coe = re.match(
                    r"\s*continue-on-error\s*:\s*(.+?)"
                    r"\s*(?:#.*)?$", line)
                if coe and (coe.group(1).strip("\"'").lower()
                            in ("true", "yes", "on")
                            or _const_expr(coe.group(1))
                            is True):
                    job["coe"] = True
                uses = re.match(
                    r"\s*uses\s*:\s*(\S+)", line)
                if uses:
                    job["uses"] = uses.group(1).strip(
                        "\"'")
                needs = re.match(
                    r"\s*needs\s*:\s*(.*?)\s*$", line)
                if needs:
                    value = needs.group(1)
                    if not value:
                        job["needs_block"] = True
                    elif value.startswith("["):
                        job["needs"].extend(
                            item.strip().strip("\"'")
                            for item in value.strip("[]")
                            .split(",") if item.strip())
                    else:
                        job["needs"].append(
                            value.strip("\"'"))
                continue
            if indent > key_indent and job["defaults"]:
                shell_line = re.match(
                    r"\s*shell\s*:\s*(.+?)\s*$", line)
                if shell_line:
                    job["shell"] = shell_line.group(1) \
                        .strip("\"'")
            elif indent > key_indent \
                    and job["runs_on_block"]:
                # Block runs-on ("runs-on:" then a label
                # list, or a group/labels mapping) is a
                # real runner; only the flow spelling was
                # read, so self-hosted CI was called
                # theatre.
                job["runs_on"] = True
                job["runs_on_block"] = False
            if indent > key_indent and in_steps:
                item = re.match(r"\s*-\s+(.*)$", line)
                if item and (step_indent is None or
                             indent == step_indent):
                    step_indent = indent
                    job["steps"] = True
                    step = {"off": False, "coe": False,
                            "uses": None, "run": [],
                            "shell": None,
                            "env_collect": None}
                    job["step_list"].append(step)
                    _step_key(step, item.group(1))
                    if step.pop("run_block", False):
                        run_block_indent = indent
                    continue
                if job["step_list"]:
                    step = job["step_list"][-1]
                    _step_key(step, line.strip())
                    if step.pop("run_block", False):
                        run_block_indent = indent

        def _meaningful(step, job):
            if step["off"] or step["coe"]:
                return False
            if step["uses"] and \
                    step["uses"].startswith("./"):
                # A local composite action whose steps
                # only echo is the same theatre with the
                # echo one file away; a missing action
                # fails the step red and keeps the count,
                # as does a node/docker action.
                action_dir = root / step["uses"][2:]
                for name in ("action.yml", "action.yaml"):
                    action = action_dir / name
                    if action.is_file() and _inside(
                            root, action):
                        body = _read(action)
                        if re.search(
                                r"(?m)^\s*using\s*:\s*"
                                r"['\"]?composite", body):
                            runs = re.findall(
                                r"(?m)^\s*-?\s*run\s*:\s*"
                                r"(.+?)\s*$", body)
                            uses = re.findall(
                                r"(?m)^\s*-?\s*uses\s*:\s*"
                                r"(\S+)", body)
                            return any(
                                _script_can_fail(
                                    run.strip("\"'"), root)
                                for run in runs) or any(
                                    not _is_setup_use(use)
                                    for use in uses)
                        break
                return True
            if step["uses"] and \
                    not _is_setup_use(step["uses"]):
                return True
            # "pytest || true" and "! pytest" are CI
            # theatre with a real command in them: the
            # step goes green exactly when tests fail.
            runs, errexit, pipefail = _shell_mode(
                step.get("shell") or job.get("shell")
                or workflow_shell)
            if not runs:
                return False
            script = "\n".join(step["run"])
            env_collect = step.get("env_collect")
            if env_collect is None:
                env_collect = job.get("env_collect")
            if env_collect is None:
                env_collect = workflow_env_collect
            if env_collect:
                script = re.sub(
                    r"\bpytest\b", "pytest --collect-only",
                    script)
            if not errexit:
                script = "set +e\n" + script
            return _script_can_fail(
                script, root, pipefail=pipefail)

        def _matrix_excluded(job):
            dims = {name: values for name, values
                    in job["matrix_dims"].items() if values}
            if not dims or not job["matrix_excludes"] \
                    or job["matrix_include"]:
                return False
            import itertools
            names = sorted(dims)
            combos = [dict(zip(names, values))
                      for values in itertools.product(
                          *(dims[name] for name in names))]
            return bool(combos) and all(
                any(all(combo.get(key) == value
                        for key, value in exclude.items())
                    for exclude in job["matrix_excludes"])
                for combo in combos)

        def _runnable(job):
            if job["off"] or job["coe"] \
                    or job["matrix_empty"] \
                    or _matrix_excluded(job):
                return False
            if job["steps"] is True:
                # No runs-on is rejected by GitHub; a
                # step list nobody parsed (an exotic
                # shape) keeps the old benefit of doubt.
                if not job["runs_on"]:
                    return False
                if not job["step_list"]:
                    return True
                return any(_meaningful(step, job)
                           for step in job["step_list"])
            uses = job["uses"]
            if not uses:
                return False
            if uses.startswith("./"):
                target = root / uses[2:].split("@")[0]
                return target.is_file() \
                    and _inside(root, target) \
                    and depth < 3 \
                    and _has_jobs(target, reusable=True,
                                  depth=depth + 1)
            return True
        # A needs naming no job in the workflow (or a
        # needs cycle) is rejected by GitHub outright:
        # the whole file runs nothing, however real the
        # steps under it look, and it counted as CI.
        job_ids = {job["id"] for job in jobs}
        if any(needed not in job_ids
               for job in jobs for needed in job["needs"]):
            return False
        needs_by_id = {job["id"]: job["needs"]
                       for job in jobs}
        visiting, visited = set(), set()

        def _cyclic(job_id):
            if job_id in visited:
                return False
            if job_id in visiting:
                return True
            visiting.add(job_id)
            cyclic = any(_cyclic(needed)
                         for needed in
                         needs_by_id.get(job_id, []))
            visiting.discard(job_id)
            visited.add(job_id)
            return cyclic

        if any(_cyclic(job_id) for job_id in job_ids):
            return False
        return bool(jobs) and any(
            _runnable(job) for job in jobs)

    workflows = [path for path in workflow_dir.glob("*")
                 if path.is_file() and _inside(root, path)
                 and path.suffix.lower() in (".yml", ".yaml")
                 and _has_jobs(path)] \
        if workflow_dir.is_dir() else []
    if not workflows:
        # Gitea/Forgejo Actions read the same workflow
        # files from their own directories; a repo whose
        # tests run there was told it had no CI.
        for forge_dir in (root / ".gitea" / "workflows",
                          root / ".forgejo" / "workflows"):
            workflows = [
                path for path in forge_dir.glob("*")
                if path.is_file() and _inside(root, path)
                and path.suffix.lower() in (".yml", ".yaml")
                and _has_jobs(path)] \
                if forge_dir.is_dir() else []
            if workflows:
                break
    if not workflows:
        # The badge check reads GitLab, Azure, CircleCI,
        # AppVeyor, Buildkite and Woodpecker badges as CI,
        # but this check only knew GitHub Actions: a repo
        # whose tests run on any of those (or Travis,
        # Jenkins, Bitbucket, Drone) was told it had no CI
        # and to add a workflow beside the config it has.
        # An empty, comment-only or name-only file runs
        # nothing, as with a workflow holding only a name.
        def _runs_something(path):
            lines = [
                line.strip() for line in _read(path).splitlines()
                if line.strip()
                and not line.strip().startswith(("#", "//"))]
            return any(
                not re.match(
                    r"(?i)(?:name|version|kind|type|"
                    r"format_version|image)\s*[:=]",
                    line)
                for line in lines)

        ci_configs = (
            ".gitlab-ci.yml", ".gitlab-ci.yaml",
            "azure-pipelines.yml", "azure-pipelines.yaml",
            ".azure-pipelines.yml", ".azure-pipelines.yaml",
            ".circleci/config.yml", ".circleci/config.yaml",
            ".travis.yml", ".travis.yaml",
            "appveyor.yml", "appveyor.yaml",
            ".appveyor.yml", ".appveyor.yaml",
            "bitbucket-pipelines.yml",
            "bitbucket-pipelines.yaml",
            "Jenkinsfile", ".buildkite/pipeline.yml",
            ".buildkite/pipeline.yaml",
            ".woodpecker.yml", ".woodpecker.yaml",
            ".drone.yml", ".drone.yaml",
            # SourceHut, Cirrus, Codemagic, Semaphore,
            # Bitrise and TeamCity configs are CI beside
            # the GitLab/Azure forms; each read as no CI.
            ".build.yml", ".build.yaml",
            ".cirrus.yml", ".cirrus.yaml",
            "codemagic.yaml", "codemagic.yml",
            ".semaphore/semaphore.yml",
            ".semaphore/semaphore.yaml",
            "bitrise.yml", "bitrise.yaml",
            ".teamcity/settings.kts")
        # A config holding only stages/trigger/version
        # lines runs nothing: a GitLab file with stages
        # and no job, an Azure file with a trigger and no
        # steps and a Jenkinsfile with no pipeline all
        # passed as CI present. Each service's own job
        # shape is the gate where it has one.
        ci_shapes = {
            ".gitlab-ci.yml": r"(?m)^\s*(?:script|include|"
                              r"trigger)\s*:",
            ".gitlab-ci.yaml": r"(?m)^\s*(?:script|include|"
                               r"trigger)\s*:",
            "azure-pipelines.yml":
                r"(?m)^\s*(?:steps|jobs|stages)\s*:",
            "azure-pipelines.yaml":
                r"(?m)^\s*(?:steps|jobs|stages)\s*:",
            ".azure-pipelines.yml":
                r"(?m)^\s*(?:steps|jobs|stages)\s*:",
            ".azure-pipelines.yaml":
                r"(?m)^\s*(?:steps|jobs|stages)\s*:",
            ".circleci/config.yml":
                r"(?m)^\s*(?:jobs|workflows)\s*:",
            ".circleci/config.yaml":
                r"(?m)^\s*(?:jobs|workflows)\s*:",
            "bitbucket-pipelines.yml":
                r"(?m)^\s*pipelines\s*:",
            "bitbucket-pipelines.yaml":
                r"(?m)^\s*pipelines\s*:",
            "Jenkinsfile": r"\b(?:pipeline|node)\s*\{",
            ".buildkite/pipeline.yml": r"(?m)^\s*steps\s*:",
            ".buildkite/pipeline.yaml": r"(?m)^\s*steps\s*:",
            ".woodpecker.yml": r"(?m)^\s*steps\s*:",
            ".woodpecker.yaml": r"(?m)^\s*steps\s*:",
            ".drone.yml": r"(?m)^\s*steps\s*:",
            ".drone.yaml": r"(?m)^\s*steps\s*:",
        }
        workflows = [
            candidate for name in ci_configs
            if (candidate := _first(root, [name])) is not None
            and _runs_something(candidate)
            and (name not in ci_shapes
                 or re.search(ci_shapes[name],
                              _read(candidate)))]
        if not workflows:
            woodpecker_dir = root / ".woodpecker"
            workflows = [
                path for path in woodpecker_dir.glob("*")
                if path.is_file() and _inside(root, path)
                and path.suffix.lower() in (".yml", ".yaml")
                and _runs_something(path)] \
                if woodpecker_dir.is_dir() else []
    if not workflows:
        report.add("community.ci", "warning", "No CI workflow found",
                   "Run the tests in CI (GitHub Actions or another "
                   "CI service) so the badge means something.")


METADATA_KEYS = frozenset({"description", "topics", "homepage", "repo"})


def _validate_metadata(metadata: dict):
    # Config and metadata files are user input. A wrong type or a
    # misspelt key must be a clear error, not a traceback deep in a
    # check or a setting silently ignored.
    unknown = sorted(set(metadata) - METADATA_KEYS)
    if unknown:
        raise ValueError("unknown metadata key(s): " + ", ".join(unknown))
    for key in ("description", "homepage", "repo"):
        if key in metadata and not isinstance(metadata[key], str):
            raise ValueError(f"metadata '{key}' must be a string")
    topics = metadata.get("topics", [])
    if not isinstance(topics, str) and not (
            isinstance(topics, list)
            and all(isinstance(item, str) for item in topics)):
        raise ValueError(
            "metadata 'topics' must be a string or a list of strings")
    # A repo that is not owner/name ("noslash", "a/b/c",
    # a pasted URL) was accepted and then compared against
    # badge targets as if it were one: every badge read as
    # another repository's, or the check meant nothing.
    repo = _normalise_repo(metadata.get("repo", ""))
    if repo and not re.fullmatch(
            r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?"
            r"/[A-Za-z0-9._-]{1,100}", repo):
        raise ValueError(
            "metadata 'repo' must look like owner/name")
    # A lone surrogate from a JSON escape ("\ud800") rode
    # into finding text and crashed the report print with
    # a codec error instead of naming the bad input.
    values = [metadata.get(key, "")
              for key in ("description", "homepage", "repo")]
    values += [topics] if isinstance(topics, str) else topics
    if any(isinstance(value, str) and any(
            0xD800 <= ord(char) <= 0xDFFF for char in value)
           for value in values):
        raise ValueError(
            "metadata text holds a lone surrogate")


def lint(root, metadata=None, today=None, disabled=()):
    root = Path(root)
    report = Report(root=str(root))
    # Corrupt caller input is a clear ValueError, not a
    # traceback deep in a check (today="2026" crashed on
    # .year only when a README existed; disabled=123
    # crashed iterating it; metadata=[] silently became {}).
    if today is not None and not isinstance(today, date):
        raise ValueError("today must be a date")
    if metadata is not None and not isinstance(metadata, dict):
        raise ValueError("metadata must be a dict")
    if isinstance(disabled, str) or not isinstance(
            disabled, (list, tuple, set, frozenset)) or not all(
            isinstance(item, str) for item in disabled):
        raise ValueError("disabled must be a list of check names")
    today = today or date.today()
    metadata = metadata or {}
    _validate_metadata(metadata)
    readme_text = check_readme(root, report, today)
    check_licence(root, report, today, readme_text)
    check_metadata(root, report, metadata, readme_text)
    check_badges(readme_text, report, metadata, root=root)
    check_social_preview(root, report)
    check_community_files(root, report)
    if disabled:
        unknown = sorted(set(disabled) - KNOWN_CHECKS)
        if unknown:
            # A typo here would silently leave the check running while
            # the user believes it is off. Refuse instead.
            raise ValueError(
                "unknown check(s) in disable list: " + ", ".join(unknown))
        report.findings = [f for f in report.findings
                           if f.check not in set(disabled)]
        # Disabling every failing check must not read as a clean 100.
        # The score stands, but the report names what was switched off.
        report.disabled = sorted(set(disabled))
        # A disabled check did not run for this report, however
        # it was evaluated before filtering.
        report.checks_run = len(
            report.evaluated - set(report.disabled))
    return report


def _plain(text) -> str:
    # Finding text quotes the repo back (homepage, topics, link
    # targets): an ANSI escape in one recoloured the terminal
    # report and a newline forged extra finding lines.
    cleaned = "".join(
        char for char in str(text)
        if ord(char) >= 0x20 and ord(char) != 0x7F
        and not 0xD800 <= ord(char) <= 0xDFFF
        and not 0x202A <= ord(char) <= 0x202E
        and not 0x2066 <= ord(char) <= 0x2069
        # Invisible format/tag characters make the finding
        # read as words it does not hold.
        and not 0x200B <= ord(char) <= 0x200F
        and not 0x2060 <= ord(char) <= 0x206F
        and ord(char) not in (0x00AD, 0x180E, 0xFEFF, 0x061C)
        and not 0xE0000 <= ord(char) <= 0xE007F)
    return " ".join(cleaned.split())


def _by_severity(findings):
    # Errors first, then warnings, then info (stable within a
    # severity): check order buried the one ERROR that failed
    # CI under INFO notes in the log and the job summary.
    order = {name: i for i, name in enumerate(SEVERITIES)}
    return sorted(findings, key=lambda f: order[f.severity])


def _no_findings_line(report: Report) -> str:
    # "Looks tidy" is a claim about the repository; with
    # checks disabled — or none run at all — it is a claim
    # nobody checked.
    if not report.checks_run:
        return "No checks ran; nothing was verified."
    if report.disabled:
        return "No findings in the checks that ran."
    return "No findings. Shopfront looks tidy."

def format_text(report: Report) -> str:
    lines = [f"Shopfront score: {report.score}/100 "
             f"({len(report.errors)} error(s), {len(report.warnings)} warning(s), "
             f"{report.checks_run} checks)"]
    icons = {"error": "ERROR", "warning": "WARN ", "info": "INFO "}
    for finding in _by_severity(report.findings):
        lines.append(f"{icons[finding.severity]} [{finding.check}] "
                     f"{_plain(finding.message)}")
        if finding.fix:
            lines.append(f"      fix: {_plain(finding.fix)}")
    if not report.findings:
        lines.append(_no_findings_line(report))
    if report.disabled:
        lines.append(f"Disabled checks ({len(report.disabled)}): "
                     + ", ".join(_plain(name)
                                 for name in report.disabled))
    return "\n".join(lines)


def _cell(text: str) -> str:
    """Escape text for a Markdown table cell.

    The pipe was escaped but nothing else: a homepage or link
    target holding <img ...> or [click](...) rendered as live
    HTML/a live link in the step summary a reviewer reads."""
    flat = _plain(text).replace("`", "'")
    for char in "\\|[]":
        flat = flat.replace(char, "\\" + char)
    flat = flat.replace("<", "&lt;").replace(">", "&gt;")
    # A bare URL, www. host or email in a finding (the
    # homepage being flagged, quoted back) autolinked in
    # the step summary: the reviewer could click the
    # very address the finding warns about. The escaped
    # punctuation renders as itself and breaks the
    # autolink parse.
    flat = flat.replace("://", ":\\//")
    flat = re.sub(r"(?<![\w.])www\.", r"www\\.", flat)
    flat = re.sub(r"([\w.+-])@([\w-]+\.)", r"\1\\@\2",
                  flat)
    return flat


def format_markdown(report: Report) -> str:
    lines = [f"## Repo shopfront: {report.score}/100", "",
             f"{len(report.errors)} error(s), {len(report.warnings)} warning(s) "
             f"across {report.checks_run} checks.", ""]
    if report.findings:
        lines += ["| Severity | Check | Finding | Fix |", "|---|---|---|---|"]
        for f in _by_severity(report.findings):
            lines.append(f"| {f.severity} | `{f.check}` | "
                         f"{_cell(f.message)} | {_cell(f.fix)} |")
    else:
        lines.append(_no_findings_line(report))
    if report.disabled:
        lines += ["", f"Disabled checks ({len(report.disabled)}): "
                  + ", ".join(f"`{_cell(name)}`"
                              for name in report.disabled)]
    return "\n".join(lines)
