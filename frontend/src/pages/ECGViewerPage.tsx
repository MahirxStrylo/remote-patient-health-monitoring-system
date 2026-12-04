import { useState, useMemo } from 'react';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { useParams, useNavigate } from 'react-router-dom';
import {
  ArrowLeft, Download, AlertCircle, Activity, Brain, Info, Zap,
  CheckCircle, Sliders, AlertTriangle, Grid
} from 'lucide-react';
import { api } from '../services/api';
import { useTheme } from '../hooks/useTheme';
import { format } from 'date-fns';
import Plot from 'react-plotly.js';

function AIInsightCard({
  status,
  classification,
  confidence,
}: {
  status: string;
  classification: string | null;
  confidence: number | null;
}) {
  const isNormal =
    classification?.toLowerCase().includes('normal') ||
    classification?.toLowerCase().includes('sinus');

  return (
    <div
      className={`card ${
        status === 'completed' && !isNormal
          ? 'border-[var(--status-warn-border)] bg-clinical-warning-bg'
          : ''
      }`}
    >
      <h2 className="text-sm font-semibold text-clinical-text flex items-center gap-2 mb-3">
        <Brain className="w-4 h-4 text-clinical-muted" />
        Automated Rhythm Analysis (Research Classifier)
      </h2>
      {status === 'pending' && <p className="text-clinical-muted text-xs">Analysis queued…</p>}
      {status === 'processing' && (
        <p className="text-clinical-accent text-xs flex items-center gap-2">
          <Activity className="w-3.5 h-3.5 animate-pulse" />
          Evaluating rhythm morphology…
        </p>
      )}
      {status === 'failed' && <p className="text-clinical-critical text-xs">Automated evaluation failed.</p>}
      {status === 'completed' && classification && (
        <div className="space-y-3">
          <div className="flex items-center justify-between gap-2">
            <span className="text-xs font-semibold text-clinical-text">{classification}</span>
            <span className={isNormal ? 'badge-green' : 'badge-yellow'}>
              {isNormal ? 'Normal Sinus Rhythm' : 'Aberrant Waveform'}
            </span>
          </div>

          {confidence != null && (
            <div className="space-y-1">
              <div className="flex justify-between text-[11px] text-clinical-muted">
                <span>Confidence Index:</span>
                <span className="font-mono tabular-nums text-clinical-accent font-medium">
                  {(confidence * 100).toFixed(1)}%
                </span>
              </div>
              <div className="w-full bg-recessed rounded-full h-1.5 overflow-hidden border border-clinical-border">
                <div
                  className="h-full rounded-full transition-all duration-300"
                  style={{
                    width: `${(confidence * 100).toFixed(0)}%`,
                    backgroundColor: isNormal ? 'var(--status-success-fg)' : 'var(--status-warn-fg)',
                  }}
                />
              </div>
            </div>
          )}

          <div className="p-2.5 rounded-lg bg-recessed border border-clinical-border text-[11px] text-clinical-muted flex items-center gap-2">
            <Info className="w-4 h-4 text-clinical-muted flex-shrink-0" />
            <span>Academic classifier verification: Non-diagnostic prototype advisory.</span>
          </div>
        </div>
      )}
    </div>
  );
}

export default function ECGViewerPage() {
  const { recordingId } = useParams<{ recordingId: string }>();
  const navigate = useNavigate();
  const qc = useQueryClient();
  const { theme } = useTheme();

  const [filterMode, setFilterMode] = useState<'filtered' | 'raw'>('filtered');
  const [gridTheme, setGridTheme] = useState<'calibrated' | 'paper'>('calibrated');
  const [downloadingCSV, setDownloadingCSV] = useState(false);
  const [downloadingPNG, setDownloadingPNG] = useState(false);

  const { data: recording, isLoading: recLoading, error: recError } = useQuery({
    queryKey: ['ecg-recording', recordingId],
    queryFn: () => api.getECGRecording(recordingId!),
    enabled: !!recordingId,
  });

  const { data: samples, isLoading: samplesLoading } = useQuery({
    queryKey: ['ecg-samples', recordingId, filterMode],
    queryFn: () => api.getECGSamples(recordingId!, filterMode === 'filtered' ? 'bandpass' : 'none'),
    enabled: !!recordingId,
  });

  const completeMutation = useMutation({
    mutationFn: () => api.completeECGSession(recordingId!),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['ecg-recording', recordingId] });
      qc.invalidateQueries({ queryKey: ['ecg-sessions'] });
    },
  });

  const displayedSamples = useMemo(() => {
    if (filterMode === 'filtered' && samples?.filtered_samples) {
      return samples.filtered_samples;
    }
    return samples?.samples ?? [];
  }, [filterMode, samples]);

  const timeAxis = useMemo(() => {
    if (samples?.time_axis && samples.time_axis.length === displayedSamples.length) {
      return samples.time_axis;
    }
    if (samples && displayedSamples.length > 0) {
      const fs = samples.sampling_rate_hz || 250;
      return displayedSamples.map((_, i) => i / fs);
    }
    return [];
  }, [samples, displayedSamples]);

  const recId = recording?.recording_id || recording?.session_id || recordingId || '';

  const handleDownloadCSV = async () => {
    setDownloadingCSV(true);
    try {
      const token = localStorage.getItem('access_token');
      const res = await fetch(api.getECGExportCSVUrl(recId), {
        headers: token ? { Authorization: `Bearer ${token}` } : {},
      });
      if (!res.ok) throw new Error('Failed to export CSV');
      const blob = await res.blob();
      const url = window.URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = `ecg_${recId.slice(0, 12)}.csv`;
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      window.URL.revokeObjectURL(url);
    } catch {
      alert('Error downloading CSV file');
    } finally {
      setDownloadingCSV(false);
    }
  };

  const handleDownloadPNG = async () => {
    setDownloadingPNG(true);
    try {
      const token = localStorage.getItem('access_token');
      const res = await fetch(api.getECGExportPNGUrl(recId), {
        headers: token ? { Authorization: `Bearer ${token}` } : {},
      });
      if (!res.ok) throw new Error('Failed to export PNG');
      const blob = await res.blob();
      const url = window.URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = `ecg_${recId.slice(0, 12)}.png`;
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      window.URL.revokeObjectURL(url);
    } catch {
      alert('Error generating clinical ECG plot PNG');
    } finally {
      setDownloadingPNG(false);
    }
  };

  if (recLoading) {
    return (
      <div className="flex items-center justify-center min-h-[400px]">
        <div className="text-clinical-muted flex items-center gap-2.5 text-sm font-medium">
          <Activity className="w-4 h-4 text-clinical-accent" />
          Reconstructing multi-batch ECG waveform timeline…
        </div>
      </div>
    );
  }

  if (recError || !recording) {
    return (
      <div className="card border-[var(--status-crit-border)] bg-clinical-critical-bg p-4 text-clinical-critical flex items-center justify-between">
        <div className="flex items-center gap-2.5">
          <AlertCircle className="w-5 h-5 flex-shrink-0" />
          <span>ECG session recording was not found or failed to load.</span>
        </div>
        <button className="btn-secondary text-xs" onClick={() => navigate('/recordings')}>
          Return to Sessions
        </button>
      </div>
    );
  }

  // Calibrated Plotly trace & grid strictly following Swiss Clinical Light vs True Obsidian Dark
  const isPaper = gridTheme === 'paper';
  const isDark = theme === 'dark';
  const paperBgColor = isPaper ? '#fff9f9' : isDark ? '#131518' : '#FFFFFF';
  const plotBgColor = isPaper ? '#fff9f9' : isDark ? '#0B0C0E' : '#F7F8F7';
  const gridColorMajor = isPaper
    ? 'rgba(192, 50, 33, 0.25)'
    : isDark
    ? 'rgba(242, 244, 247, 0.12)'
    : 'rgba(17, 24, 23, 0.10)';
  const gridColorMinor = isPaper
    ? 'rgba(192, 50, 33, 0.10)'
    : isDark
    ? 'rgba(242, 244, 247, 0.05)'
    : 'rgba(17, 24, 23, 0.05)';
  const traceLineColor = isPaper ? '#C03221' : isDark ? '#2DD4A0' : '#0D7A5F';
  const textColor = isPaper ? '#7F1D1D' : isDark ? '#8B93A1' : '#5C6967';

  return (
    <div className="space-y-6 max-w-6xl">
      {/* Top Header & Breadcrumb */}
      <div className="flex flex-col md:flex-row md:items-center justify-between gap-4 pb-4 border-b border-clinical-border">
        <div className="flex items-start gap-3">
          <button
            onClick={() => navigate('/recordings')}
            className="btn-secondary p-2 mt-0.5"
            title="Return to ECG Sessions"
          >
            <ArrowLeft className="w-4 h-4" />
          </button>
          <div>
            <div className="flex items-center gap-2.5 flex-wrap">
              <h1 className="text-xl font-bold tracking-tight text-clinical-text flex items-center gap-2">
                <Zap className="w-5 h-5 text-clinical-accent" />
                ECG Waveform Analysis
              </h1>
              <span className="font-mono tabular-nums text-xs px-2.5 py-0.5 rounded bg-recessed text-clinical-accent border border-clinical-border">
                {recording.session_id || recording.recording_id}
              </span>
              {recording.is_simulated && (
                <span className="badge-gray text-[11px]">Simulated Data</span>
              )}
              {((recording.lead_off_count ?? 0) > 0 || recording.lead_off) && (
                <span className="badge-red text-[11px]">Lead-Off Event</span>
              )}
              <span
                className={
                  recording.status === 'Completed'
                    ? 'badge-green'
                    : recording.status === 'Incomplete'
                    ? 'badge-yellow'
                    : 'badge-blue'
                }
              >
                {recording.status}
              </span>
            </div>
            <p className="text-clinical-muted text-xs mt-1 tabular-nums">
              Started {format(new Date(recording.started_at || recording.recorded_at || recording.created_at), 'MMMM d, yyyy HH:mm:ss')} ·{' '}
              <span className="font-mono text-clinical-text font-semibold">{recording.total_samples || recording.sample_count || 0}</span> samples @ {recording.sampling_rate_hz} Hz ·{' '}
              {samples ? <span className="font-mono text-clinical-accent">{samples.duration_seconds.toFixed(2)}s duration</span> : '…'}
            </p>
          </div>
        </div>

        {/* Action Buttons */}
        <div className="flex items-center gap-2 self-start md:self-auto flex-wrap">
          {recording.status === 'Recording' && (
            <button
              onClick={() => completeMutation.mutate()}
              disabled={completeMutation.isPending}
              className="btn-primary text-xs"
            >
              <CheckCircle className="w-3.5 h-3.5" />
              {completeMutation.isPending ? 'Finalizing…' : 'Finalize Session'}
            </button>
          )}

          <button
            onClick={handleDownloadCSV}
            disabled={downloadingCSV}
            className="btn-secondary text-xs"
          >
            <Download className="w-3.5 h-3.5" />
            {downloadingCSV ? 'Exporting…' : 'CSV Export'}
          </button>

          <button
            onClick={handleDownloadPNG}
            disabled={downloadingPNG}
            className="btn-secondary text-xs"
          >
            <Download className="w-3.5 h-3.5" />
            {downloadingPNG ? 'Rendering…' : 'Strip Plot PNG'}
          </button>
        </div>
      </div>

      {/* Signal Controls & Filter Toggle Bar */}
      <div className="card p-3 flex flex-col lg:flex-row lg:items-center justify-between gap-3">
        {/* Left: Filter Toggle */}
        <div className="flex items-center gap-2.5 flex-wrap">
          <Sliders className="w-4 h-4 text-clinical-muted" />
          <span className="text-xs font-semibold text-clinical-text">Filter Engine:</span>
          <div className="inline-flex rounded-lg p-0.5 bg-recessed border border-clinical-border">
            <button
              type="button"
              onClick={() => setFilterMode('filtered')}
              className={`px-3 py-1 text-xs font-medium rounded-md transition-colors ${
                filterMode === 'filtered'
                  ? 'bg-[var(--accent-bg)] text-[var(--accent-fg)] font-semibold'
                  : 'text-clinical-muted hover:text-clinical-text'
              }`}
            >
              0.5–40 Hz Zero-Phase SOS Bandpass
            </button>
            <button
              type="button"
              onClick={() => setFilterMode('raw')}
              className={`px-3 py-1 text-xs font-medium rounded-md transition-colors ${
                filterMode === 'raw'
                  ? 'bg-[var(--accent-bg)] text-[var(--accent-fg)] font-semibold'
                  : 'text-clinical-muted hover:text-clinical-text'
              }`}
            >
              Raw ADC Counts
            </button>
          </div>
        </div>

        {/* Right: Grid Theme Switcher */}
        <div className="flex items-center gap-2.5 flex-wrap">
          <Grid className="w-4 h-4 text-clinical-muted" />
          <span className="text-xs font-semibold text-clinical-text">Chart Grid:</span>
          <div className="inline-flex rounded-lg p-0.5 bg-recessed border border-clinical-border">
            <button
              type="button"
              onClick={() => setGridTheme('calibrated')}
              className={`px-2.5 py-1 text-xs font-medium rounded-md transition-colors ${
                gridTheme === 'calibrated'
                  ? 'bg-surface border border-clinical-border text-clinical-text font-semibold dark:bg-elevated'
                  : 'text-clinical-muted hover:text-clinical-text border border-transparent'
              }`}
            >
              Calibrated Grid
            </button>
            <button
              type="button"
              onClick={() => setGridTheme('paper')}
              className={`px-2.5 py-1 text-xs font-medium rounded-md transition-colors ${
                gridTheme === 'paper'
                  ? 'bg-clinical-critical-bg text-clinical-critical border border-[var(--status-crit-border)] font-semibold'
                  : 'text-clinical-muted hover:text-clinical-text border border-transparent'
              }`}
            >
              Clinical ECG Paper
            </button>
          </div>
        </div>
      </div>

      {/* Sequence Gap Alert Banner */}
      {samples?.has_gaps && (
        <div className="card border-[var(--status-warn-border)] bg-clinical-warning-bg p-3.5 flex items-center gap-3 text-clinical-warning text-xs">
          <AlertTriangle className="w-5 h-5 flex-shrink-0" />
          <div>
            <span className="font-semibold">Missing Batch Disconnects Detected:</span> Sequences [
            <span className="font-mono tabular-nums">{samples.missing_sequences?.join(', ') || 'N/A'}</span>] were dropped or delayed by cellular transmission.
            The waveform explicitly breaks with a blank interval to prevent diagnostic artifacts.
          </div>
        </div>
      )}

      {/* High-Resolution Interactive Plotly Canvas (No gradient fills) */}
      <div className={`card p-0 overflow-hidden ${isPaper ? 'border-[var(--status-crit-border)]' : 'border-clinical-border'}`}>
        {samplesLoading ? (
          <div className="h-96 flex items-center justify-center text-clinical-muted text-xs gap-2">
            <Activity className="w-4 h-4 text-clinical-accent" />
            Loading 250 Hz sample array…
          </div>
        ) : samples && displayedSamples.length > 0 ? (
          <Plot
            data={[{
              x: timeAxis,
              y: displayedSamples as (number | null)[],
              type: 'scatter',
              mode: 'lines',
              line: {
                color: traceLineColor,
                width: 1.6,
              },
              name: filterMode === 'filtered' ? 'Filtered ECG' : 'Raw ADC',
              hovertemplate: '%{x:.3f}s: %{y:.1f} ' + (recording.unit || recording.ecg_unit || 'adc_counts') + '<extra></extra>',
              connectgaps: false,
            }]}
            layout={{
              paper_bgcolor: paperBgColor,
              plot_bgcolor: plotBgColor,
              margin: { t: 30, b: 50, l: 65, r: 25 },
              xaxis: {
                title: { text: 'Time (seconds)', font: { color: textColor, size: 12, family: 'Inter' } },
                gridcolor: gridColorMinor,
                linecolor: gridColorMajor,
                tickfont: { color: textColor, size: 11, family: 'JetBrains Mono' },
                zeroline: false,
                dtick: 0.2,
              },
              yaxis: {
                title: {
                  text: filterMode === 'filtered' ? 'Signal Amplitude (Normalized)' : 'Raw ADC Counts (0–4095)',
                  font: { color: textColor, size: 12, family: 'Inter' }
                },
                gridcolor: gridColorMinor,
                linecolor: gridColorMajor,
                tickfont: { color: textColor, size: 11, family: 'JetBrains Mono' },
                zeroline: true,
                zerolinecolor: gridColorMajor,
              },
              showlegend: false,
              dragmode: 'zoom',
              height: 400,
              autosize: true,
            }}
            config={{
              displayModeBar: true,
              displaylogo: false,
              responsive: true,
              scrollZoom: true,
              modeBarButtonsToRemove: ['lasso2d', 'select2d'],
            }}
            style={{ width: '100%', height: '400px' }}
            useResizeHandler
          />
        ) : (
          <div className="h-96 flex items-center justify-center text-clinical-muted text-xs">
            No ECG waveform samples available for this recording session.
          </div>
        )}
      </div>

      {/* Diagnostics Grid & AI Rhythm Classification */}
      <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
        {/* Technical Diagnostics */}
        <div className="card space-y-3">
          <h2 className="text-sm font-semibold text-clinical-text flex items-center gap-2">
            <Info className="w-4 h-4 text-clinical-muted" />
            Signal &amp; Telemetry Diagnostics
          </h2>
          <div className="divide-y divide-clinical-border text-xs">
            {[
              { label: 'Session Identifier', value: recording.session_id || recording.recording_id || '—', mono: true },
              { label: 'Hardware Sensor', value: 'AD8232 Single-Lead ECG', mono: false },
              { label: 'Sampling Rate', value: `${recording.sampling_rate_hz} Hz (4 ms per sample)`, mono: true },
              { label: 'Total Ingested Samples', value: `${recording.total_samples ?? recording.sample_count ?? 0} samples`, mono: true },
              { label: 'Batch Sequence Count', value: `${recording.total_batches ?? 1} batch(es)`, mono: true },
              { label: 'Signal Amplitude Unit', value: recording.unit || recording.ecg_unit || 'adc_counts', mono: true },
              { label: 'Electrode Detachments', value: `${recording.lead_off_count ?? (recording.lead_off ? 1 : 0)} event(s)`, mono: true },
            ].map(({ label, value, mono }) => (
              <div key={label} className="py-2.5 flex items-center justify-between">
                <span className="text-clinical-muted">{label}</span>
                <span className={`text-clinical-text ${mono ? 'font-mono tabular-nums' : 'font-medium'}`}>{value}</span>
              </div>
            ))}
          </div>
        </div>

        {/* AI Rhythm Classifier Insight */}
        <AIInsightCard
          status={recording.ai_analysis_status}
          classification={recording.ai_classification ?? null}
          confidence={recording.ai_confidence ?? null}
        />
      </div>
    </div>
  );
}
