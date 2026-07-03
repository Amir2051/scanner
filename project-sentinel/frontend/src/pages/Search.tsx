import { useEffect, useState } from "react";
import { apiGet } from "@/lib/api";

type EsHit = { id: number; score: number; title?: string; case_id?: number; evidence_number?: string };
type VecHit = { id: number | string; score?: number; payload?: Record<string, any> };
type GraphNode = Record<string, any>;

type SearchResults = {
  es: EsHit[];
  vector: VecHit[];
  graph: { nodes: GraphNode[]; rels: any[] };
};

export default function SearchPage() {
  const [q, setQ] = useState("");
  const [tab, setTab] = useState<"es" | "vector" | "graph">("es");
  const [results, setResults] = useState<SearchResults | null>(null);
  const [err, setErr] = useState("");
  const [loading, setLoading] = useState(false);

  const search = async (e: React.FormEvent) => {
    e.preventDefault();
    setErr("");
    setLoading(true);
    try {
      const [es, vector, graph] = await Promise.all([
        apiGet("/search/es", { q }).catch(() => ({ hits: [] })),
        apiGet("/search/vector", { q }).catch(() => ({ hits: [] })),
        apiGet("/search/graph", { q }).catch(() => ({ nodes: [], rels: [] })),
      ]);
      setResults({ es: es.hits || [], vector: vector.hits || [], graph: { nodes: graph.nodes || [], rels: graph.rels || [] } });
    } catch (e: any) {
      setErr(e?.message || String(e));
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="space-y-4">
      <h1 className="text-2xl font-bold">Unified Search</h1>
      <form onSubmit={search} className="flex gap-2">
        <input
          className="flex-1 rounded border border-slate-700 bg-slate-800 p-2 text-sm"
          placeholder="Search evidence, cases, entities..."
          value={q}
          onChange={(e) => setQ(e.target.value)}
        />
        <button type="submit" className="rounded bg-sky-600 px-3 py-2 text-sm font-semibold hover:bg-sky-500" disabled={loading}>
          {loading ? "..." : "Search"}
        </button>
      </form>
      {err && <p className="text-sm text-red-400">{err}</p>}
      {results && (
        <div className="rounded-lg border border-slate-800 bg-slate-900">
          <div className="flex border-b border-slate-800">
            <button onClick={() => setTab("es")} className={`px-4 py-2 text-sm ${tab === "es" ? "bg-slate-800 text-sky-300" : "text-slate-400"}`}>Elasticsearch</button>
            <button onClick={() => setTab("vector")} className={`px-4 py-2 text-sm ${tab === "vector" ? "bg-slate-800 text-sky-300" : "text-slate-400"}`}>Vector</button>
            <button onClick={() => setTab("graph")} className={`px-4 py-2 text-sm ${tab === "graph" ? "bg-slate-800 text-sky-300" : "text-slate-400"}`}>Knowledge Graph</button>
          </div>
          <div className="p-4 text-sm">
            {tab === "es" && (
              results.es.length === 0 ? <p className="text-slate-500">No fulltext matches.</p> : (
                <ul className="space-y-1 text-slate-300">
                  {results.es.map((h, i) => (
                    <li key={i}>{h.evidence_number || h.id}: {h.title} <span className="text-slate-500">score {h.score ? Number(h.score).toFixed(2) : "0.00"}</span></li>
                  ))}
                </ul>
              )
            )}
            {tab === "vector" && (
              results.vector.length === 0 ? <p className="text-slate-500">No vector matches.</p> : (
                <ul className="space-y-1 text-slate-300">
                  {results.vector.map((h, i) => (
                    <li key={i}>{String(h.payload?.evidence_number || h.id)} {h.payload?.title} <span className="text-slate-500">score {h.score ? Number(h.score).toFixed(2) : "0.00"}</span></li>
                  ))}
                </ul>
              )
            )}
            {tab === "graph" && (
              <div className="grid grid-cols-2 gap-4">
                <div>
                  <h3 className="text-slate-400 mb-1">Nodes</h3>
                  {results.graph.nodes.length === 0 && <p className="text-slate-500">No graph nodes.</p>}
                  <ul className="space-y-1 text-slate-300">
                    {results.graph.nodes.map((n, i) => (
                      <li key={i}>{JSON.stringify(n)}</li>
                    ))}
                  </ul>
                </div>
                <div>
                  <h3 className="text-slate-400 mb-1">Relationships</h3>
                  {results.graph.rels.length === 0 && <p className="text-slate-500">No relationships.</p>}
                  <ul className="space-y-1 text-slate-300">
                    {results.graph.rels.map((r, i) => (
                      <li key={i}>{`${(r as any).from} to ${(r as any).to} [${(r as any).type}]`}</li>
                    ))}
                  </ul>
                </div>
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
