import { useCallback, useEffect, useState } from "react";
import { apiGet } from "../api.js";

/**
 * Manage workspace onboarding status and the synced local folder path.
 */
export function useOnboardingStatus(onError) {
  const [status, setStatus] = useState(null);
  const [selectedFolder, setSelectedFolder] = useState("");

  const refreshStatus = useCallback(async () => {
    const updated = await apiGet("/onboarding/status").catch(() => null);
    if (updated) setStatus(updated);
    return updated;
  }, []);

  useEffect(() => {
    apiGet("/onboarding/status")
      .then((res) => {
        setStatus(res);
        if (res?.repo_path) {
          setSelectedFolder((prev) => prev || res.repo_path);
        }
      })
      .catch((err) => {
        if (onError) {
          onError(err?.message || "Failed to load workspace onboarding status.");
        }
      });
  }, []);

  return {
    status,
    setStatus,
    selectedFolder,
    setSelectedFolder,
    refreshStatus,
  };
}
