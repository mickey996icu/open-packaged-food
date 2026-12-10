"""Pure-stdlib nutrition panel, zero-bound, macro-energy balance, and exemption audit rules for OPF v0.3."""

from __future__ import annotations

import json
import re
from decimal import Decimal, InvalidOperation
from typing import Any, Callable

from opf.audit_lexicon import (
    BR_SIMPLIFIED_PANEL_CLAIM_RE,
    NON_EXACT_LOWER_QUALIFIERS as _NON_EXACT_LOWER_QUALIFIERS,
    NON_EXACT_UPPER_QUALIFIERS as _NON_EXACT_UPPER_QUALIFIERS,
    NUTRITION_CLAIM_RE as _NUTRITION_CLAIM_RE,
    REAL_SUGAR_SOURCE_RE as _REAL_SUGAR_SOURCE_RE,
    SEASONING_HEAD_MASK_RE as _SEASONING_HEAD_MASK_RE,
    SUBSET_NUTRIENT_RULES as _SUBSET_NUTRIENT_RULES,
    SUGAR_INTERFERENCE_MASK_RE as _SUGAR_INTERFERENCE_MASK_RE,
    TEA_COFFEE_FORBIDDEN_ING_RE as _TEA_COFFEE_FORBIDDEN_ING_RE,
    WATER_FORBIDDEN_ING_RE as _WATER_FORBIDDEN_ING_RE,
)
from opf.normalize import (
    canonicalize_special_indicator,
    format_canonical_decimal,
    nutrient_row_sort_key,
)
from opf.registries import get_profile, is_menu_profile

_ZERO_CAL_POLYOL_RE = re.compile(r"赤藓糖醇|阿洛酮糖|erythritol|allulose", re.IGNORECASE)
_LOW_CAL_POLYOL_FIBER_RE = re.compile(
    r"糖醇|木糖醇|山梨糖醇|麦芽糖醇|异麦芽酮糖醇|甘露糖醇|乳糖醇|聚葡萄糖|抗性糊精|菊粉|低聚果糖|低聚异麦芽糖|低聚半乳糖|"
    r"魔芋|卡拉胶|果胶|明胶|阿拉伯胶|黄原胶|海藻酸|琼脂|纤维素|"
    r"polyol|sorbitol|xylitol|maltitol|isomalt|mannitol|lactitol|polydextrose|inulin|dextrin|pectin|carrageenan|konjac",
    re.IGNORECASE,
)
_ALCOHOL_SOURCE_RE = re.compile(
    r"食用酒精|酒精|乙醇|白酒|葡萄酒|朗姆酒|威士忌|白兰地|清酒|黄酒|啤酒|伏特加|金酒|"
    r"alcohol|ethanol|wine|rum|whisky|whiskey|brandy|vodka|sake",
    re.IGNORECASE,
)


def parse_dec(val: Any) -> Decimal | None:
    if val is None or isinstance(val, bool):
        return None
    try:
        d = Decimal(str(val).strip())
        return d if d.is_finite() else None
    except (InvalidOperation, ValueError):
        return None


def basis_to_100_factor(core: dict[str, Any]) -> Decimal | None:
    decl = core.get("nutrition_declared") or {}
    basis = decl.get("basis") or {}
    b_val = parse_dec(basis.get("value"))
    b_unit = str(basis.get("unit") or "").strip().lower()
    if b_val is None or b_val <= 0:
        return None
    if b_unit in ("g", "ml"):
        return Decimal("100") / b_val
    if b_unit in ("kg", "l"):
        return Decimal("100") / (b_val * Decimal("1000"))
    if b_unit == "serving":
        serv = core.get("serving_size") or {}
        s_val = parse_dec(serv.get("value"))
        s_unit = str(serv.get("unit") or "").strip().lower()
        if s_val and s_val > 0:
            if s_unit in ("g", "ml"):
                return Decimal("100") / (b_val * s_val)
            if s_unit in ("kg", "l"):
                return Decimal("100") / (b_val * s_val * Decimal("1000"))
    return None


def _is_lower_bounded_or_exact(row: dict[str, Any]) -> bool:
    return str(row.get("qualifier") or "") not in _NON_EXACT_LOWER_QUALIFIERS


def _is_upper_bounded_or_exact(row: dict[str, Any]) -> bool:
    return str(row.get("qualifier") or "") not in _NON_EXACT_UPPER_QUALIFIERS


def _check_macro_energy_balance(
    *,
    energy_rows: list[dict[str, Any]],
    g_rows: dict[str, tuple[dict[str, Any], Decimal] | None],
    factor: Decimal,
    basis_label: str = "100",
    raw_ing: str,
    claims_joined: str,
    emit_fn: Callable[[str, str, str], None],
) -> None:
    exact_kj_100: Decimal | None = None
    for er in energy_rows:
        if str(er.get("qualifier") or "=") not in ("", "="):
            return
        ev = parse_dec(er.get("value"))
        if ev is None:
            continue
        eu = str(er.get("unit") or "").strip()
        if eu == "kJ":
            exact_kj_100 = ev * factor
            break
        if eu == "kcal" and exact_kj_100 is None:
            exact_kj_100 = ev * Decimal("4.184") * factor

    if exact_kj_100 is None or exact_kj_100 <= Decimal("0"):
        return

    pr_item = g_rows["protein"]
    ft_item = g_rows["fat_total"]
    cb_avail = g_rows["carbs_available"]
    cb_total = g_rows["carbs_total"]
    cb_item = cb_avail or cb_total
    if not (pr_item and ft_item and cb_item):
        return

    pr_lo = pr_item[1] * factor if _is_lower_bounded_or_exact(pr_item[0]) else Decimal("0")
    ft_lo = ft_item[1] * factor if _is_lower_bounded_or_exact(ft_item[0]) else Decimal("0")
    cb_lo = cb_item[1] * factor if _is_lower_bounded_or_exact(cb_item[0]) else Decimal("0")

    pr_hi = (pr_item[1] * factor if _is_upper_bounded_or_exact(pr_item[0]) else pr_lo) + (
        Decimal("0.5") if pr_item[1] == Decimal("0") else Decimal("0.2")
    )
    ft_hi = (ft_item[1] * factor if _is_upper_bounded_or_exact(ft_item[0]) else ft_lo) + (
        Decimal("0.5") if ft_item[1] == Decimal("0") else Decimal("0.2")
    )
    cb_hi = (cb_item[1] * factor if _is_upper_bounded_or_exact(cb_item[0]) else cb_lo) + (
        Decimal("0.5") if cb_item[1] == Decimal("0") else Decimal("0.5")
    )

    fib_100 = (
        g_rows["dietary_fiber"][1] * factor
        if (g_rows["dietary_fiber"] and _is_lower_bounded_or_exact(g_rows["dietary_fiber"][0]))
        else Decimal("0")
    )
    polyol_100 = (
        g_rows["sugar_alcohols"][1] * factor
        if (g_rows.get("sugar_alcohols") and _is_lower_bounded_or_exact(g_rows["sugar_alcohols"][0]))
        else Decimal("0")
    )

    text_pool = f"{raw_ing} {claims_joined}"
    if _ZERO_CAL_POLYOL_RE.search(text_pool):
        carb_min_kj = Decimal("0")
    elif _LOW_CAL_POLYOL_FIBER_RE.search(text_pool) or polyol_100 > Decimal("0"):
        eff_cb = max(Decimal("0"), cb_lo - fib_100 - polyol_100)
        carb_min_kj = eff_cb * Decimal("6") + polyol_100 * Decimal("4")
    else:
        eff_cb = max(Decimal("0"), cb_lo - fib_100) if (cb_avail is None and cb_total is not None) else cb_lo
        carb_min_kj = eff_cb * Decimal("15.5")

    min_est_kj = pr_lo * Decimal("16") + ft_lo * Decimal("35") + carb_min_kj
    max_est_kj = pr_hi * Decimal("18") + ft_hi * Decimal("38") + cb_hi * Decimal("18") + fib_100 * Decimal("9")
    has_alcohol = bool(_ALCOHOL_SOURCE_RE.search(text_pool))

    if min_est_kj >= Decimal("120") and exact_kj_100 < min_est_kj * Decimal("0.42") and (min_est_kj - exact_kj_100) > Decimal("120"):
        emit_fn(
            "ERROR",
            "SEVERE_MACRO_ENERGY_MISMATCH",
            f"标示能量 ({exact_kj_100.quantize(Decimal('0.1'))} kJ/{basis_label}) 远低于宏量营养素理论最低产能 ({min_est_kj.quantize(Decimal('0.1'))} kJ/{basis_label})，疑似误将 kcal 填为 kJ 或抄错行/小数点",
        )
        return
    if not has_alcohol and max_est_kj >= Decimal("15") and exact_kj_100 > max_est_kj * Decimal("2.2") + Decimal("80") and (exact_kj_100 - max_est_kj) > Decimal("200"):
        emit_fn(
            "ERROR",
            "SEVERE_MACRO_ENERGY_MISMATCH",
            f"标示能量 ({exact_kj_100.quantize(Decimal('0.1'))} kJ/{basis_label}) 远高于宏量营养素理论产能上限 ({max_est_kj.quantize(Decimal('0.1'))} kJ/{basis_label})，疑似基准错位或漏抄宏量",
        )
        return
    if min_est_kj >= Decimal("80") and exact_kj_100 < min_est_kj * Decimal("0.65") - Decimal("25") and (min_est_kj - exact_kj_100) > Decimal("60"):
        emit_fn(
            "WARN",
            "MACRO_ENERGY_IMBALANCE",
            f"标示能量 ({exact_kj_100.quantize(Decimal('0.1'))} kJ/{basis_label}) 显著低于宏量估算下界 ({min_est_kj.quantize(Decimal('0.1'))} kJ/{basis_label})，请核对是否漏录糖醇/纤维或抄错数值",
        )
    elif not has_alcohol and exact_kj_100 > max_est_kj * Decimal("1.45") + Decimal("40") and (exact_kj_100 - max_est_kj) > Decimal("80"):
        emit_fn(
            "WARN",
            "MACRO_ENERGY_IMBALANCE",
            f"标示能量 ({exact_kj_100.quantize(Decimal('0.1'))} kJ/{basis_label}) 显著高于宏量估算上界 ({max_est_kj.quantize(Decimal('0.1'))} kJ/{basis_label})，请核对营养表数值是否准确",
        )


def check_nutrition_panel(
    doc: dict[str, Any],
    *,
    pid: str,
    effective_tree_fn: Callable[[dict[str, Any]], list[dict[str, Any]]],
    emit_fn: Callable[[str, str, str], None],
) -> None:
    core = doc.get("core") or {}
    if not isinstance(core, dict):
        return
    attrs = doc.get("attributes") or {}
    raw_ing = " ".join(
        str(it.get("text") or "")
        for it in (attrs.get("ingredients_text") or [])
        if isinstance(it, dict)
    )
    claims_joined = " ".join(str(c) for c in (attrs.get("claims_text") or []) if str(c).strip())

    nc_list = core.get("net_content") or []
    nc_label = str(attrs.get("net_content_label") or "").strip()
    if not nc_list and nc_label:
        emit_fn("ERROR", "NET_CONTENT_LABEL_WITHOUT_QUANTITY",
                f"core.net_content 为空但填写了 attributes.net_content_label={nc_label!r}；无净含量原图证据时两者均须留空")
    if not nc_list and pid.startswith("opf:") and not is_menu_profile(str(core.get("regulatory_profile") or "")):
        spec_seg = pid.split("/")[-1] if "/" in pid else ""
        if re.search(r"[0-9]", spec_seg):
            emit_fn("WARN", "OPF_SPEC_WITHOUT_NET_CONTENT",
                    f"无条码商品 {pid} 的规格段含数值 {spec_seg!r}，但 core.net_content 为空；请确认是否有净含量实拍证据")

    if core.get("nutrition_declared") is None:
        ex = core.get("nutrition_exemption")
        if not isinstance(ex, dict) or not str(ex.get("category") or "").strip():
            emit_fn("ERROR", "MISSING_NUTRITION_EXEMPTION",
                    "core.nutrition_declared 为 null 时必须提供包含有效 category 的 core.nutrition_exemption")
            return
        cat = str(ex["category"]).strip()
        if cat == "packaged_water" and raw_ing.strip():
            m_bad = _WATER_FORBIDDEN_ING_RE.search(raw_ing)
            if m_bad:
                emit_fn("ERROR", "INVALID_NUTRITION_EXEMPTION",
                        f"豁免类别 packaged_water 与配料 {m_bad.group(0)!r} 冲突：含糖/甜味剂/香精/乳/果茶成分的饮品不得按包装饮用水豁免营养成分表")
        elif cat == "tea_coffee_herbs" and raw_ing.strip():
            m_bad = _TEA_COFFEE_FORBIDDEN_ING_RE.search(raw_ing)
            if m_bad:
                emit_fn("ERROR", "INVALID_NUTRITION_EXEMPTION",
                        f"豁免类别 tea_coffee_herbs 与配料 {m_bad.group(0)!r} 冲突：含添加糖/乳制品/植脂末的产品不得按纯茶/咖啡豁免营养成分表")
        elif cat == "single_ingredient_unprocessed":
            max_top = max(
                (len(le.get("nodes") or []) for le in effective_tree_fn(doc) if isinstance(le, dict)),
                default=0,
            )
            if max_top >= 2:
                emit_fn("WARN", "SUSPICIOUS_NUTRITION_EXEMPTION",
                        f"声明 single_ingredient_unprocessed 豁免，但配料树含 {max_top} 项顶层原料，请核实是否确属单一原料未加工豁免")
        elif cat in ("small_package_area", "small_daily_intake", "general_unclaimed_exempt"):
            emit_fn("INFO", "VERIFY_EXEMPTION_EVIDENCE",
                    f"声明 {cat} 法定豁免，请对照原图确认外包装确未印刷营养成分表且符合当地免标/面积/食用量条件")

        m_claim = _NUTRITION_CLAIM_RE.search(claims_joined)
        if m_claim:
            emit_fn("WARN", "EXEMPT_WITH_NUTRITION_CLAIM",
                    f"豁免营养成分表记录同时含疑似营养声称 {m_claim.group(0)!r}；依 GB 28050 作营养声称通常丧失豁免资格，请看图核实")
        return

    profile_id = str(core.get("regulatory_profile") or "")
    rows = [r for r in ((core.get("nutrition_declared") or {}).get("rows") or []) if isinstance(r, dict)]
    by_nid: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        if isinstance(row.get("nutrient"), str):
            by_nid.setdefault(row["nutrient"], []).append(row)

    try:
        profile_doc = get_profile(profile_id)
    except KeyError:
        profile_doc = {}

    mandatory = (
        ["energy", "fat_total", "sodium", "carbs_total", "protein"]
        if profile_id == "US/FDA-NLEA"
        else list(profile_doc.get("mandatory_nutrients", []))
    )

    missing: list[str] = []
    for nid in mandatory:
        if profile_id in ("HK/CFS-132W", "SG/SFA-FR", "MY/MOH-R18B") and nid == "carbs_available":
            if "carbs_available" not in by_nid and "carbs_total" not in by_nid:
                missing.append("carbs_available/carbs_total")
        elif profile_id == "BR/ANVISA-429" and nid == "carbs_total":
            if "carbs_total" not in by_nid and "carbs_available" not in by_nid:
                missing.append("carbs_total/carbs_available")
        elif nid not in by_nid:
            missing.append(nid)
    if missing:
        if profile_id == "BR/ANVISA-429" and "energy" not in missing and "carbs_total/carbs_available" not in missing:
            claims_pool = f"{claims_joined} {attrs.get('usage_text') or ''}".strip()
            if not BR_SIMPLIFIED_PANEL_CLAIM_RE.search(claims_pool):
                emit_fn("INFO", "BR_SIMPLIFIED_PANEL_CHECK",
                        f"BR/ANVISA-429 省略了 {', '.join(missing)}；请对照原图确认是否印有 RDC 429 Art. 15 §3º 简化营养声明 (Não contém quantidades significativas de...)")
        else:
            emit_fn("ERROR", "MISSING_MANDATORY_NUTRIENTS",
                    f"{profile_id} 缺少必填营养素行: {', '.join(missing)}")

    def _first_g(nid: str) -> tuple[dict[str, Any], Decimal] | None:
        for r in by_nid.get(nid, []):
            if str(r.get("unit") or "") == "g":
                v = parse_dec(r.get("value"))
                if v is not None:
                    return r, v
        return None

    factor = basis_to_100_factor(core)
    decl_basis = (core.get("nutrition_declared") or {}).get("basis") or {}
    b_val = parse_dec(decl_basis.get("value"))
    b_unit = str(decl_basis.get("unit") or "").strip().lower()
    panel_scale = (
        factor
        if factor is not None
        else ((Decimal("1") / b_val) if (is_menu_profile(profile_id) and b_unit == "serving" and b_val and b_val > 0) else None)
    )
    scale_label = "100" if factor is not None else "1serving"
    z_serv = profile_doc.get("zero_thresholds_per_serving") or {}
    z_100 = profile_doc.get("zero_thresholds_per_100") or {}

    def _zero_bound_g(nid: str) -> Decimal | None:
        alt = "carbs_available" if nid == "carbs_total" else ("carbs_total" if nid == "carbs_available" else None)
        if b_unit == "serving" and b_val and b_val > 0 and (nid in z_serv or (alt and alt in z_serv)):
            d = parse_dec(z_serv.get(nid) or (z_serv.get(alt) if alt else None))
            return (d * b_val) if d is not None else None
        if z_serv and not z_100 and factor is not None and factor != Decimal("1") and (nid in z_serv or (alt and alt in z_serv)):
            return parse_dec(z_serv.get(nid) or (z_serv.get(alt) if alt else None))
        if factor is not None and factor > 0 and (nid in z_100 or (alt and alt in z_100)):
            d = parse_dec(z_100.get(nid) or (z_100.get(alt) if alt else None))
            return (d / factor) if d is not None else None
        return None

    def _emit_subset_violation(sub_val: Decimal, tot_row: dict[str, Any], tot_val: Decimal, tot_key: str, desc: str) -> None:
        tot_qual = str(tot_row.get("qualifier") or "=")
        if tot_val == Decimal("0") and tot_qual == "=":
            zb = _zero_bound_g(tot_key)
            if zb is not None and sub_val <= zb:
                emit_fn("INFO", "SUBSET_WITHIN_ZERO_THRESHOLD",
                        f"{desc}，处于 {profile_id} 总项“0”界限值 (≤{format_canonical_decimal(zb)}g) 修约范围内；请对照实拍图确认原表如实印刷")
                return
        gap = sub_val - tot_val
        if tot_val > Decimal("0") and tot_qual == "=" and gap <= Decimal("0.5") and (factor is None or gap * factor <= Decimal("1.0")):
            emit_fn("WARN", "NUTRIENT_SUBSET_ROUNDING_GAP",
                    f"{desc}，疑似总项与子项修约间隔不同所致尾差；请对照原图核实是否原表印刷如此")
            return
        emit_fn("ERROR", "NUTRIENT_SUBSET_EXCEEDS_TOTAL", desc)

    g_rows = {k: _first_g(k) for k in (
        "protein", "fat_total", "fat_saturated", "fat_trans",
        "carbs_available", "carbs_total", "sugars_total", "sugars_added", "sugar_alcohols", "dietary_fiber",
    )}
    for sub_key, tot_key, label in _SUBSET_NUTRIENT_RULES:
        sub_item, tot_item = g_rows[sub_key], g_rows[tot_key]
        if (
            sub_item and tot_item
            and _is_lower_bounded_or_exact(sub_item[0])
            and _is_upper_bounded_or_exact(tot_item[0])
            and sub_item[1] > tot_item[1]
        ):
            _emit_subset_violation(
                sub_item[1], tot_item[0], tot_item[1], tot_key,
                f"{label} ({sub_item[1]}g) 大于 {tot_key} ({tot_item[1]}g)",
            )

    fat_tot, fat_sat, fat_trans = g_rows["fat_total"], g_rows["fat_saturated"], g_rows["fat_trans"]
    if (
        fat_tot and fat_sat and fat_trans
        and _is_lower_bounded_or_exact(fat_sat[0])
        and _is_lower_bounded_or_exact(fat_trans[0])
        and _is_upper_bounded_or_exact(fat_tot[0])
        and fat_sat[1] <= fat_tot[1] and fat_trans[1] <= fat_tot[1]
        and (fat_sat[1] + fat_trans[1]) > fat_tot[1]
    ):
        _emit_subset_violation(
            fat_sat[1] + fat_trans[1], fat_tot[0], fat_tot[1], "fat_total",
            f"饱和脂肪+反式脂肪 ({fat_sat[1]}+{fat_trans[1]}g) 大于总脂肪 ({fat_tot[1]}g)",
        )

    energy_rows = by_nid.get("energy", [])
    if energy_rows and panel_scale is not None:
        all_zero = all((parse_dec(r.get("value")) == Decimal("0")) and _is_upper_bounded_or_exact(r) for r in energy_rows)
        if all_zero:
            pr_val = g_rows["protein"][1] if (g_rows["protein"] and _is_lower_bounded_or_exact(g_rows["protein"][0])) else Decimal("0")
            ft_val = fat_tot[1] if (fat_tot and _is_lower_bounded_or_exact(fat_tot[0])) else Decimal("0")
            carb_item = g_rows["carbs_available"] or g_rows["carbs_total"]
            cb_val = carb_item[1] if (carb_item and _is_lower_bounded_or_exact(carb_item[0])) else Decimal("0")
            est_kj = (pr_val * Decimal("17") + ft_val * Decimal("37") + cb_val * Decimal("17")) * panel_scale
            if est_kj > Decimal("25"):
                emit_fn("ERROR", "ZERO_ENERGY_WITH_MACROS",
                        f"标注能量为 0，但实报产能宏量折算每 {scale_label} 约 {est_kj.quantize(Decimal('0.1'))} kJ")
        else:
            _check_macro_energy_balance(
                energy_rows=energy_rows,
                g_rows=g_rows,
                factor=panel_scale,
                basis_label=scale_label,
                raw_ing=raw_ing,
                claims_joined=claims_joined,
                emit_fn=emit_fn,
            )

    sugars = g_rows["sugars_total"]
    if sugars and factor is not None and _is_lower_bounded_or_exact(sugars[0]):
        sugars_per_100 = sugars[1] * factor
        if sugars_per_100 >= Decimal("5"):
            masked = _SUGAR_INTERFERENCE_MASK_RE.sub(" ", _SEASONING_HEAD_MASK_RE.sub(" ", raw_ing))
            if raw_ing.strip() and not _REAL_SUGAR_SOURCE_RE.search(masked):
                emit_fn("WARN", "HIGH_SUGAR_NO_SUGAR_SOURCE",
                        f"实报糖含量较高 ({sugars_per_100.quantize(Decimal('0.1'))}g/100)，但配料文本中未检索到明显糖源（已屏蔽调味料词头与酸味剂/糖醇干扰词），请核对是否漏抄配料")


def canonical_nutrition_signature(doc: dict[str, Any]) -> str:
    """Return a canonical JSON string for packaging_code + nutrition cross-product deduplication."""
    core = doc.get("core") or {}
    raw_decl = core.get("nutrition_declared")
    if raw_decl is None:
        ex = core.get("nutrition_exemption") or {}
        inds = sorted(
            [
                canonicalize_special_indicator(it)
                for it in (core.get("special_indicators") or [])
                if isinstance(it, dict)
            ],
            key=lambda x: json.dumps(x, ensure_ascii=False, sort_keys=True, separators=(",", ":")),
        )
        return json.dumps(
            {
                "nutrition_declared": None,
                "nutrition_exemption": {"category": str(ex.get("category") or "").strip()},
                "special_indicators": inds,
            },
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        )
    decl = raw_decl if isinstance(raw_decl, dict) else {}
    basis = decl.get("basis") or {}
    rows_out: list[dict[str, Any]] = []
    for row in sorted((decl.get("rows") or []), key=nutrient_row_sort_key):
        if not isinstance(row, dict):
            continue
        item: dict[str, Any] = {
            "nutrient": str(row.get("nutrient") or ""),
            "value": format_canonical_decimal(row.get("value", "0")),
            "unit": str(row.get("unit") or ""),
        }
        if row.get("qualifier") and row.get("qualifier") != "=":
            item["qualifier"] = str(row["qualifier"])
        if row.get("nrv_pct") is not None:
            item["nrv_pct"] = format_canonical_decimal(row["nrv_pct"])
        rows_out.append(item)
    b_sig = {
        "value": format_canonical_decimal(basis.get("value", "0")) if basis.get("value") is not None else "",
        "unit": str(basis.get("unit") or ""),
    }
    return json.dumps({"basis": b_sig, "rows": rows_out}, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
