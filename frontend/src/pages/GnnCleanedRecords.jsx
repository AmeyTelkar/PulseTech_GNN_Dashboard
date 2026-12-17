import { useState, useEffect, useCallback } from 'react';
import {
  Network, Download, FileSpreadsheet, Layers, Search, Loader2,
  ChevronLeft, ChevronRight, Sparkles, TrendingUp, GitBranch,
  Play, RefreshCw, X, ShieldCheck,
} from 'lucide-react';
import toast from 'react-hot-toast';
import api from '../api/client';
import useUploadStore from '../store/uploadStore';

const AGE_OPTIONS = ['ALL', 'NEONATE', 'INFANT', 'CHILD', 'ADOLESCENT'];

const EMERGING_BADGE = {
  'NEW Drug in Quarter': 'bg-emerald-500/20 text-emerald-300 border border-emerald-500/30',
  'NEW Pair in Quarter': 'bg-emerald-500/20 text-emerald-300 border border-emerald-500/30',
  'Fast-Rising (+50%+)': 'bg-amber-500/20 text-amber-300 border border-amber-500/30',
  'Surge >= +50% QoQ': 'bg-amber-500/20 text-amber-300 border border-amber-500/30',
  'Established Hub': 'bg-slate-500/20 text-slate-300 border border-slate-500/30',
  'Recurring Pair': 'bg-slate-500/20 text-slate-300 border border-slate-500/30',
  'Pooled Baseline': 'bg-indigo-500/20 text-indigo-300 border border-indigo-500/30',
  'Pooled Hub': 'bg-indigo-500/20 text-indigo-300 border border-indigo-500/30',
  'First Quarter Baseline': 'bg-cyan-500/20 text-cyan-300 border border-cyan-500/30',
  'Initial Quarter': 'bg-cyan-500/20 text-cyan-300 border border-cyan-500/30',
};

function downloadBlob(blob, filename) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  setTimeout(() => URL.revokeObjectURL(url), 15000);
}

export default function GnnCleanedRecords() {
  const { cacheVersion } = useUploadStore();

  // Dynamic quarter catalog directly from loaded_quarters
  const [yearsList, setYearsList] = useState([]);
  const [quartersList, setQuartersList] = useState([]);
  const [selectedYear, setSelectedYear] = useState('2021');
  const [quarter, setQuarter] = useState('2021Q1');

  // Graph & emerging filters
  const [ageGroup, setAgeGroup] = useState('CHILD');
  const [graphMode, setGraphMode] = useState('visual500');
  const [signalOnly, setSignalOnly] = useState(false);
  const [searchInput, setSearchInput] = useState('');
  const [debouncedSearch, setDebouncedSearch] = useState('');
  const [paperSize, setPaperSize] = useState('A3');

  // Sub-tabs: edges | emerging | hanconv
  const [activeView, setActiveView] = useState('edges');

  // Data state
  const [summary, setSummary] = useState(null);
  const [edges, setEdges] = useState([]);
  const [hubs, setHubs] = useState([]);
  const [hanData, setHanData] = useState({ has_live_models: false, models: [], predictions: [] });

  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(50);
  const [totalRows, setTotalRows] = useState(0);
  const [totalPages, setTotalPages] = useState(1);

  const [loadingCatalog, setLoadingCatalog] = useState(true);
  const [loadingData, setLoadingData] = useState(false);
  const [exportBusy, setExportBusy] = useState('');
  const [scoringHan, setScoringHan] = useState(false);

  const fetchCatalog = useCallback(async () => {
    setLoadingCatalog(true);
    try {
      const res = await api.get('/gnn-records/quarters');
      const yrs = res.data.years || [];
      const qtrs = res.data.quarters || [];
      setYearsList(yrs);
      setQuartersList(qtrs);
      const isSpecial = quarter === 'ALL' || /^\d{4}_ALL$/.test(quarter);
      if (qtrs.length > 0 && !isSpecial && !qtrs.some(q => q.value === quarter)) {
        setSelectedYear(String(qtrs[0].year));
        setQuarter(qtrs[0].value);
      }
    } catch (err) {
      console.error('Failed to load GNN quarter catalog:', err);
      toast.error('Failed to load quarters for GNN Cleaned Records');
    } finally {
      setLoadingCatalog(false);
    }
  }, [cacheVersion]);

  useEffect(() => {
    fetchCatalog();
  }, [fetchCatalog]);

  useEffect(() => {
    const t = setTimeout(() => {
      setDebouncedSearch(searchInput.trim());
      setPage(1);
    }, 300);
    return () => clearTimeout(t);
  }, [searchInput]);

  const fetchSummary = useCallback(async () => {
    if (!quarter) return;
    try {
      const res = await api.get('/gnn-records/summary', { params: { quarter, age_group: ageGroup } });
      setSummary(res.data);
    } catch (err) {
      console.error('GNN summary error:', err);
    }
  }, [quarter, ageGroup, cacheVersion]);

  useEffect(() => {
    fetchSummary();
  }, [fetchSummary]);

  const fetchActiveData = useCallback(async () => {
    if (!quarter) return;
    setLoadingData(true);
    try {
      if (activeView === 'edges') {
        const res = await api.get('/gnn-records/edges', {
          params: {
            quarter,
            age_group: ageGroup,
            graph_mode: graphMode,
            signal_only: signalOnly,
            search: debouncedSearch || undefined,
            page,
            page_size: pageSize,
          },
        });
        setEdges(res.data.records || []);
        setTotalRows(res.data.total || 0);
        setTotalPages(res.data.total_pages || 1);
      } else if (activeView === 'emerging') {
        const res = await api.get('/gnn-records/emerging-drugs', {
          params: {
            quarter,
            age_group: ageGroup,
            search: debouncedSearch || undefined,
            page,
            page_size: pageSize,
          },
        });
        setHubs(res.data.hubs || []);
        setTotalRows(res.data.total || 0);
        setTotalPages(res.data.total_pages || 1);
      } else {
        const res = await api.get('/gnn-records/predictions', {
          params: { quarter, age_group: ageGroup, top_k: 50 },
        });
        setHanData(res.data || { has_live_models: false, models: [], predictions: [] });
        setTotalRows((res.data?.predictions || []).length);
        setTotalPages(1);
      }
    } catch (err) {
      console.error('GNN Cleaned Records fetch error:', err);
      const status = err.response?.status;
      const reason = (!err.response || status >= 502)
        ? 'Backend server unreachable on port 8000 — start uvicorn and retry.'
        : (err.response?.data?.detail || err.message);
      toast.error(`Failed to load GNN graph records: ${reason}`);
    } finally {
      setLoadingData(false);
    }
  }, [quarter, ageGroup, graphMode, signalOnly, debouncedSearch, page, pageSize, activeView, cacheVersion]);

  useEffect(() => {
    fetchActiveData();
  }, [fetchActiveData]);

  const handleYearChange = (newYear) => {
    setSelectedYear(newYear);
    setPage(1);
    if (newYear === 'ALL') {
      setQuarter('ALL');
    } else {
      const firstQ = quartersList.find(q => String(q.year) === String(newYear));
      setQuarter(firstQ ? firstQ.value : `${newYear}_ALL`);
    }
  };

  const filteredQuarters = selectedYear === 'ALL'
    ? quartersList
    : quartersList.filter(q => String(q.year) === String(selectedYear));

  // Optional 1-click live HANConv model scoring via existing /api/gnn/train endpoint
  const handleRunLiveHan = async () => {
    const targetBand = ageGroup === 'ALL' ? 'CHILD' : ageGroup;
    setScoringHan(true);
    const tid = toast.loading(`Scoring PediatricADRHAN (${targetBand} · ${quarter})...`);
    try {
      const res = await api.post(`/gnn/train/${targetBand}?epochs=80&quarter=${quarter}`, null, { timeout: 300000 });
      if (res.data?.status === 'completed') {
        toast.success(`HANConv scored (${targetBand} AUC: ${res.data.test_auc ?? 'n/a'})`, { id: tid });
        await fetchSummary();
        await fetchActiveData();
      } else {
        toast.error(res.data?.message || 'HANConv scoring did not complete', { id: tid });
      }
    } catch (err) {
      console.error('HANConv train error:', err);
      toast.error('HANConv scoring failed', { id: tid });
    } finally {
      setScoringHan(false);
    }
  };

  const handleExportPdf = async () => {
    setExportBusy('pdf');
    const tid = toast.loading(`Building ${paperSize} GNN Report PDF (${quarter} · ${ageGroup})...`);
    try {
      const res = await api.get('/gnn-records/export-pdf', {
        params: {
          quarter,
          age_group: ageGroup,
          paper: paperSize,
          graph_mode: graphMode,
          signal_only: signalOnly,
          search: debouncedSearch || undefined,
        },
        responseType: 'blob',
        timeout: 300000,
      });
      downloadBlob(res.data, `FAERS_GNN_Cleaned_Records_${quarter}_${ageGroup}_${paperSize}.pdf`);
      toast.success(`Downloaded GNN ${paperSize} PDF Report`, { id: tid });
    } catch (err) {
      console.error('GNN PDF export error:', err);
      toast.error('GNN PDF export failed', { id: tid });
    } finally {
      setExportBusy('');
    }
  };

  const handleExportFile = async (fmt) => {
    setExportBusy(fmt);
    try {
      const res = await api.get(`/gnn-records/export-${fmt}`, {
        params: {
          quarter,
          age_group: ageGroup,
          graph_mode: graphMode,
          signal_only: signalOnly,
          search: debouncedSearch || undefined,
        },
        responseType: 'blob',
        timeout: 300000,
      });
      downloadBlob(res.data, `FAERS_GNN_Cleaned_Records_${quarter}_${ageGroup}.${fmt}`);
      toast.success(`Downloaded GNN ${fmt.toUpperCase()} export`);
    } catch (err) {
      console.error(`GNN ${fmt} export error:`, err);
      toast.error(`GNN ${fmt.toUpperCase()} export failed`);
    } finally {
      setExportBusy('');
    }
  };

  const totalSignalsCatalog = quartersList.reduce((acc, q) => acc + (q.signal_count || 0), 0);

  return (
    <div className="space-y-5 animate-fade-in">
      {/* Header */}
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <div className="flex items-center gap-2.5">
            <h1 className="text-2xl font-bold gradient-text">GNN Cleaned Records</h1>
            <span className="stat-badge bg-neon-purple/15 text-purple-300 border border-neon-purple/30 font-mono">
              <ShieldCheck className="w-3.5 h-3.5" /> Graph Schema & Emerging Drugs
            </span>
          </div>
          <p className="text-sm text-gray-400 mt-1">
            Inspect & export clean GNN graph columns, Red vs. Indigo signal edges, PS/SS/C/I drug roles, QoQ emerging drugs, and HANConv predictions (2021Q1–2025Q4+)
          </p>
        </div>

        {/* Paper Format Switcher */}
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
          >
            A3 Landscape (Full Graph Cols)
          </button>
          <button
            type="button"
            onClick={() => setPaperSize('A4')}
            className={`px-3 py-1.5 rounded-lg text-xs font-semibold transition-all ${
              paperSize === 'A4'
                ? 'bg-pulse-600 text-white shadow shadow-pulse-600/30'
                : 'text-gray-400 hover:text-gray-200 hover:bg-surface-hover'
            }`}
          >
            A4 Landscape (Standard)
          </button>
        </div>
      </div>

      {/* GNN Input & Visual Schema Explainer Card */}
      <div className="glass-card px-4 py-3 border-neon-purple/30 bg-gradient-to-r from-indigo-950/40 via-surface-card to-purple-950/30 flex flex-wrap items-center justify-between gap-3 text-xs">
        <div className="flex items-center gap-2.5 text-gray-300">
          <GitBranch className="w-4 h-4 text-neon-purple flex-shrink-0" />
          <span>
            <strong className="text-purple-200">HeteroData Inputs Shown Here:</strong>{' '}
            Drug Nodes (<code className="text-neon-cyan">drugname_normalized + RxCUI + PS/SS/C/I roles</code>) →{' '}
            Edge Weight (<code className="text-neon-cyan">ln(1 + n11)</code>) →{' '}
            ADR Nodes (<code className="text-amber-300">MedDRA pt_term</code>) ·{' '}
            <span className="text-red-300 font-medium">Red Edge</span> = any PRR/ROR/IC₀₂₅/EB₀₅ gate met ·{' '}
            <span className="text-emerald-300 font-medium">Emerging Tag</span> = New or +50% QoQ surge vs prior quarter.
          </span>
        </div>
      </div>

      {/* 8 Audit KPI Cards */}
      {summary && (
        <div className="grid grid-cols-2 md:grid-cols-4 xl:grid-cols-8 gap-3">
          <div className="glass-card p-3">
            <p className="text-[11px] text-gray-400 uppercase tracking-wider">Total Edges</p>
            <p className="text-lg font-bold text-gray-100 mt-0.5 font-mono">{summary.total_edges.toLocaleString()}</p>
          </div>
          <div className="glass-card p-3">
            <p className="text-[11px] text-indigo-300 uppercase tracking-wider">Drug Nodes</p>
            <p className="text-lg font-bold text-indigo-200 mt-0.5 font-mono">{summary.drug_nodes.toLocaleString()}</p>
          </div>
          <div className="glass-card p-3">
            <p className="text-[11px] text-amber-300 uppercase tracking-wider">ADR Nodes</p>
            <p className="text-lg font-bold text-amber-200 mt-0.5 font-mono">{summary.adr_nodes.toLocaleString()}</p>
          </div>
          <div className="glass-card p-3 border-red-500/30">
            <p className="text-[11px] text-red-300 uppercase tracking-wider">Red Signal Edges</p>
            <p className="text-lg font-bold text-red-300 mt-0.5 font-mono">{summary.red_signal_edges.toLocaleString()}</p>
          </div>
          <div className="glass-card p-3">
            <p className="text-[11px] text-neon-cyan uppercase tracking-wider">Strict 4-Gate</p>
            <p className="text-lg font-bold text-neon-cyan mt-0.5 font-mono">{summary.strict_4gate_signals.toLocaleString()}</p>
          </div>
          <div className="glass-card p-3 border-emerald-500/30">
            <p className="text-[11px] text-emerald-300 uppercase tracking-wider">New Emerging Drugs</p>
            <p className="text-lg font-bold text-emerald-300 mt-0.5 font-mono">{summary.new_emerging_drugs.toLocaleString()}</p>
          </div>
          <div className="glass-card p-3">
            <p className="text-[11px] text-amber-300 uppercase tracking-wider">Fast-Rising (+50%)</p>
            <p className="text-lg font-bold text-amber-200 mt-0.5 font-mono">{summary.fast_rising_drugs.toLocaleString()}</p>
          </div>
          <div className="glass-card p-3 border-neon-purple/30">
            <p className="text-[11px] text-purple-300 uppercase tracking-wider">HANConv Novel</p>
            <p className="text-lg font-bold text-purple-300 mt-0.5 font-mono">{summary.han_predictions_count.toLocaleString()}</p>
          </div>
        </div>
      )}

      {/* Filter & Export Controls */}
      <div className="glass-card p-4 space-y-4">
        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-12 gap-3">
          <div className="lg:col-span-2">
            <label className="text-[11px] text-gray-400 uppercase tracking-wider block mb-1">Year (Auto)</label>
            <select
              value={selectedYear}
              onChange={(e) => handleYearChange(e.target.value)}
              disabled={loadingCatalog}
              className="select-field text-sm"
            >
              <option value="ALL">All Years ({yearsList.length})</option>
              {yearsList.map((y) => (
                <option key={y.year} value={String(y.year)}>
                  {y.year} ({y.quarter_count}Q)
                </option>
              ))}
            </select>
          </div>

          <div className="lg:col-span-3">
            <label className="text-[11px] text-gray-400 uppercase tracking-wider block mb-1">Quarter Dataset</label>
            <select
              value={quarter}
              onChange={(e) => { setQuarter(e.target.value); setPage(1); }}
              disabled={loadingCatalog}
              className="select-field text-sm"
            >
              {selectedYear === 'ALL' ? (
                <option value="ALL">
                  All {yearsList.length || 5} Years / {quartersList.length || 20}Q Pooled ({totalSignalsCatalog.toLocaleString()} signals)
                </option>
              ) : (
                <option value={`${selectedYear}_ALL`}>All {selectedYear} Pooled</option>
              )}
              {filteredQuarters.map((q) => (
                <option key={q.value} value={q.value}>
                  {q.value} — {q.signal_count.toLocaleString()} signals {q.gnn_trained ? '· GNN' : ''}
                </option>
              ))}
            </select>
          </div>

          <div className="lg:col-span-2">
            <label className="text-[11px] text-gray-400 uppercase tracking-wider block mb-1">ICH E11 Cohort</label>
            <select
              value={ageGroup}
              onChange={(e) => { setAgeGroup(e.target.value); setPage(1); }}
              className="select-field text-sm"
            >
              {AGE_OPTIONS.map((ag) => (
                <option key={ag} value={ag}>
                  {ag === 'ALL' ? 'All 4 Bands' : ag}
                </option>
              ))}
            </select>
          </div>

          <div className="lg:col-span-2">
            <label className="text-[11px] text-gray-400 uppercase tracking-wider block mb-1">Graph Scope</label>
            <select
              value={graphMode}
              onChange={(e) => { setGraphMode(e.target.value); setPage(1); }}
              className="select-field text-sm"
            >
              <option value="visual500">Top 500 Visual Graph</option>
              <option value="all">All Signal-Cache Edges</option>
            </select>
          </div>

          <div className="lg:col-span-3">
            <label className="text-[11px] text-gray-400 uppercase tracking-wider block mb-1">Search Drug or MedDRA ADR</label>
            <div className="relative">
              <Search className="w-4 h-4 text-gray-500 absolute left-3 top-1/2 -translate-y-1/2" />
              <input
                type="text"
                value={searchInput}
                onChange={(e) => setSearchInput(e.target.value)}
                placeholder="e.g. Dupixent, Xolair, Asthma..."
                className="input-field pl-9 pr-8 text-sm"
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

        {/* Sub-view Switcher + Export Toolbar */}
        <div className="pt-3 border-t border-surface-border/70 flex flex-wrap items-center justify-between gap-3">
          <div className="flex flex-wrap items-center gap-2">
            <div className="flex bg-surface-dark rounded-lg border border-surface-border p-0.5 text-xs">
              <button
                type="button"
                onClick={() => { setActiveView('edges'); setPage(1); }}
                className={`px-3 py-1.5 rounded-md font-medium flex items-center gap-1.5 transition-all ${
                  activeView === 'edges' ? 'bg-pulse-600 text-white' : 'text-gray-400 hover:text-gray-200'
                }`}
              >
                <Network className="w-3.5 h-3.5" /> Graph Edges & Signals
              </button>
              <button
                type="button"
                onClick={() => { setActiveView('emerging'); setPage(1); }}
                className={`px-3 py-1.5 rounded-md font-medium flex items-center gap-1.5 transition-all ${
                  activeView === 'emerging' ? 'bg-emerald-600 text-white' : 'text-gray-400 hover:text-gray-200'
                }`}
              >
                <TrendingUp className="w-3.5 h-3.5" /> Emerging Drugs & Hubs
              </button>
              <button
                type="button"
                onClick={() => { setActiveView('hanconv'); setPage(1); }}
                className={`px-3 py-1.5 rounded-md font-medium flex items-center gap-1.5 transition-all ${
                  activeView === 'hanconv' ? 'bg-purple-600 text-white' : 'text-gray-400 hover:text-gray-200'
                }`}
              >
                <Sparkles className="w-3.5 h-3.5" /> HANConv Novel Links ({summary?.han_predictions_count || 0})
              </button>
            </div>

            {activeView === 'edges' && (
              <label className="inline-flex items-center gap-1.5 text-xs text-gray-300 cursor-pointer select-none ml-1">
                <input
                  type="checkbox"
                  checked={signalOnly}
                  onChange={(e) => { setSignalOnly(e.target.checked); setPage(1); }}
                  className="rounded border-surface-border bg-surface-dark text-red-500 focus:ring-red-500"
                />
                Red Signal Edges Only
              </label>
            )}
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={handleRunLiveHan}
              disabled={scoringHan}
              className="btn-secondary flex items-center gap-1.5 text-xs py-2 px-3 border-purple-500/30 text-purple-300 hover:bg-purple-500/10"
              title="Run live PediatricADRHAN scoring on this quarter so Section 3 includes novel n11=0 leads"
            >
              {scoringHan ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Play className="w-3.5 h-3.5" />}
              Score Live HANConv ({ageGroup === 'ALL' ? 'CHILD' : ageGroup})
            </button>

            <button
              type="button"
              onClick={handleExportPdf}
              disabled={!!exportBusy}
              className="btn-primary flex items-center gap-1.5 text-xs py-2 px-3.5"
              title="Download full GNN Graph + Emerging Drugs + HANConv PDF report"
            >
              {exportBusy === 'pdf' ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Download className="w-3.5 h-3.5" />}
              Download GNN {paperSize} PDF Report
            </button>

            <button
              type="button"
              onClick={() => handleExportFile('xlsx')}
              disabled={!!exportBusy}
              className="btn-secondary flex items-center gap-1.5 text-xs py-2 px-3 border-emerald-500/30 text-emerald-300 hover:bg-emerald-500/10"
            >
              {exportBusy === 'xlsx' ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <FileSpreadsheet className="w-3.5 h-3.5" />}
              Excel (.xlsx)
            </button>

            <button
              type="button"
              onClick={() => handleExportFile('csv')}
              disabled={!!exportBusy}
              className="btn-secondary flex items-center gap-1.5 text-xs py-2 px-3 border-cyan-500/30 text-cyan-300 hover:bg-cyan-500/10"
            >
              {exportBusy === 'csv' ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Layers className="w-3.5 h-3.5" />}
              CSV
            </button>
          </div>
        </div>
      </div>

      {/* Interactive Table Container */}
      <div className="glass-card overflow-hidden">
        <div className="px-4 py-2.5 border-b border-surface-border flex flex-wrap items-center justify-between gap-3 bg-surface-dark/40 text-xs">
          <div className="flex items-center gap-3 text-gray-400">
            <span>
              Showing <strong className="text-gray-200 font-mono">
                {totalRows === 0 ? 0 : (activeView === 'hanconv' ? 1 : (page - 1) * pageSize + 1)}–{activeView === 'hanconv' ? totalRows : Math.min(page * pageSize, totalRows)}
              </strong> of <strong className="text-neon-cyan font-mono">{totalRows.toLocaleString()}</strong>
            </span>
            <button
              type="button"
              onClick={fetchActiveData}
              className="inline-flex items-center gap-1 text-gray-400 hover:text-pulse-300"
            >
              <RefreshCw className={`w-3.5 h-3.5 ${loadingData ? 'animate-spin' : ''}`} />
              Refresh
            </button>
          </div>

          {activeView !== 'hanconv' && (
            <div className="flex items-center gap-3">
              <select
                value={pageSize}
                onChange={(e) => { setPageSize(Number(e.target.value)); setPage(1); }}
                className="bg-surface-dark border border-surface-border rounded px-2 py-1 text-xs text-gray-200"
              >
                <option value={50}>50</option>
                <option value={100}>100</option>
                <option value={250}>250</option>
              </select>
              <div className="flex items-center gap-1.5">
                <button
                  type="button"
                  onClick={() => setPage((p) => Math.max(1, p - 1))}
                  disabled={page <= 1 || loadingData}
                  className="p-1.5 rounded border border-surface-border bg-surface-dark text-gray-300 disabled:opacity-40"
                >
                  <ChevronLeft className="w-3.5 h-3.5" />
                </button>
                <span className="font-mono text-gray-300 px-1.5">Page {page} / {totalPages}</span>
                <button
                  type="button"
                  onClick={() => setPage((p) => Math.min(totalPages, p + 1))}
                  disabled={page >= totalPages || loadingData}
                  className="p-1.5 rounded border border-surface-border bg-surface-dark text-gray-300 disabled:opacity-40"
                >
                  <ChevronRight className="w-3.5 h-3.5" />
                </button>
              </div>
            </div>
          )}
        </div>

        <div className="overflow-x-auto max-h-[60vh]">
          {activeView === 'edges' && (
            <table className="w-full text-left border-collapse text-xs">
              <thead className="sticky top-0 z-20 bg-surface-dark border-b border-surface-border">
                <tr className="text-[11px] text-gray-400 uppercase tracking-wider">
                  <th className="px-3 py-2.5">Quarter</th>
                  <th className="px-3 py-2.5">Cohort</th>
                  <th className="px-3 py-2.5">Drug Node [RxCUI]</th>
                  <th className="px-3 py-2.5">ADR Node (MedDRA PT)</th>
                  <th className="px-3 py-2.5 text-right">n11</th>
                  <th className="px-3 py-2.5 text-right">ln(1+n11)</th>
                  <th className="px-3 py-2.5">Roles (PS/SS/C/I)</th>
                  <th className="px-3 py-2.5 text-right">PRR (chi2)</th>
                  <th className="px-3 py-2.5 text-right">ROR [95% CI]</th>
                  <th className="px-3 py-2.5 text-right">IC025</th>
                  <th className="px-3 py-2.5 text-right">EBGM / EB05</th>
                  <th className="px-3 py-2.5">Graph Edge</th>
                  <th className="px-3 py-2.5">4-Gate</th>
                  <th className="px-3 py-2.5 text-right">Prev n11</th>
                  <th className="px-3 py-2.5">Emerging Status</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-surface-border/40">
                {loadingData && edges.length === 0 ? (
                  <tr><td colSpan={15} className="py-12 text-center text-gray-400"><Loader2 className="w-6 h-6 animate-spin mx-auto mb-2 text-pulse-400" />Loading GNN graph edges...</td></tr>
                ) : edges.length === 0 ? (
                  <tr><td colSpan={15} className="py-12 text-center text-gray-400">No GNN graph edges match this filter.</td></tr>
                ) : edges.map((r, i) => (
                  <tr key={`${r.age_group}-${r.drug_node}-${r.adr_node}-${i}`} className="hover:bg-pulse-600/10">
                    <td className="px-3 py-2 font-mono text-gray-300">{r.quarter_filter}</td>
                    <td className="px-3 py-2 font-mono text-pulse-300">{r.age_group}</td>
                    <td className="px-3 py-2">
                      <span className="font-semibold text-indigo-300">{r.drug_node}</span>
                      <span className="block text-[10px] font-mono text-gray-500">RxCUI: {r.rxcui}</span>
                    </td>
                    <td className="px-3 py-2 text-amber-200 max-w-[240px]">{r.adr_node}</td>
                    <td className="px-3 py-2 text-right font-mono font-bold text-gray-100">{r.n11_count.toLocaleString()}</td>
                    <td className="px-3 py-2 text-right font-mono text-gray-400">{r.gnn_edge_weight.toFixed(2)}</td>
                    <td className="px-3 py-2 font-mono text-[11px] text-gray-300 whitespace-nowrap">
                      {r.role_ps}/{r.role_ss}/{r.role_c}/{r.role_i}
                    </td>
                    <td className="px-3 py-2 text-right font-mono text-gray-200">{r.prr.toFixed(2)} <span className="text-gray-500">({r.prr_chi2.toFixed(0)})</span></td>
                    <td className="px-3 py-2 text-right font-mono text-gray-200 whitespace-nowrap">{r.ror.toFixed(2)} [{r.ror_ci_lower.toFixed(1)}–{r.ror_ci_upper.toFixed(1)}]</td>
                    <td className="px-3 py-2 text-right font-mono text-gray-200">{r.ic025.toFixed(2)}</td>
                    <td className="px-3 py-2 text-right font-mono text-gray-200 whitespace-nowrap">{r.ebgm.toFixed(2)} / {r.eb05.toFixed(2)}</td>
                    <td className="px-3 py-2 whitespace-nowrap">
                      <span className={`px-2 py-0.5 rounded-full text-[10px] font-semibold ${
                        r.graph_edge_type.startsWith('Red')
                          ? 'bg-red-500/20 text-red-300 border border-red-500/30'
                          : 'bg-indigo-500/20 text-indigo-300 border border-indigo-500/30'
                      }`}>
                        {r.graph_edge_type}
                      </span>
                    </td>
                    <td className="px-3 py-2 font-mono">
                      <span className={r.strict_4gate_signal ? 'text-emerald-300 font-bold' : 'text-gray-500'}>
                        {r.strict_4gate_signal ? 'TRUE' : 'false'}
                      </span>
                    </td>
                    <td className="px-3 py-2 text-right font-mono text-gray-400">
                      {r.prev_quarter_n11 === null ? '—' : r.prev_quarter_n11.toLocaleString()}
                    </td>
                    <td className="px-3 py-2 whitespace-nowrap">
                      <span className={`px-2 py-0.5 rounded-full text-[10px] font-medium ${EMERGING_BADGE[r.emerging_status] || 'bg-slate-600/20 text-gray-300'}`}>
                        {r.emerging_status}
                      </span>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}

          {activeView === 'emerging' && (
            <table className="w-full text-left border-collapse text-xs">
              <thead className="sticky top-0 z-20 bg-surface-dark border-b border-surface-border">
                <tr className="text-[11px] text-gray-400 uppercase tracking-wider">
                  <th className="px-3 py-2.5">Quarter</th>
                  <th className="px-3 py-2.5">Cohort</th>
                  <th className="px-3 py-2.5">Drug Node [RxCUI]</th>
                  <th className="px-3 py-2.5 text-right">ADR Degree</th>
                  <th className="px-3 py-2.5 text-right">Red Signals</th>
                  <th className="px-3 py-2.5 text-right">Strict 4-Gate</th>
                  <th className="px-3 py-2.5 text-right">Total n11</th>
                  <th className="px-3 py-2.5 text-right">Prev Qtr n11</th>
                  <th className="px-3 py-2.5 text-right">QoQ %</th>
                  <th className="px-3 py-2.5">Roles (PS/SS/C/I)</th>
                  <th className="px-3 py-2.5">Emerging Category</th>
                  <th className="px-3 py-2.5">Top Connected ADRs</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-surface-border/40">
                {loadingData && hubs.length === 0 ? (
                  <tr><td colSpan={12} className="py-12 text-center text-gray-400"><Loader2 className="w-6 h-6 animate-spin mx-auto mb-2 text-emerald-400" />Aggregating emerging drugs...</td></tr>
                ) : hubs.length === 0 ? (
                  <tr><td colSpan={12} className="py-12 text-center text-gray-400">No drug hub records found.</td></tr>
                ) : hubs.map((h, i) => (
                  <tr key={`${h.age_group}-${h.drug_node}-${i}`} className="hover:bg-emerald-500/10">
                    <td className="px-3 py-2 font-mono text-gray-300">{h.quarter_filter}</td>
                    <td className="px-3 py-2 font-mono text-pulse-300">{h.age_group}</td>
                    <td className="px-3 py-2">
                      <span className="font-semibold text-indigo-300">{h.drug_node}</span>
                      <span className="block text-[10px] font-mono text-gray-500">RxCUI: {h.rxcui}</span>
                    </td>
                    <td className="px-3 py-2 text-right font-mono text-gray-200">{h.adr_degree.toLocaleString()}</td>
                    <td className="px-3 py-2 text-right font-mono text-red-300 font-semibold">{h.red_signal_edges.toLocaleString()}</td>
                    <td className="px-3 py-2 text-right font-mono text-neon-cyan">{h.strict_signal_edges.toLocaleString()}</td>
                    <td className="px-3 py-2 text-right font-mono font-bold text-gray-100">{h.total_n11_links.toLocaleString()}</td>
                    <td className="px-3 py-2 text-right font-mono text-gray-400">{h.prev_quarter_n11 === null ? '—' : h.prev_quarter_n11.toLocaleString()}</td>
                    <td className="px-3 py-2 text-right font-mono">
                      {h.emerging_category.startsWith('NEW')
                        ? <span className="text-emerald-300 font-bold">NEW</span>
                        : h.qoq_growth_pct === null ? '—' : <span className={h.qoq_growth_pct >= 50 ? 'text-amber-300 font-bold' : 'text-gray-300'}>{h.qoq_growth_pct > 0 ? `+${h.qoq_growth_pct}%` : `${h.qoq_growth_pct}%`}</span>}
                    </td>
                    <td className="px-3 py-2 font-mono text-[11px] text-gray-300 whitespace-nowrap">
                      {h.role_ps}/{h.role_ss}/{h.role_c}/{h.role_i}
                    </td>
                    <td className="px-3 py-2 whitespace-nowrap">
                      <span className={`px-2 py-0.5 rounded-full text-[10px] font-medium ${EMERGING_BADGE[h.emerging_category] || 'bg-slate-600/20 text-gray-300'}`}>
                        {h.emerging_category}
                      </span>
                    </td>
                    <td className="px-3 py-2 text-gray-300 max-w-[360px] leading-relaxed">{h.top_linked_adrs || '—'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}

          {activeView === 'hanconv' && (
            <div className="p-4 space-y-4">
              {!hanData.has_live_models || hanData.predictions.length === 0 ? (
                <div className="py-10 text-center space-y-3">
                  <Sparkles className="w-8 h-8 text-purple-400 mx-auto opacity-80" />
                  <p className="text-sm text-gray-300">
                    No live <code className="text-purple-300">PediatricADRHAN</code> session weights are currently in memory for{' '}
                    <strong>{quarter} ({ageGroup})</strong>.
                  </p>
                  <p className="text-xs text-gray-500 max-w-xl mx-auto">
                    Click <strong>Score Live HANConv</strong> above to compute real PyTorch Geometric unreported drug–ADR hypotheses (n11 = 0) and embed them into your PDF &amp; Excel exports.
                  </p>
                </div>
              ) : (
                <table className="w-full text-left border-collapse text-xs">
                  <thead className="bg-surface-dark border-b border-surface-border">
                    <tr className="text-[11px] text-gray-400 uppercase tracking-wider">
                      <th className="px-3 py-2.5">Age Cohort</th>
                      <th className="px-3 py-2.5">Drug Node</th>
                      <th className="px-3 py-2.5">Predicted Unreported ADR (n11=0)</th>
                      <th className="px-3 py-2.5 text-right">HANConv Confidence</th>
                      <th className="px-3 py-2.5">Model Session Key</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-surface-border/40">
                    {hanData.predictions.map((p, i) => (
                      <tr key={i} className="hover:bg-purple-500/10">
                        <td className="px-3 py-2 font-mono text-pulse-300">{p.age_group}</td>
                        <td className="px-3 py-2 font-semibold text-indigo-300">{p.drug}</td>
                        <td className="px-3 py-2 text-amber-200">{p.adr}</td>
                        <td className="px-3 py-2 text-right font-mono font-bold text-purple-300">{(p.confidence * 100).toFixed(2)}%</td>
                        <td className="px-3 py-2 font-mono text-gray-400">{p.model_key}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
