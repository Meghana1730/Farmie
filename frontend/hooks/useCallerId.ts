'use client';

import { useEffect, useState } from 'react';

/**
 * A caller id that is the same person tomorrow.
 *
 * The starter mints a fresh random identity per visit, which is right for a
 * room key and useless as a person key — every call would arrive as a stranger.
 * On a real phone line the identity is the number they rang from; in a browser
 * the closest honest equivalent is an id kept on their own device.
 *
 * Deliberately not a fingerprint and not tied to any account: it is a random
 * value the farmer's own browser holds, which they can clear at any time, and
 * which the agent's "forget me" tool wipes from the server side.
 */
const STORAGE_KEY = 'farmie.caller_id';

function readOrCreate(): string | undefined {
  try {
    const existing = window.localStorage.getItem(STORAGE_KEY);
    if (existing) return existing;

    const fresh = `farmer_${crypto.randomUUID()}`;
    window.localStorage.setItem(STORAGE_KEY, fresh);
    return fresh;
  } catch {
    // Private browsing, or storage disabled. Returning nothing is the correct
    // outcome: the backend then treats the call as anonymous and remembers
    // nothing, rather than guessing at who this might be.
    return undefined;
  }
}

export function useCallerId(): string | undefined {
  // Undefined through the server render — localStorage does not exist there,
  // and a value invented on the server would differ on every request.
  const [callerId, setCallerId] = useState<string | undefined>(undefined);

  useEffect(() => {
    setCallerId(readOrCreate());
  }, []);

  return callerId;
}

/** Drop the local half of the identity, so the next call starts as a stranger. */
export function clearCallerId(): void {
  try {
    window.localStorage.removeItem(STORAGE_KEY);
  } catch {
    // Nothing to clear if we could never write it.
  }
}
