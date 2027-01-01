import json
import struct
import tempfile
import unittest
import zlib
from datetime import date
from pathlib import Path

from shopfront_linter.cli import main
from shopfront_linter.core import format_markdown, format_text, lint

TODAY = date(2026, 12, 18)
GOOD_README = """# Widget

[![CI](https://github.com/acme/widget/actions/workflows/ci.yml/badge.svg)](https://github.com/acme/widget/actions/workflows/ci.yml)

Widget turns plain lists into tidy tables for busy maintainers who
want a dependable little tool with no account, no cloud service and
no setup beyond a single install command on any modern machine. It
reads ordinary text files, keeps the original order, aligns every
column, and prints output that pastes cleanly into issues, release
notes, documentation pages and team updates without extra formatting
work or manual spacing corrections afterwards.

## Install

```bash
pip install widget
widget --help
```

## Usage

Run `widget lists.txt` and it prints a table. Version v1.2.3 is the
current release in 2026, with examples in [the guide](docs/guide.md).

MIT licensed.
"""
MIT = """MIT License

Copyright (c) 2026 Acme

Permission is hereby granted, free of charge, to any person obtaining a copy
"""


def png_bytes(width, height):
    def chunk(kind, data):
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(
            ">I", zlib.crc32(body) & 0xFFFFFFFF)
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    raw = b"\x00" + b"\x00\x00\x00" * width
    idat = zlib.compress(raw * height)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr)
            + chunk(b"IDAT", idat) + chunk(b"IEND", b""))


def make_repo(root, readme=GOOD_README, licence=MIT):
    root = Path(root)
    if readme is not None:
        (root / "README.md").write_text(readme)
    if licence is not None:
        (root / "LICENSE").write_text(licence)
    (root / "docs").mkdir(exist_ok=True)
    (root / "docs" / "guide.md").write_text("# Guide\n")
    (root / "docs" / "social-preview.png").write_bytes(png_bytes(1280, 640))
    (root / "CONTRIBUTING.md").write_text("# Contributing\n")
    templates = root / ".github" / "ISSUE_TEMPLATE"
    templates.mkdir(parents=True, exist_ok=True)
    (templates / "bug.md").write_text("bug\n")
    workflows = root / ".github" / "workflows"
    workflows.mkdir(parents=True, exist_ok=True)
    (workflows / "ci.yml").write_text(
        "name: CI\non: [push]\njobs:\n  test:\n"
        "    runs-on: ubuntu-latest\n"
        "    steps:\n      - run: pytest\n")
    (root / "pyproject.toml").write_text(
        '[project]\nversion = "1.2.3"\ndescription = "Tidy tables from plain lists"\n')
    return root


GOOD_META = {"description": "Tidy tables from plain lists for maintainers",
             "topics": ["cli", "python", "tables"],
             "homepage": "https://widget.acme.dev",
             "repo": "acme/widget"}


class LintTests(unittest.TestCase):
    def checks(self, report):
        return {f.check for f in report.findings}

    def test_tidy_repo_scores_high(self):
        with tempfile.TemporaryDirectory() as tmp:
            report = lint(make_repo(tmp), metadata=GOOD_META, today=TODAY)
            self.assertEqual(report.errors, [])
            self.assertEqual(report.warnings, [])
            self.assertGreaterEqual(report.score, 95)

    def test_missing_readme_and_licence_are_errors(self):
        with tempfile.TemporaryDirectory() as tmp:
            report = lint(make_repo(tmp, readme=None, licence=None), today=TODAY)
            self.assertIn("readme.exists", self.checks(report))
            self.assertIn("licence.exists", self.checks(report))
            self.assertLess(report.score, 70)

    def test_broken_local_link_and_placeholder(self):
        with tempfile.TemporaryDirectory() as tmp:
            readme = GOOD_README + "\nTODO: see [missing](docs/nope.md)\n"
            report = lint(make_repo(tmp, readme=readme),
                          metadata=GOOD_META, today=TODAY)
            self.assertIn("readme.local-links", self.checks(report))
            self.assertIn("readme.placeholder", self.checks(report))

    def test_placeholder_quoted_as_code_is_not_a_finding(self):
        with tempfile.TemporaryDirectory() as tmp:
            readme = GOOD_README + "\nIt flags `TODO` and `lorem ipsum`.\n"
            report = lint(make_repo(tmp, readme=readme),
                          metadata=GOOD_META, today=TODAY)
            self.assertNotIn("readme.placeholder", self.checks(report))

    def test_example_links_in_code_are_not_broken_links(self):
        with tempfile.TemporaryDirectory() as tmp:
            readme = GOOD_README + (
                "\nLink like this:\n\n```markdown\n"
                "[guide](docs/example-only.md)\n"
                "![](docs/example.png)\n```\n"
                "or inline `[x](docs/also-example.md)`.\n")
            report = lint(make_repo(tmp, readme=readme),
                          metadata=GOOD_META, today=TODAY)
            self.assertNotIn("readme.local-links", self.checks(report))
            self.assertNotIn("readme.image-alt", self.checks(report))

    def test_uninstall_and_unlicensed_do_not_satisfy_readme_checks(self):
        with tempfile.TemporaryDirectory() as tmp:
            readme = ("# Widget\n\n" + "word " * 90
                      + "\nHow to uninstall it. It is unlicensed.\n\n"
                      "```\nwidget --help\n```\n")
            report = lint(make_repo(tmp, readme=readme),
                          metadata=dict(GOOD_META, homepage="https://"),
                          today=TODAY)
            self.assertIn("readme.install", self.checks(report))
            self.assertIn("readme.licence", self.checks(report))
            self.assertIn("metadata.homepage", self.checks(report))

    def test_badge_pointing_at_other_repo(self):
        with tempfile.TemporaryDirectory() as tmp:
            meta = dict(GOOD_META, repo="someone/else")
            report = lint(make_repo(tmp), metadata=meta, today=TODAY)
            self.assertIn("badges.repo", self.checks(report))

    def test_topics_must_be_lowercase_hyphen(self):
        with tempfile.TemporaryDirectory() as tmp:
            meta = dict(GOOD_META, topics=["CLI Tools", "Python"])
            report = lint(make_repo(tmp), metadata=meta, today=TODAY)
            self.assertIn("metadata.topics", self.checks(report))

    def test_social_preview_wrong_size(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_repo(tmp)
            (root / "docs" / "social-preview.png").write_bytes(png_bytes(800, 400))
            report = lint(root, metadata=GOOD_META, today=TODAY)
            self.assertIn("social-preview.size", self.checks(report))

    def test_social_preview_jpeg_wrong_size(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_repo(tmp)
            (root / "docs" / "social-preview.png").unlink()
            # Minimal JPEG: SOI, then SOF0 carrying 800x400.
            sof = b"\xff\xc0" + struct.pack(">H", 17) + b"\x08" + \
                struct.pack(">HH", 400, 800) + b"\x03" + b"\x00" * 9
            (root / "docs" / "social-preview.jpg").write_bytes(
                b"\xff\xd8" + sof)
            report = lint(root, metadata=GOOD_META, today=TODAY)
            self.assertIn("social-preview.size", self.checks(report))

    def test_fake_png_header_is_not_a_social_preview(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_repo(tmp)
            # Signature, junk where the IHDR chunk belongs, and
            # 1280x640 at the dimension offsets.
            (root / "docs" / "social-preview.png").write_bytes(
                b"\x89PNG\r\n\x1a\n" + b"JUNKJUNK"
                + struct.pack(">II", 1280, 640) + b"\x00" * 9)
            report = lint(root, metadata=GOOD_META, today=TODAY)
            self.assertIn("social-preview.size", self.checks(report))

    def test_local_link_with_encoded_space(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_repo(tmp, readme=GOOD_README +
                             "\n[notes](docs/my%20notes.md)\n")
            (root / "docs" / "my notes.md").write_text("# Notes\n")
            report = lint(root, metadata=GOOD_META, today=TODAY)
            self.assertNotIn("readme.local-links", self.checks(report))

    def test_broken_image_and_reference_links_are_errors(self):
        with tempfile.TemporaryDirectory() as tmp:
            readme = GOOD_README + (
                "\n![demo](docs/missing.gif)\n"
                "[guide][g]\n[g]: docs/missing.md\n"
                '<img src="docs/missing.png">\n')
            report = lint(make_repo(tmp, readme=readme),
                          metadata=GOOD_META, today=TODAY)
            messages = [f.message for f in report.findings
                        if f.check == "readme.local-links"]
            self.assertEqual(len(messages), 3, messages)

    def test_non_file_links_are_not_local_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            readme = GOOD_README + (
                "\n[call](tel:+441234567890) [mail](mailto:a@example.org) "
                "[top](#widget) [site](/acme/widget) "
                "[cdn](//example.org/x.png)\n")
            report = lint(make_repo(tmp, readme=readme),
                          metadata=GOOD_META, today=TODAY)
            self.assertNotIn("readme.local-links", self.checks(report))

    def test_version_mismatch_is_stale_claim(self):
        with tempfile.TemporaryDirectory() as tmp:
            readme = GOOD_README.replace("v1.2.3", "v0.9.0")
            report = lint(make_repo(tmp, readme=readme),
                          metadata=GOOD_META, today=TODAY)
            self.assertIn("stale.version-mismatch", self.checks(report))

    def test_empty_idat_and_comment_gif_are_not_previews(self):
        def chunk(kind, data):
            body = kind + data
            return struct.pack(">I", len(data)) + body + struct.pack(
                ">I", zlib.crc32(body) & 0xFFFFFFFF)
        ihdr = struct.pack(">IIBBBBB", 1280, 640, 8, 2, 0, 0, 0)
        with tempfile.TemporaryDirectory() as tmp:
            root = make_repo(tmp)
            (root / "docs" / "social-preview.png").write_bytes(
                b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr)
                + chunk(b"IDAT", b"") + chunk(b"IEND", b""))
            report = lint(root, metadata=GOOD_META, today=TODAY)
            self.assertIn("social-preview.size", self.checks(report))
        with tempfile.TemporaryDirectory() as tmp:
            root = make_repo(tmp)
            (root / "docs" / "social-preview.png").unlink()
            # A comma inside a comment extension is not an
            # image descriptor.
            (root / "docs" / "social-preview.gif").write_bytes(
                b"GIF89a" + struct.pack("<HH", 1280, 640)
                + b"\x00\x00\x00"
                + b"\x21\xfe\x0bhello,world\x00\x3b")
            report = lint(root, metadata=GOOD_META, today=TODAY)
            self.assertIn("social-preview.size", self.checks(report))

    def test_indented_code_is_not_prose_and_is_an_example(self):
        readme = ("# Widget\n\nInstall it. MIT licensed. "
                  + "word " * 90
                  + "\n\n    TODO example\n    [x](missing.md)\n"
                  + "    run widget --go\n")
        with tempfile.TemporaryDirectory() as tmp:
            report = lint(make_repo(tmp, readme=readme),
                          metadata=GOOD_META, today=TODAY)
            self.assertNotIn("readme.placeholder",
                             self.checks(report))
            self.assertNotIn("readme.local-links",
                             self.checks(report))
            self.assertNotIn("readme.example", self.checks(report))

    def test_v_prefixed_project_version_matches_readme(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_repo(tmp)
            (root / "package.json").write_text(
                '{"version": "v1.2.3"}')
            report = lint(root, metadata=GOOD_META, today=TODAY)
            self.assertNotIn("stale.version-mismatch",
                             self.checks(report))

    def test_disabled_checks_are_dropped(self):
        with tempfile.TemporaryDirectory() as tmp:
            report = lint(make_repo(tmp, licence=None), today=TODAY,
                          disabled=["licence.exists"])
            self.assertNotIn("licence.exists", self.checks(report))

    def test_disabled_checks_are_named_in_every_format(self):
        # A score earned by switching checks off must say so.
        with tempfile.TemporaryDirectory() as tmp:
            report = lint(make_repo(tmp, licence=None), metadata=GOOD_META,
                          today=TODAY, disabled=["licence.exists"])
            self.assertEqual(report.disabled, ["licence.exists"])
            self.assertEqual(report.to_dict()["disabled"], ["licence.exists"])
            self.assertIn("Disabled checks (1): licence.exists",
                          format_text(report))
            self.assertIn("Disabled checks (1): `licence.exists`",
                          format_markdown(report))

    def test_too_many_and_duplicate_topics(self):
        with tempfile.TemporaryDirectory() as tmp:
            meta = dict(GOOD_META, topics=[f"topic-{i}" for i in range(9)])
            report = lint(make_repo(tmp), metadata=meta, today=TODAY)
            self.assertIn("metadata.topics", self.checks(report))
            meta = dict(GOOD_META, topics=["cli", "cli", "python"])
            report = lint(make_repo(tmp), metadata=meta, today=TODAY)
            self.assertTrue(any("Duplicate" in f.message
                                for f in report.findings))

    def test_markdown_report_escapes_pipes(self):
        with tempfile.TemporaryDirectory() as tmp:
            meta = dict(GOOD_META, homepage="https://example.org/a|b")
            report = lint(make_repo(tmp, licence=None), metadata=meta,
                          today=TODAY)
            # No finding carries the pipe; force one through the table.
            report.add("metadata.homepage", "warning",
                       "Homepage has a | pipe\nand a newline", "fix | it")
            text = format_markdown(report)
            self.assertIn("\\|", text)
            self.assertNotIn("pipe\nand", text)

    def test_markdown_report(self):
        with tempfile.TemporaryDirectory() as tmp:
            report = lint(make_repo(tmp, licence=None), today=TODAY)
            text = format_markdown(report)
            self.assertIn("Repo shopfront:", text)
            self.assertIn("licence.exists", text)

    def test_reports_list_errors_before_warnings_and_info(self):
        # Check order buried the ERROR that failed CI under INFO
        # notes; a reader scanning the log or job summary should
        # meet the worst finding first.
        with tempfile.TemporaryDirectory() as tmp:
            report = lint(make_repo(tmp), today=TODAY)
            report.findings.clear()
            report.add("a.info", "info", "info first")
            report.add("b.error", "error", "error second")
            report.add("c.warn", "warning", "warn third")
            text = format_text(report)
            self.assertLess(text.index("ERROR"), text.index("WARN"))
            self.assertLess(text.index("WARN"), text.index("INFO"))
            markdown = format_markdown(report)
            self.assertLess(markdown.index("| error"),
                            markdown.index("| warning"))
            self.assertLess(markdown.index("| warning"),
                            markdown.index("| info"))


class CliTests(unittest.TestCase):
    def test_cli_json_and_exit_codes(self):
        with tempfile.TemporaryDirectory() as tmp:
            make_repo(tmp)
            code = main([tmp, "--format", "json",
                         "--description", GOOD_META["description"],
                         "--topics", "cli,python,tables",
                         "--homepage", GOOD_META["homepage"],
                         "--repo", "acme/widget"])
            self.assertEqual(code, 0)

    def test_cli_fails_on_error_by_default(self):
        with tempfile.TemporaryDirectory() as tmp:
            make_repo(tmp, licence=None)
            self.assertEqual(main([tmp]), 1)
            self.assertEqual(main([tmp, "--fail-on", "never"]), 0)

    def test_cli_min_score(self):
        with tempfile.TemporaryDirectory() as tmp:
            make_repo(tmp, licence=None)
            self.assertEqual(main([tmp, "--fail-on", "never",
                                   "--min-score", "99"]), 1)

    def test_cli_rejects_bad_config_instead_of_traceback(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_repo(tmp)
            (root / ".shopfront.json").write_text("{not json")
            self.assertEqual(main([tmp]), 2)
            (root / ".shopfront.json").write_text(
                json.dumps({"disable": "licence.exists"}))
            self.assertEqual(main([tmp]), 2)
            (root / ".shopfront.json").write_text(
                json.dumps({"disable": ["licence.exits"]}))
            self.assertEqual(main([tmp]), 2)
            # Wrong types and misspelt keys used to crash or vanish.
            (root / ".shopfront.json").write_text(json.dumps(
                {"metadata": {"topics": [123], "description": 42}}))
            self.assertEqual(main([tmp]), 2)
            (root / ".shopfront.json").write_text(json.dumps(
                {"disbale": ["licence.exists"]}))
            self.assertEqual(main([tmp]), 2)
            (root / ".shopfront.json").write_text(json.dumps(
                {"metadata": {"topic": ["cli"]}}))
            self.assertEqual(main([tmp]), 2)

    def test_cli_rejects_out_of_range_min_score(self):
        with tempfile.TemporaryDirectory() as tmp:
            make_repo(tmp)
            self.assertEqual(main([tmp, "--min-score", "101"]), 2)

    def test_version_flag(self):
        with self.assertRaises(SystemExit) as caught:
            main(["--version"])
        self.assertEqual(caught.exception.code, 0)

    def test_cli_config_disables_checks(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_repo(tmp, licence=None)
            (root / ".shopfront.json").write_text(
                json.dumps({"disable": ["licence.exists"]}))
            self.assertEqual(main([tmp]), 0)


    def test_licence_copyright_range_is_current_at_its_end_year(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_repo(tmp, licence=MIT.replace(
                "Copyright (c) 2026", "Copyright (c) 2020-2026"))
            report = lint(root, today=TODAY)
            self.assertNotIn("licence.year",
                             [f.check for f in report.findings])


    def test_licence_copyright_year_list_is_current_at_its_last_year(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_repo(tmp, licence=MIT.replace(
                "Copyright (c) 2026", "Copyright (c) 2020, 2024, 2026"))
            report = lint(root, today=TODAY)
            self.assertNotIn("licence.year",
                             [f.check for f in report.findings])

    def test_readme_link_escaping_the_repo_is_broken(self):
        with tempfile.TemporaryDirectory() as tmp:
            outside = Path(tmp) / "outside.md"
            outside.write_text("exists here, not on GitHub")
            (Path(tmp) / "repo").mkdir()
            root = make_repo(Path(tmp) / "repo",
                             readme=GOOD_README + "\n[up](../outside.md)\n")
            report = lint(root, today=TODAY)
            self.assertIn("readme.local-links",
                          [f.check for f in report.findings])


    def test_report_text_cannot_inject_html_or_terminal_codes(self):
        with tempfile.TemporaryDirectory() as tmp:
            report = lint(make_repo(tmp), today=TODAY, metadata={
                "homepage": 'https://x.example/"><img src=x '
                            'onerror=alert(1)>'})
            markdown = format_markdown(report)
            self.assertNotIn("<img", markdown)
            report.add("metadata.topics", "warning",
                       "bad\x1b[31m\nERROR forged", "fix")
            text = format_text(report)
            self.assertNotIn("\x1b", text)
            self.assertNotIn("\nERROR forged", text)

    def test_github_readme_and_licence_variants_count(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".github").mkdir()
            (root / ".github" / "README.md").write_text(GOOD_README)
            (root / "LICENSE-MIT").write_text(MIT)
            # config.yml alone and an empty workflow are not
            # templates or CI.
            templates = root / ".github" / "ISSUE_TEMPLATE"
            templates.mkdir()
            (templates / "config.yml").write_text(
                "blank_issues_enabled: false\n")
            workflows = root / ".github" / "workflows"
            workflows.mkdir()
            (workflows / "ci.yml").write_text("")
            checks = [f.check for f in lint(root, today=TODAY).findings]
            self.assertNotIn("readme.exists", checks)
            self.assertNotIn("licence.exists", checks)
            self.assertIn("community.issue-templates", checks)
            self.assertIn("community.ci", checks)

    def test_checks_run_counts_named_checks_not_hand_totals(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_repo(tmp)
            report = lint(root, metadata=GOOD_META, today=TODAY)
            self.assertEqual(report.checks_run, 32)
            disabled = lint(root, metadata=GOOD_META, today=TODAY,
                            disabled=["licence.exists",
                                      "social-preview.size"])
            self.assertEqual(disabled.checks_run, 30)

    def test_bogus_ihdr_fields_are_not_a_preview(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_repo(tmp)
            ihdr = struct.pack(">IIBBBBB", 1280, 640, 99, 99, 9, 9, 9)
            png = (b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 13)
                   + b"IHDR" + ihdr + struct.pack(
                       ">I", zlib.crc32(b"IHDR" + ihdr) & 0xFFFFFFFF))
            (root / "docs" / "social-preview.png").write_bytes(png)
            checks = [f.check for f in lint(
                root, metadata=GOOD_META, today=TODAY).findings]
            self.assertIn("social-preview.size", checks)

    def test_topics_github_would_reject_are_flagged(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_repo(tmp)
            report = lint(root, today=TODAY, metadata={
                "topics": ["a--b", "trailing-", "x" * 51, "fine-topic"]})
            flagged = [f.message for f in report.findings
                       if f.check == "metadata.topics"]
            self.assertTrue(any("a--b" in m and "trailing-" in m
                                for m in flagged), flagged)


    def test_missing_explicit_config_and_duplicate_keys(self):
        # A named config that does not exist was silently
        # ignored, and duplicate JSON keys kept the last list.
        with tempfile.TemporaryDirectory() as tmp:
            root = make_repo(tmp)
            self.assertEqual(
                main([tmp, "--config", str(root / "nope.json")]), 2)
            (root / ".shopfront.json").write_text(
                '{"disable": [], "disable": ["licence.exists"]}')
            self.assertEqual(main([tmp]), 2)


    def test_lowercase_files_count_and_escaping_symlinks_do_not(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "readme.md").write_text(
                "# Hi\n\n" + "word " * 100
                + "\ninstall\n```x```\nMIT licence\n")
            (root / "license").write_text("MIT License\n")
            checks = [f.check for f in lint(
                root, metadata=GOOD_META, today=TODAY).findings]
            self.assertNotIn("readme.exists", checks)
            self.assertNotIn("licence.exists", checks)
        with tempfile.TemporaryDirectory() as tmp, \
                tempfile.TemporaryDirectory() as outside:
            root = Path(tmp)
            (Path(outside) / "README.md").write_text("# Outside\n")
            (root / "README.md").symlink_to(Path(outside) / "README.md")
            (root / ".github" / "workflows").mkdir(parents=True)
            (root / ".github" / "workflows" / "ci.yml").write_text(
                "name: CI\non: push\njobs: {}\n")
            (root / "CONTRIBUTING.md").write_text("")
            checks = [f.check for f in lint(
                root, metadata=GOOD_META, today=TODAY).findings]
            self.assertIn("readme.exists", checks)
            self.assertIn("community.ci", checks)
            self.assertIn("community.contributing", checks)


    def test_preview_must_be_an_uploadable_image(self):
        # IHDR+IEND with no image data, and a 2 MB file with
        # perfect dimensions, both passed as a good preview.
        with tempfile.TemporaryDirectory() as tmp:
            root = make_repo(tmp)
            preview = root / "docs" / "social-preview.png"

            def chunk(kind, data):
                return struct.pack(">I", len(data)) + kind + data \
                    + struct.pack(
                        ">I", zlib.crc32(kind + data) & 0xFFFFFFFF)

            ihdr = struct.pack(">IIBBBBB", 1280, 640, 8, 6, 0, 0, 0)
            preview.write_bytes(b"\x89PNG\r\n\x1a\n"
                                + chunk(b"IHDR", ihdr)
                                + chunk(b"IEND", b""))
            checks = [f.check for f in lint(
                root, metadata=GOOD_META, today=TODAY).findings]
            self.assertIn("social-preview.size", checks)
            preview.write_bytes(png_bytes(1280, 640)
                                + b"\x00" * (2 * 1024 * 1024))
            messages = [f.message for f in lint(
                root, metadata=GOOD_META, today=TODAY).findings
                if f.check == "social-preview.size"]
            self.assertTrue(any("1 MB" in m for m in messages),
                            messages)


    def test_metadata_inputs_read_as_written(self):
        # A [tool.other] version invented a mismatch, a repo
        # given as a URL read as the wrong badge target, and a
        # credential-bearing homepage passed in silence.
        with tempfile.TemporaryDirectory() as tmp:
            root = make_repo(tmp)
            (root / "pyproject.toml").write_text(
                '[tool.other]\nversion = "9.9.9"\n'
                'description = "not the project"\n')
            report = lint(root, metadata=GOOD_META, today=TODAY)
            self.assertNotIn(
                "stale.version-mismatch",
                [f.check for f in report.findings])
            for repo in ("https://github.com/acme/widget",
                         "git@github.com:acme/widget.git",
                         "acme/widget.git"):
                report = lint(root, today=TODAY,
                              metadata=dict(GOOD_META, repo=repo))
                self.assertNotIn(
                    "badges.repo", [f.check for f in report.findings],
                    repo)
            for homepage in ("https://user:secret@widget.acme.dev",
                             "https://localhost:3000",
                             "https://example.com"):
                report = lint(root, today=TODAY, metadata=dict(
                    GOOD_META, homepage=homepage))
                messages = [f.message for f in report.findings
                            if f.check == "metadata.homepage"]
                self.assertTrue(messages, homepage)
                self.assertNotIn("secret", " ".join(messages))

    def test_corrupt_package_json_and_project_urls_homepage(self):
        # A package.json holding a list crashed the lint, and
        # duplicate version keys kept the last copy and
        # invented a README mismatch. The PEP 621 homepage
        # home, [project.urls], was never read.
        with tempfile.TemporaryDirectory() as tmp:
            root = make_repo(tmp)
            for content in ("[]", '"hello"', "42",
                            '{"version": "1.2.3", "version": "9.9.9"}'):
                (root / "package.json").write_text(content)
                report = lint(root, metadata=GOOD_META, today=TODAY)
                self.assertNotIn(
                    "stale.version-mismatch",
                    {f.check for f in report.findings}, content)
            (root / "package.json").unlink()
            (root / "pyproject.toml").write_text(
                '[project]\nversion = "1.2.3"\n'
                'description = "Tidy tables from plain lists"\n'
                '[project.urls]\n'
                'Homepage = "https://widget.acme.dev"\n')
            meta = dict(GOOD_META)
            del meta["homepage"]
            report = lint(root, metadata=meta, today=TODAY)
            self.assertNotIn(
                "metadata.homepage",
                {f.check for f in report.findings})

    def test_badge_forms_and_what_counts_as_ci(self):
        # A licence badge satisfied the build-status check by
        # containing the word "badge", and shields/codecov
        # badges pointing at another repository passed.
        with tempfile.TemporaryDirectory() as tmp:
            root = make_repo(tmp, readme=GOOD_README.replace(
                "[![CI](https://github.com/acme/widget/actions/"
                "workflows/ci.yml/badge.svg)]"
                "(https://github.com/acme/widget/actions/"
                "workflows/ci.yml)",
                "![license](https://img.shields.io/badge/"
                "license-MIT-blue)"))
            report = lint(root, metadata=GOOD_META, today=TODAY)
            self.assertIn("badges.ci",
                          {f.check for f in report.findings})
            for badge in (
                    "![CI](https://img.shields.io/github/actions/"
                    "workflow/status/other/repo/ci.yml)",
                    "![cov](https://codecov.io/gh/other/repo/"
                    "branch/main/graph/badge.svg)",
                    '<img src="https://github.com/other/repo/'
                    'actions/workflows/ci.yml/badge.svg">'):
                (root / "README.md").write_text(
                    GOOD_README + "\n" + badge + "\n")
                report = lint(root, metadata=GOOD_META, today=TODAY)
                self.assertIn(
                    "badges.repo",
                    {f.check for f in report.findings}, badge)

    def test_licence_choice_private_homepage_and_github_preview(self):
        # An empty LICENSE shadowed LICENSE-MIT, a homepage
        # on a LAN address passed, and a .github JPEG preview
        # was not looked for.
        with tempfile.TemporaryDirectory() as tmp:
            root = make_repo(tmp, licence="")
            (root / "LICENSE-MIT").write_text(MIT)
            (root / "docs" / "social-preview.png").unlink()
            (root / ".github" / "social-preview.jpg").write_bytes(
                png_bytes(1280, 640))
            for homepage in ("https://192.168.1.10/admin",
                             "https://10.0.0.5",
                             "https://sub.example.com"):
                report = lint(root, today=TODAY, metadata=dict(
                    GOOD_META, homepage=homepage))
                checks = {f.check for f in report.findings}
                self.assertIn("metadata.homepage", checks, homepage)
                self.assertNotIn("licence.recognised", checks)
                self.assertNotIn("social-preview.exists", checks)

    def test_readme_title_anchor_and_image_forms(self):
        # A setext title read as no title, a #no-such-heading
        # anchor and a broken angle-bracket link passed, and
        # empty-alt reference/HTML images were not read.
        with tempfile.TemporaryDirectory() as tmp:
            readme = GOOD_README.replace(
                "# Widget", "Widget\n======")
            root = make_repo(tmp, readme=readme)
            report = lint(root, metadata=GOOD_META, today=TODAY)
            self.assertNotIn("readme.title",
                             {f.check for f in report.findings})
            (root / "README.md").write_text(
                readme + "\n[ok](#install) [bad](#no-such-heading) "
                "[angle](<docs/my file.md>) ![ ][img] "
                '<img src="docs/guide.md">\n\n[img]: docs/guide.md\n')
            report = lint(root, metadata=GOOD_META, today=TODAY)
            checks = {f.check for f in report.findings}
            messages = [f.message for f in report.findings
                        if f.check == "readme.local-links"]
            self.assertIn("readme.local-links", checks)
            self.assertTrue(
                any("#no-such-heading" in m for m in messages),
                messages)
            self.assertTrue(
                any("my file" in m for m in messages), messages)
            self.assertFalse(
                any("#install" in m for m in messages), messages)
            self.assertIn("readme.image-alt", checks)


class Round30ShopfrontTests(unittest.TestCase):
    def _lint(self, files, metadata=None):
        import tempfile
        from datetime import date
        from pathlib import Path

        from shopfront_linter.core import lint

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        for name, text in files.items():
            path = root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
        return lint(root, metadata=metadata or {},
                    today=date(2026, 12, 31))

    def test_homepage_host_spellings_and_query_credentials(self):
        readme = "# T\n\ninstall licence\n" + "word " * 90
        for homepage in (
                "https://localhost./x", "https://example.com./x",
                "https://0x7f.0.0.1/x",
                "https://abc123.ngrok-free.app/x",
                "https://abc123.serveo.net/x",
                "https://webhook.site/abc123secret",
                "https://docs.python.org/?api_key=secret123"):
            report = self._lint(
                {"README.md": readme},
                {"homepage": homepage,
                 "description": "x" * 30,
                 "topics": ["a", "b", "c"]})
            self.assertTrue(any(
                f.check == "metadata.homepage"
                for f in report.findings), homepage)

    def test_code_quoted_badge_and_title_do_not_count(self):
        readme = (
            "```\n# Not a title\n"
            "![CI](https://github.com/other/repo/actions/"
            "workflows/ci.yml/badge.svg)\n```\n\n"
            "install licence\n" + "word " * 90)
        report = self._lint(
            {"README.md": readme},
            {"repo": "me/mine", "description": "x" * 30,
             "topics": ["a", "b", "c"],
             "homepage": "https://docs.python.org/x"})
        checks = [f.check for f in report.findings]
        self.assertIn("readme.title", checks)
        self.assertNotIn("badges.repo", checks)

    def test_empty_contributing_does_not_shadow_real_guide(self):
        readme = "# T\n\ninstall licence\n" + "word " * 90
        report = self._lint({
            "README.md": readme,
            "CONTRIBUTING.md": "",
            ".github/CONTRIBUTING.md": "Run the tests.",
        })
        self.assertNotIn(
            "community.contributing",
            [f.check for f in report.findings])

    def test_tilde_fence_and_html_comment_do_not_count_as_prose(self):
        readme = (
            "~~~\n# Not a title\n"
            "![CI](https://github.com/other/repo/actions/"
            "workflows/ci.yml/badge.svg)\n~~~\n\n"
            "<!-- [x](missing.md) TODO -->\n"
            "install licence\n" + "word " * 90
            + "\n~~~\nexample\n~~~\n")
        report = self._lint(
            {"README.md": readme},
            {"repo": "me/mine", "description": "x" * 30,
             "topics": ["a", "b", "c"],
             "homepage": "https://docs.python.org/x"})
        checks = [f.check for f in report.findings]
        self.assertIn("readme.title", checks)
        self.assertNotIn("badges.repo", checks)
        self.assertNotIn("readme.local-links", checks)
        self.assertNotIn("readme.placeholder", checks)
        self.assertNotIn("readme.example", checks)


    def test_homepage_query_credentials_and_loopback_alias(self):
        readme = "# T\n\ninstall licence\n" + "word " * 90
        for homepage in (
                "https://mysite.dev/?auth_token=zzz",
                "https://mysite.dev/?passwd=zzz",
                "https://mysite.dev/?session=zzz",
                "https://mysite.dev/?code=zzz",
                "https://mysite.dev/?x-amz-signature=zzz",
                "https://lvh.me/",
                "https://sub.lvh.me/"):
            report = self._lint(
                {"README.md": readme},
                {"description": "x" * 30,
                 "topics": ["a", "b", "c"],
                 "homepage": homepage})
            self.assertIn(
                "metadata.homepage",
                [f.check for f in report.findings], homepage)
        report = self._lint(
            {"README.md": readme},
            {"description": "x" * 30, "topics": ["a", "b", "c"],
             "homepage": "https://mysite.dev/?page=2"})
        self.assertNotIn(
            "metadata.homepage",
            [f.check for f in report.findings])

    def test_reference_badge_and_heading_slugs(self):
        readme = (
            "# Foo\n\n# Foo\n\n# Foo-1\n\n"
            "## [Install](docs/guide.md)\n\n"
            "install licence [a](#foo-1-1) [b](#install)\n"
            + "word " * 90
            + "\n![CI][ci]\n\n[ci]: https://github.com/"
              "other/repo/actions/workflows/ci.yml/badge.svg\n")
        report = self._lint(
            {"README.md": readme, "docs/guide.md": "guide"},
            {"repo": "me/mine", "description": "x" * 30,
             "topics": ["a", "b", "c"],
             "homepage": "https://docs.python.org/x"})
        checks = [f.check for f in report.findings]
        self.assertIn("badges.repo", checks)
        self.assertNotIn("readme.local-links", checks)

    def test_wrong_repo_badges_in_other_shapes(self):
        for url in (
                "https://circleci.com/gh/other/repo.svg?style=svg",
                "https://app.travis-ci.com/other/repo.svg",
                "https://coveralls.io/repos/github/other/repo/badge.svg",
                "https://img.shields.io/github/stars/other/repo",
                "https://img.shields.io/github/v/release/other/repo"):
            report = self._lint(
                {"README.md": "# Tool\n\ninstall licence\n"
                 + "word " * 90 + f"\n![CI]({url})\n\n```\nx\n```\n"},
                {"repo": "me/mine", "description": "x" * 30,
                 "topics": ["a", "b", "c"],
                 "homepage": "https://docs.python.org/x"})
            self.assertIn(
                "badges.repo",
                [f.check for f in report.findings], url)

    def test_homepage_credential_spellings_and_local_hosts(self):
        for homepage in (
                "https://docs.python.org/x?secretKey=SECRET",
                "https://docs.python.org/x?X-Amz-Credential=AKIA",
                "https://docs.python.org/x?jwt=SECRET",
                "https://100.64.0.1",
                "https://localhost.localdomain",
                "https://foo.localdomain"):
            report = self._lint(
                {"README.md": "# Tool\n\ninstall licence\n"
                 + "word " * 90 + "\n```\nx\n```\n"},
                {"repo": "me/mine", "description": "x" * 30,
                 "topics": ["a", "b", "c"],
                 "homepage": homepage})
            self.assertIn(
                "metadata.homepage",
                [f.check for f in report.findings], homepage)

    def test_invisible_title_example_and_description(self):
        report = self._lint(
            {"README.md": "# ![](x.png)\n\ninstall licence\n"
             + "word " * 90 + "\n```\n# only a comment\n```\n"
             + "[Guide](docs/guide.md#no-such-heading)\n",
             "x.png": "x", "docs/guide.md": "# Guide\n\n## Install\n"},
            {"repo": "me/mine", "description": "\u200b" * 30,
             "topics": ["a", "b", "c"],
             "homepage": "https://docs.python.org/x"})
        checks = [f.check for f in report.findings]
        for check in ("readme.title", "readme.example",
                      "readme.local-links", "metadata.description"):
            self.assertIn(check, checks)


class TestLintInputsRound33(unittest.TestCase):
    def test_corrupt_inputs_are_value_errors(self):
        from shopfront_linter.core import lint
        with tempfile.TemporaryDirectory() as tmp:
            for kwargs in ({"today": "2026"},
                           {"metadata": []},
                           {"metadata": "x"},
                           {"disabled": "readme.title"},
                           {"disabled": 123}):
                with self.assertRaises(ValueError, msg=str(kwargs)):
                    lint(Path(tmp), **kwargs)

    def test_inline_jobs_workflow_counts_as_ci(self):
        from shopfront_linter.core import lint
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            workflows = root / ".github" / "workflows"
            workflows.mkdir(parents=True)
            (workflows / "ci.yml").write_text(
                "on: [push]\n"
                "jobs: {build: {runs-on: ubuntu-latest, "
                "steps: [{run: 'pytest'}]}}\n")
            report = lint(root)
            self.assertNotIn(
                "community.ci",
                [f.check for f in report.findings])


class TestHomepageRound33(unittest.TestCase):
    def test_encoded_and_path_credentials_flag(self):
        from shopfront_linter.core import Report, check_metadata
        for homepage in (
                "https://mysite.dev/?%74oken=abc",
                "https://mysite.dev/path;token=abc",
                "https://mysite.dev/?session_id=abc",
                "https://mysite.dev/?aws_secret_access_key=abc",
                "https://mysite.dev/?AccountKey=abc",
                "https://mysite.dev/?pin=1234",
                "https://mysite.dev/?cvv=123",
                "https://mysite.dev/?verification_code=123456",
                "https://mysite.dev/?auth_code=abc",
                "https://mysite.dev/?otp_code=123456",
                "https://mysite.dev/?pass=abc",
                "https://mysite.dev/?refresh=abc",
                "https://mysite.dev/?code_verifier=abc",
                "https://mysite.dev/?client_assertion=abc",
                "https://mysite.dev/#pin=1234",
                "https://mysite.dev/?x-api-key=abc"):
            report = Report("x")
            with tempfile.TemporaryDirectory() as tmp:
                check_metadata(
                    Path(tmp), report,
                    {"description": "x" * 30,
                     "topics": ["a", "b", "c"],
                     "homepage": homepage}, "")
            self.assertTrue(any(
                "credentials" in f.message
                for f in report.findings), homepage)

    def test_wildcard_dns_loopback_flagged(self):
        from shopfront_linter.core import Report, check_metadata
        for homepage in (
                "https://127-0-0-1.sslip.io",
                "https://192.168.1.1.nip.io",
                "https://foo.localtest.me"):
            report = Report("x")
            with tempfile.TemporaryDirectory() as tmp:
                check_metadata(
                    Path(tmp), report,
                    {"description": "x" * 30,
                     "topics": ["a", "b", "c"],
                     "homepage": homepage}, "")
            self.assertTrue(any(
                "cannot reach" in f.message
                for f in report.findings), homepage)


class TestBadgeHostsRound33(unittest.TestCase):
    def test_spoof_hosts_do_not_count_as_ci(self):
        from shopfront_linter.core import Report, check_badges
        for badge in (
                "![CI](https://github.com.evil.com/other/proj/"
                "actions/badge.svg)",
                "![CI](https://evilgithub.com/other/proj/"
                "actions/badge.svg)",
                "![CI](https://codecov.io.evil.com/gh/other/"
                "proj/badge.svg)"):
            report = Report("x")
            check_badges(badge, report, {"repo": "me/proj"})
            self.assertIn("badges.ci",
                          [f.check for f in report.findings], badge)

    def test_badge_spellings_and_shields_svg(self):
        from shopfront_linter.core import Report, check_badges
        for badge in (
                "![CI](HTTPS://GITHUB.COM/other/proj/actions/"
                "badge.svg)",
                "<img src=https://github.com/other/proj/"
                "actions/badge.svg>",
                "![CI](<https://github.com/other/proj/actions/"
                "workflows/ci.yml/badge.svg>)",
                '<img srcset="https://github.com/other/proj/'
                'actions/workflows/ci.yml/badge.svg 1x">',
                "![cov](https://codecov.io/gh/other/proj.svg)",
                "![CI](https://img.shields.io/github/stars/"
                "other/proj.svg)"):
            report = Report("x")
            check_badges(badge, report, {"repo": "me/proj"})
            self.assertIn("badges.repo",
                          [f.check for f in report.findings], badge)
        report = Report("x")
        check_badges(
            "![CI](https://img.shields.io/github/stars/"
            "me/proj.svg)", report, {"repo": "me/proj"})
        self.assertNotIn("badges.repo",
                         [f.check for f in report.findings])
        # An ssh remote spelling is this repository, not a
        # wrong-repository badge.
        report = Report("x")
        check_badges(
            "![CI](https://github.com/me/proj/actions/"
            "workflows/ci.yml/badge.svg)",
            report, {"repo": "ssh://git@github.com/me/proj.git"})
        self.assertNotIn("badges.repo",
                         [f.check for f in report.findings])

class TestHomepageCredentialsRound35(unittest.TestCase):
    def test_more_credential_names_and_reserved_hosts_flag(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_repo(tmp)
            for key in ("sessionkey", "masterkey", "totp",
                        "passphrase", "recovery_code",
                        "x_api_key", "passwd2", "token_value",
                        "sessionToken"):
                meta = dict(GOOD_META,
                            homepage=f"https://proj.dev/?{key}=x")
                report = lint(root, metadata=meta, today=TODAY)
                self.assertIn(
                    "metadata.homepage",
                    [f.check for f in report.findings], key)
            for host in ("foo.test", "foo.invalid",
                         "foo.example", "home.arpa"):
                meta = dict(GOOD_META,
                            homepage=f"https://{host}/x")
                report = lint(root, metadata=meta, today=TODAY)
                self.assertIn(
                    "metadata.homepage",
                    [f.check for f in report.findings], host)

class TestCamelCredentialNames(unittest.TestCase):
    def test_camel_and_header_credential_names_flag(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_repo(tmp)
            for key in ("privateToken", "apiSecret",
                        "dbPassword", "encryptionPassword",
                        "authorization", "cookie", "mfa",
                        "x-auth-token"):
                meta = dict(GOOD_META,
                            homepage=f"https://proj.dev/?{key}=x")
                report = lint(root, metadata=meta, today=TODAY)
                self.assertIn(
                    "metadata.homepage",
                    [f.check for f in report.findings], key)


class TestHomepageHostValidity(unittest.TestCase):
    def test_invalid_hosts_and_ports_flag(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_repo(tmp)
            for homepage in ("https://foo_bar.com/",
                             "https://example..com/",
                             "https://-bad-.com/",
                             "https://proj.dev:0/",
                             "https://proj.dev:99999/"):
                meta = dict(GOOD_META, homepage=homepage)
                report = lint(root, metadata=meta, today=TODAY)
                self.assertIn(
                    "metadata.homepage",
                    [f.check for f in report.findings], homepage)
            meta = dict(GOOD_META,
                        homepage="https://proj.dev:8443/x")
            report = lint(root, metadata=meta, today=TODAY)
            self.assertNotIn(
                "metadata.homepage",
                [f.check for f in report.findings])


class TestLocalLinkFormsRound35(unittest.TestCase):
    def test_unquoted_srcset_poster_and_nested_links_checked(self):
        for link in ("<a href=docs/missing.md>x</a>",
                     '<img srcset="docs/missing.png 1x">',
                     '<picture><source srcset="docs/missing.png">'
                     "</picture>",
                     '<video poster="docs/missing.png"></video>',
                     "[a [b]](docs/missing.md)",
                     "[x](docs/missing.md (title))"):
            with tempfile.TemporaryDirectory() as tmp:
                root = make_repo(
                    tmp, readme=GOOD_README + "\n" + link + "\n")
                report = lint(root, metadata=GOOD_META,
                              today=TODAY)
                self.assertIn(
                    "readme.local-links",
                    [f.check for f in report.findings], link)

class TestEmbeddedLinksAndAlt(unittest.TestCase):
    def test_embedded_targets_and_unquoted_alt(self):
        for link in ('<iframe src="docs/missing.html"></iframe>',
                     '<audio src="docs/missing.mp3"></audio>',
                     '<form action="docs/missing.html"></form>',
                     '<embed src=docs/missing.html>'):
            with tempfile.TemporaryDirectory() as tmp:
                root = make_repo(
                    tmp, readme=GOOD_README + "\n" + link + "\n")
                report = lint(root, metadata=GOOD_META,
                              today=TODAY)
                self.assertIn(
                    "readme.local-links",
                    [f.check for f in report.findings], link)
        with tempfile.TemporaryDirectory() as tmp:
            root = make_repo(
                tmp, readme=GOOD_README
                + "\n<img alt=logo src=docs/guide.md>\nFIXME later\n")
            report = lint(root, metadata=GOOD_META, today=TODAY)
            checks = [f.check for f in report.findings]
            self.assertNotIn("readme.image-alt", checks)
            self.assertIn("readme.placeholder", checks)


class TestLicenceYearFormsRound35(unittest.TestCase):
    def test_symbol_copyright_years_count(self):
        for licence in ("MIT License\n\n© 2019 Acme\n",
                        "MIT License\n\n(c) 2019 Acme\n"):
            with tempfile.TemporaryDirectory() as tmp:
                root = make_repo(tmp, licence=licence)
                report = lint(root, metadata=GOOD_META,
                              today=TODAY)
                self.assertIn(
                    "licence.year",
                    [f.check for f in report.findings], licence)

class TestMoreHomepageCredentialNames(unittest.TestCase):
    def test_csrf_cookie_and_saml_names_flag(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_repo(tmp)
            for key in ("csrf", "xsrf", "session_cookie",
                        "auth_cookie", "sessionCookie",
                        "ticket", "samlResponse",
                        "oauth_verifier", "hmac", "salt",
                        "appKey", "consumerKey", "dbPass",
                        "sharedAccessSignature"):
                meta = dict(GOOD_META,
                            homepage=f"https://proj.dev/?{key}=x")
                report = lint(root, metadata=meta, today=TODAY)
                self.assertIn(
                    "metadata.homepage",
                    [f.check for f in report.findings], key)

class TestMoreEmbeddedLinksAndAlt(unittest.TestCase):
    def test_object_area_cite_and_formaction_checked(self):
        for link in ('<object data="docs/missing.html"></object>',
                     '<area href="docs/missing.html">',
                     '<blockquote cite="docs/missing.html">x'
                     '</blockquote>',
                     '<q cite="docs/missing.html">x</q>',
                     '<button formaction="docs/missing.html">x'
                     '</button>',
                     '<input formaction="docs/missing.html">'):
            with tempfile.TemporaryDirectory() as tmp:
                root = make_repo(
                    tmp, readme=GOOD_README + "\n" + link + "\n")
                report = lint(root, metadata=GOOD_META,
                              today=TODAY)
                self.assertIn(
                    "readme.local-links",
                    [f.check for f in report.findings], link)

    def test_entity_only_alt_is_empty(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_repo(
                tmp, readme=GOOD_README
                + '\n<img alt="&nbsp;" src="docs/guide.md">\n')
            report = lint(root, metadata=GOOD_META, today=TODAY)
            self.assertIn(
                "readme.image-alt",
                [f.check for f in report.findings])

class TestIdnAndIpv6Homepages(unittest.TestCase):
    def test_idn_and_public_ipv6_homepages_pass(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_repo(tmp)
            for homepage in (
                    "https://m\u00fcnchen.de/",
                    "https://[2001:4860:4860::8888]/"):
                meta = dict(GOOD_META, homepage=homepage)
                report = lint(root, metadata=meta, today=TODAY)
                self.assertNotIn(
                    "metadata.homepage",
                    [f.check for f in report.findings], homepage)
            meta = dict(GOOD_META,
                        homepage="https://[::1]/")
            report = lint(root, metadata=meta, today=TODAY)
            self.assertIn(
                "metadata.homepage",
                [f.check for f in report.findings])

class TestOldLicenceAndPlaceholders(unittest.TestCase):
    def test_pre_2000_copyright_is_stale(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_repo(
                tmp, licence="MIT License\n\n© 1999 Acme\n")
            report = lint(root, metadata=GOOD_META, today=TODAY)
            self.assertIn(
                "licence.year",
                [f.check for f in report.findings])

    def test_tbc_and_insert_placeholders_flag(self):
        for text in ("TBC", "Under construction",
                     "[insert screenshot]"):
            with tempfile.TemporaryDirectory() as tmp:
                root = make_repo(
                    tmp, readme=GOOD_README + "\n" + text + "\n")
                report = lint(root, metadata=GOOD_META,
                              today=TODAY)
                self.assertIn(
                    "readme.placeholder",
                    [f.check for f in report.findings], text)

class TestHomepageKeyNamesAndPaths(unittest.TestCase):
    def test_key_names_and_credential_paths_flag(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_repo(tmp)
            for homepage in (
                    "https://widget.acme.dev/?psk=abc123secret",
                    "https://widget.acme.dev/?client_key=abc123",
                    "https://widget.acme.dev/?app_key=abc123",
                    "https://widget.acme.dev/?license_key=abc123",
                    "https://widget.acme.dev/?ssh_key=abc123",
                    "https://widget.acme.dev/?deploy_key=abc123",
                    "https://widget.acme.dev/?preshared_key=abc123",
                    "https://widget.acme.dev/?webhook=abc123secret",
                    "https://widget.acme.dev/webhook/abcDEF1234567890",
                    "https://widget.acme.dev/reset-password/abcDEF123456",
                    "https://widget.acme.dev/magic/abcDEF1234567890"):
                meta = dict(GOOD_META, homepage=homepage)
                report = lint(root, metadata=meta, today=TODAY)
                self.assertIn(
                    "metadata.homepage",
                    [f.check for f in report.findings], homepage)

class TestReadmeFormats(unittest.TestCase):
    def test_github_readme_and_contributing_formats_count(self):
        for name in ("README.adoc", "README.org",
                     "README.asciidoc", "README.textile"):
            with tempfile.TemporaryDirectory() as tmp:
                root = make_repo(tmp, readme=None)
                (root / name).write_text(GOOD_README)
                (root / "CONTRIBUTING.md").unlink()
                (root / "CONTRIBUTING.rst").write_text("Tests\n")
                report = lint(root, metadata=GOOD_META,
                              today=TODAY)
                checks = [f.check for f in report.findings]
                self.assertNotIn("readme.exists", checks, name)
                self.assertNotIn(
                    "community.contributing", checks, name)

    def test_quickstart_and_setup_headings_count(self):
        for heading in ("## Quickstart", "## Setup"):
            with tempfile.TemporaryDirectory() as tmp:
                root = make_repo(
                    tmp, readme=GOOD_README.replace(
                        "## Install", heading).replace(
                        "single install command",
                        "single command"))
                report = lint(root, metadata=GOOD_META,
                              today=TODAY)
                self.assertNotIn(
                    "readme.install",
                    [f.check for f in report.findings], heading)

class TestTemplatePlaceholdersAndLicences(unittest.TestCase):
    def test_template_placeholders_flag(self):
        for text in ("{{ project_name }}", "YOUR_NAME_HERE",
                     "your-api-key-here", "changeme",
                     "replace-me", "[Your Name]",
                     "Insert screenshot here"):
            with tempfile.TemporaryDirectory() as tmp:
                root = make_repo(
                    tmp, readme=GOOD_README + "\n" + text + "\n")
                report = lint(root, metadata=GOOD_META,
                              today=TODAY)
                self.assertIn(
                    "readme.placeholder",
                    [f.check for f in report.findings], text)

    def test_more_licence_texts_recognised(self):
        for licence in (
                "GNU AFFERO GENERAL PUBLIC LICENSE\n"
                "Copyright (c) 2026 Acme\n",
                "Eclipse Public License - v 2.0\n"
                "Copyright (c) 2026 Acme\n",
                "CC0 1.0 Universal\n"
                "Copyright (c) 2026 Acme\n",
                "Boost Software License - Version 1.0\n"
                "Copyright (c) 2026 Acme\n"):
            with tempfile.TemporaryDirectory() as tmp:
                root = make_repo(tmp, licence=licence)
                report = lint(root, metadata=GOOD_META,
                              today=TODAY)
                self.assertNotIn(
                    "licence.recognised",
                    [f.check for f in report.findings], licence)

class TestSvgLinksAndReadableDescription(unittest.TestCase):
    def test_svg_use_and_image_links_checked(self):
        for link in ('<svg><use href="missing.svg#icon"/></svg>',
                     '<svg><image href="missing.png"/></svg>',
                     '<svg><use xlink:href="missing.svg"/></svg>'):
            with tempfile.TemporaryDirectory() as tmp:
                root = make_repo(
                    tmp, readme=GOOD_README + "\n" + link + "\n")
                report = lint(root, metadata=GOOD_META,
                              today=TODAY)
                self.assertIn(
                    "readme.local-links",
                    [f.check for f in report.findings], link)

    def test_image_input_and_area_need_alt(self):
        for link in ('<input type="image" src="docs/guide.md">',
                     '<area href="docs/guide.md">'):
            with tempfile.TemporaryDirectory() as tmp:
                root = make_repo(
                    tmp, readme=GOOD_README + "\n" + link + "\n")
                report = lint(root, metadata=GOOD_META,
                              today=TODAY)
                self.assertIn(
                    "readme.image-alt",
                    [f.check for f in report.findings], link)

    def test_emoji_only_description_is_no_description(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_repo(tmp)
            meta = dict(GOOD_META, description="!" * 25)
            report = lint(root, metadata=meta, today=TODAY)
            self.assertIn(
                "metadata.description",
                [f.check for f in report.findings])


class TestHomepageCredentialNamesAndPaths(unittest.TestCase):
    def test_more_credential_names_and_paths_flagged(self):
        for homepage in (
                "https://widget.acme.dev/?product_key=abc123",
                "https://widget.acme.dev/?access_code=482913",
                "https://widget.acme.dev/?seed_phrase=legal+winner",
                "https://widget.acme.dev/?invite_code=abc123",
                "https://widget.acme.dev/?subscription_key=abc",
                "https://widget.acme.dev/?client-key-data=abc",
                "https://widget.acme.dev/reset/abcDEF1234567890",
                "https://widget.acme.dev/invite/abcDEF1234567890",
                "https://widget.acme.dev/share/abcDEF1234567890"):
            with tempfile.TemporaryDirectory() as tmp:
                root = make_repo(tmp)
                report = lint(
                    root, metadata=dict(GOOD_META,
                                        homepage=homepage),
                    today=TODAY)
                messages = [f.message for f in report.findings
                            if f.check == "metadata.homepage"]
                self.assertTrue(
                    any("credentials" in m for m in messages),
                    homepage)

    def test_http_homepage_warning_does_not_quote_token(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_repo(tmp)
            report = lint(
                root, metadata=dict(
                    GOOD_META,
                    homepage="http://widget.acme.dev/"
                             "?token=SUPERSECRET123"),
                today=TODAY)
            text = " ".join(f.message for f in report.findings)
            self.assertNotIn("SUPERSECRET123", text)
            self.assertIn("metadata.homepage",
                          [f.check for f in report.findings])


class TestMorePlaceholders(unittest.TestCase):
    def test_template_spellings_flagged(self):
        for text in ("${PROJECT_NAME}", "%PROJECT_NAME%",
                     "__PROJECT_NAME__", "your_name",
                     "your name here", "Fill in the blanks",
                     "Replace this text",
                     "Add your description here",
                     "Placeholder text", "Sample text goes here",
                     "jane@example.org",
                     "github.com/your-username/your-repo",
                     "OWNER/REPO", "<insert name>",
                     "Work in progress"):
            with tempfile.TemporaryDirectory() as tmp:
                root = make_repo(
                    tmp, readme=GOOD_README + "\n" + text + "\n")
                report = lint(root, metadata=GOOD_META,
                              today=TODAY)
                self.assertIn(
                    "readme.placeholder",
                    [f.check for f in report.findings], text)


class TestMoreLicences(unittest.TestCase):
    def test_more_licence_texts_and_spdx_recognised(self):
        for licence in (
                "SPDX-License-Identifier: MIT\n",
                "SPDX-License-Identifier: Apache-2.0\n",
                "Zlib License\n\nThis software is provided "
                "'as-is'.\n",
                "DO WHAT THE FUCK YOU WANT TO PUBLIC LICENSE\n",
                "Creative Commons Attribution 4.0 "
                "International\n",
                "GNU Free Documentation License\n",
                "Microsoft Public License (Ms-PL)\n",
                "SIL OPEN FONT LICENSE Version 1.1\n",
                "Universal Permissive License (UPL), "
                "Version 1.0\n",
                "Server Side Public License\n",
                "Elastic License 2.0\n",
                "Business Source License 1.1\n",
                "MIT No Attribution\n",
                "Blue Oak Model License 1.0.0\n",
                "PostgreSQL License\n",
                "Python Software Foundation License "
                "Version 2\n"):
            with tempfile.TemporaryDirectory() as tmp:
                root = make_repo(tmp, licence=licence)
                report = lint(root, metadata=GOOD_META,
                              today=TODAY)
                self.assertNotIn(
                    "licence.recognised",
                    [f.check for f in report.findings], licence)


class TestUnsafeReadmeLinks(unittest.TestCase):
    def test_credential_localhost_and_script_links_flagged(self):
        # The homepage checks refused these in the sidebar;
        # pasted into the README they published in silence.
        for link in (
                "https://user:hunter2secret@example.org/x",
                "https://example.org/x?token=abc123secret",
                "https://example.org/reset/abc123secretvalue",
                "http://localhost:8000/admin",
                "http://192.168.1.1/admin",
                "http://2130706433/admin",
                "[click](javascript:alert(1))",
                "[file](file:///etc/passwd)"):
            with tempfile.TemporaryDirectory() as tmp:
                root = make_repo(
                    tmp, readme=GOOD_README + "\n" + link + "\n")
                report = lint(root, metadata=GOOD_META,
                              today=TODAY)
                self.assertIn(
                    "readme.unsafe-links",
                    [f.check for f in report.findings], link)
                # The credential is never quoted back.
                self.assertNotIn(
                    "hunter2secret",
                    " ".join(f.message for f in report.findings))
                self.assertNotIn(
                    "abc123secret",
                    " ".join(f.message for f in report.findings))


class TestUndefinedReferenceLinks(unittest.TestCase):
    def test_reference_without_definition_flagged(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_repo(
                tmp,
                readme=GOOD_README
                + "\nSee [the guide][missing] and ![img][gone].\n")
            report = lint(root, metadata=GOOD_META, today=TODAY)
            messages = [f.message for f in report.findings
                        if f.check == "readme.local-links"]
            self.assertTrue(
                any("missing" in m for m in messages), messages)
            self.assertTrue(
                any("gone" in m for m in messages), messages)
        with tempfile.TemporaryDirectory() as tmp:
            root = make_repo(
                tmp,
                readme=GOOD_README
                + "\nSee [the guide][guide].\n\n"
                "[guide]: docs/guide.md\n")
            report = lint(root, metadata=GOOD_META, today=TODAY)
            self.assertNotIn(
                "readme.local-links",
                [f.check for f in report.findings])


class TestLicenceHolderAndFutureYear(unittest.TestCase):
    def test_future_year_and_placeholder_holder_flagged(self):
        for licence, check in (
                (MIT.replace("2026", "2099"), "licence.year"),
                (MIT.replace("Acme", "Your Name"),
                 "licence.holder"),
                (MIT.replace("Acme", "<name>"), "licence.holder")):
            with tempfile.TemporaryDirectory() as tmp:
                root = make_repo(tmp, licence=licence)
                report = lint(root, metadata=GOOD_META,
                              today=TODAY)
                self.assertIn(
                    check, [f.check for f in report.findings],
                    licence)


class TestLicenceMismatch(unittest.TestCase):
    def test_declared_licence_disagreeing_with_file_flagged(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_repo(tmp)
            (root / "pyproject.toml").write_text(
                '[project]\nversion = "1.2.3"\n'
                'description = "Tidy tables from plain lists"\n'
                'license = {text = "Apache-2.0"}\n')
            report = lint(root, metadata=GOOD_META, today=TODAY)
            self.assertIn(
                "licence.mismatch",
                [f.check for f in report.findings])
        with tempfile.TemporaryDirectory() as tmp:
            root = make_repo(tmp)
            (root / "pyproject.toml").write_text(
                '[project]\nversion = "1.2.3"\n'
                'description = "Tidy tables from plain lists"\n'
                'license = {text = "MIT"}\n')
            report = lint(root, metadata=GOOD_META, today=TODAY)
            self.assertNotIn(
                "licence.mismatch",
                [f.check for f in report.findings])


class TestMoreUnsafeReadmeLinks(unittest.TestCase):
    def test_login_webhook_signed_and_local_links_flagged(self):
        links = "\n".join(
            f"[x{i}]({url})" for i, url in enumerate((
                "https://example.org/login/abc123secretvalue",
                "https://example.org/auth/abc123secretvalue",
                "https://example.org/unsubscribe/abc123secretvalue",
                "https://example.org/confirm/abc123secretvalue",
                "https://hooks.slack.com/services/T/B/abc123secret",
                "https://discord.com/api/webhooks/123/abc123secret",
                "https://example.org/f?X-Amz-Signature=abc123secret",
                "blob:https://example.org/1234",
                "view-source:https://example.org",
                "https://example.lan/admin",
                "https://example.org:99999/",
                "https://example.org/?csrf=abc123secret",
                "https://example.org/?jwt=abc123secret",
                "https://example.org/magic-link/abc123secretvalue",
                "https://outlook.office.com/webhook/abc123secret",
                "https://api.telegram.org/bot123456:ABCsecretvalue/x",
                "ws://localhost:8080/socket",
                "ftp://user:abc123secret@example.org/",
                "https://example.org/?sid=abc123secret",
                "https://example.org/?session_id=abc123secret",
                "https://webhook.site/abc123secret",
                "https://abc123.ngrok-free.app/hook",
                "https://example.org/.env",
                "https://example.org/.git/config",
                "https://example.org/credentials.json",
                "https://example.org/?private_token=abc123secret",
                "https://example.org/?secret_key=abc123secret",
                "https://example.org/?session_token=abc123secret",
                "https://example.org/?reset_token=abc123secret",
                "https://example.org/?x-api-key=abc123secret",
                "https://abc123.serveo.net/hook",
                "https://abc123.loca.lt/hook",
                "https://abc123.localtunnel.me/hook",
                "https://example.org/.env.bak",
                "https://example.org/.env.backup",
                "https://example.org/%2eenv",
                "https://example.org/.aws/credentials",
                "https://example.org/.netrc",
                "https://example.org/wp-config.php",
                "https://example.org/?consumer_secret=abc123secret",
                "https://example.org/?webhook_secret=abc123secret",
                "https://example.org/?shared_secret=abc123secret",
                "https://example.org/?apiToken=abc123secret",
                "https://example.org/?_token=abc123secret",
                "https://example.org/?hmac=abc123secret",
                "https://example.org/?ssh_key=abc123secret",
                "https://example.org/?PHPSESSID=abc123secret")))
        with tempfile.TemporaryDirectory() as tmp:
            root = make_repo(tmp, readme=GOOD_README + "\n" + links)
            report = lint(root, metadata=GOOD_META, today=TODAY)
            messages = [f.message for f in report.findings
                        if f.check == "readme.unsafe-links"]
            self.assertTrue(messages)
            self.assertNotIn("abc123secret", " ".join(messages))
        from shopfront_linter.core import _unsafe_link_reason
        for url in ("https://example.org/?consumer_secret=x",
                    "https://example.org/?apiToken=x",
                    "https://example.org/?_token=x",
                    "https://example.org/?hmac=x",
                    "https://example.org/?ssh_key=x",
                    "https://example.org/?PHPSESSID=x",
                    "https://abc123.devtunnels.ms/hook",
                    "https://abc123.zrok.io/hook",
                    "https://abc123.pinggy.link/hook",
                    "https://abc123.bore.pub/hook",
                    "https://abc123.expose.sh/hook",
                    "https://abc123.free.beeceptor.com/hook",
                    "https://example.org/.npmrc",
                    "https://example.org/.pypirc",
                    "https://example.org/auth.json",
                    "https://example.org/.htpasswd",
                    "https://example.org/.envrc",
                    "https://example.org/kubeconfig",
                    "https://example.org/.docker/config.json",
                    "https://example.org/wp-config.php.bak",
                    "https://example.org/backup.sql",
                    "https://example.org/db.sqlite3"):
            self.assertIsNotNone(_unsafe_link_reason(url), url)
        for url in ("https://example.org/?key_id=1",
                    "https://example.org/?tokenizer=x",
                    "https://example.org/login",
                    "https://example.org/schema.sql",
                    "https://example.org/id_rsa.pub"):
            self.assertIsNone(_unsafe_link_reason(url), url)
        with tempfile.TemporaryDirectory() as tmp:
            root = make_repo(
                tmp, readme=GOOD_README
                + "\n[login](https://example.org/login)\n"
                + "[env](https://example.org/.env.example)\n")
            report = lint(root, metadata=GOOD_META, today=TODAY)
            self.assertNotIn(
                "readme.unsafe-links",
                [f.check for f in report.findings])


class TestSpdxSuffixLicences(unittest.TestCase):
    def test_only_and_or_later_and_short_titles_recognised(self):
        for licence in (
                "SPDX-License-Identifier: GPL-3.0-only\n",
                "SPDX-License-Identifier: LGPL-3.0-or-later\n",
                "SPDX-License-Identifier: AGPL-3.0-only\n",
                "BSD 3-Clause License\n",
                "The Unlicense\n",
                "WTFPL\n",
                "SPDX-License-Identifier: BlueOak-1.0.0\n",
                "SPDX-License-Identifier: GFDL-1.3-only\n",
                "SPDX-License-Identifier: CC-BY-NC-4.0\n",
                "SPDX-License-Identifier: (MIT OR Apache-2.0)\n",
                "MIT\n",
                "License: Apache-2.0\n",
                "MIT OR Apache-2.0\n",
                "License: MIT OR Apache-2.0\n",
                "(MIT OR Apache-2.0)\n",
                "GPL-3.0-only\n"):
            with tempfile.TemporaryDirectory() as tmp:
                root = make_repo(tmp, licence=licence)
                report = lint(root, metadata=GOOD_META,
                              today=TODAY)
                self.assertNotIn(
                    "licence.recognised",
                    [f.check for f in report.findings], licence)


class TestPathologicalReadme(unittest.TestCase):
    def test_unclosed_brackets_and_tags_do_not_hang_the_lint(self):
        # A 120KB README of unclosed link brackets took ~28s:
        # every "[" rescanned to end of file looking for its
        # "]", and unclosed HTML tags/comments did the same.
        # In CI that is a timeout on a file a visitor would
        # call broken, not a finding.
        import time

        readme = ("# Widget\n\n" + "[a](b " * 20000 + "\n"
                  + "![" * 20000 + "\n" + "<img " * 5000
                  + "<!-- " * 5000)
        with tempfile.TemporaryDirectory() as tmp:
            root = make_repo(tmp, readme=readme)
            started = time.monotonic()
            report = lint(root, metadata=GOOD_META, today=TODAY)
            elapsed = time.monotonic() - started
        self.assertLess(elapsed, 5.0)
        self.assertIsNotNone(report)


class TestReadmeWildcardLoopback(unittest.TestCase):
    def test_loopback_aliases_flagged_in_readme_too(self):
        # The homepage check refused wildcard-DNS loopback,
        # but the same URL in the README published silently.
        from shopfront_linter.core import _unsafe_link_reason
        for url in ("https://lvh.me/", "https://sub.lvh.me/",
                    "https://localtest.me/", "https://vcap.me/",
                    "https://127-0-0-1.sslip.io/",
                    "https://192.168.1.1.nip.io/",
                    "https://10-0-0-1.traefik.me/"):
            self.assertIsNotNone(_unsafe_link_reason(url), url)
        for url in ("https://example.org/demo",
                    "https://8-8-8-8.sslip.io/"):
            self.assertIsNone(_unsafe_link_reason(url), url)


class TestReadmeConnectionStrings(unittest.TestCase):
    def test_password_bearing_schemes_flagged(self):
        # A database/queue connection string in the README
        # publishes its password; only http/ws/ftp links
        # were checked, so postgres://user:pass@host and a
        # bare redis://:pass@host passed in silence.
        from shopfront_linter.core import _unsafe_link_reason
        for url in (
                "postgres://user:abc123secret@db.example.org/app",
                "redis://:abc123secret@127.0.0.1:6379/0",
                "mongodb+srv://admin:abc123secret@cluster.example.org/db",
                "amqp://guest:abc123secret@rabbit.example.org:5672"):
            self.assertIsNotNone(_unsafe_link_reason(url), url)
        for url in ("ssh://git@github.com/a/b.git",
                    "postgres://postgres@localhost:5432/app",
                    "redis://localhost:6379/0"):
            self.assertIsNone(_unsafe_link_reason(url), url)
        with tempfile.TemporaryDirectory() as tmp:
            root = make_repo(
                tmp, readme=GOOD_README
                + "\nSet DATABASE_URL=postgres://user:abc123secret"
                  "@db.example.org/app to run it.\n")
            report = lint(root, metadata=GOOD_META, today=TODAY)
            messages = [f.message for f in report.findings
                        if f.check == "readme.unsafe-links"]
            self.assertTrue(messages)
            self.assertNotIn("abc123secret", " ".join(messages))

    def test_connection_string_query_and_discord_variants_flagged(self):
        # The password in a connection string's query and
        # Discord's canary/versioned webhook paths published
        # beside the userinfo and /api/webhooks/ forms.
        from shopfront_linter.core import _unsafe_link_reason
        for url in (
                "postgres://db.example.org/app?password=abc123secret",
                "redis://cache.example.org:6379?auth=abc123secret",
                "mongodb+srv://cluster.example.org/db"
                "?authSource=admin&password=abc123secret",
                "amqp://rabbit.example.org/vhost?password=abc123secret",
                "https://canary.discord.com/api/webhooks/123/abcdef",
                "https://ptb.discord.com/api/webhooks/123/abcdef",
                "https://discord.com/api/v10/webhooks/123/abcdef",
                "https://discordapp.com/api/v9/webhooks/123/abcdef"):
            self.assertIsNotNone(_unsafe_link_reason(url), url)
        for url in (
                "mongodb+srv://cluster.example.org/db?authSource=admin",
                "postgres://db.example.org/app?sslmode=require",
                "https://discord.com/channels/123/456",
                "https://discord.com/api/v10/channels/123"):
            self.assertIsNone(_unsafe_link_reason(url), url)

    def test_office365_and_slack_gov_webhooks_flagged(self):
        # The office365/slack-gov hosts and an uppercase
        # webhook path published in the README beside
        # their plain spellings, and a Discord/IFTTT/Make/
        # Telegram webhook passed as a homepage. A valid
        # uppercase HTTPS homepage was flagged as not
        # https.
        from shopfront_linter.core import _unsafe_link_reason
        for url in (
                "https://outlook.office365.com/webhook/abc/"
                "IncomingWebhook/def/ghi",
                "https://tenant.webhook.office365.com/"
                "webhookb2/abc/def",
                "https://hooks.slack-gov.com/services/T/B/x",
                "HTTPS://DISCORD.COM/API/WEBHOOKS/123/abc"):
            self.assertIsNotNone(_unsafe_link_reason(url), url)
        self.assertIsNone(_unsafe_link_reason(
            "https://discord.com/channels/123/456"))
        from shopfront_linter.core import Report, check_metadata
        for homepage in (
                "https://outlook.office365.com/webhook/abc/def",
                "https://hooks.slack-gov.com/services/T/B/x",
                "https://discord.com/api/webhooks/123/abc",
                "https://maker.ifttt.com/trigger/x/with/key/abc",
                "https://hook.eu1.make.com/abc123",
                "https://api.telegram.org/bot123456:"
                "ABCsecretvalue/sendMessage"):
            with tempfile.TemporaryDirectory() as root:
                report = Report(root)
                check_metadata(Path(root), report, dict(
                    GOOD_META, homepage=homepage), "")
                self.assertIn(
                    "metadata.homepage",
                    [f.check for f in report.findings], homepage)
        with tempfile.TemporaryDirectory() as root:
            report = Report(root)
            check_metadata(Path(root), report, dict(
                GOOD_META, homepage="HTTPS://widget.acme.dev"), "")
            self.assertNotIn(
                "metadata.homepage",
                [f.check for f in report.findings])

    def test_security_key_and_named_credential_files_flagged(self):
        # id_ed25519_sk, credentials.ini,
        # tokens.json, the gem/cargo/glab/rclone stores, a
        # Terraform plan, a secret ring, an age key, a
        # passwords.txt, an extensionless deploy key and
        # an .env~ backup published beside credentials.json.
        from shopfront_linter.core import _unsafe_link_reason
        for name in (
                "id_ed25519_sk", ".ssh/id_ecdsa_sk",
                ".config/docker/config.json",
                "credentials.ini", "credentials.txt",
                "auth.yaml", "tokens.json", "api-keys.json",
                ".gem/credentials", ".cargo/credentials",
                ".glab-cli/config.yml", "rclone.conf",
                ".mylogin.cnf", "plan.tfplan", "secring.gpg",
                ".age/key.txt", "passwords.txt",
                "secrets.txt", "deploy_key", "private_key",
                "insecure_private_key", "api-key.txt",
                ".env~", "_netrc"):
            self.assertIsNotNone(_unsafe_link_reason(
                "https://example.org/" + name), name)
        for name in (".env.example", ".env.dist",
                     "id_ed25519_sk.pub", "id_rsa.pub",
                     "tls.crt", "settings.py",
                     "secrets.yml.example"):
            self.assertIsNone(_unsafe_link_reason(
                "https://example.org/" + name), name)

    def test_more_tunnels_and_credential_files_flagged(self):
        # ngrok's other domains, Cloudflare/localhost.run
        # and friends are the same borrowed hostname, and a
        # linked tfstate/.terraformrc/.gnupg/secrets file
        # publishes credentials like a linked .env did.
        from shopfront_linter.core import _unsafe_link_reason
        for url in (
                "https://abc.ngrok.app/", "https://abc.ngrok.dev/",
                "https://abc.cfargotunnel.com/",
                "https://abc.localhost.run/", "https://abc.lhr.life/",
                "https://abc.localxpose.io/",
                "https://abc.tunnelmole.net/",
                "https://abc.telebit.io/", "https://abc.portmap.io/",
                "https://example.org/terraform.tfstate",
                "https://example.org/terraform.tfstate.backup",
                "https://example.org/.terraformrc",
                "https://example.org/.dockercfg",
                "https://example.org/.gnupg/private-keys-v1.d/key",
                "https://example.org/.azure/accessTokens.json",
                "https://example.org/.config/gcloud/credentials.db",
                "https://example.org/secrets.yml",
                "https://example.org/ansible-vault.yml"):
            self.assertIsNotNone(_unsafe_link_reason(url), url)
        for url in ("https://ngrok.com/",
                    "https://example.org/secrets.yml.example",
                    "https://example.org/id_ed25519.pub",
                    "https://example.org/.env.example"):
            self.assertIsNone(_unsafe_link_reason(url), url)

    def test_relative_credential_links_and_scheme_tricks(self):
        # A relative link to .env/id_rsa/tfstate published
        # in silence beside the https form, and a tab or
        # control character hid a javascript: scheme from
        # the plain-spelling check. An SVG data URI
        # carries script like data:text/html.
        from shopfront_linter.core import _unsafe_link_reason
        for url in (".env", "./.env", "config/.env", "/.env",
                    "docs/../.env", "id_rsa", ".aws/credentials",
                    "terraform.tfstate", "guide.md?token=abc123",
                    "java\tscript:alert(1)",
                    "java\nscript:alert(1)",
                    "\x01javascript:alert(1)",
                    "data:image/svg+xml;base64,PHN2Zz48c2NyaXB0Pg==",
                    "data:application/xhtml+xml,<html/>"):
            self.assertIsNotNone(_unsafe_link_reason(url), url)
        for url in (".env.example", "docs/guide.md",
                    "docs/my file.md", "#install", "id_rsa.pub",
                    "mailto:hello@example.org",
                    "data:image/png;base64,iVBORw0KGgo="):
            self.assertIsNone(_unsafe_link_reason(url), url)

    def test_more_credential_files_tunnels_and_camel_keys(self):
        # .pgpass, the gh hosts file, a Vault token, a
        # PuTTY/KeePass/Apple key, a wallet and a keychain
        # published like a linked .env; cpolar/natapp
        # tunnels and localhost.direct/backloop loopback
        # beside ngrok/lvh.me; ?signingKey= and
        # ?hashedPassword= beside ?private_key=.
        from shopfront_linter.core import _unsafe_link_reason
        for url in (
                "https://example.org/.pgpass",
                "https://example.org/.my.cnf",
                "https://example.org/.config/gh/hosts.yml",
                "https://example.org/.vault-token",
                "https://example.org/key.ppk",
                "https://example.org/vault.kdbx",
                "https://example.org/AuthKey_ABC123.p8",
                "https://example.org/wallet.dat",
                "https://example.org/keystore.json",
                "https://example.org/application_default_"
                "credentials.json",
                "https://example.org/.terraform.d/"
                "credentials.tfrc.json",
                "https://example.org/.oci/config",
                "https://example.org/login.keychain-db",
                "https://example.org/.password-store/email.gpg",
                "https://example.org/backup.bak",
                "https://abc.cpolar.io/",
                "https://abc.natapp.cc/",
                "https://abc.instatunnel.my/",
                "https://app.localhost.direct/",
                "https://app.backloop.dev/",
                "https://127.0.0.1.xip.io/",
                "https://app.localcan.dev/",
                "https://example.org/?signingKey=abc123",
                "https://example.org/?masterKey=abc123",
                "https://example.org/?licenseKey=abc123",
                "https://example.org/?hashedPassword=abc123",
                "https://example.org/?passwordHash=abc123"):
            self.assertIsNotNone(_unsafe_link_reason(url), url)
        for url in ("https://example.org/?publicKey=abc123",
                    "https://example.org/?sortKey=name",
                    "https://example.org/schema.sql",
                    "https://example.org/.aws/config"):
            self.assertIsNone(_unsafe_link_reason(url), url)

    def test_entity_backslash_and_encoded_host_links_flagged(self):
        # An HTML entity, a backslash or a percent-encoded
        # host hid a script scheme or loopback from the
        # plain-spelling check; the browser decodes all
        # three before following the link.
        from shopfront_linter.core import _unsafe_link_reason
        for url in ("&#106;avascript:alert(1)",
                    "&#x6a;avascript:alert(1)",
                    "javascript&colon;alert(1)",
                    "https&colon;//localhost/admin",
                    "https://example.com&#47;.env",
                    r"https:\\localhost:8080/admin",
                    r"\\localhost:8080/admin",
                    r"https:/\localhost/admin",
                    "https:///localhost/admin",
                    "///127.0.0.1/admin",
                    "https://local%68ost/admin",
                    "https://%6cocalhost/admin",
                    "https://127%2e0%2e0%2e1/admin"):
            self.assertIsNotNone(_unsafe_link_reason(url), url)
        for url in ("https://example.org/docs?a=1&amp;b=2",
                    "docs/guide.md", "https://example.org/"):
            self.assertIsNone(_unsafe_link_reason(url), url)

    def test_credential_suffix_tricks_and_dev_previews_flagged(self):
        # A trailing slash, matrix parameter or NUL hid a
        # credential file from the end-anchored check, and
        # Serveo/Tailscale/Codespaces/Gitpod/Replit dev
        # addresses published beside ngrok.
        from shopfront_linter.core import _unsafe_link_reason
        for url in ("https://example.org/.env/",
                    "https://example.org/.env//",
                    "https://example.org/.env/.",
                    "https://example.org/.env;.png",
                    "https://example.org/.env%00.png",
                    "https://example.org/id_rsa/",
                    "https://example.org/credentials.json/",
                    ".env/", "./.env;.png",
                    "https://example.org/secrets.toml",
                    "https://example.org/.streamlit/secrets.toml",
                    "https://example.org/credentials.yml",
                    "https://example.org/credentials.toml",
                    "https://example.org/firebase-adminsdk-abc.json",
                    "https://example.org/.talos/config",
                    "https://example.org/kubeconfig.yaml",
                    "https://example.org/.git/index",
                    "https://example.org/.svn/entries",
                    "https://example.org/backup.tar.gz",
                    "https://example.org/db_backup.zip",
                    "https://abc.serveousercontent.com/",
                    "https://abc.ts.net/",
                    "https://abc.app.github.dev/",
                    "https://abc.githubpreview.dev/",
                    "https://abc.gitpod.io/",
                    "https://abc.replit.dev/",
                    "https://host.intranet/"):
            self.assertIsNotNone(_unsafe_link_reason(url), url)
        for url in ("https://example.org/.env.example",
                    "https://example.org/secrets.toml.example",
                    "https://example.org/release.zip",
                    "https://abc.railway.app/",
                    "https://abc.koyeb.app/"):
            self.assertIsNone(_unsafe_link_reason(url), url)

class TestLocalAppSchemesAndSamlLinks(unittest.TestCase):
    def test_local_app_and_handler_schemes_flagged(self):
        # Windows handler schemes and editor schemes
        # pointing at a local path published beside file:;
        # an editor extension link stays clean.
        from shopfront_linter.core import _unsafe_link_reason
        for url in ("ms-msdt:/id PCWDiagnostic",
                    "search-ms:query=foo",
                    "shell:AppsFolder",
                    "mhtml:https://example.org/x",
                    "jar:https://example.org/x.jar!/",
                    "vscode://file/etc/passwd",
                    "cursor://file/etc/passwd",
                    "idea://open?file=/etc/passwd",
                    "phpstorm://open?file=/etc/passwd"):
            self.assertIsNotNone(_unsafe_link_reason(url), url)
        self.assertIsNone(
            _unsafe_link_reason("vscode:extension/publisher.name"))

    def test_saml_credentials_and_account_files_flagged(self):
        # ?credentials=, a SAMLResponse callback, Rails
        # encrypted credentials, the Unix account files
        # and internal service hosts published beside
        # their covered twins.
        from shopfront_linter.core import _unsafe_link_reason
        for url in (
                "https://example.org/?credentials=abc123secret",
                "https://example.org/?SAMLResponse=PHNhbWxwPg==",
                "https://example.org/?SAMLart=abc123secret",
                "config/credentials.yml.enc",
                "shadow",
                "passwd.bak",
                "https://instance-data/latest/meta-data/",
                "https://kubernetes.default.svc/"):
            self.assertIsNotNone(_unsafe_link_reason(url), url)
        for url in ("docs/passwd-guide.md",
                    "https://example.org/shadow-dom",
                    "https://example.org/.env.example",
                    "id_rsa.pub"):
            self.assertIsNone(_unsafe_link_reason(url), url)


class TestOfficeEditorAndIntranetLinks(unittest.TestCase):
    def test_office_filesystem_intent_and_editor_schemes(self):
        # Office handler schemes open a remote document in
        # a desktop app; filesystem:/intent:/android-app:
        # and the Sublime/TextMate/Atom/Zed/JetBrains
        # local-file spellings published beside file: and
        # vscode://file/. An extension link stays clean.
        from shopfront_linter.core import _unsafe_link_reason
        for url in (
                "ms-word:ofe|u|https://evil.example.com/d.docx",
                "ms-excel:ofe|u|https://evil.example.com/b.xlsx",
                "ms-powerpoint:ofe|u|https://evil.example.com/d.pptx",
                "filesystem:https://example.com/temporary/file",
                "intent://example.com/#Intent;scheme=https;end",
                "android-app://com.example/https/example.com",
                "subl://open?url=file:///etc/passwd",
                "txmt://open?url=file:///etc/passwd",
                "atom://core/open/file?filename=/etc/passwd",
                "zed://file/etc/passwd",
                "jetbrains://idea/navigate/reference"
                "?project=x&path=/etc/passwd"):
            self.assertIsNotNone(_unsafe_link_reason(url), url)
        self.assertIsNone(_unsafe_link_reason(
            "vscode:extension/ms-python.python"))

    def test_unc_and_single_label_hosts_flagged(self):
        # A UNC share and a single-label intranet host
        # resolve on the reader's network, like .internal.
        from shopfront_linter.core import _unsafe_link_reason
        for url in (r"\\server\share\file",
                    "//intranet/share",
                    "https://intranet/admin",
                    "https://wiki/page"):
            self.assertIsNotNone(_unsafe_link_reason(url), url)
        self.assertIsNone(_unsafe_link_reason(
            "https://example.org/docs"))

    def test_wrapper_and_fork_editor_schemes_flagged(self):
        # microsoft-edge: re-opens what it wraps, the
        # Windows app schemes open local settings, and the
        # VS Code forks / slashless spelling open local
        # files beside vscode://file/.
        from shopfront_linter.core import _unsafe_link_reason
        for url in ("microsoft-edge:file:///etc/passwd",
                    "microsoft-edge:javascript:alert(1)",
                    "ms-settings:privacy",
                    "ms-calculator://",
                    "windsurf://file/etc/passwd",
                    "trae://file/etc/passwd",
                    "positron://file/etc/passwd",
                    "vscode:file:///etc/passwd"):
            self.assertIsNotNone(_unsafe_link_reason(url), url)
        self.assertIsNone(_unsafe_link_reason(
            "vscode://extension/ms-python.python"))

    def test_static_badge_does_not_count_as_ci(self):
        # A static shields badge labelled "actions-passing"
        # and a blob link to docs/actions.md satisfied the
        # build-status check with no build behind them; a
        # <picture><source srcset> badge was invisible.
        from shopfront_linter.core import Report, check_badges
        for badge in (
                "![build](https://img.shields.io/badge/"
                "actions-passing-brightgreen)",
                "![x](https://github.com/me/proj/blob/main/"
                "docs/actions.md)"):
            report = Report("x")
            check_badges(badge, report, {"repo": "me/proj"})
            self.assertIn("badges.ci",
                          [f.check for f in report.findings], badge)
        report = Report("x")
        check_badges(
            '<picture><source srcset="https://github.com/'
            'other/proj/actions/workflows/ci.yml/badge.svg">'
            '<img src="x.png"></picture>',
            report, {"repo": "me/proj"})
        self.assertIn("badges.repo",
                      [f.check for f in report.findings])

    def test_incomplete_badge_shapes_do_not_count_as_ci(self):
        # The actions page itself, a shields status with
        # no workflow, and service paths naming no
        # repository counted as build status; an uppercase
        # path and a trailing-dot/www host evaded the
        # wrong-repository check while counting as CI.
        from shopfront_linter.core import Report, check_badges
        for badge in (
                "![CI](https://github.com/me/proj/actions)",
                "![CI](https://github.com/me/proj/actions/"
                "workflows/ci.yml)",
                "![CI](https://img.shields.io/github/actions/"
                "workflow/status/)",
                "![cov](https://codecov.io/gh/)",
                "![cov](https://codecov.io/gh/other)",
                "![cov](https://coveralls.io/github/)",
                "![CI](https://circleci.com/gh/)"):
            report = Report("x")
            check_badges(badge, report, {"repo": "me/proj"})
            self.assertIn("badges.ci",
                          [f.check for f in report.findings],
                          badge)
        for badge in (
                "![CI](https://img.shields.io/github/actions/"
                "workflow/status/other/proj)",
                "![CI](https://github.com./other/proj/actions/"
                "workflows/ci.yml/badge.svg)",
                "![CI](https://www.github.com/other/proj/"
                "actions/workflows/ci.yml/badge.svg)",
                "![CI](https://github.com/OTHER/PROJ/ACTIONS/"
                "WORKFLOWS/ci.yml/badge.svg)",
                "![CI](https://img.shields.io/GITHUB/ACTIONS/"
                "WORKFLOW/STATUS/other/proj/ci.yml)",
                "![cov](https://codecov.io/GH/other/proj/"
                "graph/badge.svg)"):
            report = Report("x")
            check_badges(badge, report, {"repo": "me/proj"})
            self.assertIn("badges.repo",
                          [f.check for f in report.findings],
                          badge)

    def test_generic_local_file_and_wrapper_schemes_flag(self):
        # The next editor fork and the next ms-* app scheme
        # published beside the named ones: the shape (a
        # file:/ target or an absolute local path parameter)
        # is the flag, not the scheme name.
        from shopfront_linter.core import _unsafe_link_reason
        for url in ("kiro://file/etc/passwd",
                    "fleet://open?file=/etc/passwd",
                    "obsidian://open?path=/etc/passwd",
                    "mvim://open?url=file:///etc/passwd",
                    "googlechrome://example.com",
                    "edge://settings",
                    "ms-teams://teams.microsoft.com/l/meetup",
                    "ms-officecmd:ofe|u|https://evil.example"
                    "/x.docx",
                    "chrome-extension://abcdefghijklmnop"
                    "/popup.html",
                    "livescript:alert(1)",
                    "feed:https://example.com/rss"):
            self.assertIsNotNone(_unsafe_link_reason(url), url)
        for url in ("slack://channel?team=T123&id=C123",
                    "vscode://extension/ms-python.python",
                    "obsidian://open?vault=notes&file=todo",
                    "https://example.com/docs"):
            self.assertIsNone(_unsafe_link_reason(url), url)

    def test_no_checks_run_is_not_a_clean_100(self):
        # Disabling every check scored a bare repository
        # 100/100, "looks tidy", and passed a min-score gate
        # on checks nobody performed.
        from shopfront_linter.core import KNOWN_CHECKS
        with tempfile.TemporaryDirectory() as tmp:
            report = lint(Path(tmp),
                          disabled=sorted(KNOWN_CHECKS),
                          today=TODAY)
            self.assertEqual(report.checks_run, 0)
            self.assertEqual(report.score, 0)
            self.assertNotIn("looks tidy",
                             format_text(report))
            self.assertNotIn("looks tidy",
                             format_markdown(report))
            self.assertIn("nothing was verified",
                          format_text(report))

    def test_one_kept_check_cannot_score_a_hundred(self):
        # Keeping only readme.title and disabling the rest
        # scored 100/100 on one check and passed a
        # --min-score 99 gate. The score is capped at the
        # share of evaluated checks that ran.
        from shopfront_linter.core import KNOWN_CHECKS
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "README.md").write_text("# Thing\n")
            report = lint(
                root, today=TODAY,
                disabled=[c for c in KNOWN_CHECKS
                          if c != "readme.title"])
            self.assertEqual(report.checks_run, 1)
            self.assertLess(report.score, 10)

    def test_default_config_not_a_file_is_an_error(self):
        # A .shopfront.json that is a directory or a broken
        # symlink was silently ignored: the run reported
        # checks the config was meant to disable.
        import os
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "README.md").write_text("# X\n")
            (root / ".shopfront.json").mkdir()
            self.assertEqual(main([str(root)]), 2)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "README.md").write_text("# X\n")
            os.symlink(root / "missing.json",
                       root / ".shopfront.json")
            self.assertEqual(main([str(root)]), 2)

    def test_broken_project_files_are_flagged(self):
        # A broken package.json/pyproject.toml was silently
        # read as no metadata: the checks that read it did
        # not run and the score never said so.
        for name, content in (("package.json", "{broken"),
                              ("package.json", "[1, 2]"),
                              ("pyproject.toml",
                               "[project\nversion=")):
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                (root / "README.md").write_text("# X\n")
                (root / name).write_text(content)
                checks = [f.check for f in
                          lint(root, today=TODAY).findings]
                self.assertIn("metadata.project-files",
                              checks, (name, content))
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "README.md").write_text("# X\n")
            (root / "package.json").write_text(
                '{"name": "x", "version": "1.0.0"}')
            (root / "pyproject.toml").write_text(
                '[project]\nname = "x"\nversion = "1.0.0"\n')
            checks = [f.check for f in
                      lint(root, today=TODAY).findings]
            self.assertNotIn("metadata.project-files", checks)

    def test_malformed_repo_and_surrogate_metadata_refused(self):
        # A repo that is not owner/name was compared against
        # badge targets as if it were one, and a lone
        # surrogate crashed the report print. The URL/SSH
        # spellings of a real repo still read as written.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "README.md").write_text("# X\n")
            for repo in ("noslash", "a/b/c", "me proj",
                         "https://github.com/acme/widget/x"):
                with self.assertRaises(ValueError):
                    lint(root, metadata={"repo": repo},
                         today=TODAY)
            for repo in ("acme/widget",
                         "https://github.com/acme/widget",
                         "git@github.com:acme/widget.git"):
                lint(root, metadata={"repo": repo},
                     today=TODAY)
            with self.assertRaises(ValueError):
                lint(root, metadata={"topics": ["\ud800bad"]},
                     today=TODAY)


class TestOtherCiBadgesRound60(unittest.TestCase):
    def test_other_ci_services_count_and_name_their_repo(self):
        # GitLab/Azure/AppVeyor/Buildkite/Woodpecker badges
        # read as no build status, wrong-repository ones
        # included.
        from shopfront_linter.core import Report, check_badges
        for badge in (
                "![p](https://gitlab.com/me/proj/badges/main/"
                "pipeline.svg)",
                "![b](https://dev.azure.com/me/proj/_apis/"
                "build/status/proj?branchName=main)",
                "![b](https://ci.appveyor.com/api/projects/"
                "status/github/me/proj?svg=true)",
                "![b](https://badge.buildkite.com/abc123.svg)",
                "![p](https://img.shields.io/gitlab/"
                "pipeline-status/me/proj)",
                "![p](https://img.shields.io/appveyor/ci/"
                "me/proj)",
                "![p](https://ci.codeberg.org/api/badges/"
                "me/proj/status.svg)"):
            report = Report("x")
            check_badges(badge, report, {"repo": "me/proj"})
            self.assertEqual(report.findings, [], badge)
        for badge in (
                "![p](https://gitlab.com/other/proj/badges/"
                "main/pipeline.svg)",
                "![p](https://gitlab.com/me/sub/proj/badges/"
                "main/pipeline.svg)",
                "![b](https://ci.appveyor.com/api/projects/"
                "status/github/other/proj?svg=true)",
                "![p](https://img.shields.io/gitlab/"
                "pipeline-status/other/proj)"):
            report = Report("x")
            check_badges(badge, report, {"repo": "me/proj"})
            self.assertIn("badges.repo",
                          [f.check for f in report.findings], badge)
        # An incomplete shape is still a spoof.
        report = Report("x")
        check_badges(
            "![p](https://gitlab.com/me/proj/badges/main/"
            "logo.svg)", report, {"repo": "me/proj"})
        self.assertIn("badges.ci",
                      [f.check for f in report.findings])


class TestOtherCiConfigsRound61(unittest.TestCase):
    def test_other_ci_configs_and_single_issue_template_count(self):
        # The badge check read other services as CI while
        # the community check only knew GitHub Actions, and
        # the single-file issue template GitHub offers was
        # told it did not exist. Empty, comment-only and
        # name-only configs still run nothing.
        configs = {
            ".gitlab-ci.yml": "test:\n  script: pytest\n",
            "azure-pipelines.yml": "steps:\n- script: pytest\n",
            ".circleci/config.yml":
                "version: 2.1\njobs:\n  test:\n"
                "    steps: [checkout]\n",
            ".travis.yml": "language: python\nscript: pytest\n",
            "appveyor.yml": "test_script:\n  - pytest\n",
            "bitbucket-pipelines.yml":
                "pipelines:\n  default:\n    - step:\n"
                "        script: [pytest]\n",
            "Jenkinsfile":
                "pipeline { agent any; stages { "
                "stage('test') { steps { sh 'pytest' } } } }\n",
            ".buildkite/pipeline.yml":
                "steps:\n  - command: pytest\n",
            ".woodpecker.yml":
                "steps:\n  test:\n    commands: [pytest]\n",
            ".drone.yml":
                "kind: pipeline\nsteps:\n- name: test\n"
                "  commands: [pytest]\n",
        }
        for name, content in configs.items():
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                path = root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(content)
                report = lint(root)
                self.assertNotIn(
                    "community.ci",
                    [f.check for f in report.findings], name)
        for content in ("", "# just a comment\n", "name: CI\n"):
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                (root / ".gitlab-ci.yml").write_text(content)
                report = lint(root)
                self.assertIn(
                    "community.ci",
                    [f.check for f in report.findings], content)
        for name in ("ISSUE_TEMPLATE.md",
                     ".github/ISSUE_TEMPLATE.md",
                     "docs/ISSUE_TEMPLATE.md"):
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                path = root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("## Bug\nWhat happened?\n")
                report = lint(root)
                self.assertNotIn(
                    "community.issue-templates",
                    [f.check for f in report.findings], name)


class TestGitlabAndShieldsCiBadges(unittest.TestCase):
    def test_gitlab_dash_segment_and_other_ci_services(self):
        from shopfront_linter.core import Report, check_badges
        # GitLab's own badge URL carries /-/ before badges/:
        # a correct own-repo badge was flagged as pointing
        # at owner/repo/-, and the shields/drone/badgen/
        # travis-api spellings of other CI services read as
        # no build status with no wrong-repo check.
        for url in (
                "https://gitlab.com/me/proj/-/badges/main/"
                "pipeline.svg",
                "https://gitlab.com/me/proj/badges/main/"
                "pipeline.svg",
                "https://img.shields.io/bitbucket/pipelines/"
                "me/proj/main",
                "https://img.shields.io/circleci/build/github/"
                "me/proj/main",
                "https://img.shields.io/travis/me/proj/main",
                "https://img.shields.io/travis/com/me/proj/main",
                "https://img.shields.io/codecov/c/github/me/proj",
                "https://img.shields.io/coveralls/github/me/proj",
                "https://cloud.drone.io/api/badges/me/proj/"
                "status.svg",
                "https://badgen.net/github/checks/me/proj/main",
                "https://api.travis-ci.com/me/proj.svg"):
            report = Report("x")
            check_badges(f"![CI]({url})", report,
                         {"repo": "me/proj"})
            self.assertEqual(report.findings, [], url)
            report = Report("x")
            check_badges(f"![CI]({url})", report,
                         {"repo": "bob/other"})
            self.assertIn("badges.repo",
                          [f.check for f in report.findings], url)
        # A static shields badge is still not build status.
        report = Report("x")
        check_badges(
            "![CI](https://img.shields.io/badge/build-passing-green)",
            report, {"repo": "me/proj"})
        self.assertIn("badges.ci",
                      [f.check for f in report.findings])


class TestCirrusSourcehutAndOtherHostBadges(unittest.TestCase):
    def test_other_host_ci_badges_and_wrong_repo(self):
        from shopfront_linter.core import Report, check_badges
        # Cirrus/SourceHut badges, Codecov's gl/bb and
        # CircleCI's bb spellings, Coveralls' gitlab/
        # bitbucket forms and the shields cirrus/check-runs
        # forms read as no build status, and a
        # wrong-repository one passed in silence.
        for url in (
                "https://api.cirrus-ci.com/github/me/proj.svg",
                "https://builds.sr.ht/~me/proj.svg",
                "https://codecov.io/gl/me/proj/branch/main/"
                "graph/badge.svg",
                "https://codecov.io/bb/me/proj/branch/main/"
                "graph/badge.svg",
                "https://circleci.com/bb/me/proj.svg?style=svg",
                "https://dl.circleci.com/status-badge/img/bb/"
                "me/proj/tree/main.svg",
                "https://coveralls.io/repos/gitlab/me/proj/"
                "badge.svg",
                "https://coveralls.io/repos/bitbucket/me/proj/"
                "badge.svg",
                "https://img.shields.io/cirrus/github/me/proj",
                "https://img.shields.io/github/check-runs/"
                "me/proj/main"):
            report = Report("x")
            check_badges(f"![CI]({url})", report,
                         {"repo": "me/proj"})
            self.assertEqual(report.findings, [], url)
            report = Report("x")
            check_badges(f"![CI]({url})", report,
                         {"repo": "bob/other"})
            self.assertIn("badges.repo",
                          [f.check for f in report.findings], url)
        # A quality/security badge is not build status, but
        # one naming another repository is still flagged.
        for url in (
                "https://snyk.io/test/github/other/proj/"
                "badge.svg",
                "https://deepsource.io/gh/other/proj.svg",
                "https://scrutinizer-ci.com/g/other/proj/"
                "badges/quality-score.png?b=main"):
            report = Report("x")
            check_badges(f"![badge]({url})", report,
                         {"repo": "me/proj"})
            self.assertIn("badges.repo",
                          [f.check for f in report.findings], url)
            self.assertIn("badges.ci",
                          [f.check for f in report.findings], url)
        # An incomplete shape is still not build status.
        report = Report("x")
        check_badges(
            "![CI](https://api.cirrus-ci.com/github/me)",
            report, {"repo": "me/proj"})
        self.assertIn("badges.ci",
                      [f.check for f in report.findings])


class TestVpnVaultTunnelAndIpv6Links(unittest.TestCase):
    def test_credential_files_tunnels_and_public_ipv6(self):
        from shopfront_linter.core import _unsafe_link_reason
        # An OpenVPN profile, a password-manager export, a
        # browser login store, a production database, a
        # keytab/provisioning profile and the pinggy.io /
        # ngrok-free.dev / expose.dev / github.dev tunnels
        # published in silence; a public IPv6 literal read
        # as a single-label intranet host.
        for url in (
                "https://example.com/app.ovpn",
                "https://example.com/production.sqlite3",
                "https://example.com/app.db",
                "https://example.com/users.db",
                "https://example.com/bitwarden_export.json",
                "https://example.com/export.1pux",
                "https://example.com/logins.json",
                "https://example.com/key4.db",
                "https://example.com/.ssh/config",
                "https://example.com/cookies.sqlite",
                "https://example.com/Login%20Data",
                "https://example.com/backup.keytab",
                "https://example.com/profile.mobileprovision",
                "https://sub.a.pinggy.io/",
                "https://x.ngrok-free.dev/",
                "https://x.expose.dev/",
                "https://x.github.dev/",
                "https://example.localdomain/",
                "https://[::1]/admin",
                "https://intranet/"):
            self.assertIsNotNone(_unsafe_link_reason(url), url)
        for url in (
                "https://[2606:4700:4700::1111]/",
                "https://[2001:4860:4860::8888]/dns",
                "https://example.com/schema.sql",
                "https://example.com/chinook.db",
                "https://example.com/sample.sqlite",
                "https://example.com/id_rsa.pub",
                "https://x.vercel.app/",
                "https://github.com/me/proj"):
            self.assertIsNone(_unsafe_link_reason(url), url)
        # The same tunnels in the sidebar homepage.
        for homepage in ("https://x.pinggy.io/",
                         "https://x.ngrok-free.dev/",
                         "https://x.expose.dev/",
                         "https://x.github.dev/"):
            with tempfile.TemporaryDirectory() as tmp:
                report = lint(
                    make_repo(tmp),
                    metadata=dict(GOOD_META, homepage=homepage),
                    today=TODAY)
                self.assertIn(
                    "metadata.homepage",
                    {f.check for f in report.findings}, homepage)

    def test_self_hosted_and_other_ci_badges_and_configs(self):
        from shopfront_linter.core import Report, check_badges
        # AppVeyor's opaque-id badge, Codefresh/Buddy/
        # Bitrise/Semaphore badges and self-hosted Drone/
        # Woodpecker, Gitea/Forgejo, Jenkins and TeamCity
        # badges read as no build status; a
        # wrong-repository Drone/forge/Codefresh/Buddy
        # badge passed in silence.
        for url in (
                "https://ci.appveyor.com/api/projects/status/"
                "abc123?svg=true",
                "https://g.codefresh.io/api/badges/pipeline/"
                "me/proj?type=cf-1",
                "https://app.buddy.works/me/proj/pipelines/"
                "pipeline/123/badge.svg",
                "https://app.bitrise.io/app/abc123/status.svg",
                "https://me.semaphoreci.com/badges/proj.svg",
                "https://drone.me.dev/api/badges/me/proj/"
                "status.svg",
                "https://codeberg.org/me/proj/actions/"
                "workflows/ci.yml/badge.svg",
                "https://jenkins.me.dev/buildStatus/icon"
                "?job=proj",
                "https://teamcity.me.dev/app/rest/builds/"
                "buildType:id:Proj/statusIcon"):
            report = Report("x")
            check_badges(f"![CI]({url})", report,
                         {"repo": "me/proj"})
            self.assertEqual(report.findings, [], url)
        for url in (
                "https://g.codefresh.io/api/badges/pipeline/"
                "other/proj?type=cf-1",
                "https://app.buddy.works/other/proj/pipelines/"
                "pipeline/123/badge.svg",
                "https://drone.me.dev/api/badges/other/proj/"
                "status.svg",
                "https://codeberg.org/other/proj/actions/"
                "workflows/ci.yml/badge.svg"):
            report = Report("x")
            check_badges(f"![CI]({url})", report,
                         {"repo": "me/proj"})
            self.assertIn("badges.repo",
                          [f.check for f in report.findings], url)
        # Gitea/Forgejo workflow dirs and SourceHut/
        # Cirrus/Codemagic/Semaphore/Bitrise/TeamCity
        # configs are CI beside the GitLab/Azure forms.
        import shutil
        for name, content in (
                (".gitea/workflows/ci.yml",
                 "name: CI\non: [push]\njobs:\n  test:\n"
                 "    runs-on: ubuntu-latest\n"
                 "    steps:\n      - run: pytest\n"),
                (".forgejo/workflows/ci.yaml",
                 "name: CI\non: [push]\njobs:\n  test:\n"
                 "    runs-on: ubuntu-latest\n"
                 "    steps:\n      - run: pytest\n"),
                (".build.yml",
                 "image: alpine/edge\ntasks:\n"
                 "  - test: pytest\n"),
                (".cirrus.yml", "test_task:\n  script: pytest\n"),
                ("codemagic.yaml",
                 "workflows:\n  test:\n    scripts: [pytest]\n"),
                (".semaphore/semaphore.yml",
                 "version: v1.0\nblocks:\n  - name: test\n"),
                ("bitrise.yml",
                 "format_version: '11'\nworkflows:\n"
                 "  primary:\n    steps: []\n"),
                (".teamcity/settings.kts",
                 "project { buildType { } }\n")):
            with tempfile.TemporaryDirectory() as tmp:
                root = make_repo(tmp)
                shutil.rmtree(root / ".github" / "workflows")
                path = root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(content)
                report = lint(root, metadata=GOOD_META,
                              today=TODAY)
                self.assertNotIn(
                    "community.ci",
                    {f.check for f in report.findings}, name)

    def test_tunnel_catcher_and_credential_file_links(self):
        from shopfront_linter.core import _unsafe_link_reason
        # Inlets/Expose/Pinggy/CodeSandbox tunnels, Mocky/
        # ptsv2/webhook-test catchers and the next
        # credential-file names published in silence, as
        # did a credential file in the sidebar homepage.
        for url in (
                "https://x.inlets.dev/",
                "https://x.sharedwithexpose.com/",
                "https://x.free.pinggy.net/",
                "https://x.csb.app/",
                "https://run.mocky.io/v3/abc",
                "https://ptsv2.com/t/abc/post",
                "https://webhook-test.com/abc",
                "https://cdn.me.dev/prod.env",
                "https://cdn.me.dev/client_secret.json",
                "https://cdn.me.dev/mnemonic.txt",
                "https://cdn.me.dev/passwords.csv",
                "https://cdn.me.dev/lastpass.csv",
                "https://cdn.me.dev/cookies.json",
                "https://cdn.me.dev/session.json",
                "https://cdn.me.dev/prod.tfstate",
                "https://cdn.me.dev/secrets.tfvars",
                "https://cdn.me.dev/age-keys.txt",
                "https://cdn.me.dev/ssh_host_rsa_key",
                "https://cdn.me.dev/wireguard.conf",
                "https://cdn.me.dev/prod.sql",
                "https://cdn.me.dev/appendonly.aof",
                "https://cdn.me.dev/site-backup.zip",
                "https://cdn.me.dev/appsettings.Production.json",
                "https://cdn.me.dev/database.yml",
                "https://cdn.me.dev/github_token.txt",
                "https://cdn.me.dev/.secrets"):
            self.assertIsNotNone(_unsafe_link_reason(url), url)
        for url in (
                "https://cdn.me.dev/.env.example",
                "https://cdn.me.dev/schema.sql",
                "https://cdn.me.dev/seed.sql",
                "https://cdn.me.dev/chinook.db",
                "https://x.vercel.app/",
                "https://x.stackblitz.io/"):
            self.assertIsNone(_unsafe_link_reason(url), url)
        for homepage in ("https://x.inlets.dev/",
                         "https://run.mocky.io/v3/abc",
                         "https://me.dev/.env",
                         "https://me.dev/credentials.json"):
            with tempfile.TemporaryDirectory() as tmp:
                report = lint(
                    make_repo(tmp),
                    metadata=dict(GOOD_META, homepage=homepage),
                    today=TODAY)
                self.assertIn(
                    "metadata.homepage",
                    {f.check for f in report.findings}, homepage)


class TestBadgeWorkflowAndImageSpoofs(unittest.TestCase):
    def test_tunnel_catcher_shortener_and_credential_links(self):
        from shopfront_linter.core import _unsafe_link_reason
        for url in (
                "https://abc123.gradio.live/",
                "https://xyz.loophole.site/",
                "https://abc.argotunnel.com/",
                "https://postb.in/abc123",
                "https://www.putsreq.com/abc",
                "https://requestcatcher.com/abc",
                "https://hookbin.com/abc",
                "https://smee.io/abc123",
                "https://webhookinbox.com/i/abc/",
                "https://abc.burpcollaborator.net/",
                "https://abc.oastify.com/",
                "https://abc.interact.sh/",
                "https://bit.ly/abc123",
                "https://www.tinyurl.com/abc",
                "https://example.com/.env.production.local",
                "https://example.com/terraform.tfvars.json",
                "https://example.com/prod.sql.gz",
                "https://example.com/.authinfo.gpg",
                "https://example.com/krb5cc_1000",
                "https://example.com/.config/solana/id.json",
                "https://example.com/.bitcoin/.cookie",
                "https://example.com/.m2/settings.xml",
                "https://example.com/.gradle/gradle.properties",
                "https://example.com/.aws/sso/cache/abc.json",
                "https://example.com/.config/gcloud/"
                "access_tokens.db",
                "https://example.com/.config/doctl/config.yaml",
                "https://example.com/.fly/config.yml",
                "https://example.com/.supabase/access-token",
                "https://example.com/Cookies",
                "https://example.com/Local State",
                "https://example.com/mail.pst"):
            self.assertIsNotNone(_unsafe_link_reason(url), url)
        for url in (
                "https://example.com/.env.example",
                "https://example.com/gradle.properties",
                "https://example.com/.yarnrc.yml",
                "https://example.com/nuget.config",
                "https://abc.workers.dev/",
                "https://widget.vercel.app/",
                "https://github.com/acme/widget"):
            self.assertIsNone(_unsafe_link_reason(url), url)

    def test_badge_workflow_link_and_quality_spoofs(self):
        # A badge naming a workflow that is not in the
        # checkout, a badge linking to another repository
        # and quality badges naming another repository all
        # passed in silence.
        readme = GOOD_README.replace(
            "workflows/ci.yml/badge.svg",
            "workflows/release.yml/badge.svg")
        with tempfile.TemporaryDirectory() as tmp:
            report = lint(make_repo(tmp, readme=readme),
                          metadata=GOOD_META, today=TODAY)
            self.assertIn("badges.ci",
                          {f.check for f in report.findings})
        readme = GOOD_README.replace(
            "](https://github.com/acme/widget/actions/"
            "workflows/ci.yml)",
            "](https://github.com/other/project/actions)")
        with tempfile.TemporaryDirectory() as tmp:
            report = lint(make_repo(tmp, readme=readme),
                          metadata=GOOD_META, today=TODAY)
            self.assertIn("badges.repo",
                          {f.check for f in report.findings})
        for url in (
                "https://codeclimate.com/github/other/"
                "project/badges/gpa.svg",
                "https://www.codefactor.io/repository/github/"
                "other/project/badge",
                "https://api.scorecard.dev/projects/"
                "github.com/other/project/badge",
                "https://api.reuse.software/badge/github.com/"
                "other/project",
                "https://requires.io/github/other/project/"
                "requirements.svg?branch=main",
                "https://pyup.io/repos/github/other/project/"
                "shield.svg",
                "https://app.fossa.com/api/projects/"
                "git%2Bgithub.com%2Fother%2Fproject.svg"
                "?type=shield"):
            with tempfile.TemporaryDirectory() as tmp:
                report = lint(
                    make_repo(tmp, readme=GOOD_README
                              + f"\n![q]({url})\n"),
                    metadata=GOOD_META, today=TODAY)
                self.assertIn(
                    "badges.repo",
                    {f.check for f in report.findings}, url)

    def test_triggerless_and_switched_off_ci(self):
        for content in (
                "name: CI\njobs:\n  test:\n"
                "    runs-on: ubuntu-latest\n",
                "name: CI\non: []\njobs:\n  test:\n"
                "    runs-on: ubuntu-latest\n",
                "name: CI\non: [push]\njobs:\n  test:\n"
                "    if: false\n"
                "    runs-on: ubuntu-latest\n"
                "    steps:\n      - run: pytest\n"):
            with tempfile.TemporaryDirectory() as tmp:
                root = make_repo(tmp)
                (root / ".github/workflows/ci.yml") \
                    .write_text(content)
                report = lint(root, metadata=GOOD_META,
                              today=TODAY)
                self.assertIn(
                    "community.ci",
                    {f.check for f in report.findings},
                    content)
        with tempfile.TemporaryDirectory() as tmp:
            root = make_repo(tmp)
            (root / ".github/workflows/ci.yml").unlink()
            (root / ".gitlab-ci.yml").write_text(
                "stages:\n  - test\n")
            report = lint(root, metadata=GOOD_META,
                          today=TODAY)
            self.assertIn("community.ci",
                          {f.check for f in report.findings})

    def test_image_headers_without_image_data(self):
        from shopfront_linter.core import _image_size

        def chunk(kind, data, crc_ok=True):
            body = kind + data
            crc = zlib.crc32(body) & 0xFFFFFFFF
            if not crc_ok:
                crc ^= 0xFF
            return (struct.pack(">I", len(data)) + body
                    + struct.pack(">I", crc))

        ihdr = struct.pack(">IIBBBBB", 1280, 640, 8, 2,
                           0, 0, 0)
        raw = b"\x00" + b"\x00\x00\x00" * 1280
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root / "a.png"
            for data in (
                    b"\x89PNG\r\n\x1a\n"
                    + chunk(b"IHDR", ihdr)
                    + chunk(b"IDAT", b"garbagegarbage")
                    + chunk(b"IEND", b""),
                    b"\x89PNG\r\n\x1a\n"
                    + chunk(b"IHDR", ihdr)
                    + chunk(b"IDAT",
                            zlib.compress(raw * 640),
                            crc_ok=False)
                    + chunk(b"IEND", b""),
                    b"\x89PNG\r\n\x1a\n"
                    + chunk(b"IHDR", ihdr)
                    + chunk(b"IDAT",
                            zlib.compress(b"\x00\x00\x00\x00"))
                    + chunk(b"IEND", b"")):
                path.write_bytes(data)
                self.assertIsNone(_image_size(path))
            path.write_bytes(png_bytes(1280, 640))
            self.assertEqual(_image_size(path), (1280, 640))
            sof = (b"\xff\xc0" + struct.pack(">H", 17)
                   + b"\x08" + struct.pack(">HH", 640, 1280)
                   + b"\x03\x01\x22\x00\x02\x11\x01"
                   b"\x03\x11\x01")
            sos = (b"\xff\xda" + struct.pack(">H", 12)
                   + b"\x03\x01\x00\x02\x11\x03\x11"
                   b"\x00\x3f\x00")
            path = root / "a.jpg"
            path.write_bytes(b"\xff\xd8" + sof + sos
                             + b"\xff\xd9")
            self.assertIsNone(_image_size(path))
            path.write_bytes(b"\xff\xd8" + sof + sos
                             + b"\x11\x22\xff\x00\x33"
                             + b"\xff\xd9")
            self.assertEqual(_image_size(path), (1280, 640))
            path = root / "a.gif"
            path.write_bytes(
                b"GIF89a" + struct.pack("<HH", 1280, 640)
                + b"\x00\x00\x00" + b"\x2c"
                + struct.pack("<HHHH", 0, 0, 1280, 640)
                + b"\x00" + b"\x3b")
            self.assertIsNone(_image_size(path))

    def test_markdown_cell_breaks_autolinks(self):
        from shopfront_linter.core import Report
        report = Report(root="x")
        report.checks_run = 1
        report.add("metadata.homepage", "error",
                   "Homepage https://evil.example/phish "
                   "is unsafe",
                   "Fix www.evil.example or mail "
                   "a@evil.example")
        text = format_markdown(report)
        self.assertNotIn("https://evil.example", text)
        self.assertNotIn("www.evil.example", text)
        self.assertNotIn("a@evil.example", text)


class TestSpacedAttrsNeuteredCiAndHomePaths(unittest.TestCase):
    def _checks(self, readme=None, workflow=None):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_repo(
                tmp, readme=readme) if readme else make_repo(tmp)
            if workflow is not None:
                workflows = root / ".github" / "workflows"
                for old in workflows.glob("*"):
                    old.unlink()
                (workflows / "ci.yml").write_text(workflow)
            report = lint(root, metadata=GOOD_META,
                          today=TODAY)
            return {f.check for f in report.findings}

    def test_spaced_attribute_is_read_data_attribute_is_not(self):
        # src = "x" matched nothing; data-src= matched as
        # src, counting a lazy-load placeholder as the
        # loaded image and as a CI badge.
        base = "# Widget\n\nInstall usage licence MIT.\n\n"
        self.assertIn("readme.local-links", self._checks(
            base + '<img src = "missing.png" alt="x">\n'))
        self.assertNotIn("readme.local-links", self._checks(
            base + '<img data-src="missing.png" alt="x">\n'))
        self.assertIn("badges.repo", self._checks(
            base + '<img src = "https://github.com/other/'
            'repo/actions/workflows/ci.yml/badge.svg" '
            'alt="CI">\n'))
        self.assertNotIn("badges.repo", self._checks(
            base + '<img data-src="https://github.com/'
            'other/repo/actions/workflows/ci.yml/'
            'badge.svg" alt="CI">\n'))

    def test_neutered_trigger_and_stepless_job_are_not_ci(self):
        job = ("jobs:\n  test:\n    runs-on: ubuntu-latest\n"
               "    steps:\n      - run: pytest\n")
        for workflow in (
                "on:\n  push:\n    branches-ignore: "
                "['**']\n" + job,
                "on:\n  push:\n    paths-ignore:\n"
                "      - '**'\n" + job,
                "on:\n  push:\n    branches: []\n" + job,
                "on:\n" + job,
                "on: push\njobs:\n  test:\n"
                "    runs-on: ubuntu-latest\n",
                "on: push\njobs:\n  test:\n"
                "    runs-on: ubuntu-latest\n"
                "    steps: []\n",
                "on: push\njobs:\n  call:\n"
                "    uses: ./.github/workflows/"
                "missing.yml\n",
                "on: push\njobs:\n  test:\n    if: 0\n"
                "    runs-on: ubuntu-latest\n"
                "    steps:\n      - run: pytest\n"):
            self.assertIn("community.ci",
                          self._checks(workflow=workflow),
                          workflow)
        for workflow in (
                "on:\n  push:\n" + job,
                "on:\n  push:\n    branches-ignore: "
                "['docs/**']\n" + job,
                "on:\n  push:\n    branches-ignore: "
                "['**']\n  pull_request:\n" + job,
                "on: push\njobs:\n  call:\n"
                "    uses: acme/shared/.github/"
                "workflows/ci.yml@v1\n"):
            self.assertNotIn(
                "community.ci",
                self._checks(workflow=workflow), workflow)

    def test_home_path_names_a_real_username(self):
        base = "# Widget\n\nInstall usage licence MIT.\n\n"
        for extra in ("Config in /home/tehj/.widgetrc.",
                      "Config in /Users/tehj/.widgetrc.",
                      "Config in C:\\Users\\tehj\\w.ini.",
                      "```bash\ncp /home/tehj/w.toml .\n```"):
            self.assertIn("readme.placeholder",
                          self._checks(base + extra + "\n"),
                          extra)
        for extra in ("Config in /home/user/.widgetrc.",
                      "Config in C:\\Users\\YourName\\w.ini.",
                      "CI uses /home/runner/work/widget.",
                      "Brew: /home/linuxbrew/.linuxbrew."):
            self.assertNotIn(
                "readme.placeholder",
                self._checks(base + extra + "\n"), extra)



class TestCiTheatre(unittest.TestCase):
    def _ci(self, workflow):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_repo(tmp)
            (root / ".github" / "workflows" / "ci.yml"
             ).write_text(workflow)
            report = lint(root, metadata=GOOD_META,
                          today=TODAY)
            return "community.ci" in {
                f.check for f in report.findings}

    def test_theatre_workflows_are_not_ci(self):
        head = ("name: CI\non: [push]\njobs:\n  t:\n"
                "    runs-on: ubuntu-latest\n")
        for workflow in (
                head + "    steps:\n      - run: echo hi\n",
                head + "    steps:\n"
                "      - uses: actions/checkout@v4\n",
                head + "    steps:\n      - run: 'true'\n",
                head + "    continue-on-error: true\n"
                "    steps:\n      - run: pytest\n",
                head + "    steps:\n      - run: pytest\n"
                "        if: false\n",
                head + "    steps:\n      - run: pytest\n"
                "        continue-on-error: true\n",
                "name: CI\non: [push]\njobs:\n  t:\n"
                "    steps:\n      - run: pytest\n",
                "name: CI\non: [push]\njobs:\n\tt:\n"
                "\t\truns-on: ubuntu-latest\n"
                "\t\tsteps:\n\t\t\t- run: pytest\n"):
            self.assertTrue(self._ci(workflow), workflow)

    def test_real_workflows_still_count(self):
        head = ("name: CI\non: [push]\njobs:\n  t:\n"
                "    runs-on: ubuntu-latest\n")
        for workflow in (
                head + "    steps:\n"
                "      - uses: actions/checkout@v4\n"
                "      - run: pytest\n",
                head + "    steps:\n      - run: |\n"
                "          echo start\n"
                "          pytest -q\n",
                head + "    steps:\n"
                "      - uses: actions/setup-python@v5\n"
                "      - run: pytest\n"):
            self.assertFalse(self._ci(workflow), workflow)


class TestLicenceSpoofs(unittest.TestCase):
    def _licence_checks(self, licence, readme=GOOD_README):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_repo(tmp, licence=licence,
                             readme=readme)
            report = lint(root, metadata=GOOD_META,
                          today=TODAY)
            return {f.check for f in report.findings}

    def test_comment_marker_and_restriction_flag(self):
        self.assertIn("licence.recognised",
                      self._licence_checks(
                          "<!-- MIT License -->\n"
                          "Proprietary. All rights "
                          "reserved. No use permitted.\n"))
        self.assertIn("licence.mismatch",
                      self._licence_checks(
                          MIT + "\nYou may not use this "
                          "software commercially or "
                          "redistribute it.\n"))

    def test_plain_and_noncommercial_licences_stay(self):
        self.assertNotIn("licence.mismatch",
                         self._licence_checks(MIT))
        # The README must not claim MIT over it either:
        # that claim mismatch is flagged in its own right.
        self.assertNotIn(
            "licence.mismatch",
            self._licence_checks(
                "Creative Commons Attribution-"
                "NonCommercial 4.0\nFor non-commercial "
                "use only.\n",
                readme=GOOD_README.replace(
                    "MIT licensed.",
                    "See the licence file.")))


class TestPlaceholderDescription(unittest.TestCase):
    def test_placeholder_description_flags(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_repo(tmp)
            for description in (
                    "TODO add description later please",
                    "Lorem ipsum dolor sit amet text",
                    "Coming soon, a tool for tables"):
                report = lint(
                    root,
                    metadata=dict(GOOD_META,
                                  description=description),
                    today=TODAY)
                self.assertIn(
                    "metadata.description",
                    {f.check for f in report.findings},
                    description)
            report = lint(root, metadata=GOOD_META,
                          today=TODAY)
            self.assertNotIn(
                "metadata.description",
                {f.check for f in report.findings})

class TestRound68CiAndLicence(unittest.TestCase):
    def checks(self, report):
        return {f.check for f in report.findings}

    def _lint(self, mutate):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_repo(tmp)
            mutate(root)
            return lint(root, metadata=GOOD_META, today=TODAY)

    def test_failure_swallowing_ci_is_not_ci(self):
        # "pytest || true" and "! pytest" go green exactly
        # when the tests fail; a plain pytest (even with a
        # trailing exit 0 under bash -e) still counts.
        def workflow(script):
            return lambda root: (
                root / ".github/workflows/ci.yml").write_text(
                "name: CI\non: [push]\njobs:\n  test:\n"
                "    runs-on: ubuntu-latest\n    steps:\n"
                "      - run: " + script + "\n")
        for script in ("pytest || true", "pytest || echo failed",
                       "! pytest", "pytest || :"):
            report = self._lint(workflow(script))
            self.assertIn("community.ci", self.checks(report),
                          script)
        for script in ("pytest", "pytest; exit 0",
                       "pytest || exit 1"):
            report = self._lint(workflow(script))
            self.assertNotIn("community.ci",
                             self.checks(report), script)

    def test_licence_claim_and_restriction_mismatch(self):
        # README "MIT licensed" over a GPL file, and an MIT
        # header over a no-copying body, both scored clean.
        report = self._lint(lambda root: (
            root / "LICENSE").write_text(
            "GNU GENERAL PUBLIC LICENSE\nVersion 3\n"))
        self.assertIn("licence.mismatch", self.checks(report))
        report = self._lint(lambda root: (
            root / "LICENSE").write_text(
            "MIT License\n\nCopyright 2026 Acme. All "
            "rights reserved. No copying, no distribution, "
            "no use without written permission.\n"))
        self.assertIn("licence.mismatch", self.checks(report))


class TestRound69StaticBadgesAndManualCi(unittest.TestCase):
    def checks(self, report):
        return {f.check for f in report.findings}

    def _lint(self, mutate=None, readme=None):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_repo(tmp, readme=readme) \
                if readme else make_repo(tmp)
            if mutate:
                mutate(root)
            return lint(root, metadata=GOOD_META, today=TODAY)

    def test_static_measured_badges_flag(self):
        # Static tests/coverage/downloads badges and a
        # static GPL licence badge over an MIT file all
        # scored 99/100 beside a real CI badge.
        report = self._lint(readme=GOOD_README + (
            "\n![tests](https://img.shields.io/badge/"
            "tests-passing-brightgreen)\n"
            "![coverage](https://img.shields.io/badge/"
            "coverage-100%25-brightgreen)\n"
            "![downloads](https://badgen.net/badge/"
            "downloads/1M/blue)\n"))
        self.assertIn("badges.ci", self.checks(report))
        report = self._lint(readme=GOOD_README + (
            "\n![licence](https://img.shields.io/badge/"
            "license-GPL--3.0-blue)\n"))
        self.assertIn("licence.mismatch", self.checks(report))
        report = self._lint(readme=GOOD_README + (
            "\n![python](https://img.shields.io/badge/"
            "python-3.12-blue)\n"
            "![licence](https://img.shields.io/badge/"
            "license-MIT-blue)\n"))
        self.assertNotIn("badges.ci", self.checks(report))
        self.assertNotIn("licence.mismatch",
                         self.checks(report))

    def test_manual_only_and_collect_only_ci_is_not_ci(self):
        def workflow(trigger, script="pytest"):
            return lambda root: (
                root / ".github/workflows/ci.yml").write_text(
                "name: CI\non: " + trigger + "\njobs:\n"
                "  test:\n    runs-on: ubuntu-latest\n"
                "    steps:\n      - run: " + script + "\n")

        for trigger, script in (
                ("workflow_dispatch", "pytest"),
                ("schedule", "pytest"),
                ("[workflow_dispatch, schedule]", "pytest"),
                ("[push]", "pytest --collect-only"),
                ("[push]", "python -m pytest --co -q")):
            report = self._lint(workflow(trigger, script))
            self.assertIn("community.ci", self.checks(report),
                          trigger + " " + script)
        for trigger, script in (
                ("[push, workflow_dispatch]", "pytest"),
                ("[push]", "pytest --collect-only; pytest")):
            report = self._lint(workflow(trigger, script))
            self.assertNotIn("community.ci",
                             self.checks(report),
                             trigger + " " + script)
        # Block form of the manual-only trigger.
        report = self._lint(lambda root: (
            root / ".github/workflows/ci.yml").write_text(
            "name: CI\non:\n  workflow_dispatch:\njobs:\n"
            "  test:\n    runs-on: ubuntu-latest\n"
            "    steps:\n      - run: pytest\n"))
        self.assertIn("community.ci", self.checks(report))


class TestRound70AltTextAndEchoCi(unittest.TestCase):
    def checks(self, report):
        return {f.check for f in report.findings}

    def _lint(self, mutate=None, readme=None):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_repo(tmp, readme=readme) \
                if readme else make_repo(tmp)
            if mutate:
                mutate(root)
            return lint(root, metadata=GOOD_META, today=TODAY)

    def test_alt_text_and_label_claims_flag(self):
        # Alt text claiming tests/coverage over a static
        # python badge, and static badges hiding the claim
        # in the label or a checkmark, scored 99/100 beside
        # a real CI badge.
        for extra in (
                "![tests passing](https://img.shields.io/"
                "badge/python-3.12-blue)",
                "![coverage 100%](https://img.shields.io/"
                "badge/python-3.12-blue)",
                '<img alt="tests passing" src="https://'
                'img.shields.io/badge/python-3.12-blue">',
                "![x](https://img.shields.io/badge/"
                "test%20results-passing-green)",
                "![x](https://img.shields.io/badge/"
                "coverage_100%25-brightgreen)",
                "![x](https://img.shields.io/badge/"
                "checks-%E2%9C%93-green)",
                "![x](https://img.shields.io/badge/"
                "tests-42%20passing-green)"):
            report = self._lint(
                readme=GOOD_README + "\n" + extra + "\n")
            self.assertIn("badges.ci", self.checks(report),
                          extra)
        for extra in (
                "![CI](https://img.shields.io/badge/"
                "python-3.12-blue)",
                "![tests](https://img.shields.io/badge/"
                "python-3.12-blue)",
                "![stars](https://img.shields.io/github/"
                "stars/acme/widget)"):
            report = self._lint(
                readme=GOOD_README + "\n" + extra + "\n")
            self.assertNotIn("badges.ci",
                             self.checks(report), extra)

    def test_reusable_only_and_echo_target_ci_is_not_ci(self):
        def workflow(script, trigger="[push]"):
            return lambda root: (
                root / ".github/workflows/ci.yml").write_text(
                "name: CI\non: " + trigger + "\njobs:\n"
                "  test:\n    runs-on: ubuntu-latest\n"
                "    steps:\n      - run: " + script + "\n")

        def with_file(script, name, content,
                      trigger="[push]"):
            def mutate(root):
                workflow(script, trigger)(root)
                (root / name).write_text(content)
            return mutate

        for mutate in (
                workflow("pytest", "workflow_call"),
                with_file("make test", "Makefile",
                          "test:\n\techo ok\n"),
                with_file("make test", "Makefile",
                          "test:\n\t-pytest\n"),
                with_file("npm test", "package.json",
                          '{"scripts": {"test": "echo ok"}}'),
                with_file("npm run test", "package.json",
                          '{"scripts": '
                          '{"test": "jest || true"}}')):
            report = self._lint(mutate)
            self.assertIn("community.ci",
                          self.checks(report))
        for mutate in (
                workflow("pytest", "[push, workflow_call]"),
                with_file("make test", "Makefile",
                          "test:\n\tpytest\n"),
                with_file("make test", "Makefile",
                          "build:\n\tpytest\n"),
                with_file("npm test", "package.json",
                          '{"scripts": {"test": "jest"}}'),
                with_file("make test; pytest", "Makefile",
                          "test:\n\techo ok\n")):
            report = self._lint(mutate)
            self.assertNotIn("community.ci",
                             self.checks(report))


class TestRound71NeverRunsCi(unittest.TestCase):
    def checks(self, report):
        return {f.check for f in report.findings}

    def _lint(self, mutate=None, readme=None):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_repo(tmp, readme=readme) \
                if readme else make_repo(tmp)
            if mutate:
                mutate(root)
            return lint(root, metadata=GOOD_META, today=TODAY)

    def _workflow(self, script, trigger="[push]",
                  extra_job=""):
        def mutate(root):
            (root / ".github/workflows/ci.yml").write_text(
                "name: CI\non: " + trigger + "\njobs:\n"
                "  test:\n" + extra_job
                + "    runs-on: ubuntu-latest\n"
                "    steps:\n      - run: " + script + "\n")
        return mutate

    def test_script_theatre_does_not_count_as_ci(self):
        # Exit-first, if-without-a-failing-branch,
        # backgrounded, colon-argument, exec-noop,
        # one-line set +e and version-only scripts all
        # scored 99/100: the step cannot go red however
        # broken the code is.
        for script in (
                "exit 0; pytest",
                "|\n          exit 0\n          pytest",
                "if pytest; then echo ok; fi",
                "if pytest; then echo ok; else echo bad; fi",
                "|\n          if pytest; then\n"
                "            echo ok\n          fi",
                "pytest & echo done",
                "pytest &",
                "pytest & wait",
                ": pytest",
                "true pytest",
                "exec echo hi",
                "set +e; pytest; echo done",
                "node --version",
                "python --version",
                "command -v pytest",
                "which pytest"):
            report = self._lint(self._workflow(script))
            self.assertIn("community.ci",
                          self.checks(report), script)
        for script in (
                "pytest",
                "pytest; exit 0",
                "pytest && echo ok",
                "echo ok && pytest",
                "true && pytest",
                "pytest & wait $!",
                "if pytest; then echo ok; else exit 1; fi"):
            report = self._lint(self._workflow(script))
            self.assertNotIn("community.ci",
                             self.checks(report), script)

    def test_never_firing_triggers_and_empty_matrix(self):
        # Tags-only pushes gate no change, a paths filter
        # naming files the checkout does not hold never
        # fires, and an empty matrix spawns no job; each
        # scored 99/100 beside a green badge.
        for mutate in (
                self._workflow(
                    "pytest",
                    "\n  push:\n    tags: ['v*']"),
                self._workflow(
                    "pytest", "{push: {tags: ['v*']}}"),
                self._workflow(
                    "pytest",
                    "\n  push:\n    paths: ['nope/**']"),
                self._workflow(
                    "pytest",
                    "\n  pull_request:\n"
                    "    paths:\n      - 'nope/**'"),
                self._workflow(
                    "pytest", extra_job=(
                        "    strategy:\n      matrix:\n"
                        "        python: []\n")),
                self._workflow(
                    "pytest", extra_job=(
                        "    strategy:\n      matrix:\n"
                        "        include: []\n")),
                self._workflow(
                    "pytest", extra_job=(
                        "    strategy:\n      matrix:\n"
                        "        python:\n"))):
            report = self._lint(mutate)
            self.assertIn("community.ci",
                          self.checks(report))
        for mutate in (
                self._workflow(
                    "pytest",
                    "\n  push:\n    tags: ['v*']\n"
                    "    branches: [main]"),
                self._workflow(
                    "pytest",
                    "\n  push:\n    tags: ['v*']\n"
                    "  pull_request:"),
                self._workflow(
                    "pytest",
                    "\n  push:\n    paths: ['docs/**']"),
                self._workflow(
                    "pytest", extra_job=(
                        "    strategy:\n      matrix:\n"
                        "        python: ['3.12']\n"))):
            report = self._lint(mutate)
            self.assertNotIn("community.ci",
                             self.checks(report))

    def test_versioned_licence_claims_and_install_name(self):
        # Versioned licence claims scored as agreeing
        # with an MIT LICENSE file, and an install
        # command naming another package scored as a
        # tidy shopfront.
        for claim in (
                "GPL-3.0 licensed.", "Apache-2.0 licensed.",
                "GPLv3 licensed.", "BSD-3-Clause licensed.",
                "License: GPL-3.0",
                "Released under the GPLv3."):
            report = self._lint(readme=GOOD_README.replace(
                "MIT licensed.", claim))
            self.assertIn("licence.mismatch",
                          self.checks(report), claim)
        report = self._lint(readme=GOOD_README)
        self.assertNotIn("licence.mismatch",
                         self.checks(report))

        def named(root):
            (root / "pyproject.toml").write_text(
                '[project]\nname = "widget"\n'
                'version = "1.2.3"\n'
                'description = "Tidy tables"\n')
        report = self._lint(
            named, readme=GOOD_README.replace(
                "pip install widget",
                "pip install other-pkg"))
        self.assertIn("readme.install-name",
                      self.checks(report))
        for install in ("pip install widget",
                        "pip install widget[extra]",
                        "pip install -r requirements.txt"):
            report = self._lint(
                named, readme=GOOD_README.replace(
                    "pip install widget", install))
            self.assertNotIn("readme.install-name",
                             self.checks(report), install)


class TestRound72NeverRunsCi(unittest.TestCase):
    def checks(self, report):
        return {f.check for f in report.findings}

    def _lint(self, mutate=None, readme=None):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_repo(tmp, readme=readme) \
                if readme else make_repo(tmp)
            if mutate:
                mutate(root)
            return lint(root, metadata=GOOD_META, today=TODAY)

    def _workflow(self, text):
        def mutate(root):
            (root / ".github/workflows/ci.yml").write_text(
                text)
        return mutate

    def test_list_only_and_exclude_all_and_broken_needs(self):
        # Listing tests runs zero of them, a matrix whose
        # exclude removes every combination spawns no
        # job, and a needs naming no job (or a cycle) is
        # rejected outright; each scored 99/100.
        base = ("name: CI\non: [push]\njobs:\n  test:\n"
                "    runs-on: ubuntu-latest\n"
                "    steps:\n      - run: %s\n")
        for script in ("jest --listTests",
                       "go test -list .",
                       "cargo test -- --list",
                       "dotnet test --list-tests",
                       "phpunit --list-tests"):
            report = self._lint(
                self._workflow(base % script))
            self.assertIn("community.ci",
                          self.checks(report), script)
        matrix = (
            "name: CI\non: [push]\njobs:\n  test:\n"
            "    runs-on: ubuntu-latest\n"
            "    strategy:\n      matrix:\n"
            "        python: ['3.12']\n"
            "        exclude:\n"
            "          - python: '3.12'\n"
            "    steps:\n      - run: pytest\n")
        report = self._lint(self._workflow(matrix))
        self.assertIn("community.ci", self.checks(report))
        partial = matrix.replace(
            "python: ['3.12']", "python: ['3.11', '3.12']")
        report = self._lint(self._workflow(partial))
        self.assertNotIn("community.ci",
                         self.checks(report))
        included = matrix.replace(
            "    steps:",
            "        include:\n"
            "          - python: '3.13'\n    steps:")
        report = self._lint(self._workflow(included))
        self.assertNotIn("community.ci",
                         self.checks(report))
        for text in (
                base.replace("  test:\n",
                             "  test:\n    needs: nope\n")
                % "pytest",
                "name: CI\non: [push]\njobs:\n"
                "  a:\n    needs: b\n"
                "    runs-on: ubuntu-latest\n"
                "    steps:\n      - run: pytest\n"
                "  b:\n    needs: [a]\n"
                "    runs-on: ubuntu-latest\n"
                "    steps:\n      - run: pytest\n"):
            report = self._lint(self._workflow(text))
            self.assertIn("community.ci",
                          self.checks(report))
        valid = (
            "name: CI\non: [push]\njobs:\n"
            "  build:\n    runs-on: ubuntu-latest\n"
            "    steps:\n      - run: pytest\n"
            "  test:\n    needs: build\n"
            "    runs-on: ubuntu-latest\n"
            "    steps:\n      - run: pytest\n")
        report = self._lint(self._workflow(valid))
        self.assertNotIn("community.ci",
                         self.checks(report))

    def test_dual_licence_claim_needs_both_files(self):
        # "Dual-licensed under MIT or Apache-2.0" over a
        # lone MIT file read as agreeing: only the first
        # claim was ever read.
        readme = GOOD_README.replace(
            "MIT licensed.",
            "Dual-licensed under MIT or Apache-2.0.")
        report = self._lint(readme=readme)
        self.assertIn("licence.mismatch",
                      self.checks(report))

        def both(root):
            (root / "LICENSE-APACHE").write_text(
                "Apache License\nVersion 2.0, "
                "January 2004\n")
        report = self._lint(both, readme=readme)
        self.assertNotIn("licence.mismatch",
                         self.checks(report))

class TestRound73GatingTriggers(unittest.TestCase):
    def checks(self, report):
        return {f.check for f in report.findings}

    def _lint(self, text):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_repo(tmp)
            (root / ".github/workflows/ci.yml").write_text(text)
            return lint(root, metadata=GOOD_META, today=TODAY)

    def test_non_gating_events_are_not_ci(self):
        # "on: [issues]" and friends counted as CI
        # present: the badge never moves on a push.
        # A pull_request filtered to closed/labeled
        # carries no new code either.
        base = ("name: CI\n%s\njobs:\n  test:\n"
                "    runs-on: ubuntu-latest\n"
                "    steps:\n      - run: pytest\n")
        for trigger in (
                "on: [issues]", "on: [release]",
                "on: [watch]", "on: [fork]",
                "on: [deployment_status]",
                "on:\n  issues:\n    types: [opened]",
                "on:\n  pull_request:\n"
                "    types: [closed]",
                "on:\n  pull_request:\n"
                "    types:\n      - labeled",
                "on: {pull_request: {types: [closed]}}"):
            report = self._lint(base % trigger)
            self.assertIn("community.ci",
                          self.checks(report), trigger)
        for trigger in (
                "on: [push]", "on: [merge_group]",
                "on: [push, issues]",
                "on:\n  pull_request:\n"
                "    types: [opened, synchronize]",
                "on:\n  pull_request:\n"
                "    types:\n      - opened",
                "on:\n  issues:\n  push:"):
            report = self._lint(base % trigger)
            self.assertNotIn("community.ci",
                             self.checks(report), trigger)

    def test_expression_continue_on_error_is_not_ci(self):
        # "continue-on-error: ${{ true }}" counted as
        # CI that can fail, job and step forms alike.
        for text in (
                "name: CI\non: [push]\njobs:\n  test:\n"
                "    continue-on-error: ${{ true }}\n"
                "    runs-on: ubuntu-latest\n"
                "    steps:\n      - run: pytest\n",
                "name: CI\non: [push]\njobs:\n  test:\n"
                "    runs-on: ubuntu-latest\n"
                "    steps:\n      - run: pytest\n"
                "        continue-on-error: ${{true}}\n",
                "name: CI\non: [push]\njobs:\n  test:\n"
                "    continue-on-error: 'true'\n"
                "    runs-on: ubuntu-latest\n"
                "    steps:\n      - run: pytest\n"):
            report = self._lint(text)
            self.assertIn("community.ci",
                          self.checks(report), text)

    def test_masked_scripts_are_not_ci(self):
        # An ERR/EXIT trap exiting 0, a subshell that
        # exits before the tests and a shell wrapper
        # guarding them all counted as CI that can fail.
        base = ("name: CI\non: [push]\njobs:\n  test:\n"
                "    runs-on: ubuntu-latest\n"
                "    steps:\n      - run: %s\n")
        for script in (
                "trap 'exit 0' ERR; pytest",
                "trap 'exit 0' EXIT; pytest",
                "(exit 0; pytest)",
                "(pytest || true)",
                "bash -c 'pytest || true'",
                "sh -c 'pytest || true'"):
            report = self._lint(base % script)
            self.assertIn("community.ci",
                          self.checks(report), script)
        for script in (
                "pytest",
                "(pytest)",
                "bash -c 'pytest'",
                "trap 'exit 0' ERR; trap - ERR; pytest"):
            report = self._lint(base % script)
            self.assertNotIn("community.ci",
                             self.checks(report), script)


class TestRound74NegationFiltersAndSetupJobs(unittest.TestCase):
    def checks(self, report):
        return {f.check for f in report.findings}

    def _lint(self, text=None, licence=None):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_repo(
                tmp, licence=MIT if licence is None else licence)
            if text is not None:
                (root / ".github/workflows/ci.yml").write_text(text)
            return lint(root, metadata=GOOD_META, today=TODAY)

    def test_negation_only_filters_are_not_ci(self):
        # A filter with no surviving positive pattern
        # never fires, however real the steps look.
        job = ("jobs:\n  test:\n"
               "    runs-on: ubuntu-latest\n"
               "    steps:\n      - run: pytest\n")
        for trigger in (
                "on:\n  push:\n    branches: ['!main']\n",
                "on:\n  push:\n    branches:\n"
                "      - '!main'\n",
                "on:\n  push:\n    paths: ['!docs/**']\n",
                "on:\n  push:\n"
                "    branches: ['main', '!main']\n",
                "on: {push: {branches: ['!main']}}\n"):
            report = self._lint("name: CI\n" + trigger + job)
            self.assertIn("community.ci",
                          self.checks(report), trigger)
        for trigger in (
                "on:\n  push:\n"
                "    branches: ['*', '!main']\n",
                "on:\n  push:\n"
                "    paths: ['**', '!docs/**']\n",
                "on:\n  push:\n    branches: ['!main']\n"
                "  pull_request:\n"):
            report = self._lint("name: CI\n" + trigger + job)
            self.assertNotIn("community.ci",
                             self.checks(report), trigger)

    def test_setup_only_jobs_are_not_ci(self):
        # Checkout plus a toolchain install, or a cache
        # restore alone, tests nothing.
        base = ("name: CI\non: [push]\njobs:\n  test:\n"
                "    runs-on: ubuntu-latest\n"
                "    steps:\n%s")
        for steps in (
                "      - uses: actions/checkout@v4\n"
                "      - uses: actions/setup-python@v5\n",
                "      - uses: actions/cache@v4\n",
                "      - uses: docker/setup-buildx-action@v3\n"):
            report = self._lint(base % steps)
            self.assertIn("community.ci",
                          self.checks(report), steps)
        report = self._lint(
            base % ("      - uses: actions/setup-python@v5\n"
                    "      - run: pytest\n"))
        self.assertNotIn("community.ci", self.checks(report))

    def test_licence_contradiction_list_and_grant_forms(self):
        for licence in (
                MIT + "\nAll rights reserved. No use, "
                "copying or distribution is permitted "
                "without written permission.\n",
                "MIT License\n\nCopyright (c) 2026 Acme. "
                "All rights reserved. This software is "
                "proprietary; no licence is granted to "
                "use, copy or distribute it.\n"):
            report = self._lint(licence=licence)
            self.assertIn("licence.mismatch",
                          self.checks(report), licence)
        report = self._lint(licence=MIT)
        self.assertNotIn("licence.mismatch",
                         self.checks(report))


class TestRound75ShellAndRunsOn(unittest.TestCase):
    def checks(self, report):
        return {f.check for f in report.findings}

    def _lint(self, text):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_repo(tmp)
            (root / ".github/workflows/ci.yml").write_text(text)
            return lint(root, metadata=GOOD_META, today=TODAY)

    def _workflow(self, script="pytest", stepextra="",
                  jobextra="", topextra=""):
        return ("name: CI\non: [push]\n" + topextra
                + "jobs:\n  test:\n" + jobextra
                + "    runs-on: ubuntu-latest\n"
                "    steps:\n      - " + stepextra
                + "run: " + script + "\n")

    def test_noop_shell_is_not_ci(self):
        # A no-op custom shell never executes the script
        # and always exits 0, at step, job-defaults and
        # workflow-defaults level alike.
        for text in (
                self._workflow(
                    stepextra="shell: 'true {0}'\n        "),
                self._workflow(
                    stepextra="shell: ': {0}'\n        "),
                self._workflow(
                    stepextra="shell: 'echo {0}'\n        "),
                self._workflow(
                    stepextra="shell: 'cat {0}'\n        "),
                self._workflow(
                    jobextra="    defaults:\n      run:\n"
                    "        shell: 'true {0}'\n"),
                self._workflow(
                    topextra="defaults:\n  run:\n"
                    "    shell: 'true {0}'\n")):
            report = self._lint(text)
            self.assertIn("community.ci",
                          self.checks(report), text)
        # A step shell overrides the defaults, and the
        # default bash -eo pipefail still counts.
        report = self._lint(self._workflow(
            jobextra="    defaults:\n      run:\n"
            "        shell: 'true {0}'\n",
            stepextra="shell: bash\n        "))
        self.assertNotIn("community.ci", self.checks(report))
        report = self._lint(self._workflow())
        self.assertNotIn("community.ci", self.checks(report))

    def test_plain_shell_drops_errexit_and_pipefail(self):
        # "bash {0}" drops the -eo pipefail GitHub adds
        # by default, and sh never had pipefail: a
        # trailing exit 0 and a pipe into tee mask the
        # failure again.
        for text in (
                self._workflow(
                    "pytest; exit 0",
                    stepextra="shell: 'bash {0}'\n        "),
                self._workflow(
                    "pytest | tee log.txt",
                    stepextra="shell: sh\n        "),
                self._workflow(
                    "pytest | tee log.txt",
                    stepextra="shell: 'bash -e {0}'\n        ")):
            report = self._lint(text)
            self.assertIn("community.ci",
                          self.checks(report), text)
        for text in (
                self._workflow(
                    "pytest; exit 0",
                    stepextra="shell: 'bash -e {0}'\n        "),
                self._workflow(
                    "pytest | tee log.txt",
                    stepextra="shell: 'bash -o pipefail {0}'\n"
                    "        "),
                self._workflow("pytest; exit 0"),
                self._workflow("pytest | tee log.txt")):
            report = self._lint(text)
            self.assertNotIn("community.ci",
                             self.checks(report), text)

    def test_empty_and_block_runs_on(self):
        # An empty runs-on is rejected like a missing
        # one; the block label list and group forms are
        # real runners and were called theatre.
        for runs_on in ("    runs-on: []\n",
                        "    runs-on: ''\n",
                        "    runs-on: {}\n"):
            text = ("name: CI\non: [push]\njobs:\n  test:\n"
                    + runs_on
                    + "    steps:\n      - run: pytest\n")
            report = self._lint(text)
            self.assertIn("community.ci",
                          self.checks(report), text)
        for runs_on in ("    runs-on:\n"
                        "      - self-hosted\n"
                        "      - linux\n",
                        "    runs-on:\n"
                        "      group: my-group\n",
                        "    runs-on: [self-hosted, linux]\n"):
            text = ("name: CI\non: [push]\njobs:\n  test:\n"
                    + runs_on
                    + "    steps:\n      - run: pytest\n")
            report = self._lint(text)
            self.assertNotIn("community.ci",
                             self.checks(report), text)



class TestRound76CiTheatre(unittest.TestCase):
    def checks(self, report):
        return {f.check for f in report.findings}

    def _lint(self, text=None, readme=None, licence=None,
              extra=None):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_repo(
                tmp,
                readme=GOOD_README if readme is None
                else readme,
                licence=MIT if licence is None else licence)
            if text is not None:
                (root / ".github/workflows/ci.yml"
                 ).write_text(text)
            if extra is not None:
                extra(root)
            return lint(root, metadata=GOOD_META,
                        today=TODAY)

    def _workflow(self, script="pytest", stepextra="",
                  jobextra="", topextra=""):
        return ("name: CI\non: [push]\n" + topextra
                + "jobs:\n  test:\n" + jobextra
                + "    runs-on: ubuntu-latest\n"
                "    steps:\n      - " + stepextra
                + "run: " + script + "\n")

    def test_constant_off_and_failure_only_steps(self):
        # A constant-false if:, a failure()-only test
        # step and a constant-true continue-on-error are
        # the literal switches spelled with operators;
        # each counted as CI that can fail.
        for text in (
                self._workflow(
                    jobextra="    if: ${{ !true }}\n"),
                self._workflow(
                    jobextra="    if: ${{ 1 == 0 }}\n"),
                self._workflow(
                    jobextra="    if: failure()\n"),
                self._workflow(
                    stepextra="if: failure()\n        "),
                self._workflow(
                    stepextra="if: cancelled()\n        "),
                self._workflow(
                    jobextra="    continue-on-error: "
                    "${{ !false }}\n"),
                self._workflow(
                    stepextra="continue-on-error: "
                    "${{ 1 == 1 }}\n        ")):
            report = self._lint(text)
            self.assertIn("community.ci",
                          self.checks(report), text)
        for text in (
                self._workflow(
                    jobextra="    if: github.event_name "
                    "== 'push'\n"),
                self._workflow(
                    stepextra="if: success()\n        "),
                self._workflow(
                    jobextra="    continue-on-error: "
                    "${{ false }}\n")):
            report = self._lint(text)
            self.assertNotIn("community.ci",
                             self.checks(report), text)

    def test_collect_only_env_and_dry_run_scripts(self):
        # PYTEST_ADDOPTS=--collect-only at any level, a
        # make dry run, a go test matching nothing, a
        # pytest setup plan and an uncalled function all
        # run zero tests beside a green badge.
        for text in (
                self._workflow(
                    topextra="env:\n  PYTEST_ADDOPTS: "
                    "--collect-only\n"),
                self._workflow(
                    jobextra="    env:\n      "
                    "PYTEST_ADDOPTS: --collect-only\n"),
                self._workflow(
                    stepextra="env:\n          "
                    "PYTEST_ADDOPTS: --collect-only\n"
                    "        "),
                self._workflow("make -n test"),
                self._workflow("make --dry-run test"),
                self._workflow("go test -run '^$' ./..."),
                self._workflow("go test -exec true ./..."),
                self._workflow("pytest --setup-plan"),
                self._workflow("jest --showConfig"),
                self._workflow(
                    "PYTEST_ADDOPTS=--collect-only pytest"),
                self._workflow(
                    "run_tests() { pytest; }; echo ok")):
            report = self._lint(text)
            self.assertIn("community.ci",
                          self.checks(report), text)
        for script in ("make -j4 test", "make lint",
                       "go test ./...",
                       "pytest -o addopts=-q"):
            report = self._lint(self._workflow(script))
            self.assertNotIn("community.ci",
                             self.checks(report), script)

    def test_reusable_and_local_action_targets(self):
        # A reusable call to a workflow with no
        # workflow_call trigger is rejected by GitHub,
        # and a local composite action that only echoes
        # is theatre one file away.
        call = ("name: CI\non: [push]\njobs:\n  test:\n"
                "    uses: ./.github/workflows/reuse.yml\n")

        def reuse(body):
            def extra(root):
                (root / ".github/workflows/reuse.yml"
                 ).write_text(body)
            return extra

        report = self._lint(call, extra=reuse(
            "name: R\non: [workflow_dispatch]\n"
            "jobs:\n  x:\n"
            "    runs-on: ubuntu-latest\n"
            "    steps:\n      - run: pytest\n"))
        self.assertIn("community.ci", self.checks(report))
        report = self._lint(call, extra=reuse(
            "name: R\non:\n  workflow_call:\njobs:\n"
            "  x:\n    runs-on: ubuntu-latest\n"
            "    steps:\n      - run: echo ok\n"))
        self.assertIn("community.ci", self.checks(report))
        report = self._lint(call, extra=reuse(
            "name: R\non:\n  workflow_call:\njobs:\n"
            "  x:\n    runs-on: ubuntu-latest\n"
            "    steps:\n      - run: pytest\n"))
        self.assertNotIn("community.ci",
                         self.checks(report))

        def local(body):
            def extra(root):
                action = root / ".github/actions/test"
                action.mkdir(parents=True)
                (action / "action.yml").write_text(body)
            return extra

        text = self._workflow().replace(
            "      - run: pytest\n",
            "      - uses: ./.github/actions/test\n")
        report = self._lint(text, extra=local(
            "name: t\nruns:\n  using: composite\n"
            "  steps:\n    - run: echo ok\n"
            "      shell: bash\n"))
        self.assertIn("community.ci", self.checks(report))
        report = self._lint(text, extra=local(
            "name: t\nruns:\n  using: composite\n"
            "  steps:\n    - run: pytest\n"
            "      shell: bash\n"))
        self.assertNotIn("community.ci",
                         self.checks(report))

    def test_badge_licence_and_unsafe_spoofs(self):
        # A badgen/shields metric badge for another
        # repo, a static status/health/quality claim, an
        # SPDX expression with a proprietary half, a
        # not-open-source restriction under an MIT title
        # and credential files beside .env all passed.
        for badge in (
                "![stars](https://badgen.net/github/"
                "stars/other/proj)",
                "![license](https://badgen.net/github/"
                "license/other/proj)",
                "![contributors](https://img.shields.io/"
                "github/contributors/other/proj)"):
            report = self._lint(
                readme=GOOD_README + "\n" + badge + "\n")
            self.assertIn("badges.repo",
                          self.checks(report), badge)
        for badge in (
                "![status](https://img.shields.io/badge/"
                "status-passing-green)",
                "![health](https://img.shields.io/badge/"
                "health-passing-green)",
                "![quality](https://img.shields.io/badge/"
                "quality-A+-green)",
                "![tests](https://img.shields.io/badge/"
                "tests-100%25_passing-green)"):
            report = self._lint(
                readme=GOOD_README + "\n" + badge + "\n")
            self.assertIn("badges.ci",
                          self.checks(report), badge)
        report = self._lint(licence=(
            "SPDX-License-Identifier: MIT AND "
            "LicenseRef-Proprietary\n"))
        self.assertIn("licence.recognised",
                      self.checks(report))
        report = self._lint(licence=(
            MIT + "\nThis software is not open source. "
            "You must obtain written permission before "
            "any use.\n"))
        self.assertIn("licence.mismatch",
                      self.checks(report))
        for link in ("[setup](.dev.vars)",
                     "[key](key.properties)",
                     "[creds](.config/git/credentials)",
                     "[x](jscript:alert(1))",
                     "[x](https://trib.al/abc)"):
            report = self._lint(
                readme=GOOD_README + "\n" + link + "\n")
            self.assertIn("readme.unsafe-links",
                          self.checks(report), link)


class TestRound77Shopfront(unittest.TestCase):
    def checks(self, report):
        return {f.check for f in report.findings}

    def lint_workflow(self, workflow):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_repo(tmp)
            (root / ".github/workflows/ci.yml").write_text(
                workflow)
            return lint(root, metadata=GOOD_META,
                        today=TODAY)

    def test_flow_env_and_env_override_precedence(self):
        # Flow env counted as CI at every level, and a
        # nearer override back to a real run was ignored.
        base = ("name: CI\non: [push]\njobs:\n  test:\n"
                "    runs-on: ubuntu-latest\n")
        for workflow in (
                base + "    env: {PYTEST_ADDOPTS: "
                "'--collect-only'}\n    steps:\n"
                "      - run: pytest\n",
                base + "    steps:\n      - run: pytest\n"
                "        env: {PYTEST_ADDOPTS: "
                "'--collect-only'}\n",
                "name: CI\non: [push]\n"
                "env: {PYTEST_ADDOPTS: '--collect-only'}\n"
                "jobs:\n  test:\n"
                "    runs-on: ubuntu-latest\n"
                "    steps:\n      - run: pytest\n"):
            self.assertIn(
                "community.ci",
                self.checks(self.lint_workflow(workflow)),
                workflow)
        for workflow in (
                "name: CI\non: [push]\nenv:\n"
                "  PYTEST_ADDOPTS: --collect-only\n"
                "jobs:\n  test:\n"
                "    runs-on: ubuntu-latest\n"
                "    steps:\n      - run: pytest\n"
                "        env: {PYTEST_ADDOPTS: ''}\n",
                base + "    env:\n"
                "      PYTEST_ADDOPTS: --collect-only\n"
                "    steps:\n      - run: pytest\n"
                "        env:\n"
                "          PYTEST_ADDOPTS: --tb=short\n"):
            self.assertNotIn(
                "community.ci",
                self.checks(self.lint_workflow(workflow)),
                workflow)

    def test_zero_test_selectors_and_constant_off(self):
        base = ("name: CI\non: [push]\njobs:\n  test:\n"
                "    runs-on: ubuntu-latest\n"
                "    steps:\n")
        for step in ("      - run: pytest -k 'not test'\n",
                     "      - run: jest "
                     "--testNamePattern='^$'\n",
                     "      - run: vitest run -t '^$'\n",
                     "      - run: pytest\n"
                     "        if: ${{ always() && false }}\n",
                     "      - run: pytest\n"
                     "        if: ${{ failure() || false }}\n"):
            self.assertIn(
                "community.ci",
                self.checks(self.lint_workflow(base + step)),
                step)
        self.assertNotIn(
            "community.ci",
            self.checks(self.lint_workflow(
                base + "      - run: pytest -k test_login\n")))

    def test_readme_secrets_and_handlers(self):
        # A pasted credential, private-key block and
        # inline handler scored as a tidy shopfront.
        for extra in ("Token: ghp_" + "a" * 36,
                      "AKIA" + "A" * 16,
                      "-----BEGIN RSA PRIVATE KEY-----",
                      "password: hunter2secret",
                      # Stripe secret/restricted keys, a
                      # webhook signing secret and webhook
                      # URLs pasted as plain text scored as
                      # a tidy shopfront beside ghp_.
                      "sk_live_" + "a1" * 16,
                      "rk_test_" + "b2" * 16,
                      "whsec_" + "c3" * 16,
                      "https://hooks.slack.com/services/"
                      "T123ABC456/B123ABC456/"
                      "abcdefghijklmnopqrstuvwx",
                      "https://discord.com/api/webhooks/"
                      "123456789/abcdefghijklmnopqrstuvwxyz"
                      "0123456789",
                      "```\nAPI_KEY=hunter2secret\n```"):
            with tempfile.TemporaryDirectory() as tmp:
                root = make_repo(
                    tmp, readme=GOOD_README + "\n" + extra)
                report = lint(root, metadata=GOOD_META,
                              today=TODAY)
                self.assertIn("readme.secrets",
                              self.checks(report), extra)
                for finding in report.findings:
                    self.assertNotIn("hunter2secret",
                                     finding.message)
        for extra in ("API_KEY=your-api-key-here",
                      "password: changeme123",
                      # A publishable key is not a secret,
                      # and the documented webhook example
                      # is a placeholder.
                      "pk_live_" + "a1" * 16,
                      "https://hooks.slack.com/services/"
                      "T00000000/B00000000/"
                      "XXXXXXXXXXXXXXXXXXXXXXXX",
                      "token: example-token-123456"):
            with tempfile.TemporaryDirectory() as tmp:
                root = make_repo(
                    tmp, readme=GOOD_README + "\n" + extra)
                self.assertNotIn(
                    "readme.secrets",
                    self.checks(lint(
                        root, metadata=GOOD_META,
                        today=TODAY)), extra)
        with tempfile.TemporaryDirectory() as tmp:
            root = make_repo(
                tmp, readme=GOOD_README
                + '\n<svg onload="alert(1)"></svg>\n')
            self.assertIn(
                "readme.unsafe-links",
                self.checks(lint(root, metadata=GOOD_META,
                                 today=TODAY)))

    def test_unsafe_link_not_also_broken_and_holder(self):
        # An unsafe target was double-charged as a
        # missing local file; TODO holders passed.
        with tempfile.TemporaryDirectory() as tmp:
            root = make_repo(
                tmp, readme=GOOD_README
                + '\n<a href="&#106;avascript:alert(1)">'
                "x</a>\n")
            checks = self.checks(lint(
                root, metadata=GOOD_META, today=TODAY))
            self.assertIn("readme.unsafe-links", checks)
            self.assertNotIn("readme.local-links", checks)
        for holder in ("TODO", "XXX", "[year]"):
            with tempfile.TemporaryDirectory() as tmp:
                root = make_repo(
                    tmp, licence=MIT.replace(
                        "2026 Acme", f"2026 {holder}"))
                self.assertIn(
                    "licence.holder",
                    self.checks(lint(
                        root, metadata=GOOD_META,
                        today=TODAY)), holder)


class TestFlowJobsAndLoopBodies(unittest.TestCase):
    def checks(self, report):
        return {f.check for f in report.findings}

    def _lint(self, text):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_repo(tmp)
            (root / ".github/workflows/ci.yml").write_text(text)
            return lint(root, metadata=GOOD_META, today=TODAY)

    def test_flow_spellings_of_a_real_job_count(self):
        for text in (
                "name: CI\non: [push]\njobs: {test: "
                "{runs-on: ubuntu-latest, steps: "
                "[{run: pytest}]}}\n",
                "name: CI\non: [push]\njobs:\n  test: "
                "{runs-on: ubuntu-latest, steps: "
                "[{run: pytest}]}\n",
                "name: CI\non: [push]\njobs:\n  test:\n"
                "    runs-on: ubuntu-latest\n"
                "    steps: [{run: pytest}]\n",
                "name: CI\non: [push]\njobs:\n  test:\n"
                "    runs-on: ubuntu-latest\n"
                "    steps:\n      - {run: pytest}\n"):
            self.assertNotIn(
                "community.ci",
                self.checks(self._lint(text)), text)

    def test_flow_theatre_still_does_not_count(self):
        for text in (
                "name: CI\non: [push]\njobs: {test: "
                "{runs-on: ubuntu-latest, steps: "
                "[{run: 'true'}]}}\n",
                "name: CI\non: [push]\njobs: {test: "
                "{steps: [{run: pytest}]}}\n",
                "name: CI\non: [push]\njobs: {test: "
                "{if: false, runs-on: ubuntu-latest, "
                "steps: [{run: pytest}]}}\n"):
            self.assertIn(
                "community.ci",
                self.checks(self._lint(text)), text)

    def test_loop_condition_body_cannot_fail(self):
        base = ("name: CI\non: [push]\njobs:\n  test:\n"
                "    runs-on: ubuntu-latest\n"
                "    steps:\n      - run: %s\n")
        for script in ("until pytest; do break; done",
                       "while pytest; do echo ok; done",
                       "for i in 1; do echo ok; done"):
            self.assertIn(
                "community.ci",
                self.checks(self._lint(base % script)),
                script)
        self.assertNotIn(
            "community.ci",
            self.checks(self._lint(
                base % "while true; do pytest; break; done")))


    def test_flow_trigger_filters_never_fire(self):
        job = ("jobs:\n  test:\n"
               "    runs-on: ubuntu-latest\n"
               "    steps:\n      - run: pytest\n")
        for trigger in (
                "on: {push: {branches-ignore: ['**']}}\n",
                "on: {push: {paths-ignore: ['**']}}\n",
                "on: {push: {branches: []}}\n",
                "on: {push: {branches-ignore: ['**']}, "
                "pull_request: {types: [closed]}}\n",
                "on: {\n  workflow_dispatch: {}\n}\n"):
            self.assertIn(
                "community.ci",
                self.checks(self._lint(trigger + job)),
                trigger)
        for trigger in (
                "on: {push: {branches-ignore: [main]}}\n",
                "on: {push: {branches: [main], "
                "tags-ignore: ['**']}}\n",
                "on: {push: {branches-ignore: ['**']}, "
                "pull_request: {types: [opened]}}\n",
                "on: {\n  push: {branches: [main]}\n}\n"):
            self.assertNotIn(
                "community.ci",
                self.checks(self._lint(trigger + job)),
                trigger)

    def test_negated_licence_marker_is_not_the_licence(self):
        # A marker named only to deny it read as that
        # licence and passed every licence check.
        for licence in (
                "This is NOT the MIT License. "
                "All rights reserved. Proprietary software.\n",
                "Formerly released under the MIT License; "
                "now proprietary, all rights reserved.\n",
                "MIT License no longer applies. "
                "All rights reserved.\n",
                "The MIT License has been revoked.\n"):
            with tempfile.TemporaryDirectory() as tmp:
                make_repo(tmp, licence=licence)
                report = lint(tmp, today=TODAY)
                self.assertIn(
                    "licence.recognised",
                    {finding.check
                     for finding in report.findings},
                    licence)
        # The replacement licence in a relicensing note,
        # and a plain grant, still count.
        for licence in (
                "Formerly MIT License, now Apache License.\n",
                MIT):
            with tempfile.TemporaryDirectory() as tmp:
                make_repo(tmp, licence=licence)
                report = lint(tmp, today=TODAY)
                self.assertNotIn(
                    "licence.recognised",
                    {finding.check
                     for finding in report.findings},
                    licence)

    def test_british_licence_spelling_recognised(self):
        # "MIT Licence" and its kin read as unrecognised
        # beside their License twins, and "Not MIT License
        # but Apache License" read as neither because the
        # negation reached across the "but".
        for licence in (
                "MIT Licence\n",
                "Apache Licence 2.0\n",
                "GNU General Public Licence\n",
                "Mozilla Public Licence 2.0\n",
                "ISC Licence\n",
                "European Union Public Licence\n",
                "European Union Public License\n",
                "Not MIT License but Apache License\n",
                "Not MIT Licence but Apache Licence\n"):
            with tempfile.TemporaryDirectory() as tmp:
                make_repo(tmp, licence=licence)
                report = lint(tmp, today=TODAY)
                self.assertNotIn(
                    "licence.recognised",
                    {finding.check
                     for finding in report.findings},
                    licence)
        # A denied British spelling is still denied.
        with tempfile.TemporaryDirectory() as tmp:
            make_repo(
                tmp,
                licence="This is NOT the MIT Licence. "
                        "All rights reserved.\n")
            report = lint(tmp, today=TODAY)
            self.assertIn(
                "licence.recognised",
                {finding.check
                 for finding in report.findings})

    def test_short_licence_titles_recognised(self):
        # Short titles read as unrecognised beside the
        # long texts: "BSD 3-Clause", "X11 License",
        # "GPLv3", "Artistic License 2.0" (no "The"),
        # "PSF License", "zlib/libpng license",
        # "Creative Commons Zero", "BSD Zero Clause
        # License" and "CDDL".
        for licence in (
                "BSD 3-Clause\n",
                "BSD 2-Clause\n",
                "BSD Zero Clause License\n",
                "X11 License\n",
                "MIT/X11 License\n",
                "GPLv3\n",
                "LGPLv3\n",
                "Artistic License 2.0\n",
                "PSF License\n",
                "zlib/libpng license\n",
                "Creative Commons Zero\n",
                "CDDL\n",
                "Common Public License\n"):
            with tempfile.TemporaryDirectory() as tmp:
                make_repo(tmp, licence=licence)
                report = lint(tmp, today=TODAY)
                self.assertNotIn(
                    "licence.recognised",
                    {finding.check
                     for finding in report.findings},
                    licence)
        # A denied short title is still denied.
        for licence in (
                "Not the X11 License. "
                "All rights reserved.\n",):
            with tempfile.TemporaryDirectory() as tmp:
                make_repo(tmp, licence=licence)
                report = lint(tmp, today=TODAY)
                self.assertIn(
                    "licence.recognised",
                    {finding.check
                     for finding in report.findings},
                    licence)

    def test_bare_acronym_licence_titles_recognised(self):
        # Bare acronyms and spaced titles read as
        # unrecognised beside their versioned ids:
        # "GPL", "LGPL", "MPL 2.0", "Apache 2.0",
        # "BSD License", "CC BY 4.0", "MIT/X11" and
        # the NCSA/MS-RL/AFL/OSL/Python titles, while
        # "LGPLv2.1" read as GPL.
        from shopfront_linter.core import (
            _licence_recognised)

        self.assertEqual(
            _licence_recognised("LGPLv2.1\n"),
            ["LGPL (v2 short)"])
        self.assertEqual(
            _licence_recognised("LGPL License\n"),
            ["LGPL (license)"])
        for licence in (
                "Apache 2.0\n", "BSD License\n", "GPL\n",
                "LGPL\n", "AGPL\n", "MPL\n", "MPL 2.0\n",
                "EPL\n", "EUPL\n", "SSPL\n", "OFL\n",
                "UPL\n", "BSD\n", "CC BY 4.0\n",
                "CC-BY-SA 4.0\n", "MIT/X11\n",
                "NCSA License\n",
                "Microsoft Reciprocal License\n",
                "MS-RL\n", "Academic Free License 3.0\n",
                "AFL-3.0\n", "Open Software License 3.0\n",
                "OSL-3.0\n", "Python License 2.0\n",
                "PSF-2.0\n",
                "Lesser General Public License\n",
                "Affero General Public License\n",
                "BSD-1-Clause\n", "Apache-1.1\n"):
            with tempfile.TemporaryDirectory() as tmp:
                make_repo(tmp, licence=licence)
                report = lint(tmp, today=TODAY)
                self.assertNotIn(
                    "licence.recognised",
                    {finding.check
                     for finding in report.findings},
                    licence)
        for licence in (
                "This is NOT the GPL License. "
                "All rights reserved.\n",
                "Proprietary. All rights reserved.\n"):
            with tempfile.TemporaryDirectory() as tmp:
                make_repo(tmp, licence=licence)
                report = lint(tmp, today=TODAY)
                self.assertIn(
                    "licence.recognised",
                    {finding.check
                     for finding in report.findings},
                    licence)

    def test_versioned_ids_and_source_available_titles(self):
        # The versioned ids of licences already read by
        # full text or bare acronym read as
        # unrecognised: "SSPL-1.0", "Elastic-2.0",
        # "BUSL-1.1" and "Hippocratic-2.1" beside
        # "SSPL"/"Elastic License", and the short
        # source-available titles beside them.
        for licence in (
                "SSPL-1.0\n", "Elastic-2.0\n",
                "BUSL-1.1\n", "Hippocratic License\n",
                "Hippocratic-2.1\n", "CC0\n", "CC0 1.0\n",
                "ODbL-1.0\n", "Open Database License\n",
                "Zope Public License\n", "ZPL-2.1\n",
                "Apple Public Source License\n",
                "APSL-2.0\n",
                "LaTeX Project Public License\n",
                "LPPL-1.3c\n",
                "Cryptographic Autonomy License\n",
                "CAL-1.0\n", "Functional Source License\n",
                "FSL-1.1-MIT\n",
                "Redis Source Available License\n",
                "RSALv2\n",
                "PolyForm Noncommercial License 1.0.0\n",
                "OpenSSL License\n", "Expat License\n",
                "PHP License 3.01\n", "Ruby License\n",
                "IBM Public License\n", "FreeBSD License\n",
                "SPDX-License-Identifier: SSPL-1.0\n",
                "SPDX-License-Identifier: Elastic-2.0\n"):
            with tempfile.TemporaryDirectory() as tmp:
                make_repo(tmp, licence=licence)
                report = lint(tmp, today=TODAY)
                self.assertNotIn(
                    "licence.recognised",
                    {finding.check
                     for finding in report.findings},
                    licence)
        for licence in (
                "Not the Hippocratic License. "
                "All rights reserved.\n",
                "This is not the Open Database License.\n"):
            with tempfile.TemporaryDirectory() as tmp:
                make_repo(tmp, licence=licence)
                report = lint(tmp, today=TODAY)
                self.assertIn(
                    "licence.recognised",
                    {finding.check
                     for finding in report.findings},
                    licence)


class TestReadmeJwtAndCardSecrets(unittest.TestCase):
    def checks(self, report):
        return {f.check for f in report.findings}

    def test_jwt_and_card_in_readme_are_secrets(self):
        # A bare JWT and a Luhn-valid card number pasted
        # into the README scored as a tidy shopfront
        # beside the key shapes already read. The
        # documented examples stay documentation: the
        # jwt.io token, an unsigned alg=none token and
        # the payment test cards are not credentials to
        # rotate, and the finding never quotes the value.
        jwt = ("eyJhbGciOiJSUzI1NiIsInR5cCI6IkpXVCJ9"
               ".eyJzdWIiOiJ1c2VyLTk4NzY1Iiwic2NvcGUi"
               "OiJhZG1pbiJ9.abcDEF1234567890abcDEF"
               "1234567890abcDEF12")
        for extra in (jwt, "Bearer " + jwt,
                      "4532 0151 1283 0366",
                      "4532015112830366",
                      "4532-0151-1283-0366",
                      "5425 2334 3010 9903"):
            with tempfile.TemporaryDirectory() as tmp:
                root = make_repo(
                    tmp, readme=GOOD_README + "\n" + extra)
                report = lint(root, metadata=GOOD_META,
                              today=TODAY)
                self.assertIn("readme.secrets",
                              self.checks(report), extra)
                for finding in report.findings:
                    self.assertNotIn(jwt, finding.message)
                    self.assertNotIn("4532", finding.message)
        for extra in (
                # The jwt.io example and an unsigned token.
                "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9"
                ".eyJzdWIiOiIxMjM0NTY3ODkwIiwibmFtZSI6"
                "IkpvaG4gRG9lIiwiaWF0IjoxNTE2MjM5MDIyfQ"
                ".SflKxwRJSMeKKF2QT4fwpMeJf36POk6yJV_"
                "adQssw5c",
                "eyJhbGciOiJub25lIn0.eyJhZG1pbiI6dHJ1ZX0.",
                # Documented payment test cards.
                "4242 4242 4242 4242",
                "4111 1111 1111 1111",
                "3782 822463 10005",
                "3714 496353 98431",
                "6011 1111 1111 1117",
                "3530 1113 3330 0000",
                # Luhn-failing and non-card numbers.
                "4532 0151 1283 0367",
                "1234 5678 9012 3456",
                "Order 45320151128303660 shipped"):
            with tempfile.TemporaryDirectory() as tmp:
                root = make_repo(
                    tmp, readme=GOOD_README + "\n" + extra)
                self.assertNotIn(
                    "readme.secrets",
                    self.checks(lint(
                        root, metadata=GOOD_META,
                        today=TODAY)), extra)


class TestReadmeIbanSecret(unittest.TestCase):
    def checks(self, report):
        return {f.check for f in report.findings}

    def test_iban_in_readme_is_a_secret(self):
        # An IBAN pasted into the README scored as a
        # tidy shopfront beside the card number already
        # read. The documented example IBANs stay
        # documentation, a mod-97 failure stays prose,
        # and the finding never quotes the number.
        for extra in ("GB98 BARC 2003 1812 3456 78",
                      "GB98BARC20031812345678",
                      "gb98 barc 2003 1812 3456 78"):
            with tempfile.TemporaryDirectory() as tmp:
                root = make_repo(
                    tmp, readme=GOOD_README + "\n" + extra)
                report = lint(root, metadata=GOOD_META,
                              today=TODAY)
                self.assertIn("readme.secrets",
                              self.checks(report), extra)
                for finding in report.findings:
                    self.assertNotIn("GB98",
                                     finding.message)
                    self.assertNotIn("gb98",
                                     finding.message)
        for extra in ("GB29 NWBK 6016 1331 9268 19",
                      "DE89 3704 0044 0532 0130 00",
                      "GB98 BARC 2003 1812 3456 79",
                      "Order AB12 CD34 EF56 GH78 shipped"):
            with tempfile.TemporaryDirectory() as tmp:
                root = make_repo(
                    tmp, readme=GOOD_README + "\n" + extra)
                self.assertNotIn(
                    "readme.secrets",
                    self.checks(lint(
                        root, metadata=GOOD_META,
                        today=TODAY)), extra)


class TestReadmeEncryptedBlockSecrets(unittest.TestCase):
    def checks(self, report):
        return {f.check for f in report.findings}

    def test_encrypted_blocks_in_readme_are_secrets(self):
        # Encrypted blocks and bech32 secret keys have
        # no PRIVATE KEY wording and scored as a tidy
        # shopfront: an age identity or encrypted file,
        # a git-crypt key block, an OpenVPN static key,
        # an Ansible Vault header, a SOPS value, a
        # Nostr nsec and a WireGuard private or
        # preshared key. The public twins and a
        # placeholder stay clean, and the finding never
        # quotes the value.
        for extra in ("AGE-SECRET-KEY-1" + "Q" * 58,
                      "age-secret-key-1" + "q" * 58,
                      "AGE-PLUGIN-YUBIKEY-1" + "Q" * 58,
                      "-----BEGIN AGE ENCRYPTED FILE-----",
                      "-----BEGIN GITCRYPTKEY-----",
                      "-----BEGIN OpenVPN Static key "
                      "V1-----",
                      "$ANSIBLE_VAULT;1.1;AES256",
                      "ENC[AES256_GCM,data:abcDEF123,"
                      "iv:xyz,tag:abc,type:str]",
                      "nsec1" + "q" * 58,
                      "PrivateKey = " + "A" * 43 + "=",
                      "PresharedKey = " + "B" * 43 + "=",
                      "xprv" + "A" * 107,
                      "zprv" + "A" * 107,
                      "tprv" + "A" * 107):
            with tempfile.TemporaryDirectory() as tmp:
                root = make_repo(
                    tmp, readme=GOOD_README + "\n" + extra)
                report = lint(root, metadata=GOOD_META,
                              today=TODAY)
                self.assertIn("readme.secrets",
                              self.checks(report), extra)
                for finding in report.findings:
                    self.assertNotIn(extra[:20],
                                     finding.message)
        for extra in ("age1" + "q" * 58,
                      "npub1" + "q" * 58,
                      "PublicKey = " + "C" * 43 + "=",
                      "PrivateKey = <your-private-key>",
                      "xpub" + "A" * 107,
                      "zpub" + "A" * 107):
            with tempfile.TemporaryDirectory() as tmp:
                root = make_repo(
                    tmp, readme=GOOD_README + "\n" + extra)
                self.assertNotIn(
                    "readme.secrets",
                    self.checks(lint(
                        root, metadata=GOOD_META,
                        today=TODAY)), extra)

    def test_fifo_project_file_does_not_hang_the_lint(self):
        # A FIFO named pyproject.toml blocked the lint
        # forever on open; it is an unreadable project
        # file, reported like any other.
        import os

        if not hasattr(os, "mkfifo"):
            self.skipTest("no FIFO on this platform")
        with tempfile.TemporaryDirectory() as tmp:
            root = make_repo(tmp)
            (root / "pyproject.toml").unlink()
            os.mkfifo(root / "pyproject.toml")
            report = lint(root, metadata=GOOD_META,
                          today=TODAY)
            self.assertIn("metadata.project-files",
                          self.checks(report))

    def test_png_size_does_not_read_the_whole_file(self):
        # The header check held a huge preview whole in
        # memory to look at 33 bytes.
        from unittest import mock

        from shopfront_linter.core import _png_size

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "preview.png"
            path.write_bytes(png_bytes(1280, 640))
            with mock.patch.object(
                    Path, "read_bytes",
                    side_effect=AssertionError("whole read")):
                self.assertEqual(_png_size(path), (1280, 640))


if __name__ == "__main__":
    unittest.main()
