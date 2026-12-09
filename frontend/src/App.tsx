import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "./api";
import type {
  BackendCommentItem,
  CommunitySearchItem,
  FollowerEntry,
  Overview,
  PaginatedPosts,
  PhotoEntry,
  PostDetail,
  PostEngagementData,
  Source,
  ScrapeRun,
  SourceType,
  SubscriptionGroupEntry,
  VideoEntry,
} from "./types";
import "./App.css";

type ThemeMode = "light" | "dark";

type SourceProgress = {
  source_id: number;
  run_id?: number;
  status: "queued" | "running" | "completed" | "stopped" | "failed";
  fetched: number;
  target: number;
  added: number;
  updated: number;
  percent: number;
  error?: string | null;
};

const PROGRESS_STATUS_LABELS: Record<SourceProgress["status"], string> = {
  queued: "Sırada bekliyor",
  running: "Çekiliyor",
  completed: "Tamamlandı",
  stopped: "Durduruldu",
  failed: "Hata",
};

const getInitialTheme = (): ThemeMode => {
  try {
    const saved = localStorage.getItem("vk_theme");
    if (saved === "dark" || saved === "light") return saved;
  } catch {
    // depolama erişimi yoksa varsayılan koyu tema kullanılır
  }
  return "dark";
};

const getInitialPostLimit = (): number => {
  try {
    const saved = localStorage.getItem("vk_post_limit");
    if (saved) {
      const parsed = Number(saved);
      if (Number.isInteger(parsed) && parsed >= 1 && parsed <= 1000) {
        return parsed;
      }
    }
  } catch {
    // depolama erişimi yoksa varsayılan 100 kullanılır
  }
  return 100;
};

const getInitialExportDir = (): string => {
  try {
    return localStorage.getItem("vk_jsonl_export_dir") || "";
  } catch {
    return "";
  }
};

const fmtDate = (iso?: string | number | null) => {
  if (iso === null || iso === undefined || iso === "") return "Erişilemez / Veri yok";
  const d =
    typeof iso === "number"
      ? new Date(iso > 1e12 ? iso : iso * 1000)
      : new Date(iso);
  if (Number.isNaN(d.getTime())) return String(iso);
  return d.toLocaleString("tr-TR");
};

const fmtNumber = (val?: number | null, fallback = "Erişilemez / Veri yok") => {
  if (val === null || val === undefined || Number.isNaN(Number(val))) return fallback;
  return Number(val).toLocaleString("tr-TR");
};

const ExpandableText = ({ text, limit = 140 }: { text: string; limit?: number }) => {
  const [expanded, setExpanded] = useState(false);

  if (text.length <= limit) {
    return <span>{text}</span>;
  }

  return (
    <span>
      {expanded ? text : `${text.slice(0, limit).trimEnd()}…`}{" "}
      <button
        type="button"
        onClick={() => setExpanded((prev) => !prev)}
        style={{
          background: "none",
          border: "none",
          padding: 0,
          color: "var(--link, #3b82f6)",
          cursor: "pointer",
          fontSize: "0.82rem",
          textDecoration: "underline",
        }}
      >
        {expanded ? "Daralt" : "Genişlet"}
      </button>
    </span>
  );
};

const hasMeaningfulValue = (val: FieldInput): boolean => {
  if (val === null || val === undefined) return false;
  if (typeof val === "boolean") return true;
  if (typeof val === "number") return !Number.isNaN(val);
  if (typeof val === "string") return val.trim().length > 0;
  if (Array.isArray(val)) {
    return val.some((item) => hasMeaningfulValue(item as FieldInput));
  }
  if (typeof val === "object") {
    return Object.values(val).some((v) => hasMeaningfulValue(v as FieldInput));
  }
  return false;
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
  
const formatObjItem = (obj: Record<string, unknown>): string => {

  if (typeof obj.display === "string" && obj.display.trim().length > 0) {
    return obj.display.trim();
  }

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
    if (v !== null && v !== undefined && String(v).trim() !== "") {
      parts.push(String(v).trim());
    }
  }

  // Okul sınıfı varsa ekle
  if (obj.class !== null && obj.class !== undefined && String(obj.class).trim() !== "") {
    parts.push(`Sınıf: ${String(obj.class).trim()}`);
  }

  // Yıl / mezuniyet / tarih aralığı varsa ekle
  const years = [obj.from, obj.to, obj.year, obj.year_graduated, obj.graduation]
    .filter((y) => y !== null && y !== undefined && String(y).trim() !== "")
    .map(String);
  if (years.length > 0) {
    parts.push(Array.from(new Set(years)).join("-"));
  }

  if (parts.length > 0) {
    return Array.from(new Set(parts)).join(" · ");
  }

  const fallbackEntries = Object.entries(obj)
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
    });

  return fallbackEntries.join(", ");
};

const fmtFieldText = (val?: FieldInput, fallback = "Erişilemez / Veri yok"): string => {
  if (val === null || val === undefined) return fallback;

  if (Array.isArray(val)) {
    if (val.length === 0) return fallback;

    const formattedItems = val
      .map((item) => {
        if (item === null || item === undefined) return "";
        if (typeof item === "string" || typeof item === "number" || typeof item === "boolean") {
          return String(item).trim();
        }
        if (typeof item === "object") {
          return formatObjItem(item as Record<string, unknown>);
        }
        return String(item).trim();
      })
      .filter((s) => s.length > 0);

    return formattedItems.length > 0 ? formattedItems.join(" | ") : "Veri yok";
  }

  if (typeof val === "object") {
    const objText = formatObjItem(val as Record<string, unknown>);
    return objText.length > 0 ? objText : fallback;
  }

  const str = String(val).trim();
  return str.length > 0 ? str : fallback;
};


interface ProfileFieldRowProps {
  label: string;
  value: FieldInput;
  showEmpty: boolean;
  customRender?: React.ReactNode;
}

const renderRelationPartner = (val?: FieldInput) => {
  if (!val || typeof val !== "object" || Array.isArray(val)) {
    return fmtFieldText(val, "");
  }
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
        <a href={url} target="_blank" rel="noopener noreferrer">
          {url}
        </a>
      </span>
    );
  }

  if (url) {
    return (
      <a href={url} target="_blank" rel="noopener noreferrer">
        {url}
      </a>
    );
  }

  return label || formatObjItem(rp);
};

const renderRelatives = (val?: FieldInput) => {
  if (!Array.isArray(val) || val.length === 0) {
    return fmtFieldText(val, "");
  }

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

      const cleanedDisplay = rawText
        .replace(/https?:\/\/\S+/g, "")
        .replace(/\s+/g, " ")
        .trim();

      const nameText = fullName || cleanedDisplay;
      const relType = rel.type ? String(rel.type).trim() : "";

      return (
        <span key={idx}>
          {relType ? `${relType}: ` : ""}
          {nameText ? `${nameText} ` : ""}
          {url ? (
            <a href={url} target="_blank" rel="noopener noreferrer">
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

const ProfileFieldRow = ({ label, value, showEmpty, customRender }: ProfileFieldRowProps) => {
  const hasValue = customRender !== undefined ? Boolean(customRender) : hasMeaningfulValue(value);

  if (!hasValue && !showEmpty) {
    return null;
  }

  return (
    <div>
      <strong>{label}:</strong>{" "}
      {customRender !== undefined ? customRender : fmtFieldText(value, "")}
    </div>
  );
};

const STATUS_LABELS: Record<string, string> = {
  running: "Çalışıyor",
  completed: "Tamamlandı",
  partial: "Kısmen Tamamlandı",
  failed: "Hatalı",
};

/** Ham hata metnini değiştirmeden, kullanıcıya kısa ve anlaşılır bir özet gösterir. */
function getFriendlyErrorMessage(rawError?: string | null, status?: string): string {
  const error = (rawError || "").toLowerCase();

  if (!error.trim()) {
    return status === "failed"
      ? "Toplama işlemi tamamlanamadı. Ayrıntı kaydı bulunmuyor."
      : "Toplama işlemi sırasında bir hata oluştu.";
  }

  if (
    /uniqueviolation|integrityerror|duplicate key|unique constraint|already exists|zaten mevcut|benzersiz.*(kısıt|constraint)/i.test(error)
  ) {
    return "Kayıt zaten mevcut";
  }
  if (/timeouterror|timed out|timeout|zaman aşımına uğra/i.test(error)) {
    return "İşlem zaman aşımına uğradı";
  }
  if (/connectionerror|connection refused|connection reset|failed to establish.*connection|bağlantı kurulamadı/i.test(error)) {
    return "Bağlantı kurulamadı";
  }
  if (/vk.*(api|error)|api.*vk|vk.com|vkontakte|access_token|invalid token|captcha|too many requests|error code: ?(5|6|9)\b/i.test(error)) {
    return "VK üzerinden veri alınamadı";
  }
  if (/permissionerror|forbidden|status code 403|http 403|unauthorized|status code 401|http 401/i.test(error)) {
    return "Erişim izni bulunamadı";
  }
  if (/not found|status code 404|http 404/i.test(error)) {
    return "İstenen kayıt veya kaynak bulunamadı";
  }
    if (/not found|status code 404|http 404/i.test(error)) {
    return "İstenen kayıt veya kaynak bulunamadı";
  }
   if (/ok|status code 404|http 404/i.test(error)) {
    return "Toplama durduruldu";
  }
  return "Beklenmeyen bir hata oluştu";
}

export default function App() {
  const [showEmptyFields, setShowEmptyFields] = useState(false);
  const [theme, setTheme] = useState<ThemeMode>(getInitialTheme);
  const [activeTab, setActiveTab] = useState<SourceType>("community");
  const [activeView, setActiveView] = useState<"sources" | "errors">("sources");
  const [scrapeRuns, setScrapeRuns] = useState<ScrapeRun[]>([]);
  const [loadingScrapeRuns, setLoadingScrapeRuns] = useState(false);
  const [scrapeRunsError, setScrapeRunsError] = useState<string | null>(null);
  const [expandedErrorRunId, setExpandedErrorRunId] = useState<number | null>(null);

  const [overview, setOverview] = useState<Overview | null>(null);
  const [sources, setSources] = useState<Source[]>([]);
  const [progressMap, setProgressMap] = useState<Record<number, SourceProgress>>({});
  const [posts, setPosts] = useState<PaginatedPosts | null>(null);
  const [syncingProfileId, setSyncingProfileId] = useState<number | null>(null);
  // const [syncingFollowersId, setSyncingFollowersId] = useState<number | null>(null);
  const [selectedPost, setSelectedPost] = useState<PostDetail | null>(null);
  const [engagement, setEngagement] = useState<PostEngagementData | null>(null);
  const [loadingEngagement, setLoadingEngagement] = useState(false);
  const [selectedUser, setSelectedUser] = useState<Source | null>(null);

  const [exportDir, setExportDir] = useState<string>(getInitialExportDir);
  const [isExportingJsonl, setIsExportingJsonl] = useState(false);

  useEffect(() => {
    try {
      localStorage.setItem("vk_jsonl_export_dir", exportDir);
    } catch {
      // yoksay
    }
  }, [exportDir]);

  const handleExportJsonl = async () => {
    const targetDir = exportDir.trim();
    if (!targetDir) {
      setBanner(
        "Dışa aktarma için önce JSONL klasör yolunu girin (örn: /home/emre/Desktop/vk_exports)."
      );
      return;
    }
    setBanner(null);
    setIsExportingJsonl(true);
    try {
      const res = await api.exportJsonl(targetDir);
      setBanner(
        `DB dışa aktarıldı (${res.export_dir}): ${res.communities} topluluk, ${res.users} kişi, ${res.followers} takipçi, ${res.posts} gönderi, ${res.comments} yorum.`
      );
    } catch (err) {
      setBanner(
        err instanceof Error ? err.message : "JSONL dışa aktarma başarısız."
      );
    } finally {
      setIsExportingJsonl(false);
    }
  };

  const [showAllSubGroups, setShowAllSubGroups] = useState(false);

  useEffect(() => {
    setShowAllSubGroups(false);
  }, [selectedUser?.id]);

  useEffect(() => {
    setFollowerSearch("");
    setFollowerPage(1);
  }, [selectedUser?.id]);
  
  const hasSyncingSource = sources.some(
  (s) => s.sync_status === "pending" || s.sync_status === "processing"
);

  useEffect(() => {
    if (!hasSyncingSource) return;
    const timer = setInterval(async () => {
      try {
        const freshSources = await api.getSources();
        setSources(freshSources);
        setSelectedUser((prev) =>
          prev ? freshSources.find((s) => s.id === prev.id) ?? prev : null
        );
      } catch {
        // yoksay
      }
    }, 3000);
    return () => clearInterval(timer);
  }, [hasSyncingSource]);

  const [postLimit, setPostLimit] = useState<number>(getInitialPostLimit);
  const [scrapeMode, setScrapeMode] = useState<"date" | "count" >("date");
  const [scrapeStartDate, setScrapeStartDate] = useState("");
  const [scrapeStartTime, setScrapeStartTime] = useState("");
  const [scrapeEndDate, setScrapeEndDate] = useState("");
  const [scrapeEndTime, setScrapeEndTime] = useState("");

  useEffect(() => {
    try {
      localStorage.setItem("vk_post_limit", String(postLimit));
    } catch {
      // yoksay
    }
  }, [postLimit]);

 const handleTriggerScrape = async () => {
  setBanner(null);
  try {
    let res;
    if (scrapeMode === "date") {
      if (!scrapeStartDate) {
        setBanner("Tarih modunda en az başlangıç tarihini seçmelisiniz.");
        return;
      }
      res = await api.triggerScrape(activeTab, {
        start_date: scrapeStartDate,
        start_time: scrapeStartTime || undefined,
        end_date: scrapeEndDate || undefined,
        end_time: scrapeEndTime || undefined,
        export_dir: exportDir.trim() || undefined,
      });
    } else {
      const safeLimit = Math.min(1000, Math.max(1, Number(postLimit) || 100));
      setPostLimit(safeLimit);
      res = await api.triggerScrape(activeTab, { limit: safeLimit, export_dir: exportDir.trim() || undefined,});
    }
    setBanner(
      res.status === "queued"
        ? `Toplama işlemi başlatıldı. (Run #${res.run_id})`
        : `Toplama durumu: ${res.status}`
    );
    await loadOverviewAndSources();
  } catch (err) {
    setBanner(err instanceof Error ? err.message : "Toplama başlatılamadı.");
  }
  };

  const handleSyncProfile = async (s: Source) => {
    setBanner(null);
    setSyncingProfileId(s.id);
    try {
      const updated = await api.syncSourceProfile(s.id, exportDir.trim() || undefined);
      setSources((prev) => prev.map((item) => (item.id === updated.id ? updated : item)));
      setSelectedUser((prev) => (prev && prev.id === updated.id ? updated : prev));
      setBanner(`"${updated.title}" profili güncellendi.`);
    } catch (err) {
      setBanner(err instanceof Error ? err.message : "Profil güncellenemedi.");
    } finally {
      setSyncingProfileId(null);
    }
  };

  // const handleSyncFollowers = async (s: Source) => {
  //   setBanner(null);
  //   // setSyncingFollowersId(s.id);
  //   try {
  //     const res = await api.syncSourceFollowers(s.id);
  //     setBanner(
  //       `"${s.title}" takipçileri güncellendi (${res.fetched_in_run} çekildi, toplam ${res.stored_total} kayıt).`
  //     );
  //     if (selectedUser?.id === s.id) {
  //       setFollowerPage(1);
  //       const followersRes = await api.getSourceFollowers(s.id, {
  //         q: followerSearch,
  //         only_unfollowed: onlyUnfollowed,
  //         page: 1,
  //         page_size: 25,
  //       });
  //       setDbFollowers(followersRes.items ?? []);
  //       setDbFollowersTotal(followersRes.total ?? 0);
  //       setDbFollowersTotalPages(followersRes.total_pages ?? 1);
  //     }
  //   } catch (err) {
  //     setBanner(err instanceof Error ? err.message : "Takipçiler güncellenemedi.");
  //   } finally {
  //     // setSyncingFollowersId(null);
  //   }
  // };

  // Kaynak ekleme ve canlı topluluk araması
  const [newRef, setNewRef] = useState("");
  const [sourceErr, setSourceErr] = useState<string | null>(null);
  const [addingByType, setAddingByType] = useState<Record<SourceType, boolean>>({
    community: false,
    user: false,
  });
  const isAddingCurrentTab = addingByType[activeTab];
  const [suggestions, setSuggestions] = useState<CommunitySearchItem[]>([]);
  const [searchingVk, setSearchingVk] = useState(false);

  // Filtreler
  const [q, setQ] = useState("");
  const [sourceId, setSourceId] = useState("");
  const [dateFrom, setDateFrom] = useState("");
  const [dateTo, setDateTo] = useState("");
  const [sort, setSort] = useState<"desc" | "asc">("desc");
  const [page, setPage] = useState(1);

  // Global çeviri aç/kapa, iptal kontrolü ve önbellek
  const [translateEnabled, setTranslateEnabled] = useState(false);
  const [translations, setTranslations] = useState<Record<number, string>>({});
  const [isTranslating, setIsTranslating] = useState(false);
  const cancelTranslationRef = useRef(false);

  const [banner, setBanner] = useState<string | null>(null);

  useEffect(() => {
    document.documentElement.setAttribute("data-theme", theme);
    try {
      localStorage.setItem("vk_theme", theme);
    } catch {
      // yoksay
    }
  }, [theme]);

  const communities = sources.filter((s) => s.source_type !== "user");
  const users = sources.filter((s) => s.source_type === "user");
  const visibleSources = activeTab === "community" ? communities : users;

  const loadOverviewAndSources = useCallback(async () => {
    const [ov, src] = await Promise.all([api.getOverview(activeTab), api.getSources()]);
    setOverview(ov);
    setSources(src);
  }, [activeTab]);

  const loadScrapeErrors = useCallback(async () => {
    setLoadingScrapeRuns(true);
    setScrapeRunsError(null);
    try {
      const runs = await api.getScrapeRuns(100);
      setScrapeRuns(runs.filter((run) => Boolean(run.error_summary) || run.status === "failed" || run.status === "partial").slice(0, 20));
    } catch (err) {
      setScrapeRunsError(err instanceof Error ? err.message : "Hata geçmişi yüklenemedi.");
    } finally {
      setLoadingScrapeRuns(false);
    }
  }, []);

  useEffect(() => {
    if (activeView !== "errors") return;
    loadScrapeErrors();
  }, [activeView, loadScrapeErrors]);

  const loadPosts = useCallback(async () => {
    const data = await api.getPosts({
      source_type: activeTab,
      q,
      source_id: sourceId,
      date_from: dateFrom,
      date_to: dateTo,
      sort,
      page,
      page_size: 20,
    });
    setPosts(data);
  }, [activeTab, q, sourceId, dateFrom, dateTo, sort, page]);

  useEffect(() => {
  window.scrollTo({ top: 0, behavior: "smooth" });
}, [page]);

  useEffect(() => {
    loadOverviewAndSources().catch((e) => setBanner(e.message));
  }, [loadOverviewAndSources]);

  useEffect(() => {
    loadPosts().catch((e) => setBanner(e.message));
  }, [loadPosts]);

  // Toplama çalışıyorsa 3 saniyede bir durumu güncelle
  useEffect(() => {
    if (!overview?.is_running) return;
    const timer = setInterval(async () => {
      const ov = await api.getOverview(activeTab);
      setOverview(ov);
      if (!ov.is_running) {
        loadOverviewAndSources();
        loadPosts();
      }
    }, 3000);
    return () => clearInterval(timer);
  }, [overview?.is_running, activeTab, loadOverviewAndSources, loadPosts]);

  useEffect(() => {
    let cancelled = false;

    const fetchProgress = async () => {
      try {
        const res = await fetch("http://127.0.0.1:8000/api/scrape/progress");
        if (!res.ok) return;
        const data = await res.json();
        if (!cancelled && data?.items) {
          setProgressMap(data.items);
        }
      } catch {
        // ağ hatasını sessiz geç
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

  const [commentsOpen, setCommentsOpen] = useState(true);
  const [commentsList, setCommentsList] = useState<BackendCommentItem[]>([]);
  const [commentsPage, setCommentsPage] = useState(1);
  const [commentsTotalPages, setCommentsTotalPages] = useState(1);
  const [commentsTotal, setCommentsTotal] = useState<number | null>(null);
  const [loadingComments, setLoadingComments] = useState(false);
  const [commentsError, setCommentsError] = useState<string | null>(null);

  const resetCommentState = () => {
    setCommentsOpen(true);
    setCommentsList([]);
    setCommentsPage(1);
    setCommentsTotalPages(1);
    setCommentsTotal(null);
    setLoadingComments(false);
    setCommentsError(null);
  };

  const fetchCommentsPage = async (postId: number, targetPage: number) => {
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
  };

const handleGoToCommentsPage = async (postId: number, targetPage: number) => {
  if (targetPage < 1 || targetPage > commentsTotalPages) return;
  await fetchCommentsPage(postId, targetPage);
};

  // Topluluk sekmesinde yazarken canlı VK araması (350ms debounce)
  useEffect(() => {
    const term = newRef.trim();
    if (
      activeTab !== "community" ||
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
    const timer = setTimeout(async () => {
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
      clearTimeout(timer);
    };
  }, [newRef, activeTab]);

  // Çeviri açıksa yalnızca mevcut sayfadaki (posts.items) henüz çevrilmemiş gönderileri çevir
  useEffect(() => {
    if (!translateEnabled || !posts?.items.length) return;

    const currentPageItems = posts.items;
    const missing = currentPageItems.filter(
      (p) => p.text_preview && translations[p.id] === undefined
    );
    if (missing.length === 0) return;

    let effectCancelled = false;
    cancelTranslationRef.current = false;
    setIsTranslating(true);

    (async () => {
      for (const p of missing) {
        if (effectCancelled || cancelTranslationRef.current) break;
        try {
          const res = await api.translatePost(p.id);
          if (!effectCancelled && !cancelTranslationRef.current) {
            setTranslations((prev) => ({ ...prev, [p.id]: res.translated_text }));
          }
          await new Promise((r) => setTimeout(r, 200));
        } catch {
          // Tek bir gönderi hata verirse diğerlerine devam et
        }
      }
      if (!effectCancelled) setIsTranslating(false);
    })();

    return () => {
      effectCancelled = true;
    };
  }, [translateEnabled, posts, page]);

  const handleToggleTranslateSwitch = () => {
    if (isTranslating) {
      cancelTranslationRef.current = true;
      setIsTranslating(false);
      setTranslateEnabled(false);
      return;
    }
    setTranslateEnabled((v) => !v);
  };

  const handleCancelTranslation = () => {
    cancelTranslationRef.current = true;
    setIsTranslating(false);
  };

  const handleSwitchTab = (tab: SourceType) => {
    setActiveView("sources");
    if (tab === activeTab) return;
    cancelTranslationRef.current = true;
    setIsTranslating(false);
    setActiveTab(tab);
    setSourceId("");
    setPage(1);
    setNewRef("");
    setSuggestions([]);
    setSourceErr(null);
  };

const addSourceByRef = async (refValue: string) => {
  const targetType = activeTab;
  setAddingByType((prev) => ({ ...prev, [targetType]: true }));
  setSourceErr(null);
  try {
    const created = await api.createSource(refValue, targetType, exportDir.trim() || undefined);
    setSources((prev) => [created, ...prev.filter((s) => s.id !== created.id)]);
    if (targetType === activeTab) {
      setNewRef("");
      setSuggestions([]);
    }
    const ov = await api.getOverview(targetType);
    if (targetType === activeTab) setOverview(ov);
  } catch (err) {
    setSourceErr(
      err instanceof Error
        ? err.message
        : targetType === "community"
        ? "Topluluk eklenemedi."
        : "Kişi eklenemedi."
    );
  } finally {
    setAddingByType((prev) => ({ ...prev, [targetType]: false }));
  }
};

  const handleAddSource = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!newRef.trim()) return;
    await addSourceByRef(newRef.trim());
  };

  const handleToggleSource = async (s: Source) => {
    await api.toggleSource(s.id, !s.is_active);
    await loadOverviewAndSources();
  };

  const handleDeleteSource = async (id: number) => {
    if (!confirm("Bu kaynağı ve bağlı gönderilerini silmek istiyor musunuz?")) return;
    await api.deleteSource(id);
    await loadOverviewAndSources();
    await loadPosts();
  };


  const [followerSearch, setFollowerSearch] = useState("");
  const [onlyUnfollowed, setOnlyUnfollowed] = useState(false);
  const [followerPage, setFollowerPage] = useState(1);
  const [dbFollowers, setDbFollowers] = useState<FollowerEntry[]>([]);
  const [dbFollowersTotal, setDbFollowersTotal] = useState(0);
  const [dbFollowersTotalPages, setDbFollowersTotalPages] = useState(1);

  useEffect(() => {
    setFollowerSearch("");
    setOnlyUnfollowed(false);
    setFollowerPage(1);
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
  

  const openDetail = async (id: number) => {
    resetCommentState();
    setEngagement(null);
    setLoadingEngagement(true);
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
          .then((res) =>
            setTranslations((prev) => ({ ...prev, [detail.id]: res.translated_text }))
          )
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
      } else {
        setEngagement({
          likes_accessible: false,
          likes_error: "Kaynak owner_id bulunamadı",
          likes_total: detail.likes_count,
          likers: [],
          comments_accessible: false,
          comments_error: "Kaynak owner_id bulunamadı",
          comments_total: detail.comments_count,
          comments: [],
        });
      }
    } catch (err) {
      setBanner(err instanceof Error ? err.message : "Gönderi detayı yüklenemedi.");
    } finally {
      setLoadingEngagement(false);
    }
  };

  const updateFilter = (setter: () => void) => {
    setter();
    setPage(1);
  };

  const renderPreview = (postId: number, original: string | null) => {
    if (!original) return "(Metin yok)";
    if (!translateEnabled) return original;
    const tr = translations[postId];
    if (tr === undefined) return original;
    return tr.length > 220 ? tr.slice(0, 220) + "…" : tr;
  };

  const getSourcePostCount = (s: Source) => {
    if (typeof s.posts_count === "number") return s.posts_count;
    if (typeof s.profile_data?.posts_count === "number") return s.profile_data.posts_count;
    if (posts && Number(sourceId) === s.id) return posts.total;
    return null;
  };

  const getListEntries = <T,>(
    block?: { items?: T[]; sample?: T[] } | null
  ): T[] => {
    if (!block) return [];
    if (Array.isArray(block.items) && block.items.length > 0) return block.items;
    if (Array.isArray(block.sample) && block.sample.length > 0) return block.sample;
    return [];
  };

  const renderExtraStatus = (
    block?: { accessible?: boolean; error?: string | null; total?: number | null; count?: number | null } | null
  ) => {
    if (!block) return "Erişilemez / Veri yok";
    if (block.error) return `Hata: ${block.error}`;
    if (block.accessible === false) return "Erişime kapalı";
    const num = block.total ?? block.count ?? null;
    return `Erişilebilir (${fmtNumber(num, "0")})`;
  };
  const handleStopScrape = async () => {
    setBanner(null);
    try {
      const targetRunId =
        overview?.last_run &&
        (overview.last_run.status === "running" || overview.last_run.status === "queued")
          ? overview.last_run.id
          : null;
      const res = await api.stopScrape({
        runId: targetRunId,
        sourceType: activeTab,
      });
      setBanner(res.message);
      await loadOverviewAndSources();
    } catch (err) {
      setBanner(err instanceof Error ? err.message : "Toplama durdurulamadı.");
    }
  };
  const userProfile = selectedUser?.profile_data ?? null;
  const userExtras = userProfile?.extras ?? null;
  const photoEntries: PhotoEntry[] = getListEntries(userExtras?.photos);
  const videoEntries: VideoEntry[] = getListEntries(userExtras?.videos);
  const subGroupEntries: SubscriptionGroupEntry[] =
    userExtras?.subscriptions?.groups_items?.length
      ? userExtras.subscriptions.groups_items
      : userExtras?.subscriptions?.groups_sample || [];
  
  return (
    <div className="container">
      <header className="header-modern">
        {/* 1. Satır: Başlık ve Global Araçlar (Tema / Çeviri) */}
        <div className="header-top">
          <div className="header-brand">
            <h1>VK Veri Toplama Paneli</h1>
            <p className="muted">VK toplulukları ve kişi profillerini toplama ve inceleme</p>
          </div>

          <div className="header-utilities">
            <button
              type="button"
              className={`util-btn ${translateEnabled ? "util-btn-active" : ""}`}
              onClick={handleToggleTranslateSwitch}
              title={translateEnabled ? "Türkçe çeviriyi kapat" : "Türkçe çeviriyi aç"}
            >
              <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                <path d="m5 8 6 6" />
                <path d="m4 14 6-6 2-3" />
                <path d="M2 5h12" />
                <path d="M7 2h1" />
                <path d="m22 22-5-10-5 10" />
                <path d="M14 18h6" />
              </svg>
              <span>
                {isTranslating
                  ? "Çevriliyor..."
                  : translateEnabled
                  ? "TR Çeviri: Açık"
                  : "TR Çeviri"}
              </span>
            </button>

            {isTranslating && (
              <button
                type="button"
                className="util-btn btn-danger"
                onClick={handleCancelTranslation}
                title="Çeviriyi İptal Et"
              >
                <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                  <path d="M18 6 6 18" />
                  <path d="m6 6 12 12" />
                </svg>
                <span>İptal</span>
              </button>
            )}

            <button
              type="button"
              className="util-btn icon-only"
              onClick={() => setTheme((t) => (t === "dark" ? "light" : "dark"))}
              title={theme === "dark" ? "Açık Temaya Geç" : "Koyu Temaya Geç"}
              aria-label={theme === "dark" ? "Açık Tema" : "Koyu Tema"}
            >
              {theme === "dark" ? (
                <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                  <circle cx="12" cy="12" r="4" />
                  <path d="M12 2v2" />
                  <path d="M12 20v2" />
                  <path d="m4.93 4.93 1.41 1.41" />
                  <path d="m17.66 17.66 1.41 1.41" />
                  <path d="M2 12h2" />
                  <path d="M20 12h2" />
                  <path d="m6.34 17.66-1.41 1.41" />
                  <path d="m19.07 4.93-1.41 1.41" />
                </svg>
              ) : (
                <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                  <path d="M12 3a6 6 0 0 0 9 9 9 9 0 1 1-9-9Z" />
                </svg>
              )}
            </button>
          </div>
        </div>

        {/* 2. Satır: Toplama Kontrol Çubuğu */}
        {activeView === "sources" && (
          <div className="scrape-toolbar">
            <div className="scrape-controls">
              {/* Mod Seçici (Segmented Control) */}
              <div className="mode-pill" role="group" aria-label="Toplama modu">
                <button
                  type="button"
                  className={`mode-pill-btn ${scrapeMode === "date" ? "active" : ""}`}
                  disabled={overview?.is_running}
                  onClick={() => setScrapeMode("date")}
                >
                  Tarihe Göre Çek
                </button>
                <button
                  type="button"
                  className={`mode-pill-btn ${scrapeMode === "count" ? "active" : ""}`}
                  disabled={overview?.is_running}
                  onClick={() => setScrapeMode("count")}
                >
                  Sayıya Göre Çek
                </button>                
              </div>

              <div className="toolbar-divider" />

              {/* Seçili Moda Göre Inputlar */}
              {scrapeMode === "count" ? (
                <label className="count-input-group">
                  <span className="muted">Son</span>
                  <input
                    type="number"
                    min={1}
                    max={1000}
                    value={postLimit}
                    disabled={overview?.is_running}
                    onChange={(e) => setPostLimit(Number(e.target.value))}
                    className="toolbar-input count-input"
                  />
                  <span className="muted">gönderi</span>
                </label>
              ) : (
                <div className="date-range-group">
                  <div className="datetime-pair">
                    <span className="dt-label">Başlangıç</span>
                    <input
                      type="date"
                      title="Başlangıç tarihi (tek gün için sadece bunu girin)"
                      value={scrapeStartDate}
                      disabled={overview?.is_running}
                      onChange={(e) => setScrapeStartDate(e.target.value)}
                      className="toolbar-input"
                    />
                    <input
                      type="time"
                      title="Başlangıç saati (opsiyonel)"
                      value={scrapeStartTime}
                      disabled={overview?.is_running}
                      onChange={(e) => setScrapeStartTime(e.target.value)}
                      className="toolbar-input time-input"
                    />
                  </div>

                  <span className="dt-sep">→</span>

                  <div className="datetime-pair">
                    <span className="dt-label">Bitiş</span>
                    <input
                      type="date"
                      title="Bitiş tarihi (boş bırakılırsa sadece başlangıç günü çekilir)"
                      value={scrapeEndDate}
                      disabled={overview?.is_running}
                      onChange={(e) => setScrapeEndDate(e.target.value)}
                      className="toolbar-input"
                    />
                    <input
                      type="time"
                      title="Bitiş saati (opsiyonel)"
                      value={scrapeEndTime}
                      disabled={overview?.is_running}
                      onChange={(e) => setScrapeEndTime(e.target.value)}
                      className="toolbar-input time-input"
                    />
                  </div>
                </div>
              )}
            </div>
            {/* JSONL Klasör Yolu ve DB Dışa Aktarma Satırı */}
            <div className="export-bar">
              <div className="export-input-wrap">
                <svg
                  className="export-icon"
                  width="15"
                  height="15"
                  viewBox="0 0 24 24"
                  fill="none"
                  stroke="currentColor"
                  strokeWidth="2"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                >
                  <path d="M20 20a2 2 0 0 0 2-2V8a2 2 0 0 0-2-2h-7.9a2 2 0 0 1-1.69-.9L9.6 3.9A2 2 0 0 0 7.93 3H4a2 2 0 0 0-2 2v13a2 2 0 0 0 2 2Z" />
                </svg>
                <span className="dt-label">JSONL Klasör Yolu:</span>
                <input
                  type="text"
                  className="toolbar-input export-path-input"
                  placeholder="Opsiyonel kayıt dizini (örn: /home/emre/Desktop/vk_exports)"
                  title="Dolu bırakılırsa çekilen tüm kaynak, profil, gönderi ve yorumlar bu klasöre .jsonl olarak yazılır"
                  value={exportDir}
                  onChange={(e) => setExportDir(e.target.value)}
                />
                {exportDir && (
                  <button
                    type="button"
                    className="clear-path-btn"
                    onClick={() => setExportDir("")}
                    title="Yolu temizle"
                    aria-label="JSONL klasör yolunu temizle"
                  >
                    ×
                  </button>
                )}
              </div>

              <button
                type="button"
                className="util-btn export-db-btn"
                onClick={handleExportJsonl}
                disabled={isExportingJsonl || !exportDir.trim()}
                title="Veritabanındaki tüm topluluk, kişi, takipçi, gönderi ve yorumları belirtilen klasöre .jsonl olarak aktar"
              >
                <svg
                  width="15"
                  height="15"
                  viewBox="0 0 24 24"
                  fill="none"
                  stroke="currentColor"
                  strokeWidth="2"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                >
                  <path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4" />
                  <polyline points="7 10 12 15 17 10" />
                  <line x1="12" x2="12" y1="15" y2="3" />
                </svg>
                <span>
                  {isExportingJsonl ? "Aktarılıyor..." : "DB'yi Dışa Aktar"}
                </span>
              </button>
            </div>

            {/* Sağ Aksiyon Butonları */}
            <div className="scrape-actions">
              <button
                type="button"
                className="btn-primary action-btn"
                onClick={handleTriggerScrape}
                disabled={overview?.is_running}
              >
                <svg width="15" height="15" viewBox="0 0 24 24" fill="currentColor">
                  <polygon points="6 3 20 12 6 21 6 3" />
                </svg>
                <span>
                  {overview?.is_running
                    ? "Toplanıyor..."
                    : activeTab === "community"
                    ? "Toplulukları Topla"
                    : "Kişileri Topla"}
                </span>
              </button>

              <button
                type="button"
                className="btn-danger action-btn"
                disabled={!overview?.is_running}
                onClick={handleStopScrape}
                title="Toplamayı Durdur"
              >
                <svg width="14" height="14" viewBox="0 0 24 24" fill="currentColor">
                  <rect x="4" y="4" width="16" height="16" rx="2" />
                </svg>
                <span>Durdur</span>
              </button>
            </div>
          </div>
        )}
      </header>

      {/* Topluluk / Kişi Toggle */}
      <nav className="mode-toggle" aria-label="Kaynak türü seçimi">
        <button
          className={`toggle-btn ${activeView === "sources" && activeTab === "community" ? "active" : ""}`}
          onClick={() => handleSwitchTab("community")}
        >
          Topluluklar ({communities.length})
        </button>
        <button
          className={`toggle-btn ${activeView === "sources" && activeTab === "user" ? "active" : ""}`}
          onClick={() => handleSwitchTab("user")}
        >
          Kişiler ({users.length})
        </button>
        <button
          className={`toggle-btn ${activeView === "errors" ? "active" : ""}`}
          onClick={() => setActiveView("errors")}
        >
          Son Hatalar
        </button>
      </nav>

      {banner && <div className="banner">{banner}</div>}

      {activeView === "errors" ? (
        <section className="panel scrape-errors-panel">
          <div className="errors-heading">
            <div>
              <h2>Son 20 Hata</h2>
              <p className="muted">Hata içeren son toplama işlemleri</p>
            </div>
            <button type="button" onClick={loadScrapeErrors} disabled={loadingScrapeRuns}>
              {loadingScrapeRuns ? "Yükleniyor..." : "Yenile"}
            </button>
          </div>
          {scrapeRunsError && <div className="error-box">{scrapeRunsError}</div>}
          {loadingScrapeRuns && scrapeRuns.length === 0 ? (
            <p className="muted">Hata geçmişi yükleniyor...</p>
          ) : scrapeRuns.length === 0 ? (
            <div className="empty-state">Henüz kayıtlı bir toplama hatası yok.</div>
          ) : (
            <div className="scrape-error-list">
              {scrapeRuns.map((run) => (
                <article className="scrape-error-item" key={run.id}>
                  <div className="scrape-error-meta">
                    <strong>Çalışma #{run.id}</strong>
                    <span className={`run-status status-${run.status}`}>{STATUS_LABELS[run.status] || run.status}</span>
                    <span className="muted">{fmtDate(run.started_at)}</span>
                  </div>
                  <div className="muted scrape-error-counts">+{run.added_count} yeni / {run.updated_count} güncel</div>
                  <button
                    type="button"
                    className="friendly-error-toggle"
                    aria-expanded={expandedErrorRunId === run.id}
                    onClick={() => setExpandedErrorRunId((current) => current === run.id ? null : run.id)}
                  >
                    <span className="friendly-error-label">Hata: {getFriendlyErrorMessage(run.error_summary, run.status)}</span>
                    <span className="friendly-error-action">{expandedErrorRunId === run.id ? "Ayrıntıyı gizle ▲" : "Ham hata ayrıntısını göster ▼"}</span>
                  </button>
                  {expandedErrorRunId === run.id && (
                    <div className="raw-error-details">
                      <strong>Orijinal hata mesajı</strong>
                      <pre>{run.error_summary || "Sunucudan ham hata ayrıntısı gelmedi."}</pre>
                    </div>
                  )}
                </article>
              ))}
            </div>
          )}
        </section>
      ) : (
      <>
      {/* Genel Bakış */}
      <section className="cards">
        <div className="card">
          <span className="label">
            {activeTab === "community"
              ? "Topluluklar (Aktif / Toplam)"
              : "Kişiler (Aktif / Toplam)"}
          </span>
          <strong>
            {overview ? `${overview.active_sources} / ${overview.total_sources}` : "—"}
          </strong>
        </div>
        <div className="card">
          <span className="label">
            {activeTab === "community" ? "Topluluk Gönderileri" : "Kişi Gönderileri"}
          </span>
          <strong>{overview?.total_posts ?? "—"}</strong>
        </div>
        <div className="card">
          <span className="label">Son Çalışma</span>
          <strong>
            {overview?.last_run
              ? STATUS_LABELS[overview.last_run.status] || overview.last_run.status
              : "Henüz yok"}
          </strong>
          <small className="muted">{fmtDate(overview?.last_run?.started_at)}</small>
        </div>
        <div className="card">
          <span className="label">Son Tarama Özeti</span>
          <strong>
            {overview?.last_run
              ? `+${overview.last_run.added_count} yeni / ${overview.last_run.updated_count} güncel`
              : "—"}
          </strong>
        </div>
      </section>

      {overview?.last_run?.error_summary && (
        <div className="error-box">
          <strong>Son Çalışma Hataları:</strong>
          <pre>{overview.last_run.error_summary}</pre>
        </div>
      )}

      {/* Kaynak Yönetimi */}
      <section className="panel">
        <h2>
          {activeTab === "community" ? "Topluluk Yönetimi" : "Kişi Yönetimi"} (
          {visibleSources.length})
        </h2>
        <div className="search-wrap">
          <form className="source-form" onSubmit={handleAddSource}>
            <input
              type="text"
              placeholder={
                activeTab === "community"
                  ? "Topluluk adı yazarak ara (örn: gazeta) veya VK URL'si yapıştır..."
                  : "VK profil URL'si, kullanıcı adı veya ID (örn: durov, id1, https://vk.com/durov)"
              }
              value={newRef}
              onChange={(e) => setNewRef(e.target.value)}
            />
            <button type="submit" disabled={isAddingCurrentTab}>
              {isAddingCurrentTab
                ? "Ekleniyor..."
                : activeTab === "community"
                ? "Topluluk Ekle"
                : "Kişi Ekle"}
            </button>
          </form>

          {activeTab === "community" && (searchingVk || suggestions.length > 0) && (
            <div className="autocomplete-list">
              {searchingVk && <div className="autocomplete-empty">VK'da aranıyor...</div>}
              {!searchingVk &&
                suggestions.map((item) => (
                  <button
                    type="button"
                    key={item.id}
                    className="autocomplete-item"
                    onClick={() => addSourceByRef(item.url)}
                    disabled={isAddingCurrentTab}
                  >
                    <div className="source-info">
                      {item.photo && <img src={item.photo} alt={item.name} className="avatar-sm" />}
                      <div style={{ textAlign: "left" }}>
                        <strong>
                          {item.name} {item.is_verified ? "✓" : ""}
                        </strong>
                        <div className="muted">
                          {item.screen_name ? `@${item.screen_name}` : `club${item.id}`}
                          {item.members_count != null
                            ? ` · ${item.members_count.toLocaleString("tr-TR")} üye`
                            : ""}
                          {item.activity ? ` · ${item.activity}` : ""}
                        </div>
                      </div>
                    </div>
                    <span className="add-pill">+ Ekle</span>
                  </button>
                ))}
            </div>
          )}
        </div>

        {activeTab === "user" && (
          <p className="muted" style={{ marginBottom: "0.75rem" }}>
            Not: VK anonim erişimde isimle kişi aramasına izin vermediği için kişi profili URL,
            kullanıcı adı (screen name) veya ID ile eklenir.
          </p>
        )}
        {sourceErr && <p className="error-text">{sourceErr}</p>}

        <div className="source-list">
          {visibleSources.map((s) => {
            const srcPostCount = getSourcePostCount(s);
            return (
              <div key={s.id} className="source-item">
                <div className="source-info">
                  {activeTab === "user" && s.profile_data?.photo && (
                    <img src={s.profile_data.photo} alt={s.title} className="avatar" />
                  )}
                  <div>
                    <div style={{ display: "flex", alignItems: "center", gap: "0.4rem", flexWrap: "wrap" }}>
                      <strong>
                        {s.title} {s.profile_data?.is_verified ? "✓" : ""}
                      </strong>
                      <a href={s.url} target="_blank" rel="noopener noreferrer">
                        ({s.screen_name || (activeTab === "user" ? `id${s.vk_owner_id}` : s.vk_owner_id)})
                      </a>
                      <span
                        className={`source-status ${
                          s.is_active ? "source-status-active" : "source-status-passive"
                        }`}
                      >
                        {s.is_active ? "Aktif" : "Pasif"}
                      </span>
                    </div>

                    <div className="source-meta">
                      {srcPostCount !== null && (
                        <span className="meta-chip">{srcPostCount} gönderi</span>
                      )}
                      {(s.sync_status === "pending" || s.sync_status === "processing") && (
                        <span className="meta-chip">Profil ve takipçiler çekiliyor...</span>
                      )}
                      {s.sync_status === "failed" && (
                        <span className="meta-chip error-text">
                          Senkron hatası{s.sync_error ? `: ${s.sync_error}` : ""}
                        </span>
                      )}
                      {activeTab === "user" && (
                        <>
                          <span
                            className={`meta-chip ${
                              s.profile_data?.is_online ? "badge-online" : "badge-offline"
                            }`}
                          >
                            {s.profile_data?.is_online ? "Çevrimiçi" : "Çevrimdışı"}
                          </span>
                          <span className="meta-chip">
                            {s.is_closed ? "Kapalı Profil" : "Açık Profil"}
                          </span>
                          {s.profile_data?.sex && (
                            <span className="meta-chip">{s.profile_data.sex}</span>
                          )}
                          {s.profile_data?.city && (
                            <span className="meta-chip">{s.profile_data.city}</span>
                          )}
                          {s.profile_data?.followers_count != null && (
                            <span className="meta-chip">
                              {s.profile_data.followers_count.toLocaleString("tr-TR")} takipçi
                            </span>
                          )}
                        </>
                      )}
                      
                    </div>
                    {progressMap[s.id] && (
                      <div className="source-progress">
                        <div className="source-progress-header">
                          <span>{PROGRESS_STATUS_LABELS[progressMap[s.id].status]}</span>
                          <span>
                            {progressMap[s.id].target != null
                              ? `${progressMap[s.id].fetched} / ${progressMap[s.id].target} (${progressMap[s.id].percent}%)`
                              : `${progressMap[s.id].fetched} gönderi çekildi`}
                            {progressMap[s.id].added > 0 ? ` · +${progressMap[s.id].added} yeni` : ""}
                          </span>
                        </div>
                        <div className="source-progress-track">
                          <div
                            className={`source-progress-fill source-progress-${progressMap[s.id].status}`}
                            style={{ width: `${progressMap[s.id].percent}%` }}
                          />
                        </div>
                        {progressMap[s.id].error && (
                          <div className="source-progress-error">
                            {progressMap[s.id].error}
                          </div>
                        )}
                      </div>
                    )}
                  </div>
                </div>
                <div className="source-actions">
                  {activeTab === "user" && (
                    <>
                      <button
                        type="button"
                        disabled={syncingProfileId === s.id}
                        onClick={() => handleSyncProfile(s)}
                      >
                        {syncingProfileId === s.id ? "Güncelleniyor..." : "Profili Güncelle"}
                      </button>
                      <button onClick={() => setSelectedUser(s)}>
                        Profil & Ek Veriler
                      </button>
                    </>
                  )}
                  <button onClick={() => handleToggleSource(s)}>
                    {s.is_active ? "Pasif Et" : "Aktif Et"}
                  </button>
                  <button className="btn-danger" onClick={() => handleDeleteSource(s.id)}>
                    Sil
                  </button>
                </div>
              </div>
            );
          })}
          {visibleSources.length === 0 && (
            <p className="muted">
              {activeTab === "community"
                ? "Henüz tanımlı topluluk yok."
                : "Henüz tanımlı kişi yok."}
            </p>
          )}
        </div>
      </section>

      {/* Gönderi Listesi */}
      <section className="panel">
        <h2>
          {activeTab === "community" ? "Topluluk Gönderileri" : "Kişi Gönderileri"} (
          {posts?.total ?? 0})
        </h2>
        <div className="filters">
          <input
            type="search"
            placeholder="Gönderi metninde ara..."
            value={q}
            onChange={(e) => updateFilter(() => setQ(e.target.value))}
          />
          <select
            value={sourceId}
            onChange={(e) => updateFilter(() => setSourceId(e.target.value))}
          >
            <option value="">
              {activeTab === "community" ? "Tüm Topluluklar" : "Tüm Kişiler"}
            </option>
            {visibleSources.map((s) => (
              <option key={s.id} value={s.id}>
                {s.title}
              </option>
            ))}
          </select>
          <input
            type="date"
            value={dateFrom}
            onChange={(e) => updateFilter(() => setDateFrom(e.target.value))}
          />
          <input
            type="date"
            value={dateTo}
            onChange={(e) => updateFilter(() => setDateTo(e.target.value))}
          />
          <select
            value={sort}
            onChange={(e) => updateFilter(() => setSort(e.target.value as "desc" | "asc"))}
          >
            <option value="desc">En yeni önce</option>
            <option value="asc">En eski önce</option>
          </select>
        </div>

        <div className="post-list">
          {posts?.items.map((p) => (
            <article key={p.id} className="post-card">
              <div className="post-meta">
                <strong>{p.source_title}</strong>
                <span className="muted">{fmtDate(p.published_at)}</span>
              </div>
              <p className="post-text">{renderPreview(p.id, p.text_preview)}</p>
              <div className="post-footer">
                <span className="stats">
                  Beğeni: {p.likes_count} · Yorum: {p.comments_count} · Paylaşım: {p.reposts_count}
                  {p.views_count !== null ? ` · Görüntülenme: ${p.views_count}` : ""}
                </span>
                <div className="post-actions">
                  <button onClick={() => openDetail(p.id)}>Detay</button>
                  <a href={p.url} target="_blank" rel="noopener noreferrer">
                    VK'da Aç ↗
                  </a>
                </div>
              </div>
            </article>
          ))}
          {posts && posts.items.length === 0 && (
            <p className="muted">
              {activeTab === "user"
                ? "Henüz kişi gönderisi yok. Açık profillerin gönderilerini çekmek için yukarıdaki 'Aktif Kişileri Topla' butonuna basın."
                : "Filtrelere uygun gönderi bulunamadı."}
            </p>
          )}
        </div>

        {posts && posts.total_pages > 1 && (
          <div className="pagination">
            <button disabled={page <= 1} onClick={() => setPage((p) => p - 1)}>
              Önceki
            </button>
            <span>
              Sayfa {page} / {posts.total_pages}
            </span>
            <button disabled={page >= posts.total_pages} onClick={() => setPage((p) => p + 1)}>
              Sonraki
            </button>
          </div>
        )}
      </section>

      {/* Gönderi Detay Modalı */}
      {selectedPost && (
        <div className="modal-backdrop" onClick={() => setSelectedPost(null)}>
          <div className="modal" onClick={(e) => e.stopPropagation()}>
            <div className="modal-header">
              <h3>{selectedPost.source_title}</h3>
              <button onClick={() => setSelectedPost(null)}>Kapat</button>
            </div>
            <p className="muted">
              Yayın: {fmtDate(selectedPost.published_at)} · İlk görülme:{" "}
              {fmtDate(selectedPost.first_seen_at)} · Son görülme:{" "}
              {fmtDate(selectedPost.last_seen_at)}
            </p>
            <div className="modal-text">
              {translateEnabled && translations[selectedPost.id]
                ? translations[selectedPost.id]
                : selectedPost.text || "(Metin yok)"}
            </div>
            <p className="stats">
              Beğeni: {selectedPost.likes_count} · Yorum: {selectedPost.comments_count} · Paylaşım:{" "}
              {selectedPost.reposts_count}
              {selectedPost.views_count !== null
                ? ` · Görüntülenme: ${selectedPost.views_count}`
                : ""}
            </p>

            {selectedPost.attachments && selectedPost.attachments.length > 0 && (
              <div className="attachments">
                <strong>Ekler:</strong>
                {selectedPost.attachments.map((att, idx) => (
                  <div key={idx} className="attachment-item">
                    {att.type === "photo" && att.url ? (
                      <img src={att.url} alt="Gönderi eki" />
                    ) : att.url ? (
                      <a href={att.url} target="_blank" rel="noopener noreferrer">
                        [{att.type}] {att.title || att.url}
                      </a>
                    ) : (
                      <span>
                        [{att.type}] {att.title || ""}
                      </span>
                    )}
                  </div>
                ))}
              </div>
            )}

            {/* Beğenenler */}
            <div
              style={{
                marginTop: "1rem",
                borderTop: "1px solid var(--border)",
                paddingTop: "0.9rem",
              }}
            >
              {loadingEngagement ? (
                <div className="muted">Beğenenler kontrol ediliyor...</div>
              ) : engagement ? (
                <div>
                  <strong>
                    Beğenenler (
                    {engagement.likes_accessible
                      ? fmtNumber(engagement.likes_total ?? engagement.likers.length, "0")
                      : fmtNumber(selectedPost.likes_count, "0")}
                    ):
                  </strong>
                  {engagement.likers.length > 0 ? (
                    <div
                      style={{
                        marginTop: "0.4rem",
                        display: "flex",
                        flexWrap: "wrap",
                        gap: "0.45rem",
                      }}
                    >
                      {engagement.likers.map((lk) => (
                        <a
                          key={lk.id}
                          href={lk.url}
                          target="_blank"
                          rel="noopener noreferrer"
                          style={{
                            display: "inline-flex",
                            alignItems: "center",
                            gap: "0.35rem",
                            padding: "0.25rem 0.5rem",
                            border: "1px solid var(--border)",
                            borderRadius: "6px",
                            fontSize: "0.85rem",
                          }}
                        >
                          {lk.photo && (
                            <img
                              src={lk.photo}
                              alt={lk.name}
                              style={{
                                width: 20,
                                height: 20,
                                borderRadius: "50%",
                                objectFit: "cover",
                              }}
                            />
                          )}
                          <span>{lk.name}</span>
                          {lk.reaction_type && (
                            <span className="muted">({lk.reaction_type})</span>
                          )}
                        </a>
                      ))}
                    </div>
                  ) : (
                    <div className="muted" style={{ marginTop: "0.25rem" }}>
                      {engagement.likes_accessible
                        ? "Beğeni listesi boş veya anonim erişimde gizli"
                        : "Beğeni listesi anonim erişimde görüntülenemiyor"}
                    </div>
                  )}
                </div>
              ) : null}
            </div>


            {/* Yorumlar (Otomatik Yüklenen + Sunucu Taraflı Sayfalama + Alt Yorumlar) */}
            <div
              style={{
                marginTop: "1rem",
                borderTop: "1px solid var(--border)",
                paddingTop: "0.9rem",
                display: "grid",
                gap: "0.75rem",
              }}
            >
              <div
                style={{
                  display: "flex",
                  justifyContent: "space-between",
                  alignItems: "center",
                  gap: "0.5rem",
                  flexWrap: "wrap",
                }}
              >
                <strong>
                  Yorumlar{" "}
                  {commentsTotal !== null
                    ? `(${fmtNumber(commentsTotal, "0")})`
                    : selectedPost.comments_count
                    ? `(${fmtNumber(selectedPost.comments_count, "0")})`
                    : "(0)"}
                </strong>
                {loadingComments && <span className="muted">Yükleniyor...</span>}
              </div>

              {commentsError && <div className="error-text">{commentsError}</div>}

              {commentsOpen && !loadingComments && commentsList.length > 0 && (
                <div style={{ display: "grid", gap: "0.6rem" }}>
                  {commentsList.map((cm) => (
                    <div
                      key={cm.vk_comment_id}
                      style={{
                        padding: "0.6rem 0.75rem",
                        border: "1px solid var(--border)",
                        borderRadius: "8px",
                        fontSize: "0.88rem",
                        textAlign: "left",
                      }}
                    >
                      <div
                        style={{
                          display: "flex",
                          justifyContent: "space-between",
                          gap: "0.5rem",
                        }}
                      >
                        <strong>
                          {cm.author_name ||
                            (cm.from_id ? `id${cm.from_id}` : "Bilinmeyen kullanıcı")}
                        </strong>
                        <span className="muted">{fmtDate(cm.published_at)}</span>
                      </div>

                      {cm.text && (
                        <div style={{ marginTop: "0.3rem", whiteSpace: "pre-wrap" }}>
                          {cm.text}
                        </div>
                      )}

                      {cm.attachments && cm.attachments.length > 0 && (
                        <div className="attachments" style={{ marginTop: "0.4rem" }}>
                          {cm.attachments.map((att, aIdx) => (
                            <div key={aIdx} className="attachment-item">
                              {att.type === "photo" && att.url ? (
                                <img
                                  src={att.url}
                                  alt="Yorum eki"
                                  style={{ maxWidth: 220, borderRadius: 6 }}
                                />
                              ) : att.url ? (
                                <a
                                  href={att.url}
                                  target="_blank"
                                  rel="noopener noreferrer"
                                >
                                  [{att.type}] {att.title || att.url}
                                </a>
                              ) : null}
                            </div>
                          ))}
                        </div>
                      )}

                      <div
                        className="muted"
                        style={{ fontSize: "0.8rem", marginTop: "0.25rem" }}
                      >
                        Beğeni: {cm.likes_count}
                        {cm.thread_count ? ` · ${cm.thread_count} alt yanıt` : ""}
                      </div>

                      {/* Alt Yorumlar (Thread / Replies) */}
                      {cm.replies && cm.replies.length > 0 && (
                        <div
                          style={{
                            marginTop: "0.55rem",
                            paddingLeft: "0.85rem",
                            borderLeft: "2px solid var(--accent-border)",
                            display: "grid",
                            gap: "0.45rem",
                          }}
                        >
                          {cm.replies.map((rep) => (
                            <div
                              key={rep.vk_comment_id}
                              style={{
                                padding: "0.45rem 0.65rem",
                                background: "var(--bg)",
                                color: "var(--text)",
                                border: "1px solid var(--border)",
                                borderRadius: "6px",
                                fontSize: "0.84rem",
                              }}
                            >
                              <div
                                style={{
                                  display: "flex",
                                  justifyContent: "space-between",
                                  gap: "0.5rem",
                                }}
                              >
                                <strong>
                                  {rep.author_name ||
                                    (rep.from_id
                                      ? `id${rep.from_id}`
                                      : "Bilinmeyen kullanıcı")}
                                </strong>
                                <span className="muted">
                                  {fmtDate(rep.published_at)}
                                </span>
                              </div>
                              {rep.text && (
                                <div
                                  style={{
                                    marginTop: "0.2rem",
                                    whiteSpace: "pre-wrap",
                                  }}
                                >
                                  {rep.text}
                                </div>
                              )}
                              <div
                                className="muted"
                                style={{ fontSize: "0.78rem", marginTop: "0.2rem" }}
                              >
                                Beğeni: {rep.likes_count}
                              </div>
                            </div>
                          ))}
                        </div>
                      )}
                    </div>
                  ))}
                </div>
              )}

              {commentsOpen && !loadingComments && commentsList.length === 0 && !commentsError && (
                <div className="muted">Bu gönderi için yorum bulunamadı.</div>
              )}

              {commentsOpen && commentsTotalPages > 1 && (
                <div className="pagination" style={{ marginTop: "0.5rem" }}>
                  <button
                    type="button"
                    disabled={loadingComments || commentsPage <= 1}
                    onClick={() =>
                      handleGoToCommentsPage(selectedPost.id, commentsPage - 1)
                    }
                  >
                    Önceki
                  </button>
                  <span>
                    Sayfa {commentsPage} / {commentsTotalPages}
                  </span>
                  <button
                    type="button"
                    disabled={loadingComments || commentsPage >= commentsTotalPages}
                    onClick={() =>
                      handleGoToCommentsPage(selectedPost.id, commentsPage + 1)
                    }
                  >
                    Sonraki
                  </button>
                </div>
              )}
            </div>


            <div style={{ marginTop: "0.9rem" }}>
              <a href={selectedPost.url} target="_blank" rel="noopener noreferrer">
                Orijinal VK Gönderisini Aç ↗
              </a>
            </div>
          </div>
        </div>
      )}

      
      {/* Kişi Profil & Ek Veriler Modalı */}
      {selectedUser && (
        <div className="modal-backdrop" onClick={() => setSelectedUser(null)}>
          <div className="modal" onClick={(e) => e.stopPropagation()}>
            <div className="modal-header">
              <div className="source-info">
                {userProfile?.photo && (
                  <img
                    src={userProfile.photo}
                    alt={selectedUser.title}
                    className="avatar-lg"
                  />
                )}
                <div>
                  <h3 style={{ margin: 0 }}>
                    {selectedUser.title} {userProfile?.is_verified ? "✓" : ""}
                  </h3>
                  <span
                    className={
                      userProfile?.is_online ? "badge-online" : "badge-offline"
                    }
                  >
                    {userProfile?.is_online === true
                      ? "Şu an çevrimiçi"
                      : userProfile?.is_online === false
                      ? "Çevrimdışı"
                      : "Çevrimiçi durumu: Erişilemez"}
                  </span>
                </div>
              </div>
              <button onClick={() => setSelectedUser(null)}>Kapat</button>
            </div>

            <p className="muted">
              Profil Erişimi:{" "}
              {selectedUser.is_closed
                ? "Kapalı Profil (yalnızca açık meta veriler erişilebilir)"
                : "Açık Profil"}
            </p>
            
            <div
            style={{
              display: "flex",
              justifyContent: "space-between",
              alignItems: "center",
              marginBottom: "0.5rem",
            }}
          >
            <label
              style={{
                display: "inline-flex",
                alignItems: "center",
                gap: "0.4rem",
                fontSize: "0.85rem",
                cursor: "pointer",
              }}
            >
              <input
                type="checkbox"
                checked={showEmptyFields}
                onChange={(e) => setShowEmptyFields(e.target.checked)}
              />
              Erişilemeyen / boş alanları göster ({showEmptyFields ? "Açık" : "Kapalı"})
            </label>
          </div>

            <div className="profile-grid">
              <ProfileFieldRow label="Domain" value={userProfile?.domain} showEmpty={showEmptyFields} />
              <ProfileFieldRow label="Cinsiyet" value={userProfile?.sex} showEmpty={showEmptyFields} />
              <ProfileFieldRow label="Takma Ad" value={userProfile?.nickname} showEmpty={showEmptyFields} />
              <ProfileFieldRow label="Screen Name" value={userProfile?.screen_name} showEmpty={showEmptyFields} />
              <ProfileFieldRow label="Hakkında" value={userProfile?.about} showEmpty={showEmptyFields} customRender={hasMeaningfulValue(userProfile?.about) ? (<ExpandableText text={fmtFieldText(userProfile?.about, "")} limit={140} />) : showEmptyFields ? ("") : null}/>
              <ProfileFieldRow label="Ülke" value={userProfile?.country} showEmpty={showEmptyFields} />
              <ProfileFieldRow label="Şehir" value={userProfile?.city} showEmpty={showEmptyFields} />
              <ProfileFieldRow label="Memleket" value={userProfile?.home_town} showEmpty={showEmptyFields} />
              <ProfileFieldRow label="Doğum Tarihi" value={userProfile?.bdate} showEmpty={showEmptyFields} />
              <ProfileFieldRow label="İş / Eğitim" value={userProfile?.occupation} showEmpty={showEmptyFields} />
              <ProfileFieldRow label="İş / Eğitim Tipi" value={userProfile?.occupation_type} showEmpty={showEmptyFields} />
              <ProfileFieldRow label="Kariyer" value={userProfile?.career} showEmpty={showEmptyFields} />
              <ProfileFieldRow label="Kızlık Soyadı" value={userProfile?.maiden_name} showEmpty={showEmptyFields} />
              <ProfileFieldRow label="Durum" value={userProfile?.status}showEmpty={showEmptyFields}customRender={hasMeaningfulValue(userProfile?.status) ? (<ExpandableText text={fmtFieldText(userProfile?.status, "")} limit={140} />) : showEmptyFields ? ("") : null}/>
              <ProfileFieldRow label="İlişki Durumu" value={userProfile?.relation} showEmpty={showEmptyFields} />
              
              <ProfileFieldRow
  label="Eş / Partner"
  value={userProfile?.relation_partner}
  showEmpty={showEmptyFields}
  customRender={
    hasMeaningfulValue(userProfile?.relation_partner)
      ? renderRelationPartner(userProfile?.relation_partner)
      : showEmptyFields
      ? ""
      : null
  }
/>
<ProfileFieldRow
  label="Yakınlar"
  value={userProfile?.relatives}
  showEmpty={showEmptyFields}
  customRender={
    hasMeaningfulValue(userProfile?.relatives)
      ? renderRelatives(userProfile?.relatives)
      : showEmptyFields
      ? ""
      : null
  }
/>
              <ProfileFieldRow label="İletişim" value={userProfile?.contacts} showEmpty={showEmptyFields} />
              <ProfileFieldRow label="Bağlantılar" value={userProfile?.connections} showEmpty={showEmptyFields} />
              <ProfileFieldRow label="Askerlik" value={userProfile?.military} showEmpty={showEmptyFields} />
              <ProfileFieldRow label="Üniversiteler" value={userProfile?.universities} showEmpty={showEmptyFields} />
              <ProfileFieldRow label="Okullar" value={userProfile?.schools} showEmpty={showEmptyFields} />
              <ProfileFieldRow label="Eğitim" value={userProfile?.education} showEmpty={showEmptyFields} />
              <ProfileFieldRow label="Diller" value={userProfile?.languages} showEmpty={showEmptyFields} />
              <ProfileFieldRow label="Kişisel Bilgiler" value={userProfile?.personal} showEmpty={showEmptyFields} />
              <ProfileFieldRow label="Saat Dilimi" value={userProfile?.timezone} showEmpty={showEmptyFields} />
              <ProfileFieldRow label="İlgi Alanları" value={userProfile?.interests} showEmpty={showEmptyFields} />
              <ProfileFieldRow label="Aktiviteler" value={userProfile?.activities} showEmpty={showEmptyFields} />
              <ProfileFieldRow label="Kitaplar" value={userProfile?.books} showEmpty={showEmptyFields} />
              <ProfileFieldRow label="TV" value={userProfile?.tv} showEmpty={showEmptyFields} />
              <ProfileFieldRow label="Oyunlar" value={userProfile?.games} showEmpty={showEmptyFields} />
              <ProfileFieldRow label="Filmler" value={userProfile?.movies} showEmpty={showEmptyFields} />
              <ProfileFieldRow label="Müzik" value={userProfile?.music} showEmpty={showEmptyFields} />
              <ProfileFieldRow label="Alıntılar" value={userProfile?.quotes} showEmpty={showEmptyFields} customRender={hasMeaningfulValue(userProfile?.about) ? (<ExpandableText text={fmtFieldText(userProfile?.about, "")} limit={140} />) : showEmptyFields ? ("") : null}/>              
              <ProfileFieldRow label="Dışa Aktarımlar" value={userProfile?.exports} showEmpty={showEmptyFields} />
              <ProfileFieldRow label="Ortak Bağlantı Sayısı" value={userProfile?.common_count} showEmpty={showEmptyFields} />
              <ProfileFieldRow label="Arkadaşlık Durumu" value={userProfile?.friend_status} showEmpty={showEmptyFields} />
              <ProfileFieldRow label="Telefon Bilgisi" value={userProfile?.has_mobile} showEmpty={showEmptyFields} />
              <ProfileFieldRow label="Duvara Yazma İzni" value={userProfile?.can_post} showEmpty={showEmptyFields} />
              <ProfileFieldRow label="Tüm Gönderileri Görme" value={userProfile?.can_see_all_posts} showEmpty={showEmptyFields} />
              <ProfileFieldRow label="Özel Mesaj İzni" value={userProfile?.can_write_private_message} showEmpty={showEmptyFields} />
              <ProfileFieldRow label="Arkadaşlık İsteği İzni" value={userProfile?.can_send_friend_request} showEmpty={showEmptyFields} />
              <ProfileFieldRow label="Gruba Davet İzni" value={userProfile?.can_be_invited_group} showEmpty={showEmptyFields} />
              <ProfileFieldRow label="Ses/Müzik Görme İzni" value={userProfile?.can_see_audio} showEmpty={showEmptyFields} />
              <ProfileFieldRow label="Akıştan Gizli" value={userProfile?.is_hidden_from_feed} showEmpty={showEmptyFields} />
              <ProfileFieldRow label="Favori Durumu" value={userProfile?.is_favorite} showEmpty={showEmptyFields} />
              <ProfileFieldRow label="Arkadaşlık Bağlantısı" value={userProfile?.is_friend} showEmpty={showEmptyFields} />
              <ProfileFieldRow label="Fotoğraf ID" value={userProfile?.photo_id} showEmpty={showEmptyFields} />
              <ProfileFieldRow label="Fotoğraf Var mı" value={userProfile?.has_photo} showEmpty={showEmptyFields} />
              <ProfileFieldRow label="Kapalı Profile Erişim" value={userProfile?.can_access_closed} showEmpty={showEmptyFields} />
              <ProfileFieldRow label="Hesap Durumu (Deactivated)" value={userProfile?.deactivated} showEmpty={showEmptyFields} />
              <ProfileFieldRow label="Kırpılmış Fotoğraf Verisi" value={userProfile?.crop_photo} showEmpty={showEmptyFields} />
              <ProfileFieldRow label="Kaydedilen Gönderi Sayısı"value={getSourcePostCount(selectedUser)}showEmpty={true}customRender={fmtNumber(getSourcePostCount(selectedUser), "0")}/>

              <ProfileFieldRow
                  label="Takipçi Sayısı"
                  value={userProfile?.followers_count}
                  showEmpty={showEmptyFields}
                  customRender={
                    userProfile?.followers_count !== undefined && userProfile?.followers_count !== null
                      ? fmtNumber(userProfile.followers_count, "0")
                      : showEmptyFields
                      ? ""
                      : null
                  }
                />
                <ProfileFieldRow
                  label="Son Görülme"
                  value={userProfile?.last_seen}
                  showEmpty={showEmptyFields}
                  customRender={
                    userProfile?.last_seen !== undefined && userProfile?.last_seen !== null
                      ? fmtDate(userProfile.last_seen)
                      : showEmptyFields
                      ? ""
                      : null
                  }
                />
              <div>
                <strong>Web Sitesi:</strong>{" "}
                {fmtFieldText(userProfile?.site, "Web sitesi: Erişilemez / Yok")}
              </div>

              {/* Ek Veriler */}
              <div
                style={{
                  marginTop: "0.75rem",
                  borderTop: "1px solid var(--border)",
                  paddingTop: "0.75rem",
                }}
              >
                <strong>Ek Veri Erişimi (Son Tarama):</strong>

                {!userExtras ? (
                  <div className="muted">
                    Ek veriler henüz çekilmemiş veya erişilemez (Önce "Aktif Kişileri Topla" ile tarayın).
                  </div>
                ) : (
                  <>
                    <div>
                      <strong>Takipçiler:</strong> {renderExtraStatus(userExtras.followers)}
                    </div>
                    <div>
                      <strong>Fotoğraflar:</strong> {renderExtraStatus(userExtras.photos)}
                    </div>
                    <div>
                      <strong>Videolar:</strong> {renderExtraStatus(userExtras.videos)}
                    </div>
                    <div>
                      <strong>Abonelikler:</strong>{" "}
                      {!userExtras.subscriptions
                        ? "Erişilemez / Veri yok"
                        : userExtras.subscriptions.error
                        ? `Hata: ${userExtras.subscriptions.error}`
                        : userExtras.subscriptions.accessible === false
                        ? "Erişime kapalı"
                        : `Erişilebilir (${fmtNumber(userExtras.subscriptions.groups_total, "0")} topluluk · ${fmtNumber(userExtras.subscriptions.users_total, "0")} kişi)`}
                    </div>

                    {/* Aranabilir ve Sayfalı Takipçiler Listesi */}
                    <div style={{ marginTop: "0.6rem" }}>
                      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: "0.5rem", flexWrap: "wrap" }}>
                        <strong>Takipçiler Listesi ({dbFollowersTotal} kayıt):</strong>
                        <label style={{ fontSize: "0.82rem", display: "inline-flex", alignItems: "center", gap: "0.3rem" }}>
                          <input
                            type="checkbox"
                            checked={onlyUnfollowed}
                            onChange={(e) => {
                              setOnlyUnfollowed(e.target.checked);
                              setFollowerPage(1);
                            }}
                          />
                          Sadece takibi bırakanlar
                        </label>
                      </div>

                      <div style={{ marginTop: "0.35rem", marginBottom: "0.4rem" }}>
                        <input
                          type="search"
                          placeholder="Veritabanındaki takipçilerde isim veya link ara..."
                          value={followerSearch}
                          onChange={(e) => {
                            setFollowerSearch(e.target.value);
                            setFollowerPage(1);
                          }}
                          style={{
                            width: "100%",
                            padding: "0.4rem 0.6rem",
                            border: "1px solid var(--border-input)",
                            borderRadius: "6px",
                            background: "var(--surface)",
                            color: "var(--text)",
                            fontSize: "0.85rem",
                          }}
                        />
                      </div>

                      {dbFollowers.length > 0 ? (
                        <>
                          <div
                            style={{
                              maxHeight: 200,
                              overflowY: "auto",
                              display: "flex",
                              flexWrap: "wrap",
                              gap: "0.4rem",
                              padding: "0.4rem",
                              border: "1px solid var(--border)",
                              borderRadius: "6px",
                            }}
                          >
                            {dbFollowers.map((f) => {
                              const fName = f.name || `id${f.id}`;
                              const avatar = f.photo || f.photo_url;
                              const isUnfollowed = f.is_following === false;
                              return (
                                <div
                                  key={f.id}
                                  style={{
                                    display: "inline-flex",
                                    alignItems: "center",
                                    gap: "0.35rem",
                                    padding: "0.25rem 0.5rem",
                                    border: "1px solid var(--border)",
                                    borderRadius: "5px",
                                    fontSize: "0.82rem",
                                    opacity: isUnfollowed ? 0.75 : 1,
                                  }}
                                >
                                  {avatar && (
                                    <img
                                      src={avatar}
                                      alt={fName}
                                      style={{ width: 18, height: 18, borderRadius: "50%", objectFit: "cover" }}
                                    />
                                  )}
                                  <a href={f.url} target="_blank" rel="noopener noreferrer">
                                    {fName}
                                  </a>
                                  {isUnfollowed && (
                                    <span className="muted">
                                      (Takibi bıraktı: {fmtDate(f.unfollowed_at)})
                                    </span>
                                  )}
                                </div>
                              );
                            })}
                          </div>

                          {dbFollowersTotalPages > 1 && (
                            <div
                              style={{
                                display: "flex",
                                justifyContent: "space-between",
                                alignItems: "center",
                                marginTop: "0.4rem",
                                fontSize: "0.82rem",
                              }}
                            >
                              <button
                                type="button"
                                disabled={followerPage <= 1}
                                onClick={() => setFollowerPage((p) => Math.max(1, p - 1))}
                              >
                                Önceki
                              </button>
                              <span className="muted">
                                Sayfa {followerPage} / {dbFollowersTotalPages}
                              </span>
                              <button
                                type="button"
                                disabled={followerPage >= dbFollowersTotalPages}
                                onClick={() =>
                                  setFollowerPage((p) => Math.min(dbFollowersTotalPages, p + 1))
                                }
                              >
                                Sonraki
                              </button>
                            </div>
                          )}
                        </>
                      ) : (
                        <div className="muted">Kayıtlı takipçi bulunamadı.</div>
                      )}
                    </div>

                    {/* Fotoğraflar */}
                    <div style={{ marginTop: "0.6rem" }}>
                      <strong>Fotoğraflar ({photoEntries.length} kayıt gösteriliyor):</strong>
                      {photoEntries.length > 0 ? (
                        <div
                          style={{
                            display: "flex",
                            gap: "0.5rem",
                            flexWrap: "wrap",
                            marginTop: "0.35rem",
                          }}
                        >
                          {photoEntries.map((ph, idx) => (
                            <a
                              key={`${ph.id}-${idx}`}
                              href={ph.link}
                              target="_blank"
                              rel="noopener noreferrer"
                              title={ph.text || ph.link}
                            >
                              <img
                                src={ph.url}
                                alt={ph.text || "Profil fotoğrafı"}
                                style={{
                                  width: 72,
                                  height: 72,
                                  objectFit: "cover",
                                  borderRadius: 6,
                                  border: "1px solid var(--border)",
                                }}
                              />
                            </a>
                          ))}
                        </div>
                      ) : (
                        <div className="muted">
                          {userExtras.photos?.error
                            ? `Hata: ${userExtras.photos.error}`
                            : "Fotoğraf bulunamadı veya erişilemez"}
                        </div>
                      )}
                    </div>

                    {/* Videolar */}
                    <div style={{ marginTop: "0.6rem" }}>
                      <strong>Videolar ({videoEntries.length} kayıt gösteriliyor):</strong>
                      {videoEntries.length > 0 ? (
                        <ul style={{ margin: "0.25rem 0", paddingLeft: "1.2rem" }}>
                          {videoEntries.map((v, idx) => (
                            <li key={`${v.id}-${idx}`}>
                              <a href={v.link} target="_blank" rel="noopener noreferrer">
                                {v.title}
                              </a>
                              {v.views !== undefined && v.views !== null && (
                                <span className="muted">
                                  {" "}
                                  ({fmtNumber(v.views, "0")} görüntülenme)
                                </span>
                              )}
                            </li>
                          ))}
                        </ul>
                      ) : (
                        <div className="muted">
                          {userExtras.videos?.error
                            ? `Hata: ${userExtras.videos.error}`
                            : "Video bulunamadı veya erişilemez"}
                        </div>
                      )}
                    </div>

                    {/* Takip Edilen Topluluklar */}
                    <div style={{ marginTop: "0.6rem" }}>
                      <div
                        style={{
                          display: "flex",
                          justifyContent: "space-between",
                          alignItems: "center",
                          gap: "0.5rem",
                          flexWrap: "wrap",
                        }}
                      >
                        <strong>
                          Takip Edilen Topluluklar ({userExtras.subscriptions?.groups_total ?? subGroupEntries.length}):
                        </strong>
                        {subGroupEntries.length > 10 && (
                          <button
                            type="button"
                            onClick={() => setShowAllSubGroups((v) => !v)}
                            style={{ fontSize: "0.8rem", padding: "0.2rem 0.5rem" }}
                          >
                            {showAllSubGroups
                              ? "Daralt (İlk 10)"
                              : `Tümünü Göster (${subGroupEntries.length})`}
                          </button>
                        )}
                      </div>

                      {subGroupEntries.length > 0 ? (
                        <div style={{ marginTop: "0.25rem" }}>
                          {(showAllSubGroups ? subGroupEntries : subGroupEntries.slice(0, 10)).map(
                            (g, i, arr) => (
                              <span key={`${g.id}-${i}`}>
                                {i > 0 ? ", " : ""}
                                <a href={g.url} target="_blank" rel="noopener noreferrer">
                                  {g.name}
                                </a>
                                {g.members_count != null && (
                                  <span className="muted"> ({fmtNumber(g.members_count)})</span>
                                )}
                                {!showAllSubGroups &&
                                  i === arr.length - 1 &&
                                  subGroupEntries.length > 10 && <span className="muted">…</span>}
                              </span>
                            )
                          )}
                        </div>
                      ) : (
                        <div className="muted">Takip edilen topluluk yok veya erişilemez</div>
                      )}
                    </div>
                  </>
                )}
              </div>

              <div className="muted" style={{ marginTop: "0.5rem" }}>
                <strong>Erişilebilen Profil Alanları:</strong>{" "}
                {fmtFieldText(
                  userProfile?.accessible_fields,
                  "Erişilebilen alan listesi mevcut değil"
                )}
              </div>
            </div>

            <div style={{ marginTop: "0.75rem" }}>
              <a href={selectedUser.url} target="_blank" rel="noopener noreferrer">
                VK Profilini Aç ↗
              </a>
            </div>
          </div>
        </div>
      )}
      </>
      )}
    </div>
  );
}