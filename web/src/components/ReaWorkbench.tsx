// @ts-nocheck
import React, { useState, useEffect, useCallback } from 'react';
import {
  X,
  Terminal,
  RotateCw,
  Code2,
  Save,
  Search,
  Play,
  Copy,
  RefreshCw,
} from 'lucide-react';
import {
  fetchReaTools,
  reaAnalyze,
  fetchBlueprints,
  saveBlueprint,
  ReaToolsResponse,
  ReaAnalyzeResponse,
  Blueprint,
  BlueprintSaveRequest,
} from '../api';

/** Blueprint text starts with `BLUEPRINT: <title>`; the API has no title field. */
function readBlueprintTitle(bp: Blueprint): string {
  const first = (bp.text || '').split('\n')[0] || '';
  return first.replace(/^BLUEPRINT:\s*/i, '').trim() || 'Untitled';
}

interface ReaWorkbenchProps {
  isOpen: boolean;
  onClose: () => void;
}

export const ReaWorkbench: React.FC<ReaWorkbenchProps> = ({
  isOpen,
  onClose,
}) => {
  const [tools, setTools] = useState<Record<string, string>>({});
  const [ready, setReady] = useState<boolean>(false);
  const [selectedTool, setSelectedTool] = useState<string>('');
  const [targetPath, setTargetPath] = useState<string>('');
  const [extraArgs, setExtraArgs] = useState<string>('');
  const [result, setResult] = useState<string>('');
  const [error, setError] = useState<string>('');
  const [isAnalyzing, setIsAnalyzing] = useState<boolean>(false);
  const [blueprints, setBlueprints] = useState<Blueprint[]>([]);
  const [blueprintTitle, setBlueprintTitle] = useState<string>('');
  const [blueprintGoal, setBlueprintGoal] = useState<string>('');
  const [blueprintSteps, setBlueprintSteps] = useState<string>('');
  const [blueprintFiles, setBlueprintFiles] = useState<string>('');
  const [blueprintVerify, setBlueprintVerify] = useState<string>('');
  const [blueprintTags, setBlueprintTags] = useState<string>('rea');
  const [blueprintQuery, setBlueprintQuery] = useState<string>('');

  // Load available REA tools on open
  useEffect(() => {
    if (!isOpen) return;
    fetchReaTools()
      .then((data: ReaToolsResponse) => {
        setTools(data.tools);
        setReady(data.ready);
      })
      .catch(() => setReady(false));
  }, [isOpen]);

  // Load blueprints
  const loadBlueprints = useCallback(async (query?: string) => {
    try {
      const data = await fetchBlueprints(query?.trim() || undefined, 10);
      setBlueprints(data.blueprints);
    } catch {
      setBlueprints([]);
    }
  }, []);

  useEffect(() => {
    loadBlueprints();
  }, [loadBlueprints]);

  const handleRecallBlueprints = async () => {
    await loadBlueprints(blueprintQuery);
  };

  const toolNames = Object.keys(tools);

  const handleAnalyze = async () => {
    if (!selectedTool || !targetPath) {
      setError('Please select a tool and enter a target path.');
      return;
    }
    setIsAnalyzing(true);
    setError('');
    setResult('');

    let parsedArgs: Record<string, any> = {};
    if (extraArgs.trim()) {
      try {
        parsedArgs = JSON.parse(extraArgs);
      } catch {
        setError('Extra args must be valid JSON.');
        setIsAnalyzing(false);
        return;
      }
    }

    try {
      const res: ReaAnalyzeResponse = await reaAnalyze(selectedTool, targetPath, parsedArgs);
      if (res.ok) {
        setResult(res.result || '(no output)');
      } else {
        setError(res.error || 'Analysis failed.');
      }
    } catch (err: any) {
      setError(err.message || 'Analysis request failed.');
    } finally {
      setIsAnalyzing(false);
    }
  };

  const handleSaveBlueprint = async () => {
    if (!blueprintTitle || !result) {
      setError('Please enter a title and run an analysis first.');
      return;
    }
    const req: BlueprintSaveRequest = {
      title: blueprintTitle,
      goal: blueprintGoal,
      steps: blueprintSteps.split('\n').filter(Boolean),
      files: blueprintFiles.split(',').map((s) => s.trim()).filter(Boolean),
      verify: blueprintVerify.split(',').map((s) => s.trim()).filter(Boolean),
      tools: [selectedTool],
      tags: blueprintTags || 'rea',
    };
    try {
      const res = await saveBlueprint(req);
      if (res.ok) {
        setError('');
        loadBlueprints();
        // Reset blueprint form
        setBlueprintTitle('');
        setBlueprintGoal('');
        setBlueprintSteps('');
        setBlueprintFiles('');
        setBlueprintVerify('');
        setBlueprintTags('rea');
      } else {
        setError('Failed to save blueprint.');
      }
    } catch {
      setError('Failed to save blueprint.');
    }
  };

  const copyResult = () => {
    navigator.clipboard.writeText(result).catch(() => undefined);
  };

  // Guard AFTER the hooks: returning early above the hook list changes the hook
  // count between renders and throws "Rendered more hooks than during the
  // previous render" the first time the modal opens.
  if (!isOpen) return null;

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-black/80 backdrop-blur-xl animate-fade-in select-none">
      <div className="relative w-full max-w-4xl max-h-[90vh] glass-obsidian rounded-3xl border border-[#00ff88]/30 shadow-[0_0_40px_rgba(0,255,136,0.2)] flex flex-col font-mono text-slate-200 overflow-hidden">
        <div className="flex items-center justify-between pb-3 border-b border-[#00ff88]/20 mb-4 px-4">
          <div className="flex items-center gap-2.5">
            <div className="w-8 h-8 rounded-xl bg-emerald-500/20 border border-emerald-400/40 flex items-center justify-center text-emerald-300">
              <Code2 className="w-4 h-4" />
            </div>
            <div>
              <h3 className="text-xs font-bold text-white tracking-widest uppercase">REA Workbench</h3>
              <p className="text-[9px] text-emerald-300/80">Reverse Engineering Anything — static analysis + blueprint memory</p>
            </div>
          </div>
          <button onClick={onClose} className="p-1.5 rounded-lg text-slate-400 hover:text-white hover:bg-slate-800 transition-colors cursor-pointer">
            <X className="w-4 h-4" />
          </button>
        </div>

        <div className="flex-1 overflow-y-auto p-4 space-y-4">
          {/* Not ready warning */}
          {!ready && (
            <div className="p-3 rounded-xl bg-[#2d1b1b] border border-[#ff4d4d]/40 text-[10px] text-[#ff4d4d]/80">
              REA server not built. Run: <span className="text-emerald-400">python scripts/setup_rea.py</span>
            </div>
          )}

          {/* Analysis panel */}
          <div className="space-y-3">
            <div className="flex items-center justify-between text-[9px] text-slate-400 uppercase tracking-widest mb-1 font-semibold">
              <span>REA ANALYSIS</span>
              <span className={ready ? 'text-emerald-400' : 'text-[#ff4d4d]'}>
                {ready ? 'READY' : 'OFFLINE'}
              </span>
            </div>

            {/* Tool selector */}
            <div>
              <div className="flex items-center justify-between text-[9px] text-slate-400 uppercase tracking-widest mb-1 font-semibold">
                <span>ANALYSIS TOOL</span>
              </div>
              <select
                value={selectedTool}
                onChange={(e) => setSelectedTool(e.target.value)}
                disabled={!ready}
                className="w-full p-2.5 rounded-xl bg-slate-950 border border-slate-800 text-[10.5px] font-mono text-emerald-200 focus:outline-none focus:border-emerald-400"
              >
                <option value="">-- select tool --</option>
                {toolNames.map((name, i) => (
                  <option key={name} value={name}>
                    {name}
                  </option>
                ))}
              </select>
              {selectedTool && tools[selectedTool] && (
                <p className="text-[9px] text-slate-500 mt-1">{tools[selectedTool]}</p>
              )}
            </div>

            {/* Target path */}
            <div>
              <div className="flex items-center justify-between text-[9px] text-slate-400 uppercase tracking-widest mb-1 font-semibold">
                <span>TARGET PATH</span>
              </div>
              <input
                type="text"
                value={targetPath}
                onChange={(e) => setTargetPath(e.target.value)}
                placeholder="e.g. vendor/rea or a binary path"
                disabled={!ready}
                className="w-full p-2.5 rounded-xl bg-slate-950 border border-slate-800 text-[10.5px] font-mono text-emerald-200 focus:outline-none focus:border-emerald-400"
              />
            </div>

            {/* Extra args */}
            <div>
              <div className="flex items-center justify-between text-[9px] text-slate-400 uppercase tracking-widest mb-1 font-semibold">
                <span>EXTRA ARGS (JSON)</span>
              </div>
              <textarea
                value={extraArgs}
                onChange={(e) => setExtraArgs(e.target.value)}
                rows={2}
                placeholder='{"key": "value"}'
                className="w-full p-2.5 rounded-xl bg-slate-950 border border-slate-800 text-[10.5px] font-mono text-emerald-200 focus:outline-none focus:border-emerald-400"
              />
            </div>

            <button
              onClick={handleAnalyze}
              disabled={isAnalyzing || !ready || !selectedTool || !targetPath}
              className="w-full py-2.5 rounded-xl bg-emerald-500 hover:bg-emerald-400 text-black font-bold text-xs uppercase tracking-wider flex items-center justify-center gap-2 cursor-pointer transition-all shadow-[0_0_15px_rgba(0,255,136,0.3)] disabled:opacity-50"
            >
              {isAnalyzing ? <RotateCw className="w-4 h-4 animate-spin" /> : <Play className="w-4 h-4 fill-current" />}
              <span>RUN ANALYSIS</span>
            </button>
          </div>

          {error && (
            <div className="p-3 rounded-xl bg-[#2d1b1b] border border-[#ff4d4d]/40 text-[10px] text-[#ff4d4d]/80 flex items-center gap-2">
              <Search className="w-3 h-3" />
              <span>{error}</span>
            </div>
          )}

          {/* Results */}
          {result && (
            <div className="space-y-3">
              <div className="flex items-center justify-between text-[9px] text-slate-400 uppercase tracking-widest mb-1 font-semibold">
                <span>RESULTS</span>
                <div className="flex items-center gap-2">
                  <button
                    onClick={copyResult}
                    className="p-1.5 rounded-lg text-slate-400 hover:text-emerald-400 hover:bg-slate-800 transition-colors cursor-pointer"
                    title="Copy to clipboard"
                  >
                    <Copy className="w-3 h-3" />
                  </button>
                  <button
                    onClick={() => setResult('')}
                    className="p-1.5 rounded-lg text-slate-400 hover:text-[#ff4d4d] hover:bg-slate-800 transition-colors cursor-pointer"
                    title="Clear"
                  >
                    <RefreshCw className="w-3 h-3" />
                  </button>
                </div>
              </div>
              <pre className="p-3 rounded-xl bg-[#02050c] border border-emerald-500/30 text-[10px] text-emerald-300 whitespace-pre-wrap max-h-64 overflow-y-auto font-mono">
                {result}
              </pre>
            </div>
          )}
        </div>

        {/* Blueprint panel */}
        <div className="border-t border-[#00ff88]/20 bg-black/40 p-4 space-y-3 max-h-[40vh] overflow-y-auto">
          <div className="flex items-center justify-between text-[9px] text-slate-400 uppercase tracking-widest font-semibold">
            <span>BLUEPRINT MEMORY</span>
            <Save className="w-3 h-3 text-emerald-400" />
          </div>

          <div className="grid grid-cols-2 gap-2">
            <div>
              <div className="text-[9px] text-slate-400 uppercase tracking-widest mb-1 font-semibold">Title</div>
              <input
                value={blueprintTitle}
                onChange={(e) => setBlueprintTitle(e.target.value)}
                placeholder="Blueprint title"
                className="w-full p-2 rounded-xl bg-slate-950 border border-slate-800 text-[10.5px] font-mono text-emerald-200 focus:outline-none focus:border-emerald-400"
              />
            </div>
            <div>
              <div className="text-[9px] text-slate-400 uppercase tracking-widest mb-1 font-semibold">Tags</div>
              <input
                value={blueprintTags}
                onChange={(e) => setBlueprintTags(e.target.value)}
                placeholder="rea,reverse"
                className="w-full p-2 rounded-xl bg-slate-950 border border-slate-800 text-[10.5px] font-mono text-emerald-200 focus:outline-none focus:border-emerald-400"
              />
            </div>
          </div>

          <div>
            <div className="text-[9px] text-slate-400 uppercase tracking-widest mb-1 font-semibold">Goal</div>
            <textarea
              value={blueprintGoal}
              onChange={(e) => setBlueprintGoal(e.target.value)}
              rows={2}
              placeholder="What is this blueprint trying to achieve?"
              className="w-full p-2 rounded-xl bg-slate-950 border border-slate-800 text-[10.5px] font-mono text-emerald-200 focus:outline-none focus:border-emerald-400"
            />
          </div>

          <div className="grid grid-cols-2 gap-2">
            <div>
              <div className="text-[9px] text-slate-400 uppercase tracking-widest mb-1 font-semibold">Steps (newline separated)</div>
              <textarea
                value={blueprintSteps}
                onChange={(e) => setBlueprintSteps(e.target.value)}
                rows={2}
                placeholder="Step 1\nStep 2"
                className="w-full p-2 rounded-xl bg-slate-950 border border-slate-800 text-[10.5px] font-mono text-emerald-200 focus:outline-none focus:border-emerald-400"
              />
            </div>
            <div>
              <div className="text-[9px] text-slate-400 uppercase tracking-widest mb-1 font-semibold">Files (comma separated)</div>
              <input
                value={blueprintFiles}
                onChange={(e) => setBlueprintFiles(e.target.value)}
                placeholder="file1.py, file2.js"
                className="w-full p-2 rounded-xl bg-slate-950 border border-slate-800 text-[10.5px] font-mono text-emerald-200 focus:outline-none focus:border-emerald-400"
              />
            </div>
          </div>

          <div className="grid grid-cols-2 gap-2">
            <div>
              <div className="text-[9px] text-slate-400 uppercase tracking-widest mb-1 font-semibold">Verify (comma separated)</div>
              <input
                value={blueprintVerify}
                onChange={(e) => setBlueprintVerify(e.target.value)}
                placeholder="check1, check2"
                className="w-full p-2 rounded-xl bg-slate-950 border border-slate-800 text-[10.5px] font-mono text-emerald-200 focus:outline-none focus:border-emerald-400"
              />
            </div>
          </div>

          <button
            onClick={handleSaveBlueprint}
            disabled={!result || !blueprintTitle}
            className="w-full py-2 rounded-xl bg-[#00ff88]/10 border border-[#00ff88]/30 text-emerald-400 font-bold text-xs uppercase tracking-wider cursor-pointer transition-all hover:bg-[#00ff88]/20 disabled:opacity-50"
          >
            <Save className="w-3 h-3" /> <span>SAVE BLUEPRINT</span>
          </button>

          <div className="flex gap-2">
            <input
              value={blueprintQuery}
              onChange={(e) => setBlueprintQuery(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter') void handleRecallBlueprints();
              }}
              placeholder="Recall blueprints by topic (e.g. native pe)"
              className="flex-1 p-2 rounded-xl bg-slate-950 border border-slate-800 text-[10.5px] font-mono text-emerald-200 focus:outline-none focus:border-emerald-400"
            />
            <button
              onClick={() => void handleRecallBlueprints()}
              title="Recall matching blueprints"
              className="px-3 rounded-xl bg-[#00ff88]/10 border border-[#00ff88]/30 text-emerald-400 cursor-pointer hover:bg-[#00ff88]/20"
            >
              <Search className="w-3 h-3" />
            </button>
          </div>

          <div className="mt-2">
            <div className="text-[9px] text-slate-400 uppercase tracking-widest font-semibold mb-1">SAVED BLUEPRINTS</div>
            {blueprints.length === 0 ? (
              <p className="text-[10px] text-slate-500">No blueprints saved yet.</p>
            ) : (
              blueprints.map((bp) => (
                <div key={bp.id} className="p-2 rounded-xl bg-slate-900 border border-slate-800 text-[10px] text-slate-300">
                  <div className="flex justify-between mb-1">
                    <span className="text-emerald-400 font-bold">{readBlueprintTitle(bp)}</span>
                    <span className="text-[#ff4d4d]">{bp.agent}</span>
                  </div>
                  <div className="text-[9px] text-slate-500 truncate max-w-[200px]">{bp.text}</div>
                  <div className="flex gap-1 mt-1">
                    {bp.tags.map((tag) => (
                      <span key={tag} className="px-1.5 py-0.5 rounded bg-[#00ff88]/10 text-[9px] text-emerald-400 border border-[#00ff88]/20">
                        {tag}
                      </span>
                    ))}
                  </div>
                </div>
              ))
            )}
          </div>
        </div>
      </div>
    </div>
  );
};