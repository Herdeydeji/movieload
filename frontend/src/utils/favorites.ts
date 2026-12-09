import { useSyncExternalStore } from 'react';
import type { CatalogItem, FavoriteEntry, FavoriteState } from '../types';

const STORAGE_KEY = 'movieload.favorites.v1';
const EMPTY: FavoriteState = { version: 1, items: [] };

export function normalizeFavoriteKey(title: string, url: string = ''): string {
  const clean = (value: string) =>
    (value || '')
      .toLowerCase()
      .replace(/\([^)]*\)|\[[^\]]*\]/g, ' ')
      .replace(/\b(19|20)\d{2}\b/g, ' ')
      .replace(/[^a-z0-9]+/g, ' ')
      .trim();
  const primary = clean(title);
  if (primary) return primary;
  return clean(url).slice(0, 120) || 'unknown';
}

function load(): FavoriteState {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    if (!raw) return EMPTY;
    const parsed = JSON.parse(raw) as Partial<FavoriteState>;
    if (!parsed || parsed.version !== 1 || !Array.isArray(parsed.items)) return EMPTY;
    return {
      version: 1,
      items: parsed.items.filter(
        (item): item is FavoriteEntry =>
          Boolean(item) && typeof item.key === 'string' && typeof item.title === 'string' && typeof item.url === 'string'
      ),
    };
  } catch {
    return EMPTY;
  }
}

let state: FavoriteState = load();
const listeners = new Set<() => void>();

function emit(next: FavoriteState): void {
  state = next;
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(next));
  } catch {
    // Storage is optional; keep the in-memory state for this session.
  }
  listeners.forEach((listener) => listener());
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

if (typeof window !== 'undefined') {
  window.addEventListener('storage', (event) => {
    if (event.key !== STORAGE_KEY) return;
    state = load();
    listeners.forEach((listener) => listener());
  });
}

export function useFavorites(): FavoriteState {
  return useSyncExternalStore(
    subscribe,
    () => state,
    () => state
  );
}

export function isFavorite(key: string): boolean {
  return state.items.some((item) => item.key === key);
}

export function pinFavorite(item: CatalogItem): void {
  const key = normalizeFavoriteKey(item.title, item.url);
  if (state.items.some((entry) => entry.key === key)) return;
  const entry: FavoriteEntry = {
    key,
    title: item.title,
    url: item.url,
    poster: item.poster ?? null,
    genre: item.genre,
    site: item.site,
    year: item.year,
    pinnedAt: Date.now(),
    lastSeenEpisodes: item.episodes,
    lastCheckedAt: Date.now(),
  };
  emit({ version: 1, items: [entry, ...state.items] });
}

export function unpinFavorite(key: string): void {
  emit({ version: 1, items: state.items.filter((item) => item.key !== key) });
}

export function toggleFavorite(item: CatalogItem): boolean {
  const key = normalizeFavoriteKey(item.title, item.url);
  if (isFavorite(key)) {
    unpinFavorite(key);
    return false;
  }
  pinFavorite(item);
  return true;
}

/** Number of episodes implied by a catalogue "episodes" label. */
export function episodeCount(value?: string | number): number {
  if (typeof value === 'number') return Math.max(0, value);
  if (!value) return 0;
  const text = String(value);
  const range = text.match(/(\d+)\s*(?:&|,|-|to)\s*(\d+)/i);
  if (range) return Math.max(Number(range[1]), Number(range[2]));
  const numbered = text.match(/S?\d*E(\d+)/i);
  if (numbered) return Number(numbered[1]);
  const any = text.match(/\b\d+\b/);
  return any ? Number(any[0]) : 0;
}

export interface FavoriteUpdate {
  key: string;
  count: number;
  label: string;
  isNew: boolean;
  checkedAt: number;
}

/** Check one pinned title against the live details endpoint. */
export async function checkFavoriteUpdate(entry: FavoriteEntry): Promise<FavoriteUpdate> {
  let count = 0;
  let label = '';
  try {
    const response = await fetch(`/api/details?url=${encodeURIComponent(entry.url)}`);
    if (response.ok) {
      const data = await response.json();
      const episodes = Array.isArray(data.episodes) ? data.episodes : [];
      count = episodes.length;
      const last = episodes[episodes.length - 1];
      label = (last && (last.text || last.episode_num)) || String(count);
    }
  } catch {
    // Keep the last known value; a failed check is not a change.
  }

  const known = episodeCount(entry.lastSeenEpisodes);
  const result: FavoriteUpdate = {
    key: entry.key,
    count,
    label,
    isNew: count > 0 && count > known,
    checkedAt: Date.now(),
  };

  emit({
    version: 1,
    items: state.items.map((item) =>
      item.key === entry.key ? { ...item, lastCheckedAt: result.checkedAt } : item
    ),
  });
  return result;
}

/** Accept the currently known episode count as the new baseline. */
export function markFavoriteSeen(key: string, count: number | string): void {
  emit({
    version: 1,
    items: state.items.map((item) =>
      item.key === key ? { ...item, lastSeenEpisodes: count, lastCheckedAt: Date.now() } : item
    ),
  });
}

export function clearFavorites(): void {
  emit(EMPTY);
}
