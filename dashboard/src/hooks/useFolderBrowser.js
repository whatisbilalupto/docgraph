import { useRef, useState } from "react";
import { apiGet } from "../api.js";

/**
 * Manage backend-driven local folder browser modal state and stale-request cancellation.
 */
export function useFolderBrowser(onError) {
  const [browseOpen, setBrowseOpen] = useState(false);
  const [browseLoading, setBrowseLoading] = useState(false);
  const [browseData, setBrowseData] = useState(null);
  const [highlightedFolder, setHighlightedFolder] = useState("");
  const browseReqIdRef = useRef(0);

  const loadBrowse = async (targetPath = "") => {
    const reqId = ++browseReqIdRef.current;
    setBrowseLoading(true);
    try {
      const startPath = String(targetPath ?? "").trim();
      const data = await apiGet(
        "/onboarding/browse",
        startPath ? { path: startPath } : {}
      );
      if (reqId !== browseReqIdRef.current) return;
      setBrowseData(data);
      setHighlightedFolder("");
      setBrowseOpen(true);
    } catch (err) {
      if (reqId !== browseReqIdRef.current) return;
      if (onError) {
        onError(err?.message || "Failed to browse local folders.");
      }
    } finally {
      if (reqId === browseReqIdRef.current) {
        setBrowseLoading(false);
      }
    }
  };

  const closePickerModal = () => {
    browseReqIdRef.current += 1;
    setBrowseLoading(false);
    setBrowseOpen(false);
    setHighlightedFolder("");
  };

  const closeModalOnConnect = () => {
    setBrowseOpen(false);
    setHighlightedFolder("");
  };

  const activeModalFolder = highlightedFolder || browseData?.current_path || "";

  return {
    browseOpen,
    browseLoading,
    browseData,
    highlightedFolder,
    setHighlightedFolder,
    activeModalFolder,
    loadBrowse,
    closePickerModal,
    closeModalOnConnect,
  };
}
