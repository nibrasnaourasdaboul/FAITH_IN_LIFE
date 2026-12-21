"""Curated symptom patterns for rehabilitation intake.

The matcher is decision support. It does not replace a physician, and the
confidence value is a pattern score, not a validated diagnostic probability.
Citations are public guidelines and peer-reviewed papers.
"""

REGIONS = ("shoulder", "knee", "lumbar", "cervical", "ankle", "hip", "elbow", "neuro")

SYMPTOMS = [
    {"id": "night_pain", "region": "shoulder", "en": "Night pain", "ar": "ألم ليلي"},
    {"id": "overhead", "region": "shoulder", "en": "Pain when lifting the arm", "ar": "ألم عند رفع الذراع"},
    {"id": "weakness_lift", "region": "shoulder", "en": "Weakness lifting", "ar": "ضعف عند الرفع"},
    {"id": "stiffness", "region": "shoulder", "en": "Shoulder stiffness", "ar": "تيبس الكتف"},
    {"id": "twisting", "region": "knee", "en": "Twisting injury", "ar": "إصابة مع التواء"},
    {"id": "swelling", "region": "knee", "en": "Knee swelling", "ar": "تورم الركبة"},
    {"id": "giving_way", "region": "knee", "en": "Knee gives way", "ar": "خذل في الركبة"},
    {"id": "stairs", "region": "knee", "en": "Pain on stairs", "ar": "ألم على الدرج"},
    {"id": "bending", "region": "lumbar", "en": "Pain when bending", "ar": "ألم عند الانحناء"},
    {"id": "leg_pain", "region": "lumbar", "en": "Pain spreading to the leg", "ar": "ألم يمتد إلى الساق"},
    {"id": "sitting", "region": "lumbar", "en": "Worse with sitting", "ar": "يسوء مع الجلوس"},
    {"id": "neck_stiffness", "region": "cervical", "en": "Neck stiffness", "ar": "تيبس الرقبة"},
    {"id": "arm_pain", "region": "cervical", "en": "Pain into the arm", "ar": "ألم يمتد إلى الذراع"},
    {"id": "headache", "region": "cervical", "en": "Related headache", "ar": "صداع مرافق"},
    {"id": "inversion", "region": "ankle", "en": "Rolled the ankle inward", "ar": "التواء الكاحل للداخل"},
    {"id": "ankle_swelling", "region": "ankle", "en": "Ankle swelling", "ar": "تورم الكاحل"},
    {"id": "unable_to_bear", "region": "ankle", "en": "Hard to bear weight", "ar": "صعوبة تحميل الوزن"},
    {"id": "groin_pain", "region": "hip", "en": "Groin or hip pain", "ar": "ألم في الأربية أو الورك"},
    {"id": "walking", "region": "hip", "en": "Pain when walking", "ar": "ألم عند المشي"},
    {"id": "grip_pain", "region": "elbow", "en": "Pain with gripping", "ar": "ألم عند القبض"},
    {"id": "lateral_elbow", "region": "elbow", "en": "Pain on the outer elbow", "ar": "ألم في الوجه الوحشي للمرفق"},
    {"id": "prior_stroke", "region": "neuro", "en": "Previous stroke, now in rehabilitation", "ar": "سكتة سابقة والحالة الآن للتأهيل"},
    {"id": "arm_weakness", "region": "neuro", "en": "One-sided arm weakness", "ar": "ضعف في ذراع واحد"},
    {"id": "gait_change", "region": "neuro", "en": "Walking has changed", "ar": "تغيّر المشي"},
    {"id": "not_acute", "region": "neuro", "en": "Symptoms are not sudden today", "ar": "الأعراض ليست مفاجئة اليوم"},
]

RED_FLAGS = [
    {"id": "bowel_bladder", "urgency": "emergency", "en": "New loss of bowel or bladder control", "ar": "فقدان جديد للتحكم بالأمعاء أو المثانة"},
    {"id": "saddle_anesthesia", "urgency": "emergency", "en": "Numbness in the saddle area", "ar": "خدر في منطقة السرج"},
    {"id": "bilateral_leg_weakness", "urgency": "emergency", "en": "Weakness in both legs", "ar": "ضعف في الساقين معاً"},
    {"id": "chest_pain", "urgency": "emergency", "en": "Chest pain", "ar": "ألم في الصدر"},
    {"id": "breathlessness", "urgency": "emergency", "en": "Shortness of breath", "ar": "ضيق النفس"},
    {"id": "acute_face_arm_speech", "urgency": "emergency", "en": "Sudden face, arm, or speech change", "ar": "تغيّر مفاجئ في الوجه أو الذراع أو الكلام"},
    {"id": "major_trauma", "urgency": "emergency", "en": "Major injury, fall from height, or road crash", "ar": "إصابة كبيرة أو سقوط من ارتفاع أو حادث سير"},
    {"id": "fever_back_pain", "urgency": "urgent", "en": "Fever with back pain", "ar": "حمى مع ألم الظهر"},
    {"id": "unexplained_weight_loss", "urgency": "urgent", "en": "Unexplained weight loss", "ar": "نقص وزن غير مفسّر"},
    {"id": "cancer_history", "urgency": "urgent", "en": "History of cancer", "ar": "سابقة إصابة بالسرطان"},
]

REFERENCES = {
    "shoulder": [
        {
            "title": "Rotator cuff related shoulder pain: assessment, management and uncertainties",
            "source": "Physical Therapy (Lewis, 2016)",
            "citation": "Lewis J. Phys Ther. 2016;96(6):750-764.",
            "url": "https://doi.org/10.2522/ptj.20150231",
        },
        {
            "title": "Management of Rotator Cuff Injuries: clinical practice guideline",
            "source": "American Academy of Orthopaedic Surgeons",
            "citation": "AAOS rotator cuff injury CPG.",
            "url": "https://www.aaos.org/quality/quality-programs/rotator-cuff-injuries/",
        },
    ],
    "frozen": [
        {
            "title": "Shoulder pain: frozen shoulder",
            "source": "NICE Clinical Knowledge Summaries",
            "citation": "NICE CKS Shoulder pain.",
            "url": "https://cks.nice.org.uk/topics/shoulder-pain/",
        }
    ],
    "acl": [
        {
            "title": "Management of Anterior Cruciate Ligament Injuries: evidence-based clinical practice guideline",
            "source": "American Academy of Orthopaedic Surgeons",
            "citation": "AAOS ACL injury CPG.",
            "url": "https://www.aaos.org/quality/quality-programs/anterior-cruciate-ligament-injuries/",
        },
        {
            "title": "Evidence-based recommendations for the management of anterior cruciate ligament rupture",
            "source": "British Journal of Sports Medicine",
            "citation": "Filbay SR, Grindem H. Br J Sports Med. 2019;53:1444-1451.",
            "url": "https://doi.org/10.1136/bjsports-2018-099982",
        },
    ],
    "oa": [
        {
            "title": "Osteoarthritis in over 16s: diagnosis and management",
            "source": "NICE guideline NG226",
            "citation": "NICE NG226, 2022.",
            "url": "https://www.nice.org.uk/guidance/ng226",
        }
    ],
    "back": [
        {
            "title": "Low back pain and sciatica in over 16s: assessment and management",
            "source": "NICE guideline NG59",
            "citation": "NICE NG59.",
            "url": "https://www.nice.org.uk/guidance/ng59",
        },
        {
            "title": "WHO guideline for non-surgical management of chronic primary low back pain in adults",
            "source": "World Health Organization, 2023",
            "citation": "WHO 2023.",
            "url": "https://www.who.int/publications/i/item/9789240081789",
        },
    ],
    "neck": [
        {
            "title": "Neck Pain: Revision 2017 clinical practice guideline",
            "source": "Journal of Orthopaedic & Sports Physical Therapy",
            "citation": "Blanpied PR, et al. J Orthop Sports Phys Ther. 2017;47(7):A1-A83.",
            "url": "https://doi.org/10.2519/jospt.2017.0302",
        }
    ],
    "ankle": [
        {
            "title": "Diagnosis, treatment and prevention of ankle sprains: update of an evidence-based clinical guideline",
            "source": "British Journal of Sports Medicine",
            "citation": "Vuurberg G, et al. Br J Sports Med. 2018;52:956.",
            "url": "https://doi.org/10.1136/bjsports-2017-098106",
        }
    ],
    "elbow": [
        {
            "title": "Lateral Elbow Pain and Muscle Function Impairments: clinical practice guideline",
            "source": "Journal of Orthopaedic & Sports Physical Therapy",
            "citation": "Lucado AM, et al. J Orthop Sports Phys Ther. 2022;52(12):CPG1-CPG111.",
            "url": "https://doi.org/10.2519/jospt.2022.0302",
        }
    ],
    "stroke": [
        {
            "title": "Guidelines for Adult Stroke Rehabilitation and Recovery",
            "source": "American Heart Association / American Stroke Association",
            "citation": "Winstein CJ, et al. Stroke. 2016;47:e98-e169.",
            "url": "https://doi.org/10.1161/STR.0000000000000098",
        },
        {
            "title": "Stroke and transient ischaemic attack in over 16s: diagnosis and initial management",
            "source": "NICE guideline NG128",
            "citation": "NICE NG128. Acute stroke is an emergency, not a home-exercise problem.",
            "url": "https://www.nice.org.uk/guidance/ng128",
        },
    ],
    "cauda": [
        {
            "title": "Low back pain and sciatica in over 16s, red flag features",
            "source": "NICE guideline NG59",
            "citation": "NICE NG59 red-flag assessment, including cauda equina features.",
            "url": "https://www.nice.org.uk/guidance/ng59",
        }
    ],
}

CONDITIONS = [
    {
        "code": "M75.1",
        "region": "shoulder",
        "specialty": "shoulder",
        "severity": "moderate",
        "name_en": "Rotator cuff related shoulder pain",
        "name_ar": "ألم الكتف المرتبط بالكفة المدورة",
        "symptom_ids": ["night_pain", "overhead", "weakness_lift"],
        "keywords": ["shoulder", "overhead", "rotator", "كتف"],
        "rationale_en": "Night pain with overhead reaching is a common pattern in rotator cuff related shoulder pain. This is a preliminary label for clinician review.",
        "rationale_ar": "الألم الليلي مع صعوبة رفع الذراع نمط شائع في ألم الكتف المرتبط بالكفة المدورة. هذه تسمية أولية بانتظار مراجعة الطبيب.",
        "references": REFERENCES["shoulder"],
    },
    {
        "code": "M75.0",
        "region": "shoulder",
        "specialty": "shoulder",
        "severity": "moderate",
        "name_en": "Adhesive capsulitis pattern",
        "name_ar": "نمط التهاب المحفظة اللاصق في الكتف",
        "symptom_ids": ["stiffness", "night_pain"],
        "keywords": ["stiff", "frozen", "تيبس"],
        "rationale_en": "Marked stiffness with shoulder pain can fit an adhesive capsulitis pattern. Range of motion must be examined by a clinician.",
        "rationale_ar": "التيبس الواضح مع ألم الكتف قد يوافق نمط التهاب المحفظة اللاصق. مدى الحركة يحتاج فحص الطبيب.",
        "references": REFERENCES["frozen"],
    },
    {
        "code": "S83.51",
        "region": "knee",
        "specialty": "knee",
        "severity": "moderate",
        "name_en": "Anterior cruciate ligament sprain pattern",
        "name_ar": "نمط التواء الرباط الصليبي الأمامي",
        "symptom_ids": ["twisting", "swelling", "giving_way"],
        "keywords": ["twist", "giving way", "acl", "التواء", "خذل"],
        "rationale_en": "A twisting injury with swelling and giving way is a recognized pattern for anterior cruciate ligament injury. Imaging and examination decide the grade.",
        "rationale_ar": "الإصابة مع التواء والتورم والخذل نمط معروف لإصابة الرباط الصليبي الأمامي. الفحص والتصوير يحددان الدرجة.",
        "references": REFERENCES["acl"],
    },
    {
        "code": "M17.1",
        "region": "knee",
        "specialty": "knee",
        "severity": "mild",
        "name_en": "Knee osteoarthritis pattern",
        "name_ar": "نمط فصال عظمي في الركبة",
        "symptom_ids": ["stairs", "swelling"],
        "keywords": ["stairs", "osteoarthritis", "درج"],
        "rationale_en": "Activity-related knee pain, especially on stairs, can fit an osteoarthritis pattern in adults. NICE NG226 supports a clinical diagnosis without routine imaging.",
        "rationale_ar": "ألم الركبة المرتبط بالنشاط، خاصة على الدرج، قد يوافق نمط الفصال العظمي لدى البالغين. إرشاد NICE NG226 يدعم التشخيص السريري من غير تصوير روتيني.",
        "references": REFERENCES["oa"],
    },
    {
        "code": "M54.50",
        "region": "lumbar",
        "specialty": "spine",
        "severity": "mild",
        "name_en": "Low back pain without a specific serious cause identified",
        "name_ar": "ألم أسفل الظهر من غير سبب خطير محدد",
        "symptom_ids": ["bending", "sitting"],
        "keywords": ["back", "lumbar", "ظهر"],
        "rationale_en": "Mechanical low back pain that changes with bending or sitting, and without red flags, is usually managed first with assessment, advice, and activity. Serious causes must be excluded by the clinician.",
        "rationale_ar": "ألم أسفل الظهر الميكانيكي الذي يتغير مع الانحناء أو الجلوس، ومن غير علامات إنذار، يُدار أولاً بالتقييم والنصيحة والنشاط. الأسباب الخطيرة يستبعدها الطبيب.",
        "references": REFERENCES["back"],
    },
    {
        "code": "M54.16",
        "region": "lumbar",
        "specialty": "spine",
        "severity": "moderate",
        "name_en": "Lumbar radiculopathy pattern",
        "name_ar": "نمط اعتلال جذر عصبي قطني",
        "symptom_ids": ["leg_pain", "bending"],
        "keywords": ["sciatica", "leg", "ساق"],
        "rationale_en": "Back pain with pain spreading down one leg suggests a radicular pattern. Bowel, bladder, or saddle symptoms are an emergency and are handled separately.",
        "rationale_ar": "ألم الظهر مع امتداده في ساق واحدة يوحي بنمط جذري. أعراض الأمعاء أو المثانة أو منطقة السرج حالة إسعافية وتُعالج في مسار منفصل.",
        "references": REFERENCES["back"],
    },
    {
        "code": "M54.2",
        "region": "cervical",
        "specialty": "spine",
        "severity": "mild",
        "name_en": "Neck pain pattern",
        "name_ar": "نمط ألم الرقبة",
        "symptom_ids": ["neck_stiffness", "headache"],
        "keywords": ["neck", "رقبة"],
        "rationale_en": "Neck pain with stiffness is commonly a mechanical pattern. Pain or weakness spreading into the arm needs clinician examination.",
        "rationale_ar": "ألم الرقبة مع التصلب غالباً نمط ميكانيكي. الألم أو الضعف الممتد إلى الذراع يحتاج فحص الطبيب.",
        "references": REFERENCES["neck"],
    },
    {
        "code": "M54.12",
        "region": "cervical",
        "specialty": "spine",
        "severity": "moderate",
        "name_en": "Cervical radiculopathy pattern",
        "name_ar": "نمط اعتلال جذر عصبي رقبي",
        "symptom_ids": ["arm_pain", "neck_stiffness"],
        "keywords": ["arm", "ذراع"],
        "rationale_en": "Neck pain with pain into the arm can fit a cervical radicular pattern. Sudden face, arm, and speech change is an emergency and is not this pattern.",
        "rationale_ar": "ألم الرقبة مع امتداده إلى الذراع قد يوافق نمطاً جذرياً رقبياً. التغيّر المفاجئ في الوجه والذراع والكلام حالة إسعافية وليس هذا النمط.",
        "references": REFERENCES["neck"],
    },
    {
        "code": "S93.40",
        "region": "ankle",
        "specialty": "ankle",
        "severity": "moderate",
        "name_en": "Ankle sprain pattern",
        "name_ar": "نمط التواء الكاحل",
        "symptom_ids": ["inversion", "ankle_swelling"],
        "keywords": ["ankle", "sprain", "كاحل"],
        "rationale_en": "An inward roll with swelling is the usual ankle-sprain pattern. Inability to bear weight is a reason for a clinician to consider imaging, using the Ottawa ankle rules.",
        "rationale_ar": "التواء الكاحل للداخل مع التورم هو النمط المعتاد لالتواء الكاحل. عدم القدرة على تحميل الوزن سبب ليفكر الطبيب في التصوير وفق قواعد أوتاوا للكاحل.",
        "references": REFERENCES["ankle"],
    },
    {
        "code": "M16.1",
        "region": "hip",
        "specialty": "hip",
        "severity": "mild",
        "name_en": "Hip osteoarthritis pattern",
        "name_ar": "نمط فصال عظمي في الورك",
        "symptom_ids": ["groin_pain", "walking"],
        "keywords": ["hip", "groin", "ورك"],
        "rationale_en": "Activity-related groin or hip pain in adults can fit an osteoarthritis pattern. NICE NG226 applies to hip as well as knee.",
        "rationale_ar": "ألم الأربية أو الورك المرتبط بالنشاط لدى البالغين قد يوافق نمط الفصال العظمي. إرشاد NICE NG226 يشمل الورك والركبة.",
        "references": REFERENCES["oa"],
    },
    {
        "code": "M77.1",
        "region": "elbow",
        "specialty": "elbow",
        "severity": "mild",
        "name_en": "Lateral elbow tendinopathy pattern",
        "name_ar": "نمط اعتلال وتر المرفق الوحشي",
        "symptom_ids": ["grip_pain", "lateral_elbow"],
        "keywords": ["elbow", "grip", "مرفق"],
        "rationale_en": "Outer-elbow pain that increases with gripping fits lateral elbow tendinopathy. A clinician confirms the tendon exam before a care plan.",
        "rationale_ar": "ألم الوجه الوحشي للمرفق الذي يزيد مع القبض يوافق اعتلال الوتر الوحشي. الطبيب يؤكد فحص الوتر قبل الخطة.",
        "references": REFERENCES["elbow"],
    },
    {
        "code": "I69.351",
        "region": "neuro",
        "specialty": "neuro",
        "severity": "moderate",
        "name_en": "Hemiplegia following cerebral infarction, rehabilitation phase",
        "name_ar": "شلل شقي بعد احتشاء دماغي، في مرحلة التأهيل",
        "symptom_ids": ["prior_stroke", "arm_weakness", "gait_change", "not_acute"],
        "keywords": ["stroke", "hemiplegia", "سكتة", "تأهيل"],
        "rationale_en": "A past stroke with ongoing one-sided weakness is a rehabilitation pattern, only when the person confirms the event is not happening now. A new sudden deficit is an emergency under NICE NG128.",
        "rationale_ar": "سكتة سابقة مع ضعف مستمر في جهة واحدة نمط تأهيلي، فقط عندما يؤكد الشخص أن الحدث ليس حادثاً الآن. العجز المفاجئ الجديد حالة إسعافية وفق NICE NG128.",
        "references": REFERENCES["stroke"],
    },
]

EMERGENCY_IDS = {item["id"] for item in RED_FLAGS if item["urgency"] == "emergency"}
URGENT_IDS = {item["id"] for item in RED_FLAGS if item["urgency"] == "urgent"}
