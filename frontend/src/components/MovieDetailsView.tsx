import React, { useState, useEffect } from 'react';
import {
  ArrowLeft,
  Download,
  CheckSquare,
  Square,
  AlertCircle,
  Loader2,
  Play,
  Calendar,
  Layers,
  CheckCircle2,
  HardDriveDownload,
} from 'lucide-react';
import { CatalogItem, SeriesDetail, Episode, DeviceDownloadRequest } from '../types';
import { MovieCardPoster } from './MovieCardPoster';
import { PinButton } from './PinButton';
import { savedEpisodeIndex, qualityTag, useDeviceDownloads } from '../utils/deviceDownloads';

interface MovieDetailsViewProps {
  item: CatalogItem;
  genreName: string;
  onBack: () => void;
  onStartDownload: (request: DeviceDownloadRequest) => void;
  onPlayDirectStream?: (streamUrl: string, title: string) => void;
}

import { cleanMovieTitle, cleanEpisodeTitle } from '../utils/cleanEpisodeTitle';

export const MovieDetailsView: React.FC<MovieDetailsViewProps> = ({
  item,
  genreName,
  onBack,
  onStartDownload,
  onPlayDirectStream,
}) => {
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [details, setDetails] = useState<SeriesDetail | null>(null);
  const [selectedIndices, setSelectedIndices] = useState<Set<number>>(new Set());
  const device = useDeviceDownloads();

  useEffect(() => {
    let mounted = true;
    const loadDetails = async () => {
      setLoading(true);
      setError(null);
      setDetails(null);
      setSelectedIndices(new Set());
      try {
        const res = await fetch(`/api/details?url=${encodeURIComponent(item.url)}`);
        const data: SeriesDetail = await res.json();
        if (!res.ok) {
          throw new Error(data.error || 'Failed to load details for this title.');
        }
        if (!mounted) return;
        setDetails(data);

        const title = data.title || item.title;
        const episodes = data.episodes || [];
        const isSeriesView =
          data.is_series !== undefined
            ? data.is_series
            : episodes.length > 1 && !title.toLowerCase().includes('movie');
        const known = savedEpisodeIndex(title);
        const missing = new Set<number>();
        episodes.forEach((episode, index) => {
          const number = episode.episode_num || ep_num(episode) || index + 1;
          const saved = isSeriesView
            ? known.episodes.has(number)
            : known.variants.has(qualityTag(episode.text || '').toUpperCase());
          if (!saved) missing.add(index);
        });
        setSelectedIndices(missing);
      } catch (err: any) {
        if (!mounted) return;
        setError(err.message || 'We could not load information for this title. Please try again.');
      } finally {
        if (mounted) setLoading(false);
      }
    };
    loadDetails();
    return () => {
      mounted = false;
    };
  }, [item.url, item.title]);

  const toggleEpisode = (idx: number) => {
    const next = new Set(selectedIndices);
    if (next.has(idx)) {
      next.delete(idx);
    } else {
      next.add(idx);
    }
    setSelectedIndices(next);
  };

  const selectAll = () => {
    if (!details?.episodes) return;
    const available = new Set<number>();
    details.episodes.forEach((_episode, index) => {
      if (!isEpisodeSaved(index)) available.add(index);
    });
    setSelectedIndices(available);
  };

  const deselectAll = () => {
    setSelectedIndices(new Set());
  };

  const handleDownloadClick = () => {
    if (!details?.episodes || selectedIndices.size === 0) return;
    const chosen = details.episodes.filter((_, i) => selectedIndices.has(i));
    const cleanTitle = details.title || item.title;
    const yearVal = item.year ? String(item.year) : null;
    const posterUrl = details?.poster || item.poster || null;
    onStartDownload({
      title: cleanTitle,
      year: yearVal,
      genre: genreName,
      isSeries,
      poster: posterUrl,
      episodes: chosen.map((episode, index) => ({
        ...episode,
        episode_num: isSeries
          ? episode.episode_num || ep_num(episode) || index + 1
          : index + 1,
      })),
    });
  };

  const displayTitle = cleanMovieTitle(details?.title || item.title);
  const posterUrl = details?.poster || item.poster;
  const episodesList = details?.episodes || [];
  const hasEpisodes = episodesList.length > 0;
  const isSeries = details?.is_series !== undefined
    ? details.is_series
    : (hasEpisodes && episodesList.length > 1 && !displayTitle.toLowerCase().includes('movie'));

  const normalizedTitle = (details?.title || item.title || '').toLowerCase().replace(/[^a-z0-9]+/g, ' ').trim();
  const liveJob = device.jobs.find(
    (job) =>
      job.title.toLowerCase().replace(/[^a-z0-9]+/g, ' ').trim() === normalizedTitle &&
      ['queued', 'preparing', 'downloading', 'verifying'].includes(job.status)
  );
  const savedIndex = savedEpisodeIndex(details?.title || item.title);

  function ep_num(episode: Episode): number | undefined {
    return episode.episode_num ?? episode.ep_num;
  }

  function isEpisodeSaved(index: number): boolean {
    const episode = episodesList[index];
    if (!episode) return false;
    if (isSeries) {
      const number = episode.episode_num || ep_num(episode) || index + 1;
      return savedIndex.episodes.has(number);
    }
    return savedIndex.variants.has(qualityTag(episode.text || '').toUpperCase());
  }

  const savedCount = episodesList.filter((_episode, index) => isEpisodeSaved(index)).length;
  const missingCount = episodesList.length - savedCount;
  const isFullySaved = hasEpisodes && savedCount === episodesList.length;
  const activeEpisodeNumber = liveJob
    ? liveJob.episodes.find((episode) => episode.status === 'downloading' || episode.status === 'preparing')
        ?.episode_num
    : undefined;

  const getMediaBadgeLabel = (ep: Episode, idx: number): string => {
    if (isSeries) {
      const epNum = ep.episode_num || ep.ep_num || idx + 1;
      return `EP ${epNum < 10 ? `0${epNum}` : epNum}`;
    }
    const t = (ep.text || '').toUpperCase();
    if (t.includes('1080P') || t.includes('1080')) return '1080P';
    if (t.includes('720P') || t.includes('720')) return '720P';
    if (t.includes('480P') || t.includes('480')) return '480P';
    if (t.includes('2160P') || t.includes('4K')) return '4K';
    if (t.includes('HD')) return 'HD';
    return episodesList.length > 1 ? `OPT 0${idx + 1}` : 'FULL';
  };

  return (
    <div className="space-y-7 pb-28 md:pb-12 animate-fadeIn">
      {/* Top Context Navigation Bar (Desktop) */}
      <div className="hidden md:flex items-center justify-between gap-4 py-2 border-b border-slate-200 dark:border-white/[0.08]">
        <button
          onClick={onBack}
          className="ml-chip ml-press inline-flex items-center gap-2 px-3 py-2 rounded-xl text-sm font-bold text-slate-700 dark:text-slate-200"
          aria-label="Go back to previous page"
        >
          <ArrowLeft className="w-5 h-5 text-brand-500" />
          <span>Back</span>
        </button>

        <span className="text-xs font-semibold text-slate-400 dark:text-slate-500 truncate max-w-[200px] sm:max-w-xs">
          {genreName} • {isSeries ? 'Series' : 'Feature Movie'}
        </span>
      </div>

      {/* Main Details Presentation */}
      <div className="relative">
        {posterUrl && (
          <div aria-hidden="true" className="absolute -inset-x-4 sm:-inset-x-6 -top-10 h-64 sm:h-80 overflow-hidden rounded-[2.5rem] -z-10 pointer-events-none">
            <img src={posterUrl} alt="" className="h-full w-full object-cover blur-[56px] scale-125 opacity-20 dark:opacity-[0.14]" />
            <div className="absolute inset-0 bg-gradient-to-b from-transparent via-white/75 to-white dark:via-ink-950/80 dark:to-ink-950" />
          </div>
        )}
        <div className="premium-details ml-glass ml-spring-in rounded-[2rem] border border-slate-200/70 dark:border-white/[0.08] p-5 sm:p-8 shadow-card space-y-7">
        <div className="flex flex-col md:flex-row gap-6 md:gap-8 items-start">
          {/* Poster Container */}
          <div className="w-full sm:w-64 md:w-72 shrink-0 self-center md:self-start">
            <div className="relative aspect-[2/3] w-full rounded-2xl overflow-hidden shadow-card border border-slate-200/80 dark:border-slate-800">
              <MovieCardPoster
                poster={posterUrl}
                title={displayTitle}
                genre={genreName}
                aspectRatioClass="aspect-[2/3]"
              />
              {item.year && (
                <span className="absolute top-3 left-3 px-2.5 py-1 rounded-lg bg-black/70 text-white text-xs font-bold backdrop-blur-md border border-white/10 z-10">
                  {item.year}
                </span>
              )}
            </div>
          </div>

          {/* Metadata & Details Column */}
          <div className="flex-1 space-y-4 w-full min-w-0">
            {/* Genre & Category Badges */}
            <div className="flex flex-wrap items-center gap-2">
              <PinButton item={{ title: displayTitle, url: item.url, poster: posterUrl || undefined, genre: genreName, site: item.site, year: item.year, episodes: episodesList.length }} />
              <span className="px-3 py-1 rounded-full text-xs font-bold tracking-wide uppercase bg-brand-50 dark:bg-brand-950/40 text-brand-600 dark:text-brand-400 border border-brand-200 dark:border-brand-800/60">
                {genreName}
              </span>
              {item.year && (
                <span className="flex items-center gap-1 px-3 py-1 rounded-full text-xs font-semibold bg-slate-100 dark:bg-slate-800 text-slate-700 dark:text-slate-300">
                  <Calendar className="w-3.5 h-3.5 text-slate-400" />
                  {item.year}
                </span>
              )}
              <span className="flex items-center gap-1 px-3 py-1 rounded-full text-xs font-semibold bg-slate-100 dark:bg-slate-800 text-slate-700 dark:text-slate-300">
                <Layers className="w-3.5 h-3.5 text-slate-400" />
                {isSeries ? `${episodesList.length} Episodes` : 'Single Movie'}
              </span>
            </div>

            {/* Title */}
            <h1 className="ml-large-title text-slate-900 dark:text-white font-display break-words">
              {displayTitle}
            </h1>
            <div className="ml-rule" />

            {/* Synopsis / Plot Overview */}
            <div className="space-y-1.5">
              <h3 className="text-xs font-bold uppercase tracking-wider text-slate-400 dark:text-slate-500">
                Overview
              </h3>
              <p className="text-sm text-slate-600 dark:text-slate-300 leading-relaxed font-sans min-h-[3rem]">
                {loading ? (
                  <span className="inline-flex items-center gap-2 text-slate-400 dark:text-slate-500 py-1 animate-pulse">
                    <Loader2 className="w-3.5 h-3.5 animate-spin shrink-0" />
                    <span>Loading plot overview...</span>
                  </span>
                ) : (
                  details?.synopsis || "Plot summary unavailable at the moment."
                )}
              </p>
            </div>

            {/* Device-side status: never claim a file exists unless the browser wrote it */}
            {liveJob && (
              <div className="p-3.5 rounded-2xl bg-amber-50 dark:bg-amber-950/40 border border-amber-200 dark:border-amber-800 text-amber-900 dark:text-amber-200 text-xs sm:text-sm flex items-center gap-2.5 shadow-xs">
                <Loader2 className="w-5 h-5 text-amber-500 animate-spin shrink-0" />
                <div>
                  <p className="font-bold">Downloading to your device</p>
                  <p className="text-[11px] opacity-90">
                    {activeEpisodeNumber
                      ? `Episode ${activeEpisodeNumber} is in progress.`
                      : 'Preparing the first file.'}{' '}
                    Track live progress in the Downloads tab.
                  </p>
                </div>
              </div>
            )}

            {isFullySaved ? (
              <div className="p-3.5 rounded-2xl bg-emerald-50 dark:bg-emerald-950/40 border border-emerald-200 dark:border-emerald-800 text-emerald-900 dark:text-emerald-200 text-xs sm:text-sm flex items-center gap-2.5 shadow-xs">
                <CheckCircle2 className="w-5 h-5 text-emerald-500 shrink-0" />
                <div>
                  <p className="font-bold">Saved on this device</p>
                  <p className="text-[11px] opacity-90">
                    All {savedCount} file{savedCount === 1 ? '' : 's'} were written with verified
                    video bytes. Open them from your Downloads folder or the location shown in the
                    Downloads tab.
                  </p>
                </div>
              </div>
            ) : savedCount > 0 ? (
              <div className="p-3.5 rounded-2xl bg-indigo-50 dark:bg-white/[0.04] border border-indigo-200 dark:border-white/10 text-indigo-900 dark:text-slate-200 text-xs sm:text-sm flex items-center gap-2.5 shadow-xs">
                <HardDriveDownload className="w-5 h-5 text-indigo-500 dark:text-slate-200 shrink-0" />
                <div>
                  <p className="font-bold">
                    {savedCount}/{episodesList.length} already saved to this device
                  </p>
                  <p className="text-[11px] opacity-90">
                    {missingCount} remaining. Only the missing{' '}
                    {isSeries ? 'episodes are' : 'options are'} selected below.
                  </p>
                </div>
              </div>
            ) : null}

            {/* Quick Action Toolbar */}
            <div className="pt-3 flex flex-wrap items-center gap-3">
              {liveJob ? (
                <button
                  disabled
                  className="flex items-center justify-center gap-2 px-6 py-3.5 rounded-2xl bg-amber-500 text-white font-bold text-sm cursor-not-allowed opacity-90 shadow-subtle"
                >
                  <Loader2 className="w-4 h-4 animate-spin" />
                  <span>Downloading to your device...</span>
                </button>
              ) : (
                <button
                  onClick={handleDownloadClick}
                  disabled={loading || selectedIndices.size === 0}
                  className={`ml-press flex items-center justify-center gap-2 px-6 py-3.5 rounded-2xl text-ink-950 font-bold text-sm shadow-champagne disabled:opacity-50 disabled:cursor-not-allowed ${
                    savedCount > 0
                      ? 'bg-gradient-to-br from-indigo-500 to-indigo-700 hover:from-indigo-400 hover:to-indigo-600 dark:from-white dark:to-neutral-300 dark:hover:from-neutral-200 dark:hover:to-neutral-400 dark:shadow-none'
                      : 'ml-gold'
                  }`}
                >
                  {savedCount > 0 ? (
                    <HardDriveDownload className="w-4 h-4" />
                  ) : (
                    <Download className="w-4 h-4" />
                  )}
                  <span>
                    {selectedIndices.size === 0
                      ? isFullySaved
                        ? 'All files saved on this device'
                        : isSeries
                        ? 'Select Episodes to Download'
                        : 'Select Quality to Download'
                      : savedCount > 0
                      ? `Save ${selectedIndices.size} Remaining to Device`
                      : isSeries
                      ? `Download Selected (${selectedIndices.size})`
                      : selectedIndices.size === 1
                      ? 'Download Movie'
                      : `Download Selected (${selectedIndices.size})`}
                  </span>
                </button>
              )}

              {episodesList.length === 1 && episodesList[0].stream_url && onPlayDirectStream && (
                <button
                  onClick={() => onPlayDirectStream(episodesList[0].stream_url!, displayTitle)}
                  className="ml-press flex items-center justify-center gap-2 px-5 py-3.5 rounded-2xl ml-chip text-slate-800 dark:text-slate-200 font-bold text-sm"
                >
                  <Play className="w-4 h-4 text-brand-500 fill-current" />
                  <span>Stream Online</span>
                </button>
              )}
            </div>
          </div>
        </div>

        {/* Error Alert */}
        {error && (
          <div className="p-4 rounded-2xl bg-rose-50 dark:bg-rose-950/40 border border-rose-200 dark:border-rose-900 text-rose-900 dark:text-rose-200 text-sm flex items-start gap-3 shadow-subtle">
            <AlertCircle className="w-5 h-5 text-rose-500 shrink-0 mt-0.5" />
            <div className="flex-1">
              <p className="font-semibold">Unable to load details</p>
              <p className="text-xs opacity-90 mt-0.5">{error}</p>
            </div>
            <button
              onClick={() => window.location.reload()}
              className="px-3 py-1 rounded-lg bg-rose-200/60 dark:bg-rose-900/60 text-xs font-bold hover:bg-rose-200 dark:hover:bg-rose-900 transition-colors shrink-0"
            >
              Retry
            </button>
          </div>
        )}

        {/* Series Episodes / Movie Quality Section */}
        <div className="pt-4 border-t border-slate-200/70 dark:border-white/[0.07] space-y-4">
          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
            <div>
              <h2 className="text-base sm:text-lg font-bold text-slate-900 dark:text-white font-display">
                {isSeries ? 'Episode Selection' : 'Download Quality & Options'}
              </h2>
              <p className="text-xs text-slate-500 dark:text-slate-400">
                {isSeries
                  ? 'Choose the episodes you want to download or stream.'
                  : 'Choose your preferred video resolution or download link.'}
              </p>
            </div>

            {hasEpisodes && (
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={selectAll}
                  className="px-3 py-1.5 rounded-xl text-xs font-bold text-brand-600 dark:text-brand-400 hover:bg-brand-50 dark:hover:bg-brand-950/40 transition-colors"
                >
                  Select All
                </button>
                <span className="text-slate-300 dark:text-slate-700">•</span>
                <button
                  type="button"
                  onClick={deselectAll}
                  className="px-3 py-1.5 rounded-xl text-xs font-bold text-slate-500 dark:text-slate-400 hover:bg-slate-100 dark:hover:bg-slate-800 transition-colors"
                >
                  Deselect All
                </button>
              </div>
            )}
          </div>

          {/* Episode List */}
          {loading ? (
            <div className="py-12 flex flex-col items-center justify-center gap-3 text-slate-500">
              <Loader2 className="w-8 h-8 animate-spin text-brand-500" />
              <p className="text-xs font-medium">Resolving episode catalog...</p>
            </div>
          ) : !hasEpisodes ? (
            <div className="ml-row text-center py-8 rounded-2xl p-4">
              <p className="text-xs text-slate-500 dark:text-slate-400">
                Single movie download ready. Tap &quot;Download Selected&quot; above to begin.
              </p>
            </div>
          ) : (
            <div className="ml-stagger grid grid-cols-1 sm:grid-cols-2 gap-2.5">
              {episodesList.map((ep, idx) => {
                const isSelected = selectedIndices.has(idx);
                const epNum = ep.episode_num || ep.ep_num || idx + 1;
                const saved = isEpisodeSaved(idx);
                const liveEpisode = liveJob?.episodes.find(
                  (jobEpisode) =>
                    jobEpisode.episode_num === (isSeries ? epNum : idx + 1) &&
                    ['queued', 'preparing', 'downloading', 'verifying'].includes(jobEpisode.status)
                );
                const isEpActive = Boolean(liveEpisode);
                const episodeTitle = cleanEpisodeTitle(ep.text || (ep as any).title, epNum, isSeries);

                return (
                  <div
                    key={idx}
                    onClick={() => !saved && !isEpActive && toggleEpisode(idx)}
                    className={`ml-press flex items-center justify-between p-3.5 rounded-2xl border transition-all duration-150 select-none min-h-[52px] ${
                      saved
                        ? 'bg-emerald-50/60 dark:bg-emerald-950/20 border-emerald-200/60 dark:border-emerald-800/40 opacity-75 cursor-default'
                        : isEpActive
                        ? 'bg-amber-50/60 dark:bg-amber-950/20 border-amber-200/60 dark:border-amber-800/40 cursor-default'
                        : isSelected
                        ? 'bg-brand-500/5 dark:bg-brand-950/20 border-brand-500/50 shadow-xs cursor-pointer'
                        : 'ml-card ml-card-hover cursor-pointer'
                    }`}
                  >
                    <div className="flex items-center gap-3 min-w-0 flex-1">
                      <div className="shrink-0">
                        {saved ? (
                          <CheckCircle2 className="w-5 h-5 text-emerald-500 fill-emerald-100 dark:fill-emerald-950/60" />
                        ) : isSelected ? (
                          <CheckSquare className="w-5 h-5 fill-brand-500 text-white" />
                        ) : (
                          <Square className="w-5 h-5 text-slate-300 dark:text-slate-600" />
                        )}
                      </div>

                      <span className={`inline-flex items-center justify-center px-2 py-0.5 rounded-md text-[10px] font-mono font-bold shrink-0 ${
                        saved
                          ? 'bg-emerald-100 dark:bg-emerald-950/60 text-emerald-700 dark:text-emerald-400 border border-emerald-300 dark:border-emerald-800'
                          : isEpActive
                          ? 'bg-amber-100 dark:bg-amber-950/60 text-amber-700 dark:text-amber-400 border border-amber-300 dark:border-amber-800'
                          : isSeries 
                          ? 'bg-slate-100 dark:bg-slate-800 text-brand-600 dark:text-brand-400' 
                          : 'bg-brand-50 dark:bg-brand-950/40 text-brand-600 dark:text-brand-400 border border-brand-200 dark:border-brand-800/60'
                      }`}>
                        {getMediaBadgeLabel(ep, idx)}
                      </span>

                      <div className="flex flex-col min-w-0">
                        <span
                          className={`text-xs font-bold truncate ${
                            saved
                              ? 'text-emerald-900 dark:text-emerald-200'
                              : isSelected
                              ? 'text-slate-900 dark:text-white'
                              : 'text-slate-600 dark:text-slate-400'
                          }`}
                        >
                          {episodeTitle}
                        </span>

                        {saved ? (
                          <span className="text-[10px] text-emerald-600 dark:text-emerald-400 font-semibold">
                            Saved on this device
                          </span>
                        ) : isEpActive ? (
                          <span className="text-[10px] text-amber-600 dark:text-amber-400 font-semibold flex items-center gap-1">
                            <Loader2 className="w-2.5 h-2.5 animate-spin" />
                            {liveEpisode?.status === 'downloading'
                              ? 'Downloading...'
                              : liveEpisode?.status === 'verifying'
                              ? 'Checking file...'
                              : 'Preparing...'}
                          </span>
                        ) : null}
                      </div>
                    </div>

                    {/* Stream online only: saved device files are not addressable from the tab */}
                    {!saved && ep.stream_url && onPlayDirectStream ? (
                      <button
                        type="button"
                        onClick={(e) => {
                          e.stopPropagation();
                          onPlayDirectStream(ep.stream_url!, `${displayTitle} - Ep ${epNum}`);
                        }}
                        className="p-1.5 rounded-lg text-slate-400 hover:text-brand-500 hover:bg-slate-100 dark:hover:bg-slate-800 transition-colors shrink-0 ml-2"
                        title="Stream Online"
                      >
                        <Play className="w-3.5 h-3.5 fill-current" />
                      </button>
                    ) : null}
                  </div>
                );
              })}
            </div>
          )}
        </div>
        </div>
      </div>
    </div>
  );
};
