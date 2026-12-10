"""Deep semantic, regulatory, label-quality, and cross-product audit engine for OPF v0.3."""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from opf.audit_lexicon import (
    ADDR_PROVINCE_RE as _ADDR_PROVINCE_RE,
    BR_SIMPLIFIED_PANEL_CLAIM_RE,
    CN_PROVINCE_CODES,
    COMPANY_REG_NO_RE,
    COMPOUND_ALLERGEN_CARRIER_RE,
    FOREIGN_REG_LICENSE_RE,
    INDICATOR_MODIFIERS,
    NO_BARCODE_PROOF_RE as _NO_BARCODE_PROOF_RE,
    NON_ADMIN_ZONE_SUFFIX_RE as _NON_ADMIN_ZONE_SUFFIX_RE,
    PRECAUTIONARY_ALLERGEN_SPLIT_RE,
    PURE_ASCII_LATIN_RE as _PURE_ASCII_LATIN_RE,
    REGIONAL_NO_INS_ADDITIVES,
    SC_LICENSE_RE,
    STREET_SUFFIX_RE as _STREET_SUFFIX_RE,
    TRUNCATED_SUFFIX_RE as _TRUNCATED_SUFFIX_RE,
)
from opf.audit_nutrition import (
    basis_to_100_factor as _basis_to_100_factor,
    canonical_nutrition_signature,
    check_nutrition_panel,
)
from opf.ingredients import FUNCTIONAL_CLASS_TERMS, parse_ingredients_semantic
from opf.media import inspect_webp_bytes
from opf.registries import is_menu_profile, lookup_additive_ins, match_allergens_in_name
from opf.validator import public_image_sha

_STATUTORY_MANDATORY_CLAIM_RE = re.compile(
    r"^(?:儿童青少年应避免过量摄入盐油糖[。.!！]?|ALTO\s+EM\s+.+)",
    re.IGNORECASE,
)


@dataclass
class AuditFinding:
    """Structured diagnostic emitted by the OPF audit engine."""

    severity: str  # "ERROR" | "WARN" | "INFO"
    code: str
    product_id: str
    edition_id: str | None
    path: str
    message: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    def format_line(self) -> str:
        target = f"{self.product_id} ({self.edition_id})" if self.edition_id else self.product_id
        return f"[{self.severity}] {self.code} {target} [{self.path}]: {self.message}"


def _emit(
    findings: list[AuditFinding],
    severity: str,
    code: str,
    pid: str,
    eid: str | None,
    path: str,
    message: str,
) -> None:
    findings.append(AuditFinding(severity=severity, code=code, product_id=pid, edition_id=eid, path=path, message=message))


def _extract_address_province(address: str) -> str | None:
    cleaned = address.strip()
    m = _ADDR_PROVINCE_RE.match(cleaned) if cleaned else None
    if not m:
        return None
    prov, suffix, tail = m.group("prov"), m.group("suffix"), cleaned[m.end() :]
    if not suffix and _STREET_SUFFIX_RE.match(tail):
        return None
    return prov


def _check_parties_and_sc(
    doc: dict[str, Any], *, pid: str, eid: str | None, path: str, findings: list[AuditFinding]
) -> None:
    core = doc.get("core") or {}
    attrs = doc.get("attributes") or {}
    profile_id = str(core.get("regulatory_profile") or "")
    origin_country = str((attrs.get("origin") or {}).get("country") or "").strip().upper()
    parties = [p for p in (attrs.get("parties") or []) if isinstance(p, dict)]
    is_cn_domestic = profile_id.startswith("CN/") and origin_country in ("", "CN")
    is_menu = is_menu_profile(profile_id)

    for idx, party in enumerate(parties):
        role = str(party.get("role") or "")
        name = str(party.get("name") or "").strip()
        lic = str(party.get("license") or "").strip()
        addr = str(party.get("address") or "").strip()
        if not lic or FOREIGN_REG_LICENSE_RE.match(lic):
            continue
        if lic.upper().startswith(("SC", "QS")) or (is_cn_domestic and not is_menu and role == "manufacturer"):
            if not SC_LICENSE_RE.match(lic):
                _emit(findings, "ERROR", "INVALID_SC_FORMAT", pid, eid, path,
                      f"parties[{idx}] ({name or role}) 生产许可证格式非法 {lic!r}，须为 SC + 14 位数字")
                continue
            prov_code, city_code, county_code = lic[5:7], lic[7:9], lic[9:11]
            expected_prov = CN_PROVINCE_CODES.get(prov_code)
            if expected_prov is None:
                _emit(findings, "WARN", "SC_UNKNOWN_PROVINCE", pid, eid, path,
                      f"parties[{idx}] 许可证 {lic} 省码 {prov_code!r} 未在 GB/T 2260 省级代码表中")
            else:
                if city_code == "00" and prov_code not in {"11", "12", "31", "50"} and county_code != "90":
                    _emit(findings, "WARN", "SC_SUSPICIOUS_ADMIN_CODE", pid, eid, path,
                          f"parties[{idx}] 许可证 {lic} 市级区划码为 '00'，请核对是否错抄")
                addr_prov = _extract_address_province(addr) if addr else None
                if addr_prov and addr_prov != expected_prov:
                    _emit(findings, "ERROR", "SC_PROVINCE_MISMATCH", pid, eid, path,
                          f"parties[{idx}] 许可证 {lic} 省码 {prov_code}({expected_prov}) 与同条地址省份 {addr_prov!r} 矛盾")
        elif COMPANY_REG_NO_RE.match(lic):
            _emit(findings, "WARN", "COMPANY_REG_IN_FOOD_LICENSE", pid, eid, path,
                  f"parties[{idx}] ({name or role}) 的 license={lic!r} 疑似商事/公司注册号而非食品生产卫生许可；请随原文保留在 name 中并清空 license")
        else:
            _emit(findings, "INFO", "VERIFY_FOREIGN_LICENSE_SEMANTICS", pid, eid, path,
                  f"parties[{idx}] ({name or role}) 填写了境外/特殊证照号 {lic!r}；请对照原图确认其为食品生产/卫生监管许可而非公司商事注册号")

    if not is_cn_domestic or is_menu:
        return
    manufacturers = [p for p in parties if p.get("role") == "manufacturer"]
    importers = [p for p in parties if p.get("role") == "importer"]
    if not manufacturers and not importers:
        _emit(findings, "WARN", "CN_MISSING_MANUFACTURER", pid, eid, path,
              "CN 法规记录缺少 manufacturer（或 importer）主体信息")
        return
    ex_cat = str(((core.get("nutrition_exemption") or {}).get("category")) or "").strip()
    stds_upper = [str(s).strip().upper() for s in (attrs.get("product_standard") or [])]
    is_primary_agri = (ex_cat == "single_ingredient_unprocessed") or any(
        s.startswith(("GB 2749", "GB 2762", "GB 2763", "NY/", "GH/T")) for s in stds_upper
    )
    for idx, mfg in enumerate(manufacturers):
        m_lic = str(mfg.get("license") or "").strip()
        if FOREIGN_REG_LICENSE_RE.match(m_lic):
            continue
        m_name = str(mfg.get("name") or f"manufacturer[{idx}]").strip()
        m_addr = str(mfg.get("address") or "").strip()
        if not m_addr:
            _emit(findings, "WARN", "CN_MANUFACTURER_MISSING_ADDRESS", pid, eid, path,
                  f"CN 生产商 {m_name!r} 缺少 address 厂址")
        elif _TRUNCATED_SUFFIX_RE.search(m_addr) or (m_addr.endswith("区") and not _NON_ADMIN_ZONE_SUFFIX_RE.search(m_addr)):
            _emit(findings, "WARN", "CN_MANUFACTURER_TRUNCATED_ADDRESS", pid, eid, path,
                  f"CN 生产商 {m_name!r} 地址疑似截断至行政区县层级: {m_addr!r}")
        if not m_lic:
            if is_primary_agri:
                _emit(findings, "INFO", "CN_AGRI_VERIFY_NO_SC", pid, eid, path,
                      f"疑似初级食用农产品，CN 生产商 {m_name!r} 未填 SC 编号；请看图确认外包装确未印 SC 证")
            else:
                _emit(findings, "WARN", "CN_MANUFACTURER_MISSING_SC", pid, eid, path,
                      f"CN 生产商 {m_name!r} 缺少 SC 生产许可证编号")


def _walk_ingredient_nodes(nodes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    collected: list[dict[str, Any]] = []
    for node in nodes:
        if not isinstance(node, dict):
            continue
        collected.append(node)
        if isinstance(node.get("children"), list):
            collected.extend(_walk_ingredient_nodes(node["children"]))
    return collected


def _effective_ingredients_tree(doc: dict[str, Any]) -> list[dict[str, Any]]:
    core = doc.get("core") or {}
    tree = core.get("ingredients_tree")
    if isinstance(tree, list) and tree:
        return tree
    profile_id = str(core.get("regulatory_profile") or "CN/GB28050-2011")
    parsed: list[dict[str, Any]] = []
    for item in (doc.get("attributes") or {}).get("ingredients_text") or []:
        if isinstance(item, dict) and item.get("lang") and item.get("text"):
            try:
                nodes = parse_ingredients_semantic(str(item["text"]), lang=str(item["lang"]), profile_id=profile_id)
                parsed.append({"lang": str(item["lang"]), "nodes": nodes})
            except Exception:
                continue
    return parsed


def _check_ingredients_and_allergens(
    doc: dict[str, Any], *, pid: str, eid: str | None, path: str, findings: list[AuditFinding]
) -> None:
    core = doc.get("core") or {}
    attrs = doc.get("attributes") or {}
    all_nodes: list[dict[str, Any]] = []
    for lang_entry in _effective_ingredients_tree(doc):
        if isinstance(lang_entry, dict) and isinstance(lang_entry.get("nodes"), list):
            all_nodes.extend(_walk_ingredient_nodes(lang_entry["nodes"]))

    inferred: set[str] = set()
    candidates: list[str] = []
    seen: set[str] = set()
    for node in all_nodes:
        inferred.update(str(a) for a in (node.get("allergens") or []))
        name = str(node.get("name") or "").strip()
        if name:
            inferred.update(match_allergens_in_name(name))
        low_name = name.lower()
        if (
            node.get("is_additive") is True and not node.get("ins") and not node.get("children")
            and name and low_name not in FUNCTIONAL_CLASS_TERMS
            and low_name not in REGIONAL_NO_INS_ADDITIVES
            and lookup_additive_ins(name) is None
            and "添加剂" not in name and "添加劑" not in name and name not in seen
        ):
            seen.add(name)
            candidates.append(name)

    declared = ((core.get("allergens_declared") or {}).get("contains")) or []
    unmatched = [str(a) for a in declared if str(a) not in inferred]
    if unmatched:
        raw_alg_text = str(attrs.get("allergens_raw_text") or "").strip()
        contains_clause = PRECAUTIONARY_ALLERGEN_SPLIT_RE.split(raw_alg_text, maxsplit=1)[0] if raw_alg_text else ""
        stmt_matched = set(match_allergens_in_name(contains_clause)) if contains_clause else set()
        raw_ing_joined = " ".join(
            str(it.get("text") or "")
            for it in (attrs.get("ingredients_text") or [])
            if isinstance(it, dict)
        )
        has_compound_carrier = bool(COMPOUND_ALLERGEN_CARRIER_RE.search(raw_ing_joined))

        plausible: list[str] = []
        suspicious: list[str] = []
        for alg_id in unmatched:
            if alg_id in stmt_matched or (has_compound_carrier and not raw_alg_text):
                plausible.append(alg_id)
            else:
                suspicious.append(alg_id)

        if plausible:
            _emit(findings, "INFO", "DECLARED_ALLERGEN_VIA_STATEMENT_OR_COMPOUND", pid, eid, path,
                  f"声明致敏原 {', '.join(plausible)} 未在配料展开项直接命中，但与致敏原原文或未展开复合配料吻合，请对照原图确认")
        if suspicious:
            _emit(findings, "WARN", "DECLARED_ALLERGEN_UNMATCHED_IN_INGREDIENTS", pid, eid, path,
                  f"core.allergens_declared.contains 声明致敏原在配料树及致敏原原文“含有”段均未匹配到: {', '.join(suspicious)}")
    if candidates:
        _emit(findings, "INFO", "UNMAPPED_ADDITIVE_CANDIDATES", pid, eid, path,
              f"未映射 INS 的候选添加剂词: {', '.join(candidates)}")


def _contains_modifier(haystack: str, modifier: str) -> bool:
    if modifier.isascii():
        return bool(re.search(rf"(?<![A-Za-z0-9]){re.escape(modifier)}(?![A-Za-z0-9])", haystack, re.IGNORECASE))
    return modifier in haystack


def _check_attributes_and_id(
    doc: dict[str, Any], *, pid: str, eid: str | None, path: str, findings: list[AuditFinding]
) -> None:
    core = doc.get("core") or {}
    attrs = doc.get("attributes") or {}
    claims = [str(c) for c in (attrs.get("claims_text") or []) if str(c).strip()]
    ing_texts = [str(it.get("text") or "") for it in (attrs.get("ingredients_text") or []) if isinstance(it, dict) and it.get("text")]
    prod_names = [str(it.get("text") or "") for it in (attrs.get("product_name") or []) if isinstance(it, dict) and it.get("text")]
    origin_raw = str((attrs.get("origin") or {}).get("raw_text") or "")
    pool = "\n".join([*ing_texts, *claims, *prod_names, origin_raw])

    if attrs.get("special_indicators") is not None:
        _emit(findings, "ERROR", "LEGACY_ATTRIBUTES_SPECIAL_INDICATORS", pid, eid, path,
              "v0.3 已将 special_indicators 从 attributes 升格至 core.special_indicators，请迁移字段位置")

    for idx, ind in enumerate(core.get("special_indicators") or []):
        if not isinstance(ind, dict):
            continue
        ind_name = str(ind.get("name") or "")
        for mod in INDICATOR_MODIFIERS:
            if _contains_modifier(ind_name, mod) and not _contains_modifier(pool, mod):
                _emit(findings, "WARN", "UNSUPPORTED_INDICATOR_MODIFIER", pid, eid, path,
                      f"core.special_indicators[{idx}].name ({ind_name!r}) 含限定修饰词 {mod!r}，未在配料/宣称/品名/产地文本中出现")

    if pid.startswith("opf:") and not is_menu_profile(str(core.get("regulatory_profile") or "")):
        in_store = attrs.get("in_store_barcodes") or []
        evidence = [ev for ev in (doc.get("evidence") or []) if isinstance(ev, dict)]
        has_full_back = any(ev.get("type") == "label_photo" and ev.get("region") == "full_back_label" for ev in evidence)
        reasons = " ".join(str(r.get("reason") or "") for r in (doc.get("revisions") or []) if isinstance(r, dict))
        if not in_store and not has_full_back and not _NO_BARCODE_PROOF_RE.search("\n".join([*claims, reasons])):
            _emit(findings, "WARN", "SYNTHETIC_OPF_ID_WITHOUT_PROOF", pid, eid, path,
                  "使用合成 opf: ID，但缺少 in_store_barcodes、full_back_label 整背照或无条码说明")

    if claims:
        _emit(findings, "INFO", "VERIFY_CLAIMS_VERBATIM", pid, eid, path,
              f"请对照裁剪原图逐字核对 claims_text ({len(claims)} 条): " + " | ".join(claims))

    track = str(doc.get("track") or "")
    market = track.split("/", 1)[0] if "/" in track else ""
    origin_country = str((attrs.get("origin") or {}).get("country") or "").strip().upper()
    if market and market != "CN":
        ascii_names = [
            f"{it.get('lang')}:{it.get('text')}"
            for it in (attrs.get("product_name") or [])
            if isinstance(it, dict) and isinstance(it.get("text"), str) and _PURE_ASCII_LATIN_RE.match(it["text"].strip())
        ]
        if ascii_names or (origin_country and origin_country != market):
            extra = f"，含拉丁字母品名 {ascii_names}" if ascii_names else ""
            _emit(findings, "INFO", "FOREIGN_TRACK_MIXED_SCRIPT_CHECK", pid, eid, path,
                  f"非本土 track={track!r}（origin={origin_country or '未填'}）{extra}；请确认未混拼进口加贴纸或漏录贴纸配料/营养")


def _is_statutory_only_claim(claim: str) -> bool:
    s = claim.strip()
    return bool(
        _STATUTORY_MANDATORY_CLAIM_RE.match(s)
        or BR_SIMPLIFIED_PANEL_CLAIM_RE.search(s)
        or _NO_BARCODE_PROOF_RE.search(s)
    )


def _check_evidence_and_media(
    doc: dict[str, Any], *, pid: str, eid: str | None, path: str,
    media_root: Path | None, require_photo: bool, findings: list[AuditFinding],
) -> None:
    attrs = doc.get("attributes") or {}
    evidence = [ev for ev in (doc.get("evidence") or []) if isinstance(ev, dict)]
    photos = [ev for ev in evidence if ev.get("type") == "label_photo"]
    has_official = any(ev.get("type") in ("official_registry_import", "official_document") for ev in evidence)
    if not photos:
        _emit(findings, "ERROR" if require_photo else "WARN", "NO_LABEL_PHOTO", pid, eid, path,
              "缺少 label_photo 实拍裁剪图证据（仅含文字报告或无照片）")
        if not has_official:
            non_statutory = [
                str(c).strip()
                for c in (attrs.get("claims_text") or [])
                if str(c).strip() and not _is_statutory_only_claim(str(c))
            ]
            if non_statutory:
                _emit(findings, "WARN", "NO_PHOTO_MARKETING_CLAIMS", pid, eid, path,
                      f"无实物标签照片的记录包含非强制营销/自由宣称 claims_text ({len(non_statutory)} 条)；为规避文字著作权与无据宣称风险，请移除营销文案")
            pkg_code = str(attrs.get("packaging_code") or "").strip()
            if pkg_code:
                _emit(findings, "WARN", "NO_PHOTO_UNVERIFIABLE_PACKAGING_CODE", pid, eid, path,
                      f"无实物标签照片的记录填写了包材版次号 packaging_code={pkg_code!r}，无图无法核实包材印次，建议清空")
        return

    region_notes: list[str] = []
    media_store = (media_root / "media") if media_root and (media_root / "media").is_dir() else media_root
    for ev in photos:
        region, sha = str(ev.get("region") or ""), public_image_sha(ev)
        if region in ("barcode_net_content", "other"):
            region_notes.append(f"{region}({sha[:12]})")
        if media_store is not None and len(sha) == 64:
            blob_path = media_store / sha[0:2] / sha[2:4] / f"{sha}.webp"
            if blob_path.is_file():
                try:
                    raw = blob_path.read_bytes()
                    info = inspect_webp_bytes(raw)
                except ValueError:
                    continue
                w, h = int(info["width"]), int(info["height"])
                size_bytes, bpp = len(raw), len(raw) / float(w * h)
                if 80 <= min(w, h) <= 185 and max(w, h) >= 400 and size_bytes < 8192 and bpp < 0.10:
                    _emit(findings, "WARN", "LOW_RES_BLURRY_CROP", pid, eid, path,
                          f"图片 {sha[:12]}.webp ({region}) 为低分辨率模糊窄长裁剪图 ({w}x{h}, {size_bytes}B, {bpp:.3f} B/px)，请看图核查关键字符是否可辨")

    if region_notes:
        _emit(findings, "INFO", "VERIFY_REGION_SEMANTICS", pid, eid, path,
              f"请看图核查特殊 region 语义及隐私合规: {', '.join(region_notes)}")


def audit_edition_doc(
    doc: dict[str, Any], *, path: str = "<edition>", media_root: Path | None = None,
    require_photo: bool = False, product_meta: dict[str, Any] | None = None,
) -> list[AuditFinding]:
    """Audit a single v0.3 EditionRecord (or draft JSON) and return ERROR/WARN/INFO findings."""
    if not isinstance(doc, dict) or "merged_into" in doc:
        return []
    if (doc.get("lifecycle") or {}).get("state") == "retracted":
        return []
    pid = str(doc.get("id") or (product_meta or {}).get("id") or "<unknown>")
    eid = str(doc["edition_id"]) if doc.get("edition_id") else None
    findings: list[AuditFinding] = []
    check_nutrition_panel(
        doc,
        pid=pid,
        effective_tree_fn=_effective_ingredients_tree,
        emit_fn=lambda sev, code, msg: _emit(findings, sev, code, pid, eid, path, msg),
    )
    _check_parties_and_sc(doc, pid=pid, eid=eid, path=path, findings=findings)
    _check_ingredients_and_allergens(doc, pid=pid, eid=eid, path=path, findings=findings)
    _check_attributes_and_id(doc, pid=pid, eid=eid, path=path, findings=findings)
    _check_evidence_and_media(doc, pid=pid, eid=eid, path=path, media_root=media_root,
                              require_photo=require_photo, findings=findings)
    return findings


def _check_cross_product_duplicates(editions: list[tuple[str, dict[str, Any]]], findings: list[AuditFinding]) -> None:
    buckets: dict[tuple[str, str], list[tuple[str, str, str | None]]] = {}
    for path, doc in editions:
        pkg_code = str((doc.get("attributes") or {}).get("packaging_code") or "").strip()
        pid = str(doc.get("id") or "")
        if not pkg_code or not pid:
            continue
        try:
            nut_sig = canonical_nutrition_signature(doc)
        except Exception:
            continue
        eid = str(doc["edition_id"]) if doc.get("edition_id") else None
        buckets.setdefault((pkg_code, nut_sig), []).append((pid, path, eid))

    for (pkg_code, _nut_sig), entries in sorted(buckets.items()):
        unique_pids = sorted({pid for pid, _p, _e in entries})
        if len(unique_pids) < 2:
            continue
        peers = ", ".join(unique_pids)
        for pid, path, eid in entries:
            _emit(findings, "WARN", "DUPLICATE_PACKAGING_CODE_AND_NUTRITION", pid, eid, path,
                  f"包材码 {pkg_code!r} 与营养表在多个不同商品间完全相同: {peers}")


def _iter_edition_docs(target: Path) -> list[tuple[str, dict[str, Any], dict[str, Any] | None]]:
    if target.is_file():
        return [(str(target), json.loads(target.read_text(encoding="utf-8")), None)]
    docs: list[tuple[str, dict[str, Any], dict[str, Any] | None]] = []
    pjsons = [target / "product.json"] if (target / "product.json").is_file() else sorted(target.rglob("product.json"))
    for pjson in pjsons:
        meta = json.loads(pjson.read_text(encoding="utf-8"))
        ed_dir = pjson.parent / "editions"
        if ed_dir.is_dir():
            for ef in sorted(ed_dir.glob("*.json")):
                docs.append((str(ef), json.loads(ef.read_text(encoding="utf-8")), meta))
    return docs


def audit_products_root(
    target: Path, *, media_root: Path | None = None, require_photo: bool = False
) -> list[AuditFinding]:
    """Audit a products root, product directory, edition file, or draft JSON file."""
    findings: list[AuditFinding] = []
    loaded: list[tuple[str, dict[str, Any]]] = []
    for path, doc, meta in _iter_edition_docs(Path(target)):
        if isinstance(doc, dict) and "merged_into" not in doc and (doc.get("lifecycle") or {}).get("state") != "retracted":
            loaded.append((path, doc))
        findings.extend(audit_edition_doc(doc, path=path, media_root=media_root,
                                          require_photo=require_photo, product_meta=meta))
    if len(loaded) > 1:
        _check_cross_product_duplicates(loaded, findings)
    return findings


def register_audit_subparser(sub: argparse._SubParsersAction[Any]) -> None:
    p = sub.add_parser(
        "audit",
        help="Run deep semantic, SC/address, nutrition, allergen, and media-quality audit (ERROR/WARN/INFO)",
    )
    p.add_argument("paths", nargs="+", help="Products root, product directory, edition JSON, or draft JSON")
    p.add_argument("--media-dir", help="Local opf-media repository root or media/ directory for WebP quality checks")
    p.add_argument("--strict", action="store_true", help="Exit non-zero on WARN findings as well as ERROR")
    p.add_argument("--require-photo", action="store_true", help="Promote NO_LABEL_PHOTO from WARN to ERROR")
    p.add_argument("--json", action="store_true", help="Output audit report as JSON")
    p.set_defaults(func=cmd_audit)


def cmd_audit(args: argparse.Namespace) -> int:
    media_root = Path(args.media_dir) if getattr(args, "media_dir", None) else None
    all_findings: list[AuditFinding] = []
    for raw in args.paths:
        p = Path(raw)
        if not p.exists():
            _emit(all_findings, "ERROR", "PATH_NOT_FOUND", "<unknown>", None, str(p), f"Path does not exist: {p}")
            continue
        try:
            all_findings.extend(audit_products_root(p, media_root=media_root,
                                                    require_photo=bool(getattr(args, "require_photo", False))))
        except Exception as exc:
            _emit(all_findings, "ERROR", "AUDIT_PARSE_ERROR", "<unknown>", None, str(p), f"Failed to audit {p}: {exc}")

    counts = {lvl: sum(1 for f in all_findings if f.severity == lvl) for lvl in ("ERROR", "WARN", "INFO")}
    strict = bool(getattr(args, "strict", False))
    failed = counts["ERROR"] > 0 or (strict and counts["WARN"] > 0)

    if getattr(args, "json", False):
        print(json.dumps({"ok": not failed, "strict": strict, "counts": counts,
                          "findings": [f.to_dict() for f in all_findings]}, ensure_ascii=False, indent=2))
    else:
        for f in all_findings:
            print(f.format_line(), file=sys.stderr if f.severity == "ERROR" else sys.stdout)
        print(f"AUDIT {'FAIL' if failed else 'OK'}: {counts['ERROR']} error(s), {counts['WARN']} warn(s), {counts['INFO']} info(s)",
              file=sys.stderr if failed else sys.stdout)
    return 1 if failed else 0
