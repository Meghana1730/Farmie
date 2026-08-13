import fs from 'fs';
import path from 'path';

/**
 * Locate a file the Python agent writes into its log directory.
 *
 * The two run from different working directories — `pnpm dev` from `frontend/`,
 * the agent from `backend/` — so the path is resolved rather than configured.
 * `FARMIE_LOG_DIR` is the same variable the backend reads, so setting it once
 * points both halves at the same place in a deployment.
 */
export function resolveFarmLogFile(filename: string): string {
  if (process.env.FARMIE_LOG_DIR) {
    return path.join(process.env.FARMIE_LOG_DIR, filename);
  }

  const candidates = [
    path.join(process.cwd(), '..', 'backend', 'farm_log', filename),
    path.join(process.cwd(), 'farm_log', filename),
  ];

  return candidates.find((candidate) => fs.existsSync(candidate)) ?? candidates[0];
}

/** Read and parse a farm-log JSON file, or `null` if the agent has not written one yet. */
export function readFarmLogJson<T>(filename: string): T | null {
  const filePath = resolveFarmLogFile(filename);
  if (!fs.existsSync(filePath)) {
    return null;
  }
  const contents = fs.readFileSync(filePath, 'utf-8').trim();
  if (!contents) {
    return null;
  }
  return JSON.parse(contents) as T;
}
