import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import { Button, Card, Field, inputClass, useToast } from "@/components/ui";
import { api } from "@/lib/api";
import { useAuth } from "@/store/auth";

function PageTitle({ kicker, title, body }: { kicker: string; title: string; body?: string }) {
  return (
    <header className="mb-6 text-start">
      <p className="text-sm font-semibold text-teal">{kicker}</p>
      <h1 className="mt-1 text-3xl font-extrabold sm:text-4xl">{title}</h1>
      {body ? <p className="mt-2 text-mist">{body}</p> : null}
    </header>
  );
}

type Catalog = {
  regions: string[];
  symptoms: { id: string; region: string; en: string; ar: string }[];
  red_flags: { id: string; urgency: string; en: string; ar: string }[];
};

type EpisodeRow = {
  episode_id: string;
  episode_title: string | null;
  status: string | null;
  patient_name: string | null;
  diagnosis_name: string | null;
  diagnosis_code: string | null;
  doctor_name: string | null;
  assignment_status: string | null;
  opened_on: string | null;
};

type Proposal = {
  code?: string;
  name_en?: string;
  name_ar?: string;
  confidence?: number;
  urgency?: string;
  rationale_en?: string;
  rationale_ar?: string;
  disclaimer_en?: string;
  disclaimer_ar?: string;
  references?: { title: string; url?: string }[];
};

type EpisodeDetail = EpisodeRow & {
  chief_complaint?: string | null;
  pain_level?: string | null;
  onset_notes?: string | null;
  proposal?: Proposal | null;
  history?: { history_type?: string; description?: string }[];
  conditions?: { condition_name?: string; severity?: string }[];
  imaging?: { modality?: string; findings_en?: string; findings_ar?: string; disclaimer_en?: string; disclaimer_ar?: string } | null;
  approval?: { decision?: string; notes?: string } | null;
};

type ReportRow = { report_id: string; episode_id: string; generated_at: string | null };
type Notice = { notification_id: string; title: string | null; body: string | null; read_flag: boolean; kind: string | null };
type Physician = { doctor_id: string; full_name: string | null; specialization: string | null };
type ChatPerson = {
  user_id: string;
  name: string | null;
  role: string | null;
  avatar: string | null;
  online: boolean;
  last_seen_at: string | null;
};
type Conversation = {
  conversation_id: string;
  episode_id: string;
  episode_title: string | null;
  conversation_type: string | null;
  participants: ChatPerson[];
  peer: ChatPerson | null;
};
type ChatMessage = {
  message_id: string;
  sender_name: string | null;
  sender_avatar: string | null;
  content: string | null;
  sent_at: string | null;
  mine: boolean;
  is_medical_alert: boolean;
  receipt: "sent" | "delivered" | "read";
};

function labelOf(item: { en: string; ar: string }, language: string) {
  return language.startsWith("en") ? item.en : item.ar;
}

function proposalName(proposal: Proposal | null | undefined, language: string) {
  if (!proposal) return "";
  return language.startsWith("en") ? proposal.name_en || "" : proposal.name_ar || proposal.name_en || "";
}

export function RecordPage() {
  const { t, i18n } = useTranslation();
  const toast = useToast();
  const catalog = useQuery({ queryKey: ["catalog"], queryFn: () => api<Catalog>("/api/v1/records/catalog") });
  const episodes = useQuery({ queryKey: ["episodes"], queryFn: () => api<EpisodeRow[]>("/api/v1/records/episodes") });
  const [region, setRegion] = useState("shoulder");
  const [symptoms, setSymptoms] = useState<string[]>([]);
  const [flags, setFlags] = useState<string[]>([]);
  const [rules, setRules] = useState(true);
  const [created, setCreated] = useState<string | null>(null);
  const detail = useQuery({
    queryKey: ["episode", created],
    queryFn: () => api<EpisodeDetail>(`/api/v1/records/episodes/${created}`),
    enabled: Boolean(created),
  });
  const symptomChoices = (catalog.data?.symptoms || []).filter((item) => item.region === region);
  return (
    <div>
      <PageTitle kicker={t("recordKicker")} title={t("record")} body={t("recordBody")} />
      <div className="grid gap-4 lg:grid-cols-[1.2fr_0.8fr]">
        <Card>
          <form
            className="grid gap-4"
            onSubmit={async (event) => {
              event.preventDefault();
              const form = new FormData(event.currentTarget);
              try {
                const result = await api<{ episode_id: string }>("/api/v1/records/episodes", {
                  method: "POST",
                  body: JSON.stringify({
                    episode_title: String(form.get("title") || ""),
                    chief_complaint: String(form.get("complaint") || ""),
                    pain_level: Number(form.get("pain") || 0),
                    onset_notes: String(form.get("onset") || ""),
                    body_region: region,
                    symptoms,
                    red_flags: flags,
                    height_cm: form.get("height") ? Number(form.get("height")) : null,
                    weight_kg: form.get("weight") ? Number(form.get("weight")) : null,
                    blood_type: String(form.get("blood") || "") || null,
                    address: String(form.get("address") || "") || null,
                    emergency_notes: String(form.get("emergency") || "") || null,
                    history: form.get("history")
                      ? [{ history_type: "history", description: String(form.get("history")) }]
                      : [],
                    conditions: form.get("condition")
                      ? [{ condition_name: String(form.get("condition")), severity: "noted" }]
                      : [],
                    use_expert_system: rules,
                  }),
                });
                setCreated(result.episode_id);
                toast(t("saved"));
                await episodes.refetch();
              } catch (error) {
                toast(error instanceof Error ? error.message : t("loading"), "bad");
              }
            }}
          >
            <Field label={t("episodeTitle")}><input className={inputClass} name="title" required /></Field>
            <Field label={t("complaint")}><textarea className={`${inputClass} min-h-24 py-3`} name="complaint" required /></Field>
            <Field label={t("onset")}><textarea className={`${inputClass} min-h-20 py-3`} name="onset" required /></Field>
            <div className="grid gap-4 sm:grid-cols-2">
              <Field label={t("painScore")}><input className={inputClass} name="pain" type="number" min={0} max={10} defaultValue={4} required /></Field>
              <Field label={t("bodyRegion")}>
                <select className={inputClass} value={region} onChange={(event) => { setRegion(event.target.value); setSymptoms([]); }}>
                  {(catalog.data?.regions || ["shoulder"]).map((item) => <option key={item} value={item}>{t(`region_${item}`)}</option>)}
                </select>
              </Field>
              <Field label={t("height")}><input className={inputClass} name="height" type="number" step="0.1" /></Field>
              <Field label={t("weight")}><input className={inputClass} name="weight" type="number" step="0.1" /></Field>
              <Field label={t("blood")}><input className={inputClass} name="blood" /></Field>
              <Field label={t("address")}><input className={inputClass} name="address" /></Field>
            </div>
            <Field label={t("history")}><textarea className={`${inputClass} min-h-20 py-3`} name="history" /></Field>
            <Field label={t("chronic")}><input className={inputClass} name="condition" /></Field>
            <Field label={t("emergencyNotes")}><input className={inputClass} name="emergency" /></Field>
            <fieldset>
              <legend className="mb-2 text-sm font-semibold">{t("symptoms")}</legend>
              <div className="grid gap-2">
                {symptomChoices.map((item) => (
                  <label key={item.id} className="flex items-center gap-2 text-sm">
                    <input type="checkbox" checked={symptoms.includes(item.id)} onChange={() => setSymptoms((current) => current.includes(item.id) ? current.filter((id) => id !== item.id) : [...current, item.id])} />
                    {labelOf(item, i18n.language)}
                  </label>
                ))}
              </div>
            </fieldset>
            <fieldset>
              <legend className="mb-2 text-sm font-semibold">{t("redFlags")}</legend>
              <div className="grid gap-2">
                {(catalog.data?.red_flags || []).map((item) => (
                  <label key={item.id} className="flex items-center gap-2 text-sm">
                    <input type="checkbox" checked={flags.includes(item.id)} onChange={() => setFlags((current) => current.includes(item.id) ? current.filter((id) => id !== item.id) : [...current, item.id])} />
                    {labelOf(item, i18n.language)}
                  </label>
                ))}
              </div>
            </fieldset>
            <label className="flex items-center gap-2 text-sm font-semibold">
              <input type="checkbox" checked={rules} onChange={(event) => setRules(event.target.checked)} />
              {t("useRules")}
            </label>
            <Button type="submit">{t("sendForReview")}</Button>
          </form>
        </Card>
        <div className="grid gap-4">
          <Card>
            <p className="font-bold">{t("myCases")}</p>
            <div className="mt-3 space-y-2">
              {(episodes.data || []).map((row) => (
                <button key={row.episode_id} className="block w-full rounded-2xl bg-sand px-3 py-3 text-start" onClick={() => setCreated(row.episode_id)}>
                  <span className="font-semibold">{row.episode_title}</span>
                  <span className="mt-1 block text-sm text-mist">{row.status} · {row.doctor_name || t("waitingDoctor")}</span>
                </button>
              ))}
              {(episodes.data || []).length === 0 ? <p className="text-sm text-mist">{t("noCases")}</p> : null}
            </div>
          </Card>
          {detail.data ? <CaseCard detail={detail.data} language={i18n.language} allowImage /> : null}
        </div>
      </div>
    </div>
  );
}

function CaseCard({ detail, language, allowImage = false, allowReview = false }: { detail: EpisodeDetail; language: string; allowImage?: boolean; allowReview?: boolean }) {
  const { t } = useTranslation();
  const toast = useToast();
  const proposal = detail.proposal;
  const text = language.startsWith("en") ? proposal?.rationale_en : proposal?.rationale_ar;
  const disclaimer = language.startsWith("en") ? proposal?.disclaimer_en : proposal?.disclaimer_ar;
  return (
    <Card>
      <p className="text-sm font-semibold text-teal">{detail.status}</p>
      <h2 className="mt-1 text-xl font-extrabold">{detail.episode_title}</h2>
      <p className="mt-2 text-sm text-mist">{detail.patient_name} · {detail.doctor_name || t("waitingDoctor")}</p>
      <p className="mt-4 leading-7">{detail.chief_complaint}</p>
      {proposal ? (
        <div className="mt-4 rounded-2xl bg-sand p-4">
          <p className="font-bold">{proposal.code} — {proposalName(proposal, language)}</p>
          <p className="mt-2 text-sm leading-7">{text}</p>
          <p className="mt-2 text-sm text-mist">{disclaimer}</p>
        </div>
      ) : null}
      {detail.imaging ? <p className="mt-3 text-sm leading-7">{language.startsWith("en") ? detail.imaging.findings_en : detail.imaging.findings_ar}</p> : <p className="mt-3 text-sm text-mist">{t("imagingOptional")}</p>}
      {allowImage && !detail.doctor_name ? <DoctorPicker episodeId={detail.episode_id} /> : null}
      {allowImage && detail.episode_id ? <ImagingForm episodeId={detail.episode_id} onDone={() => toast(t("saved"))} /> : null}
      {allowReview && detail.status !== "diagnosed" ? <ReviewForm episodeId={detail.episode_id} /> : null}
      <ReportLinks episodeId={detail.episode_id} />
    </Card>
  );
}

function ImagingForm({ episodeId, onDone }: { episodeId: string; onDone: () => void }) {
  const { t } = useTranslation();
  const [analyze, setAnalyze] = useState(false);
  return (
    <form
      className="mt-4 grid gap-3"
      onSubmit={async (event) => {
        event.preventDefault();
        const form = new FormData(event.currentTarget);
        form.set("analyze", analyze ? "true" : "false");
        form.set("modality", String(form.get("modality") || "xray"));
        form.set("body_region", String(form.get("body_region") || "shoulder"));
        await api(`/api/v1/records/episodes/${episodeId}/imaging`, { method: "POST", body: form });
        onDone();
      }}
    >
      <p className="text-sm font-semibold">{t("imagingOptional")}</p>
      <input className={inputClass} name="modality" placeholder="xray" defaultValue="xray" />
      <input className={inputClass} name="body_region" placeholder="shoulder" defaultValue="shoulder" />
      <input className={inputClass} name="file" type="file" accept="image/png,image/jpeg,image/webp,application/pdf" required />
      <label className="flex items-center gap-2 text-sm">
        <input type="checkbox" checked={analyze} onChange={(event) => setAnalyze(event.target.checked)} />
        {t("analyzeImage")}
      </label>
      <Button type="submit" variant="ghost">{t("attachImage")}</Button>
    </form>
  );
}

function ReviewForm({ episodeId }: { episodeId: string }) {
  const { t } = useTranslation();
  const toast = useToast();
  const client = useQueryClient();
  const [mode, setMode] = useState<"approved" | "modified">("approved");
  return (
    <form
      className="mt-4 grid gap-3"
      onSubmit={async (event) => {
        event.preventDefault();
        const form = new FormData(event.currentTarget);
        try {
          await api(`/api/v1/diagnosis/review/${episodeId}`, {
            method: "POST",
            body: JSON.stringify({
              decision: mode,
              diagnosis_code: String(form.get("code") || "") || null,
              diagnosis_name: String(form.get("name") || "") || null,
              diagnosis_name_ar: String(form.get("name_ar") || "") || null,
              severity: String(form.get("severity") || "") || null,
              notes: String(form.get("notes") || "") || null,
            }),
          });
          toast(t("saved"));
          await client.invalidateQueries({ queryKey: ["episode", episodeId] });
          await client.invalidateQueries({ queryKey: ["reports", episodeId] });
          await client.invalidateQueries({ queryKey: ["doctor-queue"] });
        } catch (error) {
          toast(error instanceof Error ? error.message : t("loading"), "bad");
        }
      }}
    >
      <div className="flex gap-2">
        <Button type="button" variant={mode === "approved" ? "primary" : "ghost"} onClick={() => setMode("approved")}>{t("approve")}</Button>
        <Button type="button" variant={mode === "modified" ? "primary" : "ghost"} onClick={() => setMode("modified")}>{t("modify")}</Button>
      </div>
      {mode === "modified" ? (
        <>
          <input className={inputClass} name="code" placeholder={t("diagnosisCode")} />
          <input className={inputClass} name="name" placeholder={t("diagnosisName")} required />
          <input className={inputClass} name="name_ar" placeholder={t("diagnosisNameAr")} />
        </>
      ) : null}
      <input className={inputClass} name="severity" placeholder={t("severity")} />
      <textarea className={`${inputClass} min-h-24 py-3`} name="notes" placeholder={t("notes")} />
      <Button type="submit">{t("signDiagnosis")}</Button>
    </form>
  );
}

function ReportLinks({ episodeId }: { episodeId: string }) {
  const { t } = useTranslation();
  const reports = useQuery({
    queryKey: ["reports", episodeId],
    queryFn: () => api<ReportRow[]>(`/api/v1/reports/?episode_id=${episodeId}`),
  });
  const token = useAuth((state) => state.accessToken);
  async function open(reportId: string, lang: string, download: boolean) {
    const path = download ? `/api/v1/reports/${reportId}/download?lang=${lang}` : `/api/v1/reports/${reportId}?lang=${lang}`;
    const response = await fetch(path, { headers: { Authorization: `Bearer ${token}` } });
    if (!response.ok) return;
    const html = await response.text();
    const url = URL.createObjectURL(new Blob([html], { type: "text/html;charset=utf-8" }));
    if (!download) {
      window.open(url);
      return;
    }
    const link = document.createElement("a");
    link.href = url;
    link.download = `faith-report-${lang}.html`;
    link.click();
  }
  if (!(reports.data || []).length) return null;
  return (
    <div className="mt-4 grid gap-2">
      {(reports.data || []).map((report) => (
        <div key={report.report_id} className="flex flex-wrap gap-2">
          <Button type="button" variant="ghost" onClick={() => open(report.report_id, "ar", false)}>{t("reportAr")}</Button>
          <Button type="button" variant="ghost" onClick={() => open(report.report_id, "en", false)}>{t("reportEn")}</Button>
          <Button type="button" onClick={() => open(report.report_id, "ar", true)}>{t("downloadReport")}</Button>
          <Button type="button" variant="ghost" disabled title={t("shareLater")}>{t("shareCommunity")}</Button>
        </div>
      ))}
      <p className="text-sm text-mist">{t("shareLater")}</p>
    </div>
  );
}

type DoctorOption = {
  doctor_id: string;
  doctor_name: string | null;
  specialization: string | null;
  match_score: number;
  suggested: boolean;
};

function DoctorPicker({ episodeId }: { episodeId: string }) {
  const { t } = useTranslation();
  const toast = useToast();
  const client = useQueryClient();
  const options = useQuery({
    queryKey: ["doctors", episodeId],
    queryFn: () => api<{ chosen: { doctor_name: string | null } | null; doctors: DoctorOption[] }>(`/api/v1/records/episodes/${episodeId}/doctors`),
  });
  if (options.data?.chosen) return null;
  const doctors = options.data?.doctors || [];
  return (
    <div className="mt-4 grid gap-2">
      <p className="font-bold">{t("availableDoctors")}</p>
      {doctors.map((doctor) => (
        <div key={doctor.doctor_id} className="flex flex-col gap-2 rounded-2xl bg-sand px-3 py-3 sm:flex-row sm:items-center sm:justify-between">
          <div>
            <p className="font-semibold">{doctor.doctor_name}</p>
            <p className="text-sm text-mist">{doctor.specialization} · {doctor.match_score}</p>
            {doctor.suggested ? <p className="text-sm font-semibold text-teal">{t("suggestedDoctor")}</p> : null}
          </div>
          <Button
            type="button"
            onClick={async () => {
              try {
                await api(`/api/v1/records/episodes/${episodeId}/doctor`, { method: "POST", body: JSON.stringify({ doctor_id: doctor.doctor_id }) });
                toast(t("saved"));
                await client.invalidateQueries({ queryKey: ["episode", episodeId] });
                await client.invalidateQueries({ queryKey: ["episodes"] });
                await client.invalidateQueries({ queryKey: ["doctors", episodeId] });
              } catch (error) {
                toast(error instanceof Error ? error.message : t("loading"), "bad");
              }
            }}
          >
            {t("chooseThis")}
          </Button>
        </div>
      ))}
    </div>
  );
}

export function DoctorCasesPage() {
  const { t, i18n } = useTranslation();
  const queue = useQuery({ queryKey: ["doctor-queue"], queryFn: () => api<EpisodeRow[]>("/api/v1/diagnosis/queue") });
  const [selected, setSelected] = useState<string | null>(null);
  const [q, setQ] = useState("");
  const detail = useQuery({
    queryKey: ["episode", selected],
    queryFn: () => api<EpisodeDetail>(`/api/v1/records/episodes/${selected}`),
    enabled: Boolean(selected),
  });
  const rows = (queue.data || []).filter((row) => {
    const blob = `${row.patient_name || ""} ${row.episode_title || ""}`.toLowerCase();
    return blob.includes(q.trim().toLowerCase());
  });
  return (
    <div>
      <PageTitle kicker={t("roleDoctor")} title={t("patients")} body={t("reviewBody")} />
      <div className="grid gap-4 lg:grid-cols-[0.8fr_1.2fr]">
        <Card>
          <input className={inputClass} placeholder={t("searchPatients")} value={q} onChange={(event) => setQ(event.target.value)} />
          <div className="mt-3 space-y-2">
            {queue.isLoading ? <p className="text-sm text-mist">{t("loading")}</p> : null}
            {rows.map((row) => (
              <button key={row.episode_id} className="block w-full rounded-2xl bg-sand px-3 py-3 text-start" onClick={() => setSelected(row.episode_id)}>
                <span className="font-semibold">{row.patient_name}</span>
                <span className="mt-1 block text-sm text-mist">{row.episode_title} · {row.status}</span>
              </button>
            ))}
            {!queue.isLoading && rows.length === 0 ? <p className="text-sm text-mist">{t("noPatients")}</p> : null}
          </div>
        </Card>
        {detail.data ? <CaseCard detail={detail.data} language={i18n.language} allowReview /> : <Card><p className="text-mist">{t("pickCase")}</p></Card>}
      </div>
    </div>
  );
}

export function ReportsPage() {
  const { t } = useTranslation();
  const episodes = useQuery({ queryKey: ["episodes"], queryFn: () => api<EpisodeRow[]>("/api/v1/records/episodes") });
  return (
    <div>
      <PageTitle kicker={t("reports")} title={t("reports")} body={t("reportBody")} />
      <div className="grid gap-4">
        {(episodes.data || []).map((row) => (
          <Card key={row.episode_id}>
            <p className="font-extrabold">{row.episode_title}</p>
            <p className="text-sm text-mist">{row.patient_name} · {row.diagnosis_name || row.status}</p>
            <ReportLinks episodeId={row.episode_id} />
          </Card>
        ))}
        {(episodes.data || []).length === 0 ? <Card><p className="text-mist">{t("noCases")}</p></Card> : null}
      </div>
    </div>
  );
}

export function AlertsPage() {
  const { t } = useTranslation();
  const client = useQueryClient();
  const notes = useQuery({ queryKey: ["notices"], queryFn: () => api<Notice[]>("/api/v1/users/me/notifications") });
  return (
    <div>
      <PageTitle kicker={t("alerts")} title={t("alerts")} body={t("noticeHint")} />
      <div className="grid gap-3">
        {(notes.data || []).map((note) => (
          <button
            key={note.notification_id}
            className={`rounded-card p-5 text-start shadow-card ${note.read_flag ? "bg-white" : "bg-sand"}`}
            onClick={async () => {
              if (note.read_flag) return;
              await api(`/api/v1/users/me/notifications/${note.notification_id}/read`, { method: "POST" });
              await client.invalidateQueries({ queryKey: ["notices"] });
            }}
          >
            <p className="font-bold">{note.title}</p>
            <p className="mt-2 leading-7 text-mist">{note.body}</p>
          </button>
        ))}
        {(notes.data || []).length === 0 ? <p className="text-mist">{t("noNotices")}</p> : null}
      </div>
    </div>
  );
}

function whenLabel(value: string | null | undefined, language: string) {
  if (!value) return "";
  const locale = language.startsWith("en") ? "en" : "ar";
  return new Intl.DateTimeFormat(locale, { dateStyle: "medium", timeStyle: "short" }).format(new Date(value));
}

function ReceiptMarks({ receipt }: { receipt: ChatMessage["receipt"] }) {
  const blue = receipt === "read";
  return (
    <span aria-label={receipt} className={`text-sm font-bold ${blue ? "text-[#2f6fed]" : "text-[#8b9398]"}`}>
      {receipt === "sent" ? "✓" : "✓✓"}
    </span>
  );
}

export function ChatPage() {
  const { t, i18n } = useTranslation();
  const toast = useToast();
  const token = useAuth((state) => state.accessToken);
  const roles = useAuth((state) => state.user?.roles || []);
  const isDoctor = roles.includes("doctor");
  const isGuardian = roles.includes("guardian") && !roles.includes("patient");
  const episodes = useQuery({ queryKey: ["episodes"], queryFn: () => api<EpisodeRow[]>("/api/v1/records/episodes") });
  const conversations = useQuery({
    queryKey: ["conversations"],
    queryFn: () => api<Conversation[]>("/api/v1/chat/conversations"),
    refetchInterval: 8000,
  });
  const [active, setActive] = useState<string | null>(null);
  const [text, setText] = useState("");
  const messages = useQuery({
    queryKey: ["messages", active],
    queryFn: () => api<ChatMessage[]>(`/api/v1/chat/conversations/${active}/messages`),
    enabled: Boolean(active),
    refetchInterval: 4000,
  });
  const client = useQueryClient();
  useEffect(() => {
    if (!active || !token) return;
    const socket = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/api/v1/chat/ws?token=${encodeURIComponent(token)}&conversation_id=${active}`);
    socket.onmessage = () => {
      void client.invalidateQueries({ queryKey: ["messages", active] });
      void client.invalidateQueries({ queryKey: ["conversations"] });
    };
    return () => socket.close();
  }, [active, token, client]);
  const current = useMemo(() => (conversations.data || []).find((item) => item.conversation_id === active), [conversations.data, active]);
  const peer = current?.peer;
  async function openThread(episodeId: string, conversationType: string) {
    try {
      const conversation = await api<Conversation>("/api/v1/chat/conversations", {
        method: "POST",
        body: JSON.stringify({ episode_id: episodeId, conversation_type: conversationType }),
      });
      setActive(conversation.conversation_id);
      await conversations.refetch();
    } catch (error) {
      toast(error instanceof Error ? error.message : t("loading"), "bad");
    }
  }
  return (
    <div>
      <PageTitle kicker={t("chat")} title={t("chat")} body={t("chatBody")} />
      <div className="grid gap-4 lg:grid-cols-[0.7fr_1.3fr]">
        <Card>
          <p className="font-bold">{t("myCases")}</p>
          <div className="mt-3 space-y-3">
            {(episodes.data || []).map((row) => (
              <div key={row.episode_id} className="rounded-2xl bg-sand px-3 py-3">
                <p className="font-semibold">{row.episode_title || row.patient_name}</p>
                <div className="mt-2 flex flex-col gap-2">
                  {isDoctor ? (
                    <>
                      <button className="text-start text-sm font-semibold text-teal" onClick={() => void openThread(row.episode_id, "patient_doctor")}>{t("patientThread")}</button>
                      <button className="text-start text-sm font-semibold text-teal" onClick={() => void openThread(row.episode_id, "guardian_doctor")}>{t("guardianThread")}</button>
                    </>
                  ) : (
                    <button
                      className="text-start text-sm font-semibold text-teal"
                      onClick={() => void openThread(row.episode_id, isGuardian ? "guardian_doctor" : "patient_doctor")}
                    >
                      {t("openChat")}
                    </button>
                  )}
                </div>
              </div>
            ))}
          </div>
        </Card>
        <Card>
          {peer ? (
            <div className="flex items-center gap-3">
              <img src={peer.avatar || ""} alt="" className="h-11 w-11 rounded-full object-cover" />
              <div>
                <p className="font-bold">{peer.name}</p>
                <p className="text-sm text-mist">
                  {isDoctor
                    ? current?.conversation_type === "guardian_doctor"
                      ? t("guardianThread")
                      : t("patientThread")
                    : t("withDoctor")}
                  {" · "}
                  {peer.online ? t("activeNow") : peer.last_seen_at ? t("lastSeen", { time: whenLabel(peer.last_seen_at, i18n.language) }) : t("neverSeen")}
                </p>
              </div>
            </div>
          ) : (
            <p className="font-bold">{t("pickCase")}</p>
          )}
          <div className="mt-4 flex max-h-[28rem] flex-col gap-3 overflow-auto">
            {(messages.data || []).map((message) => (
              <div key={message.message_id} className={`flex max-w-[85%] items-start gap-2 ${message.mine ? "ms-auto flex-row-reverse" : ""}`}>
                <img src={message.sender_avatar || ""} alt="" className="h-10 w-10 rounded-full object-cover" />
                <div className={message.mine ? "text-end" : "text-start"}>
                  <p className="text-xs font-semibold text-mist">{message.sender_name}</p>
                  <div className={`mt-1 rounded-2xl px-4 py-3 text-sm leading-7 ${message.mine ? "bg-teal text-white" : "bg-sand"}`}>
                    <p>{message.content}</p>
                  </div>
                  <p className={`mt-1 flex items-center gap-2 text-xs text-mist ${message.mine ? "justify-end" : ""}`}>
                    <span>{whenLabel(message.sent_at, i18n.language)}</span>
                    {message.mine ? <ReceiptMarks receipt={message.receipt} /> : null}
                  </p>
                </div>
              </div>
            ))}
          </div>
          <form
            className="mt-4 flex gap-2"
            onSubmit={async (event) => {
              event.preventDefault();
              if (!active || !text.trim()) return;
              try {
                await api(`/api/v1/chat/conversations/${active}/messages`, { method: "POST", body: JSON.stringify({ content: text }) });
                setText("");
                await messages.refetch();
              } catch (error) {
                toast(error instanceof Error ? error.message : t("loading"), "bad");
              }
            }}
          >
            <input className={inputClass} value={text} onChange={(event) => setText(event.target.value)} placeholder={t("writeMessage")} />
            <Button type="submit">{t("send")}</Button>
          </form>
        </Card>
      </div>
    </div>
  );
}

export function AdminCasesPage() {
  const { t } = useTranslation();
  const toast = useToast();
  const client = useQueryClient();
  const episodes = useQuery({ queryKey: ["episodes"], queryFn: () => api<EpisodeRow[]>("/api/v1/records/episodes") });
  const doctors = useQuery({ queryKey: ["physicians"], queryFn: () => api<Physician[]>("/api/v1/diagnosis/physicians") });
  const [choice, setChoice] = useState<Record<string, string>>({});
  const assign = useMutation({
    mutationFn: (input: { episode_id: string; doctor_id: string }) =>
      api("/api/v1/diagnosis/assign", { method: "POST", body: JSON.stringify(input) }),
    onSuccess: async () => {
      toast(t("saved"));
      await client.invalidateQueries({ queryKey: ["episodes"] });
    },
  });
  return (
    <div>
      <PageTitle kicker={t("adminArea")} title={t("assignCases")} body={t("assignBody")} />
      <div className="grid gap-3">
        {(episodes.data || []).map((row) => (
          <Card key={row.episode_id}>
            <p className="font-extrabold">{row.patient_name} — {row.episode_title}</p>
            <p className="text-sm text-mist">{row.status} · {row.doctor_name || t("waitingDoctor")}</p>
            <div className="mt-3 flex flex-col gap-2 sm:flex-row">
              <select className={inputClass} value={choice[row.episode_id] || ""} onChange={(event) => setChoice((current) => ({ ...current, [row.episode_id]: event.target.value }))}>
                <option value="">{t("chooseDoctor")}</option>
                {(doctors.data || []).map((doctor) => (
                  <option key={doctor.doctor_id} value={doctor.doctor_id}>{doctor.full_name} · {doctor.specialization}</option>
                ))}
              </select>
              <Button
                type="button"
                disabled={!choice[row.episode_id]}
                onClick={() => assign.mutate({ episode_id: row.episode_id, doctor_id: choice[row.episode_id] })}
              >
                {t("assign")}
              </Button>
            </div>
          </Card>
        ))}
      </div>
    </div>
  );
}

type SlotRow = { slot_id: string; start: string | null; end: string | null; status: string | null; bookable?: boolean };
type VisitRow = {
  appointment_id: string;
  episode_id: string | null;
  patient_name: string | null;
  doctor_name: string | null;
  reason: string | null;
  status: string | null;
  start: string | null;
  end: string | null;
  proposed_start: string | null;
  proposed_end: string | null;
  change_reason: string | null;
  cancel_reason: string | null;
  patient_accepted: boolean;
  guardian_accepted: boolean;
};

function when(value: string | null) {
  if (!value) return "";
  return new Date(value).toLocaleString();
}

function combine(date: string, time: string) {
  return new Date(`${date}T${time}`).toISOString();
}

function statusText(status: string | null, t: (key: string) => string) {
  if (status === "requested") return t("statusRequested");
  if (status === "confirmed") return t("statusConfirmed");
  if (status === "awaiting_agreement") return t("statusAwaiting");
  if (status === "change_requested") return t("statusChange");
  if (status === "cancelled") return t("statusCancelled");
  if (status === "rescheduled") return t("statusRescheduled");
  return status || "";
}

function VisitActions({ visit }: { visit: VisitRow }) {
  const { t } = useTranslation();
  const toast = useToast();
  const client = useQueryClient();
  const roles = useAuth((state) => state.user?.roles || []);
  const isDoctor = roles.includes("doctor");
  const isGuardian = roles.includes("guardian") && !roles.includes("patient");
  const [date, setDate] = useState("");
  const [start, setStart] = useState("");
  const [end, setEnd] = useState("");
  const [reason, setReason] = useState("");
  const [cancelReason, setCancelReason] = useState("");
  const open = visit.status !== "cancelled";
  const waitingForMe = visit.status === "awaiting_agreement" && (isGuardian ? !visit.guardian_accepted : !visit.patient_accepted);
  const canConfirm = isDoctor
    ? visit.status === "requested" || visit.status === "change_requested" || visit.status === "rescheduled"
    : waitingForMe;
  async function refresh() {
    await client.invalidateQueries({ queryKey: ["visits"] });
    await client.invalidateQueries({ queryKey: ["open-slots"] });
    await client.invalidateQueries({ queryKey: ["my-slots"] });
  }
  return (
    <div className="mt-3 grid gap-3">
      {canConfirm ? (
        <Button
          type="button"
          onClick={async () => {
            try {
              await api(`/api/v1/appointments/${visit.appointment_id}/confirm`, { method: "POST" });
              toast(t("saved"));
              await refresh();
            } catch (error) {
              toast(error instanceof Error ? error.message : t("loading"), "bad");
            }
          }}
        >
          {isDoctor ? t("confirmAppointment") : t("agreeTime")}
        </Button>
      ) : null}
      {open ? (
        <>
          <div className="grid gap-3 sm:grid-cols-3">
            <Field label={t("appointmentDate")} hint={t("appointmentDateHint")}>
              <input className={inputClass} type="date" value={date} onChange={(event) => setDate(event.target.value)} />
            </Field>
            <Field label={t("appointmentStart")} hint={t("appointmentStartHint")}>
              <input className={inputClass} type="time" value={start} onChange={(event) => setStart(event.target.value)} />
            </Field>
            <Field label={t("appointmentEnd")} hint={t("appointmentEndHint")}>
              <input className={inputClass} type="time" value={end} onChange={(event) => setEnd(event.target.value)} />
            </Field>
          </div>
          <Field label={t("changeReason")} hint={t("changeReasonHint")}>
            <input className={inputClass} value={reason} onChange={(event) => setReason(event.target.value)} />
          </Field>
          <Button
            type="button"
            variant="ghost"
            onClick={async () => {
              if (!date || !start || !end || reason.trim().length < 2) {
                toast(t("fillTimeFields"), "bad");
                return;
              }
              try {
                await api(`/api/v1/appointments/${visit.appointment_id}/adjust`, {
                  method: "POST",
                  body: JSON.stringify({ start: combine(date, start), end: combine(date, end), reason }),
                });
                toast(t("saved"));
                await refresh();
              } catch (error) {
                toast(error instanceof Error ? error.message : t("loading"), "bad");
              }
            }}
          >
            {t("adjustTime")}
          </Button>
          <Field label={t("cancelReason")} hint={t("cancelReasonHint")}>
            <input className={inputClass} value={cancelReason} onChange={(event) => setCancelReason(event.target.value)} />
          </Field>
          <Button
            type="button"
            variant="ghost"
            onClick={async () => {
              if (cancelReason.trim().length < 2) {
                toast(t("cancelReasonHint"), "bad");
                return;
              }
              try {
                await api(`/api/v1/appointments/${visit.appointment_id}/cancel`, { method: "POST", body: JSON.stringify({ reason: cancelReason }) });
                toast(t("saved"));
                await refresh();
              } catch (error) {
                toast(error instanceof Error ? error.message : t("loading"), "bad");
              }
            }}
          >
            {t("cancelAppointment")}
          </Button>
        </>
      ) : null}
    </div>
  );
}

function VisitCard({ visit }: { visit: VisitRow }) {
  const { t } = useTranslation();
  return (
    <Card>
      <p className="font-semibold">{visit.patient_name} · {visit.doctor_name}</p>
      <p className="mt-1 text-sm text-mist">{t("currentTime")}: {when(visit.start)} — {when(visit.end)}</p>
      <p className="mt-1 text-sm">{statusText(visit.status, t)}</p>
      <p className="mt-2">{visit.reason}</p>
      {visit.proposed_start ? (
        <p className="mt-2 text-sm">{t("proposedTime")}: {when(visit.proposed_start)} — {when(visit.proposed_end)} · {visit.change_reason}</p>
      ) : null}
      {visit.status === "cancelled" ? <p className="mt-2 text-sm">{visit.cancel_reason}</p> : null}
      <VisitActions visit={visit} />
    </Card>
  );
}

export function AppointmentsPage() {
  const { t } = useTranslation();
  const toast = useToast();
  const client = useQueryClient();
  const roles = useAuth((state) => state.user?.roles || []);
  const isGuardian = roles.includes("guardian") && !roles.includes("patient");
  const episodes = useQuery({ queryKey: ["episodes"], queryFn: () => api<EpisodeRow[]>("/api/v1/records/episodes") });
  const visits = useQuery({ queryKey: ["visits"], queryFn: () => api<VisitRow[]>("/api/v1/appointments") });
  const [episodeId, setEpisodeId] = useState("");
  const [reason, setReason] = useState("");
  const slots = useQuery({
    queryKey: ["open-slots", episodeId],
    queryFn: () => api<SlotRow[]>(`/api/v1/appointments/available?episode_id=${episodeId}`),
    enabled: Boolean(episodeId),
  });
  const supervised = (episodes.data || []).filter((row) => row.doctor_name);
  return (
    <div>
      <PageTitle kicker={t("appointments")} title={t("appointments")} body={isGuardian ? t("guardianAppointmentsBody") : t("appointmentsBody")} />
      <Card>
        <Field label={t("myCases")} hint={t("caseHint")}>
          <select className={inputClass} value={episodeId} onChange={(event) => setEpisodeId(event.target.value)}>
            <option value="">{t("pickCase")}</option>
            {supervised.map((row) => (
              <option key={row.episode_id} value={row.episode_id}>{row.episode_title} · {row.doctor_name}</option>
            ))}
          </select>
        </Field>
        <div className="mt-4">
          <Field label={t("visitReason")} hint={t("visitReasonHint")}>
            <input className={inputClass} value={reason} onChange={(event) => setReason(event.target.value)} />
          </Field>
        </div>
        <div className="mt-4 grid gap-2">
          {(slots.data || []).map((slot) => (
            <div
              key={slot.slot_id}
              className={`flex flex-col gap-2 rounded-2xl px-3 py-3 sm:flex-row sm:items-center sm:justify-between ${slot.status === "unavailable" ? "bg-red-100 text-red-900" : "bg-sand"}`}
            >
              <div>
                <p>{when(slot.start)} — {when(slot.end)}</p>
                <p className="text-sm">{slot.status === "unavailable" ? t("timeUnavailable") : slot.status === "held" ? t("timeHeld") : t("timeOpen")}</p>
              </div>
              {slot.bookable ? (
                <Button
                  type="button"
                  disabled={reason.trim().length < 2}
                  onClick={async () => {
                    try {
                      await api("/api/v1/appointments", { method: "POST", body: JSON.stringify({ episode_id: episodeId, slot_id: slot.slot_id, reason }) });
                      toast(t("saved"));
                      setReason("");
                      await client.invalidateQueries({ queryKey: ["open-slots", episodeId] });
                      await client.invalidateQueries({ queryKey: ["visits"] });
                    } catch (error) {
                      toast(error instanceof Error ? error.message : t("loading"), "bad");
                    }
                  }}
                >
                  {t("book")}
                </Button>
              ) : null}
            </div>
          ))}
          {episodeId && !slots.isLoading && (slots.data || []).length === 0 ? <p className="text-sm text-mist">{t("noSlots")}</p> : null}
        </div>
      </Card>
      <div className="mt-4 grid gap-3">
        <p className="font-bold">{isGuardian ? t("supervisedAppointments") : t("myAppointments")}</p>
        {(visits.data || []).map((visit) => <VisitCard key={visit.appointment_id} visit={visit} />)}
      </div>
    </div>
  );
}

export function DoctorSchedulePage() {
  const { t } = useTranslation();
  const toast = useToast();
  const client = useQueryClient();
  const visits = useQuery({ queryKey: ["visits"], queryFn: () => api<VisitRow[]>("/api/v1/appointments") });
  const slots = useQuery({ queryKey: ["my-slots"], queryFn: () => api<SlotRow[]>("/api/v1/appointments/slots") });
  return (
    <div>
      <PageTitle kicker={t("appointments")} title={t("appointments")} body={t("scheduleBody")} />
      <Card>
        <form
          className="grid gap-3 sm:grid-cols-3"
          onSubmit={async (event) => {
            event.preventDefault();
            const form = event.currentTarget;
            const data = new FormData(form);
            const date = String(data.get("date") || "");
            const start = String(data.get("start") || "");
            const end = String(data.get("end") || "");
            try {
              await api("/api/v1/appointments/slots", { method: "POST", body: JSON.stringify({ start: combine(date, start), end: combine(date, end) }) });
              toast(t("saved"));
              form.reset();
              await client.invalidateQueries({ queryKey: ["my-slots"] });
            } catch (error) {
              toast(error instanceof Error ? error.message : t("loading"), "bad");
            }
          }}
        >
          <Field label={t("appointmentDate")} hint={t("appointmentDateHint")}><input className={inputClass} name="date" type="date" required /></Field>
          <Field label={t("appointmentStart")} hint={t("appointmentStartHint")}><input className={inputClass} name="start" type="time" required /></Field>
          <Field label={t("appointmentEnd")} hint={t("appointmentEndHint")}><input className={inputClass} name="end" type="time" required /></Field>
          <Button type="submit">{t("publishTime")}</Button>
        </form>
        <div className="mt-4 grid gap-2">
          {(slots.data || []).map((slot) => (
            <p key={slot.slot_id} className="rounded-2xl bg-sand px-3 py-2 text-sm">
              {when(slot.start)} — {when(slot.end)} · {slot.status === "booked" ? t("timeBooked") : t("timeOpen")}
            </p>
          ))}
        </div>
      </Card>
      <div className="mt-4 grid gap-3">
        {(visits.data || []).map((visit) => <VisitCard key={visit.appointment_id} visit={visit} />)}
      </div>
    </div>
  );
}
