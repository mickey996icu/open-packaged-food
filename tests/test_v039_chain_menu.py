"""Tests for v0.3.9 standardized chain menu disclosures (*-MENU), unitless 1serving normalization, and .github protection."""

from __future__ import annotations

import copy
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from opf.audit import audit_edition_doc
from opf.builder import build_static_api
from opf.pr_check import find_protected_path_errors
from opf.validator import validate_edition_doc

REPO_ROOT = Path(__file__).resolve().parent.parent


class TestV039ChainMenu(unittest.TestCase):
    def test_unitless_chain_menu_example_submit_audit_and_build(self) -> None:
        example_path = REPO_ROOT / "skills" / "opf" / "examples" / "draft.chain-menu.json"
        self.assertTrue(example_path.is_file())

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            products_dir = tmp_path / "products"
            site_dir = tmp_path / "site"
            products_dir.mkdir()

            res = subprocess.run(
                [
                    sys.executable,
                    str(REPO_ROOT / "bin" / "opf"),
                    "submit",
                    "--input",
                    str(example_path),
                    "--out-dir",
                    str(products_dir),
                    "--provenance",
                    "maintainer",
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(res.returncode, 0, res.stderr)
            summary = json.loads(res.stdout)
            eid = summary["edition_id"]
            ed_file = Path(summary["product_dir"]) / "editions" / f"{eid}.json"
            ed_doc = json.loads(ed_file.read_text(encoding="utf-8"))

            self.assertEqual(ed_doc["core"]["ingredients_tree"], [])
            self.assertEqual(ed_doc["attributes"]["ingredients_text"], [])
            self.assertEqual(ed_doc["normalized"]["basis"], "1serving")
            self.assertNotIn("per_unit", ed_doc["normalized"])
            self.assertEqual(ed_doc["normalized"]["nutrients"]["energy_kcal"]["value"], "405")
            self.assertEqual(ed_doc["normalized"]["nutrients"]["energy_kcal"]["basis"], "reported")
            self.assertEqual(ed_doc["normalized"]["nutrients"]["energy_kj"]["basis"], "derived")
            self.assertEqual(
                ed_doc["normalized"]["allergens"]["contains"],
                ["eggs", "gluten_cereals", "soybeans"],
            )
            self.assertEqual(validate_edition_doc(ed_doc), [])

            findings = audit_edition_doc(ed_doc)
            codes = {f.code for f in findings}
            self.assertEqual([f for f in findings if f.severity == "ERROR"], [])
            self.assertNotIn("CN_MISSING_MANUFACTURER", codes)
            self.assertNotIn("CN_MANUFACTURER_MISSING_SC", codes)
            self.assertNotIn("SYNTHETIC_OPF_ID_WITHOUT_PROOF", codes)
            self.assertNotIn("OPF_SPEC_WITHOUT_NET_CONTENT", codes)
            self.assertNotIn("DECLARED_ALLERGEN_UNMATCHED_IN_INGREDIENTS", codes)

            build_static_api(products_dir, site_dir)
            compact_path = site_dir / "v1/opf/demo-burger/classic-grilled-chicken-burger/regular.json"
            compact_doc = json.loads(compact_path.read_text(encoding="utf-8"))
            self.assertEqual(compact_doc["normalized"]["basis"], "1serving")
            self.assertEqual(compact_doc["ingredients_text"], [])
            self.assertIs(compact_doc.get("unverified"), True)

            catalog_lines = (site_dir / "v1/index/catalog.jsonl").read_text(encoding="utf-8").strip().splitlines()
            self.assertEqual(len(catalog_lines), 1)
            cat_item = json.loads(catalog_lines[0])
            self.assertEqual(cat_item["basis"], "1serving")
            self.assertEqual(cat_item["energy_kcal_100"], "405")
            self.assertIsNone(cat_item["energy_kcal_num"])
            self.assertEqual(cat_item["nutrients_100"], {})

    def test_chain_beverage_with_serving_volume_scales_to_100ml_and_intl_track_gate(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            products_dir = tmp_path / "products"
            site_dir = tmp_path / "site"
            products_dir.mkdir()

            tea_draft = {
                "id": "opf:demo-tea-house/jasmine-green-milk-tea/470ml",
                "core": {
                    "regulatory_profile": "INTL/CHAIN-MENU",
                    "net_content": [],
                    "serving_size": {"value": "470", "unit": "ml"},
                    "nutrition_declared": {
                        "basis": {"value": "1", "unit": "serving"},
                        "rows": [
                            {"nutrient": "energy", "value": "160", "unit": "kcal"},
                            {"nutrient": "protein", "value": "3.2", "unit": "g"},
                            {"nutrient": "fat_total", "value": "5.5", "unit": "g"},
                            {"nutrient": "carbs_total", "value": "24.0", "unit": "g"},
                            {"nutrient": "sodium", "value": "65", "unit": "mg"},
                        ],
                    },
                },
                "attributes": {
                    "product_name": [{"lang": "en", "text": "Jasmine Green Milk Tea (Standard, No Added Sugar)"}],
                    "brand": "Demo Tea House",
                },
                "evidence": [
                    {
                        "type": "community_report",
                        "provenance": "maintainer",
                        "contributor": "github:example-maintainer",
                        "reported_at": "2026-10-02",
                    }
                ],
            }
            draft_path = tmp_path / "tea.json"
            draft_path.write_text(json.dumps(tea_draft, ensure_ascii=False), encoding="utf-8")

            # INTL/CHAIN-MENU without explicit 2-letter market track or origin.country must fail cleanly
            bad_res = subprocess.run(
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
            self.assertNotEqual(bad_res.returncode, 0)
            self.assertIn("2-letter market track", bad_res.stderr)

            # Passing --track SG/default succeeds and compiles both 100ml and 470ml per_unit
            ok_res = subprocess.run(
                [
                    sys.executable,
                    str(REPO_ROOT / "bin" / "opf"),
                    "submit",
                    "--input",
                    str(draft_path),
                    "--out-dir",
                    str(products_dir),
                    "--track",
                    "SG/default",
                    "--provenance",
                    "maintainer",
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(ok_res.returncode, 0, ok_res.stderr)
            summary = json.loads(ok_res.stdout)
            ed_file = Path(summary["product_dir"]) / "editions" / f"{summary['edition_id']}.json"
            ed_doc = json.loads(ed_file.read_text(encoding="utf-8"))

            self.assertEqual(ed_doc["normalized"]["basis"], "100ml")
            self.assertEqual(ed_doc["normalized"]["nutrients"]["energy_kcal"]["value"], "34")
            self.assertIn("per_unit", ed_doc["normalized"])
            self.assertEqual(ed_doc["normalized"]["per_unit"]["unit_amount"], {"value": "470", "unit": "ml"})
            self.assertEqual(ed_doc["normalized"]["per_unit"]["nutrients"]["energy_kcal"]["value"], "159.8")

            build_static_api(products_dir, site_dir)
            cat_item = json.loads((site_dir / "v1/index/catalog.jsonl").read_text(encoding="utf-8").strip())
            self.assertIn("energy_kcal", cat_item["nutrients_100"])
            self.assertIsNotNone(cat_item["energy_kcal_num"])

    def test_prepackaged_profiles_still_reject_empty_ingredients_and_unitless_serving(self) -> None:
        example_path = REPO_ROOT / "skills" / "opf" / "examples" / "draft.chain-menu.json"
        draft = json.loads(example_path.read_text(encoding="utf-8"))

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            products_dir = tmp_path / "products"
            products_dir.mkdir()

            # Submit valid menu edition first to obtain a baseline EditionRecord structure
            subprocess.run(
                [
                    sys.executable,
                    str(REPO_ROOT / "bin" / "opf"),
                    "submit",
                    "--input",
                    str(example_path),
                    "--out-dir",
                    str(products_dir),
                    "--provenance",
                    "maintainer",
                ],
                capture_output=True,
                text=True,
                check=True,
            )
            ed_file = next(products_dir.rglob("editions/*.json"))
            menu_ed = json.loads(ed_file.read_text(encoding="utf-8"))

            # Switching regulatory_profile to CN/GB28050-2025 must reject both unitless serving and empty ingredients
            bad_pkg = copy.deepcopy(menu_ed)
            bad_pkg["core"]["regulatory_profile"] = "CN/GB28050-2025"
            errs = validate_edition_doc(bad_pkg)
            joined = "\n".join(errs)
            self.assertIn("serving_size", joined)
            self.assertIn("ingredients_tree", joined)
            self.assertIn("ingredients_text", joined)

            # Also verify opf submit rejects prepackaged draft without ingredients/serving_size
            bad_draft = copy.deepcopy(draft)
            bad_draft["core"]["regulatory_profile"] = "CN/GB28050-2025"
            bad_draft_path = tmp_path / "bad_pkg.json"
            bad_draft_path.write_text(json.dumps(bad_draft, ensure_ascii=False), encoding="utf-8")
            bad_sub = subprocess.run(
                [
                    sys.executable,
                    str(REPO_ROOT / "bin" / "opf"),
                    "submit",
                    "--input",
                    str(bad_draft_path),
                    "--out-dir",
                    str(products_dir),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertNotEqual(bad_sub.returncode, 0)

    def test_unitless_menu_macro_energy_audit_and_us_fda_menu_mandatory_nutrients(self) -> None:
        # 1. US/FDA-MENU calorie-only menu board item passes without MISSING_MANDATORY_NUTRIENTS
        us_menu_doc = {
            "id": "opf:demo-coffee/iced-latte/grande",
            "core": {
                "regulatory_profile": "US/FDA-MENU",
                "net_content": [],
                "nutrition_declared": {
                    "basis": {"value": "1", "unit": "serving"},
                    "rows": [{"nutrient": "energy", "value": "130", "unit": "kcal"}],
                },
                "ingredients_tree": [],
            },
            "attributes": {
                "product_name": [{"lang": "en", "text": "Iced Caffè Latte (Grande)"}],
                "brand": "Demo Coffee",
                "ingredients_text": [],
            },
            "evidence": [{"evidence_id": "ev:01J8Z000000000000000000011", "type": "community_report"}],
        }
        us_findings = audit_edition_doc(us_menu_doc)
        self.assertEqual([f for f in us_findings if f.severity == "ERROR"], [])

        # 2. Unitless menu item entering 520 kcal as 520 kJ alongside burger macros triggers SEVERE_MACRO_ENERGY_MISMATCH
        bad_menu_energy = {
            "id": "opf:demo-burger/double-beef-burger/regular",
            "core": {
                "regulatory_profile": "CN/NHC-MENU",
                "net_content": [],
                "nutrition_declared": {
                    "basis": {"value": "1", "unit": "serving"},
                    "rows": [
                        {"nutrient": "energy", "value": "520", "unit": "kJ"},
                        {"nutrient": "protein", "value": "26", "unit": "g"},
                        {"nutrient": "fat_total", "value": "27", "unit": "g"},
                        {"nutrient": "carbs_available", "value": "42", "unit": "g"},
                        {"nutrient": "sodium", "value": "960", "unit": "mg"},
                    ],
                },
                "ingredients_tree": [],
            },
            "attributes": {
                "product_name": [{"lang": "zh-Hans", "text": "双层牛肉堡"}],
                "brand": "示例汉堡",
                "ingredients_text": [],
            },
            "evidence": [{"evidence_id": "ev:01J8Z000000000000000000012", "type": "community_report"}],
        }
        bad_findings = audit_edition_doc(bad_menu_energy)
        self.assertIn(
            "SEVERE_MACRO_ENERGY_MISMATCH",
            {f.code for f in bad_findings if f.severity == "ERROR"},
        )

    def test_pr_check_blocks_non_maintainer_from_modifying_github_dir(self) -> None:
        errs = find_protected_path_errors(
            changed_files=["products/gtin/000/000/00000000000017/product.json", ".github/workflows/validate.yml"],
            pr_actor="external-user",
            maintainer_logins={"mickey996icu"},
        )
        self.assertEqual(len(errs), 1)
        self.assertIn(".github/workflows/validate.yml", errs[0])

        ok = find_protected_path_errors(
            changed_files=[".github/workflows/validate.yml"],
            pr_actor="Mickey996ICU",
            maintainer_logins={"mickey996icu"},
        )
        self.assertEqual(ok, [])

    def test_web_detail_renders_1serving_and_empty_ingredients_and_file_lengths_stay_under_800(self) -> None:
        excluded_parts = {".git", ".venv", "venv", "__pycache__", "vendor", "build", "dist"}
        for ext in ("*.py", "*.js"):
            for src_file in sorted(REPO_ROOT.rglob(ext)):
                if excluded_parts & set(src_file.parts):
                    continue
                line_count = len(src_file.read_text(encoding="utf-8").splitlines())
                self.assertLessEqual(
                    line_count,
                    800,
                    f"{src_file.relative_to(REPO_ROOT)} has {line_count} lines (must be <= 800)",
                )

        if shutil.which("node") is None:
            return

        js_test = r"""
const detailMod = require("./web/detail.js");
let renderedHtml = "";
const fakeDetailEl = { set innerHTML(v) { renderedHtml = v; }, get innerHTML() { return renderedHtml; } };
const dr = detailMod.createDetailRenderer({
  $: (sel) => (sel === "#detail" ? fakeDetailEl : null),
  t: (k, vars) => (vars ? `${k}:${JSON.stringify(vars)}` : k),
  esc: (s) => String(s ?? ""),
  rel: (u) => u,
  renderSeal: (lv) => `[seal:${lv}]`,
  renderResolutionBadge: (r) => `[res:${r}]`,
  renderStatusBadge: (s) => `[st:${s}]`,
  renderRevPill: (r) => `[rev:${r}]`,
  pickLocalizedText: (arr) => (arr && arr[0] ? arr[0].text : ""),
  pickLocalizedProductName: (item) => item.name,
  resolveMediaRef: () => "",
  copyTextWithFeedback: () => {},
  getState: () => ({ selectedEditionId: null, redirectedFromId: null }),
  onSelectEdition: () => {},
  onReturnOverview: () => {},
  onMobileBack: () => {},
});
const item = {
  id: "opf:demo-burger/classic-grilled-chicken-burger/regular",
  name: "经典板烧鸡腿堡",
  compact_url: "/v1/opf/demo-burger/classic-grilled-chicken-burger/regular.json",
  full_url: "/v1/opf/demo-burger/classic-grilled-chicken-burger/regular.full.json",
};
const ed = {
  edition_id: "01J8Z000000000000000000099",
  rev: 1,
  track: "CN/default",
  status: "active",
  t_active: "2026-10",
  evidence_level: "community_reported",
  core_fingerprint: "sha256:" + "a".repeat(64),
  label_fingerprint: "sha256:" + "b".repeat(64),
  core: {
    regulatory_profile: "CN/NHC-MENU",
    net_content: [],
    nutrition_declared: { basis: { value: "1", unit: "serving" }, rows: [{ nutrient: "energy", value: "405", unit: "kcal" }] },
    ingredients_tree: [],
  },
  attributes: {
    product_name: [{ lang: "zh-Hans", text: "经典板烧鸡腿堡" }],
    brand: "示例汉堡",
    ingredients_text: [],
  },
  normalized: {
    basis: "1serving",
    nutrients: { energy_kcal: { value: "405", unit: "kcal", basis: "reported" } },
    additives_ins: [],
    allergens: { contains: [], declared_contains: [], inferred_from_ingredients: [], may_contain: [] },
  },
  quality_flags: [],
  evidence: [{ evidence_id: "ev:01J8Z000000000000000000099", type: "community_report", reported_at: "2026-10-01" }],
  revisions: [{ rev: 1, kind: "initial", author: "github:maint", created_at: "2026-10-01", patch: [] }],
};
const compact = {
  opf_schema: "0.3",
  id: item.id,
  resolution: "single",
  active_edition_ids: [ed.edition_id],
  evidence_summary: { highest_active: "community_reported", lowest_active: "community_reported", by_edition: { [ed.edition_id]: "community_reported" } },
  brand: "示例汉堡",
  product_name: ed.attributes.product_name,
  regulatory_profile: "CN/NHC-MENU",
  core_fingerprint: ed.core_fingerprint,
  net_content: [],
  normalized: ed.normalized,
  ingredients_text: [],
  quality_flags: [],
  editions_summary: [],
  full_url: item.full_url,
};
dr.renderCatalogCard(item, compact, { editions: [ed] });
if (!renderedHtml.includes("detail.railServingNormalized")) {
  throw new Error("Missing detail.railServingNormalized in rendered HTML");
}
if (!renderedHtml.includes("detail.menuNoIngredientsNotice")) {
  throw new Error("Missing detail.menuNoIngredientsNotice in rendered HTML");
}
console.log("NODE_DETAIL_MENU_OK");
"""
        node_res = subprocess.run(
            ["node", "-e", js_test],
            cwd=str(REPO_ROOT),
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(node_res.returncode, 0, node_res.stderr)
        self.assertIn("NODE_DETAIL_MENU_OK", node_res.stdout)


if __name__ == "__main__":
    unittest.main()
