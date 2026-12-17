import { useState, useEffect, useCallback, useRef, useMemo } from 'react';
import { useSearchParams } from 'react-router-dom';
import {
  FileSpreadsheet,
  FileText,
  Download,
  Search,
  RefreshCw,
  ChevronLeft,
  ChevronRight,
  ChevronsLeft,
  ChevronsRight,
  Table2,
  Eye,
  X,
  CheckCircle2,
  AlertTriangle,
  ExternalLink,
  Layers,
  HardDrive,
  ArrowRightLeft,
  Loader2,
  Columns,
} from 'lucide-react';
import toast from 'react-hot-toast';
import api from '../api/client';
import useUploadStore from '../store/uploadStore';

const TABLE_ORDER = ['DEMO', 'DRUG', 'REAC', 'OUTC', 'INDI', 'THER', 'RPSR'];

const TABLE_ACCENTS = {
  DEMO: 'from-pulse-600/30 to-pulse-500/10 border-pulse-500/40 text-pulse-300',
  DRUG: 'from-cyan-600/30 to-cyan-500/10 border-cyan-500/40 text-neon-cyan',
  REAC: 'from-rose-600/30 to-rose-500/10 border-rose-500/40 text-rose-300',
  OUTC: 'from-amber-600/30 to-amber-500/10 border-amber-500/40 text-neon-amber',
  INDI: 'from-emerald-600/30 to-emerald-500/10 border-emerald-500/40 text-neon-green',
  THER: 'from-purple-600/30 to-purple-500/10 border-purple-500/40 text-neon-purple',
  RPSR: 'from-sky-600/30 to-sky-500/10 border-sky-500/40 text-sky-300',
};

const STATUS_BADGE = {
  active_in_pg: {
    label: 'Active in Cleaned PostgreSQL',
    cls: 'bg-neon-green/15 text-neon-green border-neon-green/40',
    icon: CheckCircle2,
  },
  superseded_in_pg: {
    label: 'Superseded Follow-Up Removed',
    cls: 'bg-neon-amber/15 text-neon-amber border-neon-amber/40',
    icon: AlertTriangle,
  },
  excluded_by_cleaning: {
    label: 'Filtered Out During 13-Step Cleaning',
    cls: 'bg-rose-500/15 text-rose-300 border-rose-500/40',
    icon: AlertTriangle,
  },
  invalid_id: {
    label: 'Invalid Primary ID',
    cls: 'bg-gray-500/15 text-gray-300 border-gray-500/40',
    icon: AlertTriangle,
  },
};

function fmtNum(n) {
  if (n === null || n === undefined || Number.isNaN(Number(n))) return '—';
  return Number(n).toLocaleString();
}

function fmtBytes(bytes) {
  const b = Number(bytes || 0);
  if (!b) return '0 B';
  if (b >= 1024 * 1024 * 1024) return `${(b / (1024 * 1024 * 1024)).toFixed(2)} GB`;
  if (b >= 1024 * 1024) return `${(b / (1024 * 1024)).toFixed(1)} MB`;
  if (b >= 1024) return `${(b / 1024).toFixed(1)} KB`;
  return `${b} B`;
}

export default function RawFiles() {
  const [searchParams, setSearchParams] = useSearchParams();
  const { selectedYear: globalYear, selectedQuarter: globalQuarter } = useUploadStore();

  // Catalog state
  const [catalogLoading, setCatalogLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [years, setYears] = useState([]);
  const [quarters, setQuarters] = useState([]);
  const [catalogMeta, setCatalogMeta] = useState({ total_quarters: 0, total_size_mb: 0, quarter_range: '' });

  // Selection state (supports 'ALL', 'YYYY_ALL', and 'YYYYQN')
  const [selectedYear, setSelectedYear] = useState(() => {
    const qUrl = (searchParams.get('quarter') || '').toUpperCase();
    if (qUrl === 'ALL') return 'ALL';
    if (/^\d{4}(_ALL|Q[1-4])$/.test(qUrl)) return qUrl.slice(0, 4);
    return globalYear && globalYear !== 'ALL' ? String(globalYear) : 'ALL';
  });
  const [selectedQuarter, setSelectedQuarter] = useState(() => {
    const qUrl = (searchParams.get('quarter') || '').toUpperCase();
    if (qUrl === 'ALL' || /^\d{4}(_ALL|Q[1-4])$/.test(qUrl)) return qUrl;
    if (!globalYear || globalYear === 'ALL') return 'ALL';
    if (!globalQuarter || globalQuarter === 'ALL') return `${globalYear}_ALL`;
    return globalQuarter;
  });
  const [selectedTable, setSelectedTable] = useState(() => {
    const tUrl = (searchParams.get('table') || 'DEMO').toUpperCase();
    return TABLE_ORDER.includes(tUrl) ? tUrl : 'DEMO';
  });
  const [dataSource, setDataSource] = useState(() =>
    searchParams.get('source') === 'clean' ? 'clean' : 'raw'
  );
  const [paper, setPaper] = useState(() => {
    const pUrl = (searchParams.get('paper') || 'A3').toUpperCase();
    return pUrl === 'A4' ? 'A4' : 'A3';
  });
  const [viewMode, setViewMode] = useState(() =>
    searchParams.get('view') === 'pdf' ? 'pdf' : 'table'
  );

  // Quarter summary & table pagination
  const [summary, setSummary] = useState(null);
  const [summaryLoading, setSummaryLoading] = useState(false);

  const [searchInput, setSearchInput] = useState('');
  const [activeSearch, setActiveSearch] = useState('');
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(50);
  const [jumpPageInput, setJumpPageInput] = useState('1');

  const [recordsData, setRecordsData] = useState(null);
  const [recordsLoading, setRecordsLoading] = useState(false);

  // Inline live PDF viewer
  const [pdfLimit, setPdfLimit] = useState(100);
  const [pdfBlobUrl, setPdfBlobUrl] = useState(null);
  const [pdfLoading, setPdfLoading] = useState(false);
  const [pdfError, setPdfError] = useState(null);
  const pdfBlobRef = useRef(null);

  // Quick slice download & large background A3 export job
  const [quickDownloading, setQuickDownloading] = useState(false);
  const [jobMaxRows, setJobMaxRows] = useState(10000);
  const [exportJob, setExportJob] = useState(null);
  const [jobDownloading, setJobDownloading] = useState(false);

  // Row detail + PG cleaned comparison modal
  const [inspectRow, setInspectRow] = useState(null);
  const [compareResult, setCompareResult] = useState(null);
  const [compareLoading, setCompareLoading] = useState(false);

  // Sync with top navbar global Year & Quarter filter ('ALL', 'YYYY_ALL', or 'YYYYQN')
  useEffect(() => {
    if (!globalYear || globalYear === 'ALL') {
      setSelectedYear('ALL');
      setSelectedQuarter('ALL');
      setPage(1);
      return;
    }
    if (!globalQuarter || globalQuarter === 'ALL') {
      const yrOk = quarters.length === 0 || quarters.some((q) => String(q.year) === String(globalYear));
      if (yrOk) {
        setSelectedYear(String(globalYear));
        setSelectedQuarter(`${globalYear}_ALL`);
        setPage(1);
      }
      return;
    }
    if (/^\d{4}Q[1-4]$/.test(globalQuarter)) {
      const match = quarters.find((q) => q.value === globalQuarter);
      if (match || quarters.length === 0) {
        setSelectedYear(globalQuarter.slice(0, 4));
        setSelectedQuarter(globalQuarter);
        setPage(1);
      }
    }
  }, [globalYear, globalQuarter, quarters]);

  // Revoke PDF blob URL cleanly on change/unmount
  useEffect(() => {
    return () => {
      if (pdfBlobRef.current) {
        URL.revokeObjectURL(pdfBlobRef.current);
        pdfBlobRef.current = null;
      }
    };
  }, []);

  // Load dynamic catalog (2021-2025 + uploaded 2026+)
  const loadCatalog = useCallback(async (forceRefresh = false) => {
    if (forceRefresh) setRefreshing(true);
    else setCatalogLoading(true);
    try {
      const res = forceRefresh
        ? await api.post('/raw-files/refresh')
        : await api.get('/raw-files/quarters');
      const yrs = res.data?.years || [];
      const qtrs = res.data?.quarters || [];
      setYears(yrs);
      setQuarters(qtrs);
      setCatalogMeta({
        total_quarters: res.data?.total_quarters ?? qtrs.length,
        total_size_mb: res.data?.total_size_mb ?? 0,
        quarter_range: res.data?.quarter_range ?? '',
      });

      if (qtrs.length > 0 && selectedQuarter !== 'ALL') {
        if (/^\d{4}_ALL$/.test(selectedQuarter)) {
          const yr = selectedQuarter.slice(0, 4);
          if (!qtrs.some((q) => String(q.year) === yr)) {
            setSelectedYear('ALL');
            setSelectedQuarter('ALL');
          }
        } else {
          const exists = qtrs.some((q) => q.value === selectedQuarter);
          if (!exists) {
            setSelectedYear('ALL');
            setSelectedQuarter('ALL');
          } else {
            const matched = qtrs.find((q) => q.value === selectedQuarter);
            if (matched) setSelectedYear(String(matched.year));
          }
        }
      }
      if (forceRefresh) {
        toast.success(`Scanned raw archive: ${qtrs.length} quarters ready`);
      }
    } catch (err) {
      toast.error(err?.response?.data?.detail || 'Failed to discover raw FAERS files');
    } finally {
      setCatalogLoading(false);
      setRefreshing(false);
    }
  }, [selectedQuarter]);

  useEffect(() => {
    loadCatalog(false);
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  // Filtered quarters for selected Year (or all quarters when 'ALL' selected)
  const yearQuarters = useMemo(() => {
    if (selectedYear === 'ALL') return quarters;
    const filtered = quarters.filter((q) => String(q.year) === String(selectedYear));
    return filtered.length > 0 ? filtered : quarters;
  }, [quarters, selectedYear]);

  // Load 7-table summary & PG comparison whenever quarter changes
  useEffect(() => {
    if (!selectedQuarter) return;
    let cancelled = false;
    setSummaryLoading(true);
    api
      .get('/raw-files/summary', { params: { quarter: selectedQuarter } })
      .then((res) => {
        if (!cancelled) {
          setSummary(res.data);
          const avail = (res.data?.tables || []).map((t) => t.table);
          if (avail.length > 0 && !avail.includes(selectedTable)) {
            setSelectedTable(avail[0]);
          }
        }
      })
      .catch((err) => {
        if (!cancelled) {
          setSummary(null);
          toast.error(err?.response?.data?.detail || `Failed loading raw summary for ${selectedQuarter}`);
        }
      })
      .finally(() => {
        if (!cancelled) setSummaryLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [selectedQuarter]); // eslint-disable-line react-hooks/exhaustive-deps

  // Load paginated raw OR individual cleaned rows for structured table view
  const fetchRecords = useCallback(async () => {
    if (!selectedQuarter || !selectedTable) return;
    setRecordsLoading(true);
    try {
      const res = await api.get('/raw-files/records', {
        params: {
          quarter: selectedQuarter,
          table: selectedTable,
          source: dataSource,
          search: activeSearch || undefined,
          page,
          page_size: pageSize,
        },
      });
      setRecordsData(res.data);
      setJumpPageInput(String(page));
    } catch (err) {
      toast.error(err?.response?.data?.detail || `Failed loading ${dataSource} records`);
    } finally {
      setRecordsLoading(false);
    }
  }, [selectedQuarter, selectedTable, dataSource, activeSearch, page, pageSize]);

  useEffect(() => {
    fetchRecords();
  }, [fetchRecords]);

  // Load inline structured A3/A4 PDF right inside dashboard iframe when in PDF view
  const loadInlinePdf = useCallback(async () => {
    if (!selectedQuarter || !selectedTable || viewMode !== 'pdf') return;
    setPdfLoading(true);
    setPdfError(null);
    try {
      const offset = Math.max(0, (page - 1) * pageSize);
      const res = await api.get('/raw-files/export-pdf-view', {
        params: {
          quarter: selectedQuarter,
          table: selectedTable,
          source: dataSource,
          paper,
          search: activeSearch || undefined,
          limit: pdfLimit,
          offset,
          inline: true,
        },
        responseType: 'blob',
        timeout: 180000,
      });
      const blob = new Blob([res.data], { type: 'application/pdf' });
      const nextUrl = URL.createObjectURL(blob);
      if (pdfBlobRef.current) URL.revokeObjectURL(pdfBlobRef.current);
      pdfBlobRef.current = nextUrl;
      setPdfBlobUrl(nextUrl);
    } catch (err) {
      setPdfError(err?.response?.data?.detail || 'Failed rendering live A3 PDF preview');
    } finally {
      setPdfLoading(false);
    }
  }, [selectedQuarter, selectedTable, dataSource, paper, activeSearch, page, pageSize, pdfLimit, viewMode]);

  useEffect(() => {
    if (viewMode === 'pdf') {
      loadInlinePdf();
    }
  }, [viewMode, loadInlinePdf]);

  // Poll background large PDF export job
  useEffect(() => {
    if (!exportJob || exportJob.status !== 'running') return undefined;
    const timer = setInterval(async () => {
      try {
        const res = await api.get(`/raw-files/export-jobs/${exportJob.job_id}`);
        setExportJob(res.data);
        if (res.data?.status === 'completed') {
          toast.success(res.data.message || `${dataSource === 'clean' ? 'Clean' : 'Raw'} A3 PDF export ready!`);
        } else if (res.data?.status === 'failed') {
          toast.error(res.data.error || 'A3 PDF export failed');
        }
      } catch {
        // Ignore transient poll errors
      }
    }, 1000);
    return () => clearInterval(timer);
  }, [exportJob?.job_id, exportJob?.status]); // eslint-disable-line react-hooks/exhaustive-deps

  const handleYearChange = (yr) => {
    setSelectedYear(yr);
    const nextQ = yr === 'ALL' ? 'ALL' : `${yr}_ALL`;
    setSelectedQuarter(nextQ);
    setPage(1);
    setSearchParams({ quarter: nextQ, table: selectedTable, source: dataSource, view: viewMode }, { replace: true });
  };

  const handleQuarterChange = (qVal) => {
    setSelectedQuarter(qVal);
    if (/^\d{4}Q[1-4]$/.test(qVal) && selectedYear !== 'ALL') {
      setSelectedYear(qVal.slice(0, 4));
    }
    setPage(1);
    setSearchParams({ quarter: qVal, table: selectedTable, source: dataSource, view: viewMode }, { replace: true });
  };

  const handleTableSelect = (tbl, nextSource = dataSource, nextView = viewMode) => {
    setSelectedTable(tbl);
    setDataSource(nextSource);
    setViewMode(nextView);
    setPage(1);
    setSearchParams({ quarter: selectedQuarter, table: tbl, source: nextSource, view: nextView }, { replace: true });
  };

  const handleSearchSubmit = (e) => {
    e.preventDefault();
    setPage(1);
    setActiveSearch(searchInput.trim());
  };

  const handleClearSearch = () => {
    setSearchInput('');
    setActiveSearch('');
    setPage(1);
  };

  const handleJumpPage = (e) => {
    e.preventDefault();
    const target = parseInt(jumpPageInput, 10);
    const totalPages = recordsData?.total_pages || 1;
    if (!Number.isNaN(target) && target >= 1 && target <= totalPages) {
      setPage(target);
    } else {
      setJumpPageInput(String(page));
    }
  };

  const handleQuickPdfDownload = async (overrideTable = null, overrideSource = null) => {
    const tblTarget = overrideTable || selectedTable;
    const srcTarget = overrideSource || dataSource;
    setQuickDownloading(true);
    try {
      const sameSlice = tblTarget === selectedTable && srcTarget === dataSource;
      const offset = sameSlice ? Math.max(0, (page - 1) * pageSize) : 0;
      const count = sameSlice && viewMode === 'pdf' ? pdfLimit : Math.max(pageSize, 100);
      const res = await api.get('/raw-files/export-pdf-view', {
        params: {
          quarter: selectedQuarter,
          table: tblTarget,
          source: srcTarget,
          paper,
          search: sameSlice ? (activeSearch || undefined) : undefined,
          limit: count,
          offset,
          inline: false,
        },
        responseType: 'blob',
        timeout: 180000,
      });
      const prefix = srcTarget === 'clean' ? 'Clean' : 'Raw';
      const blob = new Blob([res.data], { type: 'application/pdf' });
      const url = URL.createObjectURL(blob);
      const link = document.createElement('a');
      link.href = url;
      link.download = `FAERS_${prefix}_${selectedQuarter}_${tblTarget}_${paper}_Rows_${offset + 1}_to_${offset + count}.pdf`;
      document.body.appendChild(link);
      link.click();
      link.remove();
      setTimeout(() => URL.revokeObjectURL(url), 3000);
      toast.success(`Downloaded ${paper} Landscape ${prefix} ${tblTarget} PDF`);
    } catch (err) {
      toast.error(err?.response?.data?.detail || 'Failed downloading PDF');
    } finally {
      setQuickDownloading(false);
    }
  };

  const handleStartExportJob = async () => {
    try {
      const startRow = Math.max(0, (page - 1) * pageSize);
      const res = await api.post('/raw-files/export-jobs', {
        quarter: selectedQuarter,
        table: selectedTable,
        source: dataSource,
        paper,
        search: activeSearch || null,
        start_row: startRow,
        max_rows: jobMaxRows,
      });
      setExportJob(res.data);
      const label = dataSource === 'clean' ? 'cleaned' : 'raw';
      toast.success(`Started ${paper} export (${fmtNum(jobMaxRows)} ${label} ${selectedTable} rows)`);
    } catch (err) {
      toast.error(err?.response?.data?.detail || 'Failed to start export job');
    }
  };

  const handleDownloadJobFile = async () => {
    if (!exportJob?.job_id) return;
    setJobDownloading(true);
    try {
      const res = await api.get(`/raw-files/export-jobs/${exportJob.job_id}/download`, {
        responseType: 'blob',
        timeout: 180000,
      });
      const filename = exportJob.download_name || `FAERS_Raw_${selectedQuarter}_${selectedTable}_${paper}.pdf`;
      const url = URL.createObjectURL(res.data);
      const a = document.createElement('a');
      a.href = url;
      a.download = filename;
      document.body.appendChild(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(url), 4000);
      toast.success(`Downloaded ${filename}`);
    } catch (err) {
      toast.error(err?.response?.data?.detail || 'Failed downloading export file');
    } finally {
      setJobDownloading(false);
    }
  };

  const handleInspectRow = async (row) => {
    setInspectRow(row);
    setCompareResult(null);
    const pid = row?.primaryid;
    if (!pid) return;
    setCompareLoading(true);
    try {
      const qTarget = row._source_quarter || (selectedQuarter === 'ALL' || selectedQuarter.endsWith('_ALL') ? 'ALL' : selectedQuarter);
      const res = await api.get('/raw-files/compare', {
        params: { quarter: qTarget, primaryid: String(pid) },
      });
      setCompareResult(res.data);
    } catch {
      setCompareResult({
        primaryid: String(pid),
        quarter: selectedQuarter,
        status: 'invalid_id',
        reason: 'Could not query PostgreSQL cleaned comparison for this row.',
        cleaned_record: null,
      });
    } finally {
      setCompareLoading(false);
    }
  };

  const activeTableMeta = useMemo(() => {
    return (summary?.tables || []).find((t) => t.table === selectedTable) || null;
  }, [summary, selectedTable]);

  const activeRecords =
    recordsData &&
    recordsData.table === selectedTable &&
    (recordsData.data_source || 'raw') === dataSource
      ? recordsData
      : null;

  const headers = activeRecords?.headers || (dataSource === 'raw' ? (activeTableMeta?.headers || []) : []);
  const rows = activeRecords?.rows || [];
  const totalPages = activeRecords?.total_pages || 1;
  const totalMatching =
    activeRecords?.total ??
    (dataSource === 'clean' ? (activeTableMeta?.pg_clean?.clean_active_rows ?? 0) : (activeTableMeta?.raw_rows ?? 0));
  const pgComp = summary?.pg_cleaned_comparison || null;
  const demoMeta = (summary?.tables || []).find((t) => t.table === 'DEMO') || null;
  const retainedPct =
    pgComp && demoMeta?.raw_rows > 0
      ? ((pgComp.cleaned_active_patients / demoMeta.raw_rows) * 100).toFixed(1)
      : null;

  return (
    <div className="space-y-5 animate-fade-in">
      {/* Header Banner */}
      <div className="glass-card p-5 border-pulse-500/30 bg-gradient-to-br from-surface-card via-surface-card to-pulse-950/30">
        <div className="flex flex-col xl:flex-row xl:items-center justify-between gap-4">
          <div>
            <div className="flex flex-wrap items-center gap-2.5">
              <div className="p-2 rounded-lg bg-neon-cyan/15 border border-neon-cyan/30 text-neon-cyan">
                <FileSpreadsheet className="w-5 h-5" />
              </div>
              <h1 className="text-xl sm:text-2xl font-bold text-white tracking-tight">
                Raw FAERS Files Explorer & Structured A3 PDF Archive
              </h1>
              <span
                className={`px-2.5 py-0.5 rounded-full text-[11px] font-semibold border ${
                  dataSource === 'clean'
                    ? 'bg-neon-green/15 text-neon-green border-neon-green/30'
                    : 'bg-neon-cyan/15 text-neon-cyan border-neon-cyan/30'
                }`}
              >
                {dataSource === 'clean'
                  ? 'All 7 PostgreSQL Cleaned Tables · Live Schema Sync'
                  : '0 Columns Reduced · 100% Uncleaned Original Data'}
              </span>
            </div>
            <p className="text-xs sm:text-sm text-gray-400 mt-1.5">
              Original FDA <code className="text-neon-cyan font-mono">$</code>-delimited ASCII files across all 7 tables
              (<code className="text-gray-300">DEMO·DRUG·REAC·OUTC·INDI·THER·RPSR</code>) formatted cleanly for direct visual
              inspection, inline A3 PDF viewing, and quarter-wise comparison against Cleaned Datasets.
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            {/* View Switcher */}
            <div className="inline-flex p-1 rounded-xl bg-surface-dark border border-surface-border">
              <button
                type="button"
                onClick={() => setViewMode('table')}
                className={`flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-medium transition-all ${
                  viewMode === 'table'
                    ? 'bg-pulse-600 text-white shadow-md shadow-pulse-600/30'
                    : 'text-gray-400 hover:text-white'
                }`}
              >
                <Table2 className="w-3.5 h-3.5" />
                Structured Table View
              </button>
              <button
                type="button"
                onClick={() => setViewMode('pdf')}
                className={`flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-medium transition-all ${
                  viewMode === 'pdf'
                    ? 'bg-neon-cyan/20 text-neon-cyan border border-neon-cyan/40'
                    : 'text-gray-400 hover:text-white'
                }`}
              >
                <FileText className="w-3.5 h-3.5" />
                Live {paper} PDF View
              </button>
            </div>

            {/* Paper Size Switcher */}
            <div className="inline-flex p-1 rounded-xl bg-surface-dark border border-surface-border">
              {['A3', 'A4'].map((sz) => (
                <button
                  key={sz}
                  type="button"
                  onClick={() => setPaper(sz)}
                  className={`px-2.5 py-1.5 rounded-lg text-xs font-semibold transition-all ${
                    paper === sz
                      ? 'bg-pulse-500/25 text-pulse-300 border border-pulse-500/40'
                      : 'text-gray-400 hover:text-white'
                  }`}
                  title={sz === 'A3' ? 'A3 Landscape (420x297mm) fits all 25 DEMO / 20 DRUG cols cleanly' : 'A4 Landscape'}
                >
                  {sz}
                </button>
              ))}
            </div>

            {/* Refresh Archive */}
            <button
              type="button"
              onClick={() => loadCatalog(true)}
              disabled={refreshing}
              className="btn-secondary flex items-center gap-1.5 text-xs py-2 px-3"
              title="Rescan data directory for newly uploaded 2026+ FAERS quarters"
            >
              <RefreshCw className={`w-3.5 h-3.5 ${refreshing ? 'animate-spin text-neon-cyan' : ''}`} />
              Refresh Archive
            </button>
          </div>
        </div>

        {/* Dynamic Year & Quarter Dropdown Bar */}
        <div className="mt-4 pt-4 border-t border-surface-border/70 flex flex-wrap items-center gap-3">
          <div className="flex items-center gap-2">
            <label className="text-[11px] uppercase tracking-wider text-gray-400 font-semibold">Year (Auto)</label>
            <select
              value={selectedYear}
              onChange={(e) => handleYearChange(e.target.value)}
              disabled={catalogLoading || years.length === 0}
              className="bg-surface-dark border border-surface-border rounded-lg px-3 py-1.5 text-xs text-white focus:outline-none focus:border-neon-cyan"
            >
              <option value="ALL">
                All Years ({catalogMeta.total_quarters || quarters.length} Qtrs · {fmtNum(catalogMeta.total_size_mb)} MB)
              </option>
              {years.map((y) => (
                <option key={y.year} value={String(y.year)}>
                  {y.year} ({y.quarter_count} Qtrs · {fmtNum(y.total_size_mb)} MB)
                </option>
              ))}
            </select>
          </div>

          <div className="flex items-center gap-2">
            <label className="text-[11px] uppercase tracking-wider text-gray-400 font-semibold">Quarter</label>
            <select
              value={selectedQuarter}
              onChange={(e) => handleQuarterChange(e.target.value)}
              disabled={catalogLoading || yearQuarters.length === 0}
              className="bg-surface-dark border border-surface-border rounded-lg px-3 py-1.5 text-xs text-white focus:outline-none focus:border-neon-cyan"
            >
              {selectedYear === 'ALL' ? (
                <option value="ALL">
                  All Quarters ({catalogMeta.quarter_range || 'All Years'} · {catalogMeta.total_quarters || quarters.length} Qtrs)
                </option>
              ) : (
                <option value={`${selectedYear}_ALL`}>
                  All Quarters in {selectedYear} ({yearQuarters.length} Qtrs)
                </option>
              )}
              {yearQuarters.map((q) => (
                <option key={q.value} value={q.value}>
                  {q.label || q.value} ({q.file_count}/7 files · {q.total_size_mb} MB)
                </option>
              ))}
            </select>
          </div>

          {selectedQuarter !== 'ALL' && (
            <button
              type="button"
              onClick={() => handleYearChange('ALL')}
              className="px-2.5 py-1.5 rounded-lg text-[11px] font-semibold bg-pulse-500/15 border border-pulse-500/40 text-pulse-300 hover:bg-pulse-500/25 transition-all whitespace-nowrap"
              title="Switch to All Years & All Loaded Quarters"
            >
              All Quarters ({catalogMeta.total_quarters || quarters.length}Q)
            </button>
          )}

          {/* Search Input */}
          <form onSubmit={handleSearchSubmit} className="flex-1 min-w-[240px] flex items-center gap-2">
            <div className="relative flex-1">
              <Search className="w-3.5 h-3.5 text-gray-500 absolute left-3 top-1/2 -translate-y-1/2" />
              <input
                type="text"
                value={searchInput}
                onChange={(e) => setSearchInput(e.target.value)}
                placeholder={`Filter ${dataSource === 'clean' ? 'cleaned PG' : 'uncleaned'} ${selectedTable} rows (primaryid, caseid, drug, pt...)`}
                className="w-full bg-surface-dark border border-surface-border rounded-lg pl-8 pr-8 py-1.5 text-xs text-white placeholder-gray-500 focus:outline-none focus:border-neon-cyan"
              />
              {searchInput && (
                <button
                  type="button"
                  onClick={handleClearSearch}
                  className="absolute right-2.5 top-1/2 -translate-y-1/2 text-gray-500 hover:text-white"
                >
                  <X className="w-3.5 h-3.5" />
                </button>
              )}
            </div>
            <button type="submit" className="btn-primary text-xs py-1.5 px-3">
              Search
            </button>
          </form>

          {/* Direct Download Slice A3 PDF */}
          <button
            type="button"
            onClick={() => handleQuickPdfDownload()}
            disabled={quickDownloading || !activeTableMeta}
            className={`flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-semibold border transition-all disabled:opacity-50 ${
              dataSource === 'clean'
                ? 'bg-neon-green/15 border-neon-green/40 text-neon-green hover:bg-neon-green/25'
                : 'bg-neon-cyan/15 border-neon-cyan/40 text-neon-cyan hover:bg-neon-cyan/25'
            }`}
          >
            {quickDownloading ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Download className="w-3.5 h-3.5" />}
            Download {dataSource === 'clean' ? 'Cleaned' : 'Raw'} {paper} PDF
          </button>
        </div>
      </div>

      {/* KPI & Raw vs Cleaned Comparison Strip */}
      <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-4 gap-4">
        <div className="glass-card p-4">
          <div className="flex items-center justify-between text-xs text-gray-400">
            <span>{dataSource === 'clean' ? `Selected Cleaned ${selectedTable} Rows` : `Selected Raw ${selectedTable} Rows`}</span>
            <Layers className={`w-4 h-4 ${dataSource === 'clean' ? 'text-neon-green' : 'text-neon-cyan'}`} />
          </div>
          <div className="text-2xl font-bold text-white mt-1">
            {summaryLoading
              ? '...'
              : dataSource === 'clean'
                ? fmtNum(activeTableMeta?.pg_clean?.clean_active_rows)
                : fmtNum(activeTableMeta?.raw_rows)}
          </div>
          <div className="text-[11px] text-gray-400 mt-1">
            {dataSource === 'clean' ? (
              <>
                All 7 cleaned active tables total: <span className="text-neon-green font-semibold">{fmtNum(summary?.total_clean_active_rows)}</span>
              </>
            ) : (
              <>
                All 7 raw files total: <span className="text-gray-200 font-semibold">{fmtNum(summary?.total_raw_rows)}</span>
              </>
            )}
          </div>
        </div>

        <div className="glass-card p-4">
          <div className="flex items-center justify-between text-xs text-gray-400">
            <span>{dataSource === 'clean' ? 'PostgreSQL Clean Schema' : 'Raw File Columns Exported'}</span>
            <Columns className="w-4 h-4 text-pulse-400" />
          </div>
          {dataSource === 'clean' ? (
            (() => {
              const pgCols = activeTableMeta?.pg_clean?.pg_col_count ?? headers.length;
              const rawCols = activeTableMeta?.pg_clean?.raw_col_count ?? activeTableMeta?.col_count;
              const step1Drop = activeTableMeta?.pg_clean?.step1_dropped_count ?? 0;
              const delta = activeTableMeta?.pg_clean?.col_delta ?? 0;
              const droppedList = activeTableMeta?.pg_clean?.step1_dropped_cols || [];
              return (
                <>
                  <div className="text-2xl font-bold text-white mt-1 flex flex-wrap items-baseline gap-2">
                    <span>{pgCols ? `${pgCols} / ${rawCols || pgCols} raw` : '—'}</span>
                    {step1Drop > 0 ? (
                      <span
                        className="text-xs font-medium text-neon-amber"
                        title={`Dropped in Step 1: ${droppedList.join(', ')}`}
                      >
                        -{step1Drop} sparse
                      </span>
                    ) : delta > 0 ? (
                      <span className="text-xs font-medium text-neon-green">+{delta} norm/audit</span>
                    ) : (
                      <span className="text-xs font-medium text-neon-green">All shown</span>
                    )}
                  </div>
                  <div
                    className="text-[11px] text-gray-400 mt-1 truncate"
                    title={droppedList.length ? `Step 1 dropped: ${droppedList.join(', ')}` : undefined}
                  >
                    <code className="text-neon-green">PG:{activeTableMeta?.pg_clean?.pg_table || selectedTable.toLowerCase()}</code>
                    {` · ${headers.length || pgCols}/${pgCols || headers.length} DB cols (${delta >= 0 ? `+${delta}` : delta} net vs raw)`}
                  </div>
                </>
              );
            })()
          ) : (
            <>
              <div className="text-2xl font-bold text-white mt-1 flex flex-wrap items-baseline gap-2">
                <span>{activeTableMeta ? `${headers.length || activeTableMeta.col_count} / ${activeTableMeta.col_count}` : '—'}</span>
                <span className="text-xs font-medium text-neon-green">
                  {activeTableMeta && (headers.length || activeTableMeta.col_count) === activeTableMeta.col_count
                    ? '100% Unreduced'
                    : 'Loading'}
                </span>
              </div>
              <div className="text-[11px] text-gray-400 mt-1 truncate">
                Source: <code className="text-gray-200">{activeTableMeta?.filename || '—'}</code> ({fmtBytes(activeTableMeta?.file_size_bytes)})
              </div>
            </>
          )}
        </div>

        <div className="glass-card p-4 border-neon-amber/25">
          <div className="flex items-center justify-between text-xs text-gray-400">
            <span>Raw vs Cleaned (PostgreSQL)</span>
            <ArrowRightLeft className="w-4 h-4 text-neon-amber" />
          </div>
          {pgComp ? (
            <>
              <div className="text-xl font-bold text-white mt-1">
                {fmtNum(pgComp.cleaned_active_patients)}
                <span className="text-xs font-normal text-gray-400 ml-1.5">
                  active pediatric ({retainedPct ? `${retainedPct}%` : '—'} of Raw DEMO)
                </span>
              </div>
              <div className="text-[11px] text-gray-400 mt-1">
                Superseded: <span className="text-neon-amber font-medium">{fmtNum(pgComp.superseded_removed)}</span>
                {' · '}Drug rows: <span className="text-gray-200">{fmtNum(pgComp.cleaned_drug_rows)}</span>
              </div>
            </>
          ) : (
            <div className="text-xs text-gray-400 mt-2">
              {summaryLoading ? 'Checking PostgreSQL...' : 'Quarter not yet ingested in PostgreSQL Cleaned Datasets.'}
            </div>
          )}
        </div>

        {/* Batch Background PDF Export Card */}
        <div className="glass-card p-4 border-pulse-500/25">
          <div className="flex items-center justify-between text-xs text-gray-400">
            <span>Full-Range {paper} PDF Export</span>
            <HardDrive className="w-4 h-4 text-pulse-400" />
          </div>
          <div className="flex items-center gap-2 mt-2">
            <select
              value={jobMaxRows}
              onChange={(e) => setJobMaxRows(Number(e.target.value))}
              className="flex-1 bg-surface-dark border border-surface-border rounded-lg px-2 py-1 text-xs text-white focus:outline-none focus:border-pulse-400"
            >
              <option value={2000}>2,000 rows (Single {paper})</option>
              <option value={10000}>10,000 rows (Single {paper})</option>
              <option value={25000}>25,000 rows ({paper} Vols ZIP)</option>
              <option value={40000}>40,000 rows ({paper} Vols ZIP)</option>
            </select>
            <button
              type="button"
              onClick={handleStartExportJob}
              disabled={exportJob?.status === 'running' || !activeTableMeta}
              className="btn-primary text-xs py-1 px-2.5 whitespace-nowrap"
            >
              Build {paper}
            </button>
          </div>
          {exportJob ? (
            <div className="mt-2">
              <div className="flex items-center justify-between text-[11px] text-gray-300">
                <span className="truncate">{exportJob.message}</span>
                <span>{exportJob.progress_pct}%</span>
              </div>
              <div className="w-full h-1.5 bg-surface-dark rounded-full overflow-hidden mt-1">
                <div
                  className="h-full bg-gradient-to-r from-pulse-500 to-neon-cyan transition-all duration-300"
                  style={{ width: `${exportJob.progress_pct || 0}%` }}
                />
              </div>
              {exportJob.status === 'completed' && (
                <button
                  type="button"
                  onClick={handleDownloadJobFile}
                  disabled={jobDownloading}
                  className="mt-1.5 w-full flex items-center justify-center gap-1.5 py-1 rounded bg-neon-green/15 border border-neon-green/40 text-neon-green text-[11px] font-semibold hover:bg-neon-green/25"
                >
                  {jobDownloading ? <Loader2 className="w-3 h-3 animate-spin" /> : <Download className="w-3 h-3" />}
                  Save {exportJob.download_name}
                </button>
              )}
            </div>
          ) : (
            <p className="text-[11px] text-gray-500 mt-1.5">
              Builds structured multi-page {paper} PDF starting from page {page}.
            </p>
          )}
        </div>
      </div>

      {/* 7 Original FAERS Raw File Cards + Paired Live PostgreSQL Cleaned Comparison Cards Directly Below */}
      <div className="glass-card p-3.5 space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2 pb-2 border-b border-surface-border/60">
          <div className="flex flex-wrap items-center gap-2 text-xs">
            <span className="font-semibold text-white">7 FAERS Files: Raw Uncleaned vs Cleaned PostgreSQL</span>
            <span className="px-2 py-0.5 rounded bg-pulse-500/15 text-pulse-300 border border-pulse-500/30 font-mono text-[11px]">
              {selectedQuarter === 'ALL'
                ? `ALL (${summary?.quarter_count || quarters.length} Quarters)`
                : selectedQuarter}
            </span>
          </div>
          {summary && (
            <div className="flex flex-wrap items-center gap-3 text-[11px] text-gray-300">
              <span>
                Raw Total: <strong className="text-white font-mono">{fmtNum(summary.total_raw_rows)}</strong>{' '}
                <span className="text-gray-500">({summary.total_raw_columns} cols)</span>
              </span>
              <span className="text-gray-600">→</span>
              <span>
                Cleaned Active: <strong className="text-neon-green font-mono">{fmtNum(summary.total_clean_active_rows)}</strong>{' '}
                <span className="text-gray-500">
                  ({summary.total_clean_columns || '—'} cols
                  {summary.total_raw_rows > 0
                    ? ` · ${((summary.total_clean_active_rows / summary.total_raw_rows) * 100).toFixed(1)}% kept`
                    : ''}
                  )
                </span>
              </span>
              <span>
                Superseded: <strong className="text-neon-amber font-mono">{fmtNum(summary.total_clean_superseded_rows)}</strong>
              </span>
            </div>
          )}
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-2 md:grid-cols-4 lg:grid-cols-7 gap-2.5">
          {TABLE_ORDER.map((tbl) => {
            const info = (summary?.tables || []).find((t) => t.table === tbl);
            const pgc = info?.pg_clean || null;
            const active = selectedTable === tbl;
            const accent = TABLE_ACCENTS[tbl] || TABLE_ACCENTS.DEMO;
            const pct = pgc?.retained_pct;
            return (
              <div
                key={tbl}
                className={`flex flex-col gap-1.5 p-1.5 rounded-xl border transition-all ${
                  active
                    ? 'border-pulse-500/50 bg-pulse-950/20 shadow-md shadow-pulse-600/10'
                    : 'border-surface-border/50 bg-surface-dark/30'
                }`}
              >
                {/* Top Card: RAW Uncleaned File Count */}
                <button
                  type="button"
                  disabled={!info}
                  onClick={() => handleTableSelect(tbl, 'raw')}
                  className={`text-left p-2.5 rounded-lg border transition-all ${
                    active && dataSource === 'raw'
                      ? `bg-gradient-to-br ${accent} shadow-sm ring-1 ring-neon-cyan/60`
                      : 'bg-surface-dark/70 border-surface-border hover:border-pulse-500/40 text-gray-300'
                  } ${!info ? 'opacity-40 cursor-not-allowed' : ''}`}
                >
                  <div className="flex items-center justify-between">
                    <span className="text-xs font-bold tracking-wide">{tbl} RAW</span>
                    <span className="text-[10px] font-mono px-1.5 py-0.5 rounded bg-black/30 text-gray-200">
                      {info ? `${info.col_count}c` : '—'}
                    </span>
                  </div>
                  <div className="text-sm font-bold text-white mt-1">
                    {summaryLoading && !info ? '...' : info ? `${fmtNum(info.raw_rows)} rows` : 'Missing'}
                  </div>
                  <div className="text-[10px] text-gray-400 truncate mt-0.5" title={info?.filename || tbl}>
                    {info ? `${info.filename} · ${fmtBytes(info.file_size_bytes)}` : tbl}
                  </div>
                </button>

                {/* Bottom Card: Matching CLEANED PostgreSQL Count (Click to view/download Individual Cleaned A3 PDF) */}
                <div
                  role="button"
                  tabIndex={0}
                  onClick={() => {
                    if (info && pgc?.ingested) handleTableSelect(tbl, 'clean');
                  }}
                  onKeyDown={(e) => {
                    if ((e.key === 'Enter' || e.key === ' ') && info && pgc?.ingested) {
                      e.preventDefault();
                      handleTableSelect(tbl, 'clean');
                    }
                  }}
                  className={`text-left p-2 rounded-lg border transition-all cursor-pointer ${
                    active && dataSource === 'clean'
                      ? 'bg-emerald-950/50 border-neon-green ring-1 ring-neon-green/60 shadow-sm'
                      : active
                        ? 'bg-emerald-950/30 border-neon-green/45'
                        : 'bg-surface-card/70 border-surface-border/80 hover:border-neon-green/50'
                  } ${!info || !pgc?.ingested ? 'opacity-50 cursor-not-allowed' : ''}`}
                  title={
                    pgc?.ingested
                      ? `Click to inspect Cleaned PG:${pgc.pg_table} rows or open/download its ${paper} PDF`
                      : 'Not yet ingested in PostgreSQL'
                  }
                >
                  <div className="flex items-center justify-between">
                    <span className="text-[10px] font-bold uppercase tracking-wider text-neon-green">
                      {tbl} CLEAN
                    </span>
                    <span className="text-[10px] font-mono px-1.5 py-0.5 rounded bg-neon-green/10 text-neon-green border border-neon-green/25">
                      {pgc?.pg_col_count ? `${pgc.pg_col_count}c` : 'PG'}
                    </span>
                  </div>
                  <div className="text-xs font-bold text-emerald-100 mt-1">
                    {summaryLoading
                      ? '...'
                      : pgc?.ingested
                        ? `${fmtNum(pgc.clean_active_rows)} clean`
                        : 'Not in PG'}
                  </div>
                  {pgc?.ingested ? (
                    <>
                      <div className="w-full h-1 bg-black/40 rounded-full overflow-hidden my-1">
                        <div
                          className="h-full bg-gradient-to-r from-neon-green to-neon-cyan transition-all duration-300"
                          style={{ width: `${Math.min(100, Math.max(2, Number(pct || 0)))}%` }}
                        />
                      </div>
                      <div className="text-[10px] text-gray-300 truncate">
                        <span className="text-neon-green font-semibold">{pct ?? '—'}%</span> kept · -{fmtNum(pgc.filtered_removed)}
                      </div>
                      <div className="text-[9px] text-gray-400 truncate mt-0.5">
                        Superseded: <span className="text-neon-amber">{fmtNum(pgc.superseded_rows)}</span> · {pgc.pg_table}
                      </div>
                      <div className="mt-1.5 pt-1.5 border-t border-neon-green/20 flex items-center gap-1">
                        <button
                          type="button"
                          onClick={(e) => {
                            e.stopPropagation();
                            handleTableSelect(tbl, 'clean', 'pdf');
                          }}
                          className="flex-1 inline-flex items-center justify-center gap-1 py-0.5 px-1.5 rounded bg-neon-green/15 hover:bg-neon-green/30 text-neon-green text-[9px] font-semibold transition-colors"
                          title={`View Live Cleaned ${tbl} ${paper} PDF right below`}
                        >
                          <FileText className="w-2.5 h-2.5" />
                          Live PDF
                        </button>
                        <button
                          type="button"
                          onClick={(e) => {
                            e.stopPropagation();
                            handleTableSelect(tbl, 'clean', viewMode);
                            handleQuickPdfDownload(tbl, 'clean');
                          }}
                          disabled={quickDownloading}
                          className="flex-1 inline-flex items-center justify-center gap-1 py-0.5 px-1.5 rounded bg-neon-cyan/15 hover:bg-neon-cyan/30 text-neon-cyan text-[9px] font-semibold transition-colors disabled:opacity-50"
                          title={`Download Cleaned ${tbl} ${paper} PDF directly`}
                        >
                          <Download className="w-2.5 h-2.5" />
                          PDF ↓
                        </button>
                      </div>
                    </>
                  ) : (
                    <div className="text-[10px] text-gray-500 mt-1">
                      {summaryLoading ? 'Querying PG...' : 'Pending ingestion'}
                    </div>
                  )}
                </div>
              </div>
            );
          })}
        </div>
      </div>

      {/* Main Content Area: Structured Table OR Live Inline A3/A4 PDF Viewer */}
      {viewMode === 'pdf' ? (
        <div className="glass-card p-4 space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-3 pb-3 border-b border-surface-border">
            <div>
              <h2 className="text-sm font-semibold text-white flex items-center gap-2">
                <FileText className={`w-4 h-4 ${dataSource === 'clean' ? 'text-neon-green' : 'text-neon-cyan'}`} />
                Live {paper} Landscape PDF Preview — {dataSource === 'clean' ? 'CLEANED PG' : 'RAW ASCII'} · {selectedQuarter} · {selectedTable} ({headers.length} Columns)
              </h2>
              <p className="text-xs text-gray-400 mt-0.5">
                Showing {dataSource === 'clean' ? `cleaned individual PostgreSQL (${activeTableMeta?.pg_clean?.pg_table || selectedTable.toLowerCase()})` : 'uncleaned raw'} rows {fmtNum((page - 1) * pageSize + 1)} – {fmtNum((page - 1) * pageSize + pdfLimit)} with zero dropped columns.
              </p>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <div className="inline-flex p-0.5 rounded-lg bg-surface-dark border border-surface-border text-[11px]">
                <button
                  type="button"
                  onClick={() => handleTableSelect(selectedTable, 'raw', 'pdf')}
                  className={`px-2 py-1 rounded ${dataSource === 'raw' ? 'bg-neon-cyan/20 text-neon-cyan font-semibold' : 'text-gray-400 hover:text-white'}`}
                >
                  Raw
                </button>
                <button
                  type="button"
                  onClick={() => handleTableSelect(selectedTable, 'clean', 'pdf')}
                  className={`px-2 py-1 rounded ${dataSource === 'clean' ? 'bg-neon-green/20 text-neon-green font-semibold' : 'text-gray-400 hover:text-white'}`}
                >
                  Clean PG
                </button>
              </div>
              <label className="text-xs text-gray-400">PDF Slice:</label>
              <select
                value={pdfLimit}
                onChange={(e) => setPdfLimit(Number(e.target.value))}
                className="bg-surface-dark border border-surface-border rounded-lg px-2.5 py-1 text-xs text-white"
              >
                {[50, 100, 250, 500].map((lim) => (
                  <option key={lim} value={lim}>
                    {lim} rows
                  </option>
                ))}
              </select>
              <button
                type="button"
                onClick={loadInlinePdf}
                disabled={pdfLoading}
                className="btn-secondary text-xs py-1 px-2.5 flex items-center gap-1"
              >
                <RefreshCw className={`w-3.5 h-3.5 ${pdfLoading ? 'animate-spin' : ''}`} />
                Re-render
              </button>
              {pdfBlobUrl && (
                <a
                  href={pdfBlobUrl}
                  target="_blank"
                  rel="noreferrer"
                  className="btn-secondary text-xs py-1 px-2.5 flex items-center gap-1"
                >
                  <ExternalLink className="w-3.5 h-3.5" />
                  Open Tab
                </a>
              )}
              <button
                type="button"
                onClick={() => handleQuickPdfDownload()}
                disabled={quickDownloading}
                className="btn-primary text-xs py-1 px-3 flex items-center gap-1"
              >
                <Download className="w-3.5 h-3.5" />
                Download {dataSource === 'clean' ? 'Cleaned' : 'Raw'} {paper} PDF
              </button>
            </div>
          </div>

          {pdfError && (
            <div className="p-3 rounded-lg bg-rose-500/15 border border-rose-500/40 text-xs text-rose-200">
              {pdfError}
            </div>
          )}

          <div className="relative rounded-xl overflow-hidden border border-surface-border bg-surface-dark min-h-[740px]">
            {pdfLoading && (
              <div className="absolute inset-0 z-10 flex flex-col items-center justify-center bg-surface-dark/80 backdrop-blur-sm">
                <Loader2 className="w-8 h-8 text-neon-cyan animate-spin mb-2" />
                <p className="text-xs text-gray-300">
                  Rendering structured {paper} Landscape PDF ({selectedTable} · {headers.length} columns)...
                </p>
              </div>
            )}
            {pdfBlobUrl ? (
              <iframe
                title={`Raw ${selectedQuarter} ${selectedTable} ${paper} PDF`}
                src={pdfBlobUrl}
                className="w-full h-[760px] bg-white"
              />
            ) : (
              !pdfLoading && (
                <div className="flex items-center justify-center h-[740px] text-xs text-gray-400">
                  Select a table and click Re-render to view the live A3 PDF.
                </div>
              )
            )}
          </div>
        </div>
      ) : (
        <div className="glass-card overflow-hidden">
          {/* Pagination Top Bar */}
          <div className="p-3.5 border-b border-surface-border flex flex-wrap items-center justify-between gap-3 bg-surface-dark/40">
            <div className="flex flex-wrap items-center gap-3 text-xs text-gray-300">
              <div className="inline-flex p-0.5 rounded-lg bg-surface-dark border border-surface-border text-[11px]">
                <button
                  type="button"
                  onClick={() => handleTableSelect(selectedTable, 'raw', 'table')}
                  className={`px-2.5 py-1 rounded ${dataSource === 'raw' ? 'bg-neon-cyan/20 text-neon-cyan font-semibold' : 'text-gray-400 hover:text-white'}`}
                >
                  Raw (.txt)
                </button>
                <button
                  type="button"
                  onClick={() => handleTableSelect(selectedTable, 'clean', 'table')}
                  className={`px-2.5 py-1 rounded ${dataSource === 'clean' ? 'bg-neon-green/20 text-neon-green font-semibold' : 'text-gray-400 hover:text-white'}`}
                >
                  Clean (PG)
                </button>
              </div>
              <span className="font-semibold text-white">
                {selectedQuarter} · {dataSource === 'clean' ? `PG:${activeTableMeta?.pg_clean?.pg_table || selectedTable.toLowerCase()}` : (activeTableMeta?.filename || `${selectedTable}.txt`)}
              </span>
              <span className={`px-2 py-0.5 rounded font-mono text-[11px] border ${dataSource === 'clean' ? 'bg-neon-green/15 text-neon-green border-neon-green/30' : 'bg-pulse-500/15 text-pulse-300 border-pulse-500/30'}`}>
                {headers.length} {dataSource === 'clean' ? 'PG cleaned columns' : 'original columns'}
              </span>
              <span>
                {fmtNum(totalMatching)} matching {dataSource === 'clean' ? 'cleaned active' : 'raw'} rows
                {activeSearch && <span className="text-neon-cyan ml-1">(filtered by "{activeSearch}")</span>}
              </span>
            </div>

            <div className="flex flex-wrap items-center gap-2 text-xs">
              <select
                value={pageSize}
                onChange={(e) => {
                  setPageSize(Number(e.target.value));
                  setPage(1);
                }}
                className="bg-surface-dark border border-surface-border rounded-lg px-2 py-1 text-xs text-white"
              >
                {[50, 100, 250].map((ps) => (
                  <option key={ps} value={ps}>
                    {ps} / page
                  </option>
                ))}
              </select>

              <div className="flex items-center gap-1">
                <button
                  type="button"
                  onClick={() => setPage(1)}
                  disabled={page <= 1 || recordsLoading}
                  className="p-1.5 rounded bg-surface-dark border border-surface-border text-gray-300 disabled:opacity-40 hover:border-pulse-500/40"
                >
                  <ChevronsLeft className="w-3.5 h-3.5" />
                </button>
                <button
                  type="button"
                  onClick={() => setPage((p) => Math.max(1, p - 1))}
                  disabled={page <= 1 || recordsLoading}
                  className="p-1.5 rounded bg-surface-dark border border-surface-border text-gray-300 disabled:opacity-40 hover:border-pulse-500/40"
                >
                  <ChevronLeft className="w-3.5 h-3.5" />
                </button>

                <form onSubmit={handleJumpPage} className="flex items-center gap-1 px-1.5">
                  <span className="text-gray-400">Page</span>
                  <input
                    type="number"
                    min={1}
                    max={totalPages}
                    value={jumpPageInput}
                    onChange={(e) => setJumpPageInput(e.target.value)}
                    className="w-16 bg-surface-dark border border-surface-border rounded px-1.5 py-0.5 text-center text-xs text-white"
                  />
                  <span className="text-gray-400">/ {fmtNum(totalPages)}</span>
                </form>

                <button
                  type="button"
                  onClick={() => setPage((p) => Math.min(totalPages, p + 1))}
                  disabled={page >= totalPages || recordsLoading}
                  className="p-1.5 rounded bg-surface-dark border border-surface-border text-gray-300 disabled:opacity-40 hover:border-pulse-500/40"
                >
                  <ChevronRight className="w-3.5 h-3.5" />
                </button>
                <button
                  type="button"
                  onClick={() => setPage(totalPages)}
                  disabled={page >= totalPages || recordsLoading}
                  className="p-1.5 rounded bg-surface-dark border border-surface-border text-gray-300 disabled:opacity-40 hover:border-pulse-500/40"
                >
                  <ChevronsRight className="w-3.5 h-3.5" />
                </button>
              </div>
            </div>
          </div>

          {/* Horizontal Scroll Raw Grid */}
          <div className="relative overflow-x-auto max-h-[640px] overflow-y-auto">
            {recordsLoading && (
              <div className="absolute inset-0 z-20 flex items-center justify-center bg-surface-dark/70 backdrop-blur-[1px]">
                <Loader2 className="w-6 h-6 text-neon-cyan animate-spin mr-2" />
                <span className="text-xs text-gray-200">
                  {dataSource === 'clean' ? `Querying PostgreSQL PG:${activeTableMeta?.pg_clean?.pg_table || selectedTable.toLowerCase()}...` : 'Seeking raw $-delimited block...'}
                </span>
              </div>
            )}
            <table className="w-full text-left border-collapse text-xs">
              <thead className="sticky top-0 z-10 bg-[#141426] border-b border-surface-border text-[11px] uppercase tracking-wider text-gray-300">
                <tr>
                  <th className="py-2.5 px-2.5 sticky left-0 z-20 bg-[#141426] border-r border-surface-border whitespace-nowrap">
                    Inspect
                  </th>
                  <th className="py-2.5 px-2.5 border-r border-surface-border/60 whitespace-nowrap font-mono text-gray-400">
                    {dataSource === 'clean' ? '#Row' : '#RawRow'}
                  </th>
                  {(recordsData?.is_multi_quarter || selectedQuarter === 'ALL' || selectedQuarter.endsWith('_ALL')) && (
                    <th className="py-2.5 px-2.5 border-r border-surface-border/60 whitespace-nowrap font-mono text-pulse-300">
                      Quarter
                    </th>
                  )}
                  {headers.map((h) => (
                    <th
                      key={h}
                      className={`py-2.5 px-3 border-r border-surface-border/50 whitespace-nowrap font-mono ${
                        h === 'primaryid' ? 'text-neon-cyan font-bold' : ''
                      }`}
                    >
                      {h}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody className="divide-y divide-surface-border/40">
                {rows.length === 0 ? (
                  <tr>
                    <td colSpan={headers.length + ((recordsData?.is_multi_quarter || selectedQuarter === 'ALL' || selectedQuarter.endsWith('_ALL')) ? 3 : 2)} className="py-12 text-center text-gray-400">
                      {recordsLoading ? 'Loading raw rows...' : 'No raw rows matched your filter.'}
                    </td>
                  </tr>
                ) : (
                  rows.map((row, rIdx) => (
                    <tr
                      key={`${row._source_quarter || selectedQuarter}-${row._raw_row_num || rIdx}-${row.primaryid || rIdx}`}
                      className="hover:bg-pulse-500/10 transition-colors"
                    >
                      <td className="py-2 px-2.5 sticky left-0 bg-surface-card border-r border-surface-border whitespace-nowrap">
                        <button
                          type="button"
                          onClick={() => handleInspectRow(row)}
                          className="inline-flex items-center gap-1 px-2 py-0.5 rounded bg-pulse-500/15 text-pulse-300 border border-pulse-500/30 hover:bg-pulse-500/30 text-[11px]"
                          title="Inspect all raw columns & compare with PostgreSQL Cleaned Datasets"
                        >
                          <Eye className="w-3 h-3" />
                          Compare
                        </button>
                      </td>
                      <td className="py-2 px-2.5 border-r border-surface-border/40 whitespace-nowrap font-mono text-gray-400">
                        {fmtNum(row._raw_row_num)}
                      </td>
                      {(recordsData?.is_multi_quarter || selectedQuarter === 'ALL' || selectedQuarter.endsWith('_ALL')) && (
                        <td className="py-2 px-2.5 border-r border-surface-border/40 whitespace-nowrap font-mono text-pulse-300">
                          {row._source_quarter || '—'}
                        </td>
                      )}
                      {headers.map((h) => {
                        const val = row[h];
                        const isEmpty = val === null || val === undefined || String(val).trim() === '';
                        return (
                          <td
                            key={h}
                            className={`py-2 px-3 border-r border-surface-border/30 whitespace-nowrap max-w-[260px] truncate ${
                              isEmpty
                                ? 'text-gray-600'
                                : h === 'primaryid'
                                  ? 'font-mono text-neon-cyan'
                                  : 'text-gray-200 font-mono text-[11px]'
                            }`}
                            title={isEmpty ? 'Empty in raw FDA file' : String(val)}
                          >
                            {isEmpty ? '—' : String(val)}
                          </td>
                        );
                      })}
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {/* Inspect Raw Record & Compare vs PostgreSQL Cleaned Modal */}
      {inspectRow && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 backdrop-blur-sm p-4">
          <div className="glass-card w-full max-w-4xl max-h-[88vh] flex flex-col overflow-hidden border-pulse-500/40">
            <div className="p-4 border-b border-surface-border flex items-center justify-between bg-surface-dark/60">
              <div>
                <h3 className="text-sm font-bold text-white flex items-center gap-2">
                  <ArrowRightLeft className="w-4 h-4 text-neon-cyan" />
                  Raw vs Cleaned Comparison · {selectedQuarter} {selectedTable} Row #{fmtNum(inspectRow._raw_row_num)}
                </h3>
                <p className="text-xs text-gray-400 mt-0.5">
                  Primary ID: <code className="text-neon-cyan font-mono">{inspectRow.primaryid || '—'}</code>
                  {inspectRow.caseid ? (
                    <>
                      {' · '}Case ID: <code className="text-gray-200 font-mono">{inspectRow.caseid}</code>
                    </>
                  ) : null}
                </p>
              </div>
              <button
                type="button"
                onClick={() => {
                  setInspectRow(null);
                  setCompareResult(null);
                }}
                className="p-1.5 rounded-lg text-gray-400 hover:text-white hover:bg-surface-hover"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            <div className="p-4 overflow-y-auto space-y-4">
              {/* PostgreSQL Cleaned Outcome Status */}
              <div className="p-3.5 rounded-xl bg-surface-dark border border-surface-border">
                <div className="text-[11px] uppercase tracking-wider text-gray-400 font-semibold mb-2">
                  13-Step Cleaning & PostgreSQL Status
                </div>
                {compareLoading ? (
                  <div className="flex items-center gap-2 text-xs text-gray-300">
                    <Loader2 className="w-4 h-4 animate-spin text-neon-cyan" />
                    Checking PostgreSQL cleaned tables for primaryid {inspectRow.primaryid}...
                  </div>
                ) : compareResult ? (
                  (() => {
                    const st = STATUS_BADGE[compareResult.status] || STATUS_BADGE.excluded_by_cleaning;
                    const Icon = st.icon;
                    return (
                      <div className="space-y-2.5">
                        <div className="flex flex-wrap items-center gap-2">
                          <span className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-xs font-semibold border ${st.cls}`}>
                            <Icon className="w-3.5 h-3.5" />
                            {st.label}
                          </span>
                        </div>
                        <p className="text-xs text-gray-300">{compareResult.reason}</p>
                        {compareResult.cleaned_record && (
                          <div className="grid grid-cols-2 sm:grid-cols-3 gap-2 pt-2 border-t border-surface-border/60 text-xs">
                            {Object.entries(compareResult.cleaned_record).map(([k, v]) => (
                              <div key={k} className="bg-surface-card/70 px-2.5 py-1.5 rounded border border-surface-border/50">
                                <div className="text-[10px] font-mono text-gray-400">{k}</div>
                                <div className="text-xs font-mono text-white truncate" title={String(v ?? '—')}>
                                  {v === null || v === undefined || v === '' ? '—' : String(v)}
                                </div>
                              </div>
                            ))}
                          </div>
                        )}
                      </div>
                    );
                  })()
                ) : (
                  <p className="text-xs text-gray-400">No primaryid column present on this row.</p>
                )}
              </div>

              {/* All Original Raw Columns */}
              <div>
                <div className="text-[11px] uppercase tracking-wider text-gray-400 font-semibold mb-2">
                  All {headers.length} Original Uncleaned Fields from {activeTableMeta?.filename}
                </div>
                <div className="grid grid-cols-1 sm:grid-cols-2 md:grid-cols-3 gap-2">
                  {headers.map((h) => {
                    const val = inspectRow[h];
                    const empty = val === null || val === undefined || String(val).trim() === '';
                    return (
                      <div key={h} className="p-2.5 rounded-lg bg-surface-dark border border-surface-border/70">
                        <div className="text-[10px] font-mono text-pulse-300">{h}</div>
                        <div className={`text-xs font-mono mt-0.5 break-all ${empty ? 'text-gray-600' : 'text-gray-100'}`}>
                          {empty ? '— (empty in raw file)' : String(val)}
                        </div>
                      </div>
                    );
                  })}
                </div>
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
