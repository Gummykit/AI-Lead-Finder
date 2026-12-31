import { useQuery } from "@tanstack/react-query";
import { api } from "../api/client";
import type { MissionRun } from "../api/types";

const TERMINAL_STATUSES = new Set(["completed", "failed"]);

export function useMissionRun(runId: string | undefined) {
  return useQuery({
    queryKey: ["mission-run", runId],
    queryFn: () => api.get<MissionRun>(`/mission-runs/${runId}`),
    enabled: !!runId,
    refetchInterval: (query) => {
      const data = query.state.data as MissionRun | undefined;
      if (!data || !TERMINAL_STATUSES.has(data.status)) return 2000;
      return isFindingContacts(data) ? 4000 : false;
    },
  });
}

/** True while contact emails are being looked up after a search. A lookup
 *  that has claimed to be running for 20 minutes was cut off, not slow. */
export function isFindingContacts(run: MissionRun | undefined): boolean {
  const info = run?.stats.contact_search;
  if (!info || info.state !== "running") return false;
  return Date.now() - new Date(info.started_at).getTime() < 20 * 60 * 1000;
}

export function isTerminalStatus(status: string | undefined): boolean {
  return !!status && TERMINAL_STATUSES.has(status);
}
