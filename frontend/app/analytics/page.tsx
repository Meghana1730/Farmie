'use client';

import { useCallback, useEffect, useMemo, useState } from 'react';
import Link from 'next/link';
import {
  type DailyPoint,
  Meter,
  RankedBars,
  ShareBar,
  TrendChart,
  VIZ,
} from '@/components/analytics/charts';
import { ChartPanel, GLASS, GlassPanel } from '@/components/analytics/glass';
import {
  ArrowLeftIcon,
  BoltIcon,
  BrowserIcon,
  CheckIcon,
  CrossIcon,
  LeafIcon,
  PhoneIcon,
  RefreshIcon,
  ShieldIcon,
  TargetIcon,
} from '@/components/analytics/icons';
import { cn } from '@/lib/shadcn/utils';

/**
 * Day 8 — the call analytics dashboard.
 *
 * Every number on this page comes from `/api/analytics`, which reads what the
 * agent wrote to SQLite when each call ended. Nothing here is computed from a
 * hardcoded figure, and nothing private can reach it: the API serves a
 * projection that holds no transcript, no phone number and no name.
 */

const REFRESH_MS = 4000;
const TREND_DAYS = 14;

interface CallRow {
  call_id: string;
  caller_ref: string;
  channel: 'browser' | 'sip';
  direction: 'inbound' | 'outbound';
  started_at: string;
  ended_at: string;
  duration_seconds: number;
  outcome: 'success' | 'failed';
  failure_type: string | null;
  topics: string[];
  tool_calls: number;
  delivered: number;
  turns: number;
  escalated: boolean;
  opted_out: boolean;
  language: string | null;
  response_ms: number | null;
  alert_kind: string | null;
}

interface Totals {
  total_calls: number;
  successful_calls: number;
  failed_calls: number;
  success_rate: number;
  browser_calls: number;
  sip_calls: number;
  escalations: number;
  unique_callers: number;
  avg_duration_seconds: number;
  avg_response_ms: number | null;
}

interface Snapshot {
  generated_at: string | null;
  success_definition: string;
  failure_labels: Record<string, string>;
  totals: Totals;
  failures: { failure_type: string; label: string; count: number }[];
  topics: { topic: string; count: number }[];
  daily: DailyPoint[];
  calls: CallRow[];
  waiting?: boolean;
}

type ChannelFilter = 'all' | 'browser' | 'sip';
type OutcomeFilter = 'all' | 'success' | 'failed';

// --- Small formatters -------------------------------------------------------

function duration(seconds: number): string {
  if (!seconds) return '—';
  if (seconds < 60) return `${Math.round(seconds)}s`;
  const minutes = Math.floor(seconds / 60);
  return `${minutes}m ${String(Math.round(seconds % 60)).padStart(2, '0')}s`;
}

function clockTime(iso: string): string {
  const parsed = new Date(iso);
  if (Number.isNaN(parsed.getTime())) return iso;
  return parsed.toLocaleString('en-GB', {
    day: 'numeric',
    month: 'short',
    hour: '2-digit',
    minute: '2-digit',
    hour12: false,
  });
}

/** Fill the gaps: a day with no calls is a fact, not a point to skip. */
function buildDaily(calls: CallRow[], days: number): DailyPoint[] {
  const counts = new Map<string, { total: number; successful: number }>();
  for (const call of calls) {
    const day = call.started_at.slice(0, 10);
    const bucket = counts.get(day) ?? { total: 0, successful: 0 };
    bucket.total += 1;
    if (call.outcome === 'success') bucket.successful += 1;
    counts.set(day, bucket);
  }

  const today = new Date();
  return Array.from({ length: days }, (_, index) => {
    const date = new Date(today);
    date.setDate(today.getDate() - (days - 1 - index));
    // Local calendar date, so a call at 23:00 IST lands on the day it happened.
    const day = `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, '0')}-${String(date.getDate()).padStart(2, '0')}`;
    const bucket = counts.get(day) ?? { total: 0, successful: 0 };
    return { day, ...bucket, failed: bucket.total - bucket.successful };
  });
}

function totalsFor(calls: CallRow[]): Totals {
  const successful = calls.filter((call) => call.outcome === 'success').length;
  const latencies = calls
    .map((call) => call.response_ms)
    .filter((value): value is number => typeof value === 'number');
  const durations = calls.map((call) => call.duration_seconds).filter(Boolean);

  return {
    total_calls: calls.length,
    successful_calls: successful,
    failed_calls: calls.length - successful,
    success_rate: calls.length ? Math.round((successful / calls.length) * 1000) / 10 : 0,
    browser_calls: calls.filter((call) => call.channel === 'browser').length,
    sip_calls: calls.filter((call) => call.channel === 'sip').length,
    escalations: calls.filter((call) => call.escalated).length,
    unique_callers: new Set(calls.map((call) => call.caller_ref)).size,
    avg_duration_seconds: durations.length
      ? Math.round((durations.reduce((a, b) => a + b, 0) / durations.length) * 10) / 10
      : 0,
    avg_response_ms: latencies.length
      ? Math.round(latencies.reduce((a, b) => a + b, 0) / latencies.length)
      : null,
  };
}

// --- Pieces -----------------------------------------------------------------

function FilterPills<T extends string>({
  label,
  value,
  options,
  onChange,
}: {
  label: string;
  value: T;
  options: { value: T; label: string }[];
  onChange: (next: T) => void;
}) {
  return (
    <div className="flex items-center gap-2">
      <span className="text-[11px] font-medium tracking-wide text-slate-500 uppercase">
        {label}
      </span>
      <div className="flex items-center gap-1 rounded-full border border-white/10 bg-white/[0.04] p-1 backdrop-blur-xl">
        {options.map((option) => (
          <button
            key={option.value}
            type="button"
            onClick={() => onChange(option.value)}
            aria-pressed={value === option.value}
            className={cn(
              'rounded-full px-3 py-1 text-xs font-medium transition-colors',
              value === option.value
                ? 'bg-emerald-400/90 text-slate-950 shadow-[0_2px_12px_-2px_rgba(74,222,128,0.6)]'
                : 'text-slate-400 hover:text-slate-100'
            )}
          >
            {option.label}
          </button>
        ))}
      </div>
    </div>
  );
}

function StatTile({
  label,
  value,
  hint,
  icon,
  tone,
  hero,
  children,
}: {
  label: string;
  value: string | number;
  hint?: string;
  icon: React.ReactNode;
  tone: string;
  hero?: boolean;
  children?: React.ReactNode;
}) {
  return (
    <GlassPanel className="p-5">
      {/* A wash of the tile's own colour, so the four tiles read as a set of
          states rather than four identical panes. */}
      <div
        aria-hidden
        className="pointer-events-none absolute -top-16 -right-10 size-36 rounded-full opacity-[0.18] blur-2xl"
        style={{ backgroundColor: tone }}
      />
      <div className="relative flex items-center gap-2">
        <span className="grid size-6 place-items-center rounded-lg" style={{ color: tone }}>
          {icon}
        </span>
        <span className="text-xs font-medium text-slate-300">{label}</span>
      </div>
      <div
        className={cn(
          'relative mt-3 font-semibold tracking-tight text-white',
          hero ? 'text-5xl' : 'text-3xl'
        )}
      >
        {value}
      </div>
      {hint && <p className="relative mt-1.5 text-[11px] text-slate-400">{hint}</p>}
      {children && <div className="relative mt-3">{children}</div>}
    </GlassPanel>
  );
}

function OutcomeBadge({ call, labels }: { call: CallRow; labels: Record<string, string> }) {
  const succeeded = call.outcome === 'success';
  return (
    <span
      className={cn(
        'inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-[11px] font-medium whitespace-nowrap',
        succeeded
          ? 'border-emerald-400/25 bg-emerald-400/10 text-emerald-300'
          : 'border-rose-400/25 bg-rose-400/10 text-rose-300'
      )}
    >
      {succeeded ? <CheckIcon className="size-3.5" /> : <CrossIcon className="size-3.5" />}
      {succeeded ? 'Answered' : (labels[call.failure_type ?? ''] ?? call.failure_type ?? 'Failed')}
    </span>
  );
}

// --- Page -------------------------------------------------------------------

export default function AnalyticsPage() {
  const [snapshot, setSnapshot] = useState<Snapshot | null>(null);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [channel, setChannel] = useState<ChannelFilter>('all');
  const [outcome, setOutcome] = useState<OutcomeFilter>('all');

  const load = useCallback(async () => {
    try {
      setRefreshing(true);
      const response = await fetch('/api/analytics', { cache: 'no-store' });
      setSnapshot(await response.json());
    } catch (error) {
      console.error('Failed to fetch call analytics:', error);
    } finally {
      setLoading(false);
      setRefreshing(false);
    }
  }, []);

  useEffect(() => {
    load();
    const timer = setInterval(load, REFRESH_MS);
    return () => clearInterval(timer);
  }, [load]);

  const calls = useMemo(() => snapshot?.calls ?? [], [snapshot]);
  const unfiltered = channel === 'all' && outcome === 'all';

  const scoped = useMemo(
    () =>
      calls.filter(
        (call) =>
          (channel === 'all' || call.channel === channel) &&
          (outcome === 'all' || call.outcome === outcome)
      ),
    [calls, channel, outcome]
  );

  // Unfiltered, the totals come straight from SQL over every row ever written.
  // Filtered, they are recomputed from the rows on screen — so the headline
  // always describes exactly what the charts below it are showing.
  const totals = useMemo(
    () => (unfiltered && snapshot ? snapshot.totals : totalsFor(scoped)),
    [unfiltered, snapshot, scoped]
  );

  const trend = useMemo(
    () =>
      unfiltered && snapshot?.daily?.length
        ? snapshot.daily.slice(-TREND_DAYS)
        : buildDaily(scoped, TREND_DAYS),
    [unfiltered, snapshot, scoped]
  );

  const failures = useMemo(() => {
    const counts = new Map<string, number>();
    for (const call of scoped) {
      if (call.outcome === 'success') continue;
      const key = call.failure_type ?? 'no_request';
      counts.set(key, (counts.get(key) ?? 0) + 1);
    }
    return [...counts.entries()]
      .map(([key, count]) => ({
        key,
        label: snapshot?.failure_labels?.[key] ?? key,
        count,
      }))
      .sort((a, b) => b.count - a.count);
  }, [scoped, snapshot]);

  const topics = useMemo(() => {
    const counts = new Map<string, number>();
    for (const call of scoped) {
      for (const topic of call.topics) counts.set(topic, (counts.get(topic) ?? 0) + 1);
    }
    return [...counts.entries()]
      .map(([key, count]) => ({ key, label: key, count }))
      .sort((a, b) => b.count - a.count)
      .slice(0, 7);
  }, [scoped]);

  const truncated = snapshot ? snapshot.totals.total_calls > calls.length : false;
  const noCallsYet = !loading && snapshot?.totals.total_calls === 0;

  return (
    <div className="relative min-h-screen bg-[#070a0f] font-sans text-slate-100 selection:bg-emerald-400 selection:text-slate-950">
      {/* Ambient light behind the glass. Everything above this is translucent,
          so these three blobs are what give the panels something to refract. */}
      <div aria-hidden className="pointer-events-none fixed inset-0 overflow-hidden">
        <div className="absolute -top-40 -left-32 size-[36rem] rounded-full bg-emerald-500/20 blur-[120px]" />
        <div className="absolute top-1/3 -right-40 size-[32rem] rounded-full bg-sky-500/10 blur-[130px]" />
        <div className="absolute -bottom-48 left-1/3 size-[34rem] rounded-full bg-amber-400/[0.07] blur-[130px]" />
      </div>

      {/* The app's own fixed header sits over the top of every page; clear it
          the same way the escalation board does. */}
      <div className="relative mx-auto max-w-7xl space-y-6 px-4 pt-16 pb-6 md:px-8 md:pt-24 md:pb-10">
        {/* Header */}
        <header
          className={cn(
            GLASS,
            'flex flex-wrap items-center justify-between gap-4 px-4 py-3 md:px-5'
          )}
        >
          <div className="flex items-center gap-3">
            <Link
              href="/"
              className="flex items-center gap-1.5 rounded-full border border-white/10 bg-white/[0.05] px-3 py-1.5 text-xs font-medium text-slate-300 transition-colors hover:text-emerald-300"
            >
              <ArrowLeftIcon className="size-3.5" /> Back
            </Link>
            <div className="flex items-center gap-2">
              <LeafIcon className="size-5 text-emerald-400" />
              <div>
                <h1 className="text-base font-semibold tracking-tight text-white">
                  Farmie Call Analytics
                </h1>
                <p className="text-[11px] text-slate-400">
                  Browser and phone calls, straight from the agent
                </p>
              </div>
            </div>
          </div>

          <div className="flex items-center gap-3">
            <span className="flex items-center gap-2 text-[11px] text-slate-400">
              <span className="relative flex size-2">
                <span className="absolute inline-flex size-full animate-ping rounded-full bg-emerald-400 opacity-60" />
                <span className="relative inline-flex size-2 rounded-full bg-emerald-400" />
              </span>
              Live · every {REFRESH_MS / 1000}s
            </span>
            <button
              type="button"
              onClick={load}
              className="flex items-center gap-1.5 rounded-full border border-white/10 bg-white/[0.05] px-3 py-1.5 text-xs font-medium text-slate-300 transition-colors hover:text-emerald-300"
            >
              <RefreshIcon className={cn('size-3.5', refreshing && 'animate-spin')} />
              Refresh
            </button>
            <Link
              href="/escalations"
              className="hidden rounded-full border border-white/10 bg-white/[0.05] px-3 py-1.5 text-xs font-medium text-slate-300 transition-colors hover:text-emerald-300 sm:block"
            >
              Escalations →
            </Link>
          </div>
        </header>

        {/* What "successful" means here. The definition belongs on the page —
            a success rate without one is just a number that sounds good. */}
        <GlassPanel className="flex items-start gap-3 p-4 md:p-5">
          <TargetIcon className="mt-0.5 size-5 shrink-0 text-emerald-400" />
          <div>
            <h2 className="text-xs font-semibold tracking-wide text-emerald-300 uppercase">
              What counts as a successful call
            </h2>
            {/* Always the backend's wording — `/api/analytics` supplies it even
                before the first call, so there is no second copy here. */}
            <p className="mt-1 max-w-4xl text-sm leading-relaxed text-slate-300">
              {snapshot?.success_definition}
            </p>
          </div>
        </GlassPanel>

        {/* One filter row, above everything it scopes. */}
        <div className="flex flex-wrap items-center gap-x-6 gap-y-3">
          <FilterPills
            label="Channel"
            value={channel}
            onChange={setChannel}
            options={[
              { value: 'all', label: 'All' },
              { value: 'browser', label: 'Browser' },
              { value: 'sip', label: 'Phone' },
            ]}
          />
          <FilterPills
            label="Outcome"
            value={outcome}
            onChange={setOutcome}
            options={[
              { value: 'all', label: 'All' },
              { value: 'success', label: 'Successful' },
              { value: 'failed', label: 'Failed' },
            ]}
          />
          {snapshot?.generated_at && (
            <span className="ml-auto text-[11px] text-slate-500">
              Updated {clockTime(snapshot.generated_at)}
            </span>
          )}
        </div>

        {/* The three required numbers, plus the rate they imply. */}
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
          <StatTile
            hero
            label="Total calls"
            value={totals.total_calls}
            hint={`${totals.unique_callers} caller${totals.unique_callers === 1 ? '' : 's'} · avg ${duration(totals.avg_duration_seconds)}`}
            icon={<PhoneIcon className="size-4" />}
            tone="#94a3b8"
          />
          <StatTile
            label="Successful calls"
            value={totals.successful_calls}
            hint="Farmer got the answer they rang for"
            icon={<CheckIcon className="size-4" />}
            tone={VIZ.good}
          />
          <StatTile
            label="Failed calls"
            value={totals.failed_calls}
            hint="Did not reach the success condition"
            icon={<CrossIcon className="size-4" />}
            tone={VIZ.critical}
          />
          <StatTile
            label="Success rate"
            value={`${totals.success_rate}%`}
            hint={
              totals.avg_response_ms
                ? `Replies begin in ${(totals.avg_response_ms / 1000).toFixed(1)}s`
                : 'Share of calls that landed'
            }
            icon={<BoltIcon className="size-4" />}
            tone="#4ade80"
          >
            <Meter value={totals.success_rate} color={VIZ.good} />
          </StatTile>
        </div>

        {noCallsYet ? (
          <GlassPanel className="px-6 py-16 text-center">
            <PhoneIcon className="mx-auto size-8 text-slate-600" />
            <h3 className="mt-4 text-sm font-semibold text-slate-200">No calls recorded yet</h3>
            <p className="mx-auto mt-1.5 max-w-md text-xs leading-relaxed text-slate-500">
              Start a call from the home page, or place an outbound one with{' '}
              <code className="rounded bg-white/[0.06] px-1.5 py-0.5 font-mono text-[11px] text-slate-300">
                uv run python -m outbound.caller --demo
              </code>
              . The agent writes a row the moment the call ends, and this page picks it up within{' '}
              {REFRESH_MS / 1000} seconds.
            </p>
          </GlassPanel>
        ) : (
          <>
            <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
              <ChartPanel
                title="Calls per day"
                hint={`Last ${TREND_DAYS} days, split by outcome`}
                className="lg:col-span-2"
              >
                <TrendChart data={trend} />
              </ChartPanel>

              <ChartPanel title="Why calls failed" hint="A failure is not always a fault">
                <RankedBars
                  items={failures}
                  color={VIZ.critical}
                  total={totals.failed_calls}
                  emptyLabel="No failed calls in this slice."
                />
              </ChartPanel>
            </div>

            <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
              <ChartPanel title="Where calls came from" hint="Browser session or phone line">
                <ShareBar
                  segments={[
                    {
                      key: 'browser',
                      label: 'Browser',
                      count: totals.browser_calls,
                      color: VIZ.series1,
                    },
                    { key: 'sip', label: 'Phone', count: totals.sip_calls, color: VIZ.series2 },
                  ]}
                />
                <dl className="mt-auto grid grid-cols-2 gap-4 border-t border-white/[0.07] pt-5">
                  <div>
                    <dt className="text-[11px] text-slate-400">Average call length</dt>
                    <dd className="mt-1 text-lg font-semibold text-slate-100 tabular-nums">
                      {duration(totals.avg_duration_seconds)}
                    </dd>
                  </div>
                  <div>
                    <dt className="text-[11px] text-slate-400">Time to first reply</dt>
                    <dd className="mt-1 text-lg font-semibold text-slate-100 tabular-nums">
                      {totals.avg_response_ms
                        ? `${(totals.avg_response_ms / 1000).toFixed(1)}s`
                        : '—'}
                      <span className="ml-1.5 text-[11px] font-normal text-slate-500">
                        after the farmer stops
                      </span>
                    </dd>
                  </div>
                </dl>
              </ChartPanel>

              <ChartPanel
                title="What farmers asked about"
                hint="Tool used — never what was said"
                className="lg:col-span-2"
              >
                <RankedBars
                  items={topics}
                  color={VIZ.series1}
                  total={scoped.length}
                  emptyLabel="No questions answered in this slice yet."
                />
              </ChartPanel>
            </div>

            {/* Recent calls — also the table view for every chart above. */}
            <ChartPanel
              title="Recent calls"
              hint={
                truncated
                  ? `Latest ${calls.length} of ${snapshot?.totals.total_calls} calls`
                  : `${scoped.length} call${scoped.length === 1 ? '' : 's'} in this slice`
              }
              action={
                <span className="flex items-center gap-1.5 rounded-full border border-emerald-400/20 bg-emerald-400/[0.08] px-2.5 py-1 text-[10px] font-medium text-emerald-300">
                  <ShieldIcon className="size-3" /> No transcripts stored
                </span>
              }
            >
              <div className="-mx-2 overflow-x-auto">
                <table className="w-full min-w-[46rem] border-collapse text-left">
                  <thead>
                    <tr className="text-[10px] tracking-wider text-slate-500 uppercase">
                      <th className="px-2 pb-3 font-medium">When</th>
                      <th className="px-2 pb-3 font-medium">Channel</th>
                      <th className="px-2 pb-3 font-medium">Caller</th>
                      <th className="px-2 pb-3 font-medium">Asked about</th>
                      <th className="px-2 pb-3 text-right font-medium">Length</th>
                      <th className="px-2 pb-3 text-right font-medium">Reply</th>
                      <th className="px-2 pb-3 text-right font-medium">Outcome</th>
                    </tr>
                  </thead>
                  <tbody className="text-xs">
                    {scoped.slice(0, 25).map((call) => (
                      <tr
                        key={call.call_id}
                        className="border-t border-white/[0.06] transition-colors hover:bg-white/[0.03]"
                      >
                        <td className="px-2 py-3 whitespace-nowrap text-slate-300 tabular-nums">
                          {clockTime(call.started_at)}
                        </td>
                        <td className="px-2 py-3">
                          <span className="flex items-center gap-1.5 whitespace-nowrap text-slate-300">
                            {call.channel === 'sip' ? (
                              <PhoneIcon className="size-3.5 text-slate-500" />
                            ) : (
                              <BrowserIcon className="size-3.5 text-slate-500" />
                            )}
                            {call.channel === 'sip' ? 'Phone' : 'Browser'}
                            <span className="text-slate-600">·</span>
                            <span className="text-slate-500">{call.direction}</span>
                          </span>
                        </td>
                        <td className="px-2 py-3 font-mono text-[11px] whitespace-nowrap text-slate-500">
                          {call.caller_ref}
                        </td>
                        <td className="px-2 py-3">
                          <span className="flex flex-wrap gap-1">
                            {call.topics.length === 0 ? (
                              <span className="text-slate-600">—</span>
                            ) : (
                              call.topics.map((topic) => (
                                <span
                                  key={topic}
                                  className="rounded-full border border-white/10 bg-white/[0.05] px-2 py-0.5 text-[10px] text-slate-300"
                                >
                                  {topic}
                                </span>
                              ))
                            )}
                            {call.escalated && (
                              <span className="rounded-full border border-amber-400/25 bg-amber-400/10 px-2 py-0.5 text-[10px] text-amber-300">
                                escalated
                              </span>
                            )}
                          </span>
                        </td>
                        <td className="px-2 py-3 text-right whitespace-nowrap text-slate-300 tabular-nums">
                          {duration(call.duration_seconds)}
                        </td>
                        <td className="px-2 py-3 text-right whitespace-nowrap text-slate-400 tabular-nums">
                          {call.response_ms ? `${(call.response_ms / 1000).toFixed(1)}s` : '—'}
                        </td>
                        <td className="px-2 py-3 text-right">
                          <OutcomeBadge call={call} labels={snapshot?.failure_labels ?? {}} />
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
                {scoped.length === 0 && (
                  <p className="py-10 text-center text-xs text-slate-500">
                    No calls match this filter.
                  </p>
                )}
              </div>
            </ChartPanel>
          </>
        )}

        <footer className="flex items-start gap-2 pb-4 text-[11px] leading-relaxed text-slate-500">
          <ShieldIcon className="mt-px size-3.5 shrink-0 text-emerald-500/70" />
          <p className="max-w-3xl">
            This dashboard stores no transcripts, phone numbers, names, OTPs, PINs or account
            details. Callers appear as a salted reference such as{' '}
            <span className="font-mono text-slate-400">F-9C3A</span>, and the only record of what
            was discussed is which tool answered — never what the farmer said.
          </p>
        </footer>
      </div>
    </div>
  );
}
