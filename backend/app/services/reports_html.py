"""التقرير الطبي الذكي المتكامل ثنائي اللغة (عربي RTL / إنجليزي LTR).

يصدر التقرير بثلاث نسخ متكاملة ومخصّصة:
- للطبيب: تقرير سريري تفصيلي دقيق يشمل الموجودات التشريحية والانطباع والتوصيات والمراجع.
- للمريض: لغة يومية دافئة ومبسّطة خالية من المصطلحات الطبية المعقدة ومن أي مؤشرات تقنية.
- للمرافق: ملخص واضح ومبسّط يساعد المرافق على متابعة الرعاية والتوصيات بأمان.

تُضمَّن تفاصيل التحليل الشعاعي في جميع النسخ الثلاث، مع إزالة كافة المؤشرات التقنية
مثل درجات المطابقة أو التعارض أو رموز القواعد أو أسماء طرق الدمج أو المصادر.
"""

from __future__ import annotations

import json
import re
from html import escape


def render_report(payload: dict, language: str, audience: str = "physician") -> str:
    audience = audience if audience in {"physician", "patient", "guardian"} else "physician"
    if language == "both":
        return (
            "<!DOCTYPE html><html lang='ar'><head><meta charset='utf-8'>"
            "<title>FAITH in LIFE</title>"
            f"<style>{_styles()}</style></head>"
            "<body><main>"
            f"<div dir='rtl' lang='ar'>{_page(payload, 'ar', audience)}</div>"
            "<hr class='divider'>"
            f"<div dir='ltr' lang='en'>{_page(payload, 'en', audience)}</div>"
            "</main></body></html>"
        )
    lang = "ar" if language == "ar" else "en"
    direction = "rtl" if lang == "ar" else "ltr"
    return f"""<!DOCTYPE html>
<html lang="{lang}" dir="{direction}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{escape(_title(lang, audience))}</title>
<style>{_styles()}</style>
</head>
<body><main>{_page(payload, lang, audience)}</main></body>
</html>"""


def _styles() -> str:
    font = '"Segoe UI", Tahoma, "Noto Naskh Arabic", Arial, sans-serif'
    return f"""
  * {{ box-sizing: border-box; }}
  body {{ margin: 0; background: #f3f6f5; color: #1a2a2e; font-family: {font}; line-height: 1.8; }}
  main {{ max-width: 860px; margin: 28px auto; background: #ffffff; padding: 40px 44px; border-radius: 16px; box-shadow: 0 10px 30px rgba(15, 110, 107, 0.08); }}
  header {{ border-bottom: 3px solid #0f6e6b; padding-bottom: 18px; margin-bottom: 24px; }}
  .brand {{ color: #0f6e6b; font-weight: 700; font-size: 13px; letter-spacing: 0.04em; margin: 0 0 6px; }}
  h1 {{ margin: 0; font-size: 26px; color: #122124; }}
  .meta {{ color: #5c6b70; font-size: 13px; margin: 8px 0 0; }}
  .intro {{ color: #365054; font-size: 14.5px; margin: 10px 0 0; }}
  h2 {{ font-size: 17px; margin: 28px 0 10px; color: #0f6e6b; border-bottom: 1px solid #e4ecea; padding-bottom: 6px; }}
  h3 {{ font-size: 14.5px; margin: 14px 0 4px; color: #1d3538; }}
  p, li {{ font-size: 14.5px; margin: 6px 0; }}
  ul, ol {{ padding-inline-start: 22px; margin: 6px 0 12px; }}
  .muted {{ color: #5c6b70; font-size: 13px; }}
  .box {{ background: #f4f8f7; border: 1px solid #dde8e5; border-radius: 12px; padding: 16px 20px; margin: 12px 0; }}
  .box-highlight {{ background: #edf5f4; border-inline-start: 4px solid #0f6e6b; border-radius: 10px; padding: 14px 18px; margin: 12px 0; }}
  .study-card {{ background: #fafcfb; border: 1px solid #d7e4e0; border-radius: 12px; padding: 18px 20px; margin: 14px 0; }}
  .study-head {{ font-weight: 700; color: #0f6e6b; font-size: 15px; margin: 0 0 10px; }}
  .badge {{ display: inline-block; background: #e3f1ef; color: #0f6e6b; padding: 2px 10px; border-radius: 999px; font-size: 12.5px; font-weight: 600; }}
  .warn {{ background: #fdf1eb; border: 1px solid #f0d2c2; border-radius: 12px; padding: 14px 18px; margin-top: 26px; color: #6e2e16; font-size: 13.5px; }}
  table {{ width: 100%; border-collapse: collapse; margin: 8px 0; }}
  td {{ padding: 7px 6px; vertical-align: top; border-bottom: 1px solid #eef2f1; font-size: 14px; }}
  td:first-child {{ width: 32%; color: #5c6b70; font-weight: 600; }}
  .divider {{ margin: 48px 0; border: 0; border-top: 1px solid #d7e0de; }}
  @media print {{
    body {{ background: #ffffff; }}
    main {{ box-shadow: none; margin: 0; padding: 20px; border-radius: 0; }}
  }}
"""


def _page(payload: dict, lang: str, audience: str = "physician") -> str:
    is_plain = audience in {"patient", "guardian"}
    proposal = payload.get("proposal") or {}
    review = payload.get("review") or {}
    imaging = payload.get("imaging")

    name = _pick(proposal, "name", lang)
    rationale = _pick(proposal, "rationale", lang)
    disclaimer = _strip_technical_disclaimer(_pick(proposal, "disclaimer", lang), lang, is_plain)
    if is_plain:
        name = _simplify_medical_terms(name, lang)
        rationale = _simplify_medical_terms(rationale, lang)

    rows = [
        (_lbl(lang, audience, "patient"), payload.get("patient_name") or "—"),
        (_lbl(lang, audience, "birth"), payload.get("birth_date") or "—"),
        (_lbl(lang, audience, "sex"), payload.get("gender") or "—"),
        (_lbl(lang, audience, "episode"), payload.get("episode_title") or "—"),
        (_lbl(lang, audience, "opened"), payload.get("opened_on") or "—"),
        (_lbl(lang, audience, "complaint"), payload.get("chief_complaint") or "—"),
        (_lbl(lang, audience, "pain"), _pain_label(payload.get("pain_level"), lang)),
        (_lbl(lang, audience, "onset"), payload.get("onset_notes") or "—"),
        (_lbl(lang, audience, "region"), payload.get("body_region") or "—"),
    ]
    history = payload.get("history") or []
    conditions = payload.get("conditions") or []
    rules = payload.get("rules") or []
    references = proposal.get("references") or []
    differential = proposal.get("differential") or []
    studies = payload.get("studies") or ([imaging] if imaging else [])

    intro_html = ""
    if audience == "patient":
        intro_html = f"<p class='intro'>{escape(_t(lang, 'intro_patient'))}</p>"
    elif audience == "guardian":
        intro_html = f"<p class='intro'>{escape(_t(lang, 'intro_guardian'))}</p>"

    parts = [
        "<header>",
        f"<p class='brand'>{escape(_t(lang, 'brand'))}</p>",
        f"<h1>{escape(_title(lang, audience))}</h1>",
        f"<p class='meta'>{escape(_t(lang, 'confidential'))} · {escape(_format_date(payload.get('generated_at')))}</p>",
        intro_html,
        "</header>",
        f"<h2>{escape(_lbl(lang, audience, 'identity'))}</h2>",
        "<table>" + "".join(f"<tr><td>{escape(label)}</td><td>{escape(str(value))}</td></tr>" for label, value in rows) + "</table>",
        f"<h2>{escape(_lbl(lang, audience, 'history'))}</h2>",
        _list(history) or f"<p class='muted'>{escape(_t(lang, 'none'))}</p>",
        f"<h2>{escape(_lbl(lang, audience, 'conditions'))}</h2>",
        _conditions(conditions, lang),
        f"<h2>{escape(_lbl(lang, audience, 'ai'))}</h2>",
        "<div class='box'>",
        f"<p><strong>{escape(name or str(proposal.get('code') or '—'))}</strong>"
        + (f" <span class='badge'>{escape(str(proposal.get('code')))}</span>" if audience == "physician" and proposal.get("code") else "")
        + "</p>",
        f"<p>{escape(rationale)}</p>" if rationale else "",
        f"<p class='muted'>{escape(disclaimer)}</p>" if disclaimer else "",
        "</div>",
        _differential(differential, lang) if audience == "physician" else "",
        _clinical_guidance_section(rules, lang) if audience == "physician" else "",
        f"<h2>{escape(_lbl(lang, audience, 'imaging'))}</h2>",
        _imaging(studies, lang, audience),
        f"<h2>{escape(_lbl(lang, audience, 'decision'))}</h2>",
        "<div class='box-highlight'>",
        f"<p><strong>{escape(_t(lang, 'physician'))}:</strong> {escape(str(review.get('doctor_name') or '—'))}</p>",
        f"<p><strong>{escape(_lbl(lang, audience, 'decision_label'))}:</strong> {escape(_decision(review.get('decision'), lang))}</p>",
        f"<p><strong>{escape(_lbl(lang, audience, 'final'))}:</strong> {escape(_final_label(review, lang, audience))}</p>",
        f"<p><strong>{escape(_lbl(lang, audience, 'severity'))}:</strong> {escape(_severity_plain(review.get('severity'), lang, is_plain))}</p>",
        f"<p><strong>{escape(_lbl(lang, audience, 'notes'))}:</strong> {escape(str(review.get('notes') or '—'))}</p>",
        "</div>",
        f"<h2>{escape(_t(lang, 'references'))}</h2>" if audience == "physician" else "",
        _references(references, lang) if audience == "physician" else "",
        f"<p class='warn'>{escape(_lbl(lang, audience, 'safety'))}</p>",
    ]
    return "".join(parts)


def _format_date(raw: object) -> str:
    text = str(raw or "").strip()
    return text.replace("T", " ")[:19] if text else ""


def _pain_label(value: object, lang: str) -> str:
    if value is None or str(value).strip() == "":
        return "—"
    return f"{value} من 10" if lang == "ar" else f"{value} out of 10"


def _severity_plain(value: object, lang: str, is_plain: bool) -> str:
    raw = str(value or "").strip()
    if not raw:
        return "—"
    if not is_plain:
        return raw
    mapping_ar = {"mild": "بسيطة", "moderate": "متوسطة", "severe": "شديدة", "unspecified": "يحددها الطبيب"}
    mapping_en = {"mild": "Mild", "moderate": "Moderate", "severe": "Severe", "unspecified": "To be confirmed by your doctor"}
    return (mapping_ar if lang == "ar" else mapping_en).get(raw.lower(), raw)


def _strip_technical_disclaimer(text: str, lang: str, is_plain: bool) -> str:
    if not text:
        return ""
    if is_plain:
        if lang == "ar":
            return "هذه القراءة الأولية تساعدك على فهم الحالة بوضوح، والقرار النهائي يكون دائماً بعد فحص طبيبك المعالج."
        return "This preliminary overview helps you understand the case clearly. Your doctor confirms the final decision."
    if lang == "ar":
        return "هذا الانطباع دعم قرار أولي للطبيب المرخّص، ولا يُعد تشخيصاً نهائياً إلا بعد اعتماد الطبيب المعالج."
    return "This impression provides preliminary clinical decision support and is not a final diagnosis until confirmed by the physician."


def _pick(block: dict, stem: str, lang: str) -> str:
    return str(block.get(f"{stem}_{lang}") or block.get(f"{stem}_en") or "").strip()


def _clean_technical_phrases(text: str) -> str:
    """يزيل أي مؤشرات أو عبارات تقنية قد تكون محفوظة في تقارير أقدم."""
    if not text:
        return ""
    patterns = [
        r"(?:درجة\s*التعارض|درجة\s*عدم\s*المطابقة|درجة\s*المطابقة)\s*[:：]?\s*[0-9.]+(?:\s*/\s*[0-9.]+)?\.?",
        r"(?:الطريقة)\s*[:：]?\s*(?:مصدر\s*واحد|دمج\s*دوبوا[–-]?براد|دمج\s*الأدلة)\.?",
        r"(?:الدمج\s*(?:وفق\s*نظرية|بنظرية)?\s*دوبوا[–-]?براد)\s*[:：]?",
        r"IMAGING_NOT_REQUIRED|EMERGENCY_FEATURES|URGENT_SAME_DAY|HIGH_PAIN|ACUTE_STROKE_EXCLUDED",
        r"(?:Match\s*Score|Mismatch\s*Score|Pattern\s*Score|Conflict(?:\s*degree)?)\s*[:：]?\s*[0-9.]+(?:\s*/\s*[0-9.]+)?\.?",
        r"(?:Method)\s*[:：]?\s*(?:single\s*source|Dubois[-–]Prade\s*fusion)\.?",
        r"(?:Fusion\s*\(Dubois[-–]Prade\s*theory\)|Dubois[-–]Prade\s*fusion)\s*[:：]?",
    ]
    cleaned = text
    for pattern in patterns:
        cleaned = re.sub(pattern, "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s{2,}", " ", cleaned).strip(" ·.;:")
    return cleaned


def _simplify_medical_terms(text: str, lang: str) -> str:
    """يبسّط المصطلحات الطبية الشائعة لنسختي المريض والمرافق حتى في التقارير الأقدم."""
    if not text:
        return ""
    if lang == "ar":
        replacements = [
            (r"القشرة\s+العظمية", "حافة العظم الخارجية"),
            (r"المسافة\s+المفصلية", "الفراغ بين عظام المفصل"),
            (r"الأسطح\s+المفصلية", "أسطح التقاء العظام في المفصل"),
            (r"المفصل\s+الحقاني\s+العضدي", "مفصل الكتف"),
            (r"الجوف\s+الحقاني", "تجويف مفصل الكتف"),
            (r"المسافة\s+تحت\s+الأخرم", "الفراغ أعلى مفصل الكتف"),
            (r"الكفة\s+المدورة", "أوتار وعضلات الكتف"),
            (r"التهاب\s+المحفظة\s+اللاصق", "تيبّس مفصل الكتف (الكتف المتجمّدة)"),
            (r"اعتلال\s+جذر\s+عصبي\s+قطني", "ضغط أو تهيّج في عصب أسفل الظهر"),
            (r"اعتلال\s+جذر\s+عصبي\s+رقبي", "ضغط أو تهيّج في عصب الرقبة"),
            (r"اعتلال\s+وتر\s+المرفق\s+الوحشي", "إجهاد أوتار الجانب الخارجي للمرفق"),
            (r"فصال\s+عظمي", "تآكل أو خشونة في المفصل"),
            (r"تضيّق\s+طفيف|تضيق\s+طفيف", "ضيق بسيط"),
            (r"تضيّق\s+خفيف|تضيق\s+خفيف", "ضيق بسيط"),
            (r"عظمي\s+الظنبوب\s+والشظية", "عظمتي الساق (العظمة الكبيرة والصغيرة)"),
            (r"الظنبوب", "عظمة الساق الكبيرة"),
            (r"الشظية", "عظمة الساق الصغيرة"),
            (r"رأس\s+العضد", "أعلى عظمة الذراع"),
            (r"انزياح\s+عظمي", "تحرّك العظم من مكانه"),
            (r"انحشار", "ضغط خفيف على الأوتار"),
            (r"الأنسجة\s+الرخوة", "العضلات والجلد المحيط"),
            (r"تكلسات", "ترسّبات كلسية صغيرة"),
            (r"المطابقة\s+السريرية", "مقارنة النتيجة مع الفحص المباشر لدى الطبيب"),
            (r"كسر\s+حاد", "كسر حديث"),
            (r"تقييم\s+سريري\s+إسعافي", "فحص طبي عاجل في الطوارئ"),
            (r"\bAP\s*view\b", "صورة أمامية"),
            (r"\blateral\s*view\b", "صورة جانبية"),
            (r"وضعية\s+أمامية\s+خلفية", "صورة من الأمام"),
        ]
    else:
        replacements = [
            (r"\bcortical\s+margins?\b", "outer bone edges"),
            (r"\bglenohumeral\s+joint\b", "shoulder joint"),
            (r"\bglenoid\s+fossa\b", "shoulder socket"),
            (r"\bsubacromial\s+space\b", "space above the shoulder joint"),
            (r"\bhumeral\s+head\b", "top of the upper arm bone"),
            (r"\bjoint\s+space\s+narrowing\b", "slight narrowing of the gap between the bones"),
            (r"\bosteoarthritis\b", "joint wear-and-tear"),
            (r"\bsoft\s+tissues?\b", "surrounding muscles and tissue"),
            (r"\bdisplacement\b", "shifting out of place"),
            (r"\bangulation\b", "bending angle"),
            (r"\bacute\s+fracture\b", "recent bone break"),
            (r"\bcorrelate\s+clinically\b", "check this against your doctor's physical exam"),
            (r"\brotator\s+cuff\b", "shoulder tendons and muscles"),
            (r"\badhesive\s+capsulitis\b", "stiff/frozen shoulder"),
            (r"\bradiculopathy\b", "irritated or pinched nerve"),
            (r"\blateral\s+elbow\s+tendinopathy\b", "outer elbow tendon strain"),
            (r"\btibia\s+and\s+fibula\b", "the two lower leg bones"),
            (r"\bAP\s+view\b", "front view"),
            (r"\blateral\s+view\b", "side view"),
        ]
    result = text
    for pattern, repl in replacements:
        result = re.sub(pattern, repl, result, flags=re.IGNORECASE)
    return result


def _list(rows: list) -> str:
    if not rows:
        return ""
    items = []
    for row in rows:
        text = row.get("description") if isinstance(row, dict) else str(row)
        kind = row.get("history_type") if isinstance(row, dict) else ""
        items.append(f"<li>{escape(str(kind))}: {escape(str(text))}</li>" if kind else f"<li>{escape(str(text))}</li>")
    return "<ul>" + "".join(items) + "</ul>"


def _conditions(rows: list, lang: str) -> str:
    if not rows:
        return f"<p class='muted'>{escape(_t(lang, 'none'))}</p>"
    items = [
        f"<li>{escape(str(row.get('condition_name') or ''))}"
        + (f" — {escape(str(row.get('severity')))}" if row.get("severity") else "")
        + "</li>"
        for row in rows
    ]
    return "<ul>" + "".join(items) + "</ul>"


def _differential(rows: list, lang: str) -> str:
    if not rows:
        return ""
    items = [
        f"<li><strong>{escape(str(row.get('code') or ''))}</strong> — {escape(_pick(row, 'name', lang))}</li>"
        for row in rows
    ]
    return f"<h2>{escape(_t(lang, 'differential'))}</h2><ul>" + "".join(items) + "</ul>"


def _clinical_guidance_section(rows: list, lang: str) -> str:
    """يعرض التوجيهات السريرية بلغة طبية طبيعية من دون رموز قواعد تقنية."""
    filtered = []
    for row in rows or []:
        code = str(row.get("code") or "")
        if code == "IMAGING_NOT_REQUIRED":
            continue
        text = _clean_technical_phrases(_pick(row, "text", lang))
        if text:
            filtered.append(text)
    if not filtered:
        return ""
    items = "".join(f"<li>{escape(text)}</li>" for text in filtered)
    return f"<h2>{escape(_t(lang, 'guidance'))}</h2><ul>{items}</ul>"


def _extract_bilingual_field(raw: object, lang: str) -> str:
    if not raw:
        return ""
    if isinstance(raw, dict):
        return str(raw.get(lang) or raw.get("en") or "").strip()
    text = str(raw).strip()
    if text.startswith("{"):
        try:
            parsed = json.loads(text)
            if isinstance(parsed, dict):
                return str(parsed.get(lang) or parsed.get("en") or "").strip()
        except Exception:
            pass
    return text


def _study_ai_block(item: dict) -> dict:
    """يستخرج التحليل الشعاعي التفصيلي سواء من البنية الجديدة أو من التقارير القديمة."""
    if isinstance(item.get("ai_analysis"), dict) and item["ai_analysis"]:
        return item["ai_analysis"]
    readings = [
        r for r in (item.get("readings") or [])
        if isinstance(r, dict) and r.get("ok", True) and (r.get("impression") or r.get("findings_en") or r.get("findings_ar"))
    ]
    if not readings:
        return {}
    primary = readings[0]
    return {
        "impression_en": str(primary.get("impression") or "").strip(),
        "impression_ar": str(primary.get("impression_ar") or primary.get("impression") or "").strip(),
        "anatomical_region_en": str(primary.get("anatomical_region_en") or "").strip(),
        "anatomical_region_ar": str(primary.get("anatomical_region_ar") or "").strip(),
        "image_quality_en": str(primary.get("image_quality_en") or "").strip(),
        "image_quality_ar": str(primary.get("image_quality_ar") or "").strip(),
        "findings_en": str(primary.get("findings_en") or "").strip(),
        "findings_ar": str(primary.get("findings_ar") or "").strip(),
        "key_observations_en": primary.get("key_observations_en") if isinstance(primary.get("key_observations_en"), list) else [],
        "key_observations_ar": primary.get("key_observations_ar") if isinstance(primary.get("key_observations_ar"), list) else [],
        "recommendations_en": primary.get("recommendations_en") if isinstance(primary.get("recommendations_en"), list) else [],
        "recommendations_ar": primary.get("recommendations_ar") if isinstance(primary.get("recommendations_ar"), list) else [],
        "patient_impression_en": str(primary.get("patient_impression_en") or "").strip(),
        "patient_impression_ar": str(primary.get("patient_impression_ar") or "").strip(),
        "patient_explanation_en": str(primary.get("patient_explanation_en") or "").strip(),
        "patient_explanation_ar": str(primary.get("patient_explanation_ar") or "").strip(),
        "patient_observations_en": primary.get("patient_observations_en") if isinstance(primary.get("patient_observations_en"), list) else [],
        "patient_observations_ar": primary.get("patient_observations_ar") if isinstance(primary.get("patient_observations_ar"), list) else [],
        "patient_recommendations_en": primary.get("patient_recommendations_en") if isinstance(primary.get("patient_recommendations_en"), list) else [],
        "patient_recommendations_ar": primary.get("patient_recommendations_ar") if isinstance(primary.get("patient_recommendations_ar"), list) else [],
    }


def _bullet_html(title: str, items: list, simplify_lang: str | None = None) -> str:
    cleaned = []
    for v in (items or []):
        text = _clean_technical_phrases(str(v or "").strip())
        if simplify_lang:
            text = _simplify_medical_terms(text, simplify_lang)
        if text:
            cleaned.append(text)
    if not cleaned:
        return ""
    lis = "".join(f"<li>{escape(v)}</li>" for v in cleaned)
    return f"<h3>{escape(title)}</h3><ul>{lis}</ul>"


def _imaging(studies: list, lang: str, audience: str = "physician") -> str:
    rows = [item for item in (studies or []) if isinstance(item, dict)]
    if not rows:
        return f"<p class='muted'>{escape(_t(lang, 'imaging_none'))}</p>"

    blocks = []
    for item in rows:
        ai = _study_ai_block(item)
        interpretation = item.get("interpretation") or {}
        doc_impression = _extract_bilingual_field(interpretation.get("impression"), lang)
        doc_findings = _extract_bilingual_field(interpretation.get("findings"), lang)
        explanation = _clean_technical_phrases(str(item.get("explanation_ar") if lang == "ar" else item.get("explanation_en") or "").strip())
        fallback_findings = _clean_technical_phrases(_pick(item, "findings", lang))

        modality_raw = str(item.get("modality") or "").upper()
        modality_label = _modality_plain(modality_raw, lang) if audience != "physician" else modality_raw
        region = str(item.get("body_region") or "")

        parts = ["<div class='study-card'>"]
        parts.append(f"<p class='study-head'>{escape(modality_label)} · {escape(region)}</p>")

        if audience == "physician":
            ai_impression = _clean_technical_phrases(str(ai.get(f"impression_{lang}") or ai.get("impression_en") or "").strip())
            ai_region = _clean_technical_phrases(str(ai.get(f"anatomical_region_{lang}") or ai.get("anatomical_region_en") or "").strip())
            ai_quality = _clean_technical_phrases(str(ai.get(f"image_quality_{lang}") or ai.get("image_quality_en") or "").strip())
            ai_findings = _clean_technical_phrases(str(ai.get(f"findings_{lang}") or ai.get("findings_en") or "").strip())
            ai_obs = ai.get(f"key_observations_{lang}") or ai.get("key_observations_en") or []
            ai_recs = ai.get(f"recommendations_{lang}") or ai.get("recommendations_en") or []

            if ai_region:
                parts.append(f"<p><strong>{escape(_t(lang, 'visible_anatomy'))}:</strong> {escape(ai_region)}</p>")
            if ai_quality:
                parts.append(f"<p><strong>{escape(_t(lang, 'image_quality'))}:</strong> {escape(ai_quality)}</p>")
            if ai_impression:
                parts.append(f"<p><strong>{escape(_t(lang, 'rad_impression'))}:</strong> {escape(ai_impression)}</p>")
            if ai_findings:
                parts.append(f"<h3>{escape(_t(lang, 'rad_findings'))}</h3><p>{escape(ai_findings)}</p>")
            elif fallback_findings:
                parts.append(f"<h3>{escape(_t(lang, 'rad_findings'))}</h3><p>{escape(fallback_findings)}</p>")
            parts.append(_bullet_html(_t(lang, "key_observations"), ai_obs))
            parts.append(_bullet_html(_t(lang, "recommendations"), ai_recs))
            if doc_impression or doc_findings:
                parts.append("<div class='box-highlight'>")
                if doc_impression:
                    parts.append(f"<p><strong>{escape(_t(lang, 'physician_impression'))}:</strong> {escape(doc_impression)}</p>")
                if doc_findings and doc_findings != doc_impression:
                    parts.append(f"<p>{escape(doc_findings)}</p>")
                parts.append("</div>")
            parts.append(f"<p class='muted'>{escape(_t(lang, 'imaging_disclaimer'))}</p>")
        else:
            # نسختا المريض والمرافق: لغة يومية مبسطة جداً دون عرض الوصف الطبي المعقد.
            simple_imp = _clean_technical_phrases(str(ai.get(f"patient_impression_{lang}") or ai.get("patient_impression_en") or "").strip())
            if not simple_imp:
                raw_imp = _clean_technical_phrases(str(ai.get(f"impression_{lang}") or ai.get("impression_en") or "").strip())
                simple_imp = _simplify_medical_terms(raw_imp, lang)

            simple_exp = _clean_technical_phrases(str(ai.get(f"patient_explanation_{lang}") or ai.get("patient_explanation_en") or "").strip())
            if not simple_exp:
                raw_findings = _clean_technical_phrases(str(ai.get(f"findings_{lang}") or ai.get("findings_en") or fallback_findings or "").strip())
                simple_exp = _simplify_medical_terms(raw_findings, lang)

            simple_obs = ai.get(f"patient_observations_{lang}") or ai.get("patient_observations_en") or []
            obs_needs_simplify = False
            if not simple_obs:
                simple_obs = ai.get(f"key_observations_{lang}") or ai.get("key_observations_en") or []
                obs_needs_simplify = True

            simple_recs = ai.get(f"patient_recommendations_{lang}") or ai.get("patient_recommendations_en") or []
            recs_needs_simplify = False
            if not simple_recs:
                simple_recs = ai.get(f"recommendations_{lang}") or ai.get("recommendations_en") or []
                recs_needs_simplify = True

            if simple_imp:
                parts.append(f"<p><strong>{escape(_t(lang, 'simple_imp_label'))}:</strong> {escape(simple_imp)}</p>")
            if simple_exp:
                parts.append(f"<h3>{escape(_t(lang, 'simple_exp_title'))}</h3><p>{escape(simple_exp)}</p>")
            parts.append(_bullet_html(_t(lang, "simple_obs_title"), simple_obs, simplify_lang=lang if obs_needs_simplify else None))
            parts.append(_bullet_html(_t(lang, "simple_recs_title"), simple_recs, simplify_lang=lang if recs_needs_simplify else None))

            if doc_impression or doc_findings:
                parts.append("<div class='box-highlight'>")
                if doc_impression:
                    parts.append(f"<p><strong>{escape(_t(lang, 'simple_doc_label'))}:</strong> {escape(_simplify_medical_terms(doc_impression, lang))}</p>")
                if doc_findings and doc_findings != doc_impression:
                    parts.append(f"<p>{escape(_simplify_medical_terms(doc_findings, lang))}</p>")
                parts.append("</div>")
            elif explanation:
                parts.append(f"<p>{escape(_simplify_medical_terms(explanation, lang))}</p>")
            elif not (simple_imp or simple_exp):
                parts.append(f"<p class='muted'>{escape(_t(lang, 'imaging_wait'))}</p>")

            parts.append(f"<p class='muted'>{escape(_t(lang, 'simple_imaging_disclaimer'))}</p>")

        parts.append("</div>")
        blocks.append("".join(parts))

    return "".join(blocks) or f"<p class='muted'>{escape(_t(lang, 'imaging_none'))}</p>"


def _modality_plain(code: str, lang: str) -> str:
    upper = (code or "").upper()
    if lang == "ar":
        return {"XRAY": "صورة أشعة سينية", "X-RAY": "صورة أشعة سينية", "MRI": "صورة رنين مغناطيسي", "CT": "صورة طبقية محورية"}.get(upper, "صورة طبية")
    return {"XRAY": "X-ray image", "X-RAY": "X-ray image", "MRI": "MRI scan", "CT": "CT scan"}.get(upper, "Medical image")


def _title(lang: str, audience: str) -> str:
    key = {"physician": "title", "patient": "title_patient", "guardian": "title_guardian"}.get(audience, "title")
    return _t(lang, key)


def _lbl(lang: str, audience: str, key: str) -> str:
    if audience in {"patient", "guardian"}:
        plain_key = f"plain_{key}"
        if plain_key in COPY[lang]:
            return COPY[lang][plain_key]
    return COPY[lang][key]


def _references(rows: list, lang: str) -> str:
    if not rows:
        return f"<p class='muted'>{escape(_t(lang, 'none'))}</p>"
    items = []
    for row in rows:
        title = escape(str(row.get("title") or ""))
        citation = escape(str(row.get("citation") or ""))
        url = str(row.get("url") or "")
        link = f" — <a href='{escape(url)}'>{escape(url)}</a>" if url else ""
        items.append(f"<li>{title}. {citation}{link}</li>")
    return "<ol>" + "".join(items) + "</ol>"


def _final_label(review: dict, lang: str, audience: str) -> str:
    name = str(review.get("final_name_ar")) if lang == "ar" and review.get("final_name_ar") else str(review.get("final_name") or "—")
    code = str(review.get("final_code") or "").strip()
    if audience == "physician" and code:
        return f"{code} — {name}"
    return _simplify_medical_terms(name, lang)


def _decision(value: str | None, lang: str) -> str:
    if value == "approved":
        return "معتمد" if lang == "ar" else "Approved"
    if value == "modified":
        return "معدّل ومعتمد" if lang == "ar" else "Modified and approved"
    return "بانتظار مراجعة الطبيب" if lang == "ar" else "Waiting for physician review"


def _t(lang: str, key: str) -> str:
    return COPY[lang][key]


COPY = {
    "ar": {
        "brand": "إيمان في الحياة  ·  FAITH in LIFE",
        "title": "التقرير الطبي المتكامل للطبيب",
        "title_patient": "تقريرك الصحي بلغة سهلة وواضحة",
        "title_guardian": "ملخص الرعاية بلغة سهلة للمرافق",
        "intro_patient": "أعددنا لك هذا التقرير بكلمات بسيطة وواضحة لتفهم حالتك ونتيجة صورتك والخطوات القادمة بسهولة.",
        "intro_guardian": "يوضح هذا الملخص حالة المريض ونتيجة الصورة بلغة سهلة تساعدك على دعمه ومتابعة نصائح الطبيب.",
        "visible_anatomy": "البنى التشريحية والوضعية الظاهرة",
        "image_quality": "تقييم جودة الصورة ووضوحها",
        "rad_impression": "الانطباع الشعاعي الأولي",
        "rad_findings": "التحليل الشعاعي التفصيلي",
        "key_observations": "أبرز الملاحظات الشعاعية",
        "recommendations": "التوصيات والخطوات المقترحة",
        "physician_impression": "تفسير الطبيب المعالج للصورة",
        "simple_imp_label": "الخلاصة السريعة من الصورة",
        "simple_exp_title": "ماذا تُظهر صورة الأشعة بكلمات بسيطة؟",
        "simple_obs_title": "نقاط مهمة من الصورة",
        "simple_recs_title": "الخطوات القادمة المقترحة",
        "simple_doc_label": "رأي طبيبك في الصورة",
        "simple_imaging_disclaimer": "تذكّر: هذه القراءة تساعدك على فهم الصورة بشكل أوضح، والطبيب المعالج هو من يعتمد القرار الطبي النهائي.",
        "imaging_wait": "تفاصيل قراءة الصورة ستظهر فور استكمال مراجعة الطبيب.",
        "imaging_disclaimer": "التحليل الشعاعي الآلي يدعم قرار الطبيب المعالج ولا يغني عن المراجعة السريرية المباشرة.",
        "confidential": "سري — للاستخدام الطبي",
        "identity": "بيانات المريض والحالة",
        "plain_identity": "معلومات الحالة",
        "patient": "اسم المريض",
        "birth": "تاريخ الولادة",
        "sex": "الجنس",
        "episode": "عنوان الحالة",
        "plain_episode": "الموضوع",
        "opened": "تاريخ فتح الحالة",
        "plain_opened": "تاريخ البدء",
        "complaint": "الشكوى الرئيسية",
        "plain_complaint": "ماذا يشعر المريض؟",
        "pain": "درجة الألم",
        "plain_pain": "شدة الألم",
        "onset": "قصة بداية الأعراض",
        "plain_onset": "كيف بدأت المشكلة؟",
        "region": "منطقة الجسم",
        "plain_region": "المنطقة المصابة",
        "history": "السوابق الطبية",
        "plain_history": "التاريخ الصحي السابق",
        "conditions": "الأمراض المزمنة",
        "plain_conditions": "حالات صحية مستمرة",
        "ai": "الانطباع السريري الأولي",
        "plain_ai": "فكرة أولية عن الحالة",
        "differential": "تشخيصات تفريقية محتملة",
        "guidance": "توجيهات سريرية مهمة",
        "imaging": "التحليل الشعاعي والصور الطبية",
        "plain_imaging": "ماذا تقول صورة الأشعة؟",
        "imaging_none": "لم تُرفق صورة أشعة بهذه الحالة.",
        "decision": "القرار الطبي النهائي",
        "plain_decision": "قرار الطبيب وخطة المتابعة",
        "physician": "الطبيب المعالج",
        "decision_label": "حالة المراجعة",
        "plain_decision_label": "حالة التقييم",
        "final": "التشخيص المعتمد",
        "plain_final": "التقييم النهائي",
        "severity": "الشدة",
        "plain_severity": "درجة الحالة",
        "notes": "ملاحظات الطبيب",
        "plain_notes": "نصيحة الطبيب لك",
        "references": "المراجع العلمية",
        "safety": "تنبيه سلامة: إذا ظهر ألم صدري أو ضيق نفس أو ضعف مفاجئ أو فقدان تحكم بالأمعاء أو المثانة، توقف واطلب الرعاية الإسعافية فوراً. لا تبدأ أي برنامج تمارين منزلية قبل توجيه الطبيب.",
        "plain_safety": "متى تطلب المساعدة فوراً؟ إذا ظهر ألم في الصدر أو ضيق في التنفس أو ضعف مفاجئ في الجسم أو فقدان تحكم بالأمعاء أو المثانة، توقف وتوجه إلى الطوارئ فوراً. ولا تبدأ التمارين المنزلية قبل موافقة طبيبك.",
        "none": "لا يوجد",
    },
    "en": {
        "brand": "FAITH in LIFE",
        "title": "Integrated Medical Report (Physician)",
        "title_patient": "Your Health Report in Simple Language",
        "title_guardian": "Care Summary in Simple Language (Guardian)",
        "intro_patient": "We wrote this report in clear, everyday language so you can easily understand your condition, your scan, and what to do next.",
        "intro_guardian": "This summary explains the patient's condition and scan in simple terms so you can support them and follow the doctor's advice.",
        "visible_anatomy": "Visualized Anatomy & Projection",
        "image_quality": "Image Quality Assessment",
        "rad_impression": "Preliminary Radiographic Impression",
        "rad_findings": "Detailed Radiographic Findings",
        "key_observations": "Key Radiographic Observations",
        "recommendations": "Clinical Recommendations & Next Steps",
        "physician_impression": "Physician Image Interpretation",
        "simple_imp_label": "Quick takeaway from the image",
        "simple_exp_title": "What does the X-ray show in everyday words?",
        "simple_obs_title": "Important points from the image",
        "simple_recs_title": "Suggested next steps",
        "simple_doc_label": "Your doctor's note on the image",
        "simple_imaging_disclaimer": "Remember: this explanation helps you understand your image clearly. Your doctor confirms the final medical decision.",
        "imaging_wait": "Details about the image will appear once your doctor completes the review.",
        "imaging_disclaimer": "Automated radiographic analysis supports clinical decision-making and does not replace direct physician review.",
        "confidential": "Confidential — clinical use",
        "identity": "Patient & Case Details",
        "plain_identity": "Your Visit Details",
        "patient": "Patient",
        "birth": "Date of birth",
        "sex": "Sex",
        "episode": "Case title",
        "plain_episode": "Topic",
        "opened": "Opened",
        "plain_opened": "Started on",
        "complaint": "Chief complaint",
        "plain_complaint": "What are you feeling?",
        "pain": "Pain score",
        "plain_pain": "Pain level",
        "onset": "Onset",
        "plain_onset": "How it started",
        "region": "Body region",
        "plain_region": "Body area",
        "history": "Medical history",
        "plain_history": "Past health notes",
        "conditions": "Chronic conditions",
        "plain_conditions": "Ongoing health conditions",
        "ai": "Preliminary Clinical Impression",
        "plain_ai": "Early overview of the condition",
        "differential": "Differential Considerations",
        "guidance": "Important Clinical Guidance",
        "imaging": "Radiographic Analysis & Imaging",
        "plain_imaging": "What does your scan say?",
        "imaging_none": "No scan or X-ray was attached to this case.",
        "decision": "Final Clinical Decision",
        "plain_decision": "Your Doctor's Decision & Advice",
        "physician": "Physician",
        "decision_label": "Review status",
        "plain_decision_label": "Status",
        "final": "Approved diagnosis",
        "plain_final": "Final summary",
        "severity": "Severity",
        "plain_severity": "Level",
        "notes": "Physician notes",
        "plain_notes": "Your doctor's advice",
        "references": "Clinical References",
        "safety": "Safety notice: Chest pain, shortness of breath, sudden weakness, or new loss of bowel or bladder control requires immediate emergency care. Do not start a home exercise program without physician clearance.",
        "plain_safety": "When to get urgent help: if there is chest pain, trouble breathing, sudden weakness, or new loss of bowel or bladder control, stop and seek emergency care right away. Do not start home exercises before your doctor says it is safe.",
        "none": "None recorded",
    },
}
