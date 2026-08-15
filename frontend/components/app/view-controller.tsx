'use client';

import { useCallback, useEffect, useRef, useState } from 'react';
import { useTheme } from 'next-themes';
import { AnimatePresence, motion } from 'motion/react';
import { useSessionContext } from '@livekit/components-react';
import type { AppConfig } from '@/app-config';
import { AgentSessionView_01 } from '@/components/agents-ui/blocks/agent-session-view-01';
import { AgentStatus } from '@/components/app/agent-status';
import {
  CallEndedView,
  ConnectingView,
  ErrorView,
  MicDeniedView,
} from '@/components/app/status-views';
import { WelcomeView } from '@/components/app/welcome-view';
import { isMicDeniedError, useMicPermission } from '@/hooks/useMicPermission';
import { UI } from '@/lib/strings';

/**
 * The five states the farmer can be in, and nothing else.
 *
 * The starter had two — connected or not — which meant the wait for the agent
 * looked identical to the welcome screen, and hanging up dumped you back to the
 * start with no acknowledgement that the call had happened at all.
 */
type View = 'ready' | 'connecting' | 'live' | 'ended' | 'mic-denied' | 'error';

const MotionWelcomeView = motion.create(WelcomeView);
const MotionSessionView = motion.create(AgentSessionView_01);

const VIEW_MOTION_PROPS = {
  variants: { visible: { opacity: 1 }, hidden: { opacity: 0 } },
  initial: 'hidden',
  animate: 'visible',
  exit: 'hidden',
  transition: { duration: 0.35, ease: 'linear' },
};

interface ViewControllerProps {
  appConfig: AppConfig;
}

export function ViewController({ appConfig }: ViewControllerProps) {
  const { isConnected, start } = useSessionContext();
  const { resolvedTheme } = useTheme();
  const { request: requestMic } = useMicPermission();

  const [view, setView] = useState<View>('ready');
  // Distinguishes "never started" from "the call is over", which is the
  // difference between the welcome screen and the goodbye screen.
  const hasConnected = useRef(false);

  const beginCall = useCallback(async () => {
    setView('connecting');
    try {
      // Ask for the microphone before joining. A denial caught here is a screen
      // we can render; a denial caught inside the room is a silent dead call.
      const granted = await requestMic();
      if (!granted) {
        setView('mic-denied');
        return;
      }
      await start();
    } catch (error) {
      setView(isMicDeniedError(error) ? 'mic-denied' : 'error');
    }
  }, [requestMic, start]);

  // The room is the source of truth for being live: it also drops us out when
  // the agent hangs up after silence, which no button press would tell us about.
  useEffect(() => {
    if (isConnected) {
      hasConnected.current = true;
      setView('live');
    } else if (hasConnected.current) {
      setView('ended');
    }
  }, [isConnected]);

  return (
    <>
      <AnimatePresence mode="wait">
        {view === 'ready' && (
          <MotionWelcomeView
            key="ready"
            {...VIEW_MOTION_PROPS}
            startButtonText={appConfig.startButtonText}
            onStartCall={beginCall}
          />
        )}

        {view === 'connecting' && (
          <motion.div key="connecting" {...VIEW_MOTION_PROPS}>
            <ConnectingView />
          </motion.div>
        )}

        {view === 'mic-denied' && (
          <motion.div key="mic-denied" {...VIEW_MOTION_PROPS}>
            <MicDeniedView onRetry={beginCall} />
          </motion.div>
        )}

        {view === 'error' && (
          <motion.div key="error" {...VIEW_MOTION_PROPS}>
            <ErrorView onRetry={beginCall} />
          </motion.div>
        )}

        {view === 'ended' && (
          <motion.div key="ended" {...VIEW_MOTION_PROPS}>
            <CallEndedView onRestart={beginCall} />
          </motion.div>
        )}

        {view === 'live' && (
          <MotionSessionView
            key="live"
            {...VIEW_MOTION_PROPS}
            preConnectMessage={UI.transcript.empty}
            // Open from the first second: seeing the words as well as hearing
            // them helps in a noisy field, and helps anyone who reads slowly.
            defaultChatOpen
            supportsChatInput={appConfig.supportsChatInput}
            supportsVideoInput={appConfig.supportsVideoInput}
            supportsScreenShare={appConfig.supportsScreenShare}
            isPreConnectBufferEnabled={appConfig.isPreConnectBufferEnabled}
            audioVisualizerType={appConfig.audioVisualizerType}
            audioVisualizerColor={
              resolvedTheme === 'dark'
                ? appConfig.audioVisualizerColorDark
                : appConfig.audioVisualizerColor
            }
            audioVisualizerColorShift={appConfig.audioVisualizerColorShift}
            audioVisualizerBarCount={appConfig.audioVisualizerBarCount}
            audioVisualizerGridRowCount={appConfig.audioVisualizerGridRowCount}
            audioVisualizerGridColumnCount={appConfig.audioVisualizerGridColumnCount}
            audioVisualizerRadialBarCount={appConfig.audioVisualizerRadialBarCount}
            audioVisualizerRadialRadius={appConfig.audioVisualizerRadialRadius}
            audioVisualizerWaveLineWidth={appConfig.audioVisualizerWaveLineWidth}
            className="fixed inset-0"
          />
        )}
      </AnimatePresence>

      {/* Who is talking, pinned above the session UI so it is never scrolled away. */}
      {view === 'live' && (
        <div className="pointer-events-none fixed inset-x-0 top-4 z-[60] flex justify-center px-4">
          <AgentStatus />
        </div>
      )}
    </>
  );
}
