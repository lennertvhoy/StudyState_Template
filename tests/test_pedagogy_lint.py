#!/usr/bin/env python3
"""Unit tests for Boost-born pedagogical & hygiene lint rules (IDEA-68, IDEA-70)."""

from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import check_studystate  # noqa: E402
import lint_questions  # noqa: E402


def _run_linter(tmp_root: Path, *args: str) -> subprocess.CompletedProcess[str]:
    dst = tmp_root / "scripts" / "lint_questions.py"
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy(SCRIPTS / "lint_questions.py", dst)
    shutil.copy(SCRIPTS / "check_source_freshness.py", dst.parent / "check_source_freshness.py")
    return subprocess.run(
        [sys.executable, str(dst), *args],
        cwd=tmp_root,
        capture_output=True,
        text=True,
        check=False,
    )


def _write_question(tmp_root: Path, target_id: str, qid: str, overrides: dict[str, Any]) -> Path:
    qdir = tmp_root / "targets" / target_id / "questions"
    qdir.mkdir(parents=True, exist_ok=True)
    target_yaml = tmp_root / "targets" / target_id / "TARGET.yaml"
    if not target_yaml.exists():
        target_yaml.write_text(
            yaml.safe_dump({"id": target_id, "type": "skill", "title": target_id, "volatility": "stable"}),
            encoding="utf-8",
        )
    sources_yaml = tmp_root / "sources" / "SOURCE_STATE.yaml"
    if not sources_yaml.exists():
        sources_yaml.parent.mkdir(parents=True, exist_ok=True)
        sources_yaml.write_text(yaml.safe_dump({"sources": []}), encoding="utf-8")
    data: dict[str, Any] = {
        "id": qid,
        "target_id": target_id,
        "skill_id": f"{target_id}-s1",
        "cognitive_level": "apply",
        "difficulty": 2,
        "public_prompt": f"Clean unique prompt for {qid}?",
        "private_answer_key": "Use structured diagnostics.",
    }
    data.update(overrides)
    path = qdir / f"{qid}.yaml"
    path.write_text(yaml.safe_dump(data, sort_keys=False, allow_unicode=True), encoding="utf-8")
    return path


class PedagogyLintTests(unittest.TestCase):
    def test_invisible_unicode_soft_hyphen_and_zwsp_fail(self) -> None:
        q = {
            "public_prompt": "Run Router(config\u00adline)# login local",
            "options": ["Option\u200bone", "Option two"],
            "explanation": "Clean explanation.",
        }
        findings = lint_questions.detect_invisible_unicode(q)
        self.assertEqual(len(findings), 2, findings)
        self.assertTrue(any("U+00AD" in f for f in findings))
        self.assertTrue(any("U+200B" in f for f in findings))

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_question(root, "net", "Q-UNI", {"public_prompt": "Herhalings\u00adoefening op OSPF?"})
            res = _run_linter(root, "--target-id", "net")
            self.assertNotEqual(res.returncode, 0, res.stdout)
            self.assertIn("U+00AD", res.stdout)

    def test_duplicate_prompts_within_same_target_warn(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            prompt = "Which routing protocol uses Dijkstra SPF calculation?"
            _write_question(root, "net", "Q-DUP-1", {"public_prompt": prompt})
            _write_question(root, "net", "Q-DUP-2", {"public_prompt": prompt})
            res = _run_linter(root, "--target-id", "net")
            self.assertEqual(res.returncode, 0, res.stdout)
            self.assertIn("duplicate prompt matches 'Q-DUP-1'", res.stdout)

            strict = _run_linter(root, "--strict", "--target-id", "net")
            self.assertNotEqual(strict.returncode, 0)

    def test_shuffled_option_traps_and_hardcoded_letters_warn(self) -> None:
        q_en = {
            "options": ["OSPF", "BGP", "All of the above", "None of the above"],
            "rationale": "Option A is correct because OSPF is a link-state protocol.",
        }
        warns = lint_questions.detect_shuffled_option_traps(q_en)
        self.assertTrue(any("All of the above" in w for w in warns), warns)
        self.assertTrue(any("None of the above" in w for w in warns), warns)
        self.assertTrue(any("Option A" in w for w in warns), warns)

        q_nl = {
            "options": ["DNS", "DHCP", "Alle bovenstaande", "Geen van bovenstaande"],
            "explanation": "Antwoord B verdeelt IP-adressen automatisch.",
        }
        warns_nl = lint_questions.detect_shuffled_option_traps(q_nl)
        self.assertTrue(any("Alle bovenstaande" in w for w in warns_nl), warns_nl)
        self.assertTrue(any("Geen van bovenstaande" in w for w in warns_nl), warns_nl)
        self.assertTrue(any("Antwoord B" in w for w in warns_nl), warns_nl)

        # Explicitly unshuffled options suppress the warning
        q_fixed = dict(q_en, shuffle_options=False)
        self.assertEqual(lint_questions.detect_shuffled_option_traps(q_fixed), [])

    def test_glued_words_and_shouting_warn_but_code_spans_ignored(self) -> None:
        q = {
            "public_prompt": "Bekijk 45uitvoering en zieLMS-invoer voor meer uitleg!!",
            "explanation": "Gebruik `if (x != y && !!z)` en controleer 100bytes buffer.",
        }
        warns = lint_questions.detect_prose_corruption(q)
        self.assertTrue(any("45uitvoering" in w for w in warns), warns)
        self.assertTrue(any("zieLMS-invoer" in w for w in warns), warns)
        self.assertTrue(any("!!" in w for w in warns), warns)
        # Code span !!z and safe unit 100bytes must not fire on explanation
        self.assertFalse(any("explanation" in w for w in warns), warns)

    def test_retired_tech_watchlist_warns(self) -> None:
        cases = [
            ("Install the MSOnline PowerShell module", "MSOnline"),
            ("Run Connect-AzureAD to sign in", "AzureAD PowerShell module"),
            ("Migrate distributed firewall rules from NSX-V", "NSX-V"),
            ("Read https://docs.microsoft.com/en-us/azure/", "docs.microsoft.com"),
            ("See https://technet.microsoft.com/library/cc75", "technet.microsoft.com"),
        ]
        for text, expected in cases:
            with self.subTest(expected=expected):
                warns = lint_questions.detect_retired_tech({"public_prompt": text})
                self.assertTrue(any(expected in w for w in warns), warns)

        clean = lint_questions.detect_retired_tech(
            {"public_prompt": "Use Microsoft Graph PowerShell and learn.microsoft.com for Entra ID."}
        )
        self.assertEqual(clean, [])

    def test_agents_and_state_bloat_warning(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "AGENTS.md").write_text("x\n" * 320, encoding="utf-8")
            (root / "PROJECT.md").write_text("p" * (16 * 1024), encoding="utf-8")
            (root / "state").mkdir()
            (root / "state" / "STUDY_STATE.yaml").write_text("s" * (17 * 1024), encoding="utf-8")
            warnings: list[str] = []
            check_studystate.check_instruction_and_state_bloat(warnings, root=root)
            self.assertEqual(len(warnings), 3, warnings)
            self.assertTrue(any("AGENTS.md is bloated" in w for w in warnings))
            self.assertTrue(any("PROJECT.md is bloated" in w for w in warnings))
            self.assertTrue(any("STUDY_STATE.yaml is bloated" in w for w in warnings))


if __name__ == "__main__":
    unittest.main()
