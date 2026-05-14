import {
  Activity,
  AlertTriangle,
  Check,
  ChevronRight,
  Clock3,
  Copy,
  Eye,
  EyeOff,
  Fingerprint,
  GitCommitHorizontal,
  KeyRound,
  Lock,
  LogOut,
  Mail,
  Pencil,
  Plus,
  RefreshCw,
  Search,
  Settings,
  Shield,
  Trash2,
  Upload,
  UserMinus,
  UserPlus,
  X,
} from "lucide-react";
import { FormEvent, useEffect, useMemo, useRef, useState } from "react";
import {
  ApiError,
  AuditEvent,
  Commit,
  CommitDetail,
  Environment,
  EnvironmentCompare,
  EnvironmentSyncMode,
  ImportPreview,
  Member,
  PersonalToken,
  PersonalTokenCreated,
  Project,
  ProjectInvitation,
  ProjectInvitationCreated,
  Repository,
  RequiredSecret,
  Secret,
  SecretRevision,
  User,
  client,
} from "./api";
import { parseDotenv } from "./dotenv";

type View =
  | "secrets"
  | "import"
  | "history"
  | "commits"
  | "compare"
  | "audit"
  | "members"
  | "project-settings"
  | "settings";

type RouteState = {
  project: string;
  repo: string;
  env: string;
  secret: string;
  view: View;
};

type PendingRemoval =
  | { type: "secret"; key: string }
  | { type: "member"; member: Member }
  | { type: "environment"; env: Environment }
  | { type: "project"; project: Project };

const roles: Member["role"][] = ["admin", "developer", "viewer", "guest"];
const views: View[] = [
  "secrets",
  "import",
  "history",
  "commits",
  "compare",
  "audit",
  "members",
  "project-settings",
  "settings",
];
const readSecretRoles = new Set<Member["role"]>(["owner", "admin", "developer", "viewer"]);
const writeSecretRoles = new Set<Member["role"]>(["owner", "admin", "developer"]);
const adminRoles = new Set<Member["role"]>(["owner", "admin"]);

function slugify(value: string) {
  return value
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-|-$/g, "")
    .slice(0, 80);
}

function normalizeSlug(value: string, fallback: string) {
  return slugify(value || fallback);
}

function formatDate(value: string) {
  return new Intl.DateTimeFormat(undefined, {
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  }).format(new Date(value));
}

function mask(value: string) {
  if (value.length <= 6) {
    return "••••••";
  }
  return `${value.slice(0, 2)}${"•".repeat(Math.min(12, value.length - 4))}${value.slice(-2)}`;
}

function readRoute(): RouteState {
  const parts = window.location.pathname.split("/").filter(Boolean).map(decodeURIComponent);
  if (parts[0] === "settings") {
    return { project: "", repo: "", env: "", secret: "", view: "settings" };
  }
  if (parts[0] !== "projects" || !parts[1]) {
    return { project: "", repo: "", env: "", secret: "", view: "secrets" };
  }

  if (parts[2] === "members") {
    return { project: parts[1], repo: "", env: "", secret: "", view: "members" };
  }
  if (parts[2] === "settings") {
    return { project: parts[1], repo: "", env: "", secret: "", view: "project-settings" };
  }

  if (parts[2] === "repos" && parts[3]) {
    const repo = parts[3];
    const env = parts[4] === "envs" ? (parts[5] ?? "") : "";
    const candidate = parts[4] === "envs" ? parts[6] : parts[4];
    const view = views.includes(candidate as View) ? (candidate as View) : "secrets";
    const secret = view === "history" ? (parts[7] ?? "") : "";
    return { project: parts[1], repo, env, secret, view };
  }

  const env = parts[2] === "envs" ? (parts[3] ?? "") : "";
  const candidate = parts[2] === "envs" ? parts[4] : parts[2];
  const view = views.includes(candidate as View) ? (candidate as View) : "secrets";
  const secret = view === "history" ? (parts[5] ?? "") : "";
  return { project: parts[1], repo: "", env, secret, view };
}

function readInvitationToken() {
  const parts = window.location.pathname.split("/").filter(Boolean).map(decodeURIComponent);
  return parts[0] === "invitations" ? (parts[1] ?? "") : "";
}

function readPasswordResetToken() {
  const parts = window.location.pathname.split("/").filter(Boolean).map(decodeURIComponent);
  return parts[0] === "reset-password" ? (parts[1] ?? "") : "";
}

function pathFor(view: View, project: string, env: string, secret = "", repo = "") {
  if (view === "settings") {
    return "/settings";
  }
  if (!project) {
    return "/";
  }
  if (view === "members") {
    return `/projects/${encodeURIComponent(project)}/members`;
  }
  if (view === "project-settings") {
    return `/projects/${encodeURIComponent(project)}/settings`;
  }

  const envPath = env ? `/envs/${encodeURIComponent(env)}` : "";
  const repoPath = repo ? `/repos/${encodeURIComponent(repo)}` : "";
  const secretPath = view === "history" && secret ? `/${encodeURIComponent(secret)}` : "";
  return `/projects/${encodeURIComponent(project)}${repoPath}${envPath}/${view}${secretPath}`;
}

export function App() {
  const initialRoute = useMemo(() => readRoute(), []);
  const [token, setToken] = useState(() => localStorage.getItem("secretstore.token"));
  const [resetToken, setResetToken] = useState(() => readPasswordResetToken());
  const [mode, setMode] = useState<"login" | "register" | "forgot" | "reset">(
    resetToken ? "reset" : "login",
  );
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [resetMessage, setResetMessage] = useState("");
  const [projects, setProjects] = useState<Project[]>([]);
  const [currentUser, setCurrentUser] = useState<User | null>(null);
  const [repositories, setRepositories] = useState<Repository[]>([]);
  const [environments, setEnvironments] = useState<Environment[]>([]);
  const [secrets, setSecrets] = useState<Secret[]>([]);
  const [commits, setCommits] = useState<Commit[]>([]);
  const [selectedCommit, setSelectedCommit] = useState<CommitDetail | null>(null);
  const [members, setMembers] = useState<Member[]>([]);
  const [invitations, setInvitations] = useState<ProjectInvitation[]>([]);
  const [createdInvitation, setCreatedInvitation] = useState<ProjectInvitationCreated | null>(null);
  const [requiredSecrets, setRequiredSecrets] = useState<RequiredSecret[]>([]);
  const [auditEvents, setAuditEvents] = useState<AuditEvent[]>([]);
  const [personalTokens, setPersonalTokens] = useState<PersonalToken[]>([]);
  const [createdToken, setCreatedToken] = useState<PersonalTokenCreated | null>(null);
  const [compareTarget, setCompareTarget] = useState("");
  const [syncMode, setSyncMode] = useState<EnvironmentSyncMode>("changed");
  const [syncMessage, setSyncMessage] = useState("");
  const [environmentCompare, setEnvironmentCompare] = useState<EnvironmentCompare | null>(null);
  const [importPreview, setImportPreview] = useState<ImportPreview | null>(null);
  const [history, setHistory] = useState<SecretRevision[]>([]);
  const [selectedProject, setSelectedProject] = useState<string>(initialRoute.project);
  const [selectedRepo, setSelectedRepo] = useState<string>(initialRoute.repo);
  const [selectedEnv, setSelectedEnv] = useState<string>(initialRoute.env);
  const [selectedSecret, setSelectedSecret] = useState<string>(initialRoute.secret);
  const [view, setView] = useState<View>(initialRoute.view);
  const [visibleKeys, setVisibleKeys] = useState<Set<string>>(new Set());
  const [pinnedVisibleKeys, setPinnedVisibleKeys] = useState<Set<string>>(new Set());
  const revealTimers = useRef<Map<string, number>>(new Map());
  const [query, setQuery] = useState("");
  const [copied, setCopied] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [projectName, setProjectName] = useState("");
  const [projectSlug, setProjectSlug] = useState("");
  const [repoName, setRepoName] = useState("");
  const [repoSlug, setRepoSlug] = useState("");
  const [envName, setEnvName] = useState("");
  const [envSlug, setEnvSlug] = useState("");
  const [secretKey, setSecretKey] = useState("");
  const [secretValue, setSecretValue] = useState("");
  const [secretMessage, setSecretMessage] = useState("");
  const [secretEditorOpen, setSecretEditorOpen] = useState(false);
  const [editingSecretKey, setEditingSecretKey] = useState("");
  const [dotenvText, setDotenvText] = useState("");
  const [dotenvMessage, setDotenvMessage] = useState("import dotenv");
  const [importResult, setImportResult] = useState("");
  const [requiredKey, setRequiredKey] = useState("");
  const [requiredDescription, setRequiredDescription] = useState("");
  const [memberEmail, setMemberEmail] = useState("");
  const [memberRole, setMemberRole] = useState<Member["role"]>("viewer");
  const [inviteToken, setInviteToken] = useState(() => readInvitationToken());
  const [pendingRemoval, setPendingRemoval] = useState<PendingRemoval | null>(null);
  const [settingsEmail, setSettingsEmail] = useState("");
  const [settingsUsername, setSettingsUsername] = useState("");
  const [settingsFirstName, setSettingsFirstName] = useState("");
  const [settingsLastName, setSettingsLastName] = useState("");
  const [settingsPassword, setSettingsPassword] = useState("");
  const [currentPassword, setCurrentPassword] = useState("");
  const [nextPassword, setNextPassword] = useState("");
  const [settingsMessage, setSettingsMessage] = useState("");
  const [tokenName, setTokenName] = useState("");
  const [tokenExpiryDays, setTokenExpiryDays] = useState(90);

  const activeProject = projects.find((project) => project.slug === selectedProject);
  const activeRepo = repositories.find((repo) => repo.slug === selectedRepo);
  const activeEnv = environments.find((environment) => environment.slug === selectedEnv);
  const activeRole = activeProject?.role;
  const canReadSecrets = activeRole ? readSecretRoles.has(activeRole) : false;
  const canWriteSecrets = activeRole ? writeSecretRoles.has(activeRole) : false;
  const canManageProject = activeRole ? adminRoles.has(activeRole) : false;
  const canManageOwners = activeRole === "owner";

  const filteredSecrets = useMemo(() => {
    const needle = query.trim().toLowerCase();
    if (!needle) {
      return secrets;
    }
    return secrets.filter((secret) => secret.key.toLowerCase().includes(needle));
  }, [query, secrets]);

  const dotenvPreview = useMemo(() => parseDotenv(dotenvText), [dotenvText]);

  const selectedSecretRow = secrets.find((secret) => secret.key === selectedSecret);

  function navigateTo(
    nextView: View,
    nextProject = selectedProject,
    nextEnv = selectedEnv,
    nextSecret = selectedSecret,
    nextRepo = selectedRepo,
  ) {
    setView(nextView);
    setSelectedProject(nextProject);
    setSelectedRepo(nextRepo);
    setSelectedEnv(nextEnv);
    setSelectedSecret(nextSecret);
    window.history.pushState({}, "", pathFor(nextView, nextProject, nextEnv, nextSecret, nextRepo));
  }

  function applyCurrentUser(user: User) {
    setCurrentUser(user);
    setSettingsEmail(user.email);
    setSettingsUsername(user.username ?? "");
    setSettingsFirstName(user.first_name ?? "");
    setSettingsLastName(user.last_name ?? "");
  }

  async function loadProjects(activeToken = token) {
    if (!activeToken) {
      return;
    }
    const rows = await client.projects(activeToken);
    setProjects(rows);
    const route = readRoute();
    if (route.project && rows.some((project) => project.slug === route.project)) {
      setSelectedProject(route.project);
      return;
    }
    if (route.view === "settings") {
      if (!selectedProject && rows.length > 0) {
        setSelectedProject(rows[0].slug);
      }
      return;
    }
    if (!selectedProject && rows.length > 0) {
      const nextProject = rows[0].slug;
      setSelectedProject(nextProject);
      window.history.replaceState({}, "", pathFor("secrets", nextProject, "", ""));
    }
  }

  async function hydrateWorkspace(activeToken: string) {
    const [user, projectRows] = await Promise.all([
      client.me(activeToken),
      client.projects(activeToken),
    ]);
    applyCurrentUser(user);
    setProjects(projectRows);
    if (projectRows.length === 0) {
      setSelectedProject("");
      setSelectedRepo("");
      setSelectedEnv("");
      setRepositories([]);
      setSecrets([]);
      setCommits([]);
      return;
    }

    const route = readRoute();
    const nextProject =
      route.project && projectRows.some((project) => project.slug === route.project)
        ? route.project
        : projectRows[0].slug;
    const nextProjectRole = projectRows.find((project) => project.slug === nextProject)?.role;
    setSelectedProject(nextProject);

    const repoRows = await client.repositories(activeToken, nextProject);
    setRepositories(repoRows);
    const nextRepo =
      route.repo && repoRows.some((repo) => repo.slug === route.repo)
        ? route.repo
        : repoRows.find((repo) => repo.slug === selectedRepo)?.slug ?? repoRows[0]?.slug ?? "";
    setSelectedRepo(nextRepo);

    const envRows = await client.environments(activeToken, nextProject, nextRepo || undefined);
    setEnvironments(envRows);
    const nextEnv =
      route.env && envRows.some((environment) => environment.slug === route.env)
        ? route.env
        : envRows[0]?.slug || "";
    setSelectedEnv(nextEnv);

    if (nextEnv) {
      await loadEnvironmentData(nextProject, nextEnv, activeToken, nextProjectRole, nextRepo);
      if (route.view !== "settings") {
        window.history.replaceState(
          {},
          "",
          pathFor(route.view, nextProject, nextEnv, route.secret, nextRepo),
        );
      }
    } else {
      setSecrets([]);
      setCommits([]);
      if (route.view !== "settings") {
        window.history.replaceState({}, "", pathFor("secrets", nextProject, "", "", nextRepo));
      }
    }
  }

  async function loadEnvironmentData(
    project: string,
    env: string,
    activeToken = token,
    roleOverride?: Member["role"],
    repoOverride = selectedRepo,
  ) {
    const projectRole = roleOverride ?? projects.find((row) => row.slug === project)?.role;
    if (!activeToken || !project || !env || !projectRole || !readSecretRoles.has(projectRole)) {
      setSecrets([]);
      setCommits([]);
      return;
    }
    const [secretRows, commitRows] = await Promise.all([
      client.secrets(activeToken, project, env, repoOverride || undefined),
      client.commits(activeToken, project, env, repoOverride || undefined),
    ]);
    setSecrets(secretRows);
    setCommits(commitRows);
    setSelectedCommit(null);
    if (!selectedSecret && secretRows.length > 0) {
      setSelectedSecret(secretRows[0].key);
    }
  }

  async function loadRepositories(project: string, activeToken = token) {
    if (!activeToken || !project) {
      setRepositories([]);
      setSelectedRepo("");
      return "";
    }
    const rows = await client.repositories(activeToken, project);
    setRepositories(rows);
    const route = readRoute();
    const nextRepo =
      route.project === project && route.repo && rows.some((row) => row.slug === route.repo)
        ? route.repo
        : rows.find((row) => row.slug === selectedRepo)?.slug ?? rows[0]?.slug ?? "";
    setSelectedRepo(nextRepo);
    return nextRepo;
  }

  async function loadEnvironments(project: string, activeToken = token, repo = selectedRepo) {
    if (!activeToken || !project) {
      setEnvironments([]);
      return;
    }
    const rows = await client.environments(activeToken, project, repo || undefined);
    setEnvironments(rows);
    const nextEnv = rows.find((row) => row.slug === selectedEnv)?.slug ?? rows[0]?.slug ?? "";
    setSelectedEnv(nextEnv);
    const route = readRoute();
    if (
      nextEnv &&
      route.project === project &&
      route.view !== "members" &&
      route.view !== "project-settings" &&
      route.env !== nextEnv
    ) {
      window.history.replaceState(
        {},
        "",
        pathFor(route.view, project, nextEnv, route.secret || selectedSecret, repo),
      );
    }
  }

  async function guarded(action: () => Promise<void>) {
    setBusy(true);
    setError("");
    try {
      await action();
    } catch (caught) {
      if (caught instanceof ApiError) {
        setError(caught.message);
      } else if (caught instanceof Error) {
        setError(caught.message);
      } else {
        setError("Something went wrong.");
      }
    } finally {
      setBusy(false);
    }
  }

  useEffect(() => {
    const applyRoute = () => {
      const route = readRoute();
      setView(route.view);
      if (route.project) {
        setSelectedProject(route.project);
      }
      if (route.repo) {
        setSelectedRepo(route.repo);
      }
      if (route.env) {
        setSelectedEnv(route.env);
      }
      if (route.secret) {
        setSelectedSecret(route.secret);
      }
    };

    applyRoute();
    window.addEventListener("popstate", applyRoute);
    return () => window.removeEventListener("popstate", applyRoute);
  }, []);

  useEffect(() => {
    guarded(async () => {
      if (!token) {
        return;
      }
      await hydrateWorkspace(token);
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [token]);

  useEffect(() => {
    if (!selectedProject) {
      setRepositories([]);
      setEnvironments([]);
      setSecrets([]);
      return;
    }
    guarded(async () => {
      const repo = await loadRepositories(selectedProject);
      await loadEnvironments(selectedProject, token, repo);
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selectedProject]);

  useEffect(() => {
    if (!selectedProject || !selectedRepo) {
      setEnvironments([]);
      setSecrets([]);
      return;
    }
    guarded(() => loadEnvironments(selectedProject, token, selectedRepo));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selectedRepo]);

  useEffect(() => {
    if (!selectedProject || !selectedEnv) {
      setSecrets([]);
      setCommits([]);
      return;
    }
    guarded(() => loadEnvironmentData(selectedProject, selectedEnv));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selectedProject, selectedRepo, selectedEnv, projects]);

  useEffect(() => {
    if (view === "members" && token && selectedProject) {
      guarded(async () => {
        const [nextMembers, nextInvitations] = await Promise.all([
          client.members(token, selectedProject),
          client.invitations(token, selectedProject),
        ]);
        setMembers(nextMembers);
        setInvitations(nextInvitations);
      });
    }
    if (view === "settings" && token) {
      guarded(async () => setPersonalTokens(await client.tokens(token)));
    }
    if (view === "project-settings" && token && selectedProject) {
      guarded(async () => setRequiredSecrets(await client.requiredSecrets(token, selectedProject)));
    }
    if (view === "audit" && token && selectedProject) {
      guarded(async () => setAuditEvents(await client.auditEvents(token, selectedProject)));
    }
    if (view === "compare" && token && selectedProject && selectedEnv) {
      const target = compareTarget || environments.find((env) => env.slug !== selectedEnv)?.slug || "";
      if (target) {
        setCompareTarget(target);
        guarded(async () =>
          setEnvironmentCompare(
            await client.compareEnvironments(
              token,
              selectedProject,
              selectedEnv,
              target,
              selectedRepo || undefined,
            ),
          ),
        );
      }
    }
    if (view === "history" && token && selectedProject && selectedEnv && selectedSecret) {
      guarded(async () =>
        setHistory(
          await client.history(
            token,
            selectedProject,
            selectedEnv,
            selectedSecret,
            selectedRepo || undefined,
          ),
        ),
      );
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [view, selectedProject, selectedRepo, selectedEnv, selectedSecret, compareTarget, environments]);

  useEffect(() => {
    return () => {
      revealTimers.current.forEach((timer) => window.clearTimeout(timer));
      revealTimers.current.clear();
    };
  }, []);

  async function submitAuth(event: FormEvent) {
    event.preventDefault();
    setResetMessage("");
    await guarded(async () => {
      if (mode === "forgot") {
        await client.requestPasswordReset(email);
        setResetMessage("If that email exists, a reset link was sent.");
        return;
      }
      if (mode === "reset") {
        await client.confirmPasswordReset(resetToken, password);
        setPassword("");
        setResetToken("");
        setMode("login");
        window.history.replaceState({}, "", "/");
        setResetMessage("Password updated. Sign in with the new password.");
        return;
      }
      if (mode === "register") {
        await client.register(email, password);
      }
      const response = await client.login(email, password);
      localStorage.setItem("secretstore.token", response.access_token);
      setToken(response.access_token);
      setPassword("");
      await hydrateWorkspace(response.access_token);
    });
  }

  async function createProject(event: FormEvent) {
    event.preventDefault();
    await guarded(async () => {
      if (!token) return;
      const project = await client.createProject(token, {
        name: projectName,
        slug: normalizeSlug(projectSlug, projectName),
      });
      setProjectName("");
      setProjectSlug("");
      await loadProjects(token);
      navigateTo("secrets", project.slug, "", "", "");
    });
  }

  async function createRepository(event: FormEvent) {
    event.preventDefault();
    await guarded(async () => {
      if (!token || !selectedProject) return;
      const repo = await client.createRepository(token, selectedProject, {
        name: repoName,
        slug: normalizeSlug(repoSlug, repoName),
      });
      setRepoName("");
      setRepoSlug("");
      setRepositories(await client.repositories(token, selectedProject));
      setSelectedRepo(repo.slug);
      setSelectedEnv("");
      setSecrets([]);
      setCommits([]);
      navigateTo("secrets", selectedProject, "", "", repo.slug);
    });
  }

  async function createEnvironment(event: FormEvent) {
    event.preventDefault();
    await guarded(async () => {
      if (!token || !selectedProject) return;
      const environment = await client.createEnvironment(
        token,
        selectedProject,
        {
          name: envName,
          slug: normalizeSlug(envSlug, envName),
        },
        selectedRepo || undefined,
      );
      setEnvName("");
      setEnvSlug("");
      await loadEnvironments(selectedProject, token, selectedRepo);
      navigateTo("secrets", selectedProject, environment.slug, "", selectedRepo);
    });
  }

  async function removeProject(project: Project) {
    await guarded(async () => {
      if (!token) return;
      await client.deleteProject(token, project.slug);
      setEnvironments([]);
      setSecrets([]);
      setCommits([]);
      setMembers([]);
      setHistory([]);
      setSelectedEnv("");
      setSelectedSecret("");
      await hydrateWorkspace(token);
    });
  }

  async function removeEnvironment(environment: Environment) {
    await guarded(async () => {
      if (!token || !selectedProject) return;
      await client.deleteEnvironment(
        token,
        selectedProject,
        environment.slug,
        selectedRepo || undefined,
      );
      setSecrets([]);
      setCommits([]);
      setHistory([]);
      setSelectedSecret("");
      const rows = await client.environments(token, selectedProject, selectedRepo || undefined);
      setEnvironments(rows);
      const preservedEnv =
        selectedEnv !== environment.slug && rows.some((row) => row.slug === selectedEnv)
          ? selectedEnv
          : "";
      const nextEnv = preservedEnv || rows[0]?.slug || "";
      setSelectedEnv(nextEnv);
      if (nextEnv) {
        await loadEnvironmentData(selectedProject, nextEnv, token);
        navigateTo("secrets", selectedProject, nextEnv, "", selectedRepo);
      } else {
        window.history.replaceState({}, "", pathFor("secrets", selectedProject, "", "", selectedRepo));
      }
    });
  }

  async function writeSecret(event: FormEvent) {
    event.preventDefault();
    if (!token) {
      setError("Sign in before saving secrets.");
      return;
    }
    if (!selectedProject) {
      setError("Create or select a project before saving secrets.");
      return;
    }
    if (!selectedEnv) {
      setError("Create or select an environment before saving secrets.");
      return;
    }

    await guarded(async () => {
      const secret = await client.writeSecret(token, selectedProject, selectedEnv, {
        key: secretKey,
        value: secretValue,
        message: secretMessage || undefined,
      }, selectedRepo || undefined);
      setSecretKey("");
      setSecretValue("");
      setSecretMessage("");
      setEditingSecretKey("");
      setSecretEditorOpen(false);
      await loadEnvironmentData(selectedProject, selectedEnv, token);
      setSelectedSecret(secret.key);
    });
  }

  async function importDotenv(event: FormEvent) {
    event.preventDefault();
    if (!token) {
      setError("Sign in before importing secrets.");
      return;
    }
    if (!selectedProject) {
      setError("Create or select a project before importing secrets.");
      return;
    }
    if (!selectedEnv) {
      setError("Create or select an environment before importing secrets.");
      return;
    }

    const parsed = parseDotenv(dotenvText);
    if (parsed.errors.length > 0) {
      setError(parsed.errors.join("; "));
      return;
    }
    if (parsed.entries.length === 0) {
      setError("Paste at least one KEY=value line.");
      return;
    }

    await guarded(async () => {
      const changed = await client.bulkWriteSecrets(token, selectedProject, selectedEnv, {
        secrets: parsed.entries,
        message: dotenvMessage || undefined,
      }, selectedRepo || undefined);
      setDotenvText("");
      setImportPreview(null);
      setImportResult(`Imported ${changed.length} secrets.`);
      await loadEnvironmentData(selectedProject, selectedEnv, token);
      navigateTo(
        "secrets",
        selectedProject,
        selectedEnv,
        changed[0]?.key ?? selectedSecret,
        selectedRepo,
      );
    });
  }

  async function previewDotenv() {
    if (!token || !selectedProject || !selectedEnv) return;
    const parsed = parseDotenv(dotenvText);
    if (parsed.errors.length > 0) {
      setError(parsed.errors.join("; "));
      return;
    }
    if (parsed.entries.length === 0) {
      setError("Paste at least one KEY=value line.");
      return;
    }
    await guarded(async () => {
      setImportPreview(
        await client.importPreview(token, selectedProject, selectedEnv, {
          secrets: parsed.entries,
        }, selectedRepo || undefined),
      );
    });
  }

  async function upsertRequiredSecret(event: FormEvent) {
    event.preventDefault();
    await guarded(async () => {
      if (!token || !selectedProject) return;
      await client.upsertRequiredSecret(token, selectedProject, {
        key: requiredKey,
        description: requiredDescription || null,
      });
      setRequiredKey("");
      setRequiredDescription("");
      setRequiredSecrets(await client.requiredSecrets(token, selectedProject));
    });
  }

  async function removeRequiredSecret(key: string) {
    await guarded(async () => {
      if (!token || !selectedProject) return;
      await client.deleteRequiredSecret(token, selectedProject, key);
      setRequiredSecrets(await client.requiredSecrets(token, selectedProject));
    });
  }

  async function removeSecret(key: string) {
    await guarded(async () => {
      if (!token || !selectedProject || !selectedEnv) return;
      await client.deleteSecret(token, selectedProject, selectedEnv, key, selectedRepo || undefined);
      await loadEnvironmentData(selectedProject, selectedEnv, token);
      if (selectedSecret === key) {
        setSelectedSecret("");
        setHistory([]);
      }
    });
  }

  async function inviteMember(event: FormEvent) {
    event.preventDefault();
    await guarded(async () => {
      if (!token || !selectedProject) return;
      const invitation = await client.createInvitation(token, selectedProject, {
        email: memberEmail,
        role: memberRole,
      });
      setCreatedInvitation(invitation);
      setMemberEmail("");
      setInvitations(await client.invitations(token, selectedProject));
    });
  }

  async function revokeInvitation(invitationId: string) {
    await guarded(async () => {
      if (!token || !selectedProject) return;
      await client.revokeInvitation(token, selectedProject, invitationId);
      setInvitations(await client.invitations(token, selectedProject));
    });
  }

  async function syncEnvironment() {
    await guarded(async () => {
      if (!token || !selectedProject || !selectedEnv || !compareTarget) return;
      const commit = await client.syncEnvironment(
        token,
        selectedProject,
        selectedEnv,
        compareTarget,
        {
          mode: syncMode,
          message: syncMessage.trim() || undefined,
        },
        selectedRepo || undefined,
      );
      setSyncMessage("");
      setSelectedCommit(await client.commit(token, selectedProject, commit.id));
      await loadEnvironmentData(selectedProject, selectedEnv, token);
      setEnvironmentCompare(
        await client.compareEnvironments(
          token,
          selectedProject,
          selectedEnv,
          compareTarget,
          selectedRepo || undefined,
        ),
      );
    });
  }

  async function acceptInvitation() {
    await guarded(async () => {
      if (!token || !inviteToken) return;
      const project = await client.acceptInvitation(token, inviteToken);
      setInviteToken("");
      window.history.replaceState({}, "", pathFor("secrets", project.slug, ""));
      await hydrateWorkspace(token);
      navigateTo("secrets", project.slug, "", "", "");
    });
  }

  async function updateAccountEmail(event: FormEvent) {
    event.preventDefault();
    setSettingsMessage("");
    await guarded(async () => {
      if (!token) return;
      const user = await client.updateEmail(token, {
        email: settingsEmail,
        password: settingsPassword,
      });
      applyCurrentUser(user);
      setSettingsPassword("");
      setSettingsMessage("Email updated.");
    });
  }

  async function updateAccountProfile(event: FormEvent) {
    event.preventDefault();
    setSettingsMessage("");
    await guarded(async () => {
      if (!token) return;
      const user = await client.updateProfile(token, {
        username: settingsUsername.trim() || null,
        first_name: settingsFirstName.trim() || null,
        last_name: settingsLastName.trim() || null,
      });
      applyCurrentUser(user);
      setSettingsMessage("Profile updated.");
    });
  }

  async function updateAccountPassword(event: FormEvent) {
    event.preventDefault();
    setSettingsMessage("");
    await guarded(async () => {
      if (!token) return;
      await client.updatePassword(token, {
        current_password: currentPassword,
        new_password: nextPassword,
      });
      setCurrentPassword("");
      setNextPassword("");
      setSettingsMessage("Password updated.");
    });
  }

  async function createPersonalToken(event: FormEvent) {
    event.preventDefault();
    setSettingsMessage("");
    await guarded(async () => {
      if (!token) return;
      const created = await client.createToken(token, {
        name: tokenName,
        expires_in_days: tokenExpiryDays,
      });
      setCreatedToken(created);
      setTokenName("");
      setPersonalTokens(await client.tokens(token));
      setSettingsMessage("Token created. Copy it now; it will not be shown again.");
    });
  }

  async function revokePersonalToken(tokenId: string) {
    await guarded(async () => {
      if (!token) return;
      await client.revokeToken(token, tokenId);
      setPersonalTokens(await client.tokens(token));
    });
  }

  async function removeMember(member: Member) {
    await guarded(async () => {
      if (!token || !selectedProject) return;
      await client.removeMember(token, selectedProject, {
        user_id: member.user_id,
        email: member.email,
      });
      setMembers(await client.members(token, selectedProject));
    });
  }

  async function openCommit(commit: Commit) {
    await guarded(async () => {
      if (!token || !selectedProject) return;
      setSelectedCommit(await client.commit(token, selectedProject, commit.id));
    });
  }

  async function revertCommit(commit: Commit) {
    await guarded(async () => {
      if (!token || !selectedProject || !selectedEnv) return;
      const reverted = await client.revertCommit(token, selectedProject, commit.id);
      await loadEnvironmentData(selectedProject, selectedEnv, token);
      setSelectedCommit(await client.commit(token, selectedProject, reverted.id));
    });
  }

  function canRemoveMember(member: Member) {
    if (!canManageProject) {
      return false;
    }
    if (member.role === "owner" && !canManageOwners) {
      return false;
    }
    return true;
  }

  function pendingRemovalTitle(removal: PendingRemoval) {
    if (removal.type === "secret") return "Delete secret?";
    if (removal.type === "member") return "Remove member?";
    if (removal.type === "environment") return "Delete environment?";
    return "Delete project?";
  }

  function pendingRemovalCopy(removal: PendingRemoval) {
    if (removal.type === "secret") {
      return `Secret ${removal.key} will be deleted from ${activeEnv?.slug ?? selectedEnv}. Its history stays available in commits.`;
    }
    if (removal.type === "member") {
      return `${removal.member.email} will lose access to ${activeProject?.name ?? selectedProject}.`;
    }
    if (removal.type === "environment") {
      return `Environment ${removal.env.slug} and all of its secrets, history, and commits will be deleted.`;
    }
    return `Project ${removal.project.name} and all environments, secrets, history, commits, and memberships will be deleted.`;
  }

  function pendingRemovalAction(removal: PendingRemoval) {
    if (removal.type === "secret") return "Delete secret";
    if (removal.type === "member") return "Remove member";
    if (removal.type === "environment") return "Delete environment";
    return "Delete project";
  }

  async function confirmRemoval() {
    const removal = pendingRemoval;
    if (!removal) {
      return;
    }

    setPendingRemoval(null);
    if (removal.type === "secret") {
      await removeSecret(removal.key);
    } else if (removal.type === "member") {
      await removeMember(removal.member);
    } else if (removal.type === "environment") {
      await removeEnvironment(removal.env);
    } else {
      await removeProject(removal.project);
    }
  }

  async function copySecret(secret: Secret) {
    await navigator.clipboard.writeText(secret.value);
    setCopied(secret.key);
    window.setTimeout(() => setCopied(""), 1500);
  }

  function revealSecretTemporarily(key: string) {
    const existingTimer = revealTimers.current.get(key);
    if (existingTimer) {
      window.clearTimeout(existingTimer);
    }

    setVisibleKeys((current) => new Set(current).add(key));
    const timer = window.setTimeout(() => {
      setVisibleKeys((current) => {
        const next = new Set(current);
        next.delete(key);
        return next;
      });
      revealTimers.current.delete(key);
    }, 3000);
    revealTimers.current.set(key, timer);
  }

  function toggleSecretVisibility(key: string) {
    const existingTimer = revealTimers.current.get(key);
    if (existingTimer) {
      window.clearTimeout(existingTimer);
      revealTimers.current.delete(key);
    }

    setPinnedVisibleKeys((current) => {
      const next = new Set(current);
      if (next.has(key)) {
        next.delete(key);
        setVisibleKeys((visible) => {
          const nextVisible = new Set(visible);
          nextVisible.delete(key);
          return nextVisible;
        });
      } else {
        next.add(key);
        setVisibleKeys((visible) => new Set(visible).add(key));
      }
      return next;
    });
  }

  function openCreateSecret() {
    if (!canWriteSecrets) {
      return;
    }
    setSecretKey("");
    setSecretValue("");
    setSecretMessage("");
    setEditingSecretKey("");
    setSecretEditorOpen(true);
  }

  function openEditSecret(secret: Secret) {
    if (!canWriteSecrets) {
      return;
    }
    setSecretKey(secret.key);
    setSecretValue(secret.value);
    setSecretMessage(`update ${secret.key}`);
    setEditingSecretKey(secret.key);
    setSecretEditorOpen(true);
  }

  function logout() {
    localStorage.removeItem("secretstore.token");
    setToken(null);
    setCurrentUser(null);
    setProjects([]);
    setEnvironments([]);
    setSecrets([]);
  }

  if (!token) {
    return (
      <main className="auth-layout">
        <section className="auth-panel">
          <div className="brand-mark">
            <Lock size={22} />
          </div>
          <h1>SecretStore</h1>
          {inviteToken && (
            <div className="notice success">Sign in or create an account with the invited email.</div>
          )}
          {resetMessage && <div className="notice success">{resetMessage}</div>}
          <form onSubmit={submitAuth} className="auth-form">
            {mode !== "reset" && (
              <label>
                Email
                <input
                  autoComplete="email"
                  value={email}
                  onChange={(event) => setEmail(event.target.value)}
                  placeholder="you@example.com"
                  inputMode="email"
                  type="text"
                  required
                />
              </label>
            )}
            {mode === "forgot" ? (
              <div className="auth-field-spacer" aria-hidden="true"></div>
            ) : (
              <label>
                {mode === "reset" ? "New password" : "Password"}
                <input
                  autoComplete={mode === "login" ? "current-password" : "new-password"}
                  value={password}
                  onChange={(event) => setPassword(event.target.value)}
                  placeholder="••••••••"
                  type="password"
                  minLength={8}
                  required
                />
              </label>
            )}
            {error && <div className="notice error">{error}</div>}
            <button className="primary" disabled={busy}>
              {busy
                ? "Working..."
                : mode === "login"
                  ? "Sign in"
                  : mode === "register"
                    ? "Create account"
                    : mode === "forgot"
                      ? "Send reset link"
                      : "Update password"}
            </button>
          </form>
          <div className="auth-links">
            {mode !== "login" && (
              <button className="link-button" onClick={() => setMode("login")}>
                Sign in
              </button>
            )}
            {mode !== "register" && mode !== "reset" && (
              <button className="link-button" onClick={() => setMode("register")}>
                Create account
              </button>
            )}
            {mode === "login" && (
              <button className="link-button" onClick={() => setMode("forgot")}>
                Forgot password?
              </button>
            )}
          </div>
        </section>
      </main>
    );
  }

  return (
    <main className="app-shell">
      <aside className="sidebar">
        <div className="sidebar-head">
          <div className="brand-lock">
            <Lock size={18} />
          </div>
          <span>SecretStore</span>
        </div>

        <section className="sidebar-section">
          <div className="section-title">Projects</div>
          <div className="nav-list">
            {projects.map((project) => (
              <div
                key={project.id}
                className={project.slug === selectedProject ? "nav-row-wrap active" : "nav-row-wrap"}
              >
                <button
                  className="nav-row"
                  onClick={() => navigateTo("secrets", project.slug, "", "", "")}
                  type="button"
                >
                  <Fingerprint size={16} />
                  <span>{project.name}</span>
                  <ChevronRight size={14} />
                </button>
              </div>
            ))}
          </div>
          <form onSubmit={createProject} className="stacked-form">
            <input
              value={projectName}
              onChange={(event) => {
                setProjectName(event.target.value);
                setProjectSlug(slugify(event.target.value));
              }}
              placeholder="New project"
              required
            />
            <input
              value={projectSlug}
              onChange={(event) => setProjectSlug(event.target.value)}
              placeholder="project-slug"
              required
            />
            <button className="compact-button" disabled={busy}>
              <Plus size={15} />
              Add
            </button>
          </form>
        </section>

        <section className="sidebar-section">
          <div className="section-title">Repos</div>
          <div className="env-tabs">
            {repositories.map((repo) => (
              <span
                key={repo.id}
                className={repo.slug === selectedRepo ? "env-pill-wrap active" : "env-pill-wrap"}
              >
                <button
                  className={repo.slug === selectedRepo ? "pill active" : "pill"}
                  onClick={() =>
                    navigateTo(
                      view === "members" || view === "project-settings" ? "secrets" : view,
                      selectedProject,
                      "",
                      "",
                      repo.slug,
                    )
                  }
                  type="button"
                >
                  {repo.slug}
                </button>
              </span>
            ))}
          </div>
        </section>

        <section className="sidebar-section">
          <div className="section-title">Environments</div>
          <div className="env-tabs">
            {environments.map((environment) => (
              <span
                key={environment.id}
                className={environment.slug === selectedEnv ? "env-pill-wrap active" : "env-pill-wrap"}
              >
                <button
                  className={environment.slug === selectedEnv ? "pill active" : "pill"}
                  onClick={() =>
                    navigateTo(
                      view === "members" || view === "project-settings" ? "secrets" : view,
                      selectedProject,
                      environment.slug,
                      selectedSecret,
                      selectedRepo,
                    )
                  }
                  type="button"
                >
                  {environment.slug}
                </button>
              </span>
            ))}
          </div>
        </section>

        <div className="sidebar-footer">
          <button className="settings-button" onClick={() => navigateTo("settings")}>
            <Settings size={16} />
            Account settings
          </button>
          <button className="logout-button" onClick={logout}>
            <LogOut size={16} />
            Sign out
          </button>
        </div>
      </aside>

      <section className="workspace">
        <header className="topbar">
          <div>
            <p className="breadcrumb">
              {view === "settings"
                ? currentUser?.email ?? "account"
                : `${activeProject?.slug ?? "no-project"}${activeRepo ? ` / ${activeRepo.slug}` : ""}${activeEnv ? ` / ${activeEnv.slug}` : ""}`}
            </p>
            <h2>{view === "settings" ? "Account settings" : activeProject?.name ?? "Create a project"}</h2>
          </div>
          {view !== "settings" && (
          <nav className="view-tabs">
            <button
              className={view === "secrets" ? "tab active" : "tab"}
              onClick={() => navigateTo("secrets")}
            >
              <KeyRound size={16} />
              Secrets
            </button>
            {canWriteSecrets && (
              <button
                className={view === "import" ? "tab active" : "tab"}
                onClick={() => navigateTo("import")}
              >
                <Upload size={16} />
                Import
              </button>
            )}
            {canReadSecrets && (
              <button
                className={view === "commits" ? "tab active" : "tab"}
                onClick={() => navigateTo("commits")}
              >
                <GitCommitHorizontal size={16} />
                Commits
              </button>
            )}
            {canReadSecrets && environments.length > 1 && (
              <button
                className={view === "compare" ? "tab active" : "tab"}
                onClick={() => navigateTo("compare")}
              >
                <Activity size={16} />
                Compare
              </button>
            )}
            {canManageProject && (
              <button
                className={view === "audit" ? "tab active" : "tab"}
                onClick={() => navigateTo("audit")}
              >
                <Clock3 size={16} />
                Audit
              </button>
            )}
            {canManageProject && (
              <button
                className={view === "members" ? "tab active" : "tab"}
                onClick={() => navigateTo("members")}
              >
                <Shield size={16} />
                Members
              </button>
            )}
            {canManageProject && (
              <button
                className={view === "project-settings" ? "tab active" : "tab"}
                onClick={() => navigateTo("project-settings")}
              >
                <Settings size={16} />
                Settings
              </button>
            )}
          </nav>
          )}
        </header>

        {error && <div className="notice error inline">{error}</div>}
        {inviteToken && (
          <div className="notice success inline invite-banner">
            <span>Project invitation ready to accept for this account.</span>
            <button className="compact-button" type="button" onClick={acceptInvitation} disabled={busy}>
              Accept invitation
            </button>
          </div>
        )}
        {settingsMessage && view === "settings" && (
          <div className="notice success inline">{settingsMessage}</div>
        )}

        {view === "settings" && (
          <div className="content-grid">
            <section className="panel main-panel">
              <div className="panel-title">
                <Settings size={17} />
                Profile
              </div>
              <form onSubmit={updateAccountProfile} className="detail-form">
                <label>
                  Account ID
                  <input value={currentUser?.id ?? ""} readOnly />
                </label>
                <label>
                  Username
                  <input
                    value={settingsUsername}
                    onChange={(event) => setSettingsUsername(event.target.value)}
                    placeholder="fadey"
                    type="text"
                  />
                </label>
                <label>
                  First name
                  <input
                    value={settingsFirstName}
                    onChange={(event) => setSettingsFirstName(event.target.value)}
                    placeholder="First name"
                    type="text"
                  />
                </label>
                <label>
                  Last name
                  <input
                    value={settingsLastName}
                    onChange={(event) => setSettingsLastName(event.target.value)}
                    placeholder="Last name"
                    type="text"
                  />
                </label>
                <button className="primary" disabled={busy}>
                  Save profile
                </button>
              </form>

              <div className="settings-divider"></div>

              <form onSubmit={updateAccountEmail} className="detail-form">
                <label>
                  Email
                  <input
                    value={settingsEmail}
                    onChange={(event) => setSettingsEmail(event.target.value)}
                    placeholder="you@example.com"
                    inputMode="email"
                    type="text"
                    required
                  />
                </label>
                <label>
                  Current password
                  <input
                    value={settingsPassword}
                    onChange={(event) => setSettingsPassword(event.target.value)}
                    placeholder="Required to change email"
                    type="password"
                    required
                  />
                </label>
                <button className="primary" disabled={busy}>
                  Save email
                </button>
              </form>
            </section>

            <section className="panel side-panel">
              <div className="panel-title">
                <Lock size={17} />
                Password
              </div>
              <form onSubmit={updateAccountPassword} className="detail-form">
                <label>
                  Current password
                  <input
                    value={currentPassword}
                    onChange={(event) => setCurrentPassword(event.target.value)}
                    type="password"
                    required
                  />
                </label>
                <label>
                  New password
                  <input
                    value={nextPassword}
                    onChange={(event) => setNextPassword(event.target.value)}
                    type="password"
                    minLength={8}
                    required
                  />
                </label>
                <button className="primary" disabled={busy}>
                  Change password
                </button>
              </form>

              <div className="settings-divider"></div>

              <div className="panel-title">
                <KeyRound size={17} />
                Personal access tokens
              </div>
              <form onSubmit={createPersonalToken} className="detail-form">
                <label>
                  Token name
                  <input
                    value={tokenName}
                    onChange={(event) => setTokenName(event.target.value)}
                    placeholder="Laptop CLI"
                    required
                  />
                </label>
                <label>
                  Expires in days
                  <input
                    value={tokenExpiryDays}
                    onChange={(event) => setTokenExpiryDays(Number(event.target.value))}
                    min={1}
                    max={3650}
                    type="number"
                    required
                  />
                </label>
                <button className="primary" disabled={busy}>
                  Create token
                </button>
              </form>

              {createdToken && (
                <div className="notice success token-secret-box">
                  <strong>{createdToken.name}</strong>
                  <code>{createdToken.token}</code>
                  <button
                    className="compact-button ghost"
                    type="button"
                    onClick={() => navigator.clipboard.writeText(createdToken.token)}
                  >
                    <Copy size={15} />
                    Copy
                  </button>
                </div>
              )}

              <div className="settings-list token-list">
                {personalTokens.map((personalToken) => (
                  <article key={personalToken.id} className="settings-row">
                    <div>
                      <strong>{personalToken.name}</strong>
                      <span>
                        expires {formatDate(personalToken.expires_at)}
                        {personalToken.revoked_at ? " · revoked" : ""}
                      </span>
                    </div>
                    {!personalToken.revoked_at && (
                      <button
                        className="icon-button danger"
                        type="button"
                        onClick={() => revokePersonalToken(personalToken.id)}
                        aria-label={`Revoke ${personalToken.name}`}
                        title="Revoke token"
                      >
                        <X size={15} />
                      </button>
                    )}
                  </article>
                ))}
                {personalTokens.length === 0 && (
                  <div className="notice muted">No personal tokens yet.</div>
                )}
              </div>
            </section>
          </div>
        )}

        {view === "secrets" && !canReadSecrets && (
          <section className="panel full-panel">
            <div className="notice muted">Your project role cannot read secret values.</div>
          </section>
        )}

        {view === "secrets" && canReadSecrets && (
          <div className={secretEditorOpen ? "content-grid" : "single-panel-grid"}>
            <section className="panel main-panel">
              <div className="toolbar">
                <div className="search-box">
                  <Search size={16} />
                  <input
                    value={query}
                    onChange={(event) => setQuery(event.target.value)}
                    placeholder="Search keys"
                  />
                </div>
                <div className="toolbar-actions">
                  {canWriteSecrets && (
                    <button
                      className="compact-button"
                      onClick={openCreateSecret}
                      disabled={!selectedEnv}
                      type="button"
                    >
                      <Plus size={15} />
                      New key
                    </button>
                  )}
                  <button
                    className="icon-button"
                    onClick={() => guarded(() => loadEnvironmentData(selectedProject, selectedEnv))}
                    aria-label="Refresh"
                    title="Refresh"
                  >
                    <RefreshCw size={16} />
                  </button>
                </div>
              </div>

              <div className="secret-table">
                <div className="table-head">
                  <span>Key</span>
                  <span>Value</span>
                  <span>Version</span>
                  <span></span>
                </div>
                {filteredSecrets.map((secret) => {
                  const revealed = visibleKeys.has(secret.key);
                  const pinned = pinnedVisibleKeys.has(secret.key);
                  return (
                    <div
                      key={secret.key}
                      className={selectedSecret === secret.key ? "secret-row active" : "secret-row"}
                    >
                      <strong>{secret.key}</strong>
                      <button
                        type="button"
                        className="secret-value-button"
                        onClick={() => revealSecretTemporarily(secret.key)}
                        title="Reveal for 3 seconds"
                      >
                        <code>{revealed ? secret.value : mask(secret.value)}</code>
                      </button>
                      <span>v{secret.version}</span>
                      <span className="row-actions">
                        <button
                          type="button"
                          className="icon-button"
                          onClick={(event) => {
                            event.stopPropagation();
                            toggleSecretVisibility(secret.key);
                          }}
                          aria-label={pinned ? "Hide value" : "Show value"}
                          title={pinned ? "Hide value" : "Show value"}
                        >
                          {revealed ? <EyeOff size={15} /> : <Eye size={15} />}
                        </button>
                        {canWriteSecrets && (
                          <button
                            type="button"
                            className="icon-button"
                            onClick={(event) => {
                              event.stopPropagation();
                              openEditSecret(secret);
                            }}
                            aria-label="Edit secret"
                            title="Edit"
                          >
                            <Pencil size={15} />
                          </button>
                        )}
                        <button
                          type="button"
                          className="icon-button"
                          onClick={(event) => {
                            event.stopPropagation();
                            setSelectedSecret(secret.key);
                            navigateTo("history", selectedProject, selectedEnv, secret.key);
                          }}
                          aria-label="Secret history"
                          title="History"
                        >
                          <Clock3 size={15} />
                        </button>
                        <button
                          type="button"
                          className="icon-button"
                          onClick={(event) => {
                            event.stopPropagation();
                            copySecret(secret);
                          }}
                          aria-label="Copy value"
                          title="Copy value"
                        >
                          {copied === secret.key ? <Check size={15} /> : <Copy size={15} />}
                        </button>
                        {canWriteSecrets && (
                          <button
                            type="button"
                            className="icon-button danger"
                            onClick={(event) => {
                              event.stopPropagation();
                              setPendingRemoval({ type: "secret", key: secret.key });
                            }}
                            aria-label="Delete secret"
                            title="Delete secret"
                          >
                            <Trash2 size={15} />
                          </button>
                        )}
                      </span>
                    </div>
                  );
                })}
              </div>
            </section>

            {secretEditorOpen && (
              <section className="panel side-panel">
                <div className="panel-title split-title">
                  <span>
                    <KeyRound size={17} />
                    {editingSecretKey ? "Edit secret" : "New key"}
                  </span>
                  <button
                    className="icon-button"
                    type="button"
                    onClick={() => setSecretEditorOpen(false)}
                    aria-label="Close editor"
                    title="Close"
                  >
                    <X size={15} />
                  </button>
                </div>
                <form onSubmit={writeSecret} className="detail-form">
                  <label>
                    Key
                    <input
                      value={secretKey}
                      onChange={(event) => setSecretKey(event.target.value.toUpperCase())}
                      placeholder="DATABASE_URL"
                      disabled={Boolean(editingSecretKey)}
                      required
                    />
                  </label>
                  <label>
                    Value
                    <textarea
                      value={secretValue}
                      onChange={(event) => setSecretValue(event.target.value)}
                      placeholder="postgres://..."
                      required
                    />
                  </label>
                  <label>
                    Commit message
                    <input
                      value={secretMessage}
                      onChange={(event) => setSecretMessage(event.target.value)}
                      placeholder="rotate database credentials"
                    />
                  </label>
                  {!selectedEnv && (
                    <div className="notice muted">Create an environment before saving secrets.</div>
                  )}
                  <button className="primary" disabled={busy}>
                    {busy ? "Saving..." : editingSecretKey ? "Save changes" : "Create key"}
                  </button>
                </form>
              </section>
            )}
          </div>
        )}

        {view === "import" && canWriteSecrets && (
          <div className="content-grid">
            <section className="panel main-panel import-panel">
              <div className="panel-title">
                <Upload size={17} />
                Dotenv import
              </div>
              <form onSubmit={importDotenv} className="detail-form">
                <label>
                  Dotenv content
                  <textarea
                    className="dotenv-textarea"
                    value={dotenvText}
                    onChange={(event) => {
                      setDotenvText(event.target.value);
                      setImportResult("");
                    }}
                    placeholder={'DATABASE_URL="postgres://..."\nAPI_KEY=secret\nexport REDIS_URL=redis://cache'}
                    required
                  />
                </label>
                <label>
                  Commit message
                  <input
                    value={dotenvMessage}
                    onChange={(event) => setDotenvMessage(event.target.value)}
                    placeholder="import dotenv"
                  />
                </label>
                {!selectedEnv && (
                  <div className="notice muted">Create an environment before importing secrets.</div>
                )}
                {importResult && <div className="notice success">{importResult}</div>}
                <div className="form-actions">
                  <button className="compact-button ghost" type="button" onClick={previewDotenv} disabled={busy}>
                    Preview
                  </button>
                  <button className="primary" disabled={busy}>
                    {busy ? "Importing..." : "Import secrets"}
                  </button>
                </div>
              </form>
            </section>

            <section className="panel side-panel">
              <div className="panel-title">
                <KeyRound size={17} />
                Parsed preview
              </div>
              <div className="preview-list">
                {dotenvPreview.entries.slice(0, 12).map((entry) => (
                  <div key={entry.key} className="preview-row">
                    <strong>{entry.key}</strong>
                    <code>{mask(entry.value)}</code>
                  </div>
                ))}
                {dotenvPreview.entries.length > 12 && (
                  <span className="preview-more">+{dotenvPreview.entries.length - 12} more</span>
                )}
                {dotenvPreview.errors.map((previewError) => (
                  <div key={previewError} className="notice error">
                    {previewError}
                  </div>
                ))}
                {!dotenvText.trim() && (
                  <div className="notice muted">Paste KEY=value lines to preview them here.</div>
                )}
                {importPreview && (
                  <div className="notice success">
                    {importPreview.new_count} new · {importPreview.changed_count} changed ·{" "}
                    {importPreview.unchanged_count} unchanged
                  </div>
                )}
                {importPreview?.rows.slice(0, 12).map((row) => (
                  <div key={`preview-${row.key}`} className="preview-row">
                    <strong>{row.key}</strong>
                    <span className={`role-chip ${row.status}`}>{row.status}</span>
                  </div>
                ))}
              </div>
            </section>
          </div>
        )}

        {view === "history" && (
          <section className="panel full-panel">
            <div className="panel-title">
              <Clock3 size={17} />
              {(selectedSecretRow?.key ?? selectedSecret) || "History"}
            </div>
            <div className="timeline">
              {history.map((revision) => (
                <article key={`${revision.commit_id}-${revision.version}`} className="timeline-row">
                  <div className={`status-dot ${revision.action}`}></div>
                  <div>
                    <div className="timeline-head">
                      <strong>v{revision.version}</strong>
                      <span>{revision.action}</span>
                      <time>{formatDate(revision.created_at)}</time>
                    </div>
                    <p>{revision.message}</p>
                    <code>{revision.value ? mask(revision.value) : "deleted"}</code>
                    <small>{revision.actor_email}</small>
                  </div>
                </article>
              ))}
            </div>
          </section>
        )}

        {view === "commits" && (
          <div className={selectedCommit ? "content-grid" : "single-panel-grid"}>
            <section className="panel main-panel">
              <div className="panel-title">
                <Activity size={17} />
                Commits
              </div>
              <div className="commit-list">
                {commits.map((commit) => (
                  <article
                    key={commit.id}
                    className={selectedCommit?.id === commit.id ? "commit-row active" : "commit-row"}
                  >
                    <GitCommitHorizontal size={18} />
                    <div>
                      <strong>{commit.message}</strong>
                      <span>
                        {commit.short_id} · {commit.actor_email} · {formatDate(commit.created_at)} ·{" "}
                        {commit.environment}
                      </span>
                    </div>
                    <div className="commit-key-list">
                      {commit.changed_keys.map((key) => (
                        <code key={`${commit.id}-${key}`}>{key}</code>
                      ))}
                    </div>
                    <div className="commit-actions">
                      <button className="compact-button ghost" type="button" onClick={() => openCommit(commit)}>
                        Details
                      </button>
                      {canWriteSecrets && (
                        <button className="danger-button small" type="button" onClick={() => revertCommit(commit)}>
                          Revert
                        </button>
                      )}
                    </div>
                  </article>
                ))}
              </div>
            </section>

            {selectedCommit && (
              <section className="panel side-panel">
                <div className="panel-title split-title">
                  <span>
                    <GitCommitHorizontal size={17} />
                    {selectedCommit.short_id}
                  </span>
                  <button
                    className="icon-button"
                    type="button"
                    onClick={() => setSelectedCommit(null)}
                    aria-label="Close commit details"
                    title="Close"
                  >
                    <X size={15} />
                  </button>
                </div>
                <div className="commit-detail-head">
                  <strong>{selectedCommit.message}</strong>
                  <span>
                    {selectedCommit.actor_email} · {formatDate(selectedCommit.created_at)}
                  </span>
                  <code>{selectedCommit.id}</code>
                </div>
                <div className="commit-change-list">
                  {selectedCommit.changes.map((change) => (
                    <article key={`${selectedCommit.id}-${change.key}`} className="commit-change-row">
                      <div className="timeline-head">
                        <strong>{change.key}</strong>
                        <span>{change.action}</span>
                        <span>v{change.version}</span>
                      </div>
                      <div className="diff-grid">
                        <code className="diff-old">
                          - {change.before_value ? mask(change.before_value) : "missing"}
                        </code>
                        <code className="diff-new">
                          + {change.after_value ? mask(change.after_value) : "deleted"}
                        </code>
                      </div>
                    </article>
                  ))}
                </div>
              </section>
            )}
          </div>
        )}

        {view === "members" && canManageProject && (
          <div className="content-grid">
            <section className="panel main-panel">
              <div className="panel-title">
                <Shield size={17} />
                Members
              </div>
              <div className="member-list">
                {members.map((member) => (
                  <article key={member.user_id} className="member-row">
                    <div>
                      <strong>{member.email}</strong>
                    </div>
                    <span className={`role-chip ${member.role}`}>{member.role}</span>
                    {canRemoveMember(member) && (
                      <button
                        className="icon-button danger"
                        type="button"
                        onClick={() => setPendingRemoval({ type: "member", member })}
                        aria-label={`Remove ${member.email}`}
                        title="Remove member"
                      >
                        <UserMinus size={15} />
                      </button>
                    )}
                  </article>
                ))}
              </div>
            </section>
            <section className="panel side-panel">
              <div className="panel-title">
                <UserPlus size={17} />
                Invite member
              </div>
              <form onSubmit={inviteMember} className="detail-form">
                <label>
                  Email
                  <input
                    value={memberEmail}
                    onChange={(event) => setMemberEmail(event.target.value)}
                    placeholder="teammate@example.com"
                    inputMode="email"
                    type="text"
                    required
                  />
                </label>
                <label>
                  Role
                  <select
                    value={memberRole}
                    onChange={(event) => setMemberRole(event.target.value as Member["role"])}
                  >
                    {roles.map((role) => (
                      <option key={role}>{role}</option>
                    ))}
                  </select>
                </label>
                <button className="primary" disabled={busy}>
                  Send invitation
                </button>
              </form>
              {createdInvitation && (
                <div className="notice success token-secret-box">
                  <strong>Invitation link</strong>
                  <code>{`${window.location.origin}/invitations/${createdInvitation.token}`}</code>
                  <button
                    className="compact-button"
                    type="button"
                    onClick={() =>
                      navigator.clipboard.writeText(
                        `${window.location.origin}/invitations/${createdInvitation.token}`,
                      )
                    }
                  >
                    Copy
                  </button>
                </div>
              )}
              <div className="settings-divider"></div>
              <div className="panel-title">
                <Mail size={17} />
                Pending invitations
              </div>
              <div className="settings-list token-list">
                {invitations
                  .filter((invitation) => !invitation.accepted_at && !invitation.revoked_at)
                  .map((invitation) => (
                    <article key={invitation.id} className="settings-row">
                      <div>
                        <strong>{invitation.email}</strong>
                        <span>
                          {invitation.role} · expires {formatDate(invitation.expires_at)}
                        </span>
                      </div>
                      <button
                        className="icon-button danger"
                        type="button"
                        onClick={() => revokeInvitation(invitation.id)}
                        aria-label={`Revoke invitation for ${invitation.email}`}
                        title="Revoke invitation"
                      >
                        <X size={15} />
                      </button>
                    </article>
                  ))}
                {invitations.filter((invitation) => !invitation.accepted_at && !invitation.revoked_at).length ===
                  0 && <div className="notice muted">No pending invitations.</div>}
              </div>
            </section>
          </div>
        )}

        {view === "compare" && canReadSecrets && (
          <section className="panel full-panel">
            <div className="panel-title">
              <Activity size={17} />
              Compare environments
            </div>
            <div className="toolbar">
              <span className="breadcrumb">{selectedEnv || "source"}</span>
              <select
                value={compareTarget}
                onChange={(event) => setCompareTarget(event.target.value)}
              >
                {environments
                  .filter((environment) => environment.slug !== selectedEnv)
                  .map((environment) => (
                    <option key={environment.id} value={environment.slug}>
                      {environment.slug}
                    </option>
                  ))}
              </select>
              {canWriteSecrets && compareTarget && (
                <>
                  <select
                    value={syncMode}
                    onChange={(event) => setSyncMode(event.target.value as EnvironmentSyncMode)}
                    title="Sync mode"
                  >
                    <option value="changed">Changed and missing</option>
                    <option value="missing">Missing only</option>
                    <option value="all">All source keys</option>
                  </select>
                  <input
                    className="toolbar-input"
                    value={syncMessage}
                    onChange={(event) => setSyncMessage(event.target.value)}
                    placeholder={`sync ${selectedEnv} to ${compareTarget}`}
                  />
                  <button
                    className="primary compact-primary"
                    type="button"
                    onClick={syncEnvironment}
                    disabled={busy || !environmentCompare?.rows.some((row) => row.status !== "same")}
                  >
                    <RefreshCw size={15} />
                    Sync target
                  </button>
                </>
              )}
            </div>
            {environmentCompare && (
              <div className="settings-list">
                {environmentCompare.rows.map((row) => (
                  <article key={row.key} className="settings-row compare-row">
                    <div>
                      <strong>{row.key}</strong>
                      <span>
                        {row.status}
                        {row.required ? " · required" : ""}
                      </span>
                    </div>
                    <code>{row.source_value ? mask(row.source_value) : "missing"}</code>
                    <code>{row.target_value ? mask(row.target_value) : "missing"}</code>
                  </article>
                ))}
              </div>
            )}
          </section>
        )}

        {view === "audit" && canManageProject && (
          <section className="panel full-panel">
            <div className="panel-title">
              <Clock3 size={17} />
              Audit log
            </div>
            <div className="timeline">
              {auditEvents.map((event) => (
                <article key={event.id} className="timeline-row">
                  <div className="status-dot update"></div>
                  <div>
                    <div className="timeline-head">
                      <strong>{event.action}</strong>
                      <span>{event.target_type}</span>
                      <time>{formatDate(event.created_at)}</time>
                    </div>
                    <p>{event.target}</p>
                    <small>{event.actor_email ?? "system"}{event.detail ? ` · ${event.detail}` : ""}</small>
                  </div>
                </article>
              ))}
              {auditEvents.length === 0 && <div className="notice muted">No audit events yet.</div>}
            </div>
          </section>
        )}

        {view === "project-settings" && !canManageProject && (
          <section className="panel full-panel">
            <div className="notice muted">Your project role cannot manage project settings.</div>
          </section>
        )}

        {view === "project-settings" && canManageProject && (
          <div className="content-grid">
            <section className="panel main-panel">
              <div className="panel-title">
                <Settings size={17} />
                Project settings
              </div>
              <div className="settings-summary">
                <div>
                  <span>Name</span>
                  <strong>{activeProject?.name ?? selectedProject}</strong>
                </div>
                <div>
                  <span>Slug</span>
                  <code>{activeProject?.slug ?? selectedProject}</code>
                </div>
                <div>
                  <span>Your role</span>
                  <span className={`role-chip ${activeRole}`}>{activeRole}</span>
                </div>
              </div>

              <div className="settings-divider"></div>

              <div className="panel-title">
                <Fingerprint size={17} />
                Repos
              </div>
              <form onSubmit={createRepository} className="detail-form compact-settings-form">
                <label>
                  Name
                  <input
                    value={repoName}
                    onChange={(event) => {
                      setRepoName(event.target.value);
                      setRepoSlug(slugify(event.target.value));
                    }}
                    placeholder="Backend"
                    required
                  />
                </label>
                <label>
                  Slug
                  <input
                    value={repoSlug}
                    onChange={(event) => setRepoSlug(event.target.value)}
                    placeholder="backend"
                    required
                  />
                </label>
                <button className="compact-button" disabled={busy}>
                  <Plus size={15} />
                  Add repo
                </button>
              </form>

              <div className="settings-list">
                {repositories.map((repo) => (
                  <article key={repo.id} className="settings-row">
                    <div>
                      <strong>{repo.name}</strong>
                      <span>{repo.slug}</span>
                    </div>
                    <span className={repo.slug === selectedRepo ? "role-chip developer" : "role-chip viewer"}>
                      {repo.slug === selectedRepo ? "active" : "repo"}
                    </span>
                  </article>
                ))}
                {repositories.length === 0 && <div className="notice muted">No repos yet.</div>}
              </div>

              <div className="settings-divider"></div>

              <div className="panel-title">
                <KeyRound size={17} />
                Environments{activeRepo ? ` · ${activeRepo.slug}` : ""}
              </div>
              <form onSubmit={createEnvironment} className="detail-form compact-settings-form">
                <label>
                  Name
                  <input
                    value={envName}
                    onChange={(event) => {
                      setEnvName(event.target.value);
                      setEnvSlug(slugify(event.target.value));
                    }}
                    placeholder="Production"
                    required
                  />
                </label>
                <label>
                  Slug
                  <input
                    value={envSlug}
                    onChange={(event) => setEnvSlug(event.target.value)}
                    placeholder="prod"
                    required
                  />
                </label>
                <button className="compact-button" disabled={busy}>
                  <Plus size={15} />
                  Add environment
                </button>
              </form>

              <div className="settings-list">
                {environments.map((environment) => (
                  <article key={environment.id} className="settings-row">
                    <div>
                      <strong>{environment.name}</strong>
                      <span>{environment.slug}</span>
                    </div>
                    <button
                      className="icon-button danger"
                      type="button"
                      onClick={() => setPendingRemoval({ type: "environment", env: environment })}
                      aria-label={`Delete environment ${environment.slug}`}
                      title="Delete environment"
                    >
                      <Trash2 size={15} />
                    </button>
                  </article>
                ))}
                {environments.length === 0 && (
                  <div className="notice muted">No environments yet.</div>
                )}
              </div>

              <div className="settings-divider"></div>

              <div className="panel-title">
                <Shield size={17} />
                Required keys
              </div>
              <form onSubmit={upsertRequiredSecret} className="detail-form compact-settings-form">
                <label>
                  Key
                  <input
                    value={requiredKey}
                    onChange={(event) => setRequiredKey(event.target.value.toUpperCase())}
                    placeholder="DATABASE_URL"
                    required
                  />
                </label>
                <label>
                  Description
                  <input
                    value={requiredDescription}
                    onChange={(event) => setRequiredDescription(event.target.value)}
                    placeholder="Used by API"
                  />
                </label>
                <button className="compact-button" disabled={busy}>
                  <Plus size={15} />
                  Add key
                </button>
              </form>
              <div className="settings-list">
                {requiredSecrets.map((required) => (
                  <article key={required.id} className="settings-row">
                    <div>
                      <strong>{required.key}</strong>
                      <span>{required.description || "No description"}</span>
                    </div>
                    <button
                      className="icon-button danger"
                      type="button"
                      onClick={() => removeRequiredSecret(required.key)}
                      aria-label={`Delete required key ${required.key}`}
                      title="Delete required key"
                    >
                      <Trash2 size={15} />
                    </button>
                  </article>
                ))}
                {requiredSecrets.length === 0 && (
                  <div className="notice muted">No required keys yet.</div>
                )}
              </div>
            </section>

            <section className="panel side-panel">
              <div className="panel-title">
                <AlertTriangle size={17} />
                Danger zone
              </div>
              {canManageOwners ? (
                <div className="danger-zone">
                  <p>Delete this project and everything inside it.</p>
                  <button
                    className="danger-button"
                    type="button"
                    onClick={() => activeProject && setPendingRemoval({ type: "project", project: activeProject })}
                    disabled={!activeProject || busy}
                  >
                    Delete project
                  </button>
                </div>
              ) : (
                <div className="notice muted">Only project owners can delete the project.</div>
              )}
            </section>
          </div>
        )}
      </section>

      {pendingRemoval && (
        <div
          className="modal-backdrop"
          role="presentation"
          onMouseDown={(event) => {
            if (event.target === event.currentTarget) {
              setPendingRemoval(null);
            }
          }}
        >
          <section
            className="confirm-dialog"
            role="dialog"
            aria-modal="true"
            aria-labelledby="confirm-remove-title"
          >
            <div className="confirm-icon">
              <AlertTriangle size={20} />
            </div>
            <div className="confirm-copy">
              <h3 id="confirm-remove-title">{pendingRemovalTitle(pendingRemoval)}</h3>
              <p>{pendingRemovalCopy(pendingRemoval)}</p>
            </div>
            <div className="confirm-actions">
              <button
                type="button"
                className="compact-button ghost"
                onClick={() => setPendingRemoval(null)}
              >
                Cancel
              </button>
              <button type="button" className="danger-button" onClick={confirmRemoval} disabled={busy}>
                {busy ? "Working..." : pendingRemovalAction(pendingRemoval)}
              </button>
            </div>
          </section>
        </div>
      )}
    </main>
  );
}
