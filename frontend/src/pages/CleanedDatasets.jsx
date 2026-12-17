import { useState, useEffect, useCallback, useRef } from 'react';
import {
  Database, Download, FileSpreadsheet, FileText, Search, Loader2,
  ChevronLeft, ChevronRight, CheckCircle2, AlertCircle, Eye, X,
  Layers, Filter, ArrowUpDown, RefreshCw, ShieldCheck,
} from 'lucide-react';
import toast from 'react-hot-toast';
import api from '../api/client';
import useUploadStore from '../store/uploadStore';

const AGE_BADGE_CLASS = {
  NEONATE: 'bg-purple-500/20 text-purple-300 border border-purple-500/30',
  INFANT: 'bg-cyan-500/20 text-cyan-300 border border-cyan-500/30',
  CHILD: 'bg-emerald-500/20 text-emerald-300 border border-emerald-500/30',
  ADOLESCENT: 'bg-indigo-500/20 text-indigo-300 border border-indigo-500/30',
  UNK: 'bg-slate-500/20 text-slate-300 border border-slate-500/30',
};

const TABLE_COLUMNS = [
  { key: 'primaryid', label: 'primaryid', sticky: true, mono: true, w: 'min-w-[115px]' },
  { key: 'caseid', label: 'caseid', mono: true, w: 'min-w-[100px]' },
  { key: 'caseversion', label: 'ver', mono: true, w: 'min-w-[56px]' },
  { key: 'i_f_code', label: 'i_f_code', mono: true, w: 'min-w-[68px]' },
  { key: 'source_quarter', label: 'source_quarter', mono: true, w: 'min-w-[108px]' },
  { key: 'age_raw', label: 'age_raw', mono: true, w: 'min-w-[78px]' },
  { key: 'age_cod', label: 'age_cod', mono: true, w: 'min-w-[74px]' },
  { key: 'age_years', label: 'age_years', mono: true, w: 'min-w-[88px]' },
  { key: 'age_group', label: 'age_group', badge: true, w: 'min-w-[116px]' },
  { key: 'is_age_imputed', label: 'is_age_imputed', bool: true, w: 'min-w-[106px]' },
  { key: 'sex', label: 'sex', mono: true, w: 'min-w-[54px]' },
  { key: 'weight_kg', label: 'weight_kg', mono: true, w: 'min-w-[86px]' },
  { key: 'event_dt', label: 'event_dt', mono: true, w: 'min-w-[102px]' },
  { key: 'fda_dt', label: 'fda_dt', mono: true, w: 'min-w-[102px]' },
  { key: 'reporter_country', label: 'r_ctry', mono: true, w: 'min-w-[66px]' },
  { key: 'occr_country', label: 'o_ctry', mono: true, w: 'min-w-[66px]' },
  { key: 'occp_cod', label: 'occp_cod', mono: true, w: 'min-w-[76px]' },
  { key: 'is_superseded', label: 'is_superseded', bool: true, w: 'min-w-[102px]' },
  { key: 'raw_ps_drugs', label: 'raw_ps_drugs', wrap: true, w: 'min-w-[210px] max-w-[270px]' },
  { key: 'cleaned_ps_drugs', label: 'cleaned_ps_drugs', wrap: true, w: 'min-w-[230px] max-w-[290px]' },
  { key: 'all_cleaned_drugs', label: 'all_cleaned_drugs', wrap: true, w: 'min-w-[250px] max-w-[320px]' },
  { key: 'cleaned_reactions', label: 'cleaned_reactions', wrap: true, w: 'min-w-[250px] max-w-[320px]' },
  { key: 'cleaned_outcomes', label: 'cleaned_outcomes', wrap: true, w: 'min-w-[165px] max-w-[220px]' },
  { key: 'cleaned_indications', label: 'cleaned_indications', wrap: true, w: 'min-w-[200px] max-w-[260px]' },
  { key: 'earliest_therapy_start', label: 'earliest_therapy_start', mono: true, w: 'min-w-[138px]' },
  { key: 'latest_therapy_end', label: 'latest_therapy_end', mono: true, w: 'min-w-[130px]' },
  { key: 'report_source_codes', label: 'report_source_codes', mono: true, w: 'min-w-[130px]' },
];

function triggerBlobDownload(blob, filename) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  setTimeout(() => URL.revokeObjectURL(url), 15000);
}

function formatBytes(bytes) {
  if (!bytes) return '';
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

export default function CleanedDatasets() {
  const { cacheVersion } = useUploadStore();

  // Dynamic quarter catalog directly from PostgreSQL
  const [yearsList, setYearsList] = useState([]);
  const [quartersList, setQuartersList] = useState([]);
  const [selectedYear, setSelectedYear] = useState('2021');
  const [quarter, setQuarter] = useState('2021Q1');

  // Query filters & pagination
  const [scope, setScope] = useState('resolved');
  const [searchInput, setSearchInput] = useState('');
  const [debouncedSearch, setDebouncedSearch] = useState('');
  const [sortBy, setSortBy] = useState('primaryid');
  const [sortDir, setSortDir] = useState('asc');
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(50);

  // Paper choice for PDF exports
  const [paperSize, setPaperSize] = useState('A3');

  // Live data states
  const [summary, setSummary] = useState(null);
  const [records, setRecords] = useState([]);
  const [totalRows, setTotalRows] = useState(0);
  const [totalPages, setTotalPages] = useState(1);
  const [loadingCatalog, setLoadingCatalog] = useState(true);
  const [loadingTable, setLoadingTable] = useState(false);

  // Export states
  const [quickBusy, setQuickBusy] = useState('');
  const [exportJob, setExportJob] = useState(null);
  const pollTimerRef = useRef(null);

  // Row detail drawer
  const [activeRow, setActiveRow] = useState(null);

  // Load dynamic years & quarters from PostgreSQL
  const fetchCatalog = useCallback(async () => {
    setLoadingCatalog(true);
    try {
      const res = await api.get('/cleaned-datasets/quarters');
      const yrs = res.data.years || [];
      const qtrs = res.data.quarters || [];
      setYearsList(yrs);
      setQuartersList(qtrs);
      const isSpecialScope = quarter === 'ALL' || /^\d{4}_ALL$/.test(quarter);
      if (qtrs.length > 0 && !isSpecialScope && !qtrs.some(q => q.value === quarter)) {
        const first = qtrs[0];
        setSelectedYear(String(first.year));
        setQuarter(first.value);
      }
    } catch (err) {
      console.error('Failed to load quarter catalog:', err);
      toast.error('Failed to load quarters from PostgreSQL');
    } finally {
      setLoadingCatalog(false);
    }
  }, [cacheVersion]);

  useEffect(() => {
    fetchCatalog();
  }, [fetchCatalog]);

  // Debounce search input cleanly
  useEffect(() => {
    const id = setTimeout(() => {
      setDebouncedSearch(searchInput.trim());
      setPage(1);
    }, 320);
    return () => clearTimeout(id);
  }, [searchInput]);

  // Fetch KPI summary when quarter changes
  useEffect(() => {
    if (!quarter) return;
    let cancelled = false;
    api.get('/cleaned-datasets/summary', { params: { quarter } })
      .then((res) => {
        if (!cancelled) setSummary(res.data);
      })
      .catch((err) => {
        console.error('Summary fetch error:', err);
      });
    return () => { cancelled = true; };
  }, [quarter, cacheVersion]);

  // Fetch paginated PostgreSQL table rows
  const fetchRecords = useCallback(async () => {
    if (!quarter) return;
    setLoadingTable(true);
    try {
      const res = await api.get('/cleaned-datasets/records', {
        params: {
          quarter,
          scope,
          search: debouncedSearch || undefined,
          sort_by: sortBy,
          sort_dir: sortDir,
          page,
          page_size: pageSize,
        },
      });
      setRecords(res.data.records || []);
      setTotalRows(res.data.total || 0);
      setTotalPages(res.data.total_pages || 1);
    } catch (err) {
      console.error('Records fetch error:', err);
      const status = err.response?.status;
      const reason = (!err.response || status >= 502)
        ? 'Backend server unreachable on port 8000 — start uvicorn and retry.'
        : (err.response?.data?.detail || err.message);
      toast.error(`Failed to load cleaned records: ${reason}`);
    } finally {
      setLoadingTable(false);
    }
  }, [quarter, scope, debouncedSearch, sortBy, sortDir, page, pageSize, cacheVersion]);

  useEffect(() => {
    fetchRecords();
  }, [fetchRecords]);

  // Cleanup job polling timer on unmount
  useEffect(() => {
    return () => {
      if (pollTimerRef.current) clearInterval(pollTimerRef.current);
    };
  }, []);

  const handleYearChange = (newYear) => {
    setSelectedYear(newYear);
    setPage(1);
    if (newYear === 'ALL') {
      setQuarter('ALL');
    } else {
      const firstInYear = quartersList.find(q => String(q.year) === String(newYear));
      setQuarter(firstInYear ? firstInYear.value : `${newYear}_ALL`);
    }
  };

  const filteredQuarters = selectedYear === 'ALL'
    ? quartersList
    : quartersList.filter(q => String(q.year) === String(selectedYear));

  const totalLoadedActivePts = quartersList.reduce((acc, q) => acc + (q.pediatric_rows || 0), 0);
  const selectedYearMeta = yearsList.find(y => String(y.year) === String(selectedYear));
  const pdfOverLimit = totalRows > 250000;
  const xlsxOverLimit = totalRows > 500000;

  // Quick Current-Page / View PDF (instant <5s)
  const handleQuickViewPdf = async () => {
    setQuickBusy('pdf-view');
    try {
      const offset = (page - 1) * pageSize;
      const res = await api.get('/cleaned-datasets/export-pdf-view', {
        params: {
          quarter,
          scope,
          paper: paperSize,
          search: debouncedSearch || undefined,
          sort_by: sortBy,
          sort_dir: sortDir,
          limit: pageSize,
          offset,
        },
        responseType: 'blob',
        timeout: 180000,
      });
      triggerBlobDownload(
        res.data,
        `FAERS_Cleaned_${quarter}_${scope}_${paperSize}_Page${page}.pdf`
      );
      toast.success(`Downloaded ${paperSize} PDF (${records.length} visible rows)`);
    } catch (err) {
      console.error('Quick PDF error:', err);
      toast.error('Quick view PDF export failed');
    } finally {
      setQuickBusy('');
    }
  };

  // Streaming Full Uncut CSV (100% rows)
  const handleDownloadFullCsv = async () => {
    setQuickBusy('csv');
    const toastId = toast.loading(`Streaming all ${totalRows.toLocaleString()} cleaned rows to CSV...`);
    try {
      const res = await api.get('/cleaned-datasets/export-csv', {
        params: {
          quarter,
          scope,
          search: debouncedSearch || undefined,
          sort_by: sortBy,
          sort_dir: sortDir,
        },
        responseType: 'blob',
        timeout: 600000,
      });
      triggerBlobDownload(res.data, `FAERS_Cleaned_${quarter}_${scope}_FULL_${totalRows}_rows.csv`);
      toast.success(`CSV complete (${totalRows.toLocaleString()} rows, zero loss)`, { id: toastId });
    } catch (err) {
      console.error('CSV export error:', err);
      toast.error('CSV export failed', { id: toastId });
    } finally {
      setQuickBusy('');
    }
  };

  // Async Background Full-Dataset Export (PDF A3/A4 or Native Excel XLSX)
  const handleStartFullJob = async (fmt, overridePaper = null) => {
    const chosenPaper = overridePaper || paperSize;
    if (pollTimerRef.current) clearInterval(pollTimerRef.current);

    try {
      const res = await api.post('/cleaned-datasets/export-jobs', {
        quarter,
        scope,
        paper: chosenPaper,
        fmt,
        search: debouncedSearch || null,
        sort_by: sortBy,
        sort_dir: sortDir,
      });
      const initialJob = res.data;
      setExportJob(initialJob);

      const jobId = initialJob.job_id;
      pollTimerRef.current = setInterval(async () => {
        try {
          const stRes = await api.get(`/cleaned-datasets/export-jobs/${jobId}`);
          const job = stRes.data;
          setExportJob(job);

          if (job.status === 'completed') {
            clearInterval(pollTimerRef.current);
            pollTimerRef.current = null;
            const dlRes = await api.get(`/cleaned-datasets/export-jobs/${jobId}/download`, {
              responseType: 'blob',
              timeout: 600000,
            });
            triggerBlobDownload(dlRes.data, job.download_name || `FAERS_Cleaned_${quarter}.${fmt}`);
            toast.success(job.stage || 'Full dataset export ready!');
          } else if (job.status === 'failed') {
            clearInterval(pollTimerRef.current);
            pollTimerRef.current = null;
            toast.error(job.error || 'Full export failed');
          }
        } catch (pollErr) {
          console.error('Export job poll error:', pollErr);
        }
      }, 1400);
    } catch (err) {
      console.error('Failed to start export job:', err);
      toast.error('Could not start export job');
    }
  };

  const toggleSort = (colKey) => {
    if (!['primaryid', 'caseid', 'caseversion', 'age_years', 'fda_dt', 'event_dt'].includes(colKey)) {
      return;
    }
    if (sortBy === colKey) {
      setSortDir((d) => (d === 'asc' ? 'desc' : 'asc'));
    } else {
      setSortBy(colKey);
      setSortDir('asc');
    }
    setPage(1);
  };

  const isJobRunning = exportJob?.status === 'running';

  return (
    <div className="space-y-5 animate-fade-in">
      {/* Header */}
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <div className="flex items-center gap-2.5">
            <h1 className="text-2xl font-bold gradient-text">Cleaned Datasets</h1>
            <span className="stat-badge bg-emerald-500/15 text-emerald-300 border border-emerald-500/30 font-mono">
              <ShieldCheck className="w-3.5 h-3.5" /> Zero-Loss PostgreSQL View
            </span>
          </div>
          <p className="text-sm text-gray-400 mt-1">
            Inspect & export verified 27-column patient records across all 7 FAERS tables (2021Q1–2025Q4 & any future quarters)
          </p>
        </div>

        {/* Paper Format Switcher (A3 vs A4) */}
        <div className="glass-card p-1.5 flex items-center gap-1.5">
          <span className="text-[11px] text-gray-400 px-2 font-medium">PDF Paper:</span>
          <button
            type="button"
            onClick={() => setPaperSize('A3')}
            className={`px-3 py-1.5 rounded-lg text-xs font-semibold transition-all ${
              paperSize === 'A3'
                ? 'bg-pulse-600 text-white shadow shadow-pulse-600/30'
                : 'text-gray-400 hover:text-gray-200 hover:bg-surface-hover'
            }`}
            title="Fits all 27 PostgreSQL columns cleanly side-by-side horizontally (Recommended)"
          >
            A3 Landscape (27-Col Wide)
          </button>
          <button
            type="button"
            onClick={() => setPaperSize('A4')}
            className={`px-3 py-1.5 rounded-lg text-xs font-semibold transition-all ${
              paperSize === 'A4'
                ? 'bg-pulse-600 text-white shadow shadow-pulse-600/30'
                : 'text-gray-400 hover:text-gray-200 hover:bg-surface-hover'
            }`}
            title="Standard A4 landscape using clean 2-tier row blocks so zero columns or drugs are lost"
          >
            A4 Landscape (2-Tier Standard)
          </button>
        </div>
      </div>

      {/* Audit KPI Strip */}
      {summary && (
        <div className="grid grid-cols-2 md:grid-cols-4 xl:grid-cols-8 gap-3">
          <div className="glass-card p-3">
            <p className="text-[11px] text-gray-400 uppercase tracking-wider">Active Clean</p>
            <p className="text-lg font-bold text-gray-100 mt-0.5 font-mono">{summary.total_active.toLocaleString()}</p>
          </div>
          <div className="glass-card p-3 border-pulse-500/30">
            <p className="text-[11px] text-pulse-300 uppercase tracking-wider">Resolved Ped.</p>
            <p className="text-lg font-bold text-neon-cyan mt-0.5 font-mono">{summary.resolved_pediatric.toLocaleString()}</p>
          </div>
          <div className="glass-card p-3">
            <p className="text-[11px] text-purple-300 uppercase tracking-wider">Neonate</p>
            <p className="text-lg font-bold text-purple-200 mt-0.5 font-mono">{summary.neonate.toLocaleString()}</p>
          </div>
          <div className="glass-card p-3">
            <p className="text-[11px] text-cyan-300 uppercase tracking-wider">Infant</p>
            <p className="text-lg font-bold text-cyan-200 mt-0.5 font-mono">{summary.infant.toLocaleString()}</p>
          </div>
          <div className="glass-card p-3">
            <p className="text-[11px] text-emerald-300 uppercase tracking-wider">Child</p>
            <p className="text-lg font-bold text-emerald-200 mt-0.5 font-mono">{summary.child.toLocaleString()}</p>
          </div>
          <div className="glass-card p-3">
            <p className="text-[11px] text-indigo-300 uppercase tracking-wider">Adolescent</p>
            <p className="text-lg font-bold text-indigo-200 mt-0.5 font-mono">{summary.adolescent.toLocaleString()}</p>
          </div>
          <div className="glass-card p-3">
            <p className="text-[11px] text-slate-400 uppercase tracking-wider">UNK (Retained)</p>
            <p className="text-lg font-bold text-slate-200 mt-0.5 font-mono">{summary.unk_age.toLocaleString()}</p>
          </div>
          <div className="glass-card p-3">
            <p className="text-[11px] text-amber-300 uppercase tracking-wider">Superseded Out</p>
            <p className="text-lg font-bold text-amber-200 mt-0.5 font-mono">{summary.superseded_removed.toLocaleString()}</p>
          </div>
        </div>
      )}

      {/* Filter & Export Bar */}
      <div className="glass-card p-4 space-y-4">
        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-12 gap-3">
          {/* Year Auto Dropdown */}
          <div className="lg:col-span-2">
            <label className="text-[11px] text-gray-400 uppercase tracking-wider block mb-1">Year (Auto)</label>
            <select
              value={selectedYear}
              onChange={(e) => handleYearChange(e.target.value)}
              disabled={loadingCatalog}
              className="select-field text-sm"
              id="cd-year-select"
            >
              <option value="ALL">All Loaded Years ({yearsList.length})</option>
              {yearsList.map((y) => (
                <option key={y.year} value={String(y.year)}>
                  {y.year} ({y.quarter_count}Q)
                </option>
              ))}
            </select>
          </div>

          {/* Quarter Auto Dropdown */}
          <div className="lg:col-span-3">
            <label className="text-[11px] text-gray-400 uppercase tracking-wider block mb-1">Quarter Dataset</label>
            <select
              value={quarter}
              onChange={(e) => { setQuarter(e.target.value); setPage(1); }}
              disabled={loadingCatalog}
              className="select-field text-sm"
              id="cd-quarter-select"
            >
              {selectedYear === 'ALL' ? (
                <option value="ALL">
                  All {yearsList.length || 5} Years / {quartersList.length || 20}Q Pooled — {totalLoadedActivePts.toLocaleString()} active pts
                </option>
              ) : (
                <option value={`${selectedYear}_ALL`}>
                  All {selectedYear} Pooled ({selectedYearMeta?.quarter_count || filteredQuarters.length}Q) — {(selectedYearMeta?.patients || 0).toLocaleString()} active pts
                </option>
              )}
              {filteredQuarters.map((q) => (
                <option key={q.value} value={q.value}>
                  {q.value} — {q.pediatric_rows.toLocaleString()} active pts
                </option>
              ))}
            </select>
          </div>

          {/* Cohort Scope */}
          <div className="lg:col-span-3">
            <label className="text-[11px] text-gray-400 uppercase tracking-wider block mb-1">
              <Filter className="w-3 h-3 inline mr-1" />Patient Scope
            </label>
            <select
              value={scope}
              onChange={(e) => { setScope(e.target.value); setPage(1); }}
              className="select-field text-sm"
              id="cd-scope-select"
            >
              <option value="resolved">Resolved Pediatric (NEONATE–ADOLESCENT)</option>
              <option value="all_active">All Active Incl. UNK (Zero Excluded)</option>
              <option value="NEONATE">NEONATE Only</option>
              <option value="INFANT">INFANT Only</option>
              <option value="CHILD">CHILD Only</option>
              <option value="ADOLESCENT">ADOLESCENT Only</option>
              <option value="UNK">UNK (Age Not Specified) Only</option>
            </select>
          </div>

          {/* Live Search */}
          <div className="lg:col-span-4">
            <label className="text-[11px] text-gray-400 uppercase tracking-wider block mb-1">Search ID, Drug, RxCUI, or MedDRA ADR</label>
            <div className="relative">
              <Search className="w-4 h-4 text-gray-500 absolute left-3 top-1/2 -translate-y-1/2" />
              <input
                type="text"
                value={searchInput}
                onChange={(e) => setSearchInput(e.target.value)}
                placeholder="e.g. 1452906633, Xolair, Asthma..."
                className="input-field pl-9 pr-8 text-sm"
                id="cd-search-input"
              />
              {searchInput && (
                <button
                  type="button"
                  onClick={() => setSearchInput('')}
                  className="absolute right-2.5 top-1/2 -translate-y-1/2 text-gray-400 hover:text-gray-200"
                >
                  <X className="w-3.5 h-3.5" />
                </button>
              )}
            </div>
          </div>
        </div>

        {/* Action & Zero-Loss Export Toolbar */}
        <div className="pt-3 border-t border-surface-border/70 flex flex-wrap items-center justify-between gap-3">
          <div className="flex flex-wrap items-center gap-2 text-xs text-gray-400">
            <Database className="w-4 h-4 text-pulse-400" />
            <span>
              Matching Query: <strong className="text-gray-100 font-mono">{totalRows.toLocaleString()}</strong> patients ·{' '}
              <strong className="text-gray-100">27</strong> columns · All 7 FAERS tables
            </span>
            {paperSize === 'A4' ? (
              <span className="text-amber-300/90 text-[11px]">
                (A4 uses 2-tier row cards so 27 cols fit cleanly with zero lost fields)
              </span>
            ) : (
              <span className="text-neon-cyan/90 text-[11px]">
                (A3 puts all 27 cols in one horizontal table matching PostgreSQL)
              </span>
            )}
          </div>

          <div className="flex flex-wrap items-center gap-2">
            {/* Quick Current-Page PDF */}
            <button
              type="button"
              onClick={handleQuickViewPdf}
              disabled={!!quickBusy || loadingTable || records.length === 0}
              className="btn-secondary flex items-center gap-1.5 text-xs py-2 px-3"
              title="Instant PDF of the current visible page"
            >
              {quickBusy === 'pdf-view' ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <FileText className="w-3.5 h-3.5 text-pulse-400" />}
              Page PDF ({paperSize})
            </button>

            {/* Full Selection / Quarter Complete PDF (up to 250k rows, zero loss!) */}
            <button
              type="button"
              onClick={() => handleStartFullJob('pdf', paperSize)}
              disabled={isJobRunning || totalRows === 0 || pdfOverLimit}
              className="btn-primary flex items-center gap-1.5 text-xs py-2 px-3.5"
              title={
                pdfOverLimit
                  ? `Bulk PDF supports up to 250,000 rows (${totalRows.toLocaleString()} selected). Filter by Quarter/Band/Drug or use Page PDF / Full CSV.`
                  : 'Export EVERY single matching patient row with zero truncation (cached after first run)'
              }
            >
              {isJobRunning && exportJob?.fmt === 'pdf'
                ? <Loader2 className="w-3.5 h-3.5 animate-spin" />
                : <Download className="w-3.5 h-3.5" />}
              {quarter === 'ALL' || quarter.endsWith('_ALL') ? 'Full Filtered' : 'Full Quarter'} {paperSize} PDF ({totalRows.toLocaleString()} rows)
            </button>

            {/* Full Native Excel Workbook */}
            <button
              type="button"
              onClick={() => handleStartFullJob('xlsx')}
              disabled={isJobRunning || totalRows === 0 || xlsxOverLimit}
              className="btn-secondary flex items-center gap-1.5 text-xs py-2 px-3 border-emerald-500/30 text-emerald-300 hover:bg-emerald-500/10 disabled:opacity-40"
              title={
                xlsxOverLimit
                  ? `Excel bulk export supports up to 500,000 rows (${totalRows.toLocaleString()} selected). Filter by Year/Quarter/Drug or use Full CSV.`
                  : 'Native .xlsx workbook preserving exact 10+ digit primaryid/caseid strings'
              }
            >
              {isJobRunning && exportJob?.fmt === 'xlsx'
                ? <Loader2 className="w-3.5 h-3.5 animate-spin" />
                : <FileSpreadsheet className="w-3.5 h-3.5" />}
              Full Excel (.xlsx)
            </button>

            {/* Streaming Uncut UTF-8 CSV */}
            <button
              type="button"
              onClick={handleDownloadFullCsv}
              disabled={!!quickBusy || totalRows === 0}
              className="btn-secondary flex items-center gap-1.5 text-xs py-2 px-3 border-cyan-500/30 text-cyan-300 hover:bg-cyan-500/10"
              title="Raw UTF-8 CSV stream of every matching row & all 27 columns"
            >
              {quickBusy === 'csv'
                ? <Loader2 className="w-3.5 h-3.5 animate-spin" />
                : <Layers className="w-3.5 h-3.5" />}
              Full CSV (100% Uncut)
            </button>
          </div>
        </div>

        {(pdfOverLimit || xlsxOverLimit) && (
          <div className="px-3 py-2 rounded-lg bg-amber-500/10 border border-amber-500/30 text-[11px] text-amber-200 flex items-center gap-2">
            <AlertCircle className="w-3.5 h-3.5 text-amber-400 flex-shrink-0" />
            <span>
              Viewing <strong className="font-mono">{totalRows.toLocaleString()}</strong> multi-year rows live: browse any page, export{' '}
              <strong>Page PDF ({paperSize})</strong> or <strong>Full CSV</strong>, or narrow by Quarter / Age Band / Drug search to unlock{' '}
              <strong>Full PDF (up to 250k rows)</strong> &amp; <strong>Excel (up to 500k rows)</strong>.
            </span>
          </div>
        )}

        {/* Live Background Job Progress Bar */}
        {exportJob && (
          <div className="p-3 rounded-lg bg-surface-dark/90 border border-pulse-500/30 space-y-2">
            <div className="flex items-center justify-between text-xs">
              <div className="flex items-center gap-2">
                {exportJob.status === 'running' && <Loader2 className="w-4 h-4 animate-spin text-neon-cyan" />}
                {exportJob.status === 'completed' && <CheckCircle2 className="w-4 h-4 text-emerald-400" />}
                {exportJob.status === 'failed' && <AlertCircle className="w-4 h-4 text-neon-red" />}
                <span className="font-medium text-gray-200">{exportJob.stage}</span>
              </div>
              <div className="flex items-center gap-3 font-mono text-gray-400">
                {exportJob.file_size_bytes && <span>{formatBytes(exportJob.file_size_bytes)}</span>}
                <span>{exportJob.progress || 0}%</span>
                <button
                  type="button"
                  onClick={() => setExportJob(null)}
                  className="text-gray-500 hover:text-gray-300"
                >
                  <X className="w-3.5 h-3.5" />
                </button>
              </div>
            </div>
            <div className="w-full h-1.5 bg-surface-border rounded-full overflow-hidden">
              <div
                className={`h-full transition-all duration-300 ${
                  exportJob.status === 'failed'
                    ? 'bg-neon-red'
                    : exportJob.status === 'completed'
                      ? 'bg-emerald-400'
                      : 'bg-gradient-to-r from-pulse-500 to-neon-cyan'
                }`}
                style={{ width: `${exportJob.progress || 0}%` }}
              />
            </div>
          </div>
        )}
      </div>

      {/* Paginated PostgreSQL Grid */}
      <div className="glass-card overflow-hidden">
        {/* Table Top Controls */}
        <div className="px-4 py-2.5 border-b border-surface-border flex flex-wrap items-center justify-between gap-3 bg-surface-dark/40 text-xs">
          <div className="flex items-center gap-3 text-gray-400">
            <span>
              Showing rows{' '}
              <strong className="text-gray-200 font-mono">
                {totalRows === 0 ? 0 : (page - 1) * pageSize + 1}–{Math.min(page * pageSize, totalRows)}
              </strong>{' '}
              of <strong className="text-neon-cyan font-mono">{totalRows.toLocaleString()}</strong>
            </span>
            <button
              type="button"
              onClick={fetchRecords}
              className="inline-flex items-center gap-1 text-gray-400 hover:text-pulse-300 transition-colors"
              title="Refresh from PostgreSQL"
            >
              <RefreshCw className={`w-3.5 h-3.5 ${loadingTable ? 'animate-spin' : ''}`} />
              Refresh
            </button>
          </div>

          <div className="flex items-center gap-3">
            <div className="flex items-center gap-1.5">
              <span className="text-gray-500">Rows/Page:</span>
              <select
                value={pageSize}
                onChange={(e) => { setPageSize(Number(e.target.value)); setPage(1); }}
                className="bg-surface-dark border border-surface-border rounded px-2 py-1 text-xs text-gray-200"
              >
                <option value={50}>50</option>
                <option value={100}>100</option>
                <option value={250}>250</option>
              </select>
            </div>

            <div className="flex items-center gap-1.5">
              <button
                type="button"
                onClick={() => setPage((p) => Math.max(1, p - 1))}
                disabled={page <= 1 || loadingTable}
                className="p-1.5 rounded border border-surface-border bg-surface-dark text-gray-300 disabled:opacity-40 hover:border-pulse-500/40"
              >
                <ChevronLeft className="w-3.5 h-3.5" />
              </button>
              <span className="font-mono text-gray-300 px-1.5">
                Page {page.toLocaleString()} / {totalPages.toLocaleString()}
              </span>
              <button
                type="button"
                onClick={() => setPage((p) => Math.min(totalPages, p + 1))}
                disabled={page >= totalPages || loadingTable}
                className="p-1.5 rounded border border-surface-border bg-surface-dark text-gray-300 disabled:opacity-40 hover:border-pulse-500/40"
              >
                <ChevronRight className="w-3.5 h-3.5" />
              </button>
            </div>
          </div>
        </div>

        {/* Horizontal Scroll Data Grid */}
        <div className="overflow-x-auto max-h-[62vh]">
          <table className="w-full text-left border-collapse">
            <thead className="sticky top-0 z-20 bg-surface-dark border-b border-surface-border shadow-sm">
              <tr>
                <th className="w-[48px] min-w-[48px] max-w-[48px] px-2 py-2.5 text-[11px] font-semibold text-gray-400 uppercase tracking-wider text-center sticky left-0 z-30 bg-surface-dark border-r border-surface-border">
                  View
                </th>
                {TABLE_COLUMNS.map((col) => {
                  const sortable = ['primaryid', 'caseid', 'caseversion', 'age_years', 'fda_dt', 'event_dt'].includes(col.key);
                  return (
                    <th
                      key={col.key}
                      onClick={() => sortable && toggleSort(col.key)}
                      className={`px-3 py-2.5 text-[11px] font-semibold uppercase tracking-wider whitespace-nowrap ${col.w} ${
                        sortable ? 'cursor-pointer hover:text-neon-cyan select-none' : ''
                      } ${
                        col.sticky
                          ? 'sticky left-[48px] z-30 bg-surface-dark border-r border-surface-border text-pulse-300'
                          : 'text-gray-400'
                      }`}
                    >
                      <span className="inline-flex items-center gap-1">
                        {col.label}
                        {sortable && (
                          <ArrowUpDown
                            className={`w-3 h-3 ${sortBy === col.key ? 'text-neon-cyan' : 'text-gray-600'}`}
                          />
                        )}
                      </span>
                    </th>
                  );
                })}
              </tr>
            </thead>
            <tbody className="divide-y divide-surface-border/40 text-xs">
              {loadingTable && records.length === 0 ? (
                <tr>
                  <td colSpan={TABLE_COLUMNS.length + 1} className="py-12 text-center text-gray-400">
                    <Loader2 className="w-6 h-6 animate-spin mx-auto mb-2 text-pulse-400" />
                    Querying PostgreSQL across 7 FAERS tables...
                  </td>
                </tr>
              ) : records.length === 0 ? (
                <tr>
                  <td colSpan={TABLE_COLUMNS.length + 1} className="py-12 text-center text-gray-400">
                    No matching cleaned records found for this filter.
                  </td>
                </tr>
              ) : (
                records.map((row, idx) => (
                  <tr
                    key={row.primaryid}
                    className={`transition-colors hover:bg-pulse-600/10 ${
                      idx % 2 === 0 ? 'bg-surface-card/30' : 'bg-surface-dark/40'
                    }`}
                  >
                    <td className="w-[48px] min-w-[48px] max-w-[48px] px-2 py-2 text-center sticky left-0 z-10 bg-surface-card border-r border-surface-border/60">
                      <button
                        type="button"
                        onClick={() => setActiveRow(row)}
                        className="p-1 rounded hover:bg-pulse-500/20 text-gray-400 hover:text-neon-cyan transition-colors"
                        title="Inspect full patient record"
                      >
                        <Eye className="w-3.5 h-3.5" />
                      </button>
                    </td>

                    {TABLE_COLUMNS.map((col) => {
                      const val = row[col.key];
                      if (col.badge) {
                        const badgeCls = AGE_BADGE_CLASS[val] || AGE_BADGE_CLASS.UNK;
                        return (
                          <td key={col.key} className={`px-3 py-2 align-top ${col.w}`}>
                            <span className={`px-2 py-0.5 rounded-full text-[10px] font-semibold ${badgeCls}`}>
                              {val || 'UNK'}
                            </span>
                          </td>
                        );
                      }
                      if (col.bool) {
                        return (
                          <td key={col.key} className={`px-3 py-2 align-top font-mono ${col.w}`}>
                            <span className={val ? 'text-amber-300' : 'text-gray-500'}>
                              {val === null || val === undefined ? '—' : String(val)}
                            </span>
                          </td>
                        );
                      }
                      return (
                        <td
                          key={col.key}
                          className={`px-3 py-2 align-top ${col.w} ${
                            col.mono ? 'font-mono text-gray-200 whitespace-nowrap' : 'text-gray-300 leading-relaxed break-words'
                          } ${
                            col.sticky ? 'sticky left-[48px] z-10 bg-surface-card border-r border-surface-border/60 text-neon-cyan font-semibold' : ''
                          }`}
                        >
                          {val === null || val === undefined || val === '' ? (
                            <span className="text-gray-600">—</span>
                          ) : (
                            String(val)
                          )}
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

      {/* Patient Full Record Inspector Modal */}
      {activeRow && (
        <div className="fixed inset-0 z-50 bg-black/70 backdrop-blur-sm flex items-center justify-center p-4">
          <div className="glass-card max-w-4xl w-full max-h-[85vh] flex flex-col border-pulse-500/40 shadow-2xl">
            <div className="px-5 py-4 border-b border-surface-border flex items-center justify-between">
              <div>
                <h3 className="text-base font-bold text-gray-100 font-mono">
                  Patient Audit Record · primaryid={activeRow.primaryid}
                </h3>
                <p className="text-xs text-gray-400">
                  caseid={activeRow.caseid} · caseversion={activeRow.caseversion} ({activeRow.i_f_code}) · {activeRow.source_quarter}
                </p>
              </div>
              <button
                type="button"
                onClick={() => setActiveRow(null)}
                className="p-1.5 rounded-lg hover:bg-surface-hover text-gray-400 hover:text-white"
              >
                <X className="w-4 h-4" />
              </button>
            </div>
            <div className="p-5 overflow-y-auto grid grid-cols-1 md:grid-cols-2 gap-3 text-xs">
              {TABLE_COLUMNS.map((col) => (
                <div
                  key={col.key}
                  className={`p-3 rounded-lg bg-surface-dark/70 border border-surface-border/60 ${
                    col.wrap ? 'md:col-span-2' : ''
                  }`}
                >
                  <span className="text-[10px] font-mono uppercase tracking-wider text-pulse-300 block mb-1">
                    {col.key}
                  </span>
                  <p className="text-gray-200 break-words leading-relaxed font-mono text-[11px]">
                    {activeRow[col.key] === null || activeRow[col.key] === undefined || activeRow[col.key] === ''
                      ? '—'
                      : String(activeRow[col.key])}
                  </p>
                </div>
              ))}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
