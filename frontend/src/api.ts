const API_BASE = import.meta.env.VITE_API_BASE ?? "/api";

export type Project = {
  id: string;
  name: string;
  slug: string;
  description: string | null;
  role: Member["role"];
  created_at: string;
};

export type Environment = {
  id: string;
  name: string;
  slug: string;
  created_at: string;
};

export type Secret = {
  key: string;
  value: string;
  version: number;
  updated_at: string;
};

export type SecretRevision = {
  version: number;
  action: "create" | "update" | "delete";
  value: string | null;
  actor_email: string;
  commit_id: string;
  message: string;
  created_at: string;
};

export type Commit = {
  id: string;
  environment: string;
  actor_email: string;
  message: string;
  created_at: string;
  changed_keys: string[];
};

export type Member = {
  user_id: string;
  email: string;
  role: "owner" | "admin" | "developer" | "viewer" | "guest";
};

export type User = {
  id: string;
  email: string;
  username: string | null;
  first_name: string | null;
  last_name: string | null;
};

export class ApiError extends Error {
  constructor(
    message: string,
    public status: number,
  ) {
    super(message);
  }
}

function formatErrorDetail(detail: unknown, fallback: string) {
  if (typeof detail === "string") {
    return detail;
  }
  if (Array.isArray(detail)) {
    return detail
      .map((item) => {
        if (!item || typeof item !== "object") {
          return fallback;
        }
        const record = item as { loc?: unknown[]; msg?: string };
        const field = Array.isArray(record.loc) ? record.loc.at(-1) : null;
        return `${field ? `${field}: ` : ""}${record.msg ?? fallback}`;
      })
      .join("; ");
  }
  return fallback;
}

async function api<T>(path: string, token: string | null, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers);
  headers.set("Content-Type", "application/json");
  if (token) {
    headers.set("Authorization", `Bearer ${token}`);
  }

  const response = await fetch(`${API_BASE}${path}`, { ...init, headers });
  if (!response.ok) {
    let message = response.statusText;
    try {
      const body = await response.json();
      message = formatErrorDetail(body.detail, message);
    } catch {
      // Keep the HTTP status text.
    }
    throw new ApiError(message, response.status);
  }

  if (response.status === 204) {
    return undefined as T;
  }

  return response.json() as Promise<T>;
}

export const client = {
  register: (email: string, password: string) =>
    api<{ id: string; email: string }>("/auth/register", null, {
      method: "POST",
      body: JSON.stringify({ email, password }),
    }),
  login: (email: string, password: string) =>
    api<{ access_token: string }>("/auth/login", null, {
      method: "POST",
      body: JSON.stringify({ email, password }),
    }),
  me: (token: string) => api<User>("/auth/me", token),
  updateEmail: (token: string, body: { email: string; password: string }) =>
    api<User>("/auth/me/email", token, {
      method: "PATCH",
      body: JSON.stringify(body),
    }),
  updateProfile: (
    token: string,
    body: { username: string | null; first_name: string | null; last_name: string | null },
  ) =>
    api<User>("/auth/me/profile", token, {
      method: "PATCH",
      body: JSON.stringify(body),
    }),
  updatePassword: (
    token: string,
    body: { current_password: string; new_password: string },
  ) =>
    api<void>("/auth/me/password", token, {
      method: "PATCH",
      body: JSON.stringify(body),
    }),
  projects: (token: string) => api<Project[]>("/projects", token),
  createProject: (token: string, body: { name: string; slug: string; description?: string }) =>
    api<Project>("/projects", token, { method: "POST", body: JSON.stringify(body) }),
  environments: (token: string, project: string) =>
    api<Environment[]>(`/projects/${project}/environments`, token),
  createEnvironment: (token: string, project: string, body: { name: string; slug: string }) =>
    api<Environment>(`/projects/${project}/environments`, token, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  secrets: (token: string, project: string, env: string) =>
    api<Secret[]>(`/projects/${project}/environments/${env}/secrets`, token),
  writeSecret: (
    token: string,
    project: string,
    env: string,
    body: { key: string; value: string; message?: string },
  ) =>
    api<Secret>(`/projects/${project}/environments/${env}/secrets`, token, {
      method: "PUT",
      body: JSON.stringify(body),
    }),
  bulkWriteSecrets: (
    token: string,
    project: string,
    env: string,
    body: { secrets: Array<{ key: string; value: string }>; message?: string },
  ) =>
    api<Secret[]>(`/projects/${project}/environments/${env}/secrets/bulk`, token, {
      method: "PUT",
      body: JSON.stringify(body),
    }),
  deleteSecret: (token: string, project: string, env: string, key: string) =>
    api<void>(`/projects/${project}/environments/${env}/secrets/${key}`, token, {
      method: "DELETE",
    }),
  history: (token: string, project: string, env: string, key: string) =>
    api<SecretRevision[]>(
      `/projects/${project}/environments/${env}/secrets/${encodeURIComponent(key)}/history`,
      token,
    ),
  commits: (token: string, project: string, env?: string) =>
    api<Commit[]>(`/projects/${project}/commits${env ? `?env=${env}` : ""}`, token),
  members: (token: string, project: string) => api<Member[]>(`/projects/${project}/members`, token),
  upsertMember: (token: string, project: string, body: { email: string; role: Member["role"] }) =>
    api<Member>(`/projects/${project}/members`, token, {
      method: "PUT",
      body: JSON.stringify(body),
    }),
  removeMember: (token: string, project: string, body: { user_id: string; email: string }) =>
    api<{ user_id: string; email: string }>(`/projects/${project}/members`, token, {
      method: "DELETE",
      body: JSON.stringify(body),
    }),
};
