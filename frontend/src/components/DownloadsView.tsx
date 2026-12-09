import React, { useState } from 'react';
import {
  Download,
  Play,
  XCircle,
  CheckCircle2,
  AlertTriangle,
  ChevronDown,
  ChevronUp,
  Clock,
  FolderOpen,
  Smartphone,
  RotateCcw,
  Loader2,
  Pause,
  Trash2,
  ShieldCheck,
} from 'lucide-react';
import type { DeviceDownloadJob, DeviceEpisodeJob, DeviceJobStatus } from '../types';
import {
  activeJobCount,
  cancelJob,
  chooseDownloadFolder,
  clearFinishedJobs,
  dismissJob,
  episodePercent,
  formatBytes,
  jobPercent,
  pauseJob,
  resumeJob,
  retryJob,
  saveBrowserFile,
  browserAutoChain,
  setBrowserAutoChain,
  useDeviceDownloads,
} from '../utils/deviceDownloads';
import { MovieCardPoster } from './MovieCardPoster';
import { cleanMovieTitle } from '../utils/cleanEpisodeTitle';
import { useToast } from '../context/ToastContext';

type ProgressTone = 'active' | 'completed' | 'partial' | 'failed' | 'paused';

const PROGRESS_TONES: Record<ProgressTone, string> = {
  active:
    'bg-gradient-to-r from-champagne-600 via-champagne-400 to-champagne-200 shadow-[0_0_14px_rgba(214,174,99,0.35)]',
  completed: 'bg-gradient-to-r from-emerald-600 to-emerald-400 shadow-[0_0_12px_rgba(52,211,153,0.3)]',
  partial: 'bg-gradient-to-r from-amber-600 to-amber-400',
  failed: 'bg-gradient-to-r from-rose-700 to-rose-500',
  paused: 'bg-slate-500/70',
};

/** Dark-native progress treatment: recessed track, champagne fill, soft glow. */
const ProgressTrack: React.FC<{
  value: number;
  tone: ProgressTone;
  size?: 'sm' | 'md';
}> = ({ value, tone, size = 'md' }) => (
  <div
    className={`relative w-full overflow-hidden rounded-full bg-slate-100 ring-1 ring-inset ring-slate-200/70 dark:bg-black/50 dark:ring-white/[0.07] ${
      size === 'sm' ? 'h-1.5' : 'h-2'
    }`}
    role="progressbar"
    aria-valuenow={Math.round(value)}
    aria-valuemin={0}
    aria-valuemax={100}
  >
    <div
      className={`relative h-full rounded-full transition-all duration-500 ease-out ${PROGRESS_TONES[tone]}`}
      style={{ width: `${Math.max(tone === 'active' ? 2 : 0, Math.min(100, value))}%` }}
    >
      <span className="absolute inset-y-0 right-0 w-5 rounded-full bg-gradient-to-l from-white/25 to-transparent" />
    </div>
  </div>
);

const TONE_BY_STATUS: Record<DeviceJobStatus, ProgressTone> = {
  queued: 'paused',
  preparing: 'active',
  downloading: 'active',
  verifying: 'active',
  paused: 'paused',
  prepared: 'partial',
  saved: 'completed',
  sent: 'completed',
  failed: 'failed',
  cancelled: 'failed',
};

const STATUS_LABEL: Record<DeviceJobStatus, string> = {
  queued: 'Waiting',
  preparing: 'Preparing',
  downloading: 'Downloading',
  verifying: 'Checking file',
  paused: 'Paused',
  prepared: 'Ready to save',
  saved: 'Saved to device',
  sent: 'Sent to Downloads',
  failed: 'Needs attention',
  cancelled: 'Cancelled',
};

const StatusPill: React.FC<{ status: DeviceJobStatus; compact?: boolean }> = ({
  status,
  compact = false,
}) => {
  const base =
    'inline-flex items-center gap-1.5 rounded-full font-semibold border whitespace-nowrap';
  const size = compact ? 'px-2 py-0.5 text-[10px]' : 'px-2.5 py-0.5 text-xs';

  switch (status) {
    case 'downloading':
    case 'preparing':
    case 'verifying':
      return (
        <span
          className={`${base} ${size} bg-brand-500/15 text-brand-700 dark:text-brand-300 border-brand-500/30`}
        >
          <Loader2 className="w-3 h-3 animate-spin text-brand-500" />
          {STATUS_LABEL[status]}
        </span>
      );
    case 'saved':
    case 'sent':
      return (
        <span
          className={`${base} ${size} bg-emerald-500/15 text-emerald-700 dark:text-emerald-300 border-emerald-500/30`}
        >
          <CheckCircle2 className="w-3.5 h-3.5" />
          {STATUS_LABEL[status]}
        </span>
      );
    case 'paused':
      return (
        <span
          className={`${base} ${size} bg-slate-500/15 text-slate-600 dark:text-slate-400 border-slate-500/30`}
        >
          <Pause className="w-3 h-3" />
          {STATUS_LABEL[status]}
        </span>
      );
    case 'prepared':
      return (
        <span
          className={`${base} ${size} bg-amber-500/15 text-amber-700 dark:text-amber-300 border-amber-500/30`}
        >
          <Download className="w-3 h-3" />
          {STATUS_LABEL[status]}
        </span>
      );
    case 'failed':
      return (
        <span
          className={`${base} ${size} bg-rose-500/15 text-rose-700 dark:text-rose-300 border-rose-500/30`}
        >
          <AlertTriangle className="w-3.5 h-3.5" />
          {STATUS_LABEL[status]}
        </span>
      );
    case 'cancelled':
      return (
        <span
          className={`${base} ${size} bg-slate-500/15 text-slate-700 dark:text-slate-300 border-slate-500/30`}
        >
          {STATUS_LABEL[status]}
        </span>
      );
    default:
      return (
        <span
          className={`${base} ${size} bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-400 border-slate-200 dark:border-slate-700`}
        >
          <Clock className="w-3 h-3" />
          {STATUS_LABEL[status]}
        </span>
      );
  }
};

const isLive = (status: DeviceJobStatus) =>
  ['queued', 'preparing', 'downloading', 'verifying', 'paused', 'prepared'].includes(status);

const isTerminal = (status: DeviceJobStatus) =>
  ['saved', 'sent', 'failed', 'cancelled'].includes(status);

function jobBytes(job: DeviceDownloadJob): { done: number; total: number } {
  let done = 0;
  let total = 0;
  for (const episode of job.episodes) {
    done += episode.bytes;
    if (episode.total_bytes) total += episode.total_bytes;
    else if (episode.status === 'saved' || episode.status === 'sent') total += episode.bytes;
  }
  return { done, total };
}

const EpisodeRow: React.FC<{
  episode: DeviceEpisodeJob;
  destination: DeviceDownloadJob['destination'];
  onSave: () => void;
}> = ({ episode, destination, onSave }) => {
  const percent = episodePercent(episode);
  const tone = TONE_BY_STATUS[episode.status];
  const done = episode.status === 'saved' || episode.status === 'sent';

  return (
    <div className="rounded-xl border border-slate-200/80 dark:border-white/[0.06] bg-slate-50/70 dark:bg-white/[0.02] px-3 py-2.5">
      <div className="flex items-center justify-between gap-2">
        <div className="flex items-center gap-2 min-w-0">
          <span className="inline-flex items-center justify-center px-1.5 py-0.5 rounded-md text-[10px] font-mono font-bold bg-white dark:bg-slate-800 text-slate-600 dark:text-slate-300 border border-slate-200 dark:border-slate-700 shrink-0">
            {String(episode.episode_num).padStart(2, '0')}
          </span>
          <span
            className={`text-xs font-semibold truncate ${
              done ? 'text-emerald-700 dark:text-emerald-300' : 'text-slate-700 dark:text-slate-200'
            }`}
            title={episode.label}
          >
            {episode.label}
          </span>
        </div>
        <div className="flex items-center gap-2 shrink-0">
          <StatusPill status={episode.status} compact />
        </div>
      </div>

      {!done && episode.status !== 'failed' && episode.status !== 'cancelled' && (
        <div className="mt-2 space-y-1">
          <ProgressTrack value={percent} tone={tone} size="sm" />
          <div className="flex items-center justify-between text-[10px] font-medium text-slate-500 dark:text-slate-400">
            <span>
              {episode.total_bytes
                ? `${formatBytes(episode.bytes)} of ${formatBytes(episode.total_bytes)}`
                : formatBytes(episode.bytes)}
            </span>
            <span>{episode.total_bytes ? `${percent}%` : ''}</span>
          </div>
        </div>
      )}

      {episode.filename && (
        <p
          className="mt-1.5 text-[10px] font-mono text-slate-500 dark:text-slate-400 truncate"
          title={episode.filename}
        >
          {episode.filename}
        </p>
      )}

      {episode.status === 'prepared' && destination === 'downloads' && (
        <button
          onClick={onSave}
          className="mt-2 inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-xl text-xs font-bold text-amber-800 dark:text-amber-200 bg-amber-50 dark:bg-amber-950/40 hover:bg-amber-100 dark:hover:bg-amber-900/40 border border-amber-300/70 dark:border-amber-800/60 transition-colors"
        >
          <Download className="w-3.5 h-3.5" />
          Save this file
        </button>
      )}

      {episode.error && (
        <p className="mt-1.5 text-[11px] font-medium text-rose-600 dark:text-rose-400">
          {episode.error}
        </p>
      )}
    </div>
  );
};

const JobCard: React.FC<{
  job: DeviceDownloadJob;
  expanded: boolean;
  onToggle: () => void;
  onSaveFile: (episodeId: string) => void;
}> = ({ job, expanded, onToggle, onSaveFile }) => {
  const percent = jobPercent(job);
  const tone = TONE_BY_STATUS[job.status];
  const { done, total } = jobBytes(job);
  const live = isLive(job.status);
  const finished = isTerminal(job.status);
  return (
    <div className="premium-details ml-glass ml-spring-in rounded-3xl border border-slate-200/70 dark:border-white/[0.08] p-4 sm:p-5 shadow-card space-y-4">
      <div className="flex items-start gap-3 sm:gap-4">
        <div className="w-14 sm:w-16 shrink-0 rounded-xl overflow-hidden border border-slate-200/80 dark:border-slate-800 shadow-xs">
          <MovieCardPoster
            poster={job.poster}
            title={job.title}
            genre={job.genre}
            aspectRatioClass="aspect-[2/3]"
          />
        </div>

        <div className="flex-1 min-w-0 space-y-1.5">
          <div className="flex items-start justify-between gap-2">
            <h3 className="text-sm sm:text-base font-extrabold text-slate-900 dark:text-white font-display leading-snug truncate">
              {cleanMovieTitle(job.title)}
            </h3>
            <StatusPill status={job.status} />
          </div>

          <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-[11px] font-medium text-slate-500 dark:text-slate-400">
            {job.year && <span>{job.year}</span>}
            {job.genre && <span>• {job.genre}</span>}
            <span>•</span>
            <span>
              {job.episodes.length} {job.episodes.length === 1 ? 'file' : 'files'}
            </span>
          </div>

          <p className="text-[11px] text-slate-500 dark:text-slate-400 flex items-center gap-1.5 min-w-0">
            <FolderOpen className="w-3.5 h-3.5 shrink-0 text-brand-500" />
            <span className="truncate font-mono">{job.location || 'Your device'}</span>
          </p>

        </div>
      </div>

      {job.destination === 'downloads' && job.status !== 'sent' && (() => {
        const next = job.episodes.find((episode) => episode.status === 'prepared' && episode.stream_url);
        const remaining = job.episodes.filter(
          (episode) => !['sent', 'saved'].includes(episode.status)
        ).length;
        const auto = browserAutoChain(job.id);
        return (
          <div className="space-y-2.5 rounded-2xl border border-champagne-500/30 bg-champagne-500/[0.07] p-3">
            <div className="flex items-start gap-2">
              <Smartphone className="mt-0.5 h-4 w-4 shrink-0 text-champagne-500" />
              <p className="text-[11px] font-medium leading-relaxed text-slate-700 dark:text-slate-300">
                {auto
                  ? 'Auto-continue is on — queued episodes are handed to your browser one after another.'
                  : 'Your browser saves one file at a time. MovieLoad queues the rest and prepares the next episode for you.'}
              </p>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              {next ? (
                <button
                  onClick={() => onSaveFile(next.id)}
                  className="ml-press ml-gold inline-flex items-center gap-1.5 rounded-xl px-3.5 py-2 text-xs font-bold"
                >
                  <Download className="h-3.5 w-3.5" />
                  Save Episode {next.episode_num}{remaining > 1 ? ` · ${remaining} left` : ''}
                </button>
              ) : (
                <span className="inline-flex items-center gap-1.5 rounded-xl border border-white/10 bg-white/[0.05] px-3 py-2 text-xs font-bold text-slate-500 dark:text-slate-400">
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  Preparing next episode…
                </span>
              )}
              <button
                onClick={() => setBrowserAutoChain(job.id, !auto)}
                className="ml-press inline-flex items-center gap-1.5 rounded-xl border border-white/10 bg-white/[0.06] px-2.5 py-2 text-[11px] font-bold text-slate-600 dark:text-slate-300"
                title="Automatically hand each queued episode to your browser"
              >
                {auto ? (
                  <CheckCircle2 className="h-3.5 w-3.5 text-emerald-500" />
                ) : (
                  <Pause className="h-3.5 w-3.5" />
                )}
                {auto ? 'Auto-continue on' : 'Tap each'}
              </button>
            </div>
            <p className="text-[10px] text-slate-500 dark:text-slate-400">
              Ordered files: MovieLoad / Title / Season 01 / Title - S01E01.mp4 — nothing is stored on the server.
            </p>
          </div>
        );
      })()}

      {job.status === 'sent' ? (
        <p className="text-[11px] font-semibold text-slate-500 dark:text-slate-400">
          {job.episodes.length} file{job.episodes.length === 1 ? '' : 's'} handed to your browser
          {total > 0 ? ` · ${formatBytes(total)} total` : ''}
        </p>
      ) : (
        <div className="space-y-1.5">
          <ProgressTrack value={percent} tone={tone} />
          <div className="flex items-center justify-between text-[11px] font-semibold text-slate-500 dark:text-slate-400">
            <span>
              {total > 0 ? `${formatBytes(done)} of ${formatBytes(total)}` : formatBytes(done)}
            </span>
            <span>{percent}%</span>
          </div>
        </div>
      )}

      {job.error && (
        <p className="rounded-xl bg-rose-50 dark:bg-rose-950/40 border border-rose-200 dark:border-rose-900/60 px-3 py-2 text-[11px] font-medium text-rose-700 dark:text-rose-300">
          {job.error}
        </p>
      )}

      <div className="flex flex-wrap items-center gap-2">
        {live && job.status !== 'paused' ? (
          <button
            onClick={() => pauseJob(job.id)}
            className="inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-xl text-xs font-bold text-slate-600 dark:text-slate-300 bg-slate-100 dark:bg-white/[0.06] hover:bg-slate-200 dark:hover:bg-white/[0.1] transition-colors border border-slate-200/70 dark:border-white/[0.08]"
          >
            <Pause className="w-3.5 h-3.5" />
            Pause
          </button>
        ) : null}

        {job.status === 'paused' && (
          <button
            onClick={() => resumeJob(job.id)}
            className="inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-xl text-xs font-bold text-emerald-700 dark:text-emerald-300 bg-emerald-50 dark:bg-emerald-950/40 hover:bg-emerald-100 dark:hover:bg-emerald-900/40 transition-colors border border-emerald-200/70 dark:border-emerald-800/60"
          >
            <Play className="w-3.5 h-3.5" />
            Resume
          </button>
        )}

        {(job.status === 'failed' || job.status === 'cancelled') && (
          <button
            onClick={() => retryJob(job.id)}
            className="inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-xl text-xs font-bold text-brand-700 dark:text-brand-300 bg-brand-50 dark:bg-brand-950/40 hover:bg-brand-100 dark:hover:bg-brand-900/40 transition-colors border border-brand-200/70 dark:border-brand-800/60"
          >
            <RotateCcw className="w-3.5 h-3.5" />
            Retry
          </button>
        )}

        {job.status === 'sent' && (
          <p className="w-full text-[11px] text-slate-500 dark:text-slate-400">
            Handed to your browser. Check its Downloads list to confirm each file arrived —
            MovieLoad cannot verify saves made by the browser itself.
          </p>
        )}

        {live && (
          <button
            onClick={() => cancelJob(job.id)}
            className="inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-xl text-xs font-bold text-rose-600 dark:text-rose-400 bg-rose-50 dark:bg-rose-950/40 hover:bg-rose-100 dark:hover:bg-rose-900/40 transition-colors border border-rose-200/60 dark:border-rose-800/40"
          >
            <XCircle className="w-3.5 h-3.5" />
            Cancel
          </button>
        )}

        {finished && (
          <button
            onClick={() => dismissJob(job.id)}
            className="inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-xl text-xs font-bold text-slate-500 dark:text-slate-400 bg-slate-50 dark:bg-white/[0.04] hover:bg-slate-100 dark:hover:bg-white/[0.08] transition-colors border border-slate-200/70 dark:border-white/[0.06]"
          >
            <Trash2 className="w-3.5 h-3.5" />
            Remove
          </button>
        )}

        <button
          onClick={onToggle}
          className="ml-auto inline-flex items-center gap-1 px-2 py-1.5 rounded-xl text-xs font-bold text-slate-500 dark:text-slate-400 hover:bg-slate-100 dark:hover:bg-white/[0.06] transition-colors"
        >
          {expanded ? <ChevronUp className="w-3.5 h-3.5" /> : <ChevronDown className="w-3.5 h-3.5" />}
          {expanded ? 'Hide files' : 'Show files'}
        </button>
      </div>

      {expanded && (
        <div className="space-y-2 pt-1">
          {job.episodes.map((episode) => (
            <EpisodeRow
              key={episode.id}
              episode={episode}
              destination={job.destination}
              onSave={() => onSaveFile(episode.id)}
            />
          ))}
        </div>
      )}
    </div>
  );
};

export const DownloadsView: React.FC = () => {
  const { jobs, folder } = useDeviceDownloads();
  const { addToast } = useToast();
  const [expanded, setExpanded] = useState<Set<string>>(new Set());

  const handleChooseFolder = async () => {
    const ok = await chooseDownloadFolder();
    addToast(
      ok ? 'Download folder updated. Files will be saved there.' : 'No folder was selected.',
      ok ? 'success' : 'info',
      ok ? 'Folder Ready' : 'Folder Selection'
    );
  };

  const toggleExpanded = (jobId: string) => {
    setExpanded((prev) => {
      const next = new Set(prev);
      if (next.has(jobId)) next.delete(jobId);
      else next.add(jobId);
      return next;
    });
  };

  const liveJobs = jobs.filter((job) => isLive(job.status));
  const finishedJobs = jobs.filter((job) => isTerminal(job.status));
  const active = activeJobCount(jobs);

  return (
    <div className="space-y-6 pb-28 md:pb-12 animate-fadeIn">
      <header className="ml-aurora ml-glass ml-spring-in rounded-[1.75rem] px-5 sm:px-7 py-6 sm:py-8 shadow-card space-y-2">
        <div className="flex items-start justify-between gap-3">
          <div>
            <h1 className="ml-large-title text-slate-900 dark:text-white font-display flex items-center gap-2">
              <Download className="ml-platinum h-6 w-6" />
              Downloads
            </h1>
            <p className="text-xs sm:text-sm text-slate-500 dark:text-slate-400 mt-2 max-w-2xl">
              Files travel straight from the source to your device. MovieLoad&apos;s server never
              keeps a copy.
            </p>
          </div>
          {active > 0 && (
            <span className="ml-chip ml-chip-active rounded-full px-2.5 py-1 text-xs font-bold shrink-0">
              {active} active
            </span>
          )}
        </div>
      </header>

      {/* Champagne section divider */}
      <div className="ml-rule" />

      {/* Destination card */}
      {folder.supported && folder.optedIn ? (
        <div className="flex flex-col sm:flex-row sm:items-center gap-3 p-4 rounded-2xl ml-glass ml-spring-in border border-slate-200/70 dark:border-white/[0.08] shadow-card">
          <div className="ml-icon-tile ml-platinum p-2.5 rounded-xl shrink-0 self-start">
            <FolderOpen className="w-5 h-5" />
          </div>
          <div className="flex-1 min-w-0">
            <p className="text-sm font-bold text-slate-900 dark:text-white truncate">
              {folder.ready
                ? `Saving into "${folder.name}"`
                : folder.name
                ? `Access to "${folder.name}" expired`
                : 'Choose where your files should go'}
            </p>
            <p className="text-[11px] text-slate-500 dark:text-slate-400 mt-0.5">
              Ordered layout: <span className="font-mono">MovieLoad / Title / Season 01 / Title - S01E01.mp4</span>
            </p>
            {folder.error ? (
              <p className="text-[11px] text-rose-600 dark:text-rose-400 mt-1 font-medium">
                {folder.error}
              </p>
            ) : !folder.ready && folder.name ? (
              <p className="text-[11px] text-amber-600 dark:text-amber-400 mt-1 font-medium">
                Your browser needs permission again before writing files.
              </p>
            ) : null}
          </div>
          <button
            onClick={() => void handleChooseFolder()}
            className="shrink-0 self-start sm:self-center px-3.5 py-2 rounded-xl text-xs font-bold bg-slate-100 hover:bg-slate-200 dark:bg-white/[0.06] dark:hover:bg-white/[0.1] text-slate-700 dark:text-slate-200 transition-colors border border-slate-200/70 dark:border-white/[0.08]"
          >
            {folder.ready ? 'Change folder' : 'Allow folder'}
          </button>
        </div>
      ) : (
        <div className="flex items-start gap-3 p-4 rounded-2xl ml-glass ml-spring-in border border-slate-200/70 dark:border-white/[0.08] shadow-card">
          <div className="ml-icon-tile ml-platinum p-2.5 rounded-xl shrink-0">
            <Smartphone className="w-5 h-5" />
          </div>
          <div className="flex-1 min-w-0">
            <p className="text-sm font-bold text-slate-900 dark:text-white">
              Saved by your browser
            </p>
            <p className="text-[11px] text-slate-500 dark:text-slate-400 mt-0.5 leading-relaxed">
              This browser cannot write folders directly. Episodes download one after another in
              order, with names like <span className="font-mono">Title - S01E01.mkv</span>. Tap Save
              for the first one; the rest stay queued and are prepared for you. Desktop Chrome/Edge
              can save straight to a folder — switch to a folder in Settings.
            </p>
          </div>
        </div>
      )}

      <div className="flex items-center gap-2 text-[11px] text-slate-500 dark:text-slate-400">
        <ShieldCheck className="w-3.5 h-3.5 text-emerald-500 shrink-0" />
        <span>
          Every file is checked for real video bytes before it is marked saved. A page or error
          response is discarded, never renamed as a movie.
        </span>
      </div>

      {jobs.length === 0 ? (
        <div className="text-center py-16 px-6 rounded-3xl ml-glass ml-spring-in border border-dashed border-slate-300/80 dark:border-white/[0.1]">
          <div className="ml-icon-tile mx-auto w-12 h-12 rounded-2xl flex items-center justify-center mb-4">
            <Download className="w-6 h-6 text-champagne-600 dark:text-champagne-300" />
          </div>
          <h2 className="text-sm font-bold text-slate-900 dark:text-white">No downloads yet</h2>
          <p className="text-xs text-slate-500 dark:text-slate-400 mt-1 max-w-sm mx-auto">
            Pick a title, choose the episodes you want, and MovieLoad will send them to this
            device.
          </p>
        </div>
      ) : (
        <div className="space-y-8">
          {liveJobs.length > 0 && (
            <section className="space-y-3">
              <h2 className="text-xs font-bold uppercase tracking-wider text-slate-400 dark:text-slate-500">
                In progress
              </h2>
              <div className="space-y-3">
                {liveJobs.map((job) => (
                  <JobCard
                    key={job.id}
                    job={job}
                    expanded={expanded.has(job.id)}
                    onToggle={() => toggleExpanded(job.id)}
                    onSaveFile={(episodeId) => saveBrowserFile(job.id, episodeId)}
                  />
                ))}
              </div>
            </section>
          )}

          {finishedJobs.length > 0 && (
            <section className="space-y-3">
              <div className="flex items-center justify-between gap-2">
                <h2 className="text-xs font-bold uppercase tracking-wider text-slate-400 dark:text-slate-500">
                  On your device
                </h2>
                <button
                  onClick={clearFinishedJobs}
                  className="text-[11px] font-bold text-slate-500 dark:text-slate-400 hover:text-slate-800 dark:hover:text-slate-200 transition-colors"
                >
                  Clear finished
                </button>
              </div>
              <div className="space-y-3">
                {finishedJobs.map((job) => (
                  <JobCard
                    key={job.id}
                    job={job}
                    expanded={expanded.has(job.id)}
                    onToggle={() => toggleExpanded(job.id)}
                    onSaveFile={(episodeId) => saveBrowserFile(job.id, episodeId)}
                  />
                ))}
              </div>
            </section>
          )}
        </div>
      )}

      <div className="ml-platinum-surface space-y-2 rounded-2xl p-4">
        <div className="flex items-center gap-2">
          <AlertTriangle className="ml-platinum h-4 w-4 shrink-0" />
          <p className="text-xs font-bold text-slate-800 dark:text-slate-100">Before you download</p>
        </div>
        <ul className="space-y-1 text-[11px] leading-relaxed text-slate-600 dark:text-slate-300">
          <li>• Downloads can fail on a weak or unstable network — keep the connection steady until every episode finishes.</li>
          <li>• Automatic retrieval can miss an episode or be blocked by a source host. Check the queue and retry anything that failed.</li>
          <li>• Files are checked for real video bytes before saving; a page or error response is never renamed as a movie.</li>
        </ul>
      </div>
    </div>
  );
};
