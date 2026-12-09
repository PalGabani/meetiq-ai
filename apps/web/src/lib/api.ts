const API_BASE = (process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000").replace(/\/$/, "");

export class ApiError extends Error {
  constructor(message: string, readonly status: number) {
    super(message);
    this.name = "ApiError";
  }
}

export type Meeting = {
  id: string;
  workspace_id: string;
  title: string;
  meeting_at: string | null;
  status: string;
  created_at: string;
};

export type Job = {
  id: string;
  meeting_id: string;
  status: string;
  stage: string;
  attempts: number;
  error_code: string | null;
};
export type QueueResponse = { job_id: string; status: string; stage: string };

export type Segment = {
  id: string;
  ordinal: number;
  start_ms: number;
  end_ms: number;
  speaker_label: string | null;
  text: string;
};

export type Action = {
  id: string;
  meeting_id: string;
  text: string;
  owner: string | null;
  due_date: string | null;
  priority: string | null;
  status: string;
};

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers);
  const token = typeof window !== "undefined" ? sessionStorage.getItem("meetiq-access-token") : null;
  if (token) headers.set("Authorization", `Bearer ${token}`);
  const response = await fetch(`${API_BASE}${path}`, { ...init, headers });
  if (!response.ok) {
    let message = `Request failed (${response.status})`;
    try {
      const error = await response.json() as { message?: string };
      message = error.message ?? message;
    } catch {
      message = response.statusText || message;
    }
    if (response.status === 401 && typeof window !== "undefined") {
      sessionStorage.removeItem("meetiq-access-token");
    }
    throw new ApiError(message, response.status);
  }
  if (response.status === 204) return undefined as T;
  return response.json() as Promise<T>;
}

export function login(email: string, password: string) {
  return request<{ access_token: string }>("/api/v1/auth/login", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ email, password }),
  });
}

export function register(values: { email: string; password: string; name: string; workspace_name: string }) {
  return request<{ access_token: string }>("/api/v1/auth/register", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(values),
  });
}

export function me() {
  return request<{ id: string; email: string; name: string }>("/api/v1/auth/me");
}

export function workspaces() {
  return request<{ items: { id: string; name: string; role: string }[] }>("/api/v1/workspaces");
}

export function meetings(workspaceId: string) {
  return request<{ items: Meeting[] }>(`/api/v1/workspaces/${workspaceId}/meetings`);
}

export function meetingDetail(meetingId: string) {
  return request<Meeting>(`/api/v1/meetings/${meetingId}`);
}

export function createMeeting(workspaceId: string, title: string, meetingAt: string | null) {
  return request<Meeting>(`/api/v1/workspaces/${workspaceId}/meetings`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ title, meeting_at: meetingAt }),
  });
}

export function beginUpload(
  meetingId: string,
  file: File,
  onProgress: (percentage: number) => void,
) {
  const xhr = new XMLHttpRequest();
  const promise = new Promise<void>((resolve, reject) => {
    xhr.open("POST", `${API_BASE}/api/v1/meetings/${meetingId}/upload`);
    const token = sessionStorage.getItem("meetiq-access-token");
    if (token) xhr.setRequestHeader("Authorization", `Bearer ${token}`);
    xhr.upload.onprogress = (event) => {
      if (event.lengthComputable) onProgress(Math.round((event.loaded / event.total) * 100));
    };
    xhr.onload = () => {
      if (xhr.status >= 200 && xhr.status < 300) {
        resolve();
        return;
      }
      if (xhr.status === 401) sessionStorage.removeItem("meetiq-access-token");
      try {
        const error = JSON.parse(xhr.responseText) as { message?: string };
        reject(new ApiError(error.message ?? `Upload failed (${xhr.status})`, xhr.status));
      } catch {
        reject(new ApiError(xhr.statusText || `Upload failed (${xhr.status})`, xhr.status));
      }
    };
    xhr.onerror = () => reject(new ApiError("Upload could not reach the server", 0));
    xhr.onabort = () => reject(new DOMException("Upload cancelled", "AbortError"));
    const body = new FormData();
    body.append("file", file);
    body.append("consent_confirmed", "true");
    xhr.send(body);
  });
  return { xhr, promise };
}

export function processMeeting(meetingId: string) {
  return request<QueueResponse>(`/api/v1/meetings/${meetingId}/process`, { method: "POST" });
}

export function latestJob(meetingId: string) {
  return request<Job>(`/api/v1/meetings/${meetingId}/job`);
}

export function retryJob(jobId: string) {
  return request<QueueResponse>(`/api/v1/jobs/${jobId}/retry`, { method: "POST" });
}

export function transcript(meetingId: string) {
  return request<{ status: string; revision: number; segments: Segment[] }>(`/api/v1/meetings/${meetingId}/transcript`);
}

export function updateTranscript(
  meetingId: string,
  baseRevision: number,
  edits: { id: string; text?: string; speaker_label?: string | null }[],
) {
  return request<{ revision: number }>(`/api/v1/meetings/${meetingId}/transcript`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ base_revision: baseRevision, edits }),
  });
}

export function transcriptRevisions(meetingId: string) {
  return request<{
    items: {
      version: number;
      edited_by: string | null;
      created_at: string;
      segments: Segment[];
    }[];
  }>(`/api/v1/meetings/${meetingId}/transcript/revisions`);
}

export function insights(meetingId: string) {
  return request<{
    status: string;
    insights_stale: boolean;
    provider: string;
    summary: string;
    topics: string[];
    decisions: { text: string; evidence_segment_ids: string[] }[];
    actions: { text: string; evidence_segment_ids: string[]; owner: string | null; due_date: string | null }[];
    risks: { text: string; evidence_segment_ids: string[] }[];
    open_questions: { text: string; evidence_segment_ids: string[] }[];
  }>(`/api/v1/meetings/${meetingId}/insights`);
}

export function audioUrl(meetingId: string) {
  return request<{ url: string; expires_in: number }>(`/api/v1/meetings/${meetingId}/audio`);
}

export function actions(workspaceId: string) {
  return request<{ items: Action[] }>(`/api/v1/workspaces/${workspaceId}/actions`);
}

export function updateAction(actionId: string, status: string) {
  return request<Action>(`/api/v1/actions/${actionId}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ status }),
  });
}

export function search(workspaceId: string, query: string) {
  return request<{
    items: { meeting_id: string; title: string; excerpt: string; segment_id: string; start_ms: number }[];
  }>(`/api/v1/workspaces/${workspaceId}/search?q=${encodeURIComponent(query)}`);
}

export function deleteMeeting(meetingId: string) {
  return request<void>(`/api/v1/meetings/${meetingId}`, { method: "DELETE" });
}
