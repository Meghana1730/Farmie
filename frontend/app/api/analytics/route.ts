import { NextResponse } from 'next/server';
import { readFarmLogJson } from '@/lib/farm-log';

/**
 * Call analytics for the dashboard.
 *
 * The numbers are computed by the agent in SQLite and projected to
 * `farm_log/call_analytics.json` every time a call ends — see
 * `backend/src/farm/analytics.py`. This route only reads that projection, so
 * there is nothing here that could invent a figure the database disagrees with.
 */

export const revalidate = 0;
export const dynamic = 'force-dynamic';

/**
 * Shown until the agent has written its first snapshot. It restates
 * `analytics.SUCCESS_DEFINITION`, because the definition is what a reader
 * arriving at an empty dashboard most needs — and an empty dashboard is
 * exactly when the backend has not yet said it. Once a call has been placed,
 * the backend's copy is the one on screen; keep the two in step.
 */
const SUCCESS_DEFINITION =
  'A call succeeds when the farmer gets the answer they rang for — a tool ' +
  'returned real advice (weather, spray window, irrigation, diagnosis, ' +
  'fertiliser, sowing calendar, mandi price, scheme or farm diary), or a ' +
  'human-help ticket was raised with their consent.';

const EMPTY_SNAPSHOT = {
  generated_at: null,
  success_definition: SUCCESS_DEFINITION,
  failure_labels: {},
  totals: {
    total_calls: 0,
    successful_calls: 0,
    failed_calls: 0,
    success_rate: 0,
    browser_calls: 0,
    sip_calls: 0,
    escalations: 0,
    unique_callers: 0,
    avg_duration_seconds: 0,
    avg_response_ms: null,
  },
  failures: [],
  topics: [],
  daily: [],
  calls: [],
};

export async function GET() {
  try {
    const snapshot = readFarmLogJson<typeof EMPTY_SNAPSHOT>('call_analytics.json');
    if (!snapshot) {
      // No calls yet is not an error — it is a dashboard reading zero, which is
      // the honest thing to show before the first call is placed.
      return NextResponse.json({ ...EMPTY_SNAPSHOT, waiting: true });
    }
    return NextResponse.json(snapshot, { headers: { 'Cache-Control': 'no-store' } });
  } catch (error) {
    console.error('Failed to read call analytics:', error);
    return NextResponse.json(
      { ...EMPTY_SNAPSHOT, error: 'Failed to read call analytics' },
      { status: 500 }
    );
  }
}
