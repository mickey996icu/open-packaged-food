# Label Capture & Data Modeling Guide (`opf` v0.3)

**[English](CAPTURE-AND-MODELING-GUIDE.md) | [简体中文](CAPTURE-AND-MODELING-GUIDE.zh-CN.md)** · **[Back to Contributing](../CONTRIBUTING.md)** · **[Agent Skill Spec](../skills/opf/SKILL.md)**

This guide documents the **7 manual review gates**, **cropping & redaction rules for compact/irregular packaging**, **edge-case modeling conventions across jurisdictions**, and **troubleshooting for `opf validate` / `opf audit`** when contributing to `opf-media` and `opf-data`.

---

## 1. Seven Review Gates & Acceptance Boundaries

Automated CI (`validate`, `validate-media`, `check-media-refs`, `check-pr-meta`) checks schema, hashes, and DCO sign-offs; reviewers visually inspect every WebP crop against the JSON record:

| # | Rejection Gate (Changes Requested) | Accepted Boundary (Merge-Ready) |
| :--- | :--- | :--- |
| **1. Cover Art & Privacy** | Full front-of-pack commercial cover artwork, e-commerce renders, faces/fingers, store receipts/prices, or unredacted **day-precision** lot/expiry inkjet stamps. | Functional text crops only; day-precision stamps covered with a solid block (keeping `YYYY-MM` month visible is welcome), zero EXIF/XMP chunks. |
| **2. Legibility & Edge Clipping** | Blurry/over-compressed text, or **camera framing cuts off** ingredients, nutrient numbers, standards, or party names. | Sharp legible text; **minor factory heat-seal or fold clipping (`≤ 1/4` character height)** on outer margins is accepted when remaining strokes are unambiguously readable (and corroborated by `SC` / context). |
| **3. Accurate `region` Tag** | Labeling a photo without a barcode as `barcode_net_content`, or labeling a full back panel as `other`. | Tagged with the exact `region` from the 7-value table below (barcode-free net-weight or product-name corner crops use `other`). |
| **4. 100% Verbatim Evidence** | Copying net weight or claims from web listings without a crop, rewriting printed numbers, or fabricating all-zero nutrient tables. | Every recorded field appears verbatim in submitted crops; leave `"net_content": []` empty when back-only crops carry no net weight. |
| **5. Zero Transcription Errors** | Typos in ingredients, missing printed allergens/`SC`/standards, or placing corporate/tax IDs in `parties[].license`. | Exact transcription of ingredients, allergens, standards, and parties; corporate/tax IDs (SSM/UEN/CNPJ) stay in `parties[].name`. |
| **6. Import Stickers & GTINs** | Splicing an import over-sticker name onto the foreign base nutrition panel, or using a synthetic `opf:` ID when a GTIN barcode exists. | Import compliance stickers get their own market track (e.g. `HK/default` + `HK/CFS-132W`) recorded entirely from the sticker; `opf:` IDs require confirming no GTIN exists anywhere on the pack. |
| **7. Photo Evidence** | External PR submitting photo-less `community_report` claiming `GB28050-2025`, marketing `claims_text`, `packaging_code`, or logical gaps. | Community submissions include `label_photo` WebP crops; maintainer cold-start photo-less compilations record pure factual fields only (zero web images, zero marketing `claims_text`, no `vintage_month`/`packaging_code`, passing macro-energy checks). |

---

## 2. Seven `region` Tags & Special Packaging Cropping Rules

### 2.1 Standard `region` Selection Table

| `region` Value | Expected Crop Content | Common Pitfall |
| :--- | :--- | :--- |
| `nutrition_table` | Standalone Nutrition Facts panel (basis header, nutrient values, NRV%/%DV, rounding footnotes) | If the crop also frames the full ingredients & manufacturer panel, split crops or use `full_back_label`. |
| `ingredients_box` | Verbatim ingredients list (may include an immediately adjacent allergen line) | Do not clip trailing additives or percentage qualifiers. |
| `allergen_statement` | Standalone allergen box (e.g. `Contains: ...`, `ALÉRGICOS: CONTÉM...`) | Skip a separate crop if already clearly captured inside `ingredients_box`. |
| `manufacturer_block` | Commissioner/manufacturer/importer names, addresses, origin, standard code, `SC` license, shelf life, storage | Redact day-level inkjet digits using the solid-block rule below. |
| `barcode_net_content` | **Must include the printed barcode** (optionally alongside adjacent net content text) | **Never** tag a barcode-free `"Net Wt 227g"` text snippet as `barcode_net_content` (use `other`). |
| `full_back_label` | Single-panel factual back/lid layout containing ingredients, nutrition, and party/barcode text together | If a central commercial illustration sits inside a ring of text, mask the central artwork with a solid white/gray block first. |
| `other` | Tight corner **product name / brand** text strip, **barcode-free net content** snippet, special indicator table, or FOP warning badge (`ALTO EM ...`) | Never use `other` to smuggle a full front-of-pack cover photo. |

### 2.2 Three Common Difficult Packaging Layouts

1. **Circular / Single-Lid Layouts Surrounding Central Artwork (e.g. Yogurt Foil Lids, Mini Cups)**:
   - **Recommended**: Shoot the lid flat, crop tightly around the outer text ring, and place an **opaque solid white or neutral-gray block** over the central commercial illustration/photo (**never touching any text strokes**); tag as `region: "full_back_label"`.
   - **Avoid**: Slicing curved text into 3–4 tiny narrow strips (breaks reading continuity and triggers `LOW_RES_BLURRY_CROP` warnings).
2. **Side Panel Has Full Nutrition/Ingredients/Barcode, While Brand/Name/Net Weight Sit on a Full-Bleed Front Photo (e.g. Butter Blocks, Chocolate Bars)**:
   - **Brand & Product Name (Required)**: Crop the side factual panels normally; if the side panel omits brand/product name completely, take a **tight text-only ROI crop (`4–8px` padding around the letters, excluding the hero food photography)** from the front corner and tag it `region: "other"`.
   - **Net Content (Optional)**: Either take a tight text-only ROI snippet around `"227g"` (`region: "other"`), or—if only the side panel was photographed—set `"net_content": []` and omit `attributes.net_content_label` (`per 100g`/`100ml` stays exact while whole-pack `per_unit` is cleanly omitted).
3. **Day-Precision Lot / Date Stamp Redaction ("Keep Month, Mask Day")**:
   - When an inkjet stamp prints `2026/08/15 14:22 B2` across a text block, mask `/15 14:22 B2` with a solid rectangle while leaving `2026/08` visible to support `evidence[].vintage_month: "2026-08"` (or mask the entire stamp line and omit `vintage_month`).

---

## 3. Edge-Case Data Modeling Rules

### 3.1 Regulatory Profile Selection (`core.regulatory_profile`)

- **China Mainland (`CN`)**: Use **`"CN/GB28050-2025"`** whenever the panel follows the **1+6 mandatory framework** (declaring both `fat_saturated` and `sugars_total`) or prints `儿童青少年应避免过量摄入盐油糖` (note: under GB 28050-2025 Table 1, the `0` bound for `fat_total` is `≤ 0.5g/100g`, whereas **`fat_saturated` is `≤ 0.1g/100g`**). Use **`"CN/GB28050-2011"`** for legacy 1+4 panels.
- **Other Supported Jurisdictions**: `HK/CFS-132W` (1+7, `HK/default`), `SG/SFA-FR` (`SG/default`), `MY/MOH-R18B` (1+5, `MY/default`), `KR/MFDS-2024` (9 nutrients, `KR/default`), `BR/ANVISA-429` (Portuguese `pt`, `BR/default`), `AU/FSANZ-1.2.8` (transcribe the `100g`/`100mL` column + `serving_size`, `AU/default` or `NZ/default`), `US/FDA-NLEA`, `JP/CAA-2015`, `EU/1169-2011`. Always populate `core.serving_size` whenever `nutrition_declared.basis.unit` is `"serving"`.

### 3.2 Statutory "Zero-Threshold" Rounding Where `Sub-Nutrient > Total` (Transcribe Verbatim)

- **Real-world case**: Under `CN/GB28050-2025`, a gummy with `0.3g` total fat (`≤ 0.5g` zero threshold) and `0.2g` saturated fat (`> 0.1g` zero threshold) lawfully prints **`Fat: 0 g`** and **`—Saturated fat: 0.2 g`** (`0.2g > 0g`).
- **Standard rule**:
  1. **Transcribe printed numbers verbatim** (`"fat_total": "0"`, `"fat_saturated": "0.2"`). **Never** alter `0` to `0.5` or drop the sub-nutrient row.
  2. No custom field is needed: `opf normalize` automatically compiles declared `0` total fat into `{"qualifier": "<", "value": "0.5", "unit": "g", "basis": "regulatory_upper_bound"}` with `REGULATORY_ZERO_ROUNDING_ARTIFACT`.
  3. `opf audit` (`v0.3.6+`) emits non-blocking `INFO` (`SUBSET_WITHIN_ZERO_THRESHOLD`) whenever a declared `0` total's statutory zero bound covers the sub-nutrient, and `WARN` (`NUTRIENT_SUBSET_ROUNDING_GAP`) for non-zero rounding-step gaps `≤ 0.5g`.

### 3.3 Complex Ingredient Brackets & Factory-Misprinted Unclosed Brackets

1. **Mid-Word Brackets with Suffixes & Multi-Bracket Qualifiers (`v0.3.6+` Native)**:
   - Mid-word brackets followed by root suffixes (e.g. `番茄丁(块)罐头`, `돼지고기(국산)추출물`) are preserved intact by `opf parse-ingredients`, even when followed by `(≥15%)` or sub-ingredient brackets.
   - Multi-bracket sandwich structures (e.g. `黑松露菌酱(复合调味酱)(≥3%)(双孢蘑菇、水)` or `黑松露菌酱(复合调味酱)(双孢蘑菇、水)(≥3%)`) round-trip out of the box via `opf parse-ingredients`, or via semicolon-joined `"qualifier": "复合调味酱；≥3%"`.
2. **Factory-Misprinted Unclosed Brackets on the Physical Package**:
   - **Standard rule**: The validator enforces balanced brackets. When the physical label itself omits a closing bracket, **insert only the minimal matching closing bracket** (`)` or `）`) at the missing position in `attributes.ingredients_text` without altering any words or numbers, and note `"Physical label omitted closing bracket; minimal matching bracket added"` in `revisions[].reason` or the PR description.

### 3.4 Statutory Nutrition Exemptions & `parties[].license` Scope

- **Exemptions** (see [`draft.exempt-water.json`](../skills/opf/examples/draft.exempt-water.json)): Set `"nutrition_declared": null` + `"nutrition_exemption": {"category": "...", "legal_basis": "..."}` when no panel is printed; put quantitative indicators (mineral ions, dimensionless `pH`, polyphenols) in **`core.special_indicators`** and grade in **`attributes.quality_grade`**.
- **`parties[].license`**: Strictly for food-safety/manufacturing/import regulatory permits (`SC` + 14 digits, GACC `C...`, MFDS report numbers). Keep corporate/tax registration numbers (Malaysia SSM `1415058-W`, Singapore UEN, Brazil CNPJ) inside `parties[].name` and leave `license` omitted.

### 3.5 Standardized Chain Restaurant & Fresh Beverage Official Menu Disclosures (`*-MENU`)

- **Admission Gate**: Strictly limited to standardized chain foodservice / fresh-beverage items where **the brand officially publishes quantitative nutrition data** (see [`draft.chain-menu.json`](../skills/opf/examples/draft.chain-menu.json)). **Never** admit restaurant dishes without official nutrition tables or third-party recipe estimates.
- **ID, Baseline Spec & Profile**: Use `opf:<brand>/<item>/<spec>` targeting the brand's official baseline spec (e.g. `regular`, `medium`) rather than topping permutations. Select `"CN/NHC-MENU"`, `"US/FDA-MENU"`, or `"INTL/CHAIN-MENU"` (pair `INTL/CHAIN-MENU` with an explicit 2-letter market `track`, e.g. `"HK/default"`, `"SG/default"`).
- **Unitless Serving vs. Known Volume/Weight**: When official tables omit serving weight/volume, set `"net_content": []`, omit `core.serving_size`, and use `"basis": {"value": "1", "unit": "serving"}` (compiles `normalized.basis: "1serving"`, excluded from per-100g filters); when cup volume/weight is published (e.g. `470ml`), set `core.serving_size` to compile both `100ml` and `per_unit`.
- **Ingredients, Allergens & Provenance**: Set `"ingredients_text": []` when full ingredients are undisclosed; transcribe any official allergen notice into `core.allergens_declared` + `attributes.allergens_raw_text`; omit marketing `claims_text`; tag `provenance: "maintainer"` (never `"brand_owner"` without a signed `agreement_ref`).

---

## 4. Validation & Audit Diagnostic Quick Reference

| Code / Error Message | Level | Cause & Fix |
| :--- | :--- | :--- |
| `Unclosed bracket` / `Unbalanced closing bracket` | `validate` error | Check for a transcription typo first; if the physical package misprinted an unclosed bracket, add the minimal matching closing bracket in `ingredients_text` and note it in `reason` / PR body. |
| `Ingredient round-trip check failed: uncaptured text` | `validate` error | Regenerate `core.ingredients_tree` with `./open-packaged-food/bin/opf parse-ingredients --lang <lang> --profile <profile> "<text>"`. |
| `SUBSET_WITHIN_ZERO_THRESHOLD` | `audit INFO` | Declared `0` total covers sub-nutrient under the profile's zero-rounding rule; verify photo match and submit as-is. |
| `NUTRIENT_SUBSET_ROUNDING_GAP` | `audit WARN` | `≤ 0.5g` gap from differing integer/decimal rounding steps; double-check digits against photo and note in PR body. |
| `NUTRIENT_SUBSET_EXCEEDS_TOTAL` | `audit ERROR` | Genuine inversion exceeding rounding bounds (check decimal points, row alignment, or `mg` vs `g`). |
| `COMPANY_REG_IN_FOOD_LICENSE` | `audit WARN` | Move corporate/tax registration IDs (SSM/UEN/CNPJ) into `parties[].name` and omit `license`. |
| `DECLARED_ALLERGEN_UNMATCHED_IN_INGREDIENTS` | `audit WARN` | Move precautionary cross-contact items into `may_contain` (not `contains`), or transcribe `attributes.allergens_raw_text` verbatim. |
| `PR_META_ERROR: ... companion opf-media PR URL` | CI error | Open the `opf-media` PR first and paste its real URL into the `opf-data` PR description (remove `<MEDIA_PR_URL>` placeholders). |
