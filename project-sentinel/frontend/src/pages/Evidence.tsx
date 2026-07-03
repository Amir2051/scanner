import { useEffect, useState } from "react";
import { apiGet, apiPost } from "@/lib/api";

type Evidence = {
  id: number;
  case_id: number;
  evidence_number: string;
  title: string;
  type: string;
  mime?: string;
  size?: number;
  filename?: string;
  sha256?: string;
  ingested_at?: string | null;
};

type ChainEntry = {
  event_type?: string;
  user_id?: number;
  timestamp?: string;
  details?: string;
  ip_address?: string;
};

type Integrity = {
  stored_sha256?: string;
  current_sha256?: string;
  intact?: boolean;
  checked_at?: string;
};

type Retention = {
  evidence_id?: number;
  created_at?: string;
  policy_years?: number;
  dispose_after?: string;
  disposition?: string;
};

export default function Evidence() {
  const [caseId, setCaseId] = useState("");
  const [items, setItems] = useState<Evidence[]>([]);
  const [selected, setSelected] = useState<Evidence | null>(null);
  const [chain, setChain] = useState<ChainEntry[]>([]);
  const [integrity, setIntegrity] = useState<Integrity | null>(null);
  const [retention, setRetention] = useState<Retention | null>(null);
  const [err, setErr] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [title, setTitle] = useState("");
  const [uploading, setUploading] = useState(false);
  const [chainDetails, setChainDetails] = useState("");

  const loadList = () =>
    apiGet("/evidence", { case_id: caseId || undefined })
      .then(setItems)
      .catch((e) => setErr(String(e)));

  useEffect(() => {
    loadList();
  }, []);

  const selectEvidence = (ev: Evidence) => {
    setSelected(ev);
    setChain([]);
    setIntegrity(null);
    setRetention(null);
    Promise.all([
      apiGet(`/evidence/${ev.id}/chain`),
      apiGet(`/evidence/${ev.id}/integrity`),
      apiGet(`/evidence/${ev.id}/retention`),
    ])
      .then(([c, i, r]) => {
        setChain(c as ChainEntry[]);
        setIntegrity(i as Integrity);
        setRetention(r as Retention);
      })
      .catch((e) => setErr(String(e)));
  };

  const upload = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!file) return;
    setUploading(true);
    setErr("");
    const fd = new FormData();
    fd.append("file", file);
    fd.append("case_id", caseId || "1");
    fd.append("title", title || file.name);
    try {
      const token = localStorage.getItem("access_token") || "";
      const resp = await fetch("/api/v1/evidence/upload", {
        method: "POST",
        headers: { Authorization: `Bearer ${token}` },
        body: fd,
      });
      if (!resp.ok) throw new Error((await resp.json()).error || "upload failed");
      await resp.json();
      setTitle("");
      setFile(null);
      loadList();
    } catch (e: any) {
      setErr(e?.message || String(e));
    } finally {
      setUploading(false);
    }
  };

  const appendChain = async () => {
    if (!selected || !chainDetails.trim()) return;
    try {
      const entry = await apiPost(`/evidence/${selected.id}/chain`, { details: chainDetails, event_type: "state_change" });
      setChain((prev) => [...prev, entry as ChainEntry]);
      setChainDetails("");
    } catch (e: any) {
      setErr(String(e));
    }
  };

  const presignedUrl = async () => {
    if (!selected) return;
    try {
      const token = localStorage.getItem("access_token") || "";
      const resp = await fetch(`/api/v1/evidence/${selected.id}/presign`, {
        headers: { Authorization: `Bearer ${token}` },
      });
      if (!resp.ok) throw new Error();
      const data = await resp.json();
      setPreviewSrc(data.url as string | undefined);
    } catch {
      setPreviewSrc(undefined);
    }
  };

  const downloadEv = async () => {
    if (!selected) return;
    try {
      const token = localStorage.getItem("access_token") || "";
      const resp = await fetch(`/api/v1/evidence/${selected.id}/download`, {
        headers: { Authorization: `Bearer ${token}` },
      });
      if (!resp.ok) throw new Error();
      const blob = await resp.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = selected.filename || `${selected.id}.bin`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
    } catch (e: any) {
      setErr(e?.message || String(e));
    }
  };

  const [previewSrc, setPreviewSrc] = useState<string | undefined>(undefined);

  const isImage = (m?: string) => !!m?.startsWith("image/");
  const isVideo = (m?: string) => !!m?.startsWith("video/");
  const isAudio = (m?: string) => !!m?.startsWith("audio/");
  const isPdf = (m?: string) => m === "application/pdf";

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <h1 className="text-2xl font-bold">Evidence</h1>
        <button onClick={loadList} className="rounded border border-slate-700 bg-slate-800 px-3 py-2 text-sm hover:bg-slate-700">Refresh</button>
      </div>

      <form onSubmit={upload} className="flex items-end gap-2 rounded-lg border border-slate-800 bg-slate-900 p-3">
        <input className="w-28 rounded border border-slate-700 bg-slate-800 p-2 text-sm" placeholder="Case ID" value={caseId} onChange={(e) => setCaseId(e.target.value)} />
        <input className="flex-1 rounded border border-slate-700 bg-slate-800 p-2 text-sm" placeholder="Title" value={title} onChange={(e) => setTitle(e.target.value)} />
        <input className="rounded border border-slate-700 bg-slate-800 p-2 text-sm" type="file" onChange={(e) => setFile(e.target.files?.[0] || null)} />
        <button type="submit" disabled={uploading} className="rounded bg-sky-600 px-3 py-2 text-sm font-semibold hover:bg-sky-500 disabled:opacity-50">{uploading ? "uploading..." : "Ingest"}</button>
      </form>

      {err && <div className="rounded border border-red-700 bg-red-900/30 p-3 text-sm text-red-300">{err}</div>}

      <div className="grid grid-cols-1 gap-6 md:grid-cols-3">
        <div className="md:col-span-1 space-y-2">
          {items.map((it) => (
            <button key={it.id} onClick={() => selectEvidence(it)} className={`w-full rounded border border-slate-800 bg-slate-900 p-3 text-left hover:bg-slate-800 ${selected?.id === it.id ? "ring-2 ring-sky-600" : ""}`}>
              <div className="text-sm font-medium">{it.evidence_number}: {it.title}</div>
              <div className="text-xs text-slate-400">{it.type} {it.mime ? `· ${it.mime}` : ""} {it.size ? `· ${(it.size / 1024).toFixed(1)} KB` : ""}</div>
              <div className="mt-1 truncate text-xs text-slate-500">{it.filename || ""}</div>
            </button>
          ))}
          {!items.length && <div className="text-center text-slate-500 text-sm">No evidence ingested yet.</div>}
        </div>

        <div className="md:col-span-2">
          {selected ? (
            <div className="space-y-4 rounded-lg border border-slate-800 bg-slate-900 p-4">
              <div>
                <div className="text-sm font-semibold">{selected.evidence_number}: {selected.title}</div>
                <div className="text-xs text-slate-400">SHA-256: {selected.sha256 || "—"}</div>
                <div className="text-xs text-slate-400">Ingested: {selected.ingested_at || "—"}</div>
                <div className="mt-2 flex gap-2">
                  <button onClick={presignedUrl} className="rounded bg-sky-800 px-3 py-2 text-xs text-sky-200 hover:bg-sky-700">Preview</button>
                  <button onClick={downloadEv} className="rounded bg-slate-800 px-3 py-2 text-xs text-sky-300 hover:underline">Download file</button>
                </div>
                {previewSrc && (
                  <div className="mt-3">
                    {isImage(selected.mime) && <img src={previewSrc} alt={selected.title} className="max-h-60 rounded border border-slate-800" />}
                    {isVideo(selected.mime) && <video src={previewSrc} controls className="max-h-60 rounded border border-slate-800" />}
                    {isAudio(selected.mime) && <audio src={previewSrc} controls className="w-full" />}
                    {isPdf(selected.mime) && <embed src={previewSrc} type="application/pdf" className="h-96 w-full rounded border border-slate-800" />}
                    {!isImage(selected.mime) && !isVideo(selected.mime) && !isAudio(selected.mime) && !isPdf(selected.mime) && (
                      <a href={previewSrc} target="_blank" rel="noreferrer" className="rounded bg-slate-800 px-3 py-2 text-xs text-sky-300 hover:underline">Open presigned URL</a>
                    )}
                  </div>
                )}
              </div>

              <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
                <div className="rounded border border-slate-800 bg-slate-950 p-3">
                  <div className="text-xs font-semibold text-slate-300">Integrity</div>
                  {integrity ? (
                    <div className="mt-2 space-y-1 text-xs text-slate-400">
                      <div>Stored: {integrity.stored_sha256}</div>
                      <div>Current: {integrity.current_sha256}</div>
                      <div className={integrity.intact ? "text-emerald-400" : "text-red-400"}>{integrity.intact ? "Intact" : "Tampered / missing"}</div>
                    </div>
                  ) : (
                    <div className="mt-2 text-xs text-slate-500">Loading...</div>
                  )}
                </div>
                <div className="rounded border border-slate-800 bg-slate-950 p-3">
                  <div className="text-xs font-semibold text-slate-300">Retention</div>
                  {retention ? (
                    <div className="mt-2 space-y-1 text-xs text-slate-400">
                      <div>Created: {retention.created_at}</div>
                      <div>Policy: {retention.policy_years} years</div>
                      <div>Dispose after: {retention.dispose_after}</div>
                      <div>{retention.disposition}</div>
                    </div>
                  ) : (
                    <div className="mt-2 text-xs text-slate-500">Loading...</div>
                  )}
                </div>
              </div>

              <div className="rounded border border-slate-800 bg-slate-950 p-3">
                <div className="text-xs font-semibold text-slate-300">Chain of custody</div>
                <div className="mt-2 max-h-60 space-y-2 overflow-y-auto">
                  {chain.map((entry, i) => (
                    <div key={i} className="rounded border border-slate-800 bg-slate-900 p-2 text-xs text-slate-300">
                      <div className="font-medium">{entry.event_type} <span className="text-slate-500">by user {entry.user_id} at {entry.timestamp}</span></div>
                      <div className="text-slate-400">{entry.details}</div>
                      {entry.ip_address && <div className="text-slate-500">from {entry.ip_address}</div>}
                    </div>
                  ))}
                  {!chain.length && <div className="text-xs text-slate-500">No chain entries.</div>}
                </div>
                <div className="mt-2 flex gap-2">
                  <input className="flex-1 rounded border border-slate-700 bg-slate-900 p-2 text-xs" placeholder="Append state change" value={chainDetails} onChange={(e) => setChainDetails(e.target.value)} />
                  <button onClick={appendChain} className="rounded bg-sky-700 px-3 py-2 text-xs hover:bg-sky-600">Append</button>
                </div>
              </div>
            </div>
          ) : (
            <div className="rounded border border-slate-800 bg-slate-900 p-6 text-center text-sm text-slate-500">Select an evidence item to inspect integrity, retention, and chain of custody.</div>
          )}
        </div>
      </div>
    </div>
  );
}
