import React, { useEffect, useMemo, useState } from 'react';
import {
  ArrowRight,
  Bookmark,
  Check,
  Clock3,
  Download,
  Loader2,
  Pause,
  RefreshCw,
  Trash2,
} from 'lucide-react';
import type { CatalogItem, FavoriteEntry } from '../types';
import type { FavoriteUpdate } from '../utils/favorites';
import { MovieCardPoster } from './MovieCardPoster';
import { useToast } from '../context/ToastContext';
import {
  checkFavoriteUpdate,
  episodeCount,
  markFavoriteSeen,
  unpinFavorite,
  useFavorites,
} from '../utils/favorites';
import { normalizeTitleKey, savedEpisodeIndex, useDeviceDownloads } from '../utils/deviceDownloads';

type Filter = 'all' | 'new' | 'ongoing' | 'downloaded' | 'paused';

interface FavoritesViewProps {
  onSelectMovie: (item: CatalogItem) => void;
}

const FILTERS: Array<{ id: Filter; label: string }> = [
  { id: 'all', label: 'All' },
  { id: 'new', label: 'New Episodes' },
  { id: 'ongoing', label: 'Ongoing' },
  { id: 'downloaded', label: 'Downloaded' },
  { id: 'paused', label: 'Paused' },
];

export const FavoritesView: React.FC<FavoritesViewProps> = ({ onSelectMovie }) => {
  const favorites = useFavorites();
  const { jobs } = useDeviceDownloads();
  const { addToast } = useToast();
  const [filter, setFilter] = useState<Filter>('all');
  const [updates, setUpdates] = useState<Record<string, FavoriteUpdate>>({});
  const [checking, setChecking] = useState<Record<string, boolean>>({});

  const runCheck = async (entry: FavoriteEntry, force = false) => {
    if (checking[entry.key]) return;
    if (!force && Date.now() - entry.lastCheckedAt < 5 * 60 * 1000) return;
    setChecking((prev) => ({ ...prev, [entry.key]: true }));
    try {
      const result = await checkFavoriteUpdate(entry);
      setUpdates((prev) => ({ ...prev, [entry.key]: result }));
    } finally {
      setChecking((prev) => ({ ...prev, [entry.key]: false }));
    }
  };

  useEffect(() => {
    favorites.items.forEach((entry) => void runCheck(entry));
    // Checks are throttled inside runCheck; re-run only when the pinned list changes.
  }, [favorites.items.map((item) => item.key).join(',')]);

  const statusOf = (entry: FavoriteEntry) => {
    const update = updates[entry.key];
    const saved = savedEpisodeIndex(entry.title);
    const job = jobs.find((j) => normalizeTitleKey(j.title) === normalizeTitleKey(entry.title));
    return {
      isNew: Boolean(update?.isNew),
      downloaded: saved.any,
      paused: job?.status === 'paused',
      active: Boolean(job && ['queued', 'preparing', 'downloading', 'verifying'].includes(job.status)),
      failed: job?.status === 'failed',
      count: update?.count ?? episodeCount(entry.lastSeenEpisodes),
      label: update?.label || String(entry.lastSeenEpisodes || ''),
    };
  };

  const visible = useMemo(() => {
    return favorites.items.filter((entry) => {
      const s = statusOf(entry);
      if (filter === 'new') return s.isNew;
      if (filter === 'ongoing') return /ongoing|complete/i.test(String(entry.episodes || '')) || s.count > 0;
      if (filter === 'downloaded') return s.downloaded;
      if (filter === 'paused') return s.paused;
      return true;
    });
  }, [favorites.items, updates, jobs, filter]);

  const newCount = favorites.items.filter((entry) => statusOf(entry).isNew).length;

  const openMovie = (entry: FavoriteEntry) => {
    onSelectMovie({
      title: entry.title,
      url: entry.url,
      poster: entry.poster || undefined,
      genre: entry.genre,
      year: entry.year,
      site: entry.site,
      episodes: entry.lastSeenEpisodes,
    });
  };

  return (
    <div className="space-y-7 ml-safe-bottom animate-in fade-in duration-300">
      <header className="ml-aurora ml-glass ml-spring-in rounded-[1.75rem] px-5 sm:px-7 py-6 sm:py-8 shadow-card">
        <div>
          <h1 className="ml-large-title text-slate-900 dark:text-white">Favourites</h1>
          <p className="text-sm text-slate-500 dark:text-slate-400 mt-1.5">
            {favorites.items.length} pinned {favorites.items.length === 1 ? 'title' : 'titles'}
            {newCount > 0 && (
              <span className="ml-2 px-2 py-0.5 rounded-full text-[11px] font-bold bg-emerald-500/15 text-emerald-600 dark:text-emerald-300">
                {newCount} new {newCount === 1 ? 'episode' : 'episodes'}
              </span>
            )}
          </p>
        </div>
      </header>

      {/* Champagne section divider */}
      <div className="ml-rule" />

      <div className="ml-glass ml-scroll-none flex gap-1 overflow-x-auto rounded-2xl p-1.5">
        {FILTERS.map((option) => (
          <button
            key={option.id}
            onClick={() => setFilter(option.id)}
            className={`ml-segment shrink-0 rounded-xl px-3.5 py-2 text-xs font-bold ${
              filter === option.id
                ? 'ml-gold'
                : 'text-slate-500 dark:text-slate-400 hover:text-slate-900 dark:hover:text-white'
            }`}
          >
            {option.label}
            {option.id === 'new' && newCount > 0 && <span className="ml-1.5">•</span>}
          </button>
        ))}
      </div>

      {!favorites.items.length ? (
        <div className="ml-glass ml-spring-in rounded-[2rem] px-6 py-16 text-center">
          <div className="mx-auto w-16 h-16 rounded-2xl bg-champagne-500/15 flex items-center justify-center mb-5">
            <Bookmark className="w-7 h-7 text-champagne-500" />
          </div>
          <h2 className="text-lg font-bold text-slate-900 dark:text-white">Nothing pinned yet</h2>
          <p className="text-sm text-slate-500 dark:text-slate-400 mt-2 max-w-sm mx-auto">
            Pin an ongoing title and MovieLoad will track new episodes, downloads and playback progress here.
          </p>
        </div>
      ) : !visible.length ? (
        <div className="ml-glass rounded-2xl px-6 py-12 text-center text-sm text-slate-500 dark:text-slate-400">
          Nothing matches this filter.
        </div>
      ) : (
        <div className="space-y-3">
          {visible.map((entry, index) => {
            const status = statusOf(entry);
            return (
              <article
                key={entry.key}
                className="ml-glass ml-spring-in group flex items-center gap-3 sm:gap-4 rounded-2xl p-3 sm:p-4"
                style={{ animationDelay: `${Math.min(index, 8) * 35}ms` }}
              >
                <button onClick={() => openMovie(entry)} className="ml-press w-16 sm:w-20 shrink-0 rounded-xl overflow-hidden">
                  <MovieCardPoster
                    poster={entry.poster}
                    title={entry.title}
                    genre={entry.genre}
                    aspectRatioClass="aspect-[2/3]"
                  />
                </button>

                <div className="flex-1 min-w-0 space-y-1.5">
                  <button onClick={() => openMovie(entry)} className="block text-left">
                    <h3 className="font-bold text-sm sm:text-base text-slate-900 dark:text-white break-words group-hover:text-brand-500 transition-colors leading-snug">
                      {entry.title}
                    </h3>
                  </button>
                  <div className="flex flex-wrap items-center gap-1.5">
                    {entry.genre && (
                      <span className="px-2 py-0.5 rounded-md bg-brand-50 dark:bg-brand-950/40 text-[10px] font-bold text-brand-600 dark:text-brand-300">
                        {entry.genre}
                      </span>
                    )}
                    {entry.year && <span className="text-[11px] text-slate-500 dark:text-slate-400">{entry.year}</span>}
                    {status.isNew && (
                      <span className="px-2 py-0.5 rounded-md bg-emerald-500 text-white text-[10px] font-extrabold ml-pop">
                        NEW · {status.label}
                      </span>
                    )}
                    {status.downloaded && (
                      <span className="px-2 py-0.5 rounded-md bg-sky-500/15 dark:bg-white/[0.08] text-sky-600 dark:text-neutral-200 text-[10px] font-bold flex items-center gap-1">
                        <Download className="w-3 h-3" /> On device
                      </span>
                    )}
                    {status.paused && (
                      <span className="px-2 py-0.5 rounded-md bg-amber-500/15 text-amber-600 dark:text-amber-300 text-[10px] font-bold flex items-center gap-1">
                        <Pause className="w-3 h-3" /> Paused
                      </span>
                    )}
                    {status.failed && !status.paused && (
                      <span className="px-2 py-0.5 rounded-md bg-rose-500/15 text-rose-600 dark:text-rose-300 text-[10px] font-bold">
                        Needs attention
                      </span>
                    )}
                  </div>
                  <p className="text-[11px] text-slate-500 dark:text-slate-400 flex items-center gap-1.5">
                    <Clock3 className="w-3 h-3" />
                    Last checked {new Date(entry.lastCheckedAt).toLocaleDateString()}
                    {status.count > 0 && ` · ${status.count} episodes`}
                  </p>
                </div>

                <div className="flex flex-col sm:flex-row items-end sm:items-center gap-1.5 shrink-0">
                  <button
                    onClick={() => void runCheck(entry, true)}
                    disabled={Boolean(checking[entry.key])}
                    title="Check for new episodes"
                    className="ml-press p-2 rounded-full bg-white/70 dark:bg-white/[0.08] text-slate-500 dark:text-slate-300"
                  >
                    {checking[entry.key] ? <Loader2 className="w-4 h-4 animate-spin" /> : <RefreshCw className="w-4 h-4" />}
                  </button>
                  {status.isNew && (
                    <button
                      onClick={() => {
                        markFavoriteSeen(entry.key, status.count);
                        setUpdates((prev) => ({
                          ...prev,
                          [entry.key]: {
                            key: entry.key,
                            count: status.count,
                            label: status.label,
                            isNew: false,
                            checkedAt: Date.now(),
                          },
                        }));
                        addToast('Marked as seen.', 'success', 'Updated');
                      }}
                      title="Mark as seen"
                      className="ml-press p-2 rounded-full bg-emerald-500/15 text-emerald-600 dark:text-emerald-300"
                    >
                      <Check className="w-4 h-4" />
                    </button>
                  )}
                  <button
                    onClick={() => openMovie(entry)}
                    title="Open details"
                    className="ml-press p-2 rounded-full bg-brand-500/15 text-brand-600 dark:text-brand-300"
                  >
                    <ArrowRight className="w-4 h-4" />
                  </button>
                  <button
                    onClick={() => {
                      unpinFavorite(entry.key);
                      addToast('Removed from favourites.', 'info', 'Unpinned');
                    }}
                    title="Unpin"
                    className="ml-press p-2 rounded-full bg-rose-500/10 text-rose-600 dark:text-rose-300"
                  >
                    <Trash2 className="w-4 h-4" />
                  </button>
                </div>
              </article>
            );
          })}
        </div>
      )}

      <p className="text-center text-[11px] text-slate-500 dark:text-slate-400">
        Favourites, progress and download status stay on this device.
      </p>
    </div>
  );
};
