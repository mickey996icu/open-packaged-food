"""Tests for v0.3.5 BR/ANVISA-429 profile, Portuguese (pt) dictionaries/UI, natural_latex, and CNPJ guard."""

from __future__ import annotations

import copy
import tempfile
import unittest
from pathlib import Path

from opf.audit import audit_edition_doc
from opf.builder import build_compact_doc, build_static_api
from opf.ingredients import parse_ingredients_semantic, verify_ingredients_round_trip
from opf.normalize import derive_editions_lifecycle, normalize_edition
from opf.registries import lookup_additive_ins, match_allergens_in_name
from opf.validator import validate_edition_doc
from tests.fixtures import _build_initial_edition, make_product_meta_from_edition


class TestBrAnvisaProfileV035(unittest.TestCase):
    def test_br_anvisa_429_full_and_simplified_panels_gummy_case(self) -> None:
        raw_pt = (
            "Ingredientes: Xarope de glicose, açúcar, água, gelatina, "
            "umectante (glicerina), acidulantes (ácido cítrico, ácido málico), "
            "aromatizantes, espessante (pectina), glaceante (cera de carnaúba), "
            "corantes artificiais (tartrazina, vermelho 40, azul brilhante FCF)."
        )
        nodes_pt = parse_ingredients_semantic(raw_pt, lang="pt", profile_id="BR/ANVISA-429")
        self.assertEqual(verify_ingredients_round_trip(raw_pt, nodes_pt, profile_id="BR/ANVISA-429"), [])

        # Verify Portuguese additive INS mapping & functional classes
        self.assertEqual(lookup_additive_ins("cera de carnaúba"), "903")
        self.assertEqual(lookup_additive_ins("vermelho 40"), "129")
        self.assertEqual(lookup_additive_ins("azul brilhante FCF"), "133")
        self.assertEqual(lookup_additive_ins("ácido cítrico"), "330")

        # Crucial Brazilian mandatory gluten-free statement MUST NOT false-positive gluten_cereals
        self.assertEqual(match_allergens_in_name("NÃO CONTÉM GLÚTEN."), [])
        self.assertEqual(match_allergens_in_name("Sem glúten e zero lactose"), [])
        self.assertEqual(match_allergens_in_name("manteiga de cacau"), [])
        self.assertEqual(match_allergens_in_name("noz-moscada"), [])

        # Real Brazilian allergens including castanha-do-pará, triticale, and látex natural
        self.assertIn("tree_nuts", match_allergens_in_name("castanha-do-pará"))
        self.assertIn("tree_nuts", match_allergens_in_name("castanha-de-caju"))
        self.assertIn("gluten_cereals", match_allergens_in_name("derivados de trigo e triticale"))
        self.assertIn("natural_latex", match_allergens_in_name("PODE CONTER LÁTEX NATURAL"))

        core = {
            "regulatory_profile": "BR/ANVISA-429",
            "net_content": [{"value": "72", "unit": "g"}],
            "serving_size": {"value": "20", "unit": "g"},
            "nutrition_declared": {
                "basis": {"value": "100", "unit": "g"},
                "rows": [
                    {"nutrient": "energy", "value": "335", "unit": "kcal", "nrv_pct": "17"},
                    {"nutrient": "protein", "value": "5.5", "unit": "g", "nrv_pct": "11"},
                    {"nutrient": "fat_total", "value": "0", "unit": "g", "nrv_pct": "0"},
                    {"nutrient": "fat_saturated", "value": "0", "unit": "g", "nrv_pct": "0"},
                    {"nutrient": "fat_trans", "value": "0", "unit": "g", "nrv_pct": "0"},
                    {"nutrient": "carbs_total", "value": "78", "unit": "g", "nrv_pct": "26"},
                    {"nutrient": "sugars_total", "value": "56", "unit": "g"},
                    {"nutrient": "sugars_added", "value": "56", "unit": "g", "nrv_pct": "112"},
                    {"nutrient": "dietary_fiber", "value": "0", "unit": "g", "nrv_pct": "0"},
                    {"nutrient": "sodium", "value": "35", "unit": "mg", "nrv_pct": "2"},
                ],
            },
            "ingredients_tree": [{"lang": "pt", "nodes": nodes_pt}],
            "allergens_declared": {
                "contains": [],
                "may_contain": ["milk", "natural_latex", "soybeans"],
            },
        }
        attrs = {
            "product_name": [{"lang": "pt", "text": "4D Gummy Blocks"}],
            "brand": "AMOS",
            "ingredients_text": [{"lang": "pt", "text": raw_pt}],
            "allergens_raw_text": "ALÉRGICOS: PODE CONTER LEITE, SOJA E LÁTEX NATURAL. NÃO CONTÉM GLÚTEN.",
            "claims_text": ["ALTO EM AÇÚCAR ADICIONADO"],
            "origin": {"country": "CN"},
            "parties": [
                {
                    "role": "importer",
                    "name": "Demo Importadora Ltda. (CNPJ 12.345.678/0001-90)",
                }
            ],
        }
        sha = "c" * 64
        ev = [
            {
                "evidence_id": f"sha256:{sha}",
                "type": "label_photo",
                "region": "full_back_label",
                "cropped_sha256": sha,
                "media_ref": f"opf-media://sha256/{sha}",
                "contributor": "github:br-tester",
                "reported_at": "2026-11-29",
                "vintage_month": "2026-09",
            }
        ]
        ed = _build_initial_edition(
            product_id="gtin:06936756279978",
            edition_id="01JTESTBRANVSA429000000001",
            track="BR/default",
            core=core,
            attributes=attrs,
            evidence=ev,
        )
        self.assertEqual(validate_edition_doc(ed), [])
        findings = audit_edition_doc(ed)
        self.assertEqual([f for f in findings if f.severity in ("ERROR", "WARN")], [])
        # ANVISA IN 75/2020 Anexo IV zero-rounding upper bounds: fat_trans <0.1g, fat_saturated <0.2g
        self.assertEqual(ed["normalized"]["nutrients"]["fat_trans"]["value"], "0.1")
        self.assertEqual(ed["normalized"]["nutrients"]["fat_trans"]["qualifier"], "<")
        self.assertEqual(ed["normalized"]["nutrients"]["fat_saturated"]["value"], "0.2")
        self.assertIn("903", ed["normalized"]["additives_ins"])
        self.assertIn("129", ed["normalized"]["additives_ins"])

        # Simplified declaration (RDC 429 Art. 15 §3º) omitting zero-fat/fiber rows passes without ERROR/WARN
        ed_simp = copy.deepcopy(ed)
        ed_simp["core"]["nutrition_declared"]["rows"] = [
            {"nutrient": "energy", "value": "335", "unit": "kcal", "nrv_pct": "17"},
            {"nutrient": "protein", "value": "5.5", "unit": "g", "nrv_pct": "11"},
            {"nutrient": "carbs_total", "value": "78", "unit": "g", "nrv_pct": "26"},
            {"nutrient": "sugars_total", "value": "56", "unit": "g"},
            {"nutrient": "sugars_added", "value": "56", "unit": "g", "nrv_pct": "112"},
            {"nutrient": "sodium", "value": "35", "unit": "mg", "nrv_pct": "2"},
        ]
        ed_simp["attributes"]["claims_text"].append(
            "Não contém quantidades significativas de gorduras totais, gorduras saturadas, gorduras trans e fibras alimentares."
        )
        normalize_edition(ed_simp)
        self.assertEqual(validate_edition_doc(ed_simp), [])
        self.assertEqual([f for f in audit_edition_doc(ed_simp) if f.severity in ("ERROR", "WARN")], [])

        # Putting Brazilian CNPJ tax ID into parties[].license must trigger COMPANY_REG_IN_FOOD_LICENSE WARN
        ed_bad_cnpj = copy.deepcopy(ed)
        ed_bad_cnpj["attributes"]["parties"] = [
            {"role": "importer", "name": "Demo Importadora Ltda.", "license": "12.345.678/0001-90"}
        ]
        self.assertIn(
            "COMPANY_REG_IN_FOOD_LICENSE",
            [f.code for f in audit_edition_doc(ed_bad_cnpj) if f.severity == "WARN"],
        )

        # Static build & Compact v0.3 schema verification
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "products"
            pdir = root / "gtin" / "693" / "675" / "06936756279978"
            (pdir / "editions").mkdir(parents=True)
            meta = make_product_meta_from_edition(ed)
            import json

            (pdir / "product.json").write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
            (pdir / "editions" / f"{ed['edition_id']}.json").write_text(
                json.dumps(ed, ensure_ascii=False), encoding="utf-8"
            )
            out_site = Path(tmp) / "site"
            build_static_api(root, out_site, allow_empty=False)
            lc = derive_editions_lifecycle([ed])
            compact = build_compact_doc(meta, [ed], {}, lc, "v1/gtin/693/675/06936756279978.full.json")
            self.assertEqual(compact["regulatory_profile"], "BR/ANVISA-429")


if __name__ == "__main__":
    unittest.main()
