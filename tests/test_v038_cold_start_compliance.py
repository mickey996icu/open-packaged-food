"""Tests for v0.3.8 cold-start L0 vault anchoring, photo-over-unverified lifecycle yield, macro-energy audit, and UI safety."""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from opf.audit import audit_edition_doc
from opf.builder import build_static_api
from opf.lifecycle import derive_editions_lifecycle

REPO_ROOT = Path(__file__).resolve().parent.parent


class TestV038ColdStartCompliance(unittest.TestCase):
    def test_audit_nutrition_is_pure_stdlib_without_pillow(self) -> None:
        code = (
            "import sys; sys.modules['PIL'] = None; sys.modules['PIL.Image'] = None; "
            "import opf.audit, opf.audit_nutrition; print('OK')"
        )
        res = subprocess.run(
            [sys.executable, "-c", code],
            cwd=str(REPO_ROOT),
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(res.returncode, 0, res.stderr)

    def test_l0_vault_file_submission_and_compact_unverified_flag(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            products_dir = tmp_path / "products"
            media_dir = tmp_path / "media_public"
            l0_dir = tmp_path / "l0_private_vault"
            site_dir = tmp_path / "site"
            products_dir.mkdir()
            media_dir.mkdir()

            ref_img = tmp_path / "private_ref_screenshot.png"
            raw_bytes = b"PRIVATE-L0-SCREENSHOT-BYTES-NOT-FOR-CC-BY-SA"
            ref_img.write_bytes(raw_bytes)
            expected_sha = hashlib.sha256(raw_bytes).hexdigest()

            draft = {
                "id": "gtin:00000000000024",
                "core": {
                    "regulatory_profile": "CN/GB28050-2025",
                    "net_content": [{"value": "100", "unit": "g"}],
                    "nutrition_declared": {
                        "basis": {"value": "100", "unit": "g"},
                        "rows": [
                            {"nutrient": "energy", "value": "1550", "unit": "kJ"},
                            {"nutrient": "protein", "value": "8.0", "unit": "g"},
                            {"nutrient": "fat_total", "value": "10.0", "unit": "g"},
                            {"nutrient": "fat_saturated", "value": "3.2", "unit": "g"},
                            {"nutrient": "carbs_available", "value": "61.0", "unit": "g"},
                            {"nutrient": "sugars_total", "value": "12.0", "unit": "g"},
                            {"nutrient": "sodium", "value": "260", "unit": "mg"},
                        ],
                    },
                },
                "attributes": {
                    "product_name": [{"lang": "zh-Hans", "text": "冷启动示例苏打饼干"}],
                    "brand": "示例麦坊",
                    "ingredients_text": [{"lang": "zh-Hans", "text": "小麦粉、植物油、白砂糖、食用盐、碳酸氢钠"}],
                    "claims_text": ["儿童青少年应避免过量摄入盐油糖"],
                    "product_standard": ["GB/T 20980"],
                    "parties": [
                        {
                            "role": "manufacturer",
                            "name": "示例饼干厂",
                            "address": "广东省东莞市示例工业大道18号",
                            "license": "SC10844190000001",
                        }
                    ],
                    "origin": {"country": "CN"},
                },
                "evidence": [
                    {
                        "type": "community_report",
                        "provenance": "maintainer",
                        "contributor": "github:mickey996icu",
                        "reported_at": "2026-12-09",
                    }
                ],
            }
            draft_path = tmp_path / "draft.json"
            draft_path.write_text(json.dumps(draft, ensure_ascii=False), encoding="utf-8")

            res = subprocess.run(
                [
                    sys.executable,
                    str(REPO_ROOT / "bin" / "opf"),
                    "submit",
                    "--input",
                    str(draft_path),
                    "--out-dir",
                    str(products_dir),
                    "--provenance",
                    "maintainer",
                    "--vault-file",
                    str(ref_img),
                    "--l0-vault-dir",
                    str(l0_dir),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(res.returncode, 0, res.stderr)
            summary = json.loads(res.stdout)
            eid = summary["edition_id"]

            # L0 private vault archived the file, while public opf-media remained 100% untouched
            archived = l0_dir / "vault" / expected_sha[:2] / expected_sha[2:4] / f"{expected_sha}.png"
            self.assertTrue(archived.is_file())
            self.assertEqual(list(media_dir.rglob("*")), [])

            ed_file = Path(summary["product_dir"]) / "editions" / f"{eid}.json"
            ed_doc = json.loads(ed_file.read_text(encoding="utf-8"))
            self.assertEqual(len(ed_doc["evidence"]), 1)
            ev0 = ed_doc["evidence"][0]
            self.assertEqual(ev0["type"], "community_report")
            self.assertEqual(ev0["vault_raw_sha256"], expected_sha)
            self.assertEqual(ev0["evidence_id"], f"sha256:{expected_sha}")
            self.assertNotIn("media_ref", ev0)
            self.assertNotIn("cropped_sha256", ev0)
            self.assertNotIn("vintage_month", ev0)

            # Statutory GB 28050-2025 mandatory warning does NOT trigger NO_PHOTO_MARKETING_CLAIMS
            findings = audit_edition_doc(ed_doc)
            f_codes = {f.code for f in findings}
            self.assertIn("NO_LABEL_PHOTO", f_codes)
            self.assertNotIn("NO_PHOTO_MARKETING_CLAIMS", f_codes)
            self.assertEqual([f for f in findings if f.severity == "ERROR"], [])

            # Build static API -> Compact doc exposes "unverified": true and resolution: "single"
            build_static_api(products_dir, site_dir)
            compact_doc = json.loads((site_dir / "v1/gtin/000/000/00000000000024.json").read_text(encoding="utf-8"))
            self.assertEqual(compact_doc["resolution"], "single")
            self.assertIs(compact_doc.get("unverified"), True)

    def test_substantiated_photo_edition_auto_stales_unverified_cold_start_on_same_track(self) -> None:
        cold_ed = {
            "edition_id": "01J8Z000000000000000000010",
            "track": "CN/default",
            "supersedes": [],
            "core": {"regulatory_profile": "CN/GB28050-2011"},
            "attributes": {"shelf_life": {"value": "12", "unit": "month"}},
            "evidence": [
                {
                    "evidence_id": "ev:01J8Z000000000000000000010",
                    "type": "community_report",
                    "provenance": "maintainer",
                    "contributor": "github:mickey996icu",
                    "reported_at": "2026-11-15",
                }
            ],
        }
        photo_ed = {
            "edition_id": "01J8Z000000000000000000020",
            "track": "CN/default",
            "supersedes": [],
            "core": {"regulatory_profile": "CN/GB28050-2025"},
            "attributes": {"shelf_life": {"value": "12", "unit": "month"}},
            "evidence": [
                {
                    "evidence_id": "sha256:" + ("d" * 64),
                    "type": "label_photo",
                    "provenance": "external_contributor",
                    "region": "nutrition_table",
                    "cropped_sha256": "d" * 64,
                    "media_ref": "opf-media://sha256/" + ("d" * 64),
                    "contributor": "github:alice",
                    "reported_at": "2026-12-01",
                    "vintage_month": "2026-10",
                }
            ],
        }
        # Alone, cold-start edition is active
        lc_only = derive_editions_lifecycle([cold_ed])
        self.assertEqual(lc_only[cold_ed["edition_id"]]["status"], "active")

        # Once a real photo edition arrives on the same track (even with older vintage_month than cold reported_at),
        # the photo edition becomes active head and the undated cold-start edition yields as stale (no false divergent!)
        lc_both = derive_editions_lifecycle([cold_ed, photo_ed])
        self.assertEqual(lc_both[photo_ed["edition_id"]]["status"], "active")
        self.assertEqual(lc_both[photo_ed["edition_id"]]["evidence_level"], "verified")
        self.assertEqual(lc_both[cold_ed["edition_id"]]["status"], "stale")

    def test_macro_energy_mismatch_and_no_photo_marketing_claims_audit(self) -> None:
        # 1. E-commerce typo: entering 250 kcal as 250 kJ (macros imply ~1050 kJ) -> ERROR
        bad_energy_doc = {
            "id": "gtin:00000000000024",
            "core": {
                "regulatory_profile": "CN/GB28050-2025",
                "nutrition_declared": {
                    "basis": {"value": "100", "unit": "g"},
                    "rows": [
                        {"nutrient": "energy", "value": "250", "unit": "kJ"},
                        {"nutrient": "protein", "value": "8.0", "unit": "g"},
                        {"nutrient": "fat_total", "value": "10.0", "unit": "g"},
                        {"nutrient": "fat_saturated", "value": "3.0", "unit": "g"},
                        {"nutrient": "carbs_available", "value": "32.0", "unit": "g"},
                        {"nutrient": "sugars_total", "value": "8.0", "unit": "g"},
                        {"nutrient": "sodium", "value": "200", "unit": "mg"},
                    ],
                },
            },
            "attributes": {
                "product_name": [{"lang": "zh-Hans", "text": "错表饼干"}],
                "ingredients_text": [{"lang": "zh-Hans", "text": "小麦粉、植物油、白砂糖"}],
                "claims_text": ["百年传承匠心烘焙，香酥松脆回味无穷"],
                "packaging_code": "PKG-99",
                "parties": [
                    {
                        "role": "manufacturer",
                        "name": "测试厂",
                        "address": "广东省东莞市测试路1号",
                        "license": "SC10844190000001",
                    }
                ],
                "origin": {"country": "CN"},
            },
            "evidence": [{"evidence_id": "ev:01J8Z000000000000000000010", "type": "community_report"}],
        }
        findings = audit_edition_doc(bad_energy_doc)
        err_codes = {f.code for f in findings if f.severity == "ERROR"}
        warn_codes = {f.code for f in findings if f.severity == "WARN"}
        self.assertIn("SEVERE_MACRO_ENERGY_MISMATCH", err_codes)
        self.assertIn("NO_PHOTO_MARKETING_CLAIMS", warn_codes)
        self.assertIn("NO_PHOTO_UNVERIFIABLE_PACKAGING_CODE", warn_codes)

        # 2. Erythritol sugar-free candy with 0/low energy despite high carbs -> zero energy-mismatch warning/error
        polyol_doc = {
            **bad_energy_doc,
            "core": {
                "regulatory_profile": "CN/GB28050-2025",
                "nutrition_declared": {
                    "basis": {"value": "100", "unit": "g"},
                    "rows": [
                        {"nutrient": "energy", "value": "45", "unit": "kJ"},
                        {"nutrient": "protein", "value": "0", "unit": "g"},
                        {"nutrient": "fat_total", "value": "0", "unit": "g"},
                        {"nutrient": "fat_saturated", "value": "0", "unit": "g"},
                        {"nutrient": "carbs_available", "value": "98.0", "unit": "g"},
                        {"nutrient": "sugars_total", "value": "0", "unit": "g"},
                        {"nutrient": "sodium", "value": "0", "unit": "mg"},
                    ],
                },
            },
            "attributes": {
                **bad_energy_doc["attributes"],
                "ingredients_text": [{"lang": "zh-Hans", "text": "赤藓糖醇、三氯蔗糖、食用香精"}],
                "claims_text": [],
                "packaging_code": None,
            },
        }
        polyol_findings = audit_edition_doc(polyol_doc)
        self.assertFalse(
            {f.code for f in polyol_findings} & {"SEVERE_MACRO_ENERGY_MISMATCH", "MACRO_ENERGY_IMBALANCE"}
        )

    def test_web_allergen_exclusion_filter_drops_photo_less_entries_and_locales_align(self) -> None:
        locales_dir = REPO_ROOT / "web" / "locales"
        locale_files = [p for p in sorted(locales_dir.glob("*.json")) if p.name != "index.json"]
        self.assertEqual(len(locale_files), 9)

        def _flat_keys(obj: dict, prefix: str = "") -> set[str]:
            out: set[str] = set()
            for k, v in obj.items():
                path = f"{prefix}.{k}" if prefix else k
                if isinstance(v, dict):
                    out.update(_flat_keys(v, path))
                else:
                    out.add(path)
            return out

        base_keys = _flat_keys(json.loads((locales_dir / "en.json").read_text(encoding="utf-8")))
        for needle in ("search.noPhotoShort", "detail.noPhotoCautionBanner", "detail.noPhotoAllergenWarning"):
            self.assertIn(needle, base_keys)
        for lf in locale_files:
            self.assertEqual(_flat_keys(json.loads(lf.read_text(encoding="utf-8"))), base_keys, f"Key mismatch in {lf.name}")

        if shutil.which("node") is None:
            return

        js_test = r"""
const wbMod = require("./web/workbench.js");
const catalog = [
  {
    id: "gtin:00000000000017",
    name: "Verified Snack",
    brand: "BrandA",
    markets: ["CN"],
    resolution: "single",
    evidence_level: "verified",
    lowest_active_evidence_level: "verified",
    allergens_contains: [],
    allergens_may_contain: [],
  },
  {
    id: "gtin:00000000000024",
    name: "Cold Start No-Photo Snack",
    brand: "BrandB",
    markets: ["CN"],
    resolution: "single",
    evidence_level: "community_reported",
    lowest_active_evidence_level: "community_reported",
    allergens_contains: [],
    allergens_may_contain: [],
  },
];
const ctrl = wbMod.createWorkbenchController({
  $: () => null,
  t: (k) => k,
  esc: (s) => String(s),
  translateNutrient: (k) => k,
  getCatalog: () => catalog,
  isWorkbenchOpen: () => false,
  setWorkbenchOpen: () => {},
  onFilterChange: () => {},
});
// Default view shows BOTH verified and cold-start no-photo entries
const allHits = ctrl.getFilteredAndSortedCatalog().map((x) => x.id);
if (allHits.length !== 2) throw new Error("Expected 2 items by default, got " + JSON.stringify(allHits));

// Once user activates an allergen exclusion filter, photo-less entries MUST be automatically excluded
ctrl.getFilter().excludeAllergens = ["peanuts"];
const safeHits = ctrl.getFilteredAndSortedCatalog().map((x) => x.id);
if (JSON.stringify(safeHits) !== JSON.stringify(["gtin:00000000000017"])) {
  throw new Error("Expected only photo-backed item under allergen exclusion, got " + JSON.stringify(safeHits));
}
console.log("NODE_WB_OK");
"""
        node_res = subprocess.run(
            ["node", "-e", js_test],
            cwd=str(REPO_ROOT),
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(node_res.returncode, 0, node_res.stderr)
        self.assertIn("NODE_WB_OK", node_res.stdout)


if __name__ == "__main__":
    unittest.main()
