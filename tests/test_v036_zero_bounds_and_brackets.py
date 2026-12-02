"""Regression tests for v0.3.6 statutory zero-rounding sub-nutrients, GB28050-2025 sat-fat bound, and bracket AST."""

from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from opf.audit import audit_edition_doc, audit_products_root
from opf.ingredients import (
    annotate_ingredients_spans,
    parse_ingredients_semantic,
    verify_ingredients_round_trip,
)
from opf.normalize import normalize_edition

REPO_ROOT = Path(__file__).resolve().parent.parent


class TestV036ZeroBoundsAndBrackets(unittest.TestCase):
    def test_gb28050_2025_saturated_fat_zero_bound_is_0_1g(self) -> None:
        core_2025 = {
            "regulatory_profile": "CN/GB28050-2025",
            "net_content": [{"value": "100", "unit": "g"}],
            "nutrition_declared": {
                "basis": {"value": "100", "unit": "g"},
                "rows": [
                    {"nutrient": "energy", "value": "1200", "unit": "kJ"},
                    {"nutrient": "protein", "value": "2.0", "unit": "g"},
                    {"nutrient": "fat_total", "value": "0", "unit": "g"},
                    {"nutrient": "fat_saturated", "value": "0", "unit": "g"},
                    {"nutrient": "carbs_available", "value": "68.0", "unit": "g"},
                    {"nutrient": "sugars_total", "value": "0", "unit": "g"},
                    {"nutrient": "sodium", "value": "0", "unit": "mg"},
                ],
            },
        }
        ed_2025 = normalize_edition({"core": core_2025})
        norm_2025 = ed_2025["normalized"]
        self.assertEqual(
            norm_2025["nutrients"]["fat_total"],
            {"qualifier": "<", "value": "0.5", "unit": "g", "basis": "regulatory_upper_bound"},
        )
        self.assertEqual(
            norm_2025["nutrients"]["fat_saturated"],
            {"qualifier": "<", "value": "0.1", "unit": "g", "basis": "regulatory_upper_bound"},
        )

        ed_2011 = normalize_edition({"core": dict(core_2025, regulatory_profile="CN/GB28050-2011")})
        self.assertEqual(ed_2011["normalized"]["nutrients"]["fat_saturated"]["value"], "0.5")

    def test_zero_rounded_total_with_sub_nutrient_within_bound_emits_info_not_error(self) -> None:
        """MUJI gummy case (gtin:06952128513860): GB28050-2025 fat_total=0g, fat_saturated=0.2g."""
        doc = {
            "id": "gtin:06952128513860",
            "edition_id": "01JTESTZERO280502025000001",
            "track": "CN/default",
            "core": {
                "regulatory_profile": "CN/GB28050-2025",
                "net_content": [{"value": "52.5", "unit": "g"}],
                "nutrition_declared": {
                    "basis": {"value": "100", "unit": "g"},
                    "rows": [
                        {"nutrient": "energy", "value": "1350", "unit": "kJ"},
                        {"nutrient": "protein", "value": "5.1", "unit": "g"},
                        {"nutrient": "fat_total", "value": "0", "unit": "g"},
                        {"nutrient": "fat_saturated", "value": "0.2", "unit": "g"},
                        {"nutrient": "carbs_available", "value": "74.0", "unit": "g"},
                        {"nutrient": "sugars_total", "value": "3.0", "unit": "g"},
                        {"nutrient": "sodium", "value": "35", "unit": "mg"},
                    ],
                },
            },
            "attributes": {
                "product_name": [{"lang": "zh-Hans", "text": "热红酒味γ-氨基丁酸凝胶糖果"}],
                "brand": "MUJI",
                "ingredients_text": [{"lang": "zh-Hans", "text": "麦芽糖醇液、明胶、中链甘油三酯"}],
                "parties": [
                    {
                        "role": "manufacturer",
                        "name": "测试糖果厂",
                        "address": "福建省泉州市晋江市测试大道1号",
                        "license": "SC11335058200001",
                    }
                ],
                "origin": {"country": "CN"},
            },
            "evidence": [
                {
                    "evidence_id": "ev-1",
                    "type": "label_photo",
                    "region": "nutrition_table",
                    "media_ref": "opf-media://sha256/" + ("a" * 64),
                }
            ],
        }
        findings = audit_edition_doc(doc)
        errors_or_warns = [f for f in findings if f.severity in ("ERROR", "WARN")]
        self.assertEqual(errors_or_warns, [], f"Unexpected ERROR/WARN: {errors_or_warns}")
        info_codes = {f.code for f in findings if f.severity == "INFO"}
        self.assertIn("SUBSET_WITHIN_ZERO_THRESHOLD", info_codes)

        # US per-serving zero bound (0g total fat <=0.5g/serving with 0.3g sat fat) also emits INFO
        us_doc = {
            "id": "gtin:00012345678905",
            "track": "US/default",
            "core": {
                "regulatory_profile": "US/FDA-NLEA",
                "serving_size": {"value": "28", "unit": "g"},
                "nutrition_declared": {
                    "basis": {"value": "1", "unit": "serving"},
                    "rows": [
                        {"nutrient": "energy", "value": "100", "unit": "kcal"},
                        {"nutrient": "fat_total", "value": "0", "unit": "g"},
                        {"nutrient": "fat_saturated", "value": "0.3", "unit": "g"},
                        {"nutrient": "sodium", "value": "50", "unit": "mg"},
                        {"nutrient": "carbs_total", "value": "22", "unit": "g"},
                        {"nutrient": "protein", "value": "2", "unit": "g"},
                    ],
                },
            },
            "attributes": {
                "product_name": [{"lang": "en", "text": "Rice Crisps"}],
                "ingredients_text": [{"lang": "en", "text": "Rice, Coconut Oil, Salt"}],
            },
            "evidence": [
                {
                    "evidence_id": "ev-us",
                    "type": "label_photo",
                    "region": "nutrition_table",
                    "media_ref": "opf-media://sha256/" + ("b" * 64),
                }
            ],
        }
        us_findings = audit_edition_doc(us_doc)
        self.assertEqual([f for f in us_findings if f.severity == "ERROR"], [])
        self.assertIn("SUBSET_WITHIN_ZERO_THRESHOLD", {f.code for f in us_findings})

    def test_rounding_step_gap_warns_while_true_inversion_errors(self) -> None:
        base_rows = [
            {"nutrient": "energy", "value": "200", "unit": "kJ"},
            {"nutrient": "protein", "value": "1.0", "unit": "g"},
            {"nutrient": "fat_total", "value": "0", "unit": "g"},
            {"nutrient": "fat_saturated", "value": "0", "unit": "g"},
            {"nutrient": "carbs_available", "value": "4", "unit": "g"},
            {"nutrient": "sugars_total", "value": "4.2", "unit": "g"},
            {"nutrient": "sodium", "value": "10", "unit": "mg"},
        ]
        gap_doc = {
            "id": "gtin:00000000000024",
            "core": {
                "regulatory_profile": "CN/GB28050-2025",
                "nutrition_declared": {"basis": {"value": "100", "unit": "ml"}, "rows": base_rows},
            },
            "attributes": {
                "product_name": [{"lang": "zh-Hans", "text": "测试果汁饮料"}],
                "ingredients_text": [{"lang": "zh-Hans", "text": "水、浓缩苹果汁"}],
                "parties": [
                    {
                        "role": "manufacturer",
                        "name": "测试饮料厂",
                        "address": "浙江省杭州市西湖区示例路1号",
                        "license": "SC10633010600001",
                    }
                ],
                "origin": {"country": "CN"},
            },
            "evidence": [
                {
                    "evidence_id": "ev-1",
                    "type": "label_photo",
                    "region": "nutrition_table",
                    "media_ref": "opf-media://sha256/" + ("c" * 64),
                }
            ],
        }
        gap_findings = audit_edition_doc(gap_doc)
        self.assertEqual([f for f in gap_findings if f.severity == "ERROR"], [])
        self.assertIn("NUTRIENT_SUBSET_ROUNDING_GAP", {f.code for f in gap_findings if f.severity == "WARN"})

        # Sub-nutrient exceeding zero bound (0.8g > 0.5g) remains ERROR
        bad_doc = {
            **gap_doc,
            "core": {
                "regulatory_profile": "CN/GB28050-2025",
                "nutrition_declared": {
                    "basis": {"value": "100", "unit": "g"},
                    "rows": [
                        {"nutrient": "energy", "value": "500", "unit": "kJ"},
                        {"nutrient": "protein", "value": "1.0", "unit": "g"},
                        {"nutrient": "fat_total", "value": "0", "unit": "g"},
                        {"nutrient": "fat_saturated", "value": "0.8", "unit": "g"},
                        {"nutrient": "carbs_available", "value": "20", "unit": "g"},
                        {"nutrient": "sugars_total", "value": "4.0", "unit": "g"},
                        {"nutrient": "sodium", "value": "10", "unit": "mg"},
                    ],
                },
            },
        }
        bad_findings = audit_edition_doc(bad_doc)
        self.assertIn("NUTRIENT_SUBSET_EXCEEDS_TOTAL", {f.code for f in bad_findings if f.severity == "ERROR"})

    def test_mid_word_bracket_suffix_and_sandwich_multi_bracket_ingredients(self) -> None:
        # 1. Mid-word bracket followed by root suffix (and optional qualifier / sub-ingredients)
        raw_1 = "意大利面、番茄丁(块)罐头、番茄丁(块)罐头(≥15%)、番茄丁(块)罐头(番茄、水、食用盐)"
        nodes_1 = parse_ingredients_semantic(raw_1, lang="zh-Hans", profile_id="CN/GB28050-2025")
        self.assertEqual(nodes_1[1], {"name": "番茄丁(块)罐头", "allergens": ["tomato"]})
        self.assertEqual(nodes_1[2], {"name": "番茄丁(块)罐头", "qualifier": "≥15%", "allergens": ["tomato"]})
        self.assertEqual(nodes_1[3]["name"], "番茄丁(块)罐头")
        self.assertEqual([c["name"] for c in nodes_1[3]["children"]], ["番茄", "水", "食用盐"])
        self.assertEqual(verify_ingredients_round_trip(raw_1, nodes_1, "CN/GB28050-2025"), [])

        # 2. Multi-bracket sandwich directly from parse_ingredients_semantic (zero manual AST editing)
        raw_2 = "黑松露菌酱(复合调味酱)(≥3%)(双孢蘑菇、水、食用盐)"
        nodes_2 = parse_ingredients_semantic(raw_2, lang="zh-Hans", profile_id="CN/GB28050-2025")
        self.assertEqual(verify_ingredients_round_trip(raw_2, nodes_2, "CN/GB28050-2025"), [])
        spanned_2 = annotate_ingredients_spans(raw_2, nodes_2, "CN/GB28050-2025")
        self.assertEqual(raw_2[spanned_2[0]["qualifier_span"][0] : spanned_2[0]["qualifier_span"][1]], "≥3%")

        # 3. Manual semicolon-joined qualifier straddling children (both before+before and before+after)
        raw_3 = "黑松露菌酱(复合调味酱)(双孢蘑菇、水)(≥3%)"
        manual_nodes_3 = [
            {
                "name": "黑松露菌酱",
                "qualifier": "复合调味酱；≥3%",
                "children": [{"name": "双孢蘑菇"}, {"name": "水"}],
            }
        ]
        self.assertEqual(verify_ingredients_round_trip(raw_3, manual_nodes_3, "CN/GB28050-2025"), [])
        self.assertEqual(verify_ingredients_round_trip(raw_2[: -len("、食用盐)") ] + ")", manual_nodes_3, "CN/GB28050-2025"), [])

        # 3b. Legacy adjacent prefix qualifier ("含") directly abutting child name without delimiter
        raw_han = "食用香精(含β-胡萝卜素)、复配原料(大豆油)(大豆)"
        legacy_nodes = [
            {
                "name": "食用香精",
                "qualifier": "含",
                "children": [{"name": "β-胡萝卜素", "ins": "160a", "is_additive": True}],
            },
            {
                "name": "复配原料",
                "qualifier": "大豆",
                "children": [{"name": "大豆油"}],
            },
        ]
        self.assertEqual(verify_ingredients_round_trip(raw_han, legacy_nodes, "CN/GB28050-2025"), [])

        # 4. Option B: unclosed bracket fails until minimal closing bracket is added
        unclosed = "食品添加剂(柠檬酸、果胶"
        self.assertTrue(
            any("Unclosed bracket" in e for e in verify_ingredients_round_trip(unclosed, [{"name": "食品添加剂", "children": [{"name": "柠檬酸"}, {"name": "果胶"}]}], "CN/GB28050-2025"))
        )
        repaired = "食品添加剂(柠檬酸、果胶)"
        self.assertEqual(
            verify_ingredients_round_trip(
                repaired,
                parse_ingredients_semantic(repaired, lang="zh-Hans", profile_id="CN/GB28050-2025"),
                "CN/GB28050-2025",
            ),
            [],
        )

    def test_all_skill_draft_examples_submit_validate_and_audit_cleanly(self) -> None:
        examples_dir = REPO_ROOT / "skills" / "opf" / "examples"
        draft_files = sorted(examples_dir.glob("draft.*.json"))
        self.assertGreaterEqual(len(draft_files), 4)

        with tempfile.TemporaryDirectory() as tmp:
            products_dir = Path(tmp) / "products"
            products_dir.mkdir()
            for draft_path in draft_files:
                res = subprocess.run(
                    [
                        sys.executable,
                        str(REPO_ROOT / "bin" / "opf"),
                        "submit",
                        "--input",
                        str(draft_path),
                        "--out-dir",
                        str(products_dir),
                    ],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(res.returncode, 0, f"{draft_path.name} failed submit: {res.stderr}")

            val_res = subprocess.run(
                [sys.executable, str(REPO_ROOT / "bin" / "opf"), "validate", str(products_dir)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(val_res.returncode, 0, val_res.stderr)

            findings = audit_products_root(products_dir, require_photo=False)
            errors = [f for f in findings if f.severity == "ERROR"]
            self.assertEqual(errors, [], f"Example drafts emitted audit ERRORs: {errors}")


if __name__ == "__main__":
    unittest.main()
