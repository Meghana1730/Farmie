'use client';

import { useCallback, useEffect, useState } from 'react';

/**
 * Microphone permission, tracked well enough to explain it to the farmer.
 *
 * A voice app that silently does nothing when the mic is blocked is the worst
 * possible failure: the caller assumes the app is broken, not that their
 * browser refused. So the denial is detected and surfaced rather than thrown
 * into the console.
 *
 * Two paths lead here, and both matter:
 *   - the browser already remembers a denial from a previous visit, which the
 *     Permissions API reports without prompting;
 *   - the farmer presses "block" on the prompt, which surfaces as a
 *     NotAllowedError when the track is requested.
 */
export type MicPermission = 'unknown' | 'prompt' | 'granted' | 'denied';

const DENIED_ERRORS = ['NotAllowedError', 'PermissionDeniedError', 'SecurityError'];

/** True when this error means the user (or their browser) refused the mic. */
export function isMicDeniedError(error: unknown): boolean {
  if (!error) return false;
  const name = (error as { name?: string }).name ?? '';
  const message = String((error as { message?: string }).message ?? error);
  return DENIED_ERRORS.includes(name) || /permission|denied|not ?allowed/i.test(message);
}

export function useMicPermission() {
  const [permission, setPermission] = useState<MicPermission>('unknown');

  // Firefox and Safari have shipped `permissions.query({name:'microphone'})`
  // inconsistently, so every step here is optional and failure just leaves the
  // state as 'unknown' — which behaves exactly like a first-time visitor.
  useEffect(() => {
    let status: PermissionStatus | null = null;
    let cancelled = false;

    const onChange = () => {
      if (status && !cancelled) {
        setPermission(status.state as MicPermission);
      }
    };

    (async () => {
      try {
        status = await navigator.permissions.query({
          name: 'microphone' as PermissionName,
        });
        if (cancelled) return;
        setPermission(status.state as MicPermission);
        status.addEventListener('change', onChange);
      } catch {
        // No Permissions API for microphone. The prompt still works.
      }
    })();

    return () => {
      cancelled = true;
      status?.removeEventListener('change', onChange);
    };
  }, []);

  /**
   * Ask for the microphone up front, before joining the room.
   *
   * Doing it here rather than letting the room request it means a denial is a
   * plain boolean we can render, instead of a connection that half-starts and
   * then dies with nothing on screen.
   */
  const request = useCallback(async (): Promise<boolean> => {
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      // We only wanted the permission; the room opens its own track.
      stream.getTracks().forEach((track) => track.stop());
      setPermission('granted');
      return true;
    } catch (error) {
      if (isMicDeniedError(error)) {
        setPermission('denied');
        return false;
      }
      // A missing or busy device is not a permission problem; let the caller
      // treat it as a general failure.
      throw error;
    }
  }, []);

  return { permission, request, setPermission };
}
