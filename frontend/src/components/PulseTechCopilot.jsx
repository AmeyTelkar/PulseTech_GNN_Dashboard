import { useState, useEffect, useRef, useCallback } from 'react';
import { useLocation, useNavigate } from 'react-router-dom';
import {
  Bot, X, Send, Paperclip, Maximize2, Minimize2, RotateCcw,
  Download, FileText, Sparkles, Database, ExternalLink, Mic, MicOff,
  Loader2, ChevronRight, Eye, ShieldCheck, Image as ImageIcon,
} from 'lucide-react';
import toast from 'react-hot-toast';
import api from '../api/client';
import useUploadStore from '../store/uploadStore';

function triggerBlobDownload(blob, filename) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  setTimeout(() => URL.revokeObjectURL(url), 20000);
}

function renderInlineMarkdown(text) {
  const segments = String(text || '').split(/(\*\*[^*]+\*\*|\*[^*\n]+\*|`[^`]+`)/g);
  return segments.map((seg, j) => {
    if (seg.startsWith('**') && seg.endsWith('**')) {
      return <strong key={j} className="text-white font-semibold">{seg.slice(2, -2)}</strong>;
    }
    if (seg.startsWith('*') && seg.endsWith('*') && seg.length > 2) {
      return <em key={j} className="text-slate-300 italic">{seg.slice(1, -1)}</em>;
    }
    if (seg.startsWith('`') && seg.endsWith('`')) {
      return (
        <code key={j} className="px-1 py-0.5 mx-0.5 rounded bg-slate-900 border border-slate-700/70 text-cyan-300 font-mono text-[11px]">
          {seg.slice(1, -1)}
        </code>
      );
    }
    return <span key={j}>{seg}</span>;
  });
}

function FormattedAnswer({ text }) {
  const rawLines = String(text || '').split('\n');
  const blocks = [];
  let i = 0;

  while (i < rawLines.length) {
    const line = rawLines[i];
    const trimmed = line.trim();

    if (!trimmed) {
      blocks.push(<div key={`sp_${i}`} className="h-1" />);
      i++;
      continue;
    }

    // Markdown table block
    if (trimmed.startsWith('|') && trimmed.endsWith('|')) {
      const tableLines = [];
      while (i < rawLines.length && rawLines[i].trim().startsWith('|') && rawLines[i].trim().endsWith('|')) {
        tableLines.push(rawLines[i].trim());
        i++;
      }
      const parsedRows = tableLines
        .filter((l) => !/^\|[\s:-]+\|$/.test(l.replace(/\|[\s:-]+/g, '|---')))
        .map((l) => l.slice(1, -1).split('|').map((c) => c.trim()));
      if (parsedRows.length >= 1) {
        const [hdr, ...bodyRows] = parsedRows;
        blocks.push(
          <div key={`tbl_${i}`} className="my-1.5 overflow-x-auto rounded-lg border border-slate-700/80">
            <table className="w-full text-left text-[11px] border-collapse">
              <thead>
                <tr className="bg-slate-900/90 text-cyan-300 font-semibold border-b border-slate-700">
                  {hdr.map((c, ci) => <th key={ci} className="px-2 py-1">{renderInlineMarkdown(c)}</th>)}
                </tr>
              </thead>
              <tbody>
                {bodyRows.map((row, ri) => (
                  <tr key={ri} className="border-b border-slate-800/70 last:border-0">
                    {row.map((c, ci) => <td key={ci} className="px-2 py-1 text-slate-200">{renderInlineMarkdown(c)}</td>)}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        );
      }
      continue;
    }

    // Headings (# .. ######)
    const hMatch = trimmed.match(/^(#{1,6})\s+(.+)$/);
    if (hMatch) {
      const level = hMatch[1].length;
      const cls = level <= 3
        ? 'pt-1.5 text-[13px] font-bold text-cyan-300 tracking-wide border-b border-slate-700/60 pb-0.5'
        : 'pt-1 text-[12px] font-semibold text-indigo-300 tracking-wide';
      blocks.push(
        <h4 key={`h_${i}`} className={cls}>
          {renderInlineMarkdown(hMatch[2])}
        </h4>
      );
      i++;
      continue;
    }

    // Bullet item (- or *)
    if (/^[-*•]\s+/.test(trimmed)) {
      const body = trimmed.replace(/^[-*•]\s+/, '');
      blocks.push(
        <div key={`b_${i}`} className="flex items-start gap-2 pl-1">
          <span className="mt-1.5 w-1.5 h-1.5 rounded-full bg-cyan-400 shrink-0" />
          <div className="flex-1 leading-relaxed">{renderInlineMarkdown(body)}</div>
        </div>
      );
      i++;
      continue;
    }

    // Numbered list item (1. )
    const nMatch = trimmed.match(/^(\d+\.)\s+(.+)$/);
    if (nMatch) {
      blocks.push(
        <div key={`n_${i}`} className="flex items-start gap-2 pl-1">
          <span className="font-mono text-indigo-300 font-semibold text-[11px] mt-0.5 shrink-0">{nMatch[1]}</span>
          <div className="flex-1 leading-relaxed">{renderInlineMarkdown(nMatch[2])}</div>
        </div>
      );
      i++;
      continue;
    }

    blocks.push(
      <p key={`p_${i}`} className="leading-relaxed">
        {renderInlineMarkdown(trimmed)}
      </p>
    );
    i++;
  }

  return <div className="space-y-1.5 text-[12.5px] text-slate-200">{blocks}</div>;
}

function PatientAuditCard({ audit }) {
  const [showSteps, setShowSteps] = useState(true);
  if (!audit?.record_27_cols) return null;
  const r = audit.record_27_cols;
  return (
    <div className="mt-2.5 rounded-xl bg-slate-900/90 border border-cyan-500/30 p-3 text-xs space-y-2">
      <div className="flex flex-wrap items-center justify-between gap-1.5 border-b border-slate-800 pb-2">
        <div className="flex items-center gap-1.5">
          <Database className="w-3.5 h-3.5 text-cyan-400" />
          <span className="font-mono font-semibold text-cyan-300">caseid {r.caseid}</span>
          <span className="text-slate-500 font-mono text-[11px]">pid:{r.primaryid}</span>
        </div>
        <div className="flex items-center gap-1">
          <span className="px-1.5 py-0.5 rounded bg-indigo-500/20 text-indigo-300 font-mono text-[10px]">{r.source_quarter}</span>
          <span className="px-1.5 py-0.5 rounded bg-emerald-500/20 text-emerald-300 font-mono text-[10px]">{r.age_group}</span>
          {r.is_superseded ? (
            <span className="px-1.5 py-0.5 rounded bg-rose-500/20 text-rose-300 font-mono text-[10px]">Superseded</span>
          ) : (
            <span className="px-1.5 py-0.5 rounded bg-cyan-500/20 text-cyan-300 font-mono text-[10px]">Active</span>
          )}
        </div>
      </div>

      <div className="grid grid-cols-2 gap-1.5 text-[11px] text-slate-300">
        <div><span className="text-slate-500">Age:</span> {r.age_raw ?? 'NULL'} {r.age_cod || ''} &rarr; <span className="text-white">{r.age_years ?? 'UNK'} yr</span> {r.is_age_imputed ? '(imputed)' : ''}</div>
        <div><span className="text-slate-500">Sex / Wt:</span> {r.sex || 'NULL'} / {r.weight_kg ? `${r.weight_kg} kg` : 'NULL'}</div>
        <div className="col-span-2 truncate"><span className="text-slate-500">PS Drugs:</span> <span className="text-cyan-200">{r.cleaned_ps_drugs || r.raw_ps_drugs || 'None'}</span></div>
        <div className="col-span-2 truncate"><span className="text-slate-500">Reactions:</span> <span className="text-amber-200">{r.cleaned_reactions || 'None'}</span></div>
        <div className="col-span-2 truncate"><span className="text-slate-500">Outcomes:</span> <span className="text-rose-200">{r.cleaned_outcomes || 'None'}</span></div>
      </div>

      <button
        type="button"
        onClick={() => setShowSteps((v) => !v)}
        className="flex items-center gap-1 text-[11px] font-medium text-indigo-300 hover:text-indigo-200"
      >
        <ChevronRight className={`w-3 h-3 transition-transform ${showSteps ? 'rotate-90' : ''}`} />
        13-Step Cleaning Trace ({audit.cleaning_lineage_13_steps?.length || 0} stages)
      </button>

      {showSteps && (
        <div className="space-y-1 pl-2 border-l border-indigo-500/30">
          {(audit.cleaning_lineage_13_steps || []).map((st, idx) => (
            <div key={idx} className="text-[11px] text-slate-300 leading-snug">
              <span className="text-indigo-300 font-semibold">{st.step}: </span>
              <span>{st.detail}</span>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

export default function PulseTechCopilot() {
  const [isOpen, setIsOpen] = useState(false);
  const [isExpanded, setIsExpanded] = useState(false);
  const [statusMeta, setStatusMeta] = useState(null);
  const [input, setInput] = useState('');
  const [busy, setBusy] = useState(false);
  const [pdfBusy, setPdfBusy] = useState(false);
  const [listening, setListening] = useState(false);

  // Draggable viewport coordinates for compact circle button & opened chat window
  const clampBtnPos = useCallback((x, y) => {
    const w = typeof window !== 'undefined' ? window.innerWidth : 1280;
    const h = typeof window !== 'undefined' ? window.innerHeight : 800;
    return {
      x: Math.max(10, Math.min(x, Math.max(10, w - 66))),
      y: Math.max(10, Math.min(y, Math.max(10, h - 66))),
    };
  }, []);

  const clampWinPos = useCallback((x, y, winW = 445, winH = 680) => {
    const vw = typeof window !== 'undefined' ? window.innerWidth : 1280;
    const vh = typeof window !== 'undefined' ? window.innerHeight : 800;
    const effW = Math.min(winW, Math.round(vw * 0.96));
    const effH = Math.min(winH, Math.round(vh * 0.86));
    return {
      x: Math.max(8, Math.min(x, Math.max(8, vw - effW - 8))),
      y: Math.max(8, Math.min(y, Math.max(8, vh - effH - 8))),
    };
  }, []);

  const [btnPos, setBtnPos] = useState(() => {
    if (typeof window === 'undefined') return { x: 1180, y: 680 };
    try {
      const saved = JSON.parse(localStorage.getItem('pt_copilot_btn_pos') || 'null');
      if (saved && typeof saved.x === 'number' && typeof saved.y === 'number') {
        return {
          x: Math.max(10, Math.min(saved.x, window.innerWidth - 66)),
          y: Math.max(10, Math.min(saved.y, window.innerHeight - 66)),
        };
      }
    } catch {}
    return { x: window.innerWidth - 82, y: window.innerHeight - 98 };
  });

  const [winPos, setWinPos] = useState(() => {
    if (typeof window === 'undefined') return { x: 800, y: 120 };
    return {
      x: Math.max(8, window.innerWidth - 462),
      y: Math.max(16, window.innerHeight - Math.min(720, Math.round(window.innerHeight * 0.82)) - 34),
    };
  });

  const [isDragging, setIsDragging] = useState(false);
  const dragRef = useRef(null);
  const drawerRef = useRef(null);

  const [activePdf, setActivePdf] = useState(null); // { doc_id, filename, total_pages, blobUrl, sample_ids }
  const [showPdfPane, setShowPdfPane] = useState(false);
  const [pendingAttachments, setPendingAttachments] = useState([]); // [{ id, file, kind: 'pdf'|'image', name, size, previewUrl }]
  const [isDragOver, setIsDragOver] = useState(false);

  const [messages, setMessages] = useState([
    {
      id: 'welcome',
      role: 'assistant',
      provider: 'ready',
      text: (
        'Hello! I am your **PulseTech AI Copilot** (`2021Q1–2025Q4` & upcoming quarters).\n'
        + '- Ask about **any quarter or tab** (metrics, PRR/ROR/IC025/EBGM, GNN `HANConv` AUC, or **Raw Files**)\n'
        + '- Give me any **`caseid` or `primaryid`** to inspect all **27 cleaned columns + how Steps 1–13 cleaned it**\n'
        + '- Say **"Download 2021Q1 CHILD Cleaned PDF"** or **"Open Raw Files"** and I will execute it for you\n'
        + '- Attach **PDFs + single or multiple images/screenshots** (via clip, drag-drop, or `Ctrl+V` paste), type your question, and send — just like ChatGPT.'
      ),
      sources: ['PostgreSQL Live', 'BM25 System Docs', 'Multimodal PDF + Images'],
      suggestions: [
        'Explain this current page',
        'Explain caseid 13158340 and how it was cleaned',
        'Download 2021Q1 CHILD Cleaned A3 PDF',
        'Open Raw Files tab for 2021Q1 DEMO',
      ],
    },
  ]);

  const location = useLocation();
  const navigate = useNavigate();
  const { selectedYear, selectedQuarter, setSelectedYear, setSelectedQuarter } = useUploadStore();

  const endRef = useRef(null);
  const fileInputRef = useRef(null);
  const textareaRef = useRef(null);
  const recRef = useRef(null);

  useEffect(() => {
    const onResize = () => {
      setBtnPos((p) => clampBtnPos(p.x, p.y));
      setWinPos((p) => {
        const rect = drawerRef.current?.getBoundingClientRect();
        return clampWinPos(p.x, p.y, rect?.width || 445, rect?.height || 660);
      });
    };
    window.addEventListener('resize', onResize);
    return () => window.removeEventListener('resize', onResize);
  }, [clampBtnPos, clampWinPos]);

  useEffect(() => {
    if (!isOpen) return;
    const rect = drawerRef.current?.getBoundingClientRect();
    setWinPos((p) => clampWinPos(p.x, p.y, rect?.width || (isExpanded ? 680 : 445), rect?.height || 680));
  }, [isOpen, isExpanded, showPdfPane, clampWinPos]);

  useEffect(() => {
    const onPointerMove = (e) => {
      const d = dragRef.current;
      if (!d) return;
      const dx = e.clientX - d.startX;
      const dy = e.clientY - d.startY;
      if (Math.hypot(dx, dy) > 5) d.moved = true;
      if (d.target === 'btn') {
        const next = clampBtnPos(d.origX + dx, d.origY + dy);
        setBtnPos(next);
      } else if (d.target === 'win') {
        const rect = drawerRef.current?.getBoundingClientRect();
        const next = clampWinPos(d.origX + dx, d.origY + dy, rect?.width || 445, rect?.height || 660);
        setWinPos(next);
      }
    };
    const onPointerUp = () => {
      const d = dragRef.current;
      if (!d) return;
      if (d.target === 'btn') {
        if (d.moved) {
          setBtnPos((curr) => {
            try { localStorage.setItem('pt_copilot_btn_pos', JSON.stringify(curr)); } catch {}
            return curr;
          });
        } else {
          // Open drawer neatly anchored relative to current circle corner
          const vw = window.innerWidth;
          const vh = window.innerHeight;
          const targetW = isExpanded ? 680 : 445;
          const targetH = Math.min(720, Math.round(vh * 0.82));
          const openX = d.origX > vw / 2 ? Math.max(8, d.origX + 56 - targetW) : d.origX;
          const openY = Math.max(12, Math.min(vh - targetH - 12, d.origY - targetH + 56));
          setWinPos(clampWinPos(openX, openY, targetW, targetH));
          setIsOpen(true);
        }
      }
      dragRef.current = null;
      setIsDragging(false);
    };
    window.addEventListener('pointermove', onPointerMove);
    window.addEventListener('pointerup', onPointerUp);
    window.addEventListener('pointercancel', onPointerUp);
    return () => {
      window.removeEventListener('pointermove', onPointerMove);
      window.removeEventListener('pointerup', onPointerUp);
      window.removeEventListener('pointercancel', onPointerUp);
    };
  }, [clampBtnPos, clampWinPos, isExpanded]);

  useEffect(() => {
    const onKey = (e) => {
      if (e.key === 'Escape' && isOpen) setIsOpen(false);
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [isOpen]);

  useEffect(() => {
    if (isOpen && !statusMeta) {
      api.get('/chatbot/status')
        .then((res) => setStatusMeta(res.data))
        .catch(() => {});
    }
  }, [isOpen, statusMeta]);

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [messages, busy, isOpen]);

  useEffect(() => {
    return () => {
      if (activePdf?.blobUrl) URL.revokeObjectURL(activePdf.blobUrl);
    };
  }, [activePdf]);

  const bindPdfBlobForLiveInspection = useCallback(async (blob, filename) => {
    const blobUrl = URL.createObjectURL(blob);
    setActivePdf((prev) => {
      if (prev?.blobUrl) URL.revokeObjectURL(prev.blobUrl);
      return { doc_id: null, filename, total_pages: null, blobUrl, sample_ids: [] };
    });
    if (blob.size <= 18 * 1024 * 1024) {
      try {
        const fd = new FormData();
        fd.append('file', blob, filename);
        fd.append('question', 'List key metadata and sample IDs.');
        fd.append('current_route', location.pathname);
        fd.append('selected_year', String(selectedYear));
        fd.append('selected_quarter', String(selectedQuarter));
        const res = await api.post('/chatbot/inspect-pdf', fd, {
          headers: { 'Content-Type': 'multipart/form-data' },
        });
        if (res.data?.pdf_meta) {
          setActivePdf((prev) => ({
            ...(prev || {}),
            ...res.data.pdf_meta,
            blobUrl,
          }));
        }
      } catch {
        // Preview still works cleanly via blobUrl even if server re-parse skipped
      }
    }
    setIsExpanded(true);
    setShowPdfPane(true);
  }, [location.pathname, selectedYear, selectedQuarter]);

  const runDownloadAction = useCallback(async (action) => {
    const { kind, params = {}, filename = 'PulseTech_Export' } = action;
    const toastId = toast.loading(`Copilot preparing ${filename}...`);
    try {
      let blob = null;

      if (kind === 'report_pdf') {
        const res = await api.get('/reports/export-pdf', {
          params: { quarter: params.quarter || undefined, age_group: params.age_group || undefined },
          responseType: 'blob',
        });
        blob = res.data;
      } else if (kind === 'raw_pdf_view') {
        const res = await api.get('/raw-files/export-pdf-view', {
          params: {
            quarter: params.quarter || '2021Q1',
            table: params.table || 'DEMO',
            paper: params.paper || 'A3',
            limit: params.limit || 250,
            offset: params.offset || 0,
          },
          responseType: 'blob',
        });
        blob = res.data;
      } else if (kind === 'gnn_pdf' || kind === 'gnn_xlsx' || kind === 'gnn_csv') {
        const ep = kind === 'gnn_pdf' ? '/gnn-records/export-pdf' : (kind === 'gnn_xlsx' ? '/gnn-records/export-xlsx' : '/gnn-records/export-csv');
        const res = await api.get(ep, { params, responseType: 'blob' });
        blob = res.data;
      } else if (kind === 'cleaned_pdf_view') {
        const res = await api.get('/cleaned-datasets/export-pdf-view', {
          params: { quarter: params.quarter, scope: params.scope, paper: params.paper || 'A3' },
          responseType: 'blob',
        });
        blob = res.data;
      } else if (kind === 'cleaned_csv') {
        const res = await api.get('/cleaned-datasets/export-csv', {
          params: { quarter: params.quarter, scope: params.scope },
          responseType: 'blob',
        });
        blob = res.data;
      } else if (kind === 'cleaned_pdf_full' || kind === 'cleaned_xlsx_full') {
        const startRes = await api.post('/cleaned-datasets/export-jobs', {
          quarter: params.quarter || '2021Q1',
          scope: params.scope || 'resolved',
          paper: params.paper || 'A3',
          fmt: kind === 'cleaned_xlsx_full' ? 'xlsx' : 'pdf',
        });
        const jobId = startRes.data.job_id;
        for (let attempt = 0; attempt < 90; attempt++) {
          await new Promise((r) => setTimeout(r, 1500));
          const st = await api.get(`/cleaned-datasets/export-jobs/${jobId}`);
          if (st.data.status === 'completed') {
            const dl = await api.get(`/cleaned-datasets/export-jobs/${jobId}/download`, { responseType: 'blob' });
            blob = dl.data;
            break;
          }
          if (st.data.status === 'failed') {
            throw new Error(st.data.error || 'Export job failed');
          }
        }
        if (!blob) throw new Error('Export job timed out; check Cleaned Datasets tab.');
      } else if (kind === 'signals_csv') {
        const res = await api.get('/signals/compute', {
          params: {
            quarter: params.quarter && params.quarter !== 'ALL' ? params.quarter : undefined,
            age_group: params.age_group || undefined,
            min_n: 3,
            limit: 1000,
          },
        });
        const rows = Array.isArray(res.data) ? res.data : [];
        const csvCell = (v) => `"${String(v ?? '').replace(/"/g, '""')}"`;
        const hdr = ['Drug', 'ADR', 'Age Group', 'N11', 'PRR', 'ROR', 'IC025', 'EBGM', 'EB05', 'Signal'];
        const csv = [hdr, ...rows.map((s) => [s.drugname_normalized, s.pt_term, s.age_group, s.n11, s.prr, s.ror, s.ic025, s.ebgm, s.eb05, s.is_signal])]
          .map((r) => r.map(csvCell).join(',')).join('\n');
        blob = new Blob([csv], { type: 'text/csv;charset=utf-8' });
      }

      if (blob) {
        triggerBlobDownload(blob, filename);
        toast.success(`Downloaded ${filename}`, { id: toastId });
        if (filename.toLowerCase().endsWith('.pdf')) {
          await bindPdfBlobForLiveInspection(blob, filename);
        }
      } else {
        toast.dismiss(toastId);
      }
    } catch (err) {
      toast.error(err?.response?.data?.detail || err?.message || 'Download failed', { id: toastId });
    }
  }, [bindPdfBlobForLiveInspection]);

  const executeActions = useCallback(async (actions = []) => {
    for (const act of actions) {
      if (act.type === 'SET_GLOBAL_FILTER') {
        const yrVal = act.year === 'ALL' ? 'ALL' : parseInt(act.year, 10);
        setSelectedYear(Number.isNaN(yrVal) ? 'ALL' : yrVal);
        setSelectedQuarter(act.quarter || 'ALL');
      } else if (act.type === 'NAVIGATE' && act.path) {
        navigate(act.path);
      } else if (act.type === 'DOWNLOAD_EXPORT') {
        await runDownloadAction(act);
      }
    }
  }, [navigate, runDownloadAction, setSelectedYear, setSelectedQuarter]);

  const stageAttachments = useCallback((fileList) => {
    const incoming = Array.from(fileList || []);
    if (!incoming.length) return;
    const valid = [];
    for (const file of incoming) {
      const lower = (file.name || '').toLowerCase();
      const isPdf = lower.endsWith('.pdf') || file.type === 'application/pdf';
      const isImg = /\.(png|jpe?g|webp|gif|bmp)$/i.test(lower) || (file.type || '').startsWith('image/');
      if (!isPdf && !isImg) {
        toast.error(`Unsupported file "${file.name}". Attach PDF or PNG/JPG/WEBP images.`);
        continue;
      }
      if (isPdf && file.size > 18 * 1024 * 1024) {
        toast.error(`PDF "${file.name}" exceeds 18 MB limit.`);
        continue;
      }
      if (isImg && file.size > 12 * 1024 * 1024) {
        toast.error(`Image "${file.name}" exceeds 12 MB limit.`);
        continue;
      }
      valid.push({
        id: `att_${Date.now()}_${Math.random().toString(36).slice(2, 7)}`,
        file,
        kind: isPdf ? 'pdf' : 'image',
        name: file.name || (isImg ? `pasted-image-${Date.now()}.png` : 'report.pdf'),
        size: file.size,
        previewUrl: URL.createObjectURL(file),
      });
    }
    if (!valid.length) return;
    setPendingAttachments((prev) => {
      const merged = [...prev, ...valid];
      if (merged.length > 8) {
        toast.error('Maximum 8 attachments allowed per message.');
        merged.slice(8).forEach((item) => URL.revokeObjectURL(item.previewUrl));
        return merged.slice(0, 8);
      }
      return merged;
    });
    setTimeout(() => textareaRef.current?.focus(), 40);
  }, []);

  const removePendingAttachment = useCallback((attId) => {
    setPendingAttachments((prev) => prev.filter((item) => item.id !== attId));
  }, []);

  const sendMessage = useCallback(async (overrideText) => {
    const q = (overrideText ?? input).trim();
    const attachmentsToSend = overrideText ? [] : pendingAttachments;
    if ((!q && attachmentsToSend.length === 0) || busy || pdfBusy) return;

    const userDisplayText = q || (
      attachmentsToSend.length === 1
        ? `Analyze attached ${attachmentsToSend[0].kind === 'pdf' ? 'PDF' : 'image'}: ${attachmentsToSend[0].name}`
        : `Analyze ${attachmentsToSend.length} attached files`
    );

    const msgAttachments = attachmentsToSend.map((a) => ({
      id: a.id,
      kind: a.kind,
      name: a.name,
      previewUrl: a.previewUrl,
    }));

    // Snapshot any staged PDF preview URL so live PDF iframe keeps working cleanly
    const attachedPdfItem = [...attachmentsToSend].reverse().find((a) => a.kind === 'pdf');

    const userMsg = {
      id: `u_${Date.now()}`,
      role: 'user',
      text: userDisplayText,
      attachments: msgAttachments,
    };
    setMessages((prev) => [...prev, userMsg]);
    if (!overrideText) {
      setInput('');
      setPendingAttachments([]);
      if (textareaRef.current) {
        textareaRef.current.style.height = 'auto';
      }
    }

    const hasAttachments = attachmentsToSend.length > 0;
    if (hasAttachments) setPdfBusy(true);
    setBusy(true);

    try {
      const historyPayload = messages
        .filter((m) => m.id !== 'welcome')
        .slice(-4)
        .map((m) => ({ role: m.role, content: m.text }));

      let data;
      if (hasAttachments) {
        const fd = new FormData();
        fd.append('message', q);
        for (const att of attachmentsToSend) {
          fd.append('files', att.file, att.name);
        }
        fd.append('current_route', location.pathname);
        fd.append('selected_year', String(selectedYear));
        fd.append('selected_quarter', String(selectedQuarter));
        if (activePdf?.doc_id) fd.append('pdf_context_id', activePdf.doc_id);
        fd.append('history_json', JSON.stringify(historyPayload));

        const res = await api.post('/chatbot/ask-multimodal', fd, {
          headers: { 'Content-Type': 'multipart/form-data' },
          timeout: 90000,
        });
        data = res.data;

        if (data.pdf_meta && attachedPdfItem?.previewUrl) {
          const pdfBlobUrl = attachedPdfItem.previewUrl;
          setActivePdf((prev) => {
            if (prev?.blobUrl && prev.blobUrl !== pdfBlobUrl) URL.revokeObjectURL(prev.blobUrl);
            return { ...data.pdf_meta, blobUrl: pdfBlobUrl };
          });
          setIsExpanded(true);
          setShowPdfPane(true);
        }
      } else {
        const res = await api.post('/chatbot/ask', {
          message: q,
          current_route: location.pathname,
          selected_year: String(selectedYear),
          selected_quarter: String(selectedQuarter),
          pdf_context_id: activePdf?.doc_id || null,
          history: historyPayload,
        });
        data = res.data;
      }

      setMessages((prev) => [
        ...prev,
        {
          id: `a_${Date.now()}`,
          role: 'assistant',
          text: data.answer,
          provider: data.provider_used,
          sources: data.sources || [],
          actions: data.actions || [],
          patient_audit: data.patient_audit || null,
          suggestions: data.suggested_prompts || [],
        },
      ]);

      if (data.actions?.length) {
        executeActions(data.actions);
      }
    } catch (err) {
      setMessages((prev) => [
        ...prev,
        {
          id: `err_${Date.now()}`,
          role: 'assistant',
          provider: 'error',
          text: `Could not reach Copilot backend: ${err?.response?.data?.detail || err.message}`,
          sources: [],
        },
      ]);
    } finally {
      setBusy(false);
      setPdfBusy(false);
    }
  }, [activePdf?.doc_id, busy, executeActions, input, location.pathname, messages, pdfBusy, pendingAttachments, selectedQuarter, selectedYear]);

  const handleFileInputChange = (e) => {
    stageAttachments(e.target.files);
    e.target.value = '';
  };

  const handlePaste = (e) => {
    const items = Array.from(e.clipboardData?.items || []);
    const pastedFiles = [];
    for (const it of items) {
      if (it.kind === 'file') {
        const f = it.getAsFile();
        if (f) pastedFiles.push(f);
      }
    }
    if (pastedFiles.length > 0) {
      e.preventDefault();
      stageAttachments(pastedFiles);
    }
  };

  const toggleVoice = () => {
    const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!SR) {
      toast.error('Voice input works in Chrome / Edge.');
      return;
    }
    if (listening && recRef.current) {
      recRef.current.stop();
      setListening(false);
      return;
    }
    const rec = new SR();
    rec.lang = 'en-US';
    rec.interimResults = false;
    rec.onresult = (ev) => {
      const spoken = ev.results?.[0]?.[0]?.transcript;
      if (spoken) {
        setInput(spoken);
        sendMessage(spoken);
      }
    };
    rec.onend = () => setListening(false);
    rec.onerror = () => setListening(false);
    recRef.current = rec;
    setListening(true);
    rec.start();
  };

  if (!isOpen) {
    return (
      <button
        type="button"
        onPointerDown={(e) => {
          e.preventDefault();
          dragRef.current = {
            target: 'btn',
            startX: e.clientX,
            startY: e.clientY,
            origX: btnPos.x,
            origY: btnPos.y,
            moved: false,
          };
          setIsDragging(true);
        }}
        style={{ left: `${btnPos.x}px`, top: `${btnPos.y}px` }}
        aria-label="PulseTech AI Copilot (Drag or Click)"
        title="PulseTech AI Copilot — Drag anywhere or click to open"
        className={`fixed z-50 w-14 h-14 rounded-full flex items-center justify-center bg-gradient-to-br from-indigo-600 via-purple-600 to-cyan-600 text-white shadow-2xl shadow-indigo-900/70 border border-white/25 hover:scale-105 select-none touch-none ${isDragging ? 'cursor-grabbing scale-105' : 'cursor-grab transition-transform'}`}
      >
        <Bot className="w-6 h-6 pointer-events-none" />
        <span className="absolute top-0.5 right-0.5 w-3 h-3 rounded-full bg-emerald-400 border-2 border-[#0b1120] animate-pulse pointer-events-none" />
      </button>
    );
  }

  const drawerWidth = isExpanded && showPdfPane && activePdf ? 'w-[96vw] max-w-[1160px]' : (isExpanded ? 'w-[92vw] max-w-[680px]' : 'w-[94vw] max-w-[445px]');

  return (
    <div
      ref={drawerRef}
      style={{ left: `${winPos.x}px`, top: `${winPos.y}px` }}
      className={`fixed z-50 ${drawerWidth} h-[82vh] max-h-[720px] flex flex-col rounded-2xl bg-[#0b1120]/95 backdrop-blur-xl border border-indigo-500/40 shadow-2xl shadow-black/80 overflow-hidden ${isDragging ? '' : 'transition-shadow'}`}
    >
      {/* Header (Drag Handle to move window anywhere) */}
      <div
        onPointerDown={(e) => {
          if (e.target.closest('button, a, input')) return;
          e.preventDefault();
          dragRef.current = {
            target: 'win',
            startX: e.clientX,
            startY: e.clientY,
            origX: winPos.x,
            origY: winPos.y,
            moved: false,
          };
          setIsDragging(true);
        }}
        title="Drag header to move Copilot anywhere"
        className="flex items-center justify-between px-4 py-3 bg-gradient-to-r from-slate-900 via-indigo-950/80 to-slate-900 border-b border-slate-800 cursor-grab active:cursor-grabbing select-none touch-none"
      >
        <div className="flex items-center gap-2.5 min-w-0">
          <div className="p-1.5 rounded-lg bg-indigo-500/20 border border-indigo-400/30">
            <Bot className="w-4 h-4 text-indigo-300" />
          </div>
          <div className="min-w-0">
            <div className="flex items-center gap-2">
              <h3 className="text-sm font-bold text-white truncate">PulseTech RAG Copilot</h3>
              <span className="px-1.5 py-0.5 rounded bg-emerald-500/15 border border-emerald-500/30 text-emerald-300 font-mono text-[10px]">
                {statusMeta?.providers?.groq_configured || statusMeta?.providers?.gemini_configured ? 'Groq/Gemini + PG' : 'Grounded PG+RAG'}
              </span>
            </div>
            <p className="text-[11px] text-slate-400 truncate">
              {statusMeta?.inventory ? `${statusMeta.inventory.quarters_loaded_count}Q live · Free Dual RAG` : 'Live PostgreSQL + PDF Q&A Agent'}
            </p>
          </div>
        </div>

        <div className="flex items-center gap-1">
          {activePdf && (
            <button
              type="button"
              onClick={() => { setShowPdfPane((v) => !v); setIsExpanded(true); }}
              title="Toggle Live PDF Viewer"
              className={`px-2 py-1 rounded-lg text-[11px] flex items-center gap-1 border ${showPdfPane ? 'bg-cyan-500/20 border-cyan-500/40 text-cyan-200' : 'bg-slate-800 border-slate-700 text-slate-300'}`}
            >
              <Eye className="w-3.5 h-3.5" />
              <span className="hidden sm:inline">PDF</span>
            </button>
          )}
          <button
            type="button"
            onClick={() => setIsExpanded((v) => !v)}
            title={isExpanded ? 'Compact' : 'Expand'}
            className="p-1.5 rounded-lg text-slate-400 hover:text-white hover:bg-slate-800"
          >
            {isExpanded ? <Minimize2 className="w-4 h-4" /> : <Maximize2 className="w-4 h-4" />}
          </button>
          <button
            type="button"
            onClick={() => {
              setMessages((prev) => prev.slice(0, 1));
              setActivePdf(null);
              setShowPdfPane(false);
            }}
            title="Clear Conversation"
            className="p-1.5 rounded-lg text-slate-400 hover:text-white hover:bg-slate-800"
          >
            <RotateCcw className="w-4 h-4" />
          </button>
          <button
            type="button"
            onClick={() => setIsOpen(false)}
            aria-label="Close Copilot"
            title="Close Copilot (Esc)"
            className="p-1.5 rounded-lg text-slate-400 hover:text-rose-300 hover:bg-rose-500/15"
          >
            <X className="w-4 h-4" />
          </button>
        </div>
      </div>

      {/* Body Split: Optional Live PDF Frame + Chat Stream */}
      <div className="flex-1 flex min-h-0 overflow-hidden">
        {showPdfPane && activePdf?.blobUrl && (
          <div className="w-1/2 hidden md:flex flex-col border-r border-slate-800 bg-slate-950">
            <div className="flex items-center justify-between px-3 py-1.5 bg-slate-900 border-b border-slate-800 text-[11px]">
              <span className="text-cyan-300 font-mono truncate">{activePdf.filename}</span>
              <div className="flex items-center gap-2 shrink-0">
                {activePdf.total_pages && <span className="text-slate-400">{activePdf.total_pages}p</span>}
                <a
                  href={activePdf.blobUrl}
                  target="_blank"
                  rel="noreferrer"
                  className="text-indigo-300 hover:text-indigo-200 flex items-center gap-0.5"
                >
                  Tab <ExternalLink className="w-3 h-3" />
                </a>
              </div>
            </div>
            <iframe
              src={activePdf.blobUrl}
              title={activePdf.filename}
              className="flex-1 w-full bg-white"
            />
          </div>
        )}

        <div className="flex-1 flex flex-col min-w-0 min-h-0">
          {activePdf && (
            <div className="px-3 py-1.5 bg-cyan-950/40 border-b border-cyan-500/20 flex items-center justify-between text-[11px]">
              <span className="text-cyan-200 truncate flex items-center gap-1.5">
                <FileText className="w-3.5 h-3.5 shrink-0" />
                Active PDF context: <strong className="font-mono">{activePdf.filename}</strong>
              </span>
              <button
                type="button"
                onClick={() => { setActivePdf(null); setShowPdfPane(false); }}
                className="text-slate-400 hover:text-white ml-2"
              >
                Unbind
              </button>
            </div>
          )}

          {/* Messages */}
          <div className="flex-1 overflow-y-auto p-3.5 space-y-3">
            {messages.map((m) => (
              <div key={m.id} className={`flex flex-col ${m.role === 'user' ? 'items-end' : 'items-start'}`}>
                <div
                  className={`max-w-[92%] rounded-2xl px-3.5 py-2.5 ${
                    m.role === 'user'
                      ? 'bg-indigo-600 text-white rounded-br-sm'
                      : 'bg-slate-800/80 border border-slate-700/70 rounded-bl-sm'
                  }`}
                >
                  {m.role === 'user' ? (
                    <div className="space-y-2">
                      {m.attachments?.length > 0 && (
                        <div className="flex flex-wrap gap-1.5">
                          {m.attachments.map((att) =>
                            att.kind === 'image' ? (
                              <a
                                key={att.id}
                                href={att.previewUrl}
                                target="_blank"
                                rel="noreferrer"
                                title={att.name}
                                className="block rounded-lg overflow-hidden border border-white/25 bg-black/30 hover:opacity-90"
                              >
                                <img
                                  src={att.previewUrl}
                                  alt={att.name}
                                  className="w-20 h-16 object-cover"
                                />
                              </a>
                            ) : (
                              <div
                                key={att.id}
                                className="inline-flex items-center gap-1.5 px-2 py-1 rounded-lg bg-slate-900/80 border border-cyan-400/35 text-[11px] text-cyan-200 font-mono"
                              >
                                <FileText className="w-3.5 h-3.5 text-cyan-300 shrink-0" />
                                <span className="max-w-[170px] truncate">{att.name}</span>
                              </div>
                            )
                          )}
                        </div>
                      )}
                      <p className="text-[13px] whitespace-pre-wrap">{m.text}</p>
                    </div>
                  ) : (
                    <>
                      <FormattedAnswer text={m.text} />
                      {m.patient_audit && <PatientAuditCard audit={m.patient_audit} />}

                      {/* Sources + Provider Tag */}
                      {(m.sources?.length > 0 || m.provider) && (
                        <div className="mt-2 pt-1.5 border-t border-slate-700/60 flex flex-wrap items-center gap-1">
                          <span className="px-1.5 py-0.5 rounded bg-slate-900 text-slate-400 font-mono text-[10px]">
                            <ShieldCheck className="w-2.5 h-2.5 inline mr-0.5 text-emerald-400" />
                            {m.provider}
                          </span>
                          {(m.sources || []).map((s, idx) => (
                            <span key={idx} className="px-1.5 py-0.5 rounded bg-indigo-500/15 text-indigo-200 text-[10px]">
                              {s}
                            </span>
                          ))}
                        </div>
                      )}

                      {/* Re-runnable Action Buttons */}
                      {m.actions?.length > 0 && (
                        <div className="mt-2 flex flex-wrap gap-1.5">
                          {m.actions.map((act, idx) => (
                            <button
                              key={idx}
                              type="button"
                              onClick={() => executeActions([act])}
                              className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-cyan-500/15 hover:bg-cyan-500/25 border border-cyan-500/35 text-cyan-200 text-[11px] font-medium"
                            >
                              {act.type === 'DOWNLOAD_EXPORT' ? <Download className="w-3 h-3" /> : <ExternalLink className="w-3 h-3" />}
                              <span>{act.label || act.type}</span>
                            </button>
                          ))}
                        </div>
                      )}

                      {/* Suggested Follow-Ups */}
                      {m.suggestions?.length > 0 && (
                        <div className="mt-2 flex flex-wrap gap-1">
                          {m.suggestions.slice(0, 3).map((sug, idx) => (
                            <button
                              key={idx}
                              type="button"
                              onClick={() => sendMessage(sug)}
                              className="text-left px-2 py-0.5 rounded-md bg-slate-900/70 hover:bg-indigo-500/20 border border-slate-700 text-[11px] text-slate-300 hover:text-white transition-colors"
                            >
                              <Sparkles className="w-2.5 h-2.5 inline mr-1 text-amber-300" />
                              {sug}
                            </button>
                          ))}
                        </div>
                      )}
                    </>
                  )}
                </div>
              </div>
            ))}

            {(busy || pdfBusy) && (
              <div className="flex items-center gap-2 text-xs text-indigo-300 px-2">
                <Loader2 className="w-3.5 h-3.5 animate-spin" />
                <span>{pdfBusy ? 'Inspecting attached PDF / images & checking PostgreSQL...' : 'Querying PostgreSQL + RAG Engine...'}</span>
              </div>
            )}
            <div ref={endRef} />
          </div>

          {/* ChatGPT-Style Multimodal Input Dock (PDF + Multiple Images + Text Prompt) */}
          <div
            onDragOver={(e) => { e.preventDefault(); setIsDragOver(true); }}
            onDragLeave={() => setIsDragOver(false)}
            onDrop={(e) => {
              e.preventDefault();
              setIsDragOver(false);
              if (e.dataTransfer?.files?.length) stageAttachments(e.dataTransfer.files);
            }}
            className={`p-3 bg-slate-900/90 border-t transition-colors space-y-2 ${isDragOver ? 'border-cyan-400 bg-cyan-950/30' : 'border-slate-800'}`}
          >
            {/* Pending Staged Attachment Previews */}
            {pendingAttachments.length > 0 && (
              <div className="flex flex-wrap gap-2 pb-1">
                {pendingAttachments.map((att) => (
                  <div
                    key={att.id}
                    className="relative group flex items-center gap-1.5 rounded-xl bg-slate-800/90 border border-slate-700 p-1.5 pr-6 max-w-[200px]"
                  >
                    {att.kind === 'image' ? (
                      <img
                        src={att.previewUrl}
                        alt={att.name}
                        className="w-9 h-9 rounded-lg object-cover shrink-0 border border-slate-600"
                      />
                    ) : (
                      <div className="w-9 h-9 rounded-lg bg-cyan-500/15 border border-cyan-500/30 flex items-center justify-center shrink-0">
                        <FileText className="w-4 h-4 text-cyan-300" />
                      </div>
                    )}
                    <div className="min-w-0">
                      <p className="text-[11px] font-medium text-slate-200 truncate">{att.name}</p>
                      <p className="text-[10px] text-slate-400 font-mono">
                        {att.kind.toUpperCase()} · {(att.size / 1024).toFixed(0)} KB
                      </p>
                    </div>
                    <button
                      type="button"
                      onClick={() => removePendingAttachment(att.id)}
                      title="Remove attachment"
                      className="absolute top-1 right-1 p-0.5 rounded-full bg-slate-900/90 text-slate-400 hover:text-rose-300 hover:bg-rose-500/20"
                    >
                      <X className="w-3 h-3" />
                    </button>
                  </div>
                ))}
              </div>
            )}

            <div className="flex items-end gap-1.5">
              <input
                ref={fileInputRef}
                type="file"
                accept=".pdf,image/*"
                multiple
                onChange={handleFileInputChange}
                className="hidden"
              />
              <button
                type="button"
                onClick={() => fileInputRef.current?.click()}
                disabled={busy || pdfBusy}
                title="Attach PDF + multiple images/screenshots (you can type your question before sending)"
                className="p-2 rounded-xl bg-slate-800 hover:bg-slate-700 border border-slate-700 text-slate-300 hover:text-cyan-300 shrink-0"
              >
                <Paperclip className="w-4 h-4" />
              </button>

              <button
                type="button"
                onClick={toggleVoice}
                title="Voice prompt (Chrome / Edge)"
                className={`p-2 rounded-xl border shrink-0 ${listening ? 'bg-rose-500/25 border-rose-500/50 text-rose-300 animate-pulse' : 'bg-slate-800 hover:bg-slate-700 border-slate-700 text-slate-300'}`}
              >
                {listening ? <MicOff className="w-4 h-4" /> : <Mic className="w-4 h-4" />}
              </button>

              <textarea
                ref={textareaRef}
                rows={1}
                value={input}
                onChange={(e) => {
                  setInput(e.target.value);
                  e.target.style.height = 'auto';
                  e.target.style.height = `${Math.min(e.target.scrollHeight, 112)}px`;
                }}
                onPaste={handlePaste}
                onKeyDown={(e) => {
                  if (e.key === 'Enter' && !e.shiftKey) {
                    e.preventDefault();
                    sendMessage();
                  }
                }}
                placeholder={
                  pendingAttachments.length > 0
                    ? `Type message for ${pendingAttachments.length} attached file(s) & press Enter...`
                    : 'Ask caseid, quarter, attach PDF + multiple images, or Ctrl+V screenshot...'
                }
                className="flex-1 resize-none bg-slate-950 border border-slate-700 rounded-xl px-3 py-2 text-xs text-white placeholder-slate-500 focus:outline-none focus:border-indigo-500 leading-relaxed max-h-28 overflow-y-auto"
              />

              <button
                type="button"
                onClick={() => sendMessage()}
                disabled={busy || pdfBusy || (!input.trim() && pendingAttachments.length === 0)}
                title="Send message & attachments"
                className="p-2 rounded-xl bg-indigo-600 hover:bg-indigo-500 disabled:opacity-40 text-white shrink-0"
              >
                <Send className="w-4 h-4" />
              </button>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
