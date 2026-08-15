import { SproutMark } from '@/components/app/sprout-mark';
import { Button } from '@/components/ui/button';
import { UI } from '@/lib/strings';

interface WelcomeViewProps {
  startButtonText: string;
  onStartCall: () => void;
}

/** Ready — one obvious button, and examples so the first question is easy. */
export const WelcomeView = ({
  startButtonText,
  onStartCall,
  ref,
}: React.ComponentProps<'div'> & WelcomeViewProps) => {
  return (
    <div ref={ref}>
      <section className="bg-background flex flex-col items-center justify-center px-5 text-center">
        <SproutMark className="mb-4 size-16 text-green-600 dark:text-green-400" />

        <h1 className="text-foreground text-2xl font-semibold">फार्मी</h1>
        <p className="text-foreground max-w-prose pt-2 leading-6 font-medium">{UI.ready.tagline}</p>

        <ul className="mt-5 flex max-w-md flex-wrap items-center justify-center gap-2">
          {UI.ready.examples.map((example) => (
            <li
              key={example}
              className="border-border text-muted-foreground rounded-full border px-3 py-1 text-xs"
            >
              {example}
            </li>
          ))}
        </ul>

        <div className="mt-7 flex flex-col items-center gap-3">
          {/* Big and round: this is pressed with a thumb, often outdoors. */}
          <Button
            size="lg"
            onClick={onStartCall}
            className="h-14 w-72 max-w-full rounded-full text-base font-semibold"
          >
            {startButtonText}
          </Button>

          {/* For anyone reviewing the build rather than using it. */}
          <div className="flex flex-wrap items-center justify-center gap-x-4 gap-y-1">
            <a
              href="/escalations"
              className="flex items-center gap-1 text-xs font-medium text-emerald-600 hover:underline dark:text-emerald-400"
            >
              📋 human escalation dashboard →
            </a>
            <a
              href="/analytics"
              className="flex items-center gap-1 text-xs font-medium text-emerald-600 hover:underline dark:text-emerald-400"
            >
              📊 call analytics dashboard →
            </a>
          </div>
        </div>

        <p className="text-muted-foreground mt-3 text-xs">{UI.ready.micNote}</p>
      </section>

      <div className="fixed inset-x-0 bottom-5 flex items-center justify-center px-5">
        <p className="text-muted-foreground max-w-prose text-center text-xs leading-5 text-pretty">
          {UI.disclaimer}
        </p>
      </div>
    </div>
  );
};
