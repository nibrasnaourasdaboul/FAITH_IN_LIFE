"""RAG and medical-imaging boundary.

Planned libraries: langchain, ollama, pydicom.
Embeddings belong on embedding_indexes.embedding (pgvector).
"""


class ClinicalRetrievalService:
    # مكان مخصص لاحقاً للإجابة من المعرفة الطبية.
    def answer(self, question: str, patient_id: str) -> dict:
        raise NotImplementedError("RAG is not enabled yet.")


class ImagingPreviewService:
    # يلخّص دراسة بعد تشغيل الوكيل ودمج دوبوا–براد.
    async def summarize_study(self, credentials: list[dict], png_bytes: bytes, context: dict) -> dict:
        from app.modules.rag_imaging.agent import analyze_study

        return await analyze_study(credentials, png_bytes, context)
