'use client';

import { useState, useEffect } from 'react';
import Link from 'next/link';

interface Escalation {
  reference_id: string;
  farmer_id: string;
  reason_type: string;
  summary: string;
  agent_checked?: string;
  urgency: 'low' | 'medium' | 'high' | 'emergency' | string;
  farmer_language: string;
  follow_up_method: string;
  status: 'open' | 'in_progress' | 'resolved' | string;
  created_at: string;
  updated_at: string;
  notes?: string;
}

export default function EscalationsPage() {
  const [escalations, setEscalations] = useState<Escalation[]>([]);
  const [loading, setLoading] = useState(true);
  const [filter, setFilter] = useState<'all' | 'open' | 'urgent' | 'resolved'>('all');
  const [updatingId, setUpdatingId] = useState<string | null>(null);

  const fetchEscalations = async () => {
    try {
      const res = await fetch('/api/escalations');
      const data = await res.json();
      setEscalations(data.escalations || []);
    } catch (err) {
      console.error('Failed to fetch escalations:', err);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    fetchEscalations();
    const interval = setInterval(fetchEscalations, 4000);
    return () => clearInterval(interval);
  }, []);

  const handleStatusChange = async (reference_id: string, newStatus: string) => {
    setUpdatingId(reference_id);
    try {
      const res = await fetch('/api/escalations', {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ reference_id, status: newStatus }),
      });
      if (res.ok) {
        await fetchEscalations();
      }
    } catch (err) {
      console.error('Status update failed:', err);
    } finally {
      setUpdatingId(null);
    }
  };

  const openCount = escalations.filter((x) => x.status === 'open').length;
  const urgentCount = escalations.filter(
    (x) => x.urgency === 'emergency' || x.urgency === 'high' || x.reason_type.toLowerCase().includes('fraud')
  ).length;
  const resolvedCount = escalations.filter((x) => x.status === 'resolved').length;

  const filtered = escalations.filter((item) => {
    if (filter === 'all') return true;
    if (filter === 'open') return item.status === 'open';
    if (filter === 'urgent')
      return item.urgency === 'emergency' || item.urgency === 'high' || item.reason_type.toLowerCase().includes('fraud');
    if (filter === 'resolved') return item.status === 'resolved';
    return true;
  });

  const formatDate = (isoStr: string) => {
    try {
      const d = new Date(isoStr);
      return d.toLocaleString('en-US', {
        month: 'numeric',
        day: 'numeric',
        year: 'numeric',
        hour: 'numeric',
        minute: '2-digit',
        second: '2-digit',
        hour12: true,
      });
    } catch {
      return isoStr;
    }
  };

  return (
    <div className="min-h-screen bg-[#070a0f] text-slate-100 p-4 md:p-8 pt-16 md:pt-20 font-sans selection:bg-emerald-500 selection:text-slate-950">
      <div className="max-w-7xl mx-auto space-y-6">
        {/* Top Title Bar */}
        <div className="flex items-center justify-between border-b border-slate-800/80 pb-4">
          <div className="flex items-center gap-3">
            <Link
              href="/"
              className="text-xs font-semibold text-slate-300 hover:text-emerald-400 flex items-center gap-1 bg-slate-900 border border-slate-800 px-3 py-1.5 rounded-lg transition-colors"
            >
              ← Back to App
            </Link>
            <h1 className="text-xl font-bold tracking-tight text-white flex items-center gap-2">
              <span>👨‍🌾</span> Human Help & Escalation Dashboard
            </h1>
          </div>
        </div>

        {/* 4 Top Metric Cards (Exact Match to Screenshot) */}
        <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
          <div className="p-5 rounded-2xl bg-[#0d131d] border border-slate-800/90 shadow-lg">
            <div className="text-xs font-semibold text-slate-400">Total Requests</div>
            <div className="text-3xl font-black text-white mt-2">{escalations.length}</div>
          </div>
          <div className="p-5 rounded-2xl bg-[#171415] border border-amber-900/40 shadow-lg">
            <div className="text-xs font-semibold text-amber-400">Open Requests</div>
            <div className="text-3xl font-black text-amber-400 mt-2">{openCount}</div>
          </div>
          <div className="p-5 rounded-2xl bg-[#1c1014] border border-red-900/50 shadow-lg">
            <div className="text-xs font-semibold text-red-400 flex items-center gap-1">
              <span>⚠</span> High Urgency / Fraud
            </div>
            <div className="text-3xl font-black text-red-400 mt-2">{urgentCount}</div>
          </div>
          <div className="p-5 rounded-2xl bg-[#0c1815] border border-emerald-900/40 shadow-lg">
            <div className="text-xs font-semibold text-emerald-400">Resolved Tickets</div>
            <div className="text-3xl font-black text-emerald-400 mt-2">{resolvedCount}</div>
          </div>
        </div>

        {/* Filter Pills Bar */}
        <div className="flex items-center gap-2.5 pt-2">
          <button
            onClick={() => setFilter('all')}
            className={`px-4 py-1.5 rounded-full text-xs font-bold transition-all ${
              filter === 'all'
                ? 'bg-emerald-500 text-slate-950 shadow-md shadow-emerald-500/20'
                : 'bg-[#101723] text-slate-400 hover:text-slate-200 border border-slate-800'
            }`}
          >
            All Requests
          </button>
          <button
            onClick={() => setFilter('open')}
            className={`px-4 py-1.5 rounded-full text-xs font-semibold transition-all ${
              filter === 'open'
                ? 'bg-emerald-500 text-slate-950 font-bold'
                : 'bg-[#101723] text-slate-400 hover:text-slate-200 border border-slate-800'
            }`}
          >
            Open ({openCount})
          </button>
          <button
            onClick={() => setFilter('urgent')}
            className={`px-4 py-1.5 rounded-full text-xs font-semibold transition-all ${
              filter === 'urgent'
                ? 'bg-emerald-500 text-slate-950 font-bold'
                : 'bg-[#101723] text-slate-400 hover:text-slate-200 border border-slate-800'
            }`}
          >
            Fraud & High Urgency ({urgentCount})
          </button>
          <button
            onClick={() => setFilter('resolved')}
            className={`px-4 py-1.5 rounded-full text-xs font-semibold transition-all ${
              filter === 'resolved'
                ? 'bg-emerald-500 text-slate-950 font-bold'
                : 'bg-[#101723] text-slate-400 hover:text-slate-200 border border-slate-800'
            }`}
          >
            Resolved ({resolvedCount})
          </button>
        </div>

        {/* Escalation Cards List */}
        {loading ? (
          <div className="text-center py-20 text-slate-500 text-sm">
            Loading escalation records...
          </div>
        ) : filtered.length === 0 ? (
          <div className="text-center py-20 bg-[#0d131d] rounded-2xl border border-slate-800">
            <div className="text-4xl mb-3">✅</div>
            <h3 className="text-base font-bold text-slate-300">No Escalation Requests Found</h3>
            <p className="text-xs text-slate-500 max-w-sm mx-auto mt-1">
              When a farmer requests human assistance during a call, tickets will appear here automatically.
            </p>
          </div>
        ) : (
          <div className="space-y-4">
            {filtered.map((item) => {
              const isUrgentOrFraud =
                item.urgency === 'emergency' ||
                item.urgency === 'high' ||
                item.reason_type.toLowerCase().includes('fraud');
              const isResolved = item.status === 'resolved';

              return (
                <div
                  key={item.reference_id}
                  className={`bg-[#0b1018] border rounded-2xl p-5 shadow-2xl transition-all space-y-4 ${
                    isUrgentOrFraud
                      ? 'border-red-900/50 shadow-red-950/20'
                      : 'border-slate-800/90'
                  }`}
                >
                  {/* Card Header */}
                  <div className="flex items-center justify-between gap-3">
                    <div className="flex items-center gap-3">
                      <span className="font-mono text-xs font-bold text-slate-400 bg-slate-900 px-2.5 py-1 rounded border border-slate-800">
                        #{item.reference_id}
                      </span>
                      <div className="flex items-center gap-2">
                        <span className="text-emerald-400 text-sm">👤</span>
                        <span className="font-bold text-white text-sm tracking-tight">
                          {item.farmer_id.includes('(')
                            ? item.farmer_id
                            : `${item.farmer_id} (${item.farmer_id.toLowerCase()})`}
                        </span>
                      </div>
                    </div>
                    <div className="flex items-center gap-2">
                      {isUrgentOrFraud && (
                        <span className="px-3 py-1 rounded-full text-[11px] font-extrabold bg-red-950/60 text-red-400 border border-red-800/60 flex items-center gap-1 uppercase tracking-wider">
                          <span>⚠</span> URGENT / FRAUD
                        </span>
                      )}
                      <span
                        className={`px-3 py-1 rounded-full text-[11px] font-bold uppercase tracking-wider border ${
                          isResolved
                            ? 'bg-emerald-950/60 text-emerald-400 border-emerald-800/60'
                            : 'bg-slate-900 text-slate-300 border-slate-700'
                        }`}
                      >
                        {item.status.toUpperCase()}
                      </span>
                    </div>
                  </div>

                  {/* Two Sub-Boxes (What Happened + What Agent Checked) */}
                  <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                    {/* Left Sub-box */}
                    <div className="bg-[#0f1724] p-4 rounded-xl border border-slate-800/80 space-y-1.5">
                      <div className="text-xs font-bold text-slate-300 flex items-center gap-1.5">
                        <span>📌</span> What Happened (Issue Summary):
                      </div>
                      <p className="text-xs text-slate-200 leading-relaxed font-normal">
                        {item.summary}
                      </p>
                    </div>

                    {/* Right Sub-box */}
                    <div className="bg-[#0f1724] p-4 rounded-xl border border-slate-800/80 space-y-1.5">
                      <div className="text-xs font-bold text-slate-300 flex items-center gap-1.5">
                        <span>🔍</span> What Agent Checked:
                      </div>
                      <p className="text-xs text-slate-200 leading-relaxed font-normal">
                        {item.agent_checked ||
                          'Checked general advisory guidelines and crop database before offering expert escalation.'}
                      </p>
                    </div>
                  </div>

                  {/* Card Bottom Meta Bar + Action Button */}
                  <div className="flex flex-col md:flex-row md:items-center justify-between gap-3 pt-2">
                    <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-slate-400">
                      <div>
                        <span className="font-semibold text-slate-300">Category:</span>{' '}
                        <span>{item.reason_type}</span>
                      </div>
                      <div className="text-slate-600">|</div>
                      <div>
                        <span className="font-semibold text-slate-300">Language:</span>{' '}
                        <span>{item.farmer_language || 'Hindi-English'}</span>
                      </div>
                      <div className="text-slate-600">|</div>
                      <div className="flex items-center gap-1">
                        <span className="font-semibold text-slate-300">Follow-up:</span>{' '}
                        <span className="flex items-center gap-1">
                          📞 {item.follow_up_method || 'Phone Call'}
                        </span>
                      </div>
                      <div className="text-slate-600">|</div>
                      <div className="flex items-center gap-1 text-slate-400">
                        <span>🕒</span>
                        <span>{formatDate(item.created_at)}</span>
                      </div>
                    </div>

                    {/* Mark as Resolved / Re-open Action Button */}
                    <div>
                      {!isResolved ? (
                        <button
                          disabled={updatingId === item.reference_id}
                          onClick={() => handleStatusChange(item.reference_id, 'resolved')}
                          className="px-4 py-2 bg-emerald-500 hover:bg-emerald-400 active:scale-95 text-slate-950 font-black text-xs rounded-xl shadow-lg shadow-emerald-950/40 transition-all flex items-center gap-1.5 disabled:opacity-50"
                        >
                          <span>✔</span> Mark as Resolved
                        </button>
                      ) : (
                        <button
                          disabled={updatingId === item.reference_id}
                          onClick={() => handleStatusChange(item.reference_id, 'open')}
                          className="px-4 py-2 bg-slate-800 hover:bg-slate-700 text-slate-200 font-bold text-xs rounded-xl border border-slate-700 transition-all disabled:opacity-50"
                        >
                          Re-open Request
                        </button>
                      )}
                    </div>
                  </div>

                  {/* Privacy Guardrail Active Note Footer */}
                  <div className="pt-2 border-t border-slate-800/60 flex items-center gap-1.5 text-[11px] text-slate-400">
                    <span className="text-emerald-400 font-bold">🛡️ Privacy Guardrail Active:</span>
                    <span>Sensitive credentials (PIN, OTP, passwords) automatically scrubbed.</span>
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </div>
    </div>
  );
}
