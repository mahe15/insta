import { useEffect, useRef, useState } from "react";
import {
  NavLink,
  Route,
  Routes,
  useLocation,
  useNavigate,
} from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  ArrowRight,
  AudioLines,
  Check,
  ChevronDown,
  Command,
  Disc,
  Film,
  Folder,
  FolderOpen,
  HelpCircle,
  Images,
  Instagram,
  LayoutGrid,
  Link2,
  LockKeyhole,
  Menu,
  MessageCircle,
  Play,
  Plus,
  Scissors,
  Search,
  Send,
  Settings2,
  Sparkles,
  Square,
  Subtitles,
  Upload,
  Volume2,
  X,
  Zap,
} from "lucide-react";
import { api, setCsrf, upload, providerName } from "./api";
import type { Bootstrap, Job, Music as MusicCategory, System } from "./types";
import {
  Button,
  Field,
  IconButton,
  Modal,
  StudioContext,
  Switch,
  useStudio,
} from "./ui";
import Speed from "./Speed";
import ProjectRules, { emptyRules } from "./ProjectRules";
import XStudio from "./XStudio";
import Studio from "./Studio";
import Project from "./Project";
import Settings from "./Settings";
import YouTubeAgent from "./YouTubeAgent";
import FastCut from "./FastCut";
import ChatClips from "./ChatClips";
import InstagramHub from "./InstagramHub";
import { Carousels, MusicLibrary, Publishing } from "./Workspaces";

const navigation = [
  { path: "/", label: "Studio", icon: LayoutGrid },
  { path: "/fast-cut", label: "Fast Cut", icon: Scissors },
  { path: "/chat-clips", label: "Chat Clips", icon: MessageCircle },
  { path: "/youtube-agent", label: "YouTube Agent", icon: Film },
  { path: "/instagram", label: "Instagram Hub", icon: Instagram },
  { path: "/speed", label: "Speed Studio", icon: Zap },
  { path: "/x", label: "X Studio", icon: Send },
  { path: "/carousels", label: "Carousels", icon: Images },
  { path: "/publishing", label: "Publishing", icon: Send },
  { path: "/music", label: "Music library", icon: AudioLines },
  { path: "/settings", label: "Settings", icon: Settings2 },
];
export function Brand() {
  return (
    <div className="brand">
      <span className="brand-mark">
        <i />
        <i />
        <i />
      </span>
      <span>
        cliper<span className="brand-period">.</span>
      </span>
    </div>
  );
}

export default function App() {
  const client = useQueryClient(),
    navigate = useNavigate(),
    location = useLocation();
  const [authError, setAuthError] = useState(""),
    [key, setKey] = useState(""),
    [logging, setLogging] = useState(false);
  const boot = useQuery({
    queryKey: ["bootstrap"],
    queryFn: async () => {
      const result = await api<Bootstrap>("/bootstrap");
      setCsrf(result.csrf);
      return result;
    },
    retry: false,
  });
  const [toast, setToast] = useState<{
      message: string;
      error: boolean;
    } | null>(null),
    [newOpen, setNewOpen] = useState(false),
    [initialUrl, setInitialUrl] = useState(""),
    [searchOpen, setSearchOpen] = useState(false),
    [help, setHelp] = useState(false),
    [mobile, setMobile] = useState(false);
  const notify = (message: string, error = false) =>
    setToast({ message, error });
  const refresh = () => {
    void client.invalidateQueries();
  };
  const create = (url = "") => {
    setInitialUrl(url);
    setNewOpen(true);
  };
  async function lockStudio() {
    try {
      await api("/session", "DELETE");
      client.clear();
      window.location.assign("/");
    } catch (e) {
      notify((e as Error).message, true);
    }
  }
  const login = async (value: string) => {
    setLogging(true);
    setAuthError("");
    try {
      const result = await api<{ csrf: string }>("/session", "POST", {
        key: value,
      });
      setCsrf(result.csrf);
      setKey("");
      await boot.refetch();
    } catch (e) {
      setAuthError((e as Error).message);
    } finally {
      setLogging(false);
    }
  };
  useEffect(() => {
    const hash = new URLSearchParams(window.location.hash.slice(1));
    const token = hash.get("key");
    if (token) {
      window.history.replaceState(null, "", window.location.pathname);
      void login(token);
    }
  }, []);
  useEffect(() => {
    const expired = () => {
      client.removeQueries({ queryKey: ["bootstrap"] });
      void boot.refetch();
    };
    window.addEventListener("session-expired", expired);
    return () => window.removeEventListener("session-expired", expired);
  }, []);
  useEffect(() => {
    if (!toast) return;
    const timeout = setTimeout(
      () => setToast(null),
      toast.error ? 10000 : 5000,
    );
    return () => clearTimeout(timeout);
  }, [toast]);
  useEffect(() => {
    setMobile(false);
  }, [location.pathname]);
  useEffect(() => {
    const shortcut = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setSearchOpen((v) => !v);
      }
      if (
        e.key === "?" &&
        !(
          e.target instanceof HTMLInputElement ||
          e.target instanceof HTMLTextAreaElement
        )
      ) {
        setHelp(true);
      }
      if (document.querySelector("[role=dialog]")) return;
      if (
        e.key === "n" &&
        !(
          e.target instanceof HTMLInputElement ||
          e.target instanceof HTMLTextAreaElement ||
          e.target instanceof HTMLSelectElement
        ) &&
        !e.ctrlKey &&
        !e.metaKey
      ) {
        setNewOpen(true);
      }
    };
    window.addEventListener("keydown", shortcut);
    return () => window.removeEventListener("keydown", shortcut);
  }, []);
  const system = useQuery({
    queryKey: ["status"],
    queryFn: () => api<System>("/status"),
    enabled: !!boot.data,
    refetchInterval: 5000,
  });
  if (!boot.data)
    return (
      <div className="login-page">
        <Brand />
        <div className="login-card">
          <div className="login-icon">
            <LockKeyhole size={26} strokeWidth={1.3} />
          </div>
          <span className="eyebrow">YOUR PRIVATE PRODUCTION WORKSPACE</span>
          <h1>Welcome to your studio.</h1>
          <p>
            Great content starts with a little clarity.
            <br />
            Connect to your local CLIPER engine to get started.
          </p>
          {boot.isPending || logging ? (
            <div className="connecting">Connecting to your workspace…</div>
          ) : (
            <form
              onSubmit={(e) => {
                e.preventDefault();
                void login(key);
              }}
            >
              <Field
                label="Local access key"
                hint="Launch with scripts/start-web.ps1 to sign in automatically. Your key is also saved in data/web/access-key."
              >
                <input
                  autoComplete="off"
                  type="password"
                  value={key}
                  onChange={(e) => setKey(e.target.value)}
                  placeholder="Enter your studio access key"
                  required
                />
              </Field>
              {authError && (
                <p className="inline-error" role="alert">
                  {authError}
                </p>
              )}
              <Button variant="primary full" busy={logging} icon={ArrowRight}>
                Open studio
              </Button>
            </form>
          )}
          <small>
            <LockKeyhole size={12} /> Runs privately on this computer
          </small>
        </div>
        <p className="login-footer">
          CLIPER STUDIO <span>Ideas into impact.</span>
        </p>
      </div>
    );
  const active = navigation.find((n) =>
    n.path === "/"
      ? location.pathname === "/"
      : location.pathname.startsWith(n.path),
  );
  const status = system.data || boot.data.system;
  return (
    <StudioContext.Provider
      value={{ boot: boot.data, refresh, notify, create }}
    >
      <a href="#main" className="skip-link">
        Skip to content
      </a>
      <div className="app-shell">
        {mobile && (
          <button
            className="nav-scrim"
            aria-label="Close navigation"
            onClick={() => setMobile(false)}
          />
        )}
        <aside className={`sidebar ${mobile ? "mobile-open" : ""}`}>
          <NavLink to="/" aria-label="CLIPER Studio home">
            <Brand />
          </NavLink>
          <div className="workspace-switch">
            <span className="workspace-avatar">S</span>
            <div>
              <strong>My workspace</strong>
              <small>Personal studio</small>
            </div>
            <ChevronDown size={14} />
          </div>
          <Button
            variant="primary new-project"
            icon={Plus}
            onClick={() => create()}
          >
            New project <kbd>N</kbd>
          </Button>
          <span className="nav-label">WORKSPACE</span>
          <nav aria-label="Main navigation">
            {navigation.map(({ path, label, icon: Icon }) => (
              <NavLink
                key={path}
                end={path === "/"}
                to={path}
                className={({ isActive }) =>
                  isActive ? "nav-item selected" : "nav-item"
                }
              >
                <Icon size={18} strokeWidth={1.6} />
                <span>{label}</span>
                {path === "/carousels" && <small>F2</small>}
              </NavLink>
            ))}
          </nav>
          <div className="sidebar-bottom">
            <div className="engine-card">
              <span
                className={`status-dot ${status.engine.mode === "stopped" ? "off" : ""}`}
              />
              <strong>
                {status.engine.mode === "attached"
                  ? "Engine connected"
                  : status.engine.mode === "local"
                    ? "Engine running"
                    : "Engine paused"}
              </strong>
              <p>
                {status.device === "cuda"
                  ? "CUDA transcription"
                  : "Local transcription"}{" "}
                ·{" "}
                {status.encoder === "h264_nvenc"
                  ? "NVENC export"
                  : "CPU export"}
              </p>
              <button onClick={() => navigate("/settings?tab=system")}>
                View system <ArrowRight size={13} />
              </button>
            </div>
            <button
              className="nav-item help-button"
              onClick={() => setHelp(true)}
            >
              <HelpCircle size={18} />
              <span>Help & shortcuts</span>
              <kbd>?</kbd>
            </button>
            <button
              className="profile"
              title="Lock Studio"
              onClick={() => void lockStudio()}
            >
              <span className="profile-avatar">L</span>
              <div>
                <strong>Local workspace</strong>
                <small>Private by default</small>
              </div>
              <LockKeyhole size={14} />
            </button>
          </div>
        </aside>
        <div className="main-shell">
          <header className="topbar">
            <div className="breadcrumb">
              <IconButton
                icon={Menu}
                label="Open navigation"
                className="mobile-menu"
                onClick={() => setMobile(true)}
              />
              <span>Workspace</span>
              <span className="slash">/</span>
              <strong>
                {location.pathname.startsWith("/project/")
                  ? "Project review"
                  : active?.label || "Studio"}
              </strong>
            </div>
            <div className="topbar-actions">
              <button
                className="global-search"
                onClick={() => setSearchOpen(true)}
              >
                <Search size={15} />
                <span>Quick search</span>
                <kbd>Ctrl K</kbd>
              </button>
              <span className="local-tag">
                <span className="status-dot" />
                Local workspace
              </span>
            </div>
          </header>
          <main id="main" tabIndex={-1}>
            <Routes>
              <Route path="/" element={<Studio />} />
              <Route path="/fast-cut" element={<FastCut />} />
              <Route path="/chat-clips" element={<ChatClips />} />
              <Route path="/project/:id" element={<Project />} />
              <Route path="/speed" element={<Speed />} />
              <Route path="/x" element={<XStudio />} />
              <Route path="/carousels" element={<Carousels />} />
              <Route path="/publishing" element={<Publishing />} />
              <Route path="/music" element={<MusicLibrary />} />
              <Route path="/youtube-agent" element={<YouTubeAgent />} />
              <Route path="/instagram" element={<InstagramHub />} />
              <Route path="/settings" element={<Settings />} />
              <Route
                path="*"
                element={
                  <div className="empty-state">
                    <h1>That page isn't here.</h1>
                    <Button onClick={() => navigate("/")}>
                      Back to studio
                    </Button>
                  </div>
                }
              />
            </Routes>
          </main>
          <footer className="workspace-footer">
            <span>
              <span className="tiny-mark">▰</span> YOUR CONTENT. YOUR STUDIO.
            </span>
            <span>
              CLIPER Studio <b>1.0</b>
            </span>
          </footer>
        </div>
      </div>
      <NewProject open={newOpen} setOpen={setNewOpen} initialUrl={initialUrl} />
      <CommandMenu open={searchOpen} setOpen={setSearchOpen} />
      <Modal
        open={help}
        onOpenChange={setHelp}
        title="A little help, right here."
        description="Your engine, with room to work."
      >
        <div className="help-grid">
          <p>
            <kbd>Ctrl K</kbd> Find a project or jump to any workspace.
          </p>
          <p>
            <kbd>N</kbd> Start a new clipping project.
          </p>
          <p>
            <kbd>Esc</kbd> Close a dialog and return to your work.
          </p>
          <hr />
          <h3>One engine. Two ways to work.</h3>
          <p>
            Telegram and this workspace share saved jobs and preferences. The
            local web worker processes web-created work. When the updated
            Telegram bot owns the engine, it processes both.
          </p>
          <h3>Long streams, considered.</h3>
          <p>
            Scan depth controls how much of a long stream is examined. A
            24-minute scan is 2% of a 20-hour stream. Add focus times or
            increase the budget to explore more.
          </p>
          <h3>Publication stays deliberate.</h3>
          <p>
            Approval mode holds finished assets for review. Publish now sends
            the selected post. Auto-publish is configured separately for clips
            and carousels in Settings.
          </p>
        </div>
      </Modal>
      {toast && (
        <div
          className={`toast ${toast.error ? "error" : ""}`}
          role={toast.error ? "alert" : "status"}
        >
          {toast.error ? <HelpCircle size={18} /> : <Check size={18} />}
          <span>{toast.message}</span>
          <IconButton
            icon={X}
            label="Dismiss notification"
            onClick={() => setToast(null)}
          />
        </div>
      )}
    </StudioContext.Provider>
  );
}

function NewProject({
  open,
  setOpen,
  initialUrl,
}: {
  open: boolean;
  setOpen: (v: boolean) => void;
  initialUrl: string;
}) {
  const { boot, notify, refresh } = useStudio(),
    navigate = useNavigate();
  const [url, setUrl] = useState(initialUrl),
    [rules, setRules] = useState({ ...emptyRules }),
    [tab, setTab] = useState("link"),
    [mode, setMode] = useState(boot.preferences.clipping_mode),
    [scan, setScan] = useState(boot.preferences.scan_minutes),
    [clips, setClips] = useState(boot.preferences.clips),
    [focus, setFocus] = useState(""),
    [busy, setBusy] = useState(false),
    [file, setFile] = useState<File | null>(null),
    [error, setError] = useState("");

  const musicQuery = useQuery({
    queryKey: ["music"],
    queryFn: () => api<MusicCategory[]>("/music"),
    enabled: open,
  });
  const musicCategories = musicQuery.data || [];

  const [musicEnabled, setMusicEnabled] = useState(boot.preferences.music ?? true);
  const [musicMode, setMusicMode] = useState<"default" | "folder" | "song">("default");
  const [musicFolder, setMusicFolder] = useState<string>("");
  const [musicTrack, setMusicTrack] = useState<string>("");
  const [musicGain, setMusicGain] = useState<number>(boot.preferences.music_gain ?? 0.5);
  const [captions, setCaptions] = useState<boolean>(boot.preferences.captions ?? true);
  const [captionStyle, setCaptionStyle] = useState<string>(boot.preferences.style || "studio");
  const [fastCut, setFastCut] = useState<boolean>(boot.preferences.fast_cut ?? false);
  const [fastCutDuration, setFastCutDuration] = useState<number>(boot.preferences.fast_cut_duration ?? 90);
  const [fastCutSkipIntro, setFastCutSkipIntro] = useState<boolean>(boot.preferences.fast_cut_skip_intro ?? false);
  const [previewUrl, setPreviewUrl] = useState<string | null>(null);
  const audioRef = useRef<HTMLAudioElement | null>(null);

  function stopAudio() {
    if (audioRef.current) {
      audioRef.current.pause();
      audioRef.current.src = "";
    }
    setPreviewUrl(null);
  }

  function togglePreview(url: string) {
    if (previewUrl === url) {
      stopAudio();
    } else {
      if (!audioRef.current) {
        audioRef.current = new Audio();
        audioRef.current.onended = () => setPreviewUrl(null);
      }
      audioRef.current.src = url;
      audioRef.current.volume = Math.max(0, Math.min(1, musicGain));
      void audioRef.current.play().catch(() => {});
      setPreviewUrl(url);
    }
  }

  useEffect(() => {
    return () => {
      stopAudio();
    };
  }, []);

  useEffect(() => {
    if (open) {
      setUrl(initialUrl);
      setRules({ ...emptyRules });
      setMode(boot.preferences.clipping_mode);
      setScan(boot.preferences.scan_minutes);
      setClips(boot.preferences.clips);
      setError("");
      setFile(null);
      setFocus(boot.preferences.focus_times.map((v) => String(v)).join(" "));
      setMusicEnabled(boot.preferences.music ?? true);
      setMusicMode("default");
      setMusicFolder("");
      setMusicTrack("");
      setMusicGain(boot.preferences.music_gain ?? 0.5);
      setCaptions(boot.preferences.captions ?? true);
      setCaptionStyle(boot.preferences.style || "studio");
      setFastCut(boot.preferences.fast_cut ?? false);
      setFastCutDuration(boot.preferences.fast_cut_duration ?? 90);
      setFastCutSkipIntro(boot.preferences.fast_cut_skip_intro ?? false);
      stopAudio();
    } else {
      stopAudio();
    }
  }, [open, initialUrl]);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError("");
    stopAudio();
    try {
      let result: Job;
      const musicPrefs = {
        music: musicEnabled,
        music_gain: musicGain,
        music_folder: musicEnabled && musicMode === "folder" ? (musicFolder || null) : null,
        music_override: musicEnabled && musicMode === "folder" ? (musicFolder || null) : null,
        music_track: musicEnabled && musicMode === "song" ? (musicTrack || null) : null,
      };

      const fastCutPrefs = fastCut
        ? {
            fast_cut: true,
            fast_cut_duration: fastCutDuration,
            fast_cut_skip_intro: fastCutSkipIntro,
            layout: "four_three_hook",
          }
        : {
            fast_cut: false,
          };

      const projectPrefs = {
        captions,
        style: captionStyle,
        caption_preset: captionStyle,
        ...musicPrefs,
        ...rules,
        ...fastCutPrefs,
      };

      if (tab === "upload") {
        if (!file) throw new Error("Choose a video file first.");
        result = (await upload("/jobs/upload", file, {
          clipping_mode: "audio_first",
          scan_minutes: scan,
          clips,
          ...projectPrefs,
        })) as unknown as Job;
      } else {
        const focusTimes = focus.trim()
          ? focus
              .trim()
              .split(/[ ,]+/)
              .map((t) => {
                const p = t.split(":").map(Number);
                if (
                  p.some((v) => !Number.isFinite(v) || v < 0) ||
                  p.length > 3 ||
                  p.slice(1).some((v) => v >= 60)
                )
                  throw new Error(
                    "Use seconds, MM:SS or HH:MM:SS for focus times.",
                  );
                return p.reduce((a, v) => a * 60 + v, 0);
              })
          : [];
        result = await api<Job>("/jobs", "POST", {
          source: url,
          preferences: {
            clipping_mode: mode,
            scan_minutes: scan,
            clips,
            focus_times: focusTimes,
            ...projectPrefs,
          },
        });
      }
      refresh();
      setOpen(false);
      navigate(`/project/${result.id}`);
      notify("Project added to your production queue.");
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal
      open={open}
      onOpenChange={(v) => {
        if (!busy) {
          if (!v) stopAudio();
          setOpen(v);
        }
      }}
      title="Start with a good source."
      description="Bring a video. We'll help you find the moments worth sharing."
    >
      <form onSubmit={submit}>
        <div className="segmented intake-tabs">
          <button
            type="button"
            className={tab === "link" ? "chosen" : ""}
            onClick={() => setTab("link")}
          >
            <Link2 size={15} />
            Paste a link
          </button>
          <button
            type="button"
            className={tab === "upload" ? "chosen" : ""}
            onClick={() => setTab("upload")}
          >
            <Upload size={15} />
            Upload a video
          </button>
        </div>
        {tab === "link" ? (
          <>
            <Field label="Video or saved stream URL">
              <input
                type="url"
                placeholder="https://youtube.com/watch?v=…"
                value={url}
                onChange={(e) => setUrl(e.target.value)}
                required
                autoFocus
              />
            </Field>
            <div className="form-grid">
              <Field label="Clipping engine">
                <select value={mode} onChange={(e) => setMode(e.target.value)}>
                  <option value="audio_first">Normal / stream clipping</option>
                  <option value="gemini_browser">
                    Gemini link clipping · YouTube
                  </option>
                </select>
              </Field>
              <Field label="Clips to discover">
                <input
                  type="number"
                  min={1}
                  max={10}
                  value={clips}
                  onChange={(e) => setClips(+e.target.value)}
                />
              </Field>
            </div>
            {mode === "audio_first" && (
              <>
                <div className="form-grid">
                  <Field
                    label="Long-stream scan budget"
                    hint="Minutes examined, not the source duration."
                  >
                    <input
                      type="number"
                      min={6}
                      max={1440}
                      value={scan}
                      onChange={(e) => setScan(+e.target.value)}
                    />
                  </Field>
                  <Field
                    label="Focus timestamps"
                    hint="Optional. Separate timestamps with spaces."
                  >
                    <input
                      value={focus}
                      onChange={(e) => setFocus(e.target.value)}
                      placeholder="01:20:00 08:10:00"
                    />
                  </Field>
                </div>
                <div className="info-note">
                  <Film size={16} />
                  <span>
                    Captions first. Otherwise, scan audio windows and download
                    only selected video ranges. Partial scans can miss
                    highlights.
                  </span>
                </div>
              </>
            )}
          </>
        ) : (
          <label className="upload-zone">
            <Upload size={26} />
            <strong>{file ? file.name : "Choose a video file"}</strong>
            <span>
              MP4, MOV, MKV or WebM · up to {boot.system.max_download_mb} MB
            </span>
            <input
              type="file"
              accept=".mp4,.mov,.mkv,.webm,.m4v"
              onChange={(e) => setFile(e.target.files?.[0] || null)}
            />
          </label>
        )}

        {/* Fast Cut Feature Control */}
        <div className={`project-fast-cut-picker ${fastCut ? "enabled" : ""}`}>
          <div className="project-fast-cut-header">
            <span className="project-fast-cut-title">
              <Scissors size={16} />
              <span>Fast Cut (Sequential Parts)</span>
            </span>
            <Switch
              label="Enable Fast Cut"
              checked={fastCut}
              onChange={setFastCut}
            />
          </div>

          {fastCut && (
            <div className="fast-cut-content">
              <div className="form-grid">
                <Field
                  label="Clip duration (seconds)"
                  hint="Cuts video into sequential parts (default: 90s)."
                >
                  <input
                    type="number"
                    min={10}
                    max={600}
                    step={5}
                    value={fastCutDuration}
                    onChange={(e) => setFastCutDuration(Math.max(10, Math.min(600, +e.target.value)))}
                  />
                </Field>
                <div className="skip-intro-box">
                  <Switch
                    label="Skip first 3 min"
                    description="Skip first 180s (3 min) before cutting"
                    checked={fastCutSkipIntro}
                    onChange={setFastCutSkipIntro}
                  />
                </div>
              </div>
              <div className="fast-cut-info-banner">
                <span className="fast-cut-chip">4:3 Aspect Ratio</span>
                <span className="fast-cut-chip">Top Label: "Part 1, Part 2..."</span>
                <span className="fast-cut-chip">YouTube Shorts / Reels</span>
              </div>
            </div>
          )}
        </div>

        {/* Video Captions and Subtitles Control */}
        <div className={`project-captions-picker ${!captions ? "disabled" : ""}`}>
          <div className="project-captions-header">
            <span className="project-captions-title">
              <Subtitles size={16} />
              <span>Video Captions</span>
            </span>
            <Switch
              label="Burn in captions"
              checked={captions}
              onChange={setCaptions}
            />
          </div>

          {captions ? (
            <>
              <div className="captions-style-row">
                <span className="captions-style-label">Subtitle style</span>
                <div className="captions-style-tabs" role="tablist" style={{ flexWrap: "wrap" }}>
                  {[
                    ["default", "Default (Anton)"],
                    ["hormozi", "Hormozi"],
                    ["pill", "Pill (Purple)"],
                    ["lime", "Lime (Neon)"],
                    ["oneword", "One Word"],
                    ["clean", "Clean"],
                    ["studio", "Studio"],
                    ["bold", "Bold"],
                    ["minimal", "Minimal"],
                  ].map(([val, label]) => (
                    <button
                      key={val}
                      type="button"
                      className={captionStyle === val ? "chosen" : ""}
                      onClick={() => setCaptionStyle(val)}
                    >
                      {label}
                    </button>
                  ))}
                </div>
                <div style={{ marginTop: 4 }}>
                  <select
                    className="select-input"
                    value={captionStyle}
                    onChange={(e) => setCaptionStyle(e.target.value)}
                    style={{
                      width: "100%",
                      padding: "6px 10px",
                      fontSize: "12px",
                      borderRadius: "6px",
                      background: "var(--surface-1, rgba(0, 0, 0, 0.25))",
                      border: "1px solid var(--border, rgba(255, 255, 255, 0.08))",
                      color: "inherit"
                    }}
                  >
                    <option value="default">Default · Anton yellow pop</option>
                    <option value="hormozi">Hormozi · Word reveal & shadow</option>
                    <option value="pill">Pill · Purple highlight box</option>
                    <option value="lime">Lime · High-contrast neon green box</option>
                    <option value="oneword">One Word · Single word pop</option>
                    <option value="clean">Clean · Soft modern shadow</option>
                    <option value="studio">Studio · Mint cyan pop</option>
                    <option value="bold">Bold · Yellow highlight</option>
                    <option value="minimal">Minimal · Clean white</option>
                    <option value="tiktok">TikTok · Red accent</option>
                    <option value="reels">Reels · Pink accent</option>
                    <option value="shorts">Shorts · Red pop</option>
                    <option value="gold">Gold · Glow accent</option>
                    <option value="neon">Neon · Green glow</option>
                    <option value="cyber">Cyber · Cyan glow</option>
                    <option value="beast">Beast · Impact yellow</option>
                    <option value="boxed">Boxed · Purple border</option>
                    <option value="karaoke">Karaoke · Coral</option>
                    <option value="classic">Classic · Verdana subtle</option>
                  </select>
                </div>
              </div>
              <div className="captions-on-banner">
                <Check size={14} />
                <span>
                  Word-timed animated subtitles will be generated and burned into the video.
                </span>
              </div>
            </>
          ) : (
            <div className="captions-off-banner">
              <span>
                <strong>Clean video:</strong> Captions and subtitle overlays will be <strong>turned off</strong> on all clips.
              </span>
            </div>
          )}
        </div>

        {/* Music and Folder Selection */}
        <div className="project-music-picker">
          <div className="project-music-header">
            <span className="project-music-title">
              <AudioLines size={16} />
              <span>Background Music</span>
            </span>
            <Switch
              label="Enable music"
              checked={musicEnabled}
              onChange={setMusicEnabled}
            />
          </div>

          {musicEnabled && (
            <>
              <div className="music-mode-tabs" role="tablist">
                <button
                  type="button"
                  className={musicMode === "default" ? "chosen" : ""}
                  onClick={() => {
                    setMusicMode("default");
                    setMusicFolder("");
                    setMusicTrack("");
                  }}
                >
                  <Sparkles size={13} />
                  Default (AI Moods)
                </button>
                <button
                  type="button"
                  className={musicMode === "folder" ? "chosen" : ""}
                  onClick={() => {
                    setMusicMode("folder");
                    setMusicTrack("");
                    if (!musicFolder && musicCategories.length > 0) {
                      setMusicFolder(musicCategories[0].id);
                    }
                  }}
                >
                  <Folder size={13} />
                  Choose Folder
                </button>
                <button
                  type="button"
                  className={musicMode === "song" ? "chosen" : ""}
                  onClick={() => {
                    setMusicMode("song");
                    setMusicFolder("");
                    if (!musicTrack) {
                      const first = musicCategories.flatMap((c) => c.tracks)[0];
                      if (first) setMusicTrack(first.name);
                    }
                  }}
                >
                  <Disc size={13} />
                  Choose Any Song
                </button>
              </div>

              {musicMode === "default" && (
                <div className="info-note">
                  <Sparkles size={14} />
                  <span>
                    <strong>Default library active:</strong> Clips automatically select matching moods
                    (Chill, Phonk, Cinematic, Hype, Sad, Suspense) from the <code>@music</code> folder.
                    Sound volume is set to <strong>{Math.round(musicGain * 100)}%</strong>.
                  </span>
                </div>
              )}

              {musicMode === "folder" && (
                <div className="music-folder-selection">
                  <Field
                    label="Choose folder from @music library"
                    hint="All clips will randomly pick from this folder. Choose Chill, Phonk, Cinematic, etc."
                  >
                    <div className="music-folders-grid">
                      {musicCategories.map((c) => {
                        const isSelected = musicFolder === c.id;
                        return (
                          <button
                            key={c.id}
                            type="button"
                            className={`music-folder-chip ${isSelected ? "selected" : ""}`}
                            onClick={() => setMusicFolder(c.id)}
                          >
                            <strong>
                              <span>{c.name.replace(" - ", " / ")}</span>
                              {isSelected && <Check size={13} />}
                            </strong>
                            <small>{c.tracks.length} tracks</small>
                          </button>
                        );
                      })}
                    </div>
                  </Field>
                </div>
              )}

              {musicMode === "song" && (
                <div className="music-song-picker-row">
                  <Field
                    label="Select any song from @music"
                    hint="Every clip in this project will use this soundtrack."
                  >
                    <select
                      value={musicTrack}
                      onChange={(e) => setMusicTrack(e.target.value)}
                    >
                      <option value="">-- Choose any song --</option>
                      {musicCategories.map((cat) => (
                        <optgroup key={cat.id} label={`${cat.name} (${cat.tracks.length} tracks)`}>
                          {cat.tracks.map((t) => (
                            <option key={t.name} value={t.name}>
                              {t.name}
                            </option>
                          ))}
                        </optgroup>
                      ))}
                    </select>
                  </Field>

                  {(() => {
                    const currentTrackObj = musicCategories
                      .flatMap((c) => c.tracks.map((t) => ({ ...t, catName: c.name })))
                      .find((t) => t.name === musicTrack);

                    if (!currentTrackObj) return null;

                    const isPlaying = previewUrl === currentTrackObj.url;

                    return (
                      <div className="music-song-preview-card">
                        <div className="music-song-info">
                          <Disc size={15} />
                          <div>
                            <strong>{currentTrackObj.name}</strong>
                            <small className="muted" style={{ display: "block" }}>
                              {currentTrackObj.catName} · {(currentTrackObj.bytes / (1024 * 1024)).toFixed(1)} MB
                            </small>
                          </div>
                        </div>
                        <button
                          type="button"
                          className={`music-preview-btn ${isPlaying ? "playing" : ""}`}
                          onClick={() => togglePreview(currentTrackObj.url)}
                        >
                          {isPlaying ? <Square size={13} /> : <Play size={13} />}
                          {isPlaying ? "Stop" : "Preview"}
                        </button>
                      </div>
                    );
                  })()}
                </div>
              )}

              <Field
                label={`Music sound level · ${Math.round(musicGain * 100)}%`}
                hint="Linear gain beneath speech; speech ducking dynamically protects voice intelligibility."
              >
                <div className="range-field">
                  <span>0%</span>
                  <input
                    type="range"
                    min="0"
                    max="1"
                    step="0.01"
                    value={musicGain}
                    onChange={(e) => {
                      const val = +e.target.value;
                      setMusicGain(val);
                      if (audioRef.current) audioRef.current.volume = val;
                    }}
                  />
                  <span>100%</span>
                </div>
                <div className="volume-quick-btns">
                  <button
                    type="button"
                    className={Math.round(musicGain * 100) === 25 ? "active" : ""}
                    onClick={() => setMusicGain(0.25)}
                  >
                    Quiet 25%
                  </button>
                  <button
                    type="button"
                    className={Math.round(musicGain * 100) === 50 ? "active" : ""}
                    onClick={() => setMusicGain(0.50)}
                  >
                    Default 50%
                  </button>
                  <button
                    type="button"
                    className={Math.round(musicGain * 100) === 75 ? "active" : ""}
                    onClick={() => setMusicGain(0.75)}
                  >
                    Loud 75%
                  </button>
                  <button
                    type="button"
                    className={Math.round(musicGain * 100) === 100 ? "active" : ""}
                    onClick={() => setMusicGain(1.0)}
                  >
                    Max 100%
                  </button>
                </div>
              </Field>
            </>
          )}
        </div>

        <ProjectRules value={rules} onChange={setRules} />
        <div className="project-summary">
          <span>
            {providerName(
              boot.preferences.ai_provider || boot.default_provider,
            )}
          </span>
          <span>
            {boot.preferences.min_seconds}–{boot.preferences.max_seconds}s clips
          </span>
          <span>{boot.preferences.width}p export</span>
          <span style={{ color: captions ? "inherit" : "var(--warning, #f59e0b)" }}>
            {captions ? `Captions on (${captionStyle})` : "Captions off"}
          </span>
        </div>
        {error && (
          <div className="inline-error" role="alert">
            {error}
          </div>
        )}
        <div className="modal-footer">
          <Button
            type="button"
            variant="ghost"
            onClick={() => {
              stopAudio();
              setOpen(false);
            }}
            disabled={busy}
          >
            Cancel
          </Button>
          <Button variant="primary" busy={busy} icon={ArrowRight}>
            {busy ? "Adding project…" : "Create project"}
          </Button>
        </div>
      </form>
    </Modal>
  );
}

function CommandMenu({
  open,
  setOpen,
}: {
  open: boolean;
  setOpen: (v: boolean) => void;
}) {
  const [search, setSearch] = useState("");
  const navigate = useNavigate();
  const { data: jobs = [] } = useQuery({
    queryKey: ["jobs"],
    queryFn: () => api<Job[]>("/jobs"),
    enabled: open,
  });
  const go = (path: string) => {
    navigate(path);
    setOpen(false);
    setSearch("");
  };
  return (
    <Modal open={open} onOpenChange={setOpen} title="Jump to your next move.">
      <div className="command-input">
        <Search size={18} />
        <input
          aria-label="Search projects and pages"
          placeholder="Search projects or pages…"
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          autoFocus
        />
      </div>
      <div className="command-results">
        <span className="eyebrow">WORKSPACE</span>
        {navigation
          .filter((n) => n.label.toLowerCase().includes(search.toLowerCase()))
          .map((n) => (
            <button key={n.path} onClick={() => go(n.path)}>
              <n.icon size={17} />
              {n.label}
              <ArrowRight size={14} />
            </button>
          ))}
        <span className="eyebrow">PROJECTS</span>
        {jobs
          .filter((j) =>
            (j.title + j.id).toLowerCase().includes(search.toLowerCase()),
          )
          .slice(0, 6)
          .map((j) => (
            <button key={j.id} onClick={() => go("/project/" + j.id)}>
              <FolderOpen size={17} />
              <span>{j.title}</span>
              <ArrowRight size={14} />
            </button>
          ))}
        {!jobs.length && (
          <p className="muted">Your projects will appear here.</p>
        )}
      </div>
    </Modal>
  );
}
