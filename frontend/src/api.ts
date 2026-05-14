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
  repo_slug: string | null;
  created_at: string;
};

export type Repository = {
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
  short_id: string;
  environment: string;
  actor_email: string;
  message: string;
  created_at: string;
  changed_keys: string[];
};

export type CommitChange = {
  key: string;
  action: "create" | "update" | "delete";
  version: number;
  before_value: string | null;
  after_value: string | null;
};

export type CommitDetail = Commit & {
  changes: CommitChange[];
};

export type ImportPreviewRow = {
  key: string;
  status: "new" | "changed" | "unchanged";
  current_value: string | null;
  next_value: string;
};

export type ImportPreview = {
  rows: ImportPreviewRow[];
  new_count: number;
  changed_count: number;
  unchanged_count: number;
};

export type CompareRow = {
  key: string;
  status: "missing_source" | "missing_target" | "same" | "different";
  source_value: string | null;
  target_value: string | null;
  required: boolean;
};

export type EnvironmentCompare = {
  source: string;
  target: string;
  rows: CompareRow[];
  missing_required_source: string[];
  missing_required_target: string[];
};

export type EnvironmentSyncMode = "missing" | "changed" | "all";

export type Member = {
  user_id: string;
  email: string;
  role: "owner" | "admin" | "developer" | "viewer" | "guest";
};

export type ProjectInvitation = {
  id: string;
  email: string;
  role: Member["role"];
  created_at: string;
  expires_at: string;
  accepted_at: string | null;
  revoked_at: string | null;
};

export type ProjectInvitationCreated = {
  id: string;
  email: string;
  role: Member["role"];
  token: string;
  expires_at: string;
};

export type User = {
  id: string;
  email: string;
  username: string | null;
  first_name: string | null;
  last_name: string | null;
};

export type RequiredSecret = {
  id: string;
  key: string;
  description: string | null;
  created_at: string;
};

export type AuditEvent = {
  id: string;
  actor_email: string | null;
  action: string;
  target_type: string;
  target: string;
  detail: string | null;
  created_at: string;
};

export type PersonalToken = {
  id: string;
  name: string;
  kind: string;
  expires_at: string;
  created_at: string;
  last_used_at: string | null;
  revoked_at: string | null;
};

export type PersonalTokenCreated = {
  id: string;
  name: string;
  token: string;
  expires_at: string;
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

function envBase(project: string, env: string, repo?: string) {
  return repo
    ? `/projects/${project}/repos/${repo}/environments/${env}`
    : `/projects/${project}/environments/${env}`;
}

function envCollection(project: string, repo?: string) {
  return repo ? `/projects/${project}/repos/${repo}/environments` : `/projects/${project}/environments`;
}

function commitQuery(env?: string, repo?: string) {
  const query = new URLSearchParams({
    ...(env ? { env } : {}),
    ...(repo ? { repo } : {}),
  }).toString();
  return query ? `?${query}` : "";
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
  requestPasswordReset: (email: string) =>
    api<void>("/auth/password-reset", null, {
      method: "POST",
      body: JSON.stringify({ email }),
    }),
  confirmPasswordReset: (resetToken: string, newPassword: string) =>
    api<void>("/auth/password-reset/confirm", null, {
      method: "POST",
      body: JSON.stringify({ token: resetToken, new_password: newPassword }),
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
  tokens: (token: string) => api<PersonalToken[]>("/auth/tokens", token),
  createToken: (token: string, body: { name: string; expires_in_days: number }) =>
    api<PersonalTokenCreated>("/auth/tokens", token, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  revokeToken: (token: string, tokenId: string) =>
    api<void>(`/auth/tokens/${tokenId}`, token, {
      method: "DELETE",
    }),
  projects: (token: string) => api<Project[]>("/projects", token),
  createProject: (token: string, body: { name: string; slug: string; description?: string }) =>
    api<Project>("/projects", token, { method: "POST", body: JSON.stringify(body) }),
  deleteProject: (token: string, project: string) =>
    api<void>(`/projects/${project}`, token, {
      method: "DELETE",
    }),
  repositories: (token: string, project: string) =>
    api<Repository[]>(`/projects/${project}/repos`, token),
  createRepository: (token: string, project: string, body: { name: string; slug: string }) =>
    api<Repository>(`/projects/${project}/repos`, token, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  environments: (token: string, project: string, repo?: string) =>
    api<Environment[]>(envCollection(project, repo), token),
  createEnvironment: (
    token: string,
    project: string,
    body: { name: string; slug: string },
    repo?: string,
  ) =>
    api<Environment>(envCollection(project, repo), token, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  deleteEnvironment: (token: string, project: string, env: string, repo?: string) =>
    api<void>(envBase(project, env, repo), token, {
      method: "DELETE",
    }),
  secrets: (token: string, project: string, env: string, repo?: string) =>
    api<Secret[]>(`${envBase(project, env, repo)}/secrets`, token),
  writeSecret: (
    token: string,
    project: string,
    env: string,
    body: { key: string; value: string; message?: string },
    repo?: string,
  ) =>
    api<Secret>(`${envBase(project, env, repo)}/secrets`, token, {
      method: "PUT",
      body: JSON.stringify(body),
    }),
  bulkWriteSecrets: (
    token: string,
    project: string,
    env: string,
    body: { secrets: Array<{ key: string; value: string }>; message?: string },
    repo?: string,
  ) =>
    api<Secret[]>(`${envBase(project, env, repo)}/secrets/bulk`, token, {
      method: "PUT",
      body: JSON.stringify(body),
    }),
  importPreview: (
    token: string,
    project: string,
    env: string,
    body: { secrets: Array<{ key: string; value: string }> },
    repo?: string,
  ) =>
    api<ImportPreview>(`${envBase(project, env, repo)}/secrets/import-preview`, token, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  compareEnvironments: (
    token: string,
    project: string,
    source: string,
    target: string,
    repo?: string,
  ) => api<EnvironmentCompare>(`${envBase(project, source, repo)}/compare/${target}`, token),
  syncEnvironment: (
    token: string,
    project: string,
    source: string,
    target: string,
    body: { mode: EnvironmentSyncMode; message?: string },
    repo?: string,
  ) =>
    api<Commit>(`${envBase(project, source, repo)}/sync/${target}`, token, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  deleteSecret: (token: string, project: string, env: string, key: string, repo?: string) =>
    api<void>(`${envBase(project, env, repo)}/secrets/${key}`, token, {
      method: "DELETE",
    }),
  history: (token: string, project: string, env: string, key: string, repo?: string) =>
    api<SecretRevision[]>(
      `${envBase(project, env, repo)}/secrets/${encodeURIComponent(key)}/history`,
      token,
    ),
  commits: (token: string, project: string, env?: string, repo?: string) =>
    api<Commit[]>(`/projects/${project}/commits${commitQuery(env, repo)}`, token),
  commit: (token: string, project: string, commitId: string) =>
    api<CommitDetail>(`/projects/${project}/commits/${commitId}`, token),
  revertCommit: (token: string, project: string, commitId: string) =>
    api<Commit>(`/projects/${project}/commits/${commitId}/revert`, token, {
      method: "POST",
    }),
  members: (token: string, project: string) => api<Member[]>(`/projects/${project}/members`, token),
  upsertMember: (token: string, project: string, body: { email: string; role: Member["role"] }) =>
    api<Member>(`/projects/${project}/members`, token, {
      method: "PUT",
      body: JSON.stringify(body),
    }),
  invitations: (token: string, project: string) =>
    api<ProjectInvitation[]>(`/projects/${project}/invitations`, token),
  createInvitation: (
    token: string,
    project: string,
    body: { email: string; role: Member["role"] },
  ) =>
    api<ProjectInvitationCreated>(`/projects/${project}/invitations`, token, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  revokeInvitation: (token: string, project: string, invitationId: string) =>
    api<void>(`/projects/${project}/invitations/${invitationId}`, token, {
      method: "DELETE",
    }),
  acceptInvitation: (token: string, inviteToken: string) =>
    api<Project>(`/projects/invitations/${inviteToken}/accept`, token, {
      method: "POST",
    }),
  removeMember: (token: string, project: string, body: { user_id: string; email: string }) =>
    api<{ user_id: string; email: string }>(`/projects/${project}/members`, token, {
      method: "DELETE",
      body: JSON.stringify(body),
    }),
  requiredSecrets: (token: string, project: string) =>
    api<RequiredSecret[]>(`/projects/${project}/required-secrets`, token),
  upsertRequiredSecret: (
    token: string,
    project: string,
    body: { key: string; description?: string | null },
  ) =>
    api<RequiredSecret>(`/projects/${project}/required-secrets`, token, {
      method: "PUT",
      body: JSON.stringify(body),
    }),
  deleteRequiredSecret: (token: string, project: string, key: string) =>
    api<void>(`/projects/${project}/required-secrets/${encodeURIComponent(key)}`, token, {
      method: "DELETE",
    }),
  auditEvents: (token: string, project: string) =>
    api<AuditEvent[]>(`/projects/${project}/audit`, token),
};
