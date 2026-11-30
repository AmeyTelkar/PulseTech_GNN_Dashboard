import { create } from 'zustand';
import { cachedGet, clearApiCache } from '../api/client';

function computeNextUploadTarget(loadedQuarters) {
  if (!loadedQuarters || loadedQuarters.length === 0) {
    return { year: new Date().getFullYear(), quarter: 'Q1' };
  }
  const sorted = [...loadedQuarters]
    .map((q) => q.value)
    .filter((v) => /^\d{4}Q[1-4]$/.test(v))
    .sort();
  if (sorted.length === 0) {
    return { year: new Date().getFullYear(), quarter: 'Q1' };
  }
  const latest = sorted[sorted.length - 1];
  const yr = parseInt(latest.slice(0, 4), 10);
  const qn = parseInt(latest.slice(5), 10);
  return qn < 4 ? { year: yr, quarter: `Q${qn + 1}` } : { year: yr + 1, quarter: 'Q1' };
}

const useUploadStore = create((set, get) => ({
  // ── Upload state ─────────────────────────────────────────
  files: {},
  quarter: 'Q1',
  year: new Date().getFullYear(),
  hasManualTarget: false,
  taskId: null,
  previewStats: null,
  status: 'idle',
  error: null,
  sessionId: null,

  setFile: (fileType, file) =>
    set((state) => ({
      files: { ...state.files, [fileType]: file },
    })),

  removeFile: (fileType) =>
    set((state) => {
      const files = { ...state.files };
      delete files[fileType];
      return { files };
    }),

  setQuarter: (quarter) => set({ quarter, hasManualTarget: true }),
  setYear: (year) => set({ year, hasManualTarget: true }),
  setTaskId: (taskId) => set({ taskId }),
  setPreviewStats: (previewStats) => set({ previewStats }),
  setStatus: (status) => set({ status }),
  setError: (error) => set({ error }),
  setSessionId: (sessionId) => set({ sessionId }),

  reset: () => {
    const nextTarget = computeNextUploadTarget(get().loadedQuarters);
    set({
      files: {},
      quarter: nextTarget.quarter,
      year: nextTarget.year,
      hasManualTarget: false,
      taskId: null,
      previewStats: null,
      status: 'idle',
      error: null,
      sessionId: null,
    });
  },

  getQuarterString: () => {
    const state = get();
    return `${state.year}${state.quarter}`;
  },

  getFileCount: () => {
    return Object.keys(get().files).length;
  },

  // ── Global Quarter Selection (drives all dashboard pages) ──
  selectedYear: 'ALL',
  selectedQuarter: 'ALL',
  loadedYears: [],
  loadedQuarters: [],
  yearsSummary: null,
  cacheVersion: 0,

  invalidateCaches: () => {
    clearApiCache();
    set((s) => ({ cacheVersion: s.cacheVersion + 1 }));
  },

  setSelectedYear: (year) => {
    set({ selectedYear: year, selectedQuarter: 'ALL' });
  },

  setSelectedQuarter: (q) => set({ selectedQuarter: q }),

  fetchLoadedYears: async (forceRefresh = false) => {
    try {
      const res = await cachedGet('/demographics/years', {}, { forceRefresh });
      set({
        loadedYears: res.data.years || [],
        yearsSummary: res.data.summary || null,
      });
    } catch (err) {
      console.error('Failed to fetch years:', err);
    }
  },

  fetchLoadedQuarters: async (forceRefresh = false) => {
    try {
      const res = await cachedGet('/demographics/quarters', {}, { forceRefresh });
      const quarters = res.data.quarters || [];
      const { hasManualTarget, files } = get();
      const updates = { loadedQuarters: quarters };
      if (!hasManualTarget && Object.keys(files).length === 0) {
        const nextTarget = computeNextUploadTarget(quarters);
        updates.year = nextTarget.year;
        updates.quarter = nextTarget.quarter;
      }
      set(updates);
    } catch (err) {
      console.error('Failed to fetch quarters:', err);
    }
  },

  getActiveQuarterFilter: () => {
    const { selectedYear, selectedQuarter } = get();
    if (selectedYear === 'ALL') return 'ALL';
    if (selectedQuarter === 'ALL') return `${selectedYear}_ALL`;
    return selectedQuarter;
  },

  getQuarterLabel: () => {
    const { selectedYear, selectedQuarter, loadedQuarters } = get();
    if (selectedYear === 'ALL') return 'All Years / All Quarters';
    if (selectedQuarter === 'ALL') return `All Quarters in ${selectedYear}`;
    const q = loadedQuarters.find((q) => q.value === selectedQuarter);
    return q ? q.label : selectedQuarter;
  },
}));

export default useUploadStore;
