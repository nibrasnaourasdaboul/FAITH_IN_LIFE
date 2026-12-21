"""Expert-system boundary for clinical rules.

Planned library: experta.
Rule authoring stays in the governance tables until this module is approved.
"""


class ClinicalExpertService:
    # يقيّم قواعد الخبرة الاختيارية على حقائق الحالة.
    def evaluate(self, facts: dict, proposal: dict | None = None, enabled: bool = True) -> list[dict]:
        from app.modules.expert_system.engine import evaluate_rules

        return evaluate_rules(facts, proposal or {}, enabled=enabled)
