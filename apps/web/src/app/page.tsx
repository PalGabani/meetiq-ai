"use client";

import { FormEvent, useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  ArrowLeft, Check, ChevronRight, CircleHelp, Clock3, FileAudio, LayoutDashboard,
  ListChecks, LoaderCircle, LogOut, Pencil, Save, Search, Settings, Upload, Video, X, Zap,
} from "lucide-react";
import {
  Action, ApiError, Job, Meeting, actions as fetchActions, audioUrl, beginUpload,
  createMeeting, deleteMeeting, insights, latestJob, login, meetingDetail, me, meetings as fetchMeetings,
  processMeeting, register, retryJob, search as searchMeetings, transcript, transcriptRevisions,
  updateAction, updateTranscript, workspaces,
} from "@/lib/api";

type UserProfile = { id: string; email: string; name: string };
type Workspace = { id: string; name: string; role: string };
type PageName = "Overview" | "Meetings" | "Actions" | "Search" | "Settings" | "Meeting";
type SearchResult = { meeting_id: string; title: string; excerpt: string; segment_id: string; start_ms: number };

const navigation = [
  { name: "Overview" as const, icon: LayoutDashboard },
  { name: "Meetings" as const, icon: Video },
  { name: "Actions" as const, icon: ListChecks },
  { name: "Search" as const, icon: Search },
  { name: "Settings" as const, icon: Settings },
];

const activeStatuses = new Set(["QUEUED", "TRANSCRIBING", "EXTRACTING"]);
const terminalActions = new Set(["done", "cancelled"]);

export default function Page() {
  const [user, setUser] = useState<UserProfile | null>(null);
  const [workspace, setWorkspace] = useState<Workspace | null>(null);
  const [page, setPage] = useState<PageName>("Overview");
  const [meetings, setMeetings] = useState<Meeting[]>([]);
  const [actions, setActions] = useState<Action[]>([]);
  const [selected, setSelected] = useState<Meeting | null>(null);
  const [authReady, setAuthReady] = useState(false);
  const [loadingData, setLoadingData] = useState(true);
  const [dataError, setDataError] = useState("");
  const [showUpload, setShowUpload] = useState(false);
  const sessionGeneration = useRef(0);

  const logout = useCallback(() => {
    sessionGeneration.current += 1;
    sessionStorage.removeItem("meetiq-access-token");
    setUser(null);
    setWorkspace(null);
    setMeetings([]);
    setActions([]);
    setSelected(null);
    setPage("Overview");
  }, []);

  useEffect(() => {
    let active = true;
    const token = sessionStorage.getItem("meetiq-access-token");
    if (!token) {
      const timer = setTimeout(() => { if (active) setAuthReady(true); }, 0);
      return () => { active = false; clearTimeout(timer); };
    }
    me()
      .then((profile) => { if (active) setUser(profile); })
      .catch((error: unknown) => {
        sessionStorage.removeItem("meetiq-access-token");
        if (active && (!(error instanceof ApiError) || error.status !== 401)) {
          setDataError(error instanceof Error ? error.message : "Could not restore your session");
        }
      })
      .finally(() => { if (active) setAuthReady(true); });
    return () => { active = false; };
  }, []);

  const refresh = useCallback(async () => {
    const generation = sessionGeneration.current;
    try {
      let workspaceId = workspace?.id;
      if (!workspaceId) {
        const available = await workspaces();
        if (generation !== sessionGeneration.current) return;
        const first = available.items[0];
        if (!first) throw new Error("Your account does not have a workspace yet");
        setWorkspace(first);
        workspaceId = first.id;
      }
      const [meetingResponse, actionResponse] = await Promise.all([
        fetchMeetings(workspaceId),
        fetchActions(workspaceId),
      ]);
      if (generation !== sessionGeneration.current) return;
      setMeetings(meetingResponse.items);
      setActions(actionResponse.items);
      setDataError("");
    } catch (error) {
      if (error instanceof ApiError && error.status === 401) {
        logout();
        return;
      }
      throw error;
    }
  }, [workspace, logout]);

  useEffect(() => {
    if (!user) return;
    let active = true;
    const timer = setTimeout(() => {
      refresh()
        .catch((error: unknown) => {
          if (active) setDataError(error instanceof Error ? error.message : "Could not load workspace");
        })
        .finally(() => { if (active) setLoadingData(false); });
    }, 0);
    return () => { active = false; clearTimeout(timer); };
  }, [user, refresh]);

  const hasActiveJobs = meetings.some((meeting) => activeStatuses.has(meeting.status));
  useEffect(() => {
    if (!user || !hasActiveJobs) return;
    let stopped = false;
    let timer: ReturnType<typeof setTimeout>;
    let delay = 3000;
    const poll = async () => {
      try {
        await refresh();
        delay = 3000;
      } catch (error) {
        setDataError(error instanceof Error ? error.message : "Could not refresh meeting status");
        delay = Math.min(delay * 2, 30000);
      }
      if (!stopped) timer = setTimeout(poll, delay);
    };
    timer = setTimeout(poll, delay);
    return () => { stopped = true; clearTimeout(timer); };
  }, [user, hasActiveJobs, refresh]);

  const authenticate = async (token: string) => {
    sessionGeneration.current += 1;
    sessionStorage.setItem("meetiq-access-token", token);
    try {
      setLoadingData(true);
      setUser(await me());
      setDataError("");
    } catch (error) {
      sessionStorage.removeItem("meetiq-access-token");
      throw error;
    }
  };

  const openMeeting = (meeting: Meeting) => {
    setSelected(meeting);
    setPage("Meeting");
  };

  const openMeetingById = async (meetingId: string) => {
    const cached = meetings.find((meeting) => meeting.id === meetingId);
    if (cached) {
      openMeeting(cached);
      return;
    }
    try {
      openMeeting(await meetingDetail(meetingId));
    } catch (error) {
      setDataError(error instanceof Error ? error.message : "Could not load meeting");
    }
  };

  const choosePage = (name: PageName) => {
    setSelected(null);
    setPage(name);
  };

  const createdMeeting = (meeting: Meeting) => {
    setMeetings((current) => [meeting, ...current.filter((item) => item.id !== meeting.id)]);
  };

  const selectedMeeting = selected ? meetings.find((meeting) => meeting.id === selected.id) ?? selected : null;

  const removeMeeting = (meetingId: string) => {
    setMeetings((current) => current.filter((meeting) => meeting.id !== meetingId));
    if (selected?.id === meetingId) choosePage("Meetings");
  };

  const openActions = useMemo(
    () => actions.filter((action) => !terminalActions.has(action.status)),
    [actions],
  );
  const overdueActions = useMemo(() => {
    const today = new Date();
    today.setHours(0, 0, 0, 0);
    return openActions.filter((action) => action.due_date && new Date(`${action.due_date}T00:00:00`) < today);
  }, [openActions]);

  if (!authReady) return <LoadingScreen label="Restoring your session..." />;
  if (!user) return <AuthScreen onAuthenticated={authenticate} initialError={dataError} />;

  return (
    <div className="shell">
      <aside className="sidebar">
        <div className="brand"><div className="brand-mark"><Zap size={18} fill="currentColor" /></div><span>MeetIQ</span></div>
        <div className="nav-label">Workspace</div>
        <nav aria-label="Main navigation">
          {navigation.map(({ name, icon: Icon }) => (
            <button key={name} aria-current={page === name ? "page" : undefined} className={`nav-item ${page === name ? "active" : ""}`} onClick={() => choosePage(name)}>
              <Icon size={18} /><span>{name}</span>
            </button>
          ))}
        </nav>
        <div className="workspace">
          <div className="avatar">{initials(workspace?.name ?? user.name)}</div>
          <div><div className="workspace-name">{workspace?.name ?? "Workspace"}</div><div className="workspace-sub">{user.email}</div></div>
        </div>
      </aside>
      <main className="main">
        <header className="topbar">
          <span className="topbar-user">{user.name}</span>
          <button className="icon-btn" aria-label="Help"><CircleHelp size={17} /></button>
          <button className="icon-btn" aria-label="Sign out" onClick={logout}><LogOut size={17} /></button>
        </header>
        <div className="content">
          <div className="page-head">
            <div>
              <h1>{page === "Overview" ? `Welcome, ${user.name}` : page === "Meeting" ? selectedMeeting?.title ?? "Meeting" : page}</h1>
              <div className="subtitle">
                {page === "Overview" ? "A live view of your workspace meetings and follow-ups." :
                  page === "Meeting" ? "Transcript, processing status, and meeting insights." :
                    `Workspace ${page.toLowerCase()} and meeting intelligence.`}
              </div>
            </div>
            {page === "Meetings" || page === "Overview" ? (
              <button className="primary" onClick={() => setShowUpload(true)}><Upload size={16} /> New meeting</button>
            ) : null}
          </div>

          {dataError ? <div className="error-banner" role="alert">{dataError}<button onClick={() => void refresh().catch((e: Error) => setDataError(e.message))}>Retry</button></div> : null}
          {page === "Overview" && <Overview meetings={meetings} actions={openActions} overdue={overdueActions} loading={loadingData} openMeeting={openMeeting} onMeetings={() => choosePage("Meetings")} onActions={() => choosePage("Actions")} />}
          {page === "Meetings" && <MeetingsPage meetings={meetings} loading={loadingData} openMeeting={openMeeting} onCreate={() => setShowUpload(true)} />}
          {page === "Actions" && <ActionsPage actions={actions} meetings={meetings} onUpdated={refresh} />}
          {page === "Search" && <SearchPage workspaceId={workspace?.id ?? ""} openMeeting={openMeetingById} />}
          {page === "Settings" && <SettingsPage user={user} workspace={workspace} onLogout={logout} />}
          {page === "Meeting" && selectedMeeting && workspace && <MeetingDetail meeting={selectedMeeting} onBack={() => choosePage("Meetings")} onRefresh={refresh} onDeleted={() => removeMeeting(selectedMeeting.id)} />}
        </div>
      </main>
      {showUpload && workspace && (
        <UploadModal
          workspaceId={workspace.id}
          onClose={() => setShowUpload(false)}
          onMeetingCreated={createdMeeting}
          onMeetingDeleted={removeMeeting}
          onOpenMeeting={openMeeting}
        />
      )}
    </div>
  );
}

function AuthScreen({ onAuthenticated, initialError }: { onAuthenticated: (token: string) => Promise<void>; initialError: string }) {
  const [registerMode, setRegisterMode] = useState(false);
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [name, setName] = useState("");
  const [workspaceName, setWorkspaceName] = useState("");
  const [error, setError] = useState(initialError);
  const [busy, setBusy] = useState(false);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      const response = registerMode
        ? await register({ email, password, name, workspace_name: workspaceName })
        : await login(email, password);
      await onAuthenticated(response.access_token);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Authentication failed");
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="auth-page">
      <section className="auth-card">
        <div className="brand auth-brand"><div className="brand-mark"><Zap size={18} fill="currentColor" /></div><span>MeetIQ</span></div>
        <h1>{registerMode ? "Create your workspace" : "Welcome back"}</h1>
        <p className="subtitle">{registerMode ? "Start organizing your meeting intelligence." : "Sign in to your meeting workspace."}</p>
        <form onSubmit={submit} className="form-stack">
          {registerMode && <>
            <label>Your name<input autoComplete="name" required maxLength={120} value={name} onChange={(event) => setName(event.target.value)} /></label>
            <label>Workspace name<input required maxLength={120} value={workspaceName} onChange={(event) => setWorkspaceName(event.target.value)} /></label>
          </>}
          <label>Email<input type="email" autoComplete="email" required value={email} onChange={(event) => setEmail(event.target.value)} /></label>
          <label>Password<input type="password" autoComplete={registerMode ? "new-password" : "current-password"} minLength={registerMode ? 12 : 1} required value={password} onChange={(event) => setPassword(event.target.value)} /></label>
          {error ? <div className="form-error" role="alert">{error}</div> : null}
          <button className="primary auth-submit" disabled={busy}>{busy ? <LoaderCircle className="spin" size={16} /> : null}{registerMode ? "Create account" : "Sign in"}</button>
        </form>
        <button className="auth-switch" onClick={() => { setRegisterMode(!registerMode); setError(""); }}>
          {registerMode ? "Already have an account? Sign in" : "New to MeetIQ? Create an account"}
        </button>
      </section>
    </main>
  );
}

function Overview({
  meetings, actions, overdue, loading, openMeeting, onMeetings, onActions,
}: {
  meetings: Meeting[]; actions: Action[]; overdue: Action[]; loading: boolean;
  openMeeting: (meeting: Meeting) => void; onMeetings: () => void; onActions: () => void;
}) {
  const processing = meetings.filter((meeting) => activeStatuses.has(meeting.status)).length;
  const stats = [
    { label: "Meetings", value: loading ? "—" : String(meetings.length), detail: "In this workspace", icon: <Video size={16} /> },
    { label: "Processing", value: loading ? "—" : String(processing), detail: "Active jobs", icon: <Clock3 size={16} /> },
    { label: "Open actions", value: loading ? "—" : String(actions.length), detail: "Awaiting completion", icon: <ListChecks size={16} /> },
    { label: "Overdue", value: loading ? "—" : String(overdue.length), detail: "Known past due dates", icon: <Zap size={16} /> },
  ];
  return <>
    <div className="stats">{stats.map((stat) => <Stat key={stat.label} {...stat} />)}</div>
    <div className="grid">
      <section className="card">
        <div className="card-head"><div className="card-title">Recent meetings</div><button className="text-link" onClick={onMeetings}>View all</button></div>
        {meetings.length ? meetings.slice(0, 5).map((meeting) => <MeetingRow key={meeting.id} meeting={meeting} onClick={() => openMeeting(meeting)} />) :
          <EmptyState title="No meetings yet" detail="Create a meeting and upload a consented recording to get started." />}
      </section>
      <section className="card">
        <div className="card-head"><div className="card-title">Action follow-ups</div><button className="text-link" onClick={onActions}>View actions</button></div>
        {overdue.slice(0, 4).map((action) => <div className="activity-row" key={action.id}><div className="activity-dot overdue-dot" /><div><div className="activity-text">{action.text}</div><div className="activity-meta">{action.owner ?? "Unassigned"} · Due {action.due_date ?? "No date"}</div></div></div>)}
        {!overdue.length && <EmptyState title="You're up to date" detail={actions.length ? "No open actions are past their due date." : "Approved action items will appear here."} compact />}
      </section>
    </div>
  </>;
}

function Stat({ label, value, detail, icon }: { label: string; value: string; detail: string; icon: React.ReactNode }) {
  return <div className="stat-card"><div className="stat-top"><span>{label}</span><div className="stat-icon">{icon}</div></div><div className="stat-value">{value}</div><div className="stat-detail">{detail}</div></div>;
}

function MeetingRow({ meeting, onClick }: { meeting: Meeting; onClick: () => void }) {
  return <button className="meeting-row meeting-row-button" onClick={onClick}>
    <div className="meeting-icon"><FileAudio size={17} /></div>
    <div><div className="meeting-name">{meeting.title}</div><div className="meeting-meta">{formatDate(meeting.meeting_at)}</div></div>
    <Status status={meeting.status} />
    <div className="meeting-meta">{statusLabel(meeting.status)}</div>
    <ChevronRight size={15} color="#a5aea9" />
  </button>;
}

function Status({ status }: { status: string }) {
  const variant = status === "READY" ? "ready" : status === "FAILED" ? "failed" : "processing";
  return <span className={`status ${variant}`}><i className="dot" />{statusLabel(status)}</span>;
}

function MeetingsPage({ meetings, loading, openMeeting, onCreate }: {
  meetings: Meeting[]; loading: boolean; openMeeting: (meeting: Meeting) => void; onCreate: () => void;
}) {
  const [query, setQuery] = useState("");
  const filtered = meetings.filter((meeting) => meeting.title.toLowerCase().includes(query.toLowerCase()));
  return <>
    <div className="toolbar"><div className="searchbox"><Search size={16} /><input aria-label="Search meetings" placeholder="Search meetings" value={query} onChange={(event) => setQuery(event.target.value)} /></div><button className="secondary" onClick={onCreate}><Upload size={15} /> New meeting</button></div>
    <section className="card">
      {filtered.map((meeting) => <MeetingRow key={meeting.id} meeting={meeting} onClick={() => openMeeting(meeting)} />)}
      {!loading && !filtered.length && <EmptyState title={query ? "No matching meetings" : "No meetings yet"} detail={query ? "Try another search." : "Create your first meeting and add a recording."} />}
      {loading && <EmptyState title="Loading meetings" detail="Fetching workspace data..." />}
    </section>
  </>;
}

function ActionsPage({ actions, meetings, onUpdated }: { actions: Action[]; meetings: Meeting[]; onUpdated: () => Promise<void> }) {
  const [error, setError] = useState("");
  const [updating, setUpdating] = useState("");
  const meetingNames = new Map(meetings.map((meeting) => [meeting.id, meeting.title]));
  async function changeStatus(actionId: string, status: string) {
    setUpdating(actionId);
    setError("");
    try {
      await updateAction(actionId, status);
      await onUpdated();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Could not update action");
    } finally {
      setUpdating("");
    }
  }
  return <>
    {error ? <div className="error-banner" role="alert">{error}</div> : null}
    <section className="card table-scroll"><table className="table"><thead><tr><th>Action</th><th>Meeting</th><th>Owner</th><th>Due date</th><th>Priority</th><th>Status</th></tr></thead>
      <tbody>{actions.map((action) => <tr key={action.id}>
        <td>{action.text}</td><td>{meetingNames.get(action.meeting_id) ?? "Meeting"}</td><td>{action.owner ?? "Unassigned"}</td><td>{action.due_date ?? "—"}</td>
        <td>{action.priority ?? "—"}</td>
        <td><select aria-label={`Status for ${action.text}`} value={action.status} disabled={updating === action.id} onChange={(event) => void changeStatus(action.id, event.target.value)}>
          <option value="open">Open</option><option value="in_progress">In progress</option><option value="done">Done</option><option value="cancelled">Cancelled</option>
        </select></td>
      </tr>)}</tbody>
    </table>{!actions.length && <EmptyState title="No action items" detail="Approved action items from processed meetings will appear here." />}</section>
  </>;
}

function SearchPage({ workspaceId, openMeeting }: { workspaceId: string; openMeeting: (meetingId: string) => void | Promise<void> }) {
  const [query, setQuery] = useState("");
  const [results, setResults] = useState<SearchResult[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!query.trim()) return;
    setBusy(true);
    setError("");
    try {
      setResults((await searchMeetings(workspaceId, query.trim())).items);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Search failed");
    } finally {
      setBusy(false);
    }
  }
  return <>
    <form className="toolbar" onSubmit={submit}><div className="searchbox searchbox-large"><Search size={17} /><input placeholder="Search meeting transcripts" value={query} onChange={(event) => setQuery(event.target.value)} /></div><button className="primary" disabled={busy}>{busy ? "Searching..." : "Search"}</button></form>
    {error ? <div className="error-banner" role="alert">{error}</div> : null}
    <section className="card">
      {results.map((result) => <button className="search-result" key={result.segment_id} onClick={() => void openMeeting(result.meeting_id)}>
        <div className="meeting-icon"><Search size={16} /></div><div><div className="meeting-name">{result.title}</div><div className="result-excerpt">{result.excerpt}</div><div className="meeting-meta">Transcript · {formatTime(result.start_ms)}</div></div><ChevronRight size={15} />
      </button>)}
      {!busy && query && !results.length && !error ? <EmptyState title="No transcript matches" detail="Try different words or process a meeting first." /> : null}
      {!query && <EmptyState title="Search your meetings" detail="Results include the meeting, transcript excerpt, and timestamp." />}
    </section>
  </>;
}

function MeetingDetail({ meeting, onBack, onRefresh, onDeleted }: {
  meeting: Meeting; onBack: () => void; onRefresh: () => Promise<void>; onDeleted: () => void;
}) {
  const audioRef = useRef<HTMLAudioElement>(null);
  const [segments, setSegments] = useState<Awaited<ReturnType<typeof transcript>>["segments"]>([]);
  const [revision, setRevision] = useState(0);
  const [history, setHistory] = useState<Awaited<ReturnType<typeof transcriptRevisions>>["items"]>([]);
  const [summary, setSummary] = useState<Awaited<ReturnType<typeof insights>> | null>(null);
  const [job, setJob] = useState<Job | null>(null);
  const [audio, setAudio] = useState("");
  const [detailError, setDetailError] = useState("");
  const [activeSegment, setActiveSegment] = useState("");
  const [busy, setBusy] = useState(false);
  const [query, setQuery] = useState("");
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [editingId, setEditingId] = useState("");
  const [editText, setEditText] = useState("");
  const [editSpeaker, setEditSpeaker] = useState("");
  const [savingEdit, setSavingEdit] = useState(false);
  const [showHistory, setShowHistory] = useState(false);
  const [historyLoading, setHistoryLoading] = useState(false);
  const loadSequence = useRef(0);

  const load = useCallback(async () => {
    const sequence = ++loadSequence.current;
    await Promise.resolve();
    if (sequence !== loadSequence.current) return;
    setDetailError("");
    setSegments([]);
    setRevision(0);
    setHistory([]);
    setSummary(null);
    setJob(null);
    setAudio("");
    try {
      const result = await transcript(meeting.id);
      if (sequence !== loadSequence.current) return;
      setSegments(result.segments);
      setRevision(result.revision);
    } catch (error) {
      if (sequence !== loadSequence.current) return;
      setDetailError(error instanceof Error ? error.message : "Could not load transcript");
    }
    if (meeting.status !== "DRAFT" && meeting.status !== "UPLOADED") {
      try {
        const latest = await latestJob(meeting.id);
        if (sequence !== loadSequence.current) return;
        setJob(latest);
      } catch (error) {
        if (sequence !== loadSequence.current) return;
        setDetailError(error instanceof Error ? error.message : "Could not load processing status");
      }
    } else {
      setJob(null);
    }
    if (meeting.status === "READY") {
      try {
        const loadedSummary = await insights(meeting.id);
        if (sequence !== loadSequence.current) return;
        setSummary(loadedSummary);
      } catch (error) {
        if (sequence !== loadSequence.current) return;
        setDetailError(error instanceof Error ? error.message : "Could not load insights");
      }
    } else {
      setSummary(null);
    }
    if (meeting.status !== "DRAFT") {
      try {
        const signedAudio = await audioUrl(meeting.id);
        if (sequence !== loadSequence.current) return;
        setAudio(signedAudio.url);
      }
      catch (error) {
        if (sequence !== loadSequence.current) return;
        if (error instanceof ApiError && error.status !== 404) setDetailError(error.message);
      }
    } else {
      setAudio("");
    }
  }, [meeting.id, meeting.status]);

  useEffect(() => {
    const timer = setTimeout(() => { void load(); }, 0);
    return () => { clearTimeout(timer); loadSequence.current += 1; };
  }, [load]);

  async function startOrRetry() {
    setBusy(true);
    setDetailError("");
    try {
      if (job?.status === "FAILED") await retryJob(job.id);
      else await processMeeting(meeting.id);
      await onRefresh();
      await load();
    } catch (error) {
      setDetailError(error instanceof Error ? error.message : "Could not queue processing");
    } finally {
      setBusy(false);
    }
  }

  async function remove() {
    setDeleting(true);
    setDetailError("");
    try {
      await deleteMeeting(meeting.id);
      onDeleted();
    } catch (error) {
      setDetailError(error instanceof Error ? error.message : "Could not delete meeting");
      setDeleting(false);
    }
  }

  function beginEdit(segment: (typeof segments)[number]) {
    setEditingId(segment.id);
    setEditText(segment.text);
    setEditSpeaker(segment.speaker_label ?? "");
  }

  async function saveEdit(segmentId: string) {
    setSavingEdit(true);
    setDetailError("");
    try {
      await updateTranscript(meeting.id, revision, [{
        id: segmentId,
        text: editText,
        speaker_label: editSpeaker.trim() || null,
      }]);
      setEditingId("");
      setHistory([]);
      await load();
    } catch (error) {
      const message = error instanceof Error ? error.message : "Could not save transcript edit";
      if (error instanceof ApiError && error.status === 409) {
        await load();
        setDetailError("Transcript changed in another session. The latest version has been loaded; review and try again.");
      } else {
        setDetailError(message);
      }
    } finally {
      setSavingEdit(false);
    }
  }

  async function toggleHistory() {
    if (!showHistory && history.length === 0) {
      setHistoryLoading(true);
      try {
        const result = await transcriptRevisions(meeting.id);
        setHistory(result.items);
      } catch (error) {
        setDetailError(error instanceof Error ? error.message : "Could not load transcript history");
        setHistoryLoading(false);
        return;
      }
      setHistoryLoading(false);
    }
    setShowHistory((visible) => !visible);
  }

  const filteredSegments = segments.filter((segment) => segment.text.toLowerCase().includes(query.toLowerCase()));
  function showEvidence(id: string) {
    const segment = segments.find((item) => item.id === id);
    if (!segment) return;
    jumpTo(segment.start_ms);
  }
  function jumpTo(startMs: number) {
    if (audioRef.current) {
      audioRef.current.currentTime = startMs / 1000;
      void audioRef.current.play();
    }
    const segment = segments.find((item) => item.start_ms === startMs);
    if (segment) setActiveSegment(segment.id);
  }

  return <div className="detail-layout">
    <div className="detail-main">
      <button className="back-link" onClick={onBack}><ArrowLeft size={15} /> All meetings</button>
      {detailError ? <div className="error-banner" role="alert">{detailError}<button onClick={() => void load()}>Retry</button></div> : null}
      <section className="card audio-card">
        <div className="audio-info"><div className="meeting-icon"><FileAudio size={18} /></div><div><div className="meeting-name">{meeting.title}</div><div className="meeting-meta">{formatDate(meeting.meeting_at)} · {statusLabel(meeting.status)}</div></div></div>
        {audio ? <audio ref={audioRef} controls src={audio} onTimeUpdate={() => {
          const time = (audioRef.current?.currentTime ?? 0) * 1000;
          const active = segments.find((segment) => segment.start_ms <= time && time < segment.end_ms);
          setActiveSegment(active?.id ?? "");
        }} /> : <div className="audio-placeholder">{meeting.status === "DRAFT" ? "Upload a consented recording to enable playback." : "Audio playback is not available."}</div>}
      </section>
      {meeting.status === "UPLOADED" ? <section className="card process-card"><div><div className="card-title">Recording verified</div><div className="meeting-meta">Ready for transcript processing. Mock mode creates a clearly labeled placeholder transcript.</div></div><button className="primary" disabled={busy} onClick={() => void startOrRetry()}>{busy ? "Queueing..." : "Start processing"}</button></section> : null}
      {meeting.status === "FAILED" && job ? <section className="card process-card"><div><div className="card-title">Processing failed</div><div className="meeting-meta">Reason: {job.error_code ?? "Unknown error"} · Attempt {job.attempts} of 3</div></div><button className="primary" disabled={busy || job.attempts >= 3} onClick={() => void startOrRetry()}>{busy ? "Retrying..." : "Retry processing"}</button></section> : null}
      {activeStatuses.has(meeting.status) ? <section className="card process-card"><div><div className="card-title">Processing {statusLabel(meeting.status)}</div><div className="meeting-meta">{job?.error_code ?? "Status refreshes automatically while the job is active."}</div></div><LoaderCircle className="spin" size={19} /></section> : null}

      <section className="card detail-card">
        <div className="card-head"><div><div className="card-title">Transcript <span className="revision-label">v{revision}</span></div></div><div className="transcript-tools"><button className="history-toggle" onClick={() => void toggleHistory()} disabled={historyLoading}>{historyLoading ? "Loading..." : showHistory ? "Hide history" : "History"}</button><div className="segment-search"><Search size={14} /><input aria-label="Search transcript" placeholder="Find in transcript" value={query} onChange={(event) => setQuery(event.target.value)} /></div></div></div>
        {filteredSegments.map((segment) => <div key={segment.id} className="transcript-row">
          {editingId === segment.id ? <>
            <span className="segment-time">{formatTime(segment.start_ms)}</span>
            <div className="segment-editor">
              <input aria-label="Speaker label" placeholder="Unknown speaker" value={editSpeaker} onChange={(event) => setEditSpeaker(event.target.value)} />
              <textarea aria-label="Transcript text" value={editText} onChange={(event) => setEditText(event.target.value)} rows={3} />
              <div className="editor-actions"><button className="secondary" disabled={savingEdit} onClick={() => setEditingId("")}>Cancel</button><button className="primary" disabled={savingEdit || !editText.trim()} onClick={() => void saveEdit(segment.id)}><Save size={13} />{savingEdit ? "Saving..." : "Save revision"}</button></div>
            </div>
          </> : <>
            <button className={`transcript-segment ${activeSegment === segment.id ? "segment-active" : ""}`} onClick={() => jumpTo(segment.start_ms)}>
              <span className="segment-time">{formatTime(segment.start_ms)}</span><span className="segment-copy"><b>{segment.speaker_label ?? "Unknown speaker"}</b>{segment.text}</span>
            </button>
            <button className="transcript-edit" aria-label="Edit transcript segment" onClick={() => beginEdit(segment)} disabled={meeting.status !== "READY"}><Pencil size={14} /></button>
          </>}
        </div>)}
        {!filteredSegments.length && <EmptyState title={segments.length ? "No transcript matches" : "Transcript not ready"} detail={segments.length ? "Try another search term." : "When processing finishes, timestamped segments will appear here."} compact />}
        {showHistory ? <div className="revision-history" aria-label="Transcript revision history">{history.map((item) => <details key={item.version}><summary>Version {item.version} · {new Date(item.created_at).toLocaleString()}</summary><div className="revision-snapshot">{item.segments.map((entry) => <p key={entry.id}><b>{entry.speaker_label ?? "Unknown speaker"}:</b> {entry.text}</p>)}</div></details>)}</div> : null}
      </section>
    </div>
    <aside className="detail-aside">
      <section className="card">
        <div className="card-head"><div className="card-title">Summary</div></div>
        <div className="insight-body">
          {summary ? <><p>{summary.summary}</p>{summary.topics.length > 0 && <div className="topic-list">{summary.topics.map((topic) => <span className="topic" key={topic}>{topic}</span>)}</div>}{summary.insights_stale ? <div className="stale-note" role="status">Transcript edited after this draft. Insights need regeneration before use.</div> : null}<div className="demo-note">Provider: {summary.provider}. Review output before use.</div></> :
            <div className="meeting-meta">Evidence-linked summary will appear after successful extraction.</div>}
        </div>
      </section>
      <section className="card">
        <div className="card-head"><div className="card-title">Decisions</div></div>
        <InsightList items={summary?.decisions ?? []} empty="No decisions extracted." onEvidence={showEvidence} />
      </section>
      <section className="card">
        <div className="card-head"><div className="card-title">Actions</div></div>
        <InsightList items={summary?.actions ?? []} empty="No actions extracted." onEvidence={showEvidence} />
      </section>
      <section className="card">
        <div className="card-head"><div className="card-title">Risks & questions</div></div>
        <InsightList items={[...(summary?.risks ?? []), ...(summary?.open_questions ?? [])]} empty="No risks or open questions." onEvidence={showEvidence} />
      </section>
      <button className="secondary delete-meeting" onClick={() => setConfirmDelete(true)}><X size={15} /> Delete meeting</button>
      {confirmDelete ? <div className="confirm-box"><span>Delete this meeting and its stored audio?</span><button className="secondary" onClick={() => setConfirmDelete(false)}>Cancel</button><button className="danger-btn" disabled={deleting} onClick={() => void remove()}>{deleting ? "Deleting..." : "Delete"}</button></div> : null}
    </aside>
  </div>;
}

function InsightList({ items, empty, onEvidence }: {
  items: { text: string; evidence_segment_ids: string[] }[]; empty: string; onEvidence: (id: string) => void;
}) {
  if (!items.length) return <div className="insight-body muted">{empty}</div>;
  return <div className="insight-body">{items.map((item, index) => <div className="insight-item" key={`${item.text}-${index}`}>
    <div>{item.text}</div><div className="evidence-links">{item.evidence_segment_ids.map((id) => <button key={id} className="evidence-link" onClick={() => onEvidence(id)}><Check size={12} /> Evidence</button>)}</div>
  </div>)}</div>;
}

function UploadModal({ workspaceId, onClose, onMeetingCreated, onMeetingDeleted, onOpenMeeting }: {
  workspaceId: string; onClose: () => void; onMeetingCreated: (meeting: Meeting) => void;
  onMeetingDeleted: (meetingId: string) => void; onOpenMeeting: (meeting: Meeting) => void;
}) {
  const [title, setTitle] = useState("");
  const [meetingDate, setMeetingDate] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [consent, setConsent] = useState(false);
  const [meeting, setMeeting] = useState<Meeting | null>(null);
  const [uploaded, setUploaded] = useState(false);
  const [progress, setProgress] = useState(0);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const xhrRef = useRef<XMLHttpRequest | null>(null);

  async function upload(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!file || !consent) return;
    if (file.size > 100 * 1024 * 1024) {
      setError("Recording exceeds the 100 MB upload limit.");
      return;
    }
    setBusy(true);
    setError("");
    let created: Meeting | null = null;
    try {
      created = await createMeeting(workspaceId, title.trim(), meetingDate ? `${meetingDate}T00:00:00Z` : null);
      setMeeting(created);
      onMeetingCreated(created);
      const transfer = beginUpload(created.id, file, setProgress);
      xhrRef.current = transfer.xhr;
      await transfer.promise;
      setUploaded(true);
      onMeetingCreated({ ...created, status: "UPLOADED" });
    } catch (reason) {
      if (reason instanceof DOMException && reason.name === "AbortError") {
        if (created) {
          try { await deleteMeeting(created.id); onMeetingDeleted(created.id); }
          catch (cleanupError) { setError(cleanupError instanceof Error ? cleanupError.message : "Cancelled upload cleanup failed"); }
        } else {
          onClose();
        }
      } else {
        setError(reason instanceof Error ? reason.message : "Upload failed");
      }
    } finally {
      xhrRef.current = null;
      setBusy(false);
    }
  }

  async function startProcessing() {
    if (!meeting) return;
    setBusy(true);
    setError("");
    try {
      await processMeeting(meeting.id);
      const queued = { ...meeting, status: "QUEUED" };
      onMeetingCreated(queued);
      onClose();
      onOpenMeeting(queued);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Could not start processing");
    } finally {
      setBusy(false);
    }
  }

  return <div className="modal-backdrop" role="presentation" onMouseDown={(event) => { if (event.target === event.currentTarget && !busy) onClose(); }}>
    <section className="modal-card" role="dialog" aria-modal="true" aria-labelledby="upload-title">
      <div className="modal-head"><div><h2 id="upload-title">{uploaded ? "Recording uploaded" : "New meeting"}</h2><p className="subtitle">{uploaded ? "Verified and stored privately. Start processing when you're ready." : "Add meeting details and a consented audio recording."}</p></div><button className="icon-btn" aria-label="Close dialog" disabled={busy} onClick={onClose}><X size={17} /></button></div>
      {!uploaded ? <form onSubmit={upload} className="form-stack">
        <label>Meeting title<input required maxLength={240} value={title} onChange={(event) => setTitle(event.target.value)} /></label>
        <label>Meeting date (optional)<input type="date" value={meetingDate} onChange={(event) => setMeetingDate(event.target.value)} /></label>
        <label className="file-picker"><span>Audio recording</span><input type="file" accept=".mp3,.wav,.m4a,audio/mpeg,audio/wav,audio/mp4" required disabled={busy} onChange={(event) => setFile(event.target.files?.[0] ?? null)} /><small>MP3, WAV, or M4A · up to 100 MB and 60 minutes</small></label>
        <label className="consent-label"><input type="checkbox" checked={consent} onChange={(event) => setConsent(event.target.checked)} />I confirm I have consent to upload and process this recording.</label>
        {busy ? <div className="upload-progress" role="progressbar" aria-valuenow={progress} aria-valuemin={0} aria-valuemax={100}><div className="progress-track"><div style={{ width: `${progress}%` }} /></div><span>{progress}% uploaded</span></div> : null}
        {error ? <div className="form-error" role="alert">{error}</div> : null}
        <div className="modal-actions"><button type="button" className="secondary" disabled={busy} onClick={onClose}>Cancel</button><button className="primary" disabled={busy || !file || !consent}>{busy ? <><LoaderCircle className="spin" size={15} /> Uploading...</> : <><Upload size={15} /> Upload recording</>}</button>{busy && <button type="button" className="danger-btn" onClick={() => xhrRef.current?.abort()}>Cancel upload</button>}</div>
      </form> : <div className="form-stack"><div className="success-panel"><Check size={18} /> {file?.name} · {formatFileSize(file?.size ?? 0)}</div>{error ? <div className="form-error" role="alert">{error}</div> : null}<div className="modal-actions"><button className="secondary" onClick={() => { onClose(); if (meeting) onOpenMeeting({ ...meeting, status: "UPLOADED" }); }}>Later</button><button className="primary" disabled={busy} onClick={() => void startProcessing()}>{busy ? "Queueing..." : "Start processing"}</button></div></div>}
    </section>
  </div>;
}

function SettingsPage({ user, workspace, onLogout }: { user: UserProfile; workspace: Workspace | null; onLogout: () => void }) {
  return <section className="card settings-card">
    <div className="card-head"><div className="card-title">Account and workspace</div></div>
    <dl className="settings-list"><div><dt>Name</dt><dd>{user.name}</dd></div><div><dt>Email</dt><dd>{user.email}</dd></div><div><dt>Workspace</dt><dd>{workspace?.name ?? "—"}</dd></div><div><dt>Role</dt><dd>{workspace?.role ?? "—"}</dd></div><div><dt>Recording retention</dt><dd>Until you delete a meeting</dd></div></dl>
    <div className="settings-note">Recordings are stored privately. Configured AI providers may receive audio or transcript content when processing is enabled.</div>
    <button className="secondary" onClick={onLogout}><LogOut size={15} /> Sign out</button>
  </section>;
}

function EmptyState({ title, detail, compact = false }: { title: string; detail: string; compact?: boolean }) {
  return <div className={`empty-state ${compact ? "empty-compact" : ""}`}><div className="empty-title">{title}</div><div className="meeting-meta">{detail}</div></div>;
}

function LoadingScreen({ label }: { label: string }) {
  return <main className="loading-screen"><LoaderCircle className="spin" size={20} /><span>{label}</span></main>;
}

function formatDate(value: string | null) {
  if (!value) return "Date not set";
  return new Intl.DateTimeFormat(undefined, { dateStyle: "medium" }).format(new Date(value));
}

function formatTime(milliseconds: number) {
  const seconds = Math.floor(milliseconds / 1000);
  return `${Math.floor(seconds / 60).toString().padStart(2, "0")}:${(seconds % 60).toString().padStart(2, "0")}`;
}

function statusLabel(status: string) {
  return status.toLowerCase().replaceAll("_", " ");
}

function initials(value: string) {
  return value.split(/\s+/).slice(0, 2).map((part) => part[0]?.toUpperCase() ?? "").join("");
}

function formatFileSize(bytes: number) {
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}
