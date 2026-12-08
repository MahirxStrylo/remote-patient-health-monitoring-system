import { useState, useMemo } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Activity, Download, Sliders, AlertTriangle, Grid, RefreshCw } from 'lucide-react';
import Plot from 'react-plotly.js';
import { api } from '../services/api';
import { useTheme } from '../hooks/useTheme';
import type { ECGRecording } from '../types';
import { formatLocalDateTime } from '../utils/dateTime';

interface ECGSessionStripProps {
  sessions: ECGRecording[];
  title?: string;
  compactHeight?: number;
}

export default function ECGSessionStrip({
  sessions,
  title = 'Live ECG Waveform',
  compactHeight = 320,
}: ECGSessionStripProps) {
  const { theme } = useTheme();
  const [selectedSessionId, setSelectedSessionId] = useState<string>('');
  const [filterMode, setFilterMode] = useState<'filtered' | 'raw'>('filtered');
  const [gridTheme, setGridTheme] = useState<'calibrated' | 'paper'>('calibrated');
  const [downloadingCSV, setDownloadingCSV] = useState(false);

  const activeSession = useMemo(() => {
    if (!sessions.length) return null;
    if (selectedSessionId) {
      const match = sessions.find(s => (s.recording_id || s.session_id) === selectedSessionId);
      if (match) return match;
    }
    return sessions[0];
  }, [sessions, selectedSessionId]);

  const activeId = activeSession ? activeSession.recording_id || activeSession.session_id : '';

  const { data: samples, isLoading, refetch, isFetching } = useQuery({
    queryKey: ['ecg-inline-samples', activeId, filterMode],
    queryFn: () => api.getECGSamples(activeId, filterMode === 'filtered' ? 'bandpass' : 'none'),
    enabled: !!activeId,
    refetchInterval: activeSession?.status === 'Recording' ? 10_000 : false,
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

  const handleDownloadCSV = async () => {
    if (!activeId) return;
    setDownloadingCSV(true);
    try {
      const token = localStorage.getItem('access_token');
      const res = await fetch(api.getECGExportCSVUrl(activeId), {
        headers: token ? { Authorization: `Bearer ${token}` } : {},
      });
      if (!res.ok) throw new Error('Failed to export CSV');
      const blob = await res.blob();
      const url = window.URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = `ecg_${activeId.slice(0, 14)}.csv`;
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      window.URL.revokeObjectURL(url);
    } finally {
      setDownloadingCSV(false);
    }
  };

  if (!sessions.length) {
    return (
      <div className="card text-center py-12">
        <Activity className="w-8 h-8 text-clinical-muted mx-auto mb-2" />
        <div className="text-sm font-medium text-clinical-text">No ECG recording sessions yet</div>
        <p className="text-xs text-clinical-muted mt-1">
          Waveforms will appear automatically once the edge monitor uploads AD8232 telemetry.
        </p>
      </div>
    );
  }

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
    <div className="card space-y-4">
      <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-3">
        <div>
          <h3 className="text-sm font-semibold text-clinical-text flex items-center gap-2">
            <Activity className="w-4 h-4 text-clinical-accent" />
            {title}
          </h3>
          {activeSession && (
            <p className="text-[11px] text-clinical-muted mt-0.5 tabular-nums">
              {formatLocalDateTime(activeSession.recorded_at || activeSession.created_at)} ·{' '}
              <span className="font-mono text-clinical-text">{activeSession.sample_count}</span> samples @{' '}
              {activeSession.sampling_rate_hz} Hz
              {activeSession.lead_off && (
                <span className="ml-2 badge-red text-[10px]">Lead-Off Detected</span>
              )}
            </p>
          )}
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <select
            className="input py-1.5 px-2.5 text-xs font-mono tabular-nums w-auto"
            value={activeId}
            onChange={e => setSelectedSessionId(e.target.value)}
          >
            {sessions.map(s => {
              const id = s.recording_id || s.session_id;
              return (
                <option key={id} value={id}>
                  {id} ({s.status} · {formatLocalDateTime(s.recorded_at || s.created_at)})
                </option>
              );
            })}
          </select>

          <div className="flex items-center gap-1 p-0.5 bg-recessed rounded-lg border border-clinical-border">
            <button
              type="button"
              onClick={() => setFilterMode('filtered')}
              className={`px-2.5 py-1 rounded text-[11px] font-medium transition-colors flex items-center gap-1 ${
                filterMode === 'filtered'
                  ? 'bg-surface text-clinical-text border border-clinical-border'
                  : 'text-clinical-muted hover:text-clinical-text border border-transparent'
              }`}
            >
              <Sliders className="w-3 h-3" />
              0.5–40 Hz
            </button>
            <button
              type="button"
              onClick={() => setFilterMode('raw')}
              className={`px-2.5 py-1 rounded text-[11px] font-medium transition-colors ${
                filterMode === 'raw'
                  ? 'bg-surface text-clinical-text border border-clinical-border'
                  : 'text-clinical-muted hover:text-clinical-text border border-transparent'
              }`}
            >
              Raw ADC
            </button>
          </div>

          <button
            type="button"
            onClick={() => setGridTheme(g => (g === 'calibrated' ? 'paper' : 'calibrated'))}
            className="btn-secondary text-[11px] py-1.5 px-2.5"
            title="Toggle Paper ECG Grid"
          >
            <Grid className="w-3 h-3" />
            {isPaper ? 'Calibrated' : 'ECG Paper'}
          </button>

          <button
            type="button"
            onClick={() => refetch()}
            disabled={isFetching}
            className="btn-secondary text-[11px] py-1.5 px-2.5"
            title="Refresh ECG Samples"
          >
            <RefreshCw className={`w-3 h-3 ${isFetching ? 'animate-spin' : ''}`} />
          </button>

          <button
            type="button"
            onClick={handleDownloadCSV}
            disabled={downloadingCSV || !activeId}
            className="btn-secondary text-[11px] py-1.5 px-2.5"
          >
            <Download className="w-3 h-3" />
            CSV
          </button>
        </div>
      </div>

      {samples?.has_gaps && (
        <div className="bg-clinical-warning-bg border border-[var(--status-warn-border)] text-clinical-warning px-3 py-2 rounded-lg flex items-center gap-2 text-xs">
          <AlertTriangle className="w-4 h-4 flex-shrink-0" />
          <span>
            Cellular sequence gap detected ({(samples.missing_sequences ?? []).join(', ')}). Disconnected segments remain unbridged.
          </span>
        </div>
      )}

      {isLoading ? (
        <div className="text-xs text-clinical-muted text-center py-16">
          Loading calibrated ECG trace…
        </div>
      ) : displayedSamples.length === 0 ? (
        <div className="text-xs text-clinical-muted text-center py-16">
          No waveform samples stored for this session yet.
        </div>
      ) : (
        <div className="w-full overflow-hidden rounded-lg border border-clinical-border">
          <Plot
            data={[
              {
                x: timeAxis,
                y: displayedSamples,
                type: 'scatter',
                mode: 'lines',
                connectgaps: false,
                name: filterMode === 'filtered' ? 'Filtered (0.5–40 Hz)' : 'Raw ADC',
                line: { color: traceLineColor, width: 1.5 },
              },
            ]}
            layout={{
              autosize: true,
              height: compactHeight,
              margin: { l: 48, r: 16, t: 16, b: 40 },
              paper_bgcolor: paperBgColor,
              plot_bgcolor: plotBgColor,
              font: { family: 'Inter, system-ui, sans-serif', color: textColor, size: 11 },
              xaxis: {
                title: { text: 'Elapsed Time (s)', font: { size: 11, color: textColor } },
                gridcolor: gridColorMajor,
                minor: { showgrid: true, gridcolor: gridColorMinor },
                zeroline: false,
              },
              yaxis: {
                title: { text: samples?.ecg_unit || 'adc_counts', font: { size: 11, color: textColor } },
                gridcolor: gridColorMajor,
                minor: { showgrid: true, gridcolor: gridColorMinor },
                zeroline: false,
              },
              showlegend: false,
            }}
            config={{ responsive: true, displayModeBar: true, displaylogo: false }}
            style={{ width: '100%' }}
            useResizeHandler
          />
        </div>
      )}
    </div>
  );
}
