'use client';

import { motion } from 'motion/react';
import { useAgent, useLocalParticipant, useSessionContext } from '@livekit/components-react';
import { cn } from '@/lib/shadcn/utils';
import { UI } from '@/lib/strings';

/**
 * Who is talking, in words, at all times.
 *
 * A waveform alone tells you *something* is happening but not whose turn it is,
 * and it tells a farmer glancing at a phone in bright sunlight almost nothing.
 * The label says it outright, and the dot gives the same information a second
 * way for anyone who cannot read it quickly.
 */

type Tone = 'listening' | 'speaking' | 'thinking' | 'waiting';

const TONE_STYLES: Record<Tone, { pill: string; dot: string }> = {
  // Green while it is the farmer's turn — the state they can act on.
  listening: {
    pill: 'bg-green-50 text-green-900 border-green-200 dark:bg-green-950/60 dark:text-green-100 dark:border-green-900',
    dot: 'bg-green-600 dark:bg-green-400',
  },
  // Amber while Farmie holds the floor.
  speaking: {
    pill: 'bg-amber-50 text-amber-900 border-amber-200 dark:bg-amber-950/60 dark:text-amber-100 dark:border-amber-900',
    dot: 'bg-amber-600 dark:bg-amber-400',
  },
  thinking: {
    pill: 'bg-muted text-foreground border-border',
    dot: 'bg-muted-foreground',
  },
  waiting: {
    pill: 'bg-muted text-muted-foreground border-border',
    dot: 'bg-muted-foreground',
  },
};

function describe(agentState: string, isMicEnabled: boolean, isReconnecting: boolean) {
  if (isReconnecting) return { label: UI.status.reconnecting, tone: 'waiting' as Tone };

  switch (agentState) {
    case 'speaking':
      return { label: UI.status.speaking, tone: 'speaking' as Tone };
    case 'thinking':
      return { label: UI.status.thinking, tone: 'thinking' as Tone };
    case 'listening':
      // The mic being off is the one thing more urgent than the agent's turn:
      // the farmer can talk all they like and nothing will be heard.
      return isMicEnabled
        ? { label: UI.status.listening, tone: 'listening' as Tone }
        : { label: UI.status.micOff, tone: 'waiting' as Tone };
    case 'connecting':
    case 'pre-connect-buffering':
      return { label: UI.status.connecting, tone: 'waiting' as Tone };
    case 'initializing':
      return { label: UI.status.warmingUp, tone: 'waiting' as Tone };
    default:
      return { label: UI.status.warmingUp, tone: 'waiting' as Tone };
  }
}

interface AgentStatusProps {
  className?: string;
}

export function AgentStatus({ className }: AgentStatusProps) {
  const { state } = useAgent();
  const session = useSessionContext();

  // Read through the hook, not off the room object: the raw property does not
  // re-render when the farmer mutes, so "माइक बंद है" would never appear.
  const { isMicrophoneEnabled } = useLocalParticipant();
  const isReconnecting = String(session.connectionState).toLowerCase().includes('reconnect');

  const { label, tone } = describe(state, isMicrophoneEnabled, isReconnecting);
  const styles = TONE_STYLES[tone];
  const isActive = tone === 'listening' || tone === 'speaking' || tone === 'thinking';

  return (
    <div
      // Announced to screen readers as it changes, not just drawn.
      role="status"
      aria-live="polite"
      className={cn(
        'pointer-events-none flex items-center gap-2 rounded-full border px-4 py-2',
        'text-sm font-medium shadow-sm backdrop-blur-sm transition-colors duration-300',
        styles.pill,
        className
      )}
    >
      <motion.span
        aria-hidden
        className={cn('size-2.5 shrink-0 rounded-full', styles.dot)}
        animate={isActive ? { opacity: [1, 0.35, 1], scale: [1, 0.85, 1] } : { opacity: 1 }}
        transition={
          isActive ? { duration: 1.2, repeat: Infinity, ease: 'easeInOut' } : { duration: 0.2 }
        }
      />
      <span>{label}</span>
    </div>
  );
}
