import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type FormEvent,
  type ReactNode,
} from "react";
import { api, fetchExportPreview } from "./api";
import type {
  BackendCommentItem,
  CommunitySearchItem,
  FollowerEntry,
  Overview,
  PaginatedPosts,
  PhotoEntry,
  PostDetail,
  PostEngagementData,
  ScrapeRun,
  Source,
  SourceType,
  SubscriptionGroupEntry,
  VideoEntry,
} from "./types";
import "./App.css";

type ThemeMode = "light" | "dark";
type WorkspaceView = "dashboard" | "explorer" | "sources" | "collector" | "export";
type DetaylarıTab = "overview" | "followers" | "matrix";
type JsonlTab = "users" | "communities" | "posts";
type ExplorerSort = "newest" | "oldest" | "likes" | "views";
type CollectorScope = "community" | "user" | "all";
type ExportKey = "communities" | "users" | "posts" | "comments" | "followers";

type SourceProgress = {
  source_id: number;
  run_id?: number;
  status: "queued" | "running" | "completed" | "stopped" | "failed";
  fetched: number;
  target: number | null;
  added: number;
  updated: number;
  percent: number;
  error?: string | null;
};

type LogEntry = {
  id: number;
  ts: string;
  level: "info" | "ok" | "warn";
  msg: string;
};

type ToastItem = {
  id: number;
  message: string;
  tone: "accent" | "success" | "danger";
};

type FieldInput =
  | string
  | number
  | boolean
  | Record<string, unknown>
  | Array<string | number | boolean | Record<string, unknown> | unknown>
  | unknown
  | null
  | undefined;

// --- SVG ICONS (Zero Emoji — ui-design-proposal ile birebir) ---
const HeartIcon = () => (
  <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
    <path d="M19 14c1.49-1.46 3-3.21 3-5.5A5.5 5.5 0 0 0 16.5 3c-1.76 0-3 .5-4.5 2-1.5-1.5-2.74-2-4.5-2A5.5 5.5 0 0 0 2 8.5c0 2.3 1.5 4.05 3 5.5l7 7Z" />
  </svg>
);

const CommentIcon = () => (
  <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
    <path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z" />
  </svg>
);

const ShareIcon = () => (
  <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
    <polyline points="15 17 20 12 15 7" />
    <path d="M4 18v-2a4 4 0 0 1 4-4h12" />
  </svg>
);

const EyeIcon = () => (
  <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
    <path d="M2 12s3-7 10-7 10 7 10 7-3 7-10 7-10-7-10-7Z" />
    <circle cx="12" cy="12" r="3" />
  </svg>
);

const LockIcon = () => (
  <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2">
    <rect x="3" y="11" width="18" height="11" rx="2" />
    <path d="M7 11V7a5 5 0 0 1 10 0v4" />
  </svg>
);

const CheckIcon = () => (
  <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.4">
    <polyline points="20 6 9 17 4 12" />
  </svg>
);

const VerifiedIcon = () => (
  <svg width="14" height="14" viewBox="0 0 24 24" fill="var(--accent)" style={{ flexShrink: 0 }}>
    <path d="M12 2l2.4 2.4 3.4-.3.9 3.3 3 1.7-1.4 3.1 1.4 3.1-3 1.7-.9 3.3-3.4-.3L12 22l-2.4-2.4-3.4.3-.9-3.3-3-1.7 1.4-3.1-1.4-3.1 3-1.7.9-3.3 3.4.3L12 2zm-1.2 13.6 5.2-5.2-1.4-1.4-3.8 3.8-1.8-1.8-1.4 1.4 3.2 3.2z" />
  </svg>
);

const PaperclipIcon = () => (
  <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
    <path d="m21.44 11.05-9.19 9.19a6 6 0 0 1-8.49-8.49l8.57-8.57A4 4 0 1 1 18 8.84l-8.59 8.57a2 2 0 0 1-2.83-2.83l8.49-8.48" />
  </svg>
);

const RefreshIcon = () => (
  <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
    <path d="M21 12a9 9 0 0 0-9-9 9.75 9.75 0 0 0-6.74 2.74L3 8" />
    <path d="M3 3v5h5" />
    <path d="M3 12a9 9 0 0 0 9 9 9.75 9.75 0 0 0 6.74-2.74L21 16" />
    <path d="M16 16h5v5" />
  </svg>
);

const TrashIcon = () => (
  <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
    <polyline points="3 6 5 6 21 6" />
    <path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6m3 0V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2" />
  </svg>
);

const ExtIcon = () => (
  <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
    <path d="M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6" />
    <polyline points="15 3 21 3 21 9" />
    <line x1="10" y1="14" x2="21" y2="3" />
  </svg>
);

const GRADIENTS = [
  "linear-gradient(135deg,#4f46e5,#06b6d4)",
  "linear-gradient(135deg,#059669,#14b8a6)",
  "linear-gradient(135deg,#7c3aed,#ec4899)",
  "linear-gradient(135deg,#0284c7,#6366f1)",
  "linear-gradient(135deg,#d97706,#f43f5e)",
  "linear-gradient(135deg,#e11d48,#8b5cf6)",
];

const DOT_COLORS = ["#4f46e5", "#059669", "#7c3aed", "#0284c7", "#d97706", "#e11d48"];

const STATUS_LABELS: Record<string, string> = {
  queued: "Sırada",
  running: "Çalışıyor",
  completed: "Tamamlandı",
  partial: "Kısmi",
  stopped: "Durduruldu",
  failed: "Hatalı",
};

const getGradient = (id: number) => GRADIENTS[Math.abs(id) % GRADIENTS.length];
const getDotColor = (id: number) => DOT_COLORS[Math.abs(id) % DOT_COLORS.length];

const getInitials = (title: string) => {
  const parts = title.trim().split(/\s+/).filter(Boolean);
  if (parts.length >= 2) return (parts[0][0] + parts[1][0]).toUpperCase();
  return title.slice(0, 2).toUpperCase() || "VK";
};

const getInitialTheme = (): ThemeMode => {
  try {
    const saved = localStorage.getItem("vk_theme");
    if (saved === "dark" || saved === "light") return saved;
  } catch {
    // varsayılan koyu
  }
  return "dark";
};

const getInitialPostLimit = (): number => {
  try {
    const saved = localStorage.getItem("vk_post_limit");
    if (saved) {
      const n = Number(saved);
      if (Number.isInteger(n) && n >= 1 && n <= 1000) return n;
    }
  } catch {
    // varsayılan 100
  }
  return 100;
};

const getInitialExportDir = (): string => {
  try {
    return localStorage.getItem("vk_jsonl_export_dir") || "";
  } catch {
    return "./Desktop/vk_exports";
  }
};

const fmt = (n?: number | null) =>
  n === null || n === undefined || Number.isNaN(Number(n))
    ? "—"
    : new Intl.NumberFormat("tr-TR").format(Number(n));

const fmtDate = (iso?: string | number | null) => {
  if (iso === null || iso === undefined || iso === "") return "—";
  const d =
    typeof iso === "number"
      ? new Date(iso > 1e12 ? iso : iso * 1000)
      : new Date(iso);
  if (Number.isNaN(d.getTime())) return String(iso);
  return d.toLocaleString("tr-TR", {
    day: "2-digit",
    month: "2-digit",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
};

const fmtDuration = (start?: string | null, end?: string | null) => {
  if (!start || !end) return "—";
  const diffSec = Math.max(0, Math.round((new Date(end).getTime() - new Date(start).getTime()) / 1000));
  if (Number.isNaN(diffSec)) return "—";
  if (diffSec < 60) return `${diffSec} sn`;
  return `${Math.floor(diffSec / 60)} dk ${diffSec % 60} sn`;
};

const hasMeaningfulValue = (val: FieldInput): boolean => {
  if (val === null || val === undefined) return false;
  if (typeof val === "boolean") return true;
  if (typeof val === "number") return !Number.isNaN(val);
  if (typeof val === "string") return val.trim().length > 0;
  if (Array.isArray(val)) return val.some((item) => hasMeaningfulValue(item as FieldInput));
  if (typeof val === "object") {
    return Object.values(val).some((v) => hasMeaningfulValue(v as FieldInput));
  }
  return false;
};

const formatObjItem = (obj: Record<string, unknown>): string => {
  if (typeof obj.display === "string" && obj.display.trim().length > 0) return obj.display.trim();
  const priorityKeys = [
    "display",
    "name",
    "title",
    "position",
    "company",
    "unit",
    "school_name",
    "faculty_name",
    "type",
    "id",
    "user_id",
    "group_id",
  ];
  const parts: string[] = [];
  for (const key of priorityKeys) {
    const v = obj[key];
    if (v !== null && v !== undefined && String(v).trim() !== "") parts.push(String(v).trim());
  }
  if (obj.class !== null && obj.class !== undefined && String(obj.class).trim() !== "") {
    parts.push(`Sınıf: ${String(obj.class).trim()}`);
  }
  const years = [obj.from, obj.to, obj.year, obj.year_graduated, obj.graduation]
    .filter((y) => y !== null && y !== undefined && String(y).trim() !== "")
    .map(String);
  if (years.length > 0) parts.push(Array.from(new Set(years)).join("-"));
  if (parts.length > 0) return Array.from(new Set(parts)).join(" · ");

  return Object.entries(obj)
    .filter(([, v]) => v !== null && v !== undefined && String(v).trim() !== "")
    .map(([k, v]) => {
      if (Array.isArray(v)) {
        const items = v
          .map((el) =>
            el && typeof el === "object"
              ? String(
                  (el as Record<string, unknown>).native_name ??
                    (el as Record<string, unknown>).name ??
                    (el as Record<string, unknown>).title ??
                    JSON.stringify(el)
                )
              : String(el)
          )
          .filter(Boolean);
        return `${k}: ${items.join(", ")}`;
      }
      if (typeof v === "object") {
        const inner = v as Record<string, unknown>;
        const label = inner.native_name ?? inner.name ?? inner.title;
        return `${k}: ${label ? String(label) : JSON.stringify(v)}`;
      }
      return `${k}: ${String(v)}`;
    })
    .join(", ");
};

const fmtFieldText = (val?: FieldInput, fallback = "—"): string => {
  if (val === null || val === undefined) return fallback;
  if (Array.isArray(val)) {
    if (val.length === 0) return fallback;
    const formatted = val
      .map((item) => {
        if (item === null || item === undefined) return "";
        if (typeof item === "string" || typeof item === "number" || typeof item === "boolean") {
          return String(item).trim();
        }
        if (typeof item === "object") return formatObjItem(item as Record<string, unknown>);
        return String(item).trim();
      })
      .filter((s) => s.length > 0);
    return formatted.length > 0 ? formatted.join(" | ") : fallback;
  }
  if (typeof val === "object") {
    const txt = formatObjItem(val as Record<string, unknown>);
    return txt.length > 0 ? txt : fallback;
  }
  const str = String(val).trim();
  return str.length > 0 ? str : fallback;
};

function getFriendlyErrorMessage(rawError?: string | null, status?: string): string {
  const error = (rawError || "").toLowerCase();
  if (!error.trim()) {
    return status === "failed"
      ? "Toplama tamamlanamadı."
      : "Toplama sırasında hata oluştu.";
  }
  if (/uniqueviolation|integrityerror|duplicate key|already exists|zaten mevcut/i.test(error)) {
    return "Kayıt zaten mevcut";
  }
  if (/timeouterror|timed out|timeout|zaman aşım/i.test(error)) return "İşlem zaman aşımına uğradı";
  if (/connectionerror|connection refused|connection reset|bağlantı kurulamadı/i.test(error)) {
    return "Bağlantı kurulamadı";
  }
  if (/vk.*(api|error)|vk\.com|access_token|invalid token|captcha|too many requests|error code: ?(5|6|9)\b/i.test(error)) {
    return "VK üzerinden veri alınamadı";
  }
  if (/permissionerror|forbidden|403|unauthorized|401/i.test(error)) return "Erişim izni bulunamadı";
  if (/not found|404/i.test(error)) return "Kayıt veya kaynak bulunamadı";
  if (/durdurul|stopped|cancel/i.test(error)) return "Toplama durduruldu";
  return "Beklenmeyen bir hata oluştu";
}

const ExpandableText = ({ text, limit = 140 }: { text: string; limit?: number }) => {
  const [expanded, setExpanded] = useState(false);
  if (text.length <= limit) return <span>{text}</span>;
  return (
    <span>
      {expanded ? text : `${text.slice(0, limit).trimEnd()}…`}{" "}
      <button
        type="button"
        className="inline-link"
        style={{ background: "none", border: "none", padding: 0, cursor: "pointer", fontSize: "11.5px" }}
        onClick={() => setExpanded((v) => !v)}
      >
        {expanded ? "Daralt" : "Genişlet"}
      </button>
    </span>
  );
};

const renderRelationPartner = (val?: FieldInput) => {
  if (!val || typeof val !== "object" || Array.isArray(val)) return fmtFieldText(val, "");
  const rp = val as Record<string, unknown>;
  const fullName = [rp.first_name, rp.last_name]
    .filter((x) => x !== null && x !== undefined && String(x).trim() !== "")
    .join(" ")
    .trim();
  const id = rp.id ? String(rp.id).trim() : "";
  const url =
    typeof rp.url === "string" && rp.url.trim()
      ? rp.url.trim()
      : id
      ? `https://vk.com/id${id}`
      : "";
  const label = fullName || (typeof rp.display === "string" && rp.display.trim()) || "";
  if (label && url) {
    return (
      <span>
        {label}{" "}
        <a className="inline-link" href={url} target="_blank" rel="noopener noreferrer">
          {url}
        </a>
      </span>
    );
  }
  if (url) {
    return (
      <a className="inline-link" href={url} target="_blank" rel="noopener noreferrer">
        {url}
      </a>
    );
  }
  return label || formatObjItem(rp);
};

const renderRelatives = (val?: FieldInput) => {
  if (!Array.isArray(val) || val.length === 0) return fmtFieldText(val, "");
  const nodes = val
    .map((item, idx) => {
      if (!item || typeof item !== "object") {
        const text = String(item ?? "").trim();
        return text ? <span key={idx}>{text}</span> : null;
      }
      const rel = item as Record<string, unknown>;
      const rawText = typeof rel.display === "string" ? rel.display.trim() : "";
      const urlMatch = rawText.match(/https?:\/\/\S+/);
      const id = rel.id ? String(rel.id).trim() : "";
      const url = urlMatch ? urlMatch[0] : id ? `https://vk.com/id${id}` : "";
      const fullName = [rel.first_name, rel.last_name]
        .filter((x) => x !== null && x !== undefined && String(x).trim() !== "")
        .join(" ")
        .trim();
      const cleanedDisplay = rawText.replace(/https?:\/\/\S+/g, "").replace(/\s+/g, " ").trim();
      const nameText = fullName || cleanedDisplay;
      const relType = rel.type ? String(rel.type).trim() : "";
      return (
        <span key={idx}>
          {relType ? `${relType}: ` : ""}
          {nameText ? `${nameText} ` : ""}
          {url ? (
            <a className="inline-link" href={url} target="_blank" rel="noopener noreferrer">
              {url}
            </a>
          ) : (
            !nameText && formatObjItem(rel)
          )}
        </span>
      );
    })
    .filter(Boolean);
  if (nodes.length === 0) return "";
  return (
    <span>
      {nodes.map((node, i) => (
        <span key={i}>
          {i > 0 && " | "}
          {node}
        </span>
      ))}
    </span>
  );
};

const KvItem = ({
  label,
  value,
  showEmpty,
  customRender,
  full,
}: {
  label: string;
  value: FieldInput;
  showEmpty: boolean;
  customRender?: ReactNode;
  full?: boolean;
}) => {
  const hasValue = customRender !== undefined ? Boolean(customRender) : hasMeaningfulValue(value);
  if (!hasValue && !showEmpty) return null;
  return (
    <div className="kv" style={full ? { gridColumn: "1 / -1" } : undefined}>
      <span>{label}</span>
      <strong>{customRender !== undefined ? customRender || "—" : fmtFieldText(value, "—")}</strong>
    </div>
  );
};

const SparkSvg = ({ points, stroke }: { points: number[]; stroke: string }) => {
  const w = 88;
  const h = 30;
  const safe = points.length >= 2 ? points : [1, 2, 2, 3];
  const max = Math.max(...safe);
  const min = Math.min(...safe);
  const span = max - min || 1;
  const d = safe
    .map((v, i) => {
      const x = (i / (safe.length - 1)) * w;
      const y = h - 3 - ((v - min) / span) * (h - 6);
      return `${i === 0 ? "M" : "L"}${x.toFixed(1)},${y.toFixed(1)}`;
    })
    .join(" ");
  return (
    <svg width={w} height={h} viewBox={`0 0 ${w} ${h}`} fill="none">
      <path d={d} stroke={stroke} strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
};

export default function App() {
  // Tema, kapsam & görünüm
  const [theme, setTheme] = useState<ThemeMode>(getInitialTheme);
  const [mode, setMode] = useState<SourceType>("community");
  const [view, setView] = useState<WorkspaceView>("dashboard");
  const [sidebarOpen, setSidebarOpen] = useState(false);

  // Sağlık ölçümü & Toasts
  const [apiLatencyMs, setApiLatencyMs] = useState<number | null>(null);
  const [toasts, setToasts] = useState<ToastItem[]>([]);
  const toastIdRef = useRef(1);

  const toast = useCallback((message: string, tone: ToastItem["tone"] = "accent") => {
    const id = toastIdRef.current++;
    setToasts((prev) => [...prev.slice(-3), { id, message, tone }]);
    window.setTimeout(() => {
      setToasts((prev) => prev.filter((t) => t.id !== id));
    }, 3100);
  }, []);

  // Canlı Görev Konsolu logları
  const logIdRef = useRef(1);
  const [logs, setLogs] = useState<LogEntry[]>(() => [
    {
      id: 0,
      ts: new Date().toTimeString().slice(0, 8),
      level: "info",
      msg: "VK Pulse Studio hazır — backend bağlantısı dinleniyor.",
    },
  ]);

  const appendLog = useCallback((level: LogEntry["level"], msg: string) => {
    const id = logIdRef.current++;
    const ts = new Date().toTimeString().slice(0, 8);
    setLogs((prev) => [...prev.slice(-45), { id, ts, level, msg }]);
  }, []);

  // Backend verileri
  const [overview, setOverview] = useState<Overview | null>(null);
  const [sources, setSources] = useState<Source[]>([]);
  const [progressMap, setProgressMap] = useState<Record<number, SourceProgress>>({});
  const [posts, setPosts] = useState<PaginatedPosts | null>(null);
  const [scrapeRuns, setScrapeRuns] = useState<ScrapeRun[]>([]);
  const [expandedRunId, setExpandedRunId] = useState<number | null>(null);

  // Explorer filtreleri
  const [q, setQ] = useState("");
  const [sourceId, setSourceId] = useState("");
  const [dateFrom, setDateFrom] = useState("");
  const [dateTo, setDateTo] = useState("");
  const [explorerSort, setExplorerSort] = useState<ExplorerSort>("newest");
  const [page, setPage] = useState(1);

  // Explorer sağ inceleyici (Inspector)
  const [selectedPostId, setSelectedPostId] = useState<number | null>(null);
  const [selectedPost, setSelectedPost] = useState<PostDetail | null>(null);
  const [loadingPostDetail, setLoadingPostDetail] = useState(false);
  const [engagement, setEngagement] = useState<PostEngagementData | null>(null);
  const [loadingEngagement, setLoadingEngagement] = useState(false);
  const [commentsList, setCommentsList] = useState<BackendCommentItem[]>([]);
  const [commentsPage, setCommentsPage] = useState(1);
  const [commentsTotalPages, setCommentsTotalPages] = useState(1);
  const [commentsTotal, setCommentsTotal] = useState<number | null>(null);
  const [loadingComments, setLoadingComments] = useState(false);
  const [commentsError, setCommentsError] = useState<string | null>(null);

// Toplama Stüdyosu ayarları
  const [colScope, setColScope] = useState<CollectorScope>("community");
  const [colLimit, setColLimit] = useState<number>(getInitialPostLimit);
  const [colStartDate, setColStartDate] = useState("");
  const [colStartTime, setColStartTime] = useState("00:00");
  const [colEndDate, setColEndDate] = useState("");
  const [colEndTime, setColEndTime] = useState("23:59");
  const [exportDir, setExportDir] = useState<string>(getInitialExportDir);

  // Export Stüdyosu
  const [isExportingJsonl, setIsExportingJsonl] = useState(false);
  const [jsonlTab, setJsonlTab] = useState<JsonlTab>("posts");
  const [exportChecks, setExportChecks] = useState<Record<ExportKey, boolean>>({
    communities: true,
    users: true,
    posts: true,
    comments: true,
    followers: true,
  });
  const [exportSourceId, setExportSourceId] = useState<number | "all">("all");
  const exportAbortRef = useRef<AbortController | null>(null);

  const [exportProgress, setExportProgress] = useState<
    Record<
      string,
      {
        status: "pending" | "running" | "completed" | "cancelled";
        written: number;
        total: number;
        percent: number;
      }
    >
  >({});

  useEffect(() => {
    if (!isExportingJsonl) return;
    let cancelled = false;

    const poll = async () => {
      try {
        const res = await api.getExportProgress();
        if (!cancelled && res?.metrics) {
          setExportProgress(res.metrics);
        }
      } catch {
        // sessiz geç
      }
    };

    void poll();
    const timer = window.setInterval(poll, 500);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, [isExportingJsonl]);
  
  const [exportStats, setExportStats] = useState({
    communities: 0,
    users: 0,
    posts: 0,
    comments: 0,
    followers: 0,
  });

  useEffect(() => {
    if (view !== "export") return;
    let cancelled = false;
    api
      .getExportStats(exportSourceId === "all" ? undefined : exportSourceId)
      .then((stats) => {
        if (!cancelled) setExportStats(stats);
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, [view, exportSourceId]);

  const handleCancelExport = async () => {
    exportAbortRef.current?.abort();
    await api.cancelExportJsonl().catch(() => {});
    setIsExportingJsonl(false);
    toast("Dışa aktarım iptal edildi.", "danger");
  };

  // Çeviri
  const [translateEnabled, setTranslateEnabled] = useState(false);
  const [translations, setTranslations] = useState<Record<number, string>>({});
  const [isTranslating, setIsTranslating] = useState(false);
  const cancelTranslationRef = useRef(false);

  // Overlays: Detayları Drawer, Add Source Modal, Command Palette
  const [selectedUser, setSelectedUser] = useState<Source | null>(null);
  const [DetaylarıTab, setDetaylarıTab] = useState<DetaylarıTab>("overview");
  const [showEmptyFields, setShowEmptyFields] = useState(false);
  const [showAllProfileFields, setShowAllProfileFields] = useState(false);
  const [showAllSubGroups, setShowAllSubGroups] = useState(false);
  const [followerSearch, setFollowerSearch] = useState("");
  const [onlyUnfollowed, setOnlyUnfollowed] = useState(false);
  const [followerPage, setFollowerPage] = useState(1);
  const [dbFollowers, setDbFollowers] = useState<FollowerEntry[]>([]);
  const [dbFollowersTotal, setDbFollowersTotal] = useState(0);
  const [dbFollowersTotalPages, setDbFollowersTotalPages] = useState(1);

  const [addModalOpen, setAddModalOpen] = useState(false);
  const [newRef, setNewRef] = useState("");
  const [sourceErr, setSourceErr] = useState<string | null>(null);
  const [addingSource, setAddingSource] = useState(false);
  const [suggestions, setSuggestions] = useState<CommunitySearchItem[]>([]);
  const [searchingVk, setSearchingVk] = useState(false);
  const [syncingProfileId, setSyncingProfileId] = useState<number | null>(null);

  const [cmdOpen, setCmdOpen] = useState(false);
  const [cmdQuery, setCmdQuery] = useState("");

  // Grafik hover
  const [hoveredPtIdx, setHoveredPtIdx] = useState<number | null>(null);

  const communities = useMemo(() => sources.filter((s) => s.source_type !== "user"), [sources]);
  const users = useMemo(() => sources.filter((s) => s.source_type === "user"), [sources]);
  const visibleSources = mode === "community" ? communities : users;

  // Tema & localStorage
  useEffect(() => {
    document.documentElement.setAttribute("data-theme", theme);
    try {
      localStorage.setItem("vk_theme", theme);
    } catch {
      // yoksay
    }
  }, [theme]);

  useEffect(() => {
    try {
      localStorage.setItem("vk_post_limit", String(colLimit));
    } catch {
      // yoksay
    }
  }, [colLimit]);

  useEffect(() => {
    try {
      localStorage.setItem("vk_jsonl_export_dir", exportDir);
    } catch {
      // yoksay
    }
  }, [exportDir]);

  // Klavye kısayolları
  const closeOverlays = useCallback(() => {
    setSelectedUser(null);
    setAddModalOpen(false);
    setCmdOpen(false);
  }, []);

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setCmdQuery("");
        setSelectedUser(null);
        setAddModalOpen(false);
        setCmdOpen((v) => !v);
      } else if (e.key === "Escape") {
        closeOverlays();
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [closeOverlays]);

  // Veri yükleme
  const loadOverviewAndSources = useCallback(async () => {
    const t0 = performance.now();
    const [ov, src] = await Promise.all([api.getOverview(mode), api.getSources()]);
    setApiLatencyMs(Math.max(1, Math.round(performance.now() - t0)));
    setOverview(ov);
    setSources(src);
  }, [mode]);

  const loadRuns = useCallback(async () => {
    try {
      const runs = await api.getScrapeRuns(100);
      setScrapeRuns(runs);
    } catch {
      // sessiz geç
    }
  }, []);

  const loadPosts = useCallback(async () => {
    const backendSort = explorerSort === "oldest" ? "asc" : "desc";
    const data = await api.getPosts({
      source_type: mode,
      q,
      source_id: sourceId,
      date_from: dateFrom,
      date_to: dateTo,
      sort: backendSort,
      page,
      page_size: 20,
    });
    setPosts(data);
  }, [mode, q, sourceId, dateFrom, dateTo, explorerSort, page]);

  useEffect(() => {
    loadOverviewAndSources().catch((e) => toast(e.message, "danger"));
    loadRuns();
  }, [loadOverviewAndSources, loadRuns, toast]);

  useEffect(() => {
    loadPosts().catch((e) => toast(e.message, "danger"));
  }, [loadPosts, toast]);

  // Arka plan senkronizasyon polling
  const hasSyncingSource = sources.some(
    (s) => s.sync_status === "pending" || s.sync_status === "processing"
  );

  useEffect(() => {
    if (!hasSyncingSource) return;
    const timer = window.setInterval(async () => {
      try {
        const fresh = await api.getSources();
        setSources(fresh);
        setSelectedUser((prev) => (prev ? fresh.find((s) => s.id === prev.id) ?? prev : null));
      } catch {
        // yoksay
      }
    }, 3000);
    return () => window.clearInterval(timer);
  }, [hasSyncingSource]);

  // Toplama çalışıyorsa 3sn polling
  useEffect(() => {
    if (!overview?.is_running) return;
    const timer = window.setInterval(async () => {
      try {
        const ov = await api.getOverview(mode);
        setOverview(ov);
        if (!ov.is_running) {
          await Promise.all([loadOverviewAndSources(), loadPosts(), loadRuns()]);
          appendLog(
            "ok",
            `Run #${ov.last_run?.id ?? "?"} tamamlandı: +${ov.last_run?.added_count ?? 0} yeni, ${ov.last_run?.updated_count ?? 0} güncel.`
          );
          toast(
            `Toplama tamamlandı: +${ov.last_run?.added_count ?? 0} yeni gönderi, ${ov.last_run?.updated_count ?? 0} güncelleme.`,
            "success"
          );
        }
      } catch {
        // yoksay
      }
    }, 3000);
    return () => window.clearInterval(timer);
  }, [overview?.is_running, mode, loadOverviewAndSources, loadPosts, loadRuns, appendLog, toast]);

  // Progress polling
  useEffect(() => {
    let cancelled = false;
    const fetchProgress = async () => {
      try {
        const data = await api.getScrapeProgress();
        if (!cancelled && data?.items) {
          setProgressMap(data.items);
        }
      } catch {
        // sessiz geç
      }
    };
    fetchProgress();
    if (!overview?.is_running) return () => { cancelled = true; };
    const timer = window.setInterval(fetchProgress, 1000);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, [overview?.is_running]);

  // Canlı VK topluluk araması
  useEffect(() => {
    const term = newRef.trim();
    if (
      !addModalOpen ||
      mode !== "community" ||
      term.length < 2 ||
      term.startsWith("http://") ||
      term.startsWith("https://") ||
      term.includes("vk.com") ||
      term.includes("vk.ru")
    ) {
      setSuggestions([]);
      return;
    }
    let cancelled = false;
    const timer = window.setTimeout(async () => {
      setSearchingVk(true);
      try {
        const res = await api.searchCommunities(term);
        if (!cancelled) setSuggestions(res.items);
      } catch {
        if (!cancelled) setSuggestions([]);
      } finally {
        if (!cancelled) setSearchingVk(false);
      }
    }, 350);
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, [newRef, mode, addModalOpen]);

  // Çeviri kuyruğu
  useEffect(() => {
    if (!translateEnabled || !posts?.items.length) return;
    const missing = posts.items.filter((p) => p.text_preview && translations[p.id] === undefined);
    if (missing.length === 0) return;

    let cancelled = false;
    cancelTranslationRef.current = false;
    setIsTranslating(true);

    (async () => {
      for (const p of missing) {
        if (cancelled || cancelTranslationRef.current) break;
        try {
          const res = await api.translatePost(p.id);
          if (!cancelled && !cancelTranslationRef.current) {
            setTranslations((prev) => ({ ...prev, [p.id]: res.translated_text }));
          }
          await new Promise((r) => setTimeout(r, 200));
        } catch {
          // devam
        }
      }
      if (!cancelled) setIsTranslating(false);
    })();

    return () => {
      cancelled = true;
    };
  }, [translateEnabled, posts, page]);

  // Yorumları çekme & Gönderi detayı
  const fetchCommentsPage = useCallback(
    async (postId: number, targetPage: number) => {
      setLoadingComments(true);
      setCommentsError(null);
      try {
        const res = await api.getPostComments(postId, targetPage, 10, exportDir.trim() || undefined);
        const size = res.page_size || 10;
        const pages = res.total_count > 0 ? Math.ceil(res.total_count / size) : 1;
        setCommentsTotal(res.total_count);
        setCommentsPage(res.page);
        setCommentsTotalPages(pages);
        setCommentsList(res.items);
      } catch (err) {
        setCommentsError(err instanceof Error ? err.message : "Yorumlar yüklenemedi.");
      } finally {
        setLoadingComments(false);
      }
    },
    [exportDir]
  );

  const openPostDetail = useCallback(
    async (id: number) => {
      setSelectedPostId(id);
      setLoadingPostDetail(true);
      setEngagement(null);
      setLoadingEngagement(true);
      setCommentsList([]);
      setCommentsPage(1);
      setCommentsTotalPages(1);
      setCommentsTotal(null);
      setCommentsError(null);

      try {
        const detail = await api.getPostDetail(id);
        setSelectedPost(detail);

        if (detail.comments_count > 0) {
          void fetchCommentsPage(detail.id, 1);
        } else {
          setCommentsTotal(0);
          setCommentsList([]);
        }

        if (translateEnabled && detail.text && translations[detail.id] === undefined) {
          api
            .translatePost(detail.id)
            .then((res) => setTranslations((prev) => ({ ...prev, [detail.id]: res.translated_text })))
            .catch(() => {});
        }

        const src = sources.find((s) => s.id === detail.source_id);
        const ownerId =
          detail.vk_owner_id ??
          (src
            ? src.source_type === "user"
              ? Math.abs(src.vk_owner_id)
              : -Math.abs(src.vk_owner_id)
            : null);

        if (ownerId !== null) {
          const eng = await api.getPostEngagement(ownerId, detail.vk_post_id);
          setEngagement(eng);
        }
      } catch (err) {
        toast(err instanceof Error ? err.message : "Gönderi detayı yüklenemedi.", "danger");
      } finally {
        setLoadingPostDetail(false);
        setLoadingEngagement(false);
      }
    },
    [fetchCommentsPage, sources, toast, translateEnabled, translations]
  );

  // Sıralanmış Explorer listesi
  const explorerPosts = useMemo(() => {
    const items = [...(posts?.items || [])];
    if (explorerSort === "likes") items.sort((a, b) => b.likes_count - a.likes_count);
    if (explorerSort === "views") items.sort((a, b) => (b.views_count || 0) - (a.views_count || 0));
    return items;
  }, [posts, explorerSort]);

  useEffect(() => {
    if (view !== "explorer") return;
    if (!explorerPosts.length) {
      setSelectedPostId(null);
      setSelectedPost(null);
      return;
    }
    if (!explorerPosts.some((p) => p.id === selectedPostId)) {
      void openPostDetail(explorerPosts[0].id);
    }
  }, [view, explorerPosts, selectedPostId, openPostDetail]);

  // Detayları takipçi sorgusu
  useEffect(() => {
    setDetaylarıTab("overview");
    setFollowerSearch("");
    setOnlyUnfollowed(false);
    setFollowerPage(1);
    setShowAllSubGroups(false);
    setShowAllProfileFields(true);
  }, [selectedUser?.id]);

  useEffect(() => {
    if (!selectedUser) {
      setDbFollowers([]);
      setDbFollowersTotal(0);
      setDbFollowersTotalPages(1);
      return;
    }
    let cancelled = false;
    api
      .getSourceFollowers(selectedUser.id, {
        q: followerSearch,
        only_unfollowed: onlyUnfollowed,
        page: followerPage,
        page_size: 25,
      })
      .then((res) => {
        if (cancelled) return;
        setDbFollowers(res.items ?? []);
        setDbFollowersTotal(res.total ?? 0);
        setDbFollowersTotalPages(res.total_pages ?? 1);
      })
      .catch(() => {
        if (cancelled) return;
        setDbFollowers([]);
        setDbFollowersTotal(0);
        setDbFollowersTotalPages(1);
      });
    return () => {
      cancelled = true;
    };
  }, [selectedUser, followerSearch, onlyUnfollowed, followerPage]);

  // Aksiyonlar
  const handleSetMode = (nextMode: SourceType) => {
    if (nextMode === mode) return;
    cancelTranslationRef.current = true;
    setIsTranslating(false);
    setMode(nextMode);
    setColScope(nextMode);
    setSourceId("");
    setPage(1);
    setSelectedPostId(null);
    setSelectedPost(null);
    toast(nextMode === "community" ? "Topluluk kapsamına geçildi." : "Kişi profilleri kapsamına geçildi.");
  };

  const handleToggleTranslate = () => {
    if (isTranslating) {
      cancelTranslationRef.current = true;
      setIsTranslating(false);
      setTranslateEnabled(false);
      toast("Orijinal gönderi metinleri gösteriliyor.");
      return;
    }
    setTranslateEnabled((prev) => {
      const next = !prev;
      toast(next ? "Gönderi içerikleri Türkçeye çevrildi." : "Orijinal gönderi metinleri gösteriliyor.");
      return next;
    });
  };

  const startLiveScrape = async () => {
    if (overview?.is_running) {
      toast("Devam eden bir toplama görevi zaten var.");
      return;
    }
    const scopeParam: SourceType | undefined = colScope === "all" ? undefined : colScope;
    try {
      const hasDate = Boolean(colStartDate.trim());
      const res = hasDate
        ? await api.triggerScrape(scopeParam, {
            start_date: colStartDate,
            start_time: colStartTime || undefined,
            end_date: colEndDate || undefined,
            end_time: colEndTime || undefined,
            export_dir: exportDir.trim() || undefined,
          })
        : await api.triggerScrape(scopeParam, {
            limit: Math.min(1000, Math.max(1, Number(colLimit) || 100)),
            export_dir: exportDir.trim() || undefined,
          });

      appendLog(
        "info",
        `Toplama görevi başlatıldı (Run #${res.run_id}, kapsam=${colScope}, ${
          hasDate ? `tarih=${colStartDate}..${colEndDate || colStartDate}` : `limit=${colLimit}`
        })`
      );
      toast(`Canlı toplama görevi başlatıldı (Run #${res.run_id}).`);
      await Promise.all([loadOverviewAndSources(), loadRuns()]);
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Toplama başlatılamadı.";
      appendLog("warn", `Başlatma hatası: ${msg}`);
      toast(msg, "danger");
    }
  };

  const stopLiveScrape = async () => {
    if (!overview?.is_running) {
      toast("Aktif bir toplama görevi yok.");
      return;
    }
    try {
      const targetRunId =
        overview.last_run &&
        (overview.last_run.status === "running" || overview.last_run.status === "queued")
          ? overview.last_run.id
          : null;
      const res = await api.stopScrape({ runId: targetRunId, sourceType: mode });
      appendLog("warn", "Durdurma sinyali gönderildi — görev güvenli biçimde sonlandırılıyor.");
      toast(res.message || "Toplama görevi durduruldu.", "danger");
      await Promise.all([loadOverviewAndSources(), loadRuns()]);
    } catch (err) {
      toast(err instanceof Error ? err.message : "Toplama durdurulamadı.", "danger");
    }
  };

  const setColPreset = (days: number) => {
    if (days === 0) {
      setColStartDate("");
      setColEndDate("");
      toast("Tarih sınırı kaldırıldı (limit modu aktif).");
      return;
    }
    const end = new Date();
    const start = new Date(end);
    start.setDate(end.getDate() - days);
    setColStartDate(start.toISOString().slice(0, 10));
    setColEndDate(end.toISOString().slice(0, 10));
    toast(`Son ${days} gün aralığı uygulandı.`);
  };

  const addSourceByRef = async (refValue: string) => {
    setAddingSource(true);
    setSourceErr(null);
    try {
      const created = await api.createSource(refValue, mode, exportDir.trim() || undefined);
      setSources((prev) => [created, ...prev.filter((s) => s.id !== created.id)]);
      setNewRef("");
      setSuggestions([]);
      setAddModalOpen(false);
      appendLog("ok", `Yeni kaynak eklendi: ${created.title} (${created.screen_name || created.vk_owner_id})`);
      toast(`"${created.title}" eklendi ve senkronizasyon kuyruğuna alındı.`, "success");
      const ov = await api.getOverview(mode);
      setOverview(ov);
    } catch (err) {
      setSourceErr(err instanceof Error ? err.message : "Kaynak eklenemedi.");
    } finally {
      setAddingSource(false);
    }
  };

  const handleConfirmAddSource = async (e: FormEvent) => {
    e.preventDefault();
    if (!newRef.trim()) {
      toast("Lütfen bir kaynak adresi veya ID girin.", "danger");
      return;
    }
    await addSourceByRef(newRef.trim());
  };

  const handleToggleSource = async (s: Source) => {
    try {
      await api.toggleSource(s.id, !s.is_active);
      await loadOverviewAndSources();
      toast(`${s.title} ${!s.is_active ? "aktif" : "pasif"} yapıldı.`);
    } catch (err) {
      toast(err instanceof Error ? err.message : "Durum güncellenemedi.", "danger");
    }
  };

  const handleSyncProfile = async (s: Source) => {
    setSyncingProfileId(s.id);
    toast(`${s.title} profil ve takipçileri güncelleniyor...`);
    try {
      const updated = await api.syncSourceProfile(s.id, exportDir.trim() || undefined);
      setSources((prev) => prev.map((item) => (item.id === updated.id ? updated : item)));
      setSelectedUser((prev) => (prev && prev.id === updated.id ? updated : prev));
      appendLog("ok", `Profil senkronize edildi: ${updated.title}`);
      toast(`${updated.title} başarıyla senkronize edildi.`, "success");
    } catch (err) {
      toast(err instanceof Error ? err.message : "Profil güncellenemedi.", "danger");
    } finally {
      setSyncingProfileId(null);
    }
  };

  const handleDeleteSource = async (s: Source) => {
    if (!window.confirm(`"${s.title}" kaynağını ve bağlı gönderilerini silmek istiyor musunuz?`)) return;
    try {
      await api.deleteSource(s.id);
      if (selectedUser?.id === s.id) setSelectedUser(null);
      await Promise.all([loadOverviewAndSources(), loadPosts()]);
      toast(`"${s.title}" silindi.`, "danger");
    } catch (err) {
      toast(err instanceof Error ? err.message : "Kaynak silinemedi.", "danger");
    }
  };

  const runServerExport = async () => {
    const dir = exportDir.trim();
    if (!dir) {
      toast("Lütfen önce hedef klasör (export_dir) girin.", "danger");
      return;
    }
    const selectedCols = (Object.keys(exportChecks) as ExportKey[]).filter((k) => exportChecks[k]);
    if (selectedCols.length === 0) {
      toast("Lütfen en az bir koleksiyon seçin.", "danger");
      return;
    }

    const controller = new AbortController();
    exportAbortRef.current = controller;
    setExportProgress({});
    setIsExportingJsonl(true);

    try {
      const res = await api.exportJsonl(dir, {
        source_ids: exportSourceId === "all" ? undefined : [exportSourceId],
        collections: selectedCols,
        signal: controller.signal,
      });
      if (res.cancelled) {
        appendLog("warn", `JSONL dışa aktarım durduruldu (${res.export_dir}).`);
      } else {
        appendLog(
          "ok",
          `JSONL dışa aktarım tamamlandı (${res.export_dir}): ${res.posts} gönderi, ${res.comments} yorum, ${res.followers} takipçi.`
        );
        toast(`Dışa aktarım tamamlandı: ${res.export_dir}`, "success");
      }
    } catch (err) {
      if (!(err instanceof Error && err.name === "AbortError")) {
        toast(err instanceof Error ? err.message : "JSONL dışa aktarma başarısız.", "danger");
      }
    } finally {
      exportAbortRef.current = null;
      const finalProg = await api.getExportProgress().catch(() => null);
      if (finalProg?.metrics) setExportProgress(finalProg.metrics);
      setIsExportingJsonl(false);
    }
  };

  // Yardımcı hesaplamalar
  const getSourcePostCount = (s: Source) => {
    if (typeof s.posts_count === "number") return s.posts_count;
    if (typeof s.profile_data?.posts_count === "number") return s.profile_data.posts_count;
    return 0;
  };

  const renderText = (postId: number, original: string | null) => {
    if (!original) return "(Metin yok)";
    if (!translateEnabled) return original;
    return translations[postId] ?? original;
  };

  // 7 Günlük Trend Grafiği (gerçek gönderilerden)
  const trendData = useMemo(() => {
    const days: Array<{ key: string; day: string; posts: number; views: number }> = [];
    const now = new Date();
    for (let i = 6; i >= 0; i--) {
      const d = new Date(now);
      d.setDate(now.getDate() - i);
      days.push({
        key: d.toISOString().slice(0, 10),
        day: d.toLocaleDateString("tr-TR", { day: "2-digit", month: "short" }),
        posts: 0,
        views: 0,
      });
    }
    const map = new Map(days.map((d) => [d.key, d]));
    for (const p of posts?.items || []) {
      const bucket = map.get((p.published_at || "").slice(0, 10));
      if (bucket) {
        bucket.posts += 1;
        bucket.views += p.views_count || 0;
      }
    }
    return days;
  }, [posts]);

  const chart = useMemo(() => {
    const W = 680;
    const H = 215;
    const padL = 34;
    const padR = 16;
    const padT = 18;
    const padB = 30;
    const plotW = W - padL - padR;
    const plotH = H - padT - padB;
    const maxVal = Math.max(4, ...trendData.map((d) => d.posts)) * 1.15;

    const pts = trendData.map((d, i) => ({
      ...d,
      x: padL + (i / Math.max(1, trendData.length - 1)) * plotW,
      y: padT + plotH - (d.posts / maxVal) * plotH,
    }));

    let line = `M${pts[0].x},${pts[0].y}`;
    for (let i = 0; i < pts.length - 1; i++) {
      const cx = (pts[i].x + pts[i + 1].x) / 2;
      line += ` C${cx},${pts[i].y} ${cx},${pts[i + 1].y} ${pts[i + 1].x},${pts[i + 1].y}`;
    }
    const area = `${line} L${pts[pts.length - 1].x},${padT + plotH} L${pts[0].x},${padT + plotH} Z`;
    return { W, H, padL, padR, padT, plotH, maxVal, pts, line, area };
  }, [trendData]);

  // Canlı İlerleme Dock verisi
  const activeProgressList = useMemo(
    () => Object.values(progressMap).filter((p) => visibleSources.some((s) => s.id === p.source_id)),
    [progressMap, visibleSources]
  );

  const dockAvgPct = useMemo(() => {
    if (!activeProgressList.length) return 0;
    return Math.round(activeProgressList.reduce((a, b) => a + (b.percent || 0), 0) / activeProgressList.length);
  }, [activeProgressList]);

  const dockDonePosts = activeProgressList.reduce((a, b) => a + (b.fetched || 0), 0);
  const dockTargetPosts = activeProgressList.reduce((a, b) => a + (b.target || 0), 0);

  // Canlı Olay Akışı (Dashboard sağ panel)
  const timelineEvents = useMemo(() => {
    const list: Array<{ tone: "success" | "accent" | "warning" | "danger" | "purple"; title: string; sub: string }> = [];
    for (const run of scrapeRuns.slice(0, 3)) {
      const isErr = run.status === "failed" || Boolean(run.error_summary);
      list.push({
        tone: isErr ? "danger" : run.status === "partial" ? "warning" : "success",
        title: `Run #${run.id} — ${STATUS_LABELS[run.status] || run.status}`,
        sub: `+${run.added_count} yeni gönderi, ${run.updated_count} güncelleme • ${fmtDate(run.started_at)}`,
      });
    }
    const paused = visibleSources.find((s) => !s.is_active);
    if (paused && list.length < 4) {
      list.push({
        tone: "warning",
        title: `${paused.title} pasif durumda`,
        sub: "Tarama kapsamı dışında bırakıldı",
      });
    }
    const closedUser = users.find((u) => u.is_closed);
    if (mode === "user" && closedUser && list.length < 4) {
      list.push({
        tone: "warning",
        title: "Kapalı profil kısıtı kaydedildi",
        sub: `${closedUser.title} — yalnızca açık meta veriler korundu`,
      });
    }
    if (translateEnabled && list.length < 4) {
      list.push({
        tone: "purple",
        title: "TR Çeviri önbelleği aktif",
        sub: `${Object.keys(translations).length} gönderi çevrildi`,
      });
    }
    return list.slice(0, 4);
  }, [scrapeRuns, visibleSources, users, mode, translateEnabled, translations]);

  // JSONL Studio satır & önizleme verileri

const exportMeta = useMemo(
    () => [
      { k: "communities" as ExportKey, label: "Topluluklar", file: "communities.jsonl", rows: exportStats.communities, kb: 0.9 },
      { k: "users" as ExportKey, label: "Kişi Profilleri", file: "users.jsonl", rows: exportStats.users, kb: 1.2 },
      { k: "posts" as ExportKey, label: "Gönderiler", file: "posts.jsonl", rows: exportStats.posts, kb: 1.8 },
    ],
    [exportStats]
  );

  const exportTotals = useMemo(() => {
    let rows = 0;
    let totalKb = 0;
    for (const m of exportMeta) {
      if (exportChecks[m.k]) {
        rows += m.rows;
        totalKb += m.rows * (Number.isFinite(m.kb) ? m.kb : 0);
      }
    }
    return {
      rows,
      mb: (totalKb / 1024).toFixed(2),
    };
  }, [exportMeta, exportChecks]);

  const [exportSamples, setExportSamples] = useState<Record<JsonlTab, string[]>>({
  users: [],
  communities: [],
  posts: [],
});
const [isLoadingPreview, setIsLoadingPreview] = useState(false);

useEffect(() => {
  let cancelled = false;
  setIsLoadingPreview(true);

  fetchExportPreview(3)
    .then((data) => {
      if (!cancelled) {
        setExportSamples({
          users: data.users ?? [],
          communities: data.communities ?? [],
          posts: data.posts ?? [],
        });
      }
    })
    .catch(() => {
      if (!cancelled) {
        setExportSamples({ users: [], communities: [], posts: [] });
      }
    })
    .finally(() => {
      if (!cancelled) {
        setIsLoadingPreview(false);
      }
    });

  return () => {
    cancelled = true;
  };
}, [exportStats]);

const jsonlPreviewText = useMemo(() => {
  if (isLoadingPreview) {
    return "// Veritabanından örnek kayıtlar yükleniyor...";
  }
  const lines = exportSamples[jsonlTab] ?? [];
  if (!lines.length) {
    return `// Veritabanında '${jsonlTab}' koleksiyonuna ait kayıt bulunamadı.`;
  }
  return lines.join("\n");
}, [exportSamples, isLoadingPreview, jsonlTab]);

  // Komut paleti (proposal ile birebir)
  const commands = useMemo(
    () => [
      { label: "Genel Bakış (Bento Dashboard)", kbd: "G D", fn: () => setView("dashboard") },
      { label: "Gönderi Gezgini (Split-Pane)", kbd: "G E", fn: () => setView("explorer") },
      { label: "Kaynaklar & Profiller", kbd: "G S", fn: () => setView("sources") },
      { label: "Toplama Stüdyosu (Tarih-Saat & Konsol)", kbd: "G C", fn: () => setView("collector") },
      { label: "JSONL Dışa Aktarım Stüdyosu", kbd: "G X", fn: () => setView("export") },
      { label: "Topluluk / Kişi Modu Değiştir", kbd: "M", fn: () => handleSetMode(mode === "community" ? "user" : "community") },
      { label: "Türkçe İçerik Çevirisini Aç / Kapat", kbd: "T", fn: handleToggleTranslate },
      { label: "Canlı Veri Toplamayı Başlat", kbd: "R", fn: () => void startLiveScrape() },
      { label: "Açık / Koyu Tema Değiştir", kbd: "L", fn: () => setTheme((t) => (t === "dark" ? "light" : "dark")) },
    ],
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [mode, translateEnabled, isTranslating, overview?.is_running]
  );

  const filteredCommands = commands.filter(
    (c) => !cmdQuery.trim() || c.label.toLowerCase().includes(cmdQuery.trim().toLowerCase())
  );

  // Kişi Detayları türetilmiş verileri
  const userProfile = selectedUser?.profile_data ?? null;
  const isSelectedCommunity = selectedUser?.source_type === "community";
  const commProfile = (isSelectedCommunity ? (selectedUser?.profile_data ?? {}) : {}) as Record<string, any>;
  const userExtras = userProfile?.extras ?? null;
  const getListEntries = <T,>(block?: { items?: T[]; sample?: T[] } | null): T[] => {
    if (!block) return [];
    if (Array.isArray(block.items) && block.items.length > 0) return block.items;
    if (Array.isArray(block.sample) && block.sample.length > 0) return block.sample;
    return [];
  };
  const photoEntries: PhotoEntry[] = getListEntries(userExtras?.photos);
  const videoEntries: VideoEntry[] = getListEntries(userExtras?.videos);
  const subGroupEntries: SubscriptionGroupEntry[] =
    userExtras?.subscriptions?.groups_items?.length
      ? userExtras.subscriptions.groups_items
      : userExtras?.subscriptions?.groups_sample || [];

  const viewTitles: Record<WorkspaceView, string> = {
    dashboard: "Genel Bakış",
    explorer: "Gönderi Gezgini",
    sources: mode === "community" ? "Topluluklar" : "Kişi Profilleri",
    collector: "Toplama Stüdyosu",
    export: "JSONL Dışa Aktarım",
  };

  const totalViews = (posts?.items || []).reduce((a, b) => a + (b.views_count || 0), 0);
  const anyOverlayOpen = Boolean(selectedUser || addModalOpen || cmdOpen);

  return (
    <div className="shell">
      {/* SIDEBAR */}
      <aside className={`sidebar ${sidebarOpen ? "open" : ""}`}>
        <div className="brand">
          <div className="brand-mark">
            <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round">
              <circle cx="12" cy="12" r="9" opacity=".35" />
              <path d="M12 3a9 9 0 0 1 9 9" />
              <circle cx="12" cy="12" r="4" />
              <path d="M12 12 18.5 5.5" />
            </svg>
          </div>
          <div>
            <div className="brand-name">
              VK Pulse <span className="brand-tag">STUDIO</span>
            </div>
            <span className="brand-sub">OSINT & Veri Toplama Paneli</span>
          </div>
        </div>

        <div className="sb-scroll">
          <div className="sb-block">
            <div className="sb-title">Hedef Kapsamı</div>
            <div className="mode-pill-switch">
              <button
                type="button"
                className={`mode-opt ${mode === "community" ? "active" : ""}`}
                onClick={() => handleSetMode("community")}
              >
                <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                  <path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2" />
                  <circle cx="9" cy="7" r="4" />
                  <path d="M22 21v-2a4 4 0 0 0-3-3.87" />
                  <path d="M16 3.13a4 4 0 0 1 0 7.75" />
                </svg>
                Topluluklar
              </button>
              <button
                type="button"
                className={`mode-opt ${mode === "user" ? "active" : ""}`}
                onClick={() => handleSetMode("user")}
              >
                <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                  <path d="M19 21v-2a4 4 0 0 0-4-4H9a4 4 0 0 0-4 4v2" />
                  <circle cx="12" cy="7" r="4" />
                </svg>
                Kişiler
              </button>
            </div>
          </div>

          <div className="sb-block">
            <div className="sb-title">Çalışma Alanı</div>
            <nav className="nav">
              <button
                type="button"
                className={`nav-btn ${view === "dashboard" ? "active" : ""}`}
                onClick={() => { setView("dashboard"); setSidebarOpen(false); }}
              >
                <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9">
                  <rect x="3" y="3" width="7" height="9" rx="1.5" />
                  <rect x="14" y="3" width="7" height="5" rx="1.5" />
                  <rect x="14" y="12" width="7" height="9" rx="1.5" />
                  <rect x="3" y="16" width="7" height="5" rx="1.5" />
                </svg>
                Genel Bakış
              </button>

              <button
                type="button"
                className={`nav-btn ${view === "explorer" ? "active" : ""}`}
                onClick={() => { setView("explorer"); setSidebarOpen(false); }}
              >
                <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9">
                  <path d="M4 6h16M4 12h10M4 18h14" />
                </svg>
                Gönderi Gezgini
                <span className="nav-badge">{fmt(posts?.total ?? overview?.total_posts ?? 0)}</span>
              </button>

              <button
                type="button"
                className={`nav-btn ${view === "sources" ? "active" : ""}`}
                onClick={() => { setView("sources"); setSidebarOpen(false); }}
              >
                <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9">
                  <ellipse cx="12" cy="5" rx="9" ry="3" />
                  <path d="M3 5v14a9 3 0 0 0 18 0V5" />
                  <path d="M3 12a9 3 0 0 0 18 0" />
                </svg>
                <span>{mode === "community" ? "Topluluklar" : "Kişi Profilleri"}</span>
                <span className="nav-badge">{visibleSources.length}</span>
              </button>

              <button
                type="button"
                className={`nav-btn ${view === "collector" ? "active" : ""}`}
                onClick={() => { setView("collector"); setSidebarOpen(false); }}
              >
                <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9">
                  <polyline points="22 12 18 12 15 21 9 3 6 12 2 12" />
                </svg>
                Toplama Stüdyosu
                <span className="nav-badge">{overview?.is_running ? "Aktif" : "Hazır"}</span>
              </button>

              <button
                type="button"
                className={`nav-btn ${view === "export" ? "active" : ""}`}
                onClick={() => { setView("export"); setSidebarOpen(false); }}
              >
                <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9">
                  <path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4" />
                  <polyline points="7 10 12 15 17 10" />
                  <line x1="12" y1="15" x2="12" y2="3" />
                </svg>
                JSONL Dışa Aktarım
              </button>
            </nav>
          </div>

          <div className="sb-block">
            <div className="sb-title">Hızlı Erişim</div>
            <div className="sb-sources">
              {visibleSources.slice(0, 6).map((s) => (
                <button
                  key={s.id}
                  type="button"
                  className="sb-src-item"
                  onClick={() => {
                    setSidebarOpen(false);
                    if (s.source_type === "user") {
                      setSelectedUser(s);
                    } else {
                      setSourceId(String(s.id));
                      setPage(1);
                      setView("explorer");
                    }
                  }}
                >
                  <span
                    className="dot-sm"
                    style={{ background: s.is_active ? getDotColor(s.id) : "var(--text-3)" }}
                  />
                  <span style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap", flex: 1 }}>
                    {s.title}
                  </span>
                  <span style={{ fontFamily: "var(--font-mono)", fontSize: "11px", color: "var(--text-3)" }}>
                    {getSourcePostCount(s)}
                  </span>
                </button>
              ))}
              {visibleSources.length === 0 && (
                <div style={{ padding: "4px 10px", fontSize: "12px", color: "var(--text-3)" }}>
                  Henüz kaynak yok
                </div>
              )}
            </div>
          </div>
        </div>

        <div className="sb-footer">
          <div className="health-strip">
            <div className="health-row">
              <span>
                <span className={`live-dot ${overview?.is_running ? "pulse" : ""}`} />
                API & PostgreSQL
              </span>
              <strong>{apiLatencyMs !== null ? `${apiLatencyMs}ms` : "—"}</strong>
            </div>
            <div className="health-row">
              <span>
                <span className="live-dot" />
                VK Web API
              </span>
              <strong>v5.289</strong>
            </div>
          </div>

          <button
            type="button"
            className="btn"
            style={{ width: "100%", justifyContent: "space-between" }}
            onClick={() => setTheme((t) => (t === "dark" ? "light" : "dark"))}
          >
            <span style={{ display: "inline-flex", alignItems: "center", gap: "8px" }}>
              <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                <circle cx="12" cy="12" r="4" />
                <path d="M12 2v2m0 16v2M4.93 4.93l1.41 1.41m11.32 11.32 1.41 1.41M2 12h2m16 0h2M6.34 17.66l-1.41 1.41M19.07 4.93l-1.41 1.41" />
              </svg>
              <span>{theme === "dark" ? "Açık Temaya Geç" : "Koyu Temaya Geç"}</span>
            </span>
            <span className="chip chip-muted">{theme === "dark" ? "Koyu" : "Açık"}</span>
          </button>
        </div>
      </aside>

      {/* MAIN */}
      <div className="main">
        <header className="topbar">
          <button
            type="button"
            className="btn btn-icon mobile-btn"
            onClick={() => setSidebarOpen((v) => !v)}
            aria-label="Menü"
          >
            <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
              <line x1="3" y1="6" x2="21" y2="6" />
              <line x1="3" y1="12" x2="21" y2="12" />
              <line x1="3" y1="18" x2="21" y2="18" />
            </svg>
          </button>

          <div className="crumb">
            <span className="crumb-parent">{mode === "community" ? "Topluluklar" : "Kişi Profilleri"}</span>
            <span className="crumb-sep">/</span>
            <span className="crumb-current">{viewTitles[view]}</span>
          </div>

          <button
            type="button"
            className="cmd-trigger"
            onClick={() => {
              setCmdQuery("");
              setCmdOpen(true);
            }}
          >
            <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
              <circle cx="11" cy="11" r="8" />
              <path d="m21 21-4.3-4.3" />
            </svg>
            <span>Hızlı komut veya içerik ara...</span>
            <span className="kbd">⌘K</span>
          </button>

          <button
            type="button"
            className={`pill-toggle ${translateEnabled ? "active" : ""}`}
            onClick={handleToggleTranslate}
          >
            <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
              <path d="m5 8 6 6" />
              <path d="m4 14 6-6 2-3" />
              <path d="M2 5h12" />
              <path d="M7 2h1" />
              <path d="m22 22-5-10-5 10" />
              <path d="M14 18h6" />
            </svg>
            <span>{isTranslating ? "Çevriliyor..." : "TR Çeviri"}</span>
          </button>

          <button
            type="button"
            className="btn"
            onClick={() => {
              setSourceErr(null);
              setNewRef("");
              setSuggestions([]);
              setAddModalOpen(true);
            }}
          >
            <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2">
              <line x1="12" y1="5" x2="12" y2="19" />
              <line x1="5" y1="12" x2="19" y2="12" />
            </svg>
            <span>{mode === "community" ? "Topluluk Ekle" : "Kişi Ekle"}</span>
          </button>

          <button
            type="button"
            className="btn btn-primary"
            disabled={overview?.is_running}
            onClick={() => void startLiveScrape()}
          >
            <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2">
              <polygon points="6 3 20 12 6 21 6 3" />
            </svg>
            <span>{overview?.is_running ? "Toplanıyor..." : "Veri Topla"}</span>
          </button>
        </header>

        <main className="content">
          {/* LIVE COLLECTOR PROGRESS DOCK */}
          {overview?.is_running && (
            <section className="collector-dock">
              <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: "12px", marginBottom: "10px", flexWrap: "wrap" }}>
                <div style={{ display: "flex", alignItems: "center", gap: "10px" }}>
                  <span className="live-dot pulse" style={{ background: "var(--accent-2)", boxShadow: "0 0 0 4px var(--accent-soft)" }} />
                  <strong style={{ fontSize: "13.5px" }}>AsyncTaskManager — Canlı Veri Toplama</strong>
                  <span className="chip chip-accent">%{dockAvgPct}</span>
                </div>
                <div style={{ display: "flex", alignItems: "center", gap: "8px" }}>
                  <span style={{ fontFamily: "var(--font-mono)", fontSize: "11.5px", color: "var(--text-3)" }}>
                    {dockDonePosts} / {dockTargetPosts || "?"} gönderi işlendi
                  </span>
                  <button type="button" className="btn btn-danger btn-sm" onClick={() => void stopLiveScrape()}>
                    Durdur
                  </button>
                </div>
              </div>
              <div className="prog-track">
                <div className="prog-bar" style={{ width: `${dockAvgPct}%` }} />
              </div>
              {activeProgressList.length > 0 && (
                <div className="prog-grid">
                  {activeProgressList.map((item) => {
                    const src = sources.find((s) => s.id === item.source_id);
                    return (
                      <div className="prog-card" key={item.source_id}>
                        <div style={{ display: "flex", justifyContent: "space-between", fontSize: "12px", marginBottom: "6px" }}>
                          <strong style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                            {src?.title || `Kaynak #${item.source_id}`}
                          </strong>
                          <span style={{ fontFamily: "var(--font-mono)", color: "var(--text-3)" }}>%{item.percent}</span>
                        </div>
                        <div className="prog-track" style={{ height: "5px" }}>
                          <div className={`prog-bar prog-bar-${item.status}`} style={{ width: `${item.percent}%` }} />
                        </div>
                      </div>
                    );
                  })}
                </div>
              )}
            </section>
          )}

          {/* VIEW 1: DASHBOARD (BENTO) */}
          {view === "dashboard" && (
            <section className="view-panel">
              <div className="kpi-row">
                <div className="kpi">
                  <div className="kpi-head">
                    <span>{mode === "community" ? "İzlenen Topluluk" : "İzlenen Kişi"}</span>
                    <span className="chip chip-success">{overview?.active_sources ?? 0} aktif</span>
                  </div>
                  <div className="kpi-body">
                    <div className="kpi-num">{overview?.total_sources ?? visibleSources.length}</div>
                    <SparkSvg points={[2, 2, 3, 3, 3, 4, visibleSources.length + 1]} stroke="var(--accent)" />
                  </div>
                  <div className="kpi-foot">
                    {Math.max(0, (overview?.total_sources ?? visibleSources.length) - (overview?.active_sources ?? 0))} pasif kaynak tarama dışı
                  </div>
                </div>

                <div className="kpi">
                  <div className="kpi-head">
                    <span>Arşivlenen Gönderi</span>
                    <span className="chip chip-accent">+{overview?.last_run?.added_count ?? 0} son çalışma</span>
                  </div>
                  <div className="kpi-body">
                    <div className="kpi-num">{fmt(overview?.total_posts ?? 0)}</div>
                    <SparkSvg points={trendData.map((d) => d.posts + 1)} stroke="var(--accent-2)" />
                  </div>
                  <div className="kpi-foot">Mükerrer korumalı PostgreSQL kaydı</div>
                </div>

                <div className="kpi">
                  <div className="kpi-head">
                    <span>Etkileşim Erişimi</span>
                    <span className="chip chip-success">{posts?.items.length ?? 0} gönderi</span>
                  </div>
                  <div className="kpi-body">
                    <div className="kpi-num">{fmt(totalViews)}</div>
                    <SparkSvg points={trendData.map((d) => Math.max(1, d.views))} stroke="var(--success)" />
                  </div>
                  <div className="kpi-foot">Örneklem gönderi toplam görüntülenmesi</div>
                </div>

                <div className="kpi">
                  <div className="kpi-head">
                    <span>Toplama Motoru</span>
                    <span className={`chip ${overview?.is_running ? "chip-accent" : "chip-muted"}`}>
                      {overview?.last_run ? `Run #${overview.last_run.id}` : "Bekliyor"}
                    </span>
                  </div>
                  <div className="kpi-body">
                    <div className="kpi-num" style={{ fontSize: "21px", paddingBottom: "3px" }}>
                      {overview?.is_running
                        ? "Aktif..."
                        : overview?.last_run
                        ? STATUS_LABELS[overview.last_run.status] || overview.last_run.status
                        : "Hazır"}
                    </div>
                    <SparkSvg points={[12, 14, 11, 15, 9, 14, 13]} stroke="var(--purple)" />
                  </div>
                  <div className="kpi-foot">Son tarama: {fmtDate(overview?.last_run?.started_at)}</div>
                </div>
              </div>

              <div className="bento">
                <div className="card">
                  <div className="chart-header">
                    <div>
                      <div className="chart-title">Veri Toplama & Etkileşim Trendi</div>
                      <div className="chart-sub">
                        Son 7 günde çekilen gönderi hacmi ve ortalama görüntülenme
                      </div>
                    </div>
                    <div style={{ display: "flex", gap: "6px" }}>
                      <span className="chip chip-accent">Gönderi Hacmi</span>
                      <span className="chip chip-success">7 Gün</span>
                    </div>
                  </div>

                  <div className="chart-box">
                    <div
                      className="chart-tooltip"
                      style={{
                        opacity: hoveredPtIdx !== null ? 1 : 0,
                        left:
                          hoveredPtIdx !== null
                            ? `min(calc(${(chart.pts[hoveredPtIdx].x / chart.W) * 100}% - 40px), calc(100% - 190px))`
                            : 0,
                        top:
                          hoveredPtIdx !== null
                            ? `${Math.max(4, (chart.pts[hoveredPtIdx].y / chart.H) * 100 - 24)}%`
                            : 0,
                      }}
                    >
                      {hoveredPtIdx !== null && (
                        <>
                          <strong style={{ display: "block", marginBottom: "2px" }}>
                            {chart.pts[hoveredPtIdx].day}
                          </strong>
                          <span style={{ color: "var(--accent-2)", fontFamily: "var(--font-mono)" }}>
                            {chart.pts[hoveredPtIdx].posts} gönderi
                          </span>{" "}
                          •{" "}
                          <span style={{ color: "var(--text-3)" }}>
                            {fmt(chart.pts[hoveredPtIdx].views)} görüntülenme
                          </span>
                        </>
                      )}
                    </div>

                    <svg viewBox={`0 0 ${chart.W} ${chart.H}`} width="100%" height="100%" preserveAspectRatio="none" style={{ overflow: "visible" }}>
                      <defs>
                        <linearGradient id="areaGrad" x1="0" y1="0" x2="0" y2="1">
                          <stop offset="0%" stopColor="var(--accent)" stopOpacity="0.35" />
                          <stop offset="100%" stopColor="var(--accent)" stopOpacity="0" />
                        </linearGradient>
                        <linearGradient id="lineGrad" x1="0" y1="0" x2="1" y2="0">
                          <stop offset="0%" stopColor="var(--accent)" />
                          <stop offset="100%" stopColor="var(--accent-2)" />
                        </linearGradient>
                      </defs>
                      {[0, 0.33, 0.66, 1].map((t) => {
                        const y = chart.padT + chart.plotH * (1 - t);
                        return (
                          <g key={t}>
                            <line x1={chart.padL} y1={y} x2={chart.W - chart.padR} y2={y} stroke="var(--border)" strokeDasharray="3 4" />
                            <text x={chart.padL - 8} y={y + 4} textAnchor="end" fill="var(--text-3)" fontSize="10.5" fontFamily="var(--font-mono)">
                              {Math.round(chart.maxVal * t)}
                            </text>
                          </g>
                        );
                      })}
                      <path d={chart.area} fill="url(#areaGrad)" />
                      <path d={chart.line} fill="none" stroke="url(#lineGrad)" strokeWidth="2.6" strokeLinecap="round" />
                      {chart.pts.map((p, idx) => (
                        <g key={p.key}>
                          <text x={p.x} y={chart.H - 6} textAnchor="middle" fill="var(--text-3)" fontSize="10.5">
                            {p.day}
                          </text>
                          <g
                            style={{ cursor: "pointer" }}
                            onMouseEnter={() => setHoveredPtIdx(idx)}
                            onMouseLeave={() => setHoveredPtIdx(null)}
                          >
                            <circle cx={p.x} cy={p.y} r="14" fill="transparent" />
                            <circle cx={p.x} cy={p.y} r="4.5" fill="var(--surface)" stroke="var(--accent-2)" strokeWidth="2.5" />
                          </g>
                        </g>
                      ))}
                    </svg>
                  </div>
                </div>

                <div className="card" style={{ display: "flex", flexDirection: "column", gap: "12px" }}>
                  <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between" }}>
                    <div>
                      <div className="chart-title">Canlı Olay Akışı</div>
                      <div className="chart-sub">Senkronizasyon, yeni gönderi ve takipçi hareketleri</div>
                    </div>
                    <span className="chip chip-muted">Gerçek Zamanlı</span>
                  </div>

                  <div className="timeline">
                    {timelineEvents.map((it, idx) => {
                      const toneMap = {
                        success: { background: "var(--success-soft)", color: "var(--success)" },
                        accent: { background: "var(--accent-soft)", color: "var(--accent-hover)" },
                        warning: { background: "var(--warning-soft)", color: "var(--warning)" },
                        danger: { background: "var(--danger-soft)", color: "var(--danger)" },
                        purple: { background: "var(--purple-soft)", color: "var(--purple)" },
                      };
                      return (
                        <div className="tl-item" key={idx}>
                          <div className="tl-ico" style={toneMap[it.tone]}>
                            <CheckIcon />
                          </div>
                          <div style={{ minWidth: 0 }}>
                            <div style={{ fontSize: "12.5px", fontWeight: 600 }}>{it.title}</div>
                            <div style={{ fontSize: "11.5px", color: "var(--text-3)" }}>{it.sub}</div>
                          </div>
                        </div>
                      );
                    })}
                    {timelineEvents.length === 0 && (
                      <div style={{ padding: "20px", textAlign: "center", color: "var(--text-3)", fontSize: "12.5px" }}>
                        Henüz olay kaydı yok.
                      </div>
                    )}
                  </div>
                </div>
              </div>

              <div className="card">
                <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: "10px", marginBottom: "14px", flexWrap: "wrap" }}>
                  <div>
                    <div className="chart-title">Öne Çıkan Son Gönderiler</div>
                    <div className="chart-sub">
                      Bir kayda tıklayarak Gönderi Gezgini'nde tam metin, çeviri ve yorumlarıyla inceleyin
                    </div>
                  </div>
                  <button type="button" className="btn btn-sm" onClick={() => setView("explorer")}>
                    Tüm Akışı Aç →
                  </button>
                </div>

                <div className="table-box" style={{ border: "none", borderRadius: "10px", overflowX: "auto" }}>
                  <table>
                    <thead>
                      <tr>
                        <th>Kaynak</th>
                        <th>İçerik Önizleme</th>
                        <th>Tarih</th>
                        <th>Beğeni</th>
                        <th>Yorum</th>
                        <th>Görüntülenme</th>
                      </tr>
                    </thead>
                    <tbody>
                      {(posts?.items || []).slice(0, 6).map((p) => {
                        const src = sources.find((s) => s.id === p.source_id);
                        const txt = renderText(p.id, p.text_preview);
                        return (
                          <tr
                            key={p.id}
                            style={{ cursor: "pointer" }}
                            onClick={() => {
                              setView("explorer");
                              void openPostDetail(p.id);
                            }}
                          >
                            <td>
                              <div style={{ display: "flex", alignItems: "center", gap: "9px", whiteSpace: "nowrap" }}>
                                <div
                                  className={`avatar ${mode === "user" ? "round" : ""}`}
                                  style={{ width: 28, height: 28, fontSize: "10.5px", background: getGradient(p.source_id) }}
                                >
                                  {src?.profile_data?.photo ? (
                                    <img src={src.profile_data.photo} alt={p.source_title} />
                                  ) : (
                                    getInitials(p.source_title)
                                  )}
                                </div>
                                <strong>{p.source_title}</strong>
                              </div>
                            </td>
                            <td style={{ maxWidth: "440px", color: "var(--text-2)" }}>
                              {translateEnabled && translations[p.id] && (
                                <span className="chip chip-purple" style={{ marginRight: "6px" }}>TR</span>
                              )}
                              {txt.slice(0, 96)}
                              {txt.length > 96 ? "…" : ""}
                            </td>
                            <td style={{ whiteSpace: "nowrap", fontFamily: "var(--font-mono)", fontSize: "11.5px", color: "var(--text-3)" }}>
                              {fmtDate(p.published_at)}
                            </td>
                            <td style={{ fontFamily: "var(--font-mono)" }}>{fmt(p.likes_count)}</td>
                            <td style={{ fontFamily: "var(--font-mono)" }}>{fmt(p.comments_count)}</td>
                            <td style={{ fontFamily: "var(--font-mono)" }}>{fmt(p.views_count)}</td>
                          </tr>
                        );
                      })}
                      {(!posts || posts.items.length === 0) && (
                        <tr>
                          <td colSpan={6} style={{ textAlign: "center", color: "var(--text-3)", padding: "28px" }}>
                            Henüz bu kapsamda gönderi yok.
                          </td>
                        </tr>
                      )}
                    </tbody>
                  </table>
                </div>
              </div>
            </section>
          )}

          {/* VIEW 2: SPLIT-PANE POST EXPLORER */}
          {view === "explorer" && (
            <section className="view-panel">
              <div className="toolbar">
                <div style={{ position: "relative", flex: 1, minWidth: "210px" }}>
                  <svg
                    width="14"
                    height="14"
                    viewBox="0 0 24 24"
                    fill="none"
                    stroke="currentColor"
                    strokeWidth="2"
                    style={{ position: "absolute", left: "10px", top: "50%", transform: "translateY(-50%)", color: "var(--text-3)" }}
                  >
                    <circle cx="11" cy="11" r="8" />
                    <path d="m21 21-4.3-4.3" />
                  </svg>
                  <input
                    className="input"
                    style={{ width: "100%", paddingLeft: "32px" }}
                    placeholder="Gönderi metninde veya kaynakta filtrele..."
                    value={q}
                    onChange={(e) => { setQ(e.target.value); setPage(1); }}
                  />
                </div>
                <select
                  className="select"
                  value={sourceId}
                  onChange={(e) => { setSourceId(e.target.value); setPage(1); }}
                >
                  <option value="">Tüm Kaynaklar ({visibleSources.length})</option>
                  {visibleSources.map((s) => (
                    <option key={s.id} value={s.id}>{s.title}</option>
                  ))}
                </select>
                <input
                  className="input"
                  type="date"
                  value={dateFrom}
                  onChange={(e) => { setDateFrom(e.target.value); setPage(1); }}
                  title="Başlangıç tarihi"
                />
                <input
                  className="input"
                  type="date"
                  value={dateTo}
                  onChange={(e) => { setDateTo(e.target.value); setPage(1); }}
                  title="Bitiş tarihi"
                />
                <select
                  className="select"
                  value={explorerSort}
                  onChange={(e) => { setExplorerSort(e.target.value as ExplorerSort); setPage(1); }}
                >
                  <option value="newest">En Yeni</option>
                  <option value="oldest">En Eski</option>
                  <option value="likes">En Çok Beğenilen</option>
                  <option value="views">En Çok Görüntülenen</option>
                </select>
                <button
                  type="button"
                  className="btn btn-sm btn-ghost"
                  onClick={() => {
                    setQ("");
                    setSourceId("");
                    setDateFrom("");
                    setDateTo("");
                    setExplorerSort("newest");
                    setPage(1);
                  }}
                >
                  Sıfırla
                </button>
              </div>

              <div className="explorer">
                <div className="feed-list">
                  {explorerPosts.map((p) => {
                    const src = sources.find((s) => s.id === p.source_id);
                    const txt = renderText(p.id, p.text_preview);
                    return (
                      <div
                        key={p.id}
                        className={`feed-item ${p.id === selectedPostId ? "selected" : ""}`}
                        onClick={() => void openPostDetail(p.id)}
                      >
                        <div style={{ display: "flex", alignItems: "center", gap: "10px" }}>
                          <div
                            className={`avatar ${mode === "user" ? "round" : ""}`}
                            style={{ background: getGradient(p.source_id) }}
                          >
                            {src?.profile_data?.photo ? (
                              <img src={src.profile_data.photo} alt={p.source_title} />
                            ) : (
                              getInitials(p.source_title)
                            )}
                          </div>
                          <div style={{ minWidth: 0, flex: 1 }}>
                            <div style={{ fontWeight: 700, fontSize: "13px", display: "flex", alignItems: "center", gap: "5px" }}>
                              <span style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                                {p.source_title}
                              </span>
                              {src?.profile_data?.is_verified && <VerifiedIcon />}
                            </div>
                            <div style={{ fontSize: "11.5px", color: "var(--text-3)", fontFamily: "var(--font-mono)" }}>
                              {fmtDate(p.published_at)} • #{p.vk_post_id}
                            </div>
                          </div>
                          {translateEnabled && translations[p.id] && <span className="chip chip-purple">TR</span>}
                        </div>

                        <div className="post-snippet">{txt}</div>

                        <div className="metric-row">
                          <span><HeartIcon /> {fmt(p.likes_count)}</span>
                          <span><CommentIcon /> {fmt(p.comments_count)}</span>
                          <span><ShareIcon /> {fmt(p.reposts_count)}</span>
                          <span><EyeIcon /> {fmt(p.views_count)}</span>
                        </div>
                      </div>
                    );
                  })}

                  {explorerPosts.length === 0 && (
                    <div className="card" style={{ textAlign: "center", padding: "42px", color: "var(--text-3)" }}>
                      Filtreye uyan gönderi bulunamadı.
                    </div>
                  )}

                  {posts && posts.total_pages > 1 && (
                    <div className="pagination">
                      <button type="button" className="btn btn-sm" disabled={page <= 1} onClick={() => setPage((p) => p - 1)}>
                        Önceki
                      </button>
                      <span style={{ fontSize: "12px", color: "var(--text-3)", fontFamily: "var(--font-mono)" }}>
                        Sayfa {page} / {posts.total_pages}
                      </span>
                      <button type="button" className="btn btn-sm" disabled={page >= posts.total_pages} onClick={() => setPage((p) => p + 1)}>
                        Sonraki
                      </button>
                    </div>
                  )}
                </div>

                {/* Sticky Inspector */}
                <div className="inspector">
                  {loadingPostDetail && !selectedPost ? (
                    <div style={{ padding: "48px", textAlign: "center", color: "var(--text-3)" }}>Yükleniyor...</div>
                  ) : !selectedPost ? (
                    <div style={{ padding: "48px", textAlign: "center", color: "var(--text-3)" }}>
                      İncelemek için soldan bir gönderi seçin.
                    </div>
                  ) : (
                    <>
                      <div className="inspector-head">
                        <div style={{ display: "flex", alignItems: "center", gap: "10px", minWidth: 0 }}>
                          <div
                            className={`avatar ${mode === "user" ? "round" : ""}`}
                            style={{ background: getGradient(selectedPost.source_id) }}
                          >
                            {getInitials(selectedPost.source_title)}
                          </div>
                          <div style={{ minWidth: 0 }}>
                            <div style={{ fontWeight: 700, fontSize: "14px", display: "flex", alignItems: "center", gap: "5px" }}>
                              <span style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                                {selectedPost.source_title}
                              </span>
                            </div>
                            <div style={{ fontSize: "11.5px", color: "var(--text-3)", fontFamily: "var(--font-mono)" }}>
                              wall{selectedPost.vk_owner_id ?? ""}_{selectedPost.vk_post_id} • {fmtDate(selectedPost.published_at)}
                            </div>
                          </div>
                        </div>
                        <div style={{ display: "flex", gap: "6px", flexShrink: 0 }}>
                          <button
                            type="button"
                            className={`btn btn-sm ${translateEnabled ? "pill-toggle active" : ""}`}
                            onClick={handleToggleTranslate}
                          >
                            {translateEnabled ? "Orijinal" : "TR Çevir"}
                          </button>
                          <a className="btn btn-sm" href={selectedPost.url} target="_blank" rel="noreferrer">
                            VK <ExtIcon />
                          </a>
                        </div>
                      </div>

                      <div className="inspector-body">
                        <div className="post-full-box">
                          {translateEnabled && translations[selectedPost.id] && (
                            <div style={{ marginBottom: "8px" }}>
                              <span className="chip chip-purple">Türkçe Çeviri Aktif • Önbellekli</span>
                            </div>
                          )}
                          {translateEnabled && translations[selectedPost.id]
                            ? translations[selectedPost.id]
                            : selectedPost.text || "(Metin yok)"}
                        </div>

                        <div className="stat-strip">
                          <div className="stat-cell"><span>Beğeni</span><strong>{fmt(selectedPost.likes_count)}</strong></div>
                          <div className="stat-cell"><span>Yorum</span><strong>{fmt(selectedPost.comments_count)}</strong></div>
                          <div className="stat-cell"><span>Paylaşım</span><strong>{fmt(selectedPost.reposts_count)}</strong></div>
                          <div className="stat-cell"><span>Görüntülenme</span><strong>{fmt(selectedPost.views_count)}</strong></div>
                        </div>

                        {selectedPost.attachments && selectedPost.attachments.length > 0 && (
                          <div>
                            <div style={{ fontSize: "11.5px", fontWeight: 700, textTransform: "uppercase", letterSpacing: "0.06em", color: "var(--text-3)", marginBottom: "7px" }}>
                              Ekler ({selectedPost.attachments.length})
                            </div>
                            <div style={{ display: "flex", flexWrap: "wrap", gap: "7px" }}>
                              {selectedPost.attachments.map((a, idx) =>
                                a.type === "photo" && a.url ? (
                                  <a key={idx} href={a.url} target="_blank" rel="noreferrer">
                                    <img src={a.url} alt={a.title || "Ek"} className="media-photo" />
                                  </a>
                                ) : (
                                  <a
                                    key={idx}
                                    href={a.url || "#"}
                                    target={a.url ? "_blank" : undefined}
                                    rel="noreferrer"
                                    className="media-chip"
                                  >
                                    <PaperclipIcon /> <strong>{a.type}:</strong> {a.title || a.url || "Ek"}
                                  </a>
                                )
                              )}
                            </div>
                          </div>
                        )}

                        {/* Beğenenler */}
                        <div>
                          <div style={{ fontSize: "12.5px", fontWeight: 700, marginBottom: "7px" }}>
                            Beğenenler (
                            {engagement?.likes_accessible
                              ? fmt(engagement.likes_total ?? engagement.likers.length)
                              : fmt(selectedPost.likes_count)}
                            )
                          </div>
                          {loadingEngagement ? (
                            <div style={{ fontSize: "12px", color: "var(--text-3)" }}>Beğenenler kontrol ediliyor...</div>
                          ) : engagement && engagement.likers.length > 0 ? (
                            <div style={{ display: "flex", flexWrap: "wrap", gap: "6px" }}>
                              {engagement.likers.map((lk) => (
                                <a key={lk.id} href={lk.url} target="_blank" rel="noreferrer" className="liker-pill">
                                  {lk.photo && <img src={lk.photo} alt={lk.name} />}
                                  <span>{lk.name}</span>
                                </a>
                              ))}
                            </div>
                          ) : (
                            <div style={{ fontSize: "12px", color: "var(--text-3)" }}>
                              {engagement?.likes_accessible
                                ? "Beğeni listesi boş veya anonim erişimde gizli."
                                : "Beğeni listesi anonim erişimde görüntülenemiyor."}
                            </div>
                          )}
                        </div>

                        {/* Yorumlar */}
                        <div>
                          <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", marginBottom: "9px" }}>
                            <span style={{ fontSize: "13px", fontWeight: 700 }}>
                              Yorumlar ({fmt(commentsTotal ?? selectedPost.comments_count)})
                            </span>
                            <button
                              type="button"
                              className="btn btn-sm"
                              disabled={loadingComments}
                              onClick={() => {
                                void fetchCommentsPage(selectedPost.id, commentsPage);
                                toast("Yorumlar VK API üzerinden yenilendi.", "success");
                              }}
                            >
                              <RefreshIcon /> {loadingComments ? "Yükleniyor..." : "Yorumları Çek"}
                            </button>
                          </div>

                          {commentsError && (
                            <div style={{ color: "var(--danger)", fontSize: "12px", marginBottom: "8px" }}>{commentsError}</div>
                          )}

                          <div style={{ display: "flex", flexDirection: "column", gap: "8px" }}>
                            {commentsList.length > 0 ? (
                              commentsList.map((c) => (
                                <div className="comment-card" key={c.vk_comment_id}>
                                  <div style={{ display: "flex", justifyContent: "space-between", fontSize: "12px", marginBottom: "4px", gap: "8px" }}>
                                    <strong>{c.author_name || (c.from_id ? `id${c.from_id}` : "Bilinmeyen")}</strong>
                                    <span style={{ color: "var(--text-3)", fontFamily: "var(--font-mono)", display: "inline-flex", alignItems: "center", gap: "6px" }}>
                                      {fmtDate(c.published_at)} • <HeartIcon /> {c.likes_count}
                                    </span>
                                  </div>
                                  {c.text && (
                                    <div style={{ fontSize: "12.8px", color: "var(--text-2)", whiteSpace: "pre-wrap" }}>
                                      {c.text}
                                    </div>
                                  )}
                                  {(c.replies || []).map((r) => (
                                    <div className="comment-reply" key={r.vk_comment_id}>
                                      <div style={{ display: "flex", justifyContent: "space-between", fontSize: "11.5px", marginBottom: "2px", gap: "8px" }}>
                                        <strong>{r.author_name || (r.from_id ? `id${r.from_id}` : "Bilinmeyen")}</strong>
                                        <span style={{ color: "var(--text-3)", fontFamily: "var(--font-mono)" }}>
                                          {fmtDate(r.published_at)} • {r.likes_count}
                                        </span>
                                      </div>
                                      {r.text && (
                                        <div style={{ fontSize: "12.3px", color: "var(--text-2)", whiteSpace: "pre-wrap" }}>
                                          {r.text}
                                        </div>
                                      )}
                                    </div>
                                  ))}
                                </div>
                              ))
                            ) : (
                              !loadingComments && (
                                <div style={{ padding: "14px", borderRadius: "10px", background: "var(--bg-elevated)", border: "1px dashed var(--border)", fontSize: "12.5px", color: "var(--text-3)" }}>
                                  Henüz senkronize edilmiş yorum yok.
                                </div>
                              )
                            )}
                          </div>

                          {commentsTotalPages > 1 && (
                            <div className="pagination" style={{ marginTop: "10px" }}>
                              <button
                                type="button"
                                className="btn btn-sm"
                                disabled={loadingComments || commentsPage <= 1}
                                onClick={() => void fetchCommentsPage(selectedPost.id, commentsPage - 1)}
                              >
                                Önceki
                              </button>
                              <span style={{ fontSize: "12px", color: "var(--text-3)", fontFamily: "var(--font-mono)" }}>
                                Sayfa {commentsPage} / {commentsTotalPages}
                              </span>
                              <button
                                type="button"
                                className="btn btn-sm"
                                disabled={loadingComments || commentsPage >= commentsTotalPages}
                                onClick={() => void fetchCommentsPage(selectedPost.id, commentsPage + 1)}
                              >
                                Sonraki
                              </button>
                            </div>
                          )}
                        </div>
                      </div>
                    </>
                  )}
                </div>
              </div>
            </section>
          )}

          {/* VIEW 3: SOURCES */}
          {view === "sources" && (
            <section className="view-panel">
              <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: "12px", marginBottom: "16px", flexWrap: "wrap" }}>
                <div>
                  <h2 style={{ fontSize: "18px", fontWeight: 800, letterSpacing: "-0.02em" }}>
                    {mode === "community" ? "Takip Edilen Topluluklar" : "Takip Edilen Kişi Profilleri"}
                  </h2>
                  <p style={{ fontSize: "12.5px", color: "var(--text-3)" }}>
                    Aktif kaynaklar zamanlı ve manuel toplamalara dahil edilir. Kişi profillerinde Detayları çekmecesiyle kapalı/açık erişim matrisi ve takipten çıkanlar izlenebilir.
                  </p>
                </div>
                <div style={{ display: "flex", gap: "8px" }}>
                  <button
                    type="button"
                    className="btn"
                    onClick={() => handleSetMode(mode === "community" ? "user" : "community")}
                  >
                    <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                      <path d="M17 2l4 4-4 4" />
                      <path d="M3 11v-1a4 4 0 0 1 4-4h14" />
                      <path d="M7 22l-4-4 4-4" />
                      <path d="M21 13v1a4 4 0 0 1-4 4H3" />
                    </svg>
                    Mod Değiştir
                  </button>
                  <button
                    type="button"
                    className="btn btn-primary"
                    onClick={() => {
                      setSourceErr(null);
                      setNewRef("");
                      setSuggestions([]);
                      setAddModalOpen(true);
                    }}
                  >
                    + Yeni Kaynak
                  </button>
                </div>
              </div>

              <div className="sources-grid">
                {visibleSources.map((s) => {
                  const grad = getGradient(s.id);
                  const prog = progressMap[s.id];
                  const coverUrl = (s.profile_data as Record<string, any> | null)?.cover_url;
                  const activity = (s.profile_data as Record<string, any> | null)?.activity;
                  const membersCount =
                    (s.profile_data as Record<string, any> | null)?.members_count ??
                    s.profile_data?.followers_count;

                  return (
                    <div className={`src-card ${s.is_active ? "" : "paused"}`} key={s.id}>
                      <div
                        className="src-cover"
                        style={
                          coverUrl
                            ? {
                                backgroundImage: `url(${coverUrl})`,
                                backgroundSize: "cover",
                                backgroundPosition: "center",
                              }
                            : { background: grad, opacity: 0.88 }
                        }
                      />
                      <div className="src-body">
                        <div className="src-avatar-row">
                          <div
                            className={`src-avatar-lg ${s.source_type === "user" ? "round" : ""}`}
                            style={{ background: grad }}
                          >
                            {s.profile_data?.photo ? (
                              <img src={s.profile_data.photo} alt={s.title} />
                            ) : (
                              getInitials(s.title)
                            )}
                            {s.profile_data?.is_online && (
                              <span
                                className="online-pin"
                                style={{ width: 12, height: 12, borderColor: "var(--surface)" }}
                              />
                            )}
                          </div>
                          <div style={{ display: "flex", alignItems: "center", gap: "8px", paddingBottom: "2px" }}>
                            <span style={{ fontSize: "11.5px", color: "var(--text-3)" }}>
                              {s.is_active ? "Aktif" : "Pasif"}
                            </span>
                            <button
                              type="button"
                              className={`switch ${s.is_active ? "on" : ""}`}
                              onClick={() => void handleToggleSource(s)}
                              aria-label="Aktif/Pasif"
                            />
                          </div>
                        </div>

                        <div>
                          <div style={{ fontWeight: 700, fontSize: "15px", display: "flex", alignItems: "center", gap: "5px" }}>
                            <span style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                              {s.title}
                            </span>
                            {(s.profile_data?.is_verified || (s.profile_data as Record<string, any> | null)?.verified) && (
                              <VerifiedIcon />
                            )}
                          </div>
                          <a
                            href={s.url}
                            target="_blank"
                            rel="noreferrer"
                            style={{ fontSize: "12px", color: "var(--text-3)", fontFamily: "var(--font-mono)" }}
                          >
                            @{s.screen_name || (s.source_type === "user" ? `id${s.vk_owner_id}` : s.vk_owner_id)} • id{" "}
                            {s.vk_owner_id}
                          </a>
                        </div>

                        <div style={{ display: "flex", flexWrap: "wrap", gap: "6px" }}>
                          {s.sync_status === "pending" || s.sync_status === "processing" ? (
                            <span className="chip chip-accent">Senkronize ediliyor</span>
                          ) : s.sync_status === "failed" ? (
                            <span className="chip chip-danger" title={s.sync_error || ""}>
                              Senkron hatası
                            </span>
                          ) : (
                            <span className="chip chip-success">
                              <CheckIcon /> Hazır
                            </span>
                          )}

                          {s.is_closed ? (
                            <span className="chip chip-warning">
                              <LockIcon /> {s.source_type === "user" ? "Kapalı Profil" : "Kapalı Topluluk"}
                            </span>
                          ) : (
                            <span className="chip chip-muted">
                              {s.source_type === "user" ? "Açık Profil" : "Açık Topluluk"}
                            </span>
                          )}

                          {s.source_type === "community" && activity && (
                            <span className="chip chip-muted">{activity}</span>
                          )}
                        </div>

                        <div className="stat-strip" style={{ gridTemplateColumns: "1fr 1fr" }}>
                          <div className="stat-cell">
                            <span>{s.source_type === "community" ? "Üye" : "Takipçi"}</span>
                            <strong>{fmt(s.source_type === "community" ? membersCount : s.profile_data?.followers_count)}</strong>
                          </div>
                          <div className="stat-cell">
                            <span>Arşiv Gönderi</span>
                            <strong>{fmt(getSourcePostCount(s))}</strong>
                          </div>
                        </div>

                        {prog && (
                          <div>
                            <div
                              style={{
                                display: "flex",
                                justifyContent: "space-between",
                                fontSize: "11.5px",
                                color: "var(--text-3)",
                                marginBottom: "4px",
                              }}
                            >
                              <span>{STATUS_LABELS[prog.status] || prog.status}</span>
                              <span style={{ fontFamily: "var(--font-mono)" }}>
                                {prog.target != null
                                  ? `${prog.fetched}/${prog.target} (%${prog.percent})`
                                  : `${prog.fetched} gönderi`}
                              </span>
                            </div>
                            <div className="prog-track" style={{ height: "5px" }}>
                              <div className={`prog-bar prog-bar-${prog.status}`} style={{ width: `${prog.percent}%` }} />
                            </div>
                          </div>
                        )}

                        <div style={{ display: "flex", gap: "7px", marginTop: "auto" }}>
                          <button
                            type="button"
                            className="btn btn-primary btn-sm"
                            style={{ flex: 1 }}
                            onClick={() => setSelectedUser(s)}
                          >
                            {s.source_type === "community"
                              ? "Topluluk Detayları & Üyeler"
                              : "Profil Detayları & Takipçiler"}
                          </button>
                          <button
                            type="button"
                            className="btn btn-sm btn-icon"
                            title={s.source_type === "community" ? "Topluluk Bilgilerini Güncelle" : "Profili Güncelle"}
                            disabled={syncingProfileId === s.id}
                            onClick={() => void handleSyncProfile(s)}
                          >
                            <RefreshIcon />
                          </button>
                          <button
                            type="button"
                            className="btn btn-sm btn-icon"
                            style={{ color: "var(--danger)" }}
                            title="Sil"
                            onClick={() => void handleDeleteSource(s)}
                          >
                            <TrashIcon />
                          </button>
                        </div>
                      </div>
                    </div>
                  );
                })}
                {visibleSources.length === 0 && (
                  <div className="card" style={{ gridColumn: "1 / -1", textAlign: "center", padding: "36px", color: "var(--text-3)" }}>
                    Henüz bu kapsamda tanımlı kaynak yok.
                  </div>
                )}
              </div>
            </section>
          )}

          {/* VIEW 4: COLLECTOR STUDIO */}
          {view === "collector" && (
            <section className="view-panel">
              <div className="studio-grid">
                <div className="card">
                  <div className="chart-title" style={{ marginBottom: "3px" }}>
                    Tarih & Saat Aralıklı Toplama Görevi
                  </div>
                  <div className="chart-sub" style={{ marginBottom: "16px" }}>
                    Aktif kaynakları belirlenen zaman penceresinde upsert mantığıyla tarar (tarih boşsa limit kullanılır)
                  </div>

                  <div className="form-2">
                    <div className="field">
                      <label>Hedef Kaynak Grubu</label>
                      <select
                        className="select"
                        value={colScope}
                        onChange={(e) => setColScope(e.target.value as CollectorScope)}
                      >
                        <option value="community">Aktif Topluluklar</option>
                        <option value="user">Aktif Kişi Profilleri</option>
                        <option value="all">Tüm Aktif Kaynaklar</option>
                      </select>
                    </div>
                    <div className="field">
                      <label>Kaynak Başı Gönderi Limiti</label>
                      <input
                        className="input"
                        type="number"
                        min={1}
                        max={1000}
                        value={colLimit}
                        onChange={(e) => setColLimit(Number(e.target.value))}
                      />
                    </div>
                    <div className="field">
                      <label>Başlangıç Tarihi</label>
                      <input
                        className="input"
                        type="date"
                        value={colStartDate}
                        onChange={(e) => setColStartDate(e.target.value)}
                      />
                    </div>
                    <div className="field">
                      <label>Başlangıç Saati</label>
                      <input
                        className="input"
                        type="time"
                        value={colStartTime}
                        onChange={(e) => setColStartTime(e.target.value)}
                      />
                    </div>
                    <div className="field">
                      <label>Bitiş Tarihi</label>
                      <input
                        className="input"
                        type="date"
                        value={colEndDate}
                        onChange={(e) => setColEndDate(e.target.value)}
                      />
                    </div>
                    <div className="field">
                      <label>Bitiş Saati</label>
                      <input
                        className="input"
                        type="time"
                        value={colEndTime}
                        onChange={(e) => setColEndTime(e.target.value)}
                      />
                    </div>
                    <div className="field full">
                      <label>Hızlı Aralık Seçimi</label>
                      <div style={{ display: "flex", flexWrap: "wrap", gap: "6px" }}>
                        <button type="button" className="btn btn-sm" onClick={() => setColPreset(1)}>Son 24 Saat</button>
                        <button type="button" className="btn btn-sm" onClick={() => setColPreset(7)}>Son 7 Gün</button>
                        <button type="button" className="btn btn-sm" onClick={() => setColPreset(30)}>Son 30 Gün</button>
                        <button type="button" className="btn btn-sm" onClick={() => setColPreset(0)}>Sınırsız</button>
                      </div>
                    </div>
                    <div className="field full">
                      <label>Otomatik JSONL Çıktı Dizini (Opsiyonel)</label>
                      <input
                        className="input"
                        placeholder="./exports/vk_2026_12_09"
                        value={exportDir}
                        onChange={(e) => setExportDir(e.target.value)}
                      />
                    </div>
                  </div>

                  <div style={{ display: "flex", gap: "8px", marginTop: "16px" }}>
                    <button
                      type="button"
                      className="btn btn-primary"
                      disabled={overview?.is_running}
                      onClick={() => void startLiveScrape()}
                    >
                      <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2">
                        <polygon points="6 3 20 12 6 21 6 3" />
                      </svg>
                      Toplamayı Başlat
                    </button>
                    <button type="button" className="btn" onClick={() => void stopLiveScrape()}>
                      Durdur
                    </button>
                  </div>
                </div>

                <div className="card" style={{ display: "flex", flexDirection: "column", gap: "12px" }}>
                  <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between" }}>
                    <div>
                      <div className="chart-title">Canlı Görev Konsolu</div>
                      <div className="chart-sub">AsyncTaskManager istek ve hız limiti günlüğü</div>
                    </div>
                    <span className={`chip ${overview?.is_running ? "chip-accent" : "chip-success"}`}>
                      {overview?.is_running ? "Çalışıyor" : "Boşta"}
                    </span>
                  </div>
                  <div className="terminal">
                    {logs.map((l) => (
                      <div key={l.id}>
                        <span className="log-ts">[{l.ts}]</span>{" "}
                        <span className={`log-${l.level}`}>{l.msg}</span>
                      </div>
                    ))}
                  </div>
                </div>
              </div>

              <div className="table-box" style={{ marginTop: "16px", overflowX: "auto" }}>
                <div style={{ padding: "14px 18px", borderBottom: "1px solid var(--border)", display: "flex", alignItems: "center", justifyContent: "space-between" }}>
                  <div>
                    <div className="chart-title">Çalışma Geçmişi (scrape_runs)</div>
                    <div className="chart-sub">Tamamlanan, kısmi veya durdurulan tüm toplama kayıtları</div>
                  </div>
                  <div style={{ display: "flex", alignItems: "center", gap: "8px" }}>
                    <span className="chip chip-muted">{scrapeRuns.length} çalışma</span>
                    <button type="button" className="btn btn-sm" onClick={() => void loadRuns()}>
                      <RefreshIcon /> Yenile
                    </button>
                  </div>
                </div>

                <table>
                  <thead>
                    <tr>
                      <th>Run</th>
                      <th>Başlangıç</th>
                      <th>Süre</th>
                      <th>Durum</th>
                      <th>Eklenen</th>
                      <th>Güncellenen</th>
                      <th>Özet</th>
                    </tr>
                  </thead>
                  <tbody>
                    {scrapeRuns.slice(0, 25).map((r) => {
                      const hasErr = Boolean(r.error_summary) || r.status === "failed" || r.status === "partial";
                      const badgeCls =
                        r.status === "completed"
                          ? "chip-success"
                          : r.status === "partial"
                          ? "chip-warning"
                          : r.status === "failed" || r.status === "stopped"
                          ? "chip-danger"
                          : "chip-accent";
                      return (
                        <tr key={r.id}>
                          <td style={{ fontFamily: "var(--font-mono)", fontWeight: 700 }}>#{r.id}</td>
                          <td style={{ fontFamily: "var(--font-mono)", fontSize: "12px", whiteSpace: "nowrap" }}>
                            {fmtDate(r.started_at)}
                          </td>
                          <td style={{ fontFamily: "var(--font-mono)", color: "var(--text-3)", whiteSpace: "nowrap" }}>
                            {fmtDuration(r.started_at, r.finished_at)}
                          </td>
                          <td>
                            <span className={`chip ${badgeCls}`}>{STATUS_LABELS[r.status] || r.status}</span>
                          </td>
                          <td style={{ fontFamily: "var(--font-mono)", color: "var(--success)", fontWeight: 700 }}>
                            +{r.added_count}
                          </td>
                          <td style={{ fontFamily: "var(--font-mono)" }}>{r.updated_count}</td>
                          <td style={{ color: "var(--text-2)" }}>
                            {hasErr ? (
                              <div>
                                <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: "8px" }}>
                                  <span style={{ color: "var(--danger)", fontWeight: 600 }}>
                                    {getFriendlyErrorMessage(r.error_summary, r.status)}
                                  </span>
                                  {r.error_summary && (
                                    <button
                                      type="button"
                                      className="btn btn-sm btn-ghost"
                                      onClick={() => setExpandedRunId(expandedRunId === r.id ? null : r.id)}
                                    >
                                      {expandedRunId === r.id ? "Gizle" : "Ayrıntı"}
                                    </button>
                                  )}
                                </div>
                                {expandedRunId === r.id && r.error_summary && (
                                  <pre className="raw-err-box">{r.error_summary}</pre>
                                )}
                              </div>
                            ) : (
                              "Tamamlandı"
                            )}
                          </td>
                        </tr>
                      );
                    })}
                    {scrapeRuns.length === 0 && (
                      <tr>
                        <td colSpan={7} style={{ textAlign: "center", color: "var(--text-3)", padding: "24px" }}>
                          Henüz çalışma kaydı yok.
                        </td>
                      </tr>
                    )}
                  </tbody>
                </table>
              </div>
            </section>
          )}

          {/* VIEW 5: JSONL EXPORT STUDIO */}
          {view === "export" && (
            <section className="view-panel">
              <div
                className="studio-grid"
                style={{
                  gridTemplateColumns: "minmax(340px, 410px) minmax(0, 1fr)",
                  alignItems: "stretch",
                }}
              >
                <div className="card" style={{ display: "flex", flexDirection: "column", gap: "14px", minWidth: 0 }}>
                  <div>
                    <div className="chart-title">JSONL Dışa Aktarım Stüdyosu</div>
                    <div className="chart-sub">
                      Veritabanındaki koleksiyonları satır bazlı JSON (.jsonl) dosyalarına aktarır
                    </div>
                  </div>

                  <div className="field">
                    <label>Sunucu Hedef Klasörü (export_dir)</label>
                    <input
                      className="input"
                      placeholder="./exports/vk_snapshot_2026_12_09"
                      value={exportDir}
                      onChange={(e) => setExportDir(e.target.value)}
                    />
                  </div>

                  <div className="field">
                    <label>Hedef Kaynak / Kişi Filtresi</label>
                    <select
                      className="input"
                      value={exportSourceId}
                      onChange={(e) =>
                        setExportSourceId(e.target.value === "all" ? "all" : Number(e.target.value))
                      }
                    >
                      <option value="all">Tüm Kayıtlı Kaynaklar</option>
                      {sources.map((s) => (
                        <option key={s.id} value={s.id}>
                          {s.title} ({s.source_type === "user" ? "Kişi" : "Topluluk"})
                        </option>
                      ))}
                    </select>
                  </div>

                  <div style={{ display: "flex", flexDirection: "column", gap: "8px" }}>
                    {exportMeta.map((m) => {
                      const on = exportChecks[m.k];
                      const prog = exportProgress[m.k];
                      return (
                        <div
                          key={m.k}
                          className={`check-card ${on ? "checked" : ""}`}
                          style={{ flexDirection: "column", alignItems: "stretch", gap: "8px" }}
                          onClick={() => setExportChecks((prev) => ({ ...prev, [m.k]: !prev[m.k] }))}
                        >
                          <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: "8px" }}>
                            <div style={{ display: "flex", alignItems: "center", gap: "10px", minWidth: 0 }}>
                              <input
                                type="checkbox"
                                checked={on}
                                onClick={(e) => e.stopPropagation()}
                                onChange={() => setExportChecks((prev) => ({ ...prev, [m.k]: !prev[m.k] }))}
                              />
                              <div style={{ minWidth: 0 }}>
                                <div style={{ fontWeight: 600, fontSize: "12.8px" }}>{m.label}</div>
                                <div style={{ fontSize: "11px", fontFamily: "var(--font-mono)", color: "var(--text-3)" }}>
                                  {m.file}
                                </div>
                              </div>
                            </div>
                            <span className="chip chip-muted" style={{ flexShrink: 0 }}>{fmt(m.rows)} satır</span>
                          </div>

                          {prog && (
                            <div style={{ display: "flex", flexDirection: "column", gap: "4px" }}>
                              <div
                                style={{
                                  display: "flex",
                                  justifyContent: "space-between",
                                  fontSize: "11px",
                                  fontFamily: "var(--font-mono)",
                                  color:
                                    prog.status === "completed"
                                      ? "var(--accent, #22c55e)"
                                      : prog.status === "cancelled"
                                      ? "#f87171"
                                      : "var(--text-3)",
                                }}
                              >
                                <span>
                                  {prog.status === "completed"
                                    ? "Tamamlandı"
                                    : prog.status === "running"
                                    ? "Yazılıyor..."
                                    : prog.status === "cancelled"
                                    ? "İptal edildi"
                                    : "Bekliyor"}
                                </span>
                                <span>
                                  {fmt(prog.written)} / {fmt(prog.total)} (%{prog.percent})
                                </span>
                              </div>
                              <div
                                style={{
                                  height: "6px",
                                  width: "100%",
                                  borderRadius: "999px",
                                  background: "rgba(255,255,255,0.08)",
                                  overflow: "hidden",
                                }}
                              >
                                <div
                                  style={{
                                    height: "100%",
                                    width: `${prog.percent}%`,
                                    borderRadius: "999px",
                                    background:
                                      prog.status === "completed"
                                        ? "#22c55e"
                                        : prog.status === "cancelled"
                                        ? "#ef4444"
                                        : "#6366f1",
                                    transition: "width 0.25s ease",
                                  }}
                                />
                              </div>
                            </div>
                          )}
                        </div>
                      );
                    })}
                  </div>

                  <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", padding: "11px 13px", borderRadius: "10px", background: "var(--bg-elevated)", border: "1px solid var(--border)", fontSize: "12.5px" }}>
                    <span style={{ color: "var(--text-3)" }}>Tahmini Çıktı Boyutu</span>
                    <strong style={{ fontFamily: "var(--font-mono)" }}>
                      ~{exportTotals.mb} MB • {fmt(exportTotals.rows)} satır
                    </strong>
                  </div>

                  <div style={{ display: "flex", gap: "8px", flexWrap: "wrap" }}>
                    <button
                      type="button"
                      className="btn btn-primary"
                      disabled={isExportingJsonl || !exportDir.trim()}
                      onClick={() => void runServerExport()}
                    >
                      <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                        <path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4" />
                        <polyline points="7 10 12 15 17 10" />
                        <line x1="12" y1="15" x2="12" y2="3" />
                      </svg>
                      {isExportingJsonl ? "Aktarılıyor..." : "Sunucuya Dışa Aktar"}
                    </button>

                    {isExportingJsonl && (
                      <button
                        type="button"
                        className="btn"
                        style={{ borderColor: "rgba(239, 68, 68, 0.45)", color: "#f87171" }}
                        onClick={() => void handleCancelExport()}
                      >
                        İptal Et
                      </button>
                    )}

                    <button
                      type="button"
                      className="btn"
                      onClick={() => {
                        const blob = new Blob([jsonlPreviewText + "\n"], { type: "application/x-ndjson" });
                        const url = URL.createObjectURL(blob);
                        const a = document.createElement("a");
                        a.href = url;
                        a.download = `vk-scrape-${jsonlTab}.jsonl`;
                        a.click();
                        URL.revokeObjectURL(url);
                        toast(`vk-scrape-${jsonlTab}.jsonl indirildi.`, "success");
                      }}
                    >
                      Örnek .jsonl İndir
                    </button>
                  </div>
                </div>

                <div
                  className="card"
                  style={{
                    display: "flex",
                    flexDirection: "column",
                    gap: "10px",
                    minWidth: 0,
                    overflow: "hidden",
                  }}
                >
                  <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: "8px" }}>
                    <div style={{ minWidth: 0 }}>
                      <div className="chart-title">Canlı JSONL Önizleyici</div>
                      <div className="chart-sub">Dosya bazlı çıktı şemasını inceleyin</div>
                    </div>
                  </div>

                  <div className="code-tabs" style={{ overflowX: "auto", maxWidth: "100%" }}>
                    {(["users", "communities", "posts"] as JsonlTab[]).map((tab) => (
                      <button
                        key={tab}
                        type="button"
                        className={`code-tab ${jsonlTab === tab ? "active" : ""}`}
                        onClick={() => setJsonlTab(tab)}
                      >
                        {tab}.jsonl
                      </button>
                    ))}
                  </div>

                  <pre
                    className="terminal"
                    style={{
                      flex: 1,
                      minHeight: "420px",
                      width: "100%",
                      maxWidth: "100%",
                      margin: 0,
                      whiteSpace: "pre",
                      overflowX: "auto",
                      overflowY: "auto",
                      boxSizing: "border-box",
                    }}
                  >
                    {jsonlPreviewText}
                  </pre>
                </div>
              </div>
            </section>
          )}
        </main>
      </div>

      {/* BACKDROP */}
      <div className={`backdrop ${anyOverlayOpen ? "open" : ""}`} onClick={closeOverlays} />

{/* KİŞİ & TOPLULUK DETAYLARI DRAWER */}
      <aside className={`drawer ${selectedUser ? "open" : ""}`}>
        {selectedUser && (
          <>
            <div className="inspector-head">
              <div>
                <div
                  style={{
                    fontSize: "11px",
                    fontWeight: 700,
                    textTransform: "uppercase",
                    letterSpacing: "0.07em",
                    color: "var(--text-3)",
                  }}
                >
                  {isSelectedCommunity ? "Topluluk Detayları" : "Kişi Detayları"} • owner_id {selectedUser.vk_owner_id}
                </div>
                <h3 style={{ fontSize: "15.5px", fontWeight: 700 }}>{selectedUser.title}</h3>
              </div>
              <div style={{ display: "flex", gap: "6px" }}>
                <a href={selectedUser.url} target="_blank" rel="noreferrer" className="btn btn-sm">
                  VK'da Aç <ExtIcon />
                </a>
                <button type="button" className="btn btn-icon btn-sm" onClick={closeOverlays}>
                  ✕
                </button>
              </div>
            </div>

            <div className="inspector-body">
              {isSelectedCommunity && commProfile.cover_url && (
                <div
                  style={{
                    width: "100%",
                    height: "118px",
                    borderRadius: "12px",
                    backgroundImage: `url(${commProfile.cover_url})`,
                    backgroundSize: "cover",
                    backgroundPosition: "center",
                    border: "1px solid var(--border)",
                    flexShrink: 0,
                  }}
                />
              )}

              <div style={{ display: "flex", alignItems: "center", gap: "14px" }}>
                <div
                  className={`src-avatar-lg ${isSelectedCommunity ? "" : "round"}`}
                  style={{ background: getGradient(selectedUser.id), borderColor: "var(--border-strong)" }}
                >
                  {userProfile?.photo ? (
                    <img src={userProfile.photo} alt={selectedUser.title} />
                  ) : (
                    getInitials(selectedUser.title)
                  )}
                </div>
                <div style={{ flex: 1, minWidth: 0 }}>
                  <div style={{ fontWeight: 700, fontSize: "16px", display: "flex", alignItems: "center", gap: "5px" }}>
                    {selectedUser.title} {(userProfile?.is_verified || commProfile.verified) && <VerifiedIcon />}
                  </div>
                  <div style={{ fontSize: "12px", color: "var(--text-3)", fontFamily: "var(--font-mono)" }}>
                    @{selectedUser.screen_name || (isSelectedCommunity ? `club${Math.abs(selectedUser.vk_owner_id)}` : `id${selectedUser.vk_owner_id}`)}
                  </div>
                  <div style={{ marginTop: "6px", display: "flex", gap: "6px", flexWrap: "wrap" }}>
                    {selectedUser.is_closed ? (
                      <span className="chip chip-warning">
                        <LockIcon /> {isSelectedCommunity ? "Kapalı Topluluk" : "Kapalı Profil"}
                      </span>
                    ) : (
                      <span className="chip chip-success">
                        {isSelectedCommunity ? "Açık Topluluk" : "Açık Profil"}
                      </span>
                    )}
                    <span className="chip chip-muted">
                      {fmt(isSelectedCommunity ? (commProfile.members_count ?? userProfile?.followers_count) : userProfile?.followers_count)}{" "}
                      {isSelectedCommunity ? "üye" : "takipçi"}
                    </span>
                    {isSelectedCommunity && commProfile.type && (
                      <span className="chip chip-muted">
                        {commProfile.type === "page"
                          ? "Sayfa"
                          : commProfile.type === "group"
                          ? "Grup"
                          : commProfile.type === "event"
                          ? "Etkinlik"
                          : commProfile.type}
                      </span>
                    )}
                    {isSelectedCommunity && commProfile.trending && <span className="chip chip-accent">Trend</span>}
                  </div>
                </div>
                <button
                  type="button"
                  className="btn btn-sm"
                  disabled={syncingProfileId === selectedUser.id}
                  onClick={() => void handleSyncProfile(selectedUser)}
                >
                  <RefreshIcon /> {syncingProfileId === selectedUser.id ? "Güncelleniyor..." : "Yenile"}
                </button>
              </div>

              <div className="tabs">
                <button
                  type="button"
                  className={`tab ${DetaylarıTab === "overview" ? "active" : ""}`}
                  onClick={() => setDetaylarıTab("overview")}
                >
                  {isSelectedCommunity ? "Topluluk Bilgileri" : "Profil Bilgileri"}
                </button>
                <button
                  type="button"
                  className={`tab ${DetaylarıTab === "followers" ? "active" : ""}`}
                  onClick={() => setDetaylarıTab("followers")}
                >
                  {isSelectedCommunity ? "Üyeler" : "Takipçiler"}
                </button>
                <button
                  type="button"
                  className={`tab ${DetaylarıTab === "matrix" ? "active" : ""}`}
                  onClick={() => setDetaylarıTab("matrix")}
                >
                  API Erişim Matrisi
                </button>
              </div>

              {/* SEKME 1A: TOPLULUK BİLGİLERİ */}
              {DetaylarıTab === "overview" && isSelectedCommunity && (
                <>
                  {selectedUser.is_closed && (
                    <div
                      style={{
                        padding: "12px 14px",
                        borderRadius: "10px",
                        background: "var(--warning-soft)",
                        border: "1px solid var(--warning-border)",
                        fontSize: "12.5px",
                        color: "var(--text-2)",
                      }}
                    >
                      Kapalı topluluk: temel topluluk bilgileri, yöneticiler ve üye sayısı alınabilir; duvar gönderileri ve medya kısıtlı olabilir.
                    </div>
                  )}

                  <div className="kv-grid">
                    <KvItem label="Kategori / Alan" value={commProfile.activity} showEmpty />
                    <KvItem
                      label="Tür / Gizlilik"
                      value={[commProfile.type, commProfile.privacy].filter(Boolean).join(" · ") || null}
                      showEmpty
                    />
                    <KvItem
                      label="Şehir / Ülke"
                      value={
                        hasMeaningfulValue(commProfile.city) || hasMeaningfulValue(commProfile.country)
                          ? [commProfile.city, commProfile.country].filter(Boolean).join(" / ")
                          : null
                      }
                      showEmpty
                    />
                    <KvItem
                      label="Web Sitesi"
                      value={commProfile.site}
                      showEmpty
                      customRender={
                        commProfile.site ? (
                          <a
                            href={/^https?:\/\//i.test(commProfile.site) ? commProfile.site : `https://${commProfile.site}`}
                            target="_blank"
                            rel="noreferrer"
                            style={{ color: "var(--accent)", wordBreak: "break-all" }}
                          >
                            {commProfile.site}
                          </a>
                        ) : (
                          "—"
                        )
                      }
                    />
                    <KvItem label="Telefon" value={commProfile.phone} showEmpty />
                    <KvItem label="Çalışma Durumu" value={commProfile.open_status} showEmpty />
                    <KvItem label="Duvar Modu" value={commProfile.wall_mode} showEmpty />
                    <KvItem label="Yaş Sınırı" value={commProfile.age_limits} showEmpty />
                    <KvItem
                      label="Durum"
                      value={commProfile.status}
                      showEmpty
                      full
                      customRender={
                        hasMeaningfulValue(commProfile.status) ? (
                          <ExpandableText text={fmtFieldText(commProfile.status, "")} limit={140} />
                        ) : (
                          "—"
                        )
                      }
                    />
                    <KvItem
                      label="Açıklama"
                      value={commProfile.description}
                      showEmpty
                      full
                      customRender={
                        hasMeaningfulValue(commProfile.description) ? (
                          <ExpandableText text={fmtFieldText(commProfile.description, "")} limit={220} />
                        ) : (
                          "—"
                        )
                      }
                    />
                  </div>
                  
                {/* ŞUBE ADRESLERİ */}
                  {Array.isArray(commProfile.addresses_items) && commProfile.addresses_items.length > 0 && (
                    <div style={{ display: "flex", flexDirection: "column", gap: "8px" }}>
                      <div style={{ fontSize: "12px", fontWeight: 700, color: "var(--text-2)" }}>
                        Adresler & Şubeler ({commProfile.addresses_items.length})
                      </div>
                      <div style={{ display: "flex", flexDirection: "column", gap: "8px" }}>
                        {commProfile.addresses_items.map((a: any, idx: number) => (
                          <div
                            key={a.id ?? idx}
                            style={{
                              padding: "10px 12px",
                              borderRadius: "10px",
                              background: "var(--bg-elevated)",
                              border: "1px solid var(--border)",
                              display: "flex",
                              flexDirection: "column",
                              gap: "4px",
                            }}
                          >
                            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: "8px" }}>
                              <strong style={{ fontSize: "13px", color: "var(--text-1)" }}>
                                {a.address || a.title || "Adres"}
                              </strong>
                              {a.open_status && (
                                <span className="chip chip-success" style={{ flexShrink: 0 }}>
                                  {a.open_status}
                                </span>
                              )}
                            </div>
                            <div style={{ fontSize: "12px", color: "var(--text-3)" }}>
                              {[a.city, a.country, a.metro ? `Metro: ${a.metro}` : null].filter(Boolean).join(" • ")}
                            </div>
                            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: "8px", marginTop: "2px" }}>
                              <span style={{ fontSize: "11.5px", color: "var(--accent)", fontFamily: "var(--font-mono)" }}>
                                {a.phone || ""}
                              </span>
                              {a.latitude != null && a.longitude != null && (
                                <a
                                  href={`https://maps.google.com/?q=${a.latitude},${a.longitude}`}
                                  target="_blank"
                                  rel="noreferrer"
                                  style={{ fontSize: "11.5px", color: "var(--text-2)", textDecoration: "none" }}
                                >
                                  Haritada Aç ↗
                                </a>
                              )}
                            </div>
                          </div>
                        ))}
                      </div>
                    </div>
                  )}

                  {/* YÖNETİCİLER & İLETİŞİM */}
                  <div style={{ display: "flex", flexDirection: "column", gap: "8px" }}>
                    <div style={{ fontSize: "12px", fontWeight: 700, color: "var(--text-2)" }}>
                      Yöneticiler & İletişim ({Array.isArray(commProfile.contacts) ? commProfile.contacts.length : 0})
                    </div>
                    {Array.isArray(commProfile.contacts) && commProfile.contacts.length > 0 ? (
                      <div style={{ display: "flex", flexDirection: "column", gap: "8px" }}>
                        {commProfile.contacts.map((c: any, idx: number) => (
                          <div
                            key={c.contact_id ?? c.user_id ?? idx}
                            style={{
                              display: "flex",
                              alignItems: "center",
                              gap: "10px",
                              padding: "10px 12px",
                              borderRadius: "10px",
                              background: "var(--bg-elevated)",
                              border: "1px solid var(--border)",
                            }}
                          >
                            <div
                              style={{
                                width: 34,
                                height: 34,
                                borderRadius: "50%",
                                overflow: "hidden",
                                background: getGradient(Number(c.user_id || idx + 1)),
                                display: "grid",
                                placeItems: "center",
                                fontSize: "12px",
                                fontWeight: 700,
                                flexShrink: 0,
                              }}
                            >
                              {c.photo ? (
                                <img src={c.photo} alt={c.name || "Yönetici"} style={{ width: "100%", height: "100%", objectFit: "cover" }} />
                              ) : (
                                getInitials(c.name || c.desc || "Y")
                              )}
                            </div>
                            <div style={{ flex: 1, minWidth: 0 }}>
                              <div style={{ fontSize: "13px", fontWeight: 600 }}>
                                {c.url ? (
                                  <a href={c.url} target="_blank" rel="noreferrer" style={{ color: "var(--text-1)" }}>
                                    {c.name || `id${c.user_id}`}
                                  </a>
                                ) : (
                                  <span>{c.name || (c.user_id ? `id${c.user_id}` : "İletişim")}</span>
                                )}
                              </div>
                              {c.desc && <div style={{ fontSize: "12px", color: "var(--text-3)" }}>{c.desc}</div>}
                              {(c.email || c.phone) && (
                                <div style={{ fontSize: "11.5px", color: "var(--accent)", fontFamily: "var(--font-mono)", marginTop: "2px" }}>
                                  {[c.email, c.phone].filter(Boolean).join(" • ")}
                                </div>
                              )}
                            </div>
                          </div>
                        ))}
                      </div>
                    ) : (
                      <div style={{ fontSize: "12px", color: "var(--text-3)" }}>
                        Kayıtlı yönetici veya iletişim bilgisi yok (verileri çekmek için Yenile butonuna basın).
                      </div>
                    )}
                  </div>

                  {/* BAĞLANTILAR (LINKS) */}
                  {Array.isArray(commProfile.links) && commProfile.links.length > 0 && (
                    <div style={{ display: "flex", flexDirection: "column", gap: "8px" }}>
                      <div style={{ fontSize: "12px", fontWeight: 700, color: "var(--text-2)" }}>
                        Bağlantılar ({commProfile.links.length})
                      </div>
                      <div style={{ display: "flex", flexDirection: "column", gap: "6px" }}>
                        {commProfile.links.map((l: any, idx: number) => (
                          <a
                            key={l.id ?? idx}
                            href={l.url}
                            target="_blank"
                            rel="noreferrer"
                            style={{
                              display: "flex",
                              alignItems: "center",
                              gap: "10px",
                              padding: "9px 11px",
                              borderRadius: "10px",
                              background: "var(--bg-elevated)",
                              border: "1px solid var(--border)",
                              textDecoration: "none",
                              color: "inherit",
                            }}
                          >
                            {l.photo_50 && (
                              <img src={l.photo_50} alt={l.name || ""} style={{ width: 28, height: 28, borderRadius: "6px", objectFit: "cover" }} />
                            )}
                            <div style={{ flex: 1, minWidth: 0 }}>
                              <div style={{ fontSize: "12.5px", fontWeight: 600, color: "var(--text-1)" }}>
                                {l.name || l.url}
                              </div>
                              {l.desc && <div style={{ fontSize: "11.5px", color: "var(--text-3)" }}>{l.desc}</div>}
                            </div>
                            <ExtIcon />
                          </a>
                        ))}
                      </div>
                    </div>
                  )}

                  {/* MEDYA (FOTOĞRAF & VİDEO) */}
                  {(photoEntries.length > 0 || videoEntries.length > 0) && (
                    <div style={{ display: "flex", flexDirection: "column", gap: "10px" }}>
                      {photoEntries.length > 0 && (
                        <div>
                          <div style={{ fontSize: "12px", fontWeight: 700, color: "var(--text-2)", marginBottom: "6px" }}>
                            Fotoğraflar ({fmt(userExtras?.photos?.total ?? photoEntries.length)})
                          </div>
                          <div style={{ display: "grid", gridTemplateColumns: "repeat(5, 1fr)", gap: "6px" }}>
                            {photoEntries.map((p, idx) => (
                              <a key={p.id ?? idx} href={p.link} target="_blank" rel="noreferrer">
                                <img
                                  src={p.url}
                                  alt="Topluluk fotoğrafı"
                                  style={{ width: "100%", aspectRatio: "1/1", objectFit: "cover", borderRadius: "8px", border: "1px solid var(--border)" }}
                                />
                              </a>
                            ))}
                          </div>
                        </div>
                      )}

                      {videoEntries.length > 0 && (
                        <div>
                          <div style={{ fontSize: "12px", fontWeight: 700, color: "var(--text-2)", marginBottom: "6px" }}>
                            Videolar ({fmt(userExtras?.videos?.total ?? videoEntries.length)})
                          </div>
                          <div style={{ display: "flex", flexDirection: "column", gap: "5px" }}>
                            {videoEntries.slice(0, 6).map((v, idx) => (
                              <a
                                key={v.id ?? idx}
                                href={v.link}
                                target="_blank"
                                rel="noreferrer"
                                style={{
                                  display: "flex",
                                  justifyContent: "space-between",
                                  gap: "8px",
                                  padding: "7px 10px",
                                  borderRadius: "8px",
                                  background: "var(--bg-elevated)",
                                  border: "1px solid var(--border)",
                                  fontSize: "12px",
                                  color: "var(--text-2)",
                                  textDecoration: "none",
                                }}
                              >
                                <span style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{v.title}</span>
                                <span style={{ fontFamily: "var(--font-mono)", color: "var(--text-3)", flexShrink: 0 }}>
                                  {v.views != null ? `${fmt(v.views)} izlenme` : "VK ↗"}
                                </span>
                              </a>
                            ))}
                          </div>
                        </div>
                      )}
                    </div>
                  )}

                  {/* TÜM EK ALANLAR */}
                  <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: "8px", flexWrap: "wrap" }}>
                    <button type="button" className="btn btn-sm" onClick={() => setShowAllProfileFields((v) => !v)}>
                      {showAllProfileFields ? "Detaylı Alanları Gizle" : "Tüm Topluluk Alanlarını Göster"}
                    </button>
                  </div>

                  {showAllProfileFields && (
                    <div className="kv-grid">
                      <KvItem label="Wiki Sayfası" value={commProfile.wiki_page} showEmpty />
                      <KvItem label="Sabitli Gönderi ID" value={commProfile.fixed_post} showEmpty />
                      <KvItem label="Ana Albüm ID" value={commProfile.main_album_id} showEmpty />
                      <KvItem label="Kuruluş / Tarih Etiketi" value={commProfile.public_date_label || commProfile.start_date} showEmpty />
                      <KvItem label="Konum / Adres" value={commProfile.place?.address || commProfile.place?.title} showEmpty />
                      <KvItem
                        label="Sayaçlar"
                        value={
                          commProfile.counters && Object.keys(commProfile.counters).length > 0
                            ? Object.entries(commProfile.counters)
                                .map(([k, v]) => `${k}: ${v}`)
                                .join(", ")
                            : null
                        }
                        showEmpty
                        full
                      />
                    </div>
                  )}
                </>
              )}

              {/* SEKME 1B: KİŞİ PROFİL BİLGİLERİ */}
              {DetaylarıTab === "overview" && !isSelectedCommunity && (
                <>
                  {selectedUser.is_closed && (
                    <div
                      style={{
                        padding: "12px 14px",
                        borderRadius: "10px",
                        background: "var(--warning-soft)",
                        border: "1px solid var(--warning-border)",
                        fontSize: "12.5px",
                        color: "var(--text-2)",
                      }}
                    >
                      Kapalı profil: yalnızca temel açık profil alanları kaydedildi. Duvar, fotoğraf/video ve takipçi uç noktaları kısıtlıdır.
                    </div>
                  )}

                  <div className="kv-grid">
                    <KvItem
                      label="Şehir / Ülke"
                      value={
                        hasMeaningfulValue(userProfile?.city) || hasMeaningfulValue(userProfile?.country)
                          ? `${fmtFieldText(userProfile?.city)} (${fmtFieldText(userProfile?.country)})`
                          : null
                      }
                      showEmpty={showAllProfileFields && showEmptyFields}
                    />
                    <KvItem label="Doğum Tarihi" value={userProfile?.bdate} showEmpty />
                    <KvItem label="Meslek / Kurum" value={userProfile?.occupation} showEmpty />
                    <KvItem label="Eğitim" value={userProfile?.education || userProfile?.universities} showEmpty />
                    <KvItem
                      label="Son Görülme"
                      value={userProfile?.last_seen}
                      showEmpty
                      customRender={userProfile?.is_online ? "Çevrimiçi" : fmtDate(userProfile?.last_seen)}
                    />
                    <KvItem label="Diller" value={userProfile?.languages} showEmpty />
                    <KvItem
                      label="Durum Mesajı"
                      value={userProfile?.status}
                      showEmpty
                      full
                      customRender={
                        hasMeaningfulValue(userProfile?.status) ? (
                          <ExpandableText text={fmtFieldText(userProfile?.status, "")} limit={140} />
                        ) : (
                          "—"
                        )
                      }
                    />
                  </div>

                  <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: "8px", flexWrap: "wrap" }}>
                    <button type="button" className="btn btn-sm" onClick={() => setShowAllProfileFields((v) => !v)}>
                      {showAllProfileFields ? "Detaylı Alanları Gizle" : "Tüm Profil Alanlarını Göster"}
                    </button>
                    {showAllProfileFields && (
                      <label style={{ display: "inline-flex", alignItems: "center", gap: "6px", fontSize: "12px", cursor: "pointer", color: "var(--text-3)" }}>
                        <input type="checkbox" checked={showEmptyFields} onChange={(e) => setShowEmptyFields(e.target.checked)} />
                        Boş alanları da göster
                      </label>
                    )}
                  </div>

                  {showAllProfileFields && (
                    <div className="kv-grid">
                      <KvItem label="Domain" value={userProfile?.domain} showEmpty={showEmptyFields} />
                      <KvItem label="Cinsiyet" value={userProfile?.sex} showEmpty={showEmptyFields} />
                      <KvItem label="Takma Ad" value={userProfile?.nickname} showEmpty={showEmptyFields} />
                      <KvItem label="Memleket" value={userProfile?.home_town} showEmpty={showEmptyFields} />
                      <KvItem label="Kızlık Soyadı" value={userProfile?.maiden_name} showEmpty={showEmptyFields} />
                      <KvItem label="İlişki Durumu" value={userProfile?.relation} showEmpty={showEmptyFields} />
                      <KvItem
                        label="İlişki Partneri"
                        value={userProfile?.relation_partner}
                        showEmpty={showEmptyFields}
                        customRender={
                          hasMeaningfulValue(userProfile?.relation_partner)
                            ? renderRelationPartner(userProfile?.relation_partner)
                            : undefined
                        }
                      />
                      <KvItem
                        label="Akrabalar"
                        value={userProfile?.relatives}
                        showEmpty={showEmptyFields}
                        full
                        customRender={
                          hasMeaningfulValue(userProfile?.relatives) ? renderRelatives(userProfile?.relatives) : undefined
                        }
                      />
                      <KvItem label="Kariyer" value={userProfile?.career} showEmpty={showEmptyFields} full />
                      <KvItem label="Hakkında" value={userProfile?.about} showEmpty={showEmptyFields} full />
                      <KvItem label="Web Sitesi" value={userProfile?.site} showEmpty={showEmptyFields} />
                      <KvItem label="İlgi Alanları" value={userProfile?.interests} showEmpty={showEmptyFields} full />
                    </div>
                  )}

                  {photoEntries.length > 0 && (
                    <div>
                      <div style={{ fontSize: "12px", fontWeight: 700, color: "var(--text-2)", marginBottom: "6px" }}>
                        Fotoğraflar ({fmt(userExtras?.photos?.total ?? photoEntries.length)})
                      </div>
                      <div style={{ display: "grid", gridTemplateColumns: "repeat(5, 1fr)", gap: "6px" }}>
                        {photoEntries.map((p, idx) => (
                          <a key={p.id ?? idx} href={p.link} target="_blank" rel="noreferrer">
                            <img
                              src={p.url}
                              alt="Fotoğraf"
                              style={{ width: "100%", aspectRatio: "1/1", objectFit: "cover", borderRadius: "8px", border: "1px solid var(--border)" }}
                            />
                          </a>
                        ))}
                      </div>
                    </div>
                  )}

                  {videoEntries.length > 0 && (
                    <div>
                      <div style={{ fontSize: "12px", fontWeight: 700, color: "var(--text-2)", marginBottom: "6px" }}>
                        Videolar ({fmt(userExtras?.videos?.total ?? videoEntries.length)})
                      </div>
                      <div style={{ display: "flex", flexDirection: "column", gap: "5px" }}>
                        {videoEntries.slice(0, 6).map((v, idx) => (
                          <a
                            key={v.id ?? idx}
                            href={v.link}
                            target="_blank"
                            rel="noreferrer"
                            style={{
                              display: "flex",
                              justifyContent: "space-between",
                              gap: "8px",
                              padding: "7px 10px",
                              borderRadius: "8px",
                              background: "var(--bg-elevated)",
                              border: "1px solid var(--border)",
                              fontSize: "12px",
                              color: "var(--text-2)",
                              textDecoration: "none",
                            }}
                          >
                            <span style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{v.title}</span>
                            <span style={{ fontFamily: "var(--font-mono)", color: "var(--text-3)", flexShrink: 0 }}>
                              {v.views != null ? `${fmt(v.views)} izlenme` : "VK ↗"}
                            </span>
                          </a>
                        ))}
                      </div>
                    </div>
                  )}

                  {subGroupEntries.length > 0 && (
                    <div>
                      <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", marginBottom: "6px" }}>
                        <span style={{ fontSize: "12px", fontWeight: 700, color: "var(--text-2)" }}>
                          Üye Olduğu Topluluklar ({fmt(userExtras?.subscriptions?.groups_total ?? subGroupEntries.length)})
                        </span>
                        {subGroupEntries.length > 8 && (
                          <button type="button" className="btn btn-sm btn-ghost" onClick={() => setShowAllSubGroups((v) => !v)}>
                            {showAllSubGroups ? "Daha Az" : `Tümünü Göster (${subGroupEntries.length})`}
                          </button>
                        )}
                      </div>
                      <div style={{ display: "flex", flexWrap: "wrap", gap: "6px" }}>
                        {(showAllSubGroups ? subGroupEntries : subGroupEntries.slice(0, 8)).map((g) => (
                          <a
                            key={g.id}
                            href={g.url}
                            target="_blank"
                            rel="noreferrer"
                            className="chip chip-muted"
                            style={{ textDecoration: "none" }}
                          >
                            {g.name}
                          </a>
                        ))}
                      </div>
                    </div>
                  )}
                </>
              )}

              {/* SEKME 2: ÜYELER / TAKİPÇİLER */}
              {DetaylarıTab === "followers" && (
                <div style={{ display: "flex", flexDirection: "column", gap: "10px" }}>
                  <div style={{ display: "flex", gap: "8px", alignItems: "center", flexWrap: "wrap" }}>
                    <input
                      className="input"
                      style={{ flex: 1, minWidth: "180px" }}
                      placeholder={isSelectedCommunity ? "Üye adı veya kullanıcı adı ara..." : "Takipçi adı veya kullanıcı adı ara..."}
                      value={followerSearch}
                      onChange={(e) => {
                        setFollowerSearch(e.target.value);
                        setFollowerPage(1);
                      }}
                    />
                    {!isSelectedCommunity && (
                      <label style={{ display: "inline-flex", alignItems: "center", gap: "6px", fontSize: "12px", color: "var(--text-3)", cursor: "pointer" }}>
                        <input
                          type="checkbox"
                          checked={onlyUnfollowed}
                          onChange={(e) => {
                            setOnlyUnfollowed(e.target.checked);
                            setFollowerPage(1);
                          }}
                        />
                        Sadece çıkanlar
                      </label>
                    )}
                  </div>

                  <div style={{ fontSize: "12px", color: "var(--text-3)" }}>
                    Önizlemede {fmt(dbFollowersTotal)} kayıt listeleniyor (tüm liste{" "}
                    <code style={{ fontFamily: "var(--font-mono)" }}>
                      {isSelectedCommunity ? "community_members.jsonl" : "followers.jsonl"}
                    </code>{" "}
                    dosyasına aktarılır).
                  </div>

                  {dbFollowers.length > 0 ? (
                    <div style={{ display: "flex", flexDirection: "column", gap: "6px" }}>
                      {dbFollowers.map((f, idx) => (
                        <a
                          key={f.id ?? idx}
                          href={f.url}
                          target="_blank"
                          rel="noreferrer"
                          style={{
                            display: "flex",
                            alignItems: "center",
                            gap: "10px",
                            padding: "8px 10px",
                            borderRadius: "10px",
                            background: "var(--bg-elevated)",
                            border: "1px solid var(--border)",
                            textDecoration: "none",
                            color: "inherit",
                          }}
                        >
                          <div
                            style={{
                              width: 32,
                              height: 32,
                              borderRadius: "50%",
                              overflow: "hidden",
                              background: getGradient(Number(f.id || idx + 1)),
                              display: "grid",
                              placeItems: "center",
                              fontSize: "11px",
                              fontWeight: 700,
                              flexShrink: 0,
                            }}
                          >
                            {f.photo ? (
                              <img src={f.photo} alt={f.name} style={{ width: "100%", height: "100%", objectFit: "cover" }} />
                            ) : (
                              getInitials(f.name || "VK")
                            )}
                          </div>
                          <div style={{ flex: 1, minWidth: 0 }}>
                            <div style={{ fontSize: "13px", fontWeight: 600, color: "var(--text-1)" }}>{f.name}</div>
                            <div style={{ fontSize: "11.5px", color: "var(--text-3)", fontFamily: "var(--font-mono)" }}>
                              @{f.screen_name || `id${f.id}`}
                            </div>
                          </div>
                          <span className="chip chip-muted">{isSelectedCommunity ? "Üye" : "Takipçi"}</span>
                        </a>
                      ))}
                    </div>
                  ) : (
                    <div
                      style={{
                        padding: "16px",
                        borderRadius: "10px",
                        background: "var(--bg-elevated)",
                        border: "1px dashed var(--border)",
                        fontSize: "12.5px",
                        color: "var(--text-3)",
                      }}
                    >
                      Henüz senkronize edilmiş {isSelectedCommunity ? "üye" : "takipçi"} örneği yok. Sağ üstteki{" "}
                      <strong>Yenile</strong> butonuna basarak çekebilirsiniz.
                    </div>
                  )}

                  {dbFollowersTotalPages > 1 && (
                    <div className="pagination">
                      <button
                        type="button"
                        className="btn btn-sm"
                        disabled={followerPage <= 1}
                        onClick={() => setFollowerPage((p) => p - 1)}
                      >
                        Önceki
                      </button>
                      <span style={{ fontSize: "12px", color: "var(--text-3)", fontFamily: "var(--font-mono)" }}>
                        Sayfa {followerPage} / {dbFollowersTotalPages}
                      </span>
                      <button
                        type="button"
                        className="btn btn-sm"
                        disabled={followerPage >= dbFollowersTotalPages}
                        onClick={() => setFollowerPage((p) => p + 1)}
                      >
                        Sonraki
                      </button>
                    </div>
                  )}
                </div>
              )}

              {/* SEKME 3: API ERİŞİM MATRİSİ */}
              {DetaylarıTab === "matrix" && (
                <div style={{ display: "flex", flexDirection: "column", gap: "8px" }}>
                  <div style={{ fontSize: "12.5px", color: "var(--text-3)" }}>
                    {selectedUser.is_closed
                      ? "Kapalı kaynaklarda anonim token ile yalnızca temel meta veriler okunabilir."
                      : "Açık kaynaklarda anonim token üzerinden erişilen VK API uç noktaları:"}
                  </div>
                  {(isSelectedCommunity
                    ? [
                        { ep: "groups.getById", ok: true },
                        { ep: "wall.get", ok: !selectedUser.is_closed },
                        { ep: "groups.getMembers", ok: Boolean(userExtras?.followers?.accessible ?? !selectedUser.is_closed) },
                        { ep: "photos.getAll", ok: Boolean(userExtras?.photos?.accessible ?? !selectedUser.is_closed) },
                        { ep: "video.get", ok: Boolean(userExtras?.videos?.accessible ?? !selectedUser.is_closed) },
                      ]
                    : [
                        { ep: "users.get", ok: true },
                        { ep: "wall.get", ok: !selectedUser.is_closed },
                        { ep: "users.getFollowers", ok: Boolean(userExtras?.followers?.accessible ?? !selectedUser.is_closed) },
                        { ep: "photos.getAll", ok: Boolean(userExtras?.photos?.accessible ?? !selectedUser.is_closed) },
                        { ep: "video.get", ok: Boolean(userExtras?.videos?.accessible ?? !selectedUser.is_closed) },
                        { ep: "groups.get", ok: Boolean(userExtras?.subscriptions?.accessible ?? !selectedUser.is_closed) },
                      ]
                  ).map((row) => (
                    <div
                      key={row.ep}
                      style={{
                        display: "flex",
                        alignItems: "center",
                        justifyContent: "space-between",
                        padding: "9px 12px",
                        borderRadius: "9px",
                        background: "var(--bg-elevated)",
                        border: "1px solid var(--border)",
                      }}
                    >
                      <code style={{ fontFamily: "var(--font-mono)", fontSize: "12.5px" }}>{row.ep}</code>
                      <span className={`chip ${row.ok ? "chip-success" : "chip-warning"}`}>
                        {row.ok ? "Erişilebilir" : "Kısıtlı / Bekliyor"}
                      </span>
                    </div>
                  ))}
                </div>
              )}
            </div>
          </>
        )}
      </aside>

      {/* ADD SOURCE MODAL */}
      <div className={`modal-wrap ${addModalOpen ? "open" : ""}`} onClick={closeOverlays}>
        <div className="modal" onClick={(e) => e.stopPropagation()}>
          <div className="inspector-head">
            <div>
              <h3 style={{ fontSize: "15.5px", fontWeight: 700 }}>
                {mode === "community" ? "Yeni Topluluk Ekle" : "Yeni Kişi Profili Ekle"}
              </h3>
              <div style={{ fontSize: "12px", color: "var(--text-3)" }}>
                {mode === "community"
                  ? "VK üzerinde canlı arayın veya URL / ID girin"
                  : "Profil URL'si, kullanıcı adı veya sayısal ID girin"}
              </div>
            </div>
            <button type="button" className="btn btn-icon btn-sm" onClick={closeOverlays}>
              ✕
            </button>
          </div>

          <form onSubmit={handleConfirmAddSource}>
            <div style={{ padding: "18px 20px", display: "flex", flexDirection: "column", gap: "12px" }}>
              <div className="field">
                <label>
                  {mode === "community" ? "Topluluk Adı, URL veya ID" : "Profil URL'si, Kullanıcı Adı veya ID"}
                </label>
                <input
                  autoFocus={addModalOpen}
                  className="input"
                  style={{ height: "40px" }}
                  placeholder={
                    mode === "community"
                      ? "Örn: habr veya https://vk.ru/gazeta"
                      : "Örn: durov, id1 veya https://vk.com/durov"
                  }
                  value={newRef}
                  onChange={(e) => setNewRef(e.target.value)}
                />
              </div>

              {sourceErr && (
                <div style={{ padding: "10px 12px", borderRadius: "9px", background: "var(--danger-soft)", border: "1px solid var(--danger-border)", color: "var(--danger)", fontSize: "12px" }}>
                  {sourceErr}
                </div>
              )}

              {mode === "community" && (searchingVk || suggestions.length > 0) && (
                <div>
                  <div style={{ fontSize: "11px", fontWeight: 700, textTransform: "uppercase", letterSpacing: "0.06em", color: "var(--text-3)", marginBottom: "6px" }}>
                    VK Canlı Arama Önerileri
                  </div>
                  <div style={{ border: "1px solid var(--border)", borderRadius: "10px", overflow: "hidden", background: "var(--bg-elevated)", maxHeight: "240px", overflowY: "auto" }}>
                    {searchingVk && (
                      <div style={{ padding: "12px 14px", fontSize: "12px", color: "var(--text-3)" }}>
                        VK'da aranıyor...
                      </div>
                    )}
                    {!searchingVk &&
                      suggestions.map((c) => (
                        <button
                          key={c.id}
                          type="button"
                          className="cmd-item"
                          style={{ borderRadius: 0, borderBottom: "1px solid var(--border)" }}
                          disabled={addingSource}
                          onClick={() => void addSourceByRef(c.url)}
                        >
                          <div style={{ display: "flex", alignItems: "center", gap: "10px", minWidth: 0 }}>
                            <div className="avatar" style={{ width: 30, height: 30, fontSize: "11px", background: getGradient(c.id) }}>
                              {c.photo ? <img src={c.photo} alt={c.name} /> : getInitials(c.name)}
                            </div>
                            <div style={{ minWidth: 0 }}>
                              <div style={{ fontWeight: 600, color: "var(--text)", display: "flex", alignItems: "center", gap: "4px" }}>
                                <span style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{c.name}</span>
                                {c.is_verified && <VerifiedIcon />}
                              </div>
                              <div style={{ fontSize: "11px", color: "var(--text-3)", fontFamily: "var(--font-mono)" }}>
                                @{c.screen_name || `club${c.id}`}
                                {c.activity ? ` • ${c.activity}` : ""}
                              </div>
                            </div>
                          </div>
                          <span className="chip chip-muted">
                            {c.members_count != null ? `${fmt(c.members_count)} üye` : "+ Ekle"}
                          </span>
                        </button>
                      ))}
                  </div>
                </div>
              )}

              {mode === "user" && (
                <div style={{ padding: "11px 13px", borderRadius: "10px", background: "var(--accent-soft)", border: "1px solid var(--accent-border)", fontSize: "12px", color: "var(--text-2)" }}>
                  VK anonim token ile kişi araması kısıtlı olduğu için doğrudan profil URL'si (
                  <code style={{ fontFamily: "var(--font-mono)" }}>https://vk.com/durov</code>), kullanıcı adı veya{" "}
                  <code style={{ fontFamily: "var(--font-mono)" }}>id1</code> formatında ekleme yapılır.
                </div>
              )}
            </div>

            <div style={{ padding: "13px 20px", borderTop: "1px solid var(--border)", background: "var(--bg-elevated)", display: "flex", justifyContent: "flex-end", gap: "8px" }}>
              <button type="button" className="btn" onClick={closeOverlays}>Vazgeç</button>
              <button type="submit" className="btn btn-primary" disabled={addingSource}>
                {addingSource ? "Ekleniyor..." : "Ekle & Senkronize Et"}
              </button>
            </div>
          </form>
        </div>
      </div>

      {/* COMMAND PALETTE (Cmd+K) */}
      <div className={`modal-wrap ${cmdOpen ? "open" : ""}`} onClick={closeOverlays}>
        <div className="modal" style={{ width: "min(560px, 100%)" }} onClick={(e) => e.stopPropagation()}>
          <div style={{ padding: "14px 16px", borderBottom: "1px solid var(--border)", display: "flex", alignItems: "center", gap: "10px" }}>
            <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" style={{ color: "var(--text-3)" }}>
              <circle cx="11" cy="11" r="8" />
              <path d="m21 21-4.3-4.3" />
            </svg>
            <input
              autoFocus={cmdOpen}
              style={{ flex: 1, border: "none", background: "transparent", outline: "none", fontSize: "14px" }}
              placeholder="Komut çalıştır, sayfaya git veya gönderi ara..."
              value={cmdQuery}
              onChange={(e) => setCmdQuery(e.target.value)}
            />
            <span className="kbd">ESC</span>
          </div>
          <div style={{ padding: "10px", maxHeight: "340px", overflowY: "auto", display: "flex", flexDirection: "column", gap: "2px" }}>
            {filteredCommands.map((c) => (
              <button
                key={c.label}
                type="button"
                className="cmd-item"
                onClick={() => {
                  closeOverlays();
                  c.fn();
                }}
              >
                <span>{c.label}</span>
                <span className="kbd" style={{ marginLeft: 0 }}>{c.kbd}</span>
              </button>
            ))}
            {filteredCommands.length === 0 && (
              <div style={{ padding: "18px", textAlign: "center", color: "var(--text-3)", fontSize: "12.5px" }}>
                Eşleşen komut yok.
              </div>
            )}
          </div>
        </div>
      </div>

      {/* TOASTS */}
      <div className="toasts">
        {toasts.map((t) => {
          const dotColor =
            t.tone === "success"
              ? "var(--success)"
              : t.tone === "danger"
              ? "var(--danger)"
              : "var(--accent-2)";
          return (
            <div className="toast" key={t.id}>
              <span style={{ width: 8, height: 8, borderRadius: "50%", background: dotColor, flexShrink: 0 }} />
              <span>{t.message}</span>
            </div>
          );
        })}
      </div>
    </div>
  );
}