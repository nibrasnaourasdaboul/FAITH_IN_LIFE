"""Bilingual clinical report.

Arabic is authored as Unicode and wrapped in a right-to-left document.
The renderer does not transliterate or machine-translate at request time.
"""

from html import escape


def render_report(payload: dict, language: str) -> str:
    if language == "both":
        return (
            "<!DOCTYPE html><html lang='ar'><head><meta charset='utf-8'><title>FAITH in LIFE</title></head><body>"
            + _page(payload, "ar")
            + "<hr style='margin:48px 0;border:0;border-top:1px solid #ddd'>"
            + _page(payload, "en")
            + "</body></html>"
        )
    lang = "ar" if language == "ar" else "en"
    direction = "rtl" if lang == "ar" else "ltr"
    font = '"Segoe UI", Tahoma, "Noto Naskh Arabic", Arial, sans-serif'
    return f"""<!DOCTYPE html>
<html lang="{lang}" dir="{direction}">
<head>
<meta charset="utf-8">
<title>{escape(_t(lang, 'title'))}</title>
<style>
  body {{ margin: 0; background: #f6f1ea; color: #1d2a2e; font-family: {font}; }}
  main {{ max-width: 820px; margin: 24px auto; background: #fff; padding: 36px; }}
  header {{ border-bottom: 3px solid #0f6e6b; padding-bottom: 16px; margin-bottom: 20px; }}
  h1 {{ margin: 0; font-size: 28px; }}
  h2 {{ font-size: 18px; margin: 28px 0 8px; color: #0f6e6b; }}
  p, li {{ line-height: 1.7; }}
  .muted {{ color: #5c6b70; }}
  .box {{ background: #f4f7f6; border-radius: 12px; padding: 12px 16px; }}
  .warn {{ background: #f8ebe3; border-radius: 12px; padding: 12px 16px; }}
  table {{ width: 100%; border-collapse: collapse; }}
  td {{ padding: 6px 0; vertical-align: top; }}
  td:first-child {{ width: 34%; color: #5c6b70; }}
</style>
</head>
<body><main>{_page(payload, lang)}</main></body>
</html>"""


def _page(payload: dict, lang: str) -> str:
    proposal = payload.get("proposal") or {}
    review = payload.get("review") or {}
    imaging = payload.get("imaging")
    name = _pick(proposal, "name", lang)
    rationale = _pick(proposal, "rationale", lang)
    disclaimer = _pick(proposal, "disclaimer", lang)
    rows = [
        (_t(lang, "patient"), payload.get("patient_name") or "—"),
        (_t(lang, "birth"), payload.get("birth_date") or "—"),
        (_t(lang, "sex"), payload.get("gender") or "—"),
        (_t(lang, "episode"), payload.get("episode_title") or "—"),
        (_t(lang, "opened"), payload.get("opened_on") or "—"),
        (_t(lang, "complaint"), payload.get("chief_complaint") or "—"),
        (_t(lang, "pain"), str(payload.get("pain_level") if payload.get("pain_level") is not None else "—")),
        (_t(lang, "onset"), payload.get("onset_notes") or "—"),
        (_t(lang, "region"), payload.get("body_region") or "—"),
    ]
    history = payload.get("history") or []
    conditions = payload.get("conditions") or []
    rules = payload.get("rules") or []
    references = proposal.get("references") or []
    differential = proposal.get("differential") or []
    parts = [
        "<header>",
        f"<p class='muted'>{escape(_t(lang, 'brand'))}</p>",
        f"<h1>{escape(_t(lang, 'title'))}</h1>",
        f"<p class='muted'>{escape(_t(lang, 'confidential'))} · {escape(str(payload.get('generated_at') or ''))}</p>",
        "</header>",
        f"<h2>{escape(_t(lang, 'identity'))}</h2>",
        "<table>" + "".join(f"<tr><td>{escape(label)}</td><td>{escape(str(value))}</td></tr>" for label, value in rows) + "</table>",
        f"<h2>{escape(_t(lang, 'history'))}</h2>",
        _list(history, lang) or f"<p class='muted'>{escape(_t(lang, 'none'))}</p>",
        f"<h2>{escape(_t(lang, 'conditions'))}</h2>",
        _conditions(conditions, lang),
        f"<h2>{escape(_t(lang, 'ai'))}</h2>",
        "<div class='box'>",
        f"<p><strong>{escape(str(proposal.get('code') or '—'))}</strong> — {escape(name)}</p>",
        f"<p>{escape(_t(lang, 'confidence'))}: {escape(str(proposal.get('confidence') or '—'))}. {escape(_t(lang, 'score_note'))}</p>",
        f"<p>{escape(rationale)}</p>",
        f"<p class='muted'>{escape(disclaimer)}</p>",
        "</div>",
        _differential(differential, lang),
        f"<h2>{escape(_t(lang, 'rules'))}</h2>",
        _rules(rules, lang, bool(payload.get("rules_applied"))),
        f"<h2>{escape(_t(lang, 'imaging'))}</h2>",
        _imaging(imaging, lang),
        f"<h2>{escape(_t(lang, 'decision'))}</h2>",
        "<div class='box'>",
        f"<p>{escape(_t(lang, 'physician'))}: {escape(str(review.get('doctor_name') or '—'))}</p>",
        f"<p>{escape(_t(lang, 'decision_label'))}: {escape(_decision(review.get('decision'), lang))}</p>",
        f"<p>{escape(_t(lang, 'final'))}: {escape(str(review.get('final_code') or '—'))} — {escape(_final_name(review, lang))}</p>",
        f"<p>{escape(_t(lang, 'severity'))}: {escape(str(review.get('severity') or '—'))}</p>",
        f"<p>{escape(_t(lang, 'notes'))}: {escape(str(review.get('notes') or '—'))}</p>",
        "</div>",
        f"<h2>{escape(_t(lang, 'references'))}</h2>",
        _references(references, lang),
        f"<p class='warn'>{escape(_t(lang, 'safety'))}</p>",
    ]
    return "".join(parts)


def _pick(block: dict, stem: str, lang: str) -> str:
    return str(block.get(f"{stem}_{lang}") or block.get(f"{stem}_en") or "")


def _list(rows: list, lang: str) -> str:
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
        f"<li>{escape(str(row.get('condition_name') or ''))} — {escape(str(row.get('severity') or ''))}</li>"
        for row in rows
    ]
    return "<ul>" + "".join(items) + "</ul>"


def _differential(rows: list, lang: str) -> str:
    if not rows:
        return ""
    items = [
        f"<li>{escape(str(row.get('code') or ''))} — {escape(_pick(row, 'name', lang))}</li>" for row in rows
    ]
    return f"<h2>{escape(_t(lang, 'differential'))}</h2><ul>" + "".join(items) + "</ul>"


def _rules(rows: list, lang: str, applied: bool) -> str:
    if not applied:
        return f"<p>{escape(_t(lang, 'rules_off'))}</p>"
    if not rows:
        return f"<p class='muted'>{escape(_t(lang, 'none'))}</p>"
    items = [f"<li><strong>{escape(str(row.get('code') or ''))}</strong> — {escape(_pick(row, 'text', lang))}</li>" for row in rows]
    return "<ul>" + "".join(items) + "</ul>"


def _imaging(imaging: dict | None, lang: str) -> str:
    if not imaging:
        return f"<p>{escape(_t(lang, 'imaging_off'))}</p>"
    return (
        "<div class='box'>"
        f"<p>{escape(_pick(imaging, 'findings', lang))}</p>"
        f"<p class='muted'>{escape(_pick(imaging, 'disclaimer', lang))}</p>"
        "</div>"
    )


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


def _final_name(review: dict, lang: str) -> str:
    if lang == "ar" and review.get("final_name_ar"):
        return str(review["final_name_ar"])
    return str(review.get("final_name") or "—")


def _decision(value: str | None, lang: str) -> str:
    if value == "approved":
        return "اعتماد" if lang == "ar" else "Approved"
    if value == "modified":
        return "تعديل" if lang == "ar" else "Modified"
    return "بانتظار الطبيب" if lang == "ar" else "Waiting for the physician"


def _t(lang: str, key: str) -> str:
    return COPY[lang][key]


COPY = {
    "ar": {
        "brand": "إيمان في الحياة  ·  FAITH in LIFE",
        "title": "التقرير الطبي الذكي",
        "confidential": "سري — للاستخدام السريري",
        "identity": "بيانات الحالة",
        "patient": "اسم المريض",
        "birth": "تاريخ الولادة",
        "sex": "الجنس",
        "episode": "عنوان الحالة",
        "opened": "تاريخ الفتح",
        "complaint": "الشكوى الرئيسية",
        "pain": "درجة الألم من 10",
        "onset": "قصة البداية",
        "region": "منطقة الجسم",
        "history": "السوابق",
        "conditions": "الأمراض المزمنة",
        "ai": "الانطباع الأولي للذكاء الاصطناعي",
        "confidence": "درجة المطابقة",
        "score_note": "هذه مطابقة نمط وليست احتمالاً تشخيصياً مُجازاً.",
        "differential": "أنماط أخرى أضعف",
        "rules": "قواعد الخبرة السريرية",
        "rules_off": "لم تُشغَّل قواعد الخبرة في هذه الحالة بطلب المُدخل.",
        "imaging": "التصوير الشعاعي",
        "imaging_off": "لم يُطلب تحليل صورة. التصوير الشعاعي اختياري في هذا المسار.",
        "decision": "مراجعة الطبيب",
        "physician": "الطبيب",
        "decision_label": "القرار",
        "final": "التشخيص المعتمد",
        "severity": "الشدة",
        "notes": "ملاحظات الطبيب",
        "references": "المراجع",
        "safety": "إذا ظهر ألم صدري أو ضيق نفس أو ضعف مفاجئ أو فقدان تحكم بالأمعاء أو المثانة، توقف واطلب الإسعاف. هذا التقرير لا يأذن ببدء التمرين وحده.",
        "none": "لا يوجد",
    },
    "en": {
        "brand": "FAITH in LIFE",
        "title": "Intelligent medical report",
        "confidential": "Confidential — clinical use",
        "identity": "Case details",
        "patient": "Patient",
        "birth": "Date of birth",
        "sex": "Sex",
        "episode": "Episode",
        "opened": "Opened",
        "complaint": "Chief complaint",
        "pain": "Pain score out of 10",
        "onset": "Onset",
        "region": "Body region",
        "history": "History",
        "conditions": "Chronic conditions",
        "ai": "AI preliminary impression",
        "confidence": "Pattern score",
        "score_note": "This is a pattern match, not a validated diagnostic probability.",
        "differential": "Weaker alternative patterns",
        "rules": "Clinical rules",
        "rules_off": "The rules engine was not run for this case.",
        "imaging": "Radiographic imaging",
        "imaging_off": "Image analysis was not requested. Radiographs are optional on this path.",
        "decision": "Physician review",
        "physician": "Physician",
        "decision_label": "Decision",
        "final": "Approved diagnosis",
        "severity": "Severity",
        "notes": "Physician notes",
        "references": "References",
        "safety": "Chest pain, breathlessness, sudden weakness, or new loss of bowel or bladder control needs emergency care. This report does not by itself authorize exercise.",
        "none": "None recorded",
    },
}
