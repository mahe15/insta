import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  ArrowRight,
  Clock,
  ExternalLink,
  Flame,
  History,
  Link2,
  LoaderCircle,
  MessageCircle,
  Play,
  RefreshCw,
  Sliders,
  Sparkles,
  TrendingUp,
  Zap,
} from "lucide-react";
import { api, seconds, when } from "./api";
import {
  Button,
  Empty,
  ErrorBox,
  Field,
  Loading,
  PageHeading,
  SectionTitle,
  Switch,
  useStudio,
} from "./ui";

// Types for chat clip analysis
export type ChatMoment = {
  id: number;
  timestamp: number;
  start: number;
  end: number;
  duration: number;
  score: number;
  headline: string;
  reason: string;
  peak_mps: number;
  intensity: "extreme" | "high" | "medium";
  sample_messages: string[];
  top_emotes: string[];
  method: "algorithmic" | "ai";
};

export type ChatAnalysis = {
  url: string;
  platform: string;
  stream_title: string;
  channel: string;
  total_messages: number;
  duration_seconds: number;
  avg_mps: number;
  peak_mps: number;
  moments: ChatMoment[];
  method: "algorithmic" | "ai";
  ai_provider: string | null;
  ai_model: string | null;
};

export type ChatHistoryJob = {
  id: string;
  url: string;
  platform: string;
  title: string;
  total_messages: number;
  moments_count: number;
  created: number;
  use_ai: boolean;
  method: string;
  analysis: ChatAnalysis;
};

function ScoreBadge({ score }: { score: number }) {
  const color =
    score >= 90
      ? "score-fire"
      : score >= 80
        ? "score-hot"
        : score >= 70
          ? "score-warm"
          : "score-cool";
  return (
    <span className={`chat-score-badge ${color}`}>
      <Flame size={12} />
      <span>{score}</span>
    </span>
  );
}

function PlatformBadge({ platform }: { platform: string }) {
  const labels: Record<string, string> = {
    twitch: "Twitch",
    kick: "Kick",
    youtube: "YouTube",
    facebook: "Facebook",
  };
  return (
    <span className={`chat-platform-badge ${platform.toLowerCase()}`}>
      {labels[platform.toLowerCase()] || platform}
    </span>
  );
}

function MomentCard({
  moment,
  onQuickClip,
  onCustomizeClip,
  creating,
}: {
  moment: ChatMoment;
  onQuickClip: (moment: ChatMoment) => void;
  onCustomizeClip: (moment: ChatMoment) => void;
  creating: boolean;
}) {
  const [expanded, setExpanded] = useState(false);

  return (
    <div className={`chat-moment-card intensity-${moment.intensity}`}>
      <div className="moment-header">
        <div className="moment-timing">
          <Clock size={15} />
          <strong>{seconds(moment.timestamp)}</strong>
          <span className="moment-window">
            Clip: {seconds(moment.start)} – {seconds(moment.end)} ({Math.round(moment.duration)}s)
          </span>
        </div>
        <div className="moment-badges">
          <ScoreBadge score={moment.score} />
          {moment.method === "ai" ? (
            <span className="method-pill ai">
              <Sparkles size={11} /> AI Curated
            </span>
          ) : (
            <span className="method-pill algo">
              <TrendingUp size={11} /> Velocity Spike
            </span>
          )}
        </div>
      </div>

      <h3 className="moment-headline">{moment.headline || `Highlight at ${seconds(moment.timestamp)}`}</h3>
      <p className="moment-reason">{moment.reason}</p>

      {moment.top_emotes && moment.top_emotes.length > 0 && (
        <div className="moment-emotes">
          <span className="emotes-label">Chat Reaction:</span>
          {moment.top_emotes.map((emote, idx) => (
            <span key={idx} className="emote-tag">
              {emote}
            </span>
          ))}
        </div>
      )}

      {moment.peak_mps > 0 && (
        <div className="moment-meta-line">
          <Flame size={13} />
          <span>
            Peak velocity: <strong>{moment.peak_mps} msgs/sec</strong>
          </span>
        </div>
      )}

      <div className="moment-actions">
        <button
          type="button"
          className="text-toggle-btn"
          onClick={() => setExpanded(!expanded)}
        >
          {expanded
            ? "Hide chat messages"
            : `Show chat messages (${moment.sample_messages?.length || 0})`}
        </button>

        <div className="moment-btn-group">
          <Button
            variant="compact"
            icon={Sliders}
            onClick={() => onCustomizeClip(moment)}
            disabled={creating}
          >
            Customize
          </Button>
          <Button
            variant="primary compact"
            icon={Play}
            busy={creating}
            onClick={() => onQuickClip(moment)}
          >
            Create Clip
          </Button>
        </div>
      </div>

      {expanded && moment.sample_messages && moment.sample_messages.length > 0 && (
        <div className="moment-chat-samples">
          <div className="samples-header">
            <MessageCircle size={12} />
            <span>Chat log during this moment:</span>
          </div>
          {moment.sample_messages.map((msg, i) => (
            <div key={i} className="chat-sample-row">
              <span className="sample-bullet">›</span>
              <span className="sample-text">{msg}</span>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

export default function ChatClips() {
  const { boot, notify, create } = useStudio();
  const navigate = useNavigate();
  const client = useQueryClient();

  const [url, setUrl] = useState("");
  // The toggle button feature requested by user: Turn ON / OFF for AI vs Algorithmic
  const [useAi, setUseAi] = useState(false);
  const [clipDuration, setClipDuration] = useState(60);
  const [maxMoments, setMaxMoments] = useState(10);
  const [busy, setBusy] = useState(false);
  const [creatingMomentId, setCreatingMomentId] = useState<number | null>(null);
  const [error, setError] = useState("");
  const [stage, setStage] = useState("");
  const [result, setResult] = useState<ChatAnalysis | null>(null);

  // History query of past chat scans
  const historyQuery = useQuery({
    queryKey: ["chat-clips-jobs"],
    queryFn: () => api<ChatHistoryJob[]>("/chat-clips/jobs"),
    refetchInterval: busy ? 4000 : 25000,
  });

  const history = historyQuery.data || [];

  async function handleAnalyze(e: React.FormEvent) {
    e.preventDefault();
    if (!url.trim()) return;

    setBusy(true);
    setError("");
    setStage(useAi ? "Downloading chat & invoking AI analysis…" : "Downloading chat & calculating velocity spikes…");
    setResult(null);

    try {
      const data = await api<ChatAnalysis>("/chat-clips/analyze", "POST", {
        url: url.trim(),
        use_ai: useAi,
        clip_duration: clipDuration,
        max_moments: maxMoments,
        ai_provider: boot.default_provider,
      });

      setResult(data);
      setStage("");
      notify(
        `Discovered ${data.moments.length} highlight moments from ${data.total_messages.toLocaleString()} chat messages!`
      );
      client.invalidateQueries({ queryKey: ["chat-clips-jobs"] });
    } catch (err) {
      setError((err as Error).message);
      setStage("");
    } finally {
      setBusy(false);
    }
  }

  // 1-Click direct clipping project creation
  async function handleQuickClip(moment: ChatMoment) {
    if (!result) return;
    setCreatingMomentId(moment.id);
    try {
      const resp = await api<{ ok: boolean; job_id: string }>(
        "/chat-clips/create-project",
        "POST",
        {
          url: result.url,
          timestamp: moment.timestamp,
          duration: moment.duration,
          headline: moment.headline,
        }
      );
      notify(`Project created! Focused at ${seconds(moment.timestamp)}.`);
      navigate(`/project/${resp.job_id}`);
    } catch (err) {
      notify((err as Error).message, true);
    } finally {
      setCreatingMomentId(null);
    }
  }

  // Customize in Studio modal
  function handleCustomizeClip(moment: ChatMoment) {
    if (!result) return;
    create(result.url);
    notify(`Set focus time to ${seconds(moment.timestamp)} in new project.`);
  }

  return (
    <div className="chat-clips-page">
      <PageHeading
        eyebrow="CHAT-DRIVEN CLIP DISCOVERY"
        title="Find Clips Based on Chat."
        description="Paste any live stream or VOD link from Kick, Twitch, or YouTube. We download the full chat and detect the craziest moments using AI or instant algorithmic velocity spikes."
      />

      <div className="chat-clips-grid">
        {/* Left Column: Intake & Configuration */}
        <div className="chat-intake-card">
          <form onSubmit={handleAnalyze}>
            <Field
              label="Live stream or VOD URL"
              hint="Supports Kick VODs/channels, Twitch VODs/streams, YouTube"
            >
              <div className="url-input-wrap">
                <Link2 size={16} className="url-icon" />
                <input
                  type="url"
                  placeholder="https://kick.com/video/... or https://twitch.tv/videos/..."
                  value={url}
                  onChange={(e) => setUrl(e.target.value)}
                  required
                  disabled={busy}
                />
              </div>
            </Field>

            {/* Turn ON / OFF Switch for AI vs Algorithmic Analysis */}
            <div className={`ai-mode-toggle-box ${useAi ? "active-ai" : "active-algo"}`}>
              <div className="toggle-main">
                <div className="toggle-info">
                  <div className="toggle-title-row">
                    {useAi ? <Sparkles size={17} className="icon-ai" /> : <TrendingUp size={17} className="icon-algo" />}
                    <strong>AI-Powered Clip Discovery</strong>
                  </div>
                  <p>
                    {useAi
                      ? "AI reads chat sentiments, humor, and plot twists to curate the best climaxes."
                      : "Algorithmic spike detection: tracks chat message velocity, caps, and emote bursts (instant & offline)."}
                  </p>
                </div>
                <Switch
                  label="Enable AI Discovery"
                  checked={useAi}
                  onChange={setUseAi}
                  disabled={busy}
                />
              </div>

              <div className="mode-indicator-pill">
                <span className="dot" />
                {useAi ? (
                  <span>
                    Mode: <strong>AI Analysis</strong> ({boot.default_provider || "Configured AI"})
                  </span>
                ) : (
                  <span>
                    Mode: <strong>Algorithmic (No AI)</strong> · 100% Offline & Free
                  </span>
                )}
              </div>
            </div>

            <div className="form-grid">
              <Field
                label="Clip Length (seconds)"
                hint="Target duration for discovered clips"
              >
                <input
                  type="number"
                  min={15}
                  max={180}
                  value={clipDuration}
                  onChange={(e) => setClipDuration(+e.target.value)}
                  disabled={busy}
                />
              </Field>

              <Field
                label="Max Moments"
                hint="Maximum top highlights to find"
              >
                <input
                  type="number"
                  min={1}
                  max={25}
                  value={maxMoments}
                  onChange={(e) => setMaxMoments(+e.target.value)}
                  disabled={busy}
                />
              </Field>
            </div>

            {error && (
              <p className="inline-error" role="alert">
                {error}
              </p>
            )}

            <Button
              variant="primary full"
              busy={busy}
              icon={busy ? undefined : Sparkles}
              type="submit"
            >
              {busy ? stage || "Analyzing full chat…" : "Download Chat & Find Best Moments"}
            </Button>
          </form>

          {/* Supported Platforms Info Card */}
          <div className="chat-support-badge-card">
            <span className="card-mini-title">Supported Live Stream Platforms</span>
            <div className="platforms-row">
              <PlatformBadge platform="kick" />
              <PlatformBadge platform="twitch" />
              <PlatformBadge platform="youtube" />
            </div>
            <p className="support-hint">
              Supports both past broadcasts (VODs) and ongoing live channels with chat history.
            </p>
          </div>

          {/* Recent Scans History */}
          {history.length > 0 && (
            <div className="chat-history-section">
              <span className="card-mini-title">
                <History size={13} />
                <span>Recent Stream Scans ({history.length})</span>
              </span>
              <div className="history-list">
                {history.map((job) => (
                  <button
                    key={job.id}
                    type="button"
                    className="history-item-btn"
                    onClick={() => {
                      setUrl(job.url);
                      setResult(job.analysis);
                      setError("");
                    }}
                  >
                    <div className="history-item-top">
                      <PlatformBadge platform={job.platform || "stream"} />
                      <span className="history-date">{when(job.created)}</span>
                    </div>
                    <strong className="history-title">
                      {job.title || job.url.split("/").pop()}
                    </strong>
                    <div className="history-stats">
                      <span>{job.total_messages.toLocaleString()} msgs</span>
                      <span>·</span>
                      <span>{job.moments_count} moments</span>
                      <span>·</span>
                      <span className="history-method">{job.method}</span>
                    </div>
                  </button>
                ))}
              </div>
            </div>
          )}
        </div>

        {/* Right Column: Moments & Results */}
        <div className="chat-results-area">
          {result ? (
            <>
              <div className="results-header-bar">
                <div>
                  <SectionTitle
                    title={result.stream_title || "Discovered Highlight Moments"}
                    note={`Analyzed ${result.total_messages.toLocaleString()} chat messages over ${Math.round(result.duration_seconds / 60)} minutes.`}
                  />
                </div>
                <div className="results-meta-actions">
                  <Button
                    variant="compact"
                    icon={RefreshCw}
                    onClick={() => {
                      setResult(null);
                      setError("");
                    }}
                  >
                    New Scan
                  </Button>
                </div>
              </div>

              {/* Metrics Ribbon */}
              <div className="chat-metrics-ribbon">
                <div className="metric-box">
                  <span className="metric-label">Platform</span>
                  <PlatformBadge platform={result.platform} />
                </div>
                <div className="metric-box">
                  <span className="metric-label">Total Chat</span>
                  <strong>{result.total_messages.toLocaleString()}</strong>
                </div>
                <div className="metric-box">
                  <span className="metric-label">Avg Velocity</span>
                  <strong>{result.avg_mps} <small>msgs/s</small></strong>
                </div>
                {result.peak_mps > 0 && (
                  <div className="metric-box">
                    <span className="metric-label">Peak Velocity</span>
                    <strong className="peak-num">{result.peak_mps} <small>msgs/s</small></strong>
                  </div>
                )}
                <div className="metric-box">
                  <span className="metric-label">Detection</span>
                  <span className={`method-pill ${result.method === "ai" ? "ai" : "algo"}`}>
                    {result.method === "ai" ? `AI (${result.ai_model || "Model"})` : "Algorithmic"}
                  </span>
                </div>
              </div>

              {/* Moments List */}
              {result.moments && result.moments.length > 0 ? (
                <div className="moments-container">
                  {result.moments.map((moment) => (
                    <MomentCard
                      key={moment.id}
                      moment={moment}
                      onQuickClip={handleQuickClip}
                      onCustomizeClip={handleCustomizeClip}
                      creating={creatingMomentId === moment.id}
                    />
                  ))}
                </div>
              ) : (
                <Empty
                  icon={MessageCircle}
                  title="No significant spikes detected"
                  description="Chat velocity remained flat. Try switching the AI mode ON to look for emotional and contextual highlights."
                />
              )}
            </>
          ) : busy ? (
            <div className="chat-processing-card">
              <LoaderCircle size={32} className="spin" />
              <h3>{stage || "Downloading & Processing Chat…"}</h3>
              <p>
                {useAi
                  ? "Retrieving full stream chat messages, extracting high-intensity windows, and querying AI for narrative climax moments."
                  : "Retrieving stream chat messages and running sliding-window velocity and excitement analysis."}
              </p>
              <div className="processing-tip">
                <Zap size={14} />
                <span>Kick, Twitch, and YouTube chat replays are downloaded and cached locally.</span>
              </div>
            </div>
          ) : (
            <Empty
              icon={MessageCircle}
              title="Paste a stream link to discover clips."
              description="Enter a Kick or Twitch stream link on the left. Toggle the AI button ON for intelligent context analysis, or leave it OFF for fast, free algorithmic chat spike detection."
            />
          )}
        </div>
      </div>
    </div>
  );
}
