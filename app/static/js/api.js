/**
 * Typed HTTP API client and Server-Sent Events (SSE) stream connector.
 */

export class ApiError extends Error {
  constructor(message, status = 500, details = null) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.details = details;
  }
}

async function requestJson(url, options = {}) {
  const headers = {
    Accept: "application/json",
    ...(options.body ? { "Content-Type": "application/json" } : {}),
    ...(options.headers || {}),
  };

  let response;
  try {
    response = await fetch(url, { ...options, headers });
  } catch (err) {
    throw new ApiError(
      "Unable to reach the local server. Verify the Python backend is still running.",
      0,
      String(err)
    );
  }

  let data = null;
  const contentType = response.headers.get("content-type") || "";
  if (contentType.includes("application/json")) {
    try {
      data = await response.json();
    } catch {
      data = null;
    }
  }

  if (!response.ok) {
    const message =
      (data && (data.message || data.detail)) ||
      `Request failed with status ${response.status}.`;
    throw new ApiError(message, response.status, data ? data.details : null);
  }

  return data;
}

export const api = {
  getHealth: () => requestJson("/api/health"),

  getSettings: () => requestJson("/api/settings"),

  updateSettings: (patch) =>
    requestJson("/api/settings", {
      method: "PUT",
      body: JSON.stringify(patch),
    }),

  uploadCookies: (content) =>
    requestJson("/api/cookies", {
      method: "POST",
      body: JSON.stringify({ content }),
    }),

  clearCookies: () =>
    requestJson("/api/cookies", {
      method: "DELETE",
    }),

  inspectUrl: (url) =>
    requestJson("/api/inspect", {
      method: "POST",
      body: JSON.stringify({ url }),
    }),

  listJobs: () => requestJson("/api/jobs"),

  createJobs: (payload) =>
    requestJson("/api/jobs", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  cancelJob: (jobId) =>
    requestJson(`/api/jobs/${encodeURIComponent(jobId)}/cancel`, {
      method: "POST",
    }),

  retryJob: (jobId) =>
    requestJson(`/api/jobs/${encodeURIComponent(jobId)}/retry`, {
      method: "POST",
    }),

  removeJob: (jobId) =>
    requestJson(`/api/jobs/${encodeURIComponent(jobId)}`, {
      method: "DELETE",
    }),

  clearFinishedJobs: () =>
    requestJson("/api/jobs/clear", {
      method: "POST",
    }),

  revealJob: (jobId) =>
    requestJson(`/api/jobs/${encodeURIComponent(jobId)}/reveal`, {
      method: "POST",
    }),

  browseDirectory: (path = null) => {
    const query = path ? `?path=${encodeURIComponent(path)}` : "";
    return requestJson(`/api/fs/browse${query}`);
  },

  createFolder: (parentPath, folderName) =>
    requestJson("/api/fs/mkdir", {
      method: "POST",
      body: JSON.stringify({
        parent_path: parentPath,
        folder_name: folderName,
      }),
    }),
};

/**
 * Subscribe to the backend SSE stream with automatic status callbacks.
 */
export function connectEventStream({ onEvent, onStatusChange }) {
  let source = null;
  let closedManually = false;

  function open() {
    if (closedManually) return;
    onStatusChange("connecting");
    source = new EventSource("/api/events");

    source.onopen = () => {
      onStatusChange("connected");
    };

    source.onmessage = (evt) => {
      if (!evt.data) return;
      try {
        const parsed = JSON.parse(evt.data);
        onEvent(parsed);
      } catch {
        // Ignore malformed frames
      }
    };

    source.onerror = () => {
      onStatusChange("reconnecting");
    };
  }

  open();

  return {
    close() {
      closedManually = true;
      if (source) {
        source.close();
      }
    },
  };
}
