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
      return false;
    },
  });
}

export function isTerminalStatus(status: string | undefined): boolean {
  return !!status && TERMINAL_STATUSES.has(status);
}
