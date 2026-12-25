import { useCallback, useEffect, useRef, useState } from "react";
import { apiGet } from "../api.js";

/**
 * Manage workspace onboarding status and the synced local folder path.
 */
export function useOnboardingStatus(onError) {
  const [status, setStatus] = useState(null);
  const [selectedFolder, setSelectedFolder] = useState("");
  const initializedRef = useRef(false);

  const refreshStatus = useCallback(async () => {
    const updated = await apiGet("/onboarding/status").catch(() => null);
    if (updated) setStatus(updated);
    return updated;
  }, []);

  useEffect(() => {
    apiGet("/onboarding/status")
      .then((res) => {
        setStatus(res);
        if (!initializedRef.current && res?.repo_path) {
          initializedRef.current = true;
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
