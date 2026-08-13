import { cn } from '@/lib/shadcn/utils';

/**
 * The dashboard's glass surface.
 *
 * One class string so every panel frosts identically: a translucent plate, a
 * hairline rim, and a single inset highlight along the top edge that reads as
 * light catching a sheet of glass. The blur is what lets the ambient colour
 * behind the page show through, so a panel must never be given an opaque
 * background of its own.
 */
export const GLASS =
  'rounded-3xl border border-white/10 bg-white/[0.035] backdrop-blur-2xl ' +
  'shadow-[inset_0_1px_0_0_rgba(255,255,255,0.09),0_18px_48px_-24px_rgba(0,0,0,0.9)]';

export function GlassPanel({ className, children, ...props }: React.ComponentProps<'div'>) {
  return (
    <div className={cn(GLASS, 'relative overflow-hidden', className)} {...props}>
      {children}
    </div>
  );
}

interface ChartPanelProps extends React.ComponentProps<'section'> {
  title: string;
  hint?: string;
  action?: React.ReactNode;
}

/** A titled glass card — the container for every chart on the page. */
export function ChartPanel({
  title,
  hint,
  action,
  className,
  children,
  ...props
}: ChartPanelProps) {
  return (
    <section
      // `min-w-0` so a grid column may shrink below its widest child; without
      // it a wide table or chart widens the column instead of scrolling.
      className={cn(GLASS, 'relative flex min-w-0 flex-col overflow-hidden p-5 md:p-6', className)}
      {...props}
    >
      <header className="mb-5 flex items-start justify-between gap-3">
        <div>
          <h2 className="text-sm font-semibold tracking-tight text-slate-100">{title}</h2>
          {hint && <p className="mt-0.5 text-[11px] text-slate-400">{hint}</p>}
        </div>
        {action}
      </header>
      {children}
    </section>
  );
}

/**
 * The colored dot that carries a series identity beside its label.
 * Identity lives in the mark, never in the text — a series colour used as text
 * colour is unreadable at 11px on glass.
 */
export function LegendSwatch({ color, label }: { color: string; label: string }) {
  return (
    <span className="flex items-center gap-1.5 text-[11px] whitespace-nowrap text-slate-300">
      <span
        aria-hidden
        className="size-2 shrink-0 rounded-full"
        style={{ backgroundColor: color }}
      />
      {label}
    </span>
  );
}

export function EmptyPlot({ children }: { children: React.ReactNode }) {
  return (
    <div className="flex flex-1 items-center justify-center py-10 text-center text-xs text-balance text-slate-500">
      {children}
    </div>
  );
}
