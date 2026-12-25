"""محوّلات واجهات الرؤية: التحقق من المفتاح ثم قراءة الدراسة بتحليل شعاعي مفصّل.

المزوّدون المدعومون: OpenAI وGemini وGroq وOpenRouter وأي واجهة متوافقة مع OpenAI.
"""

from __future__ import annotations

import base64
import json
import re
from typing import Any

import httpx

PROVIDER_DEFAULTS = {
    "openai": {"base_url": "https://api.openai.com/v1", "model_name": "gpt-4o-mini", "style": "openai"},
    "groq": {"base_url": "https://api.groq.com/openai/v1", "model_name": "llama-3.2-90b-vision-preview", "style": "openai"},
    "openrouter": {"base_url": "https://openrouter.ai/api/v1", "model_name": "openai/gpt-4o-mini", "style": "openai"},
    "gemini": {"base_url": "https://generativelanguage.googleapis.com/v1beta", "model_name": "gemini-2.0-flash", "style": "gemini"},
    "openai_compatible": {"base_url": "", "model_name": "gpt-4o-mini", "style": "openai"},
}

ANALYSIS_PROMPT = """You are assisting a licensed physician by writing a thorough, structured, clinically clear radiographic review of a medical image.
Return JSON only, with this exact shape:
{
  "impression": "clear concise english clinical impression",
  "impression_ar": "انطباع سريري عربي واضح وموجز",
  "anatomical_region_en": "exact visible bones, joints, and projection/view (e.g., AP and lateral views of the right shoulder)",
  "anatomical_region_ar": "تحديد دقيق للعظام والمفاصل والوضعيات الظاهرة في الصورة",
  "image_quality_en": "brief clinical note on exposure, positioning, centering, and diagnostic adequacy",
  "image_quality_ar": "تقييم سريري موجز للوضعية والتعريض ووضوح الصورة وكفايتها للفحص",
  "findings_en": "detailed, systematic multi-sentence radiographic description covering: (1) anatomical structures visualized and view, (2) bone alignment and cortical integrity, (3) fracture or lesion specifics if present (exact site, pattern, displacement, angulation, articular involvement), (4) joint spaces and articular surfaces, (5) surrounding soft tissues, swelling, calcifications, or foreign bodies/hardware, and (6) whether the image matches the stated body region",
  "findings_ar": "وصف شعاعي تفصيلي ومنظم من عدة جمل يغطي: (1) البنى التشريحية والوضعية الظاهرة، (2) استقامة العظام وسلامة القشرة العظمية، (3) تفاصيل أي كسر أو آفة إن وجدت (الموقع الدقيق، النمط، الانزياح، التزاوي، إصابة السطح المفصلي)، (4) المسافات والأسطح المفصلية، (5) الأنسجة الرخوة المحيطة والتورم والتكلسات أو الأجسام الغريبة، و(6) مدى تطابق الصورة مع المنطقة المذكورة",
  "key_observations_en": ["detailed clinical observation 1", "detailed clinical observation 2", "detailed clinical observation 3"],
  "key_observations_ar": ["ملاحظة سريرية تفصيلية 1", "ملاحظة سريرية تفصيلية 2", "ملاحظة سريرية تفصيلية 3"],
  "recommendations_en": ["clear clinical next step or follow-up view 1", "clinical correlation or care recommendation 2"],
  "recommendations_ar": ["خطوة سريرية مقترحة أو وضعية تصوير إضافية 1", "توصية بالمتابعة السريرية 2"],
  "patient_impression_en": "one simple everyday sentence saying what the image shows, with zero medical jargon",
  "patient_impression_ar": "جملة واحدة بسيطة جداً بكلمات يومية توضّح ما تُظهره الصورة بدون أي مصطلحات طبية معقدة",
  "patient_explanation_en": "clear, warm, thorough everyday explanation (3-5 simple sentences) of what the image shows for the patient and their family/guardian. Write at an 8th-grade reading level. Never use unexplained anatomical or medical terms (like cortical, subacromial, glenohumeral, glenoid, osteophyte, diaphysis, displacement); use everyday words like bone edge, joint space, alignment, fracture, swelling",
  "patient_explanation_ar": "شرح تفصيلي واضح ودافئ من 3 إلى 5 جمل بسيطة يفهمه أي شخص غير متخصص (المريض والمرافق). لا تستخدم مصطلحات طبية معقدة مثل (القشرة العظمية، تحت الأخرم، الحقاني العضدي، الظنبوب والشظية دون توضيح، انحشار، تكلس) بل استخدم كلمات يومية مثل (حافة العظم، الفراغ بين العظام، استقامة العظم، كسر، تورم، عظم الساق الكبير/الصغير)",
  "patient_observations_en": ["simple everyday bullet point 1 about the image", "simple everyday bullet point 2"],
  "patient_observations_ar": ["نقطة بسيطة وواضحة 1 يفهمها المريض عمّا يظهر في الصورة", "نقطة بسيطة وواضحة 2"],
  "patient_recommendations_en": ["simple everyday next step 1 for the patient", "simple next step 2"],
  "patient_recommendations_ar": ["خطوة بسيطة وعملية 1 للمريض والمرافق", "خطوة بسيطة 2"],
  "confidence": 0.0,
  "hypotheses": [{"label": "short english label", "possibility": 0.0}],
  "fracture_box": [0.0, 0.0, 0.0, 0.0]
}
Use possibility and confidence between 0 and 1.
Write rich, genuinely informative clinical descriptions in findings_en/findings_ar and patient_explanation_en/patient_explanation_ar rather than a one-line summary.
Do NOT include technical AI terms, model names, fusion terms, or numeric match/conflict scores inside any text field.
fracture_box is [x, y, width, height]. Every one of those four numbers must be a decimal between 0 and 1, never a pixel count. The origin is the top-left corner of the image.
Put the box tightly around a visible fracture, including a small margin. If no fracture is visible, set fracture_box to null.
Do not mark the whole limb, and do not invent a box.
If the image is unreadable, set impression to insufficient_or_unreadable and fracture_box to null.
If the stated body region does not match the image, still report the visible anatomy and findings in detail, and clearly mention the mismatch in the findings and patient explanation.
Do not claim a final diagnosis. This is preliminary decision support.
Clinical context:
"""


# ينفّذ طلب HTTP. الاختبارات تستبدل هذه الدالة حتى لا تُستدعى الشبكة.
async def send_http(method: str, url: str, **kwargs: Any) -> httpx.Response:
    timeout = kwargs.pop("timeout", 45.0)
    async with httpx.AsyncClient(timeout=timeout) as client:
        return await client.request(method, url, **kwargs)


# يصف فشل الشبكة بنوع الاستثناء حتى لا يبقى السبب فارغاً.
def _network_detail(exc: Exception) -> str:
    text = str(exc).strip() or repr(exc)
    return f"{type(exc).__name__}: {text}"[:400]


# يتحقق أن المفتاح يعمل عبر طلب قائمة النماذج لدى المزوّد.
async def verify_credential(provider: str, api_key: str, base_url: str | None, model_name: str | None) -> dict:
    meta = _meta(provider, base_url, model_name)
    try:
        if meta["style"] == "gemini":
            response = await send_http("GET", f"{meta['base_url']}/models", headers=_gemini_headers(api_key))
        else:
            response = await send_http(
                "GET",
                f"{meta['base_url']}/models",
                headers=_openai_headers(api_key, provider),
            )
        if response.status_code >= 400:
            return {"ok": False, "error": f"http_{response.status_code}", "detail": response.text[:400]}
        return {"ok": True, "error": None, "detail": "verified"}
    except Exception as exc:
        return {"ok": False, "error": "network", "detail": _network_detail(exc)}


# يرسل صورة PNG وسياق الحالة إلى نموذج واحد ويقرأ JSON منظّماً.
async def analyze_with_credential(
    provider: str,
    api_key: str,
    base_url: str | None,
    model_name: str | None,
    png_bytes: bytes,
    context: dict,
) -> dict:
    meta = _meta(provider, base_url, model_name)
    prompt = ANALYSIS_PROMPT + json.dumps(context, ensure_ascii=False)
    encoded = base64.b64encode(png_bytes).decode("ascii")
    try:
        if meta["style"] == "gemini":
            payload = {
                "model": meta["model_name"],
                "input": [
                    {"type": "text", "text": prompt},
                    {"type": "image", "data": encoded, "mime_type": "image/png"},
                ],
            }
            response = await send_http(
                "POST",
                f"{meta['base_url']}/interactions",
                headers=_gemini_headers(api_key),
                json=payload,
                timeout=90.0,
            )
            text = _gemini_text(response)
        else:
            payload = {
                "model": meta["model_name"],
                "temperature": 0.1,
                "messages": [
                    {
                        "role": "user",
                        "content": [
                            {"type": "text", "text": prompt},
                            {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{encoded}"}},
                        ],
                    }
                ],
            }
            response = await send_http(
                "POST",
                f"{meta['base_url']}/chat/completions",
                headers=_openai_headers(api_key, provider),
                json=payload,
                timeout=90.0,
            )
            text = _openai_text(response)
        if response.status_code >= 400:
            return _failed(provider, meta["model_name"], f"http_{response.status_code}", response.text[:400])
        parsed = _parse_json(text)
        if parsed is None:
            return _failed(provider, meta["model_name"], "invalid_json", text[:400])
        parsed.update({"ok": True, "provider": provider, "model_name": meta["model_name"]})
        return parsed
    except Exception as exc:
        return _failed(provider, meta["model_name"], "network", _network_detail(exc))


# يرسل مفتاح Gemini في الترويسة حتى لا يظهر داخل عنوان الطلب.
def _gemini_headers(api_key: str) -> dict[str, str]:
    return {"x-goog-api-key": api_key, "Content-Type": "application/json"}


# يبني ترويسة OpenAI ويضيف ترويسة OpenRouter عند الحاجة.
def _openai_headers(api_key: str, provider: str) -> dict[str, str]:
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    if provider == "openrouter":
        headers["HTTP-Referer"] = "https://faithinlife.local"
        headers["X-Title"] = "FAITH in LIFE"
    return headers


# يكمّل عنوان المزوّد واسم النموذج من القيم الافتراضية.
def _meta(provider: str, base_url: str | None, model_name: str | None) -> dict:
    defaults = PROVIDER_DEFAULTS.get(provider) or PROVIDER_DEFAULTS["openai_compatible"]
    style = "gemini" if provider == "gemini" else defaults["style"]
    raw = (base_url or defaults["base_url"] or "").rstrip("/")
    return {
        "style": style,
        "base_url": _gemini_root(raw) if style == "gemini" else raw,
        "model_name": model_name or defaults["model_name"],
    }


# يعيد جذر واجهة Gemini حتى لو أدخل المستخدم مسار interactions أو models.
def _gemini_root(base_url: str) -> str:
    root = (base_url or PROVIDER_DEFAULTS["gemini"]["base_url"]).rstrip("/")
    for suffix in ("/interactions", "/models"):
        if root.endswith(suffix):
            root = root[: -len(suffix)]
    if "generativelanguage.googleapis.com" in root and not root.endswith(("/v1", "/v1beta")):
        root = f"{root}/v1beta"
    return root


# يستخرج نص رد Gemini من واجهة interactions أو من generateContent.
def _gemini_text(response: httpx.Response) -> str:
    try:
        body = response.json()
    except Exception:
        return response.text
    if isinstance(body, dict) and body.get("output_text"):
        return str(body["output_text"])
    pieces: list[str] = []
    steps = body.get("steps") if isinstance(body, dict) else None
    for step in steps or []:
        if not isinstance(step, dict):
            continue
        # خطوة التفكير ليست قراءة شعاعية، لذلك تُتجاهل.
        if step.get("type") in {"thought", "user_input"}:
            continue
        content = step.get("content")
        if isinstance(content, str):
            pieces.append(content)
        elif isinstance(content, list):
            for part in content:
                if isinstance(part, dict) and part.get("text"):
                    pieces.append(str(part["text"]))
        if step.get("text"):
            pieces.append(str(step["text"]))
    if pieces:
        return "\n".join(pieces)
    outputs = body.get("outputs") if isinstance(body, dict) else None
    for item in outputs or []:
        if isinstance(item, dict) and item.get("text"):
            pieces.append(str(item["text"]))
        elif isinstance(item, str):
            pieces.append(item)
    if pieces:
        return "\n".join(pieces)
    try:
        return body["candidates"][0]["content"]["parts"][0]["text"]
    except Exception:
        return response.text


# يستخرج نص رد الواجهات المتوافقة مع OpenAI.
def _openai_text(response: httpx.Response) -> str:
    try:
        body = response.json()
        return body["choices"][0]["message"]["content"]
    except Exception:
        return response.text


# يقرأ JSON حتى لو أحاطه النموذج بسياج شيفرة.
def _parse_json(text: str) -> dict | None:
    raw = (text or "").strip()
    if raw.startswith("```"):
        raw = re.sub(r"^```(?:json)?", "", raw).removesuffix("```").strip()
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", raw, re.S)
        if not match:
            return None
        try:
            parsed = json.loads(match.group(0))
        except json.JSONDecodeError:
            return None
    return parsed if isinstance(parsed, dict) else None


# يسجّل فشل نموذج واحد من غير اختراع قراءة.
def _failed(provider: str, model_name: str, error: str, detail: str) -> dict:
    return {
        "ok": False,
        "provider": provider,
        "model_name": model_name,
        "error": error,
        "detail": detail,
        "impression": "insufficient_or_unreadable",
        "confidence": 0.0,
    }
