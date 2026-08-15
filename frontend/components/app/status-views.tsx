'use client';

import { motion } from 'motion/react';
import { SproutMark } from '@/components/app/sprout-mark';
import { Button } from '@/components/ui/button';
import { UI } from '@/lib/strings';

/**
 * The screens between "not started" and "talking": connecting, call ended,
 * microphone blocked, and a general failure.
 *
 * Each one answers the same two questions in the farmer's language — what
 * happened, and what do I press now. A spinner with no words, or a dead screen
 * after the call drops, both read as "this app is broken".
 */

function Shell({ children }: { children: React.ReactNode }) {
  return (
    <motion.section
      initial={{ opacity: 0, y: 8 }}
      animate={{ opacity: 1, y: 0 }}
      exit={{ opacity: 0 }}
      transition={{ duration: 0.25, ease: 'easeOut' }}
      className="mx-auto flex w-full max-w-md flex-col items-center px-6 text-center"
    >
      {children}
    </motion.section>
  );
}

/** Connecting — the agent is being dispatched into the room. */
export function ConnectingView() {
  return (
    <Shell>
      <motion.div
        animate={{ scale: [1, 1.08, 1], opacity: [0.7, 1, 0.7] }}
        transition={{ duration: 1.6, repeat: Infinity, ease: 'easeInOut' }}
      >
        <SproutMark className="mb-5 size-16 text-green-600 dark:text-green-400" />
      </motion.div>

      <h1 className="text-foreground text-xl font-semibold">{UI.connecting.title}</h1>
      <p className="text-muted-foreground mt-2 leading-6">{UI.connecting.body}</p>

      <div className="mt-6 flex items-center gap-1.5" aria-hidden>
        {[0, 1, 2].map((i) => (
          <motion.span
            key={i}
            className="size-2 rounded-full bg-green-600 dark:bg-green-400"
            animate={{ opacity: [0.25, 1, 0.25] }}
            transition={{ duration: 1.2, repeat: Infinity, delay: i * 0.18 }}
          />
        ))}
      </div>

      <p className="text-muted-foreground mt-4 text-xs">{UI.connecting.hint}</p>
    </Shell>
  );
}

/** Call ended — always with the way back in. */
export function CallEndedView({ onRestart }: { onRestart: () => void }) {
  return (
    <Shell>
      <SproutMark className="text-muted-foreground mb-5 size-14" />

      <h1 className="text-foreground text-xl font-semibold">{UI.ended.title}</h1>
      <p className="text-muted-foreground mt-2 leading-6">{UI.ended.body}</p>

      <Button
        size="lg"
        onClick={onRestart}
        autoFocus
        className="mt-7 w-64 rounded-full text-base font-semibold"
      >
        {UI.ended.again}
      </Button>
    </Shell>
  );
}

/** Microphone blocked — what happened, then how to undo it. */
export function MicDeniedView({ onRetry }: { onRetry: () => void }) {
  return (
    <Shell>
      <MicOffMark className="mb-5 size-14 text-red-600 dark:text-red-400" />

      <h1 className="text-foreground text-xl font-semibold">{UI.micDenied.title}</h1>
      <p className="text-muted-foreground mt-2 leading-6">{UI.micDenied.body}</p>

      <div className="border-border bg-muted/50 mt-5 w-full rounded-xl border p-4 text-left">
        <p className="text-foreground text-sm font-semibold">{UI.micDenied.howToTitle}</p>
        <ol className="text-muted-foreground mt-2 space-y-1.5 text-sm">
          {UI.micDenied.steps.map((step, i) => (
            <li key={step} className="flex gap-2">
              <span className="text-foreground font-semibold">{i + 1}.</span>
              <span>{step}</span>
            </li>
          ))}
        </ol>
      </div>

      <Button
        size="lg"
        onClick={onRetry}
        className="mt-6 w-64 rounded-full text-base font-semibold"
      >
        {UI.micDenied.retry}
      </Button>
    </Shell>
  );
}

/** Anything else that stopped the call from starting. */
export function ErrorView({ onRetry }: { onRetry: () => void }) {
  return (
    <Shell>
      <h1 className="text-foreground text-xl font-semibold">{UI.error.title}</h1>
      <p className="text-muted-foreground mt-2 leading-6">{UI.error.body}</p>
      <Button
        size="lg"
        onClick={onRetry}
        className="mt-6 w-64 rounded-full text-base font-semibold"
      >
        {UI.error.retry}
      </Button>
    </Shell>
  );
}

function MicOffMark({ className }: { className?: string }) {
  return (
    <svg
      viewBox="0 0 24 24"
      fill="none"
      xmlns="http://www.w3.org/2000/svg"
      className={className}
      aria-hidden
    >
      <path
        d="M12 15a3 3 0 0 0 3-3V6a3 3 0 0 0-6 0v6a3 3 0 0 0 3 3Z"
        stroke="currentColor"
        strokeWidth="1.8"
        strokeLinecap="round"
      />
      <path
        d="M19 12a7 7 0 0 1-7 7m0 0a7 7 0 0 1-7-7m7 7v3"
        stroke="currentColor"
        strokeWidth="1.8"
        strokeLinecap="round"
      />
      <path d="M4 3l16 18" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" />
    </svg>
  );
}
