'use client';

import { useCallback, useId, useRef, useState } from 'react';
import { cn } from '@/lib/shadcn/utils';
import { EmptyPlot, LegendSwatch } from './glass';

/**
 * Hand-rolled SVG charts. No charting dependency: four small forms is less code
 * than the adapter around a library would be, and it keeps every mark spec —
 * thin bars, 2px surface gaps, hairline grid, rounded data-ends — visible here
 * rather than buried in a theme object.
 *
 * COLOURS
 * Successful calls are green; the failed remainder is a deliberate neutral
 * rather than red. Green against red is the one pair a red-green colourblind
 * reader cannot separate (ΔE 4.1 under deuteranopia, against a floor of 8), and
 * these two sit touching in every column of the trend. Green against neutral
 * clears it three times over, and the emphasis reads correctly anyway: the
 * story is how many calls landed, with the rest as the remainder.
 *
 * Red is still used where failure stands alone — the failed tile, the
 * failure-mix bars — because nothing there asks the eye to tell it from green.
 */

export const VIZ = {
  /** status: good — successful calls */
  good: '#0ca30c',
  /** the failed remainder, deliberately neutral (see above) */
  neutral: '#64748b',
  /** status: critical — failures, only where they stand alone */
  critical: '#d03b3b',
  /** categorical slot 1 — topics, browser channel */
  series1: '#3987e5',
  /** categorical slot 2 — SIP channel */
  series2: '#d95926',
  grid: 'rgba(255,255,255,0.07)',
} as const;

const AXIS_TEXT = 'fill-slate-500 text-[10px] [font-variant-numeric:tabular-nums]';

function shortDay(iso: string): string {
  const date = new Date(`${iso}T00:00:00`);
  return date.toLocaleDateString('en-GB', { day: 'numeric', month: 'short' });
}

/**
 * The chart's width in real pixels.
 *
 * A viewBox scaled to fit takes the axis labels down with it — a 10px tick set
 * in a 720-wide box is under 5px on a phone. Drawing in measured pixels instead
 * keeps every label the size it was specified at, at any width.
 */
function useMeasuredWidth<T extends HTMLElement>() {
  const [width, setWidth] = useState(720);
  const observed = useRef<ResizeObserver | null>(null);

  // A callback ref rather than useRef + useEffect. The chart renders its empty
  // state until the first fetch lands, so the element this measures does not
  // exist on mount — a mount effect would read a null ref, return, and never
  // run again. A callback ref fires whenever the node attaches, whenever that
  // turns out to be.
  const ref = useCallback((node: T | null) => {
    observed.current?.disconnect();
    observed.current = null;
    if (!node) return;

    const measure = () => setWidth(Math.max(260, Math.round(node.getBoundingClientRect().width)));
    measure();

    if (typeof ResizeObserver !== 'undefined') {
      observed.current = new ResizeObserver(measure);
      observed.current.observe(node);
    }
  }, []);

  return [ref, width] as const;
}

// --- Trend ------------------------------------------------------------------

export interface DailyPoint {
  day: string;
  total: number;
  successful: number;
  failed: number;
}

/**
 * Calls per day, stacked into successful and the failed remainder.
 *
 * Stacked rather than grouped because the two parts sum to something the reader
 * already cares about — the day's total — and a grouped pair would hide it.
 */
export function TrendChart({ data }: { data: DailyPoint[] }) {
  const [hovered, setHovered] = useState<number | null>(null);
  const [wrapper, width] = useMeasuredWidth<HTMLDivElement>();
  const clipId = useId();

  const peak = Math.max(1, ...data.map((point) => point.total));
  // Round the top tick up to something a person would say out loud.
  const step = peak <= 4 ? 1 : peak <= 10 ? 2 : Math.ceil(peak / 4 / 5) * 5;
  const ceiling = Math.ceil(peak / step) * step;
  const ticks = Array.from({ length: ceiling / step + 1 }, (_, index) => index * step);

  const height = 210;
  const padding = { top: 8, right: 8, bottom: 26, left: 30 };
  const plotWidth = width - padding.left - padding.right;
  const plotHeight = height - padding.top - padding.bottom;

  const band = plotWidth / Math.max(1, data.length);
  const barWidth = Math.min(24, band * 0.62);
  const scale = (value: number) => (value / ceiling) * plotHeight;

  if (data.every((point) => point.total === 0)) {
    return <EmptyPlot>No calls in the last {data.length} days yet.</EmptyPlot>;
  }

  const active = hovered === null ? null : data[hovered];

  return (
    <figure className="relative m-0 flex flex-col gap-3">
      {/* The ref sits on a plain block, not on the <svg> and not on the
          <figure>: an svg carrying a pixel `width` reports that width as its
          min-content size, which would widen the grid column it lives in and
          make the measurement chase itself. */}
      <div ref={wrapper} className="w-full">
        <svg
          viewBox={`0 0 ${width} ${height}`}
          width="100%"
          height={height}
          role="img"
          aria-label={`Calls per day for the last ${data.length} days, split into successful and failed`}
          onMouseLeave={() => setHovered(null)}
        >
          <defs>
            {/* The 2px surface gap between the two stacked segments is cut out of
              the fill rather than drawn as a stroke, so no extra ink lands on
              the chart. */}
            <clipPath id={clipId}>
              <rect x={padding.left} y={0} width={plotWidth} height={height} />
            </clipPath>
          </defs>

          {ticks.map((tick) => {
            const y = padding.top + plotHeight - scale(tick);
            return (
              <g key={tick}>
                <line
                  x1={padding.left}
                  x2={width - padding.right}
                  y1={y}
                  y2={y}
                  stroke={VIZ.grid}
                  strokeWidth={1}
                />
                <text x={padding.left - 8} y={y + 3} textAnchor="end" className={AXIS_TEXT}>
                  {tick}
                </text>
              </g>
            );
          })}

          <g clipPath={`url(#${clipId})`}>
            {data.map((point, index) => {
              const centre = padding.left + band * index + band / 2;
              const x = centre - barWidth / 2;
              const successHeight = scale(point.successful);
              const failedHeight = scale(point.failed);
              const baseline = padding.top + plotHeight;
              const dim = hovered !== null && hovered !== index;

              return (
                <g
                  key={point.day}
                  opacity={dim ? 0.4 : 1}
                  className="transition-opacity duration-150"
                >
                  {/* A full-height hit target: the columns are thin, the reader
                    should not have to land on one. */}
                  <rect
                    x={padding.left + band * index}
                    y={padding.top}
                    width={band}
                    height={plotHeight}
                    fill="transparent"
                    onMouseEnter={() => setHovered(index)}
                  />
                  {point.successful > 0 && (
                    <rect
                      x={x}
                      y={baseline - successHeight}
                      width={barWidth}
                      height={successHeight}
                      fill={VIZ.good}
                      rx={point.failed > 0 ? 0 : 4}
                      pointerEvents="none"
                    />
                  )}
                  {point.failed > 0 && (
                    <rect
                      x={x}
                      // The 2px lift is the surface gap; it comes out of the
                      // segment above, never out of the value at the baseline.
                      y={baseline - successHeight - failedHeight - (point.successful > 0 ? 2 : 0)}
                      width={barWidth}
                      height={Math.max(2, failedHeight)}
                      fill={VIZ.neutral}
                      rx={4}
                      pointerEvents="none"
                    />
                  )}
                </g>
              );
            })}
          </g>

          <line
            x1={padding.left}
            x2={width - padding.right}
            y1={padding.top + plotHeight}
            y2={padding.top + plotHeight}
            stroke="rgba(255,255,255,0.16)"
            strokeWidth={1}
          />

          {data.map((point, index) => {
            // Label the two ends and roughly every third day between them. The
            // `last - 2` guard is what stops the final interior tick colliding
            // with the end label — "12 Aug" and "13 Aug" do not both fit.
            const last = data.length - 1;
            const isEdge = index === 0 || index === last;
            if (!isEdge && (index % 3 !== 0 || index < 2 || index > last - 2)) return null;
            return (
              <text
                key={point.day}
                x={padding.left + band * index + band / 2}
                y={height - 8}
                textAnchor={index === 0 ? 'start' : index === data.length - 1 ? 'end' : 'middle'}
                className={AXIS_TEXT}
              >
                {shortDay(point.day)}
              </text>
            );
          })}
        </svg>
      </div>

      <figcaption className="flex flex-wrap items-center gap-4">
        <LegendSwatch color={VIZ.good} label="Successful" />
        <LegendSwatch color={VIZ.neutral} label="Failed" />
        <span
          className="ml-auto text-[11px] text-slate-400 tabular-nums"
          aria-live="polite"
          role="status"
        >
          {active
            ? `${shortDay(active.day)} — ${active.total} call${active.total === 1 ? '' : 's'}, ${active.successful} successful`
            : 'Hover a day for its split'}
        </span>
      </figcaption>
    </figure>
  );
}

// --- Ranked bars ------------------------------------------------------------

export interface RankedItem {
  key: string;
  label: string;
  count: number;
}

/**
 * A ranked list of counts — failure causes, or what farmers rang about.
 *
 * One series, one colour: the bar length already carries magnitude, so shading
 * each bar by its own value would spend the colour channel on information the
 * chart has shown twice.
 */
export function RankedBars({
  items,
  color,
  total,
  emptyLabel,
}: {
  items: RankedItem[];
  color: string;
  total: number;
  emptyLabel: string;
}) {
  if (items.length === 0) {
    return <EmptyPlot>{emptyLabel}</EmptyPlot>;
  }
  const peak = Math.max(1, ...items.map((item) => item.count));

  return (
    <ul className="flex flex-col gap-3">
      {items.map((item) => {
        const share = total > 0 ? Math.round((item.count / total) * 100) : 0;
        return (
          <li key={item.key} className="group">
            <div className="mb-1.5 flex items-baseline justify-between gap-3">
              <span className="truncate text-xs text-slate-300">{item.label}</span>
              <span className="shrink-0 text-xs font-semibold text-slate-100 tabular-nums">
                {item.count}
                <span className="ml-1.5 font-normal text-slate-500">{share}%</span>
              </span>
            </div>
            <div className="h-1.5 w-full overflow-hidden rounded-full bg-white/[0.06]">
              <div
                className="h-full rounded-full transition-[width] duration-500"
                style={{ width: `${(item.count / peak) * 100}%`, backgroundColor: color }}
                title={`${item.label}: ${item.count}`}
              />
            </div>
          </li>
        );
      })}
    </ul>
  );
}

// --- Share bar --------------------------------------------------------------

/**
 * Two parts of one whole — browser against phone.
 *
 * A single bar rather than a two-slice pie: the comparison is one ratio, and a
 * pie makes the reader estimate angles to recover a number that is printed
 * right beside it anyway.
 */
export function ShareBar({
  segments,
}: {
  segments: { key: string; label: string; count: number; color: string }[];
}) {
  const total = segments.reduce((sum, segment) => sum + segment.count, 0);

  return (
    <div className="flex flex-col gap-4">
      <div className="flex h-2.5 w-full gap-0.5 overflow-hidden rounded-full bg-white/[0.06]">
        {total === 0
          ? null
          : segments
              .filter((segment) => segment.count > 0)
              .map((segment) => (
                <div
                  key={segment.key}
                  className="h-full rounded-full transition-[flex-grow] duration-500"
                  style={{ flexGrow: segment.count, backgroundColor: segment.color }}
                  title={`${segment.label}: ${segment.count}`}
                />
              ))}
      </div>
      <dl className="grid grid-cols-2 gap-3">
        {segments.map((segment) => (
          <div key={segment.key} className="flex flex-col gap-1">
            <dt>
              <LegendSwatch color={segment.color} label={segment.label} />
            </dt>
            <dd className="text-xl font-semibold text-slate-100 tabular-nums">
              {segment.count}
              <span className="ml-1.5 text-xs font-normal text-slate-500">
                {total > 0 ? `${Math.round((segment.count / total) * 100)}%` : '0%'}
              </span>
            </dd>
          </div>
        ))}
      </dl>
    </div>
  );
}

// --- Meter ------------------------------------------------------------------

/** A single percentage as a track and a fill. One number, so it is not a chart. */
export function Meter({ value, color }: { value: number; color: string }) {
  return (
    <div
      className="h-1.5 w-full overflow-hidden rounded-full bg-white/[0.08]"
      role="meter"
      aria-valuenow={value}
      aria-valuemin={0}
      aria-valuemax={100}
    >
      <div
        className={cn('h-full rounded-full transition-[width] duration-700')}
        style={{ width: `${Math.min(100, Math.max(0, value))}%`, backgroundColor: color }}
      />
    </div>
  );
}
