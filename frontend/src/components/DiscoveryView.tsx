import React, { useState, useEffect, useRef } from 'react';
import {
  Search, Film, Tv, Clapperboard, Video, Sparkles, Flame, Palette, Play,
  RefreshCw, AlertCircle, Zap, Smile, Heart, Skull, Ghost, Rocket,
  Wand2, ShieldAlert, Compass, HelpCircle, Clock, Loader2
} from 'lucide-react';
import { Genre, CatalogItem } from '../types';
import { MovieCardPoster } from './MovieCardPoster';
import { PinButton } from './PinButton';

interface DiscoveryViewProps {
  genres: Genre[];
  selectedGenre: number;
  onSelectGenre: (genreId: number) => void;
  onSelectMovie: (item: CatalogItem) => void;
}

const GENRE_ICONS: Record<string, React.ReactNode> = {
  'film': <Film className="w-4 h-4" />,
  'tv': <Tv className="w-4 h-4" />,
  'clapperboard': <Clapperboard className="w-4 h-4" />,
  'video': <Video className="w-4 h-4" />,
  'sparkles': <Sparkles className="w-4 h-4" />,
  'flame': <Flame className="w-4 h-4" />,
  'palette': <Palette className="w-4 h-4" />,
  'archive': <Palette className="w-4 h-4" />,
  'zap': <Zap className="w-4 h-4" />,
  'smile': <Smile className="w-4 h-4" />,
  'heart': <Heart className="w-4 h-4" />,
  'skull': <Skull className="w-4 h-4" />,
  'ghost': <Ghost className="w-4 h-4" />,
  'rocket': <Rocket className="w-4 h-4" />,
  'wand': <Wand2 className="w-4 h-4" />,
  'shield-alert': <ShieldAlert className="w-4 h-4" />,
  'compass': <Compass className="w-4 h-4" />,
  'help-circle': <HelpCircle className="w-4 h-4" />,
};

interface CacheEntry {
  items: CatalogItem[];
  timestamp: number;
  hasMore?: boolean;
}

const cleanMovieTitle = (title: string): string => {
  if (!title) return '';
  let cleaned = title;
  cleaned = cleaned.replace(/\s*\|\s*(?:download\s+(?:hollywood|nollywood|bollywood|korean|foreign|asian)?\s*(?:movie|drama|series)?|download|free|watch|720p|1080p|480p|hd|web-dl|full\s*movie|foreign\s*movie|movie\s*download|hollywood\s*movie|korean\s*drama|chinese\s*drama|nollywood\s*movie|bollywood\s*movie|complete|series).*$/i, '');
  cleaned = cleaned.replace(/\s*-\s*(?:download\s+(?:hollywood|nollywood|bollywood|korean|foreign|asian)?\s*(?:movie|drama|series)?|download|free|watch|720p|1080p|480p|hd|web-dl|full\s*movie|foreign\s*movie|movie\s*download|hollywood\s*movie|korean\s*drama|chinese\s*drama|nollywood\s*movie|bollywood\s*movie).*$/i, '');
  cleaned = cleaned.replace(/\[\s*(?:download|free|720p|1080p|480p|hd|web-dl|bluray|hindi|english|telugu|tamil|yoruba).*?\]/gi, '');
  cleaned = cleaned.replace(/[\s\-_|:]+$/, '').trim();
  return cleaned || title;
};

/** Route remote artwork through the cached, Referer-aware backend proxy. */
const heroProxySrc = (poster?: string | null): string | null => {
  if (!poster) return null;
  return /^https?:\/\//i.test(poster)
    ? `/api/image-proxy?url=${encodeURIComponent(poster)}`
    : poster;
};

const deduplicateClientItems = (items: CatalogItem[]): CatalogItem[] => {
  const seenKeys = new Set<string>();
  const seenUrls = new Set<string>();
  const result: CatalogItem[] = [];

  for (const it of items) {
    if (!it) continue;
    const rawT = it.title || '';
    const normKey = rawT.toLowerCase().replace(/[\W_]+/g, '');
    const cleanU = (it.url || '').split('?')[0].replace(/\/+$/, '');
    if (!normKey || seenKeys.has(normKey) || (cleanU && seenUrls.has(cleanU))) {
      continue;
    }
    seenKeys.add(normKey);
    if (cleanU) seenUrls.add(cleanU);
    result.push(it);
  }
  return result;
};

// Module-level persistent cache across genre switches and view navigation
const CATALOG_MEMORY_CACHE: Record<string, CacheEntry> = {};
const TRENDING_MEMORY_CACHE: { items: CatalogItem[]; timestamp: number } = { items: [], timestamp: 0 };
const RECS_MEMORY_CACHE: { items: CatalogItem[]; timestamp: number } = { items: [], timestamp: 0 };
const NEWLY_ADDED_MEMORY_CACHE: Record<number, CacheEntry> = {};
const CACHE_TTL_MS = 3 * 60 * 1000; // 3 minutes fresh cache

export const DiscoveryView: React.FC<DiscoveryViewProps> = ({
  genres,
  selectedGenre,
  onSelectGenre,
  onSelectMovie,
}) => {
  const [query, setQuery] = useState('');
  // Only the submitted query drives search results. Typing, refreshing and
  // loading more pages must never start a new search on their own.
  const [activeQuery, setActiveQuery] = useState('');
  const [searching, setSearching] = useState(false);
  const [catalog, setCatalog] = useState<CatalogItem[]>(() => {
    const cached = CATALOG_MEMORY_CACHE[`${selectedGenre}::p1`];
    return cached?.items || [];
  });
  const [trending, setTrending] = useState<CatalogItem[]>(() => TRENDING_MEMORY_CACHE.items);
  const [recommendations, setRecommendations] = useState<CatalogItem[]>(() => RECS_MEMORY_CACHE.items);
  const [newlyAdded, setNewlyAdded] = useState<CatalogItem[]>(() => {
    const cached = NEWLY_ADDED_MEMORY_CACHE[selectedGenre];
    return cached?.items || [];
  });
  const [page, setPage] = useState(1);
  const [hasMore, setHasMore] = useState(true);
  const [loadingMore, setLoadingMore] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [heroIndex, setHeroIndex] = useState(0);

  // Request cancellation and race-condition guards
  const abortControllerRef = useRef<AbortController | null>(null);
  const requestIdRef = useRef<number>(0);
  const newlyRequestIdRef = useRef<number>(0);

  const fetchCatalog = async (
    siteId: number,
    searchQuery: string,
    isManualRefresh = false,
    isBackground = false,
    pageToFetch = 1
  ) => {
    const cleanQuery = searchQuery.trim();
    const cacheKey = `${siteId}:${cleanQuery.toLowerCase()}:p${pageToFetch}`;
    const now = Date.now();

    if (pageToFetch === 1) {
      setPage(1);
      setHasMore(true);
    }

    // Check memory cache first
    const cached = CATALOG_MEMORY_CACHE[cacheKey];
    if (!isManualRefresh && cached && cached.items.length > 0) {
      if (pageToFetch === 1) {
        setCatalog(cached.items);
      } else {
        setCatalog((prev) => deduplicateClientItems([...prev, ...cached.items]));
      }
      setError(null);
      // If cache is fresh, no network fetch needed
      if (now - cached.timestamp < CACHE_TTL_MS) {
        setLoading(false);
        setHasMore(cached.hasMore ?? true);
        return;
      }
      // Stale cache: perform background revalidation without wiping catalog
      isBackground = true;
    }

    // Abort previous in-flight request
    if (abortControllerRef.current) {
      abortControllerRef.current.abort();
    }
    const controller = new AbortController();
    abortControllerRef.current = controller;

    requestIdRef.current += 1;
    const currentRequestId = requestIdRef.current;

    if (!isBackground && (!cached || cached.items.length === 0)) {
      setLoading(true);
    }

    setError(null);

    try {
      let items: CatalogItem[] = [];
      let serverHasMore = true;

      if (cleanQuery && pageToFetch === 1) {
        try {
          const aiRes = await fetch(`/api/search/ai?genre=${siteId}&query=${encodeURIComponent(cleanQuery)}&limit=30`, {
            signal: controller.signal,
          });
          if (aiRes.ok) {
            const aiData = await aiRes.json();
            items = [...(aiData.high_confidence_matches || []), ...(aiData.suggestions || [])];
          }
        } catch (aiErr: any) {
          if (aiErr.name === 'AbortError') return;
        }
      }

      if (!items.length) {
        const qParam = cleanQuery ? `&query=${encodeURIComponent(cleanQuery)}` : '';
        const res = await fetch(`/api/catalog?site=${siteId}${qParam}&page=${pageToFetch}&limit=24`, {
          signal: controller.signal,
        });

        if (currentRequestId !== requestIdRef.current) {
          return;
        }

        const data = await res.json();
        if (!res.ok) {
          throw new Error(data.detail || `We couldn't load the catalog. Please try again.`);
        }

        items = data.items || [];
        serverHasMore = Boolean(data.has_more ?? (items.length >= 8));
        if (data.error && items.length === 0) {
          setError('This movie catalog is temporarily unavailable. Please try another genre or refresh shortly.');
        }
      }

      const deduplicated = deduplicateClientItems(items);
      // Save to persistent memory cache
      CATALOG_MEMORY_CACHE[cacheKey] = { items: deduplicated, timestamp: Date.now(), hasMore: serverHasMore };

      // If site=0 with no search query was fetched, automatically prime individual genre caches
      if (siteId === 0 && !cleanQuery && pageToFetch === 1) {
        const siteBuckets: Record<number, CatalogItem[]> = {};
        for (const it of deduplicated) {
          const itSite = it.site;
          if (typeof itSite === 'number' && itSite > 0) {
            if (!siteBuckets[itSite]) siteBuckets[itSite] = [];
            siteBuckets[itSite].push(it);
          }
        }
        for (const [sId, sItems] of Object.entries(siteBuckets)) {
          const sKey = `${sId}::p1`;
          if (!CATALOG_MEMORY_CACHE[sKey]) {
            CATALOG_MEMORY_CACHE[sKey] = { items: sItems, timestamp: Date.now(), hasMore: true };
          }
        }
      }

      if (pageToFetch === 1) {
        setCatalog(deduplicated);
      } else {
        setCatalog((prev) => deduplicateClientItems([...prev, ...deduplicated]));
      }
      setHasMore(serverHasMore && deduplicated.length > 0);
    } catch (err: any) {
      if (err.name === 'AbortError') {
        return;
      }
      if (currentRequestId === requestIdRef.current) {
        // Only show error message if no items are currently rendered
        if (!cached || cached.items.length === 0) {
          setError('We were unable to load titles right now. Please check your network connection and try again.');
        }
      }
    } finally {
      if (currentRequestId === requestIdRef.current) {
        setLoading(false);
      }
    }
  };

  const handleLoadMore = async () => {
    if (loading || loadingMore || !hasMore) return;
    const nextPage = page + 1;
    setLoadingMore(true);
    try {
      const cleanQuery = activeQuery.trim();
      const qParam = cleanQuery ? `&query=${encodeURIComponent(cleanQuery)}` : '';
      const res = await fetch(`/api/catalog?site=${selectedGenre}${qParam}&page=${nextPage}&limit=24`);
      if (res.ok) {
        const data = await res.json();
        const newItems: CatalogItem[] = data.items || [];
        if (newItems.length === 0) {
          setHasMore(false);
        } else {
          setPage(nextPage);
          setCatalog((prev) => deduplicateClientItems([...prev, ...newItems]));
          setHasMore(Boolean(data.has_more ?? (newItems.length >= 6)));
        }
      } else {
        setHasMore(false);
      }
    } catch (e) {
      console.error('Failed to load more movies:', e);
    } finally {
      setLoadingMore(false);
    }
  };

  // Fetch Trending across all catalogues
  const fetchTrending = async () => {
    const now = Date.now();
    if (TRENDING_MEMORY_CACHE.items.length > 0 && now - TRENDING_MEMORY_CACHE.timestamp < CACHE_TTL_MS) {
      setTrending(TRENDING_MEMORY_CACHE.items);
      return;
    }
    try {
      const res = await fetch('/api/trending?limit=8');
      if (res.ok) {
        const data = await res.json();
        const items = data.items || [];
        TRENDING_MEMORY_CACHE.items = items;
        TRENDING_MEMORY_CACHE.timestamp = Date.now();
        setTrending(items);
      }
    } catch (e) {
      console.error('Failed to load trending items', e);
    }
  };

  // Fetch Recommended (cross-genre balanced)
  const fetchRecommendations = async () => {
    const now = Date.now();
    if (RECS_MEMORY_CACHE.items.length > 0 && now - RECS_MEMORY_CACHE.timestamp < CACHE_TTL_MS) {
      setRecommendations(RECS_MEMORY_CACHE.items);
      return;
    }
    try {
      const res = await fetch('/api/recommendations?limit=8');
      if (res.ok) {
        const data = await res.json();
        const items = data.items || [];
        RECS_MEMORY_CACHE.items = items;
        RECS_MEMORY_CACHE.timestamp = Date.now();
        setRecommendations(items);
      }
    } catch (e) {
      console.error('Failed to load recommendations', e);
    }
  };

  // Fetch Newly Added (for All or specific genre)
  const fetchNewlyAdded = async (siteId: number) => {
    const now = Date.now();
    const currentRequestId = ++newlyRequestIdRef.current;
    const cached = NEWLY_ADDED_MEMORY_CACHE[siteId];
    if (cached && cached.items.length > 0 && now - cached.timestamp < CACHE_TTL_MS) {
      setNewlyAdded(cached.items);
      return;
    }
    try {
      const res = await fetch(`/api/newly-added?site=${siteId}&limit=8`);
      if (!res.ok) return;
      const data = await res.json();
      if (currentRequestId !== newlyRequestIdRef.current) return;
      const items = data.items || [];
      NEWLY_ADDED_MEMORY_CACHE[siteId] = { items, timestamp: Date.now() };
      setNewlyAdded(items);
    } catch (e) {
      console.error('Failed to load newly added items', e);
    }
  };

  // When selectedGenre changes: instantly switch to cached genre data or fetch smoothly
  useEffect(() => {
    setQuery('');
    setActiveQuery('');
    setSearching(false);
    setPage(1);
    setHasMore(true);
    const cacheKey = `${selectedGenre}::p1`;
    const cached = CATALOG_MEMORY_CACHE[cacheKey];
    const cachedNewly = NEWLY_ADDED_MEMORY_CACHE[selectedGenre];
    setNewlyAdded(cachedNewly?.items || []);

    if (cached && cached.items.length > 0) {
      // INSTANT RENDER: 0ms delay, no empty catalog, no skeleton flash!
      setCatalog(cached.items);
      setError(null);
      setLoading(false);

      // Background revalidate if older than TTL
      if (Date.now() - cached.timestamp >= CACHE_TTL_MS) {
        fetchCatalog(selectedGenre, '', false, true, 1);
      }
    } else {
      // Never show the previous genre's titles under the new genre label
      setCatalog([]);
      setError(null);
      // First time loading this genre: fetch smoothly
      fetchCatalog(selectedGenre, '', false, false, 1);
    }

    // Load trending & recommendations if "All" is selected
    if (selectedGenre === 0) {
      fetchTrending();
      fetchRecommendations();
    }

    // Load newly added for current genre
    fetchNewlyAdded(selectedGenre);

    return () => {
      if (abortControllerRef.current) {
        abortControllerRef.current.abort();
      }
      newlyRequestIdRef.current += 1;
    };
  }, [selectedGenre]);

  const handleSearchSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    const nextQuery = query.trim();
    setPage(1);
    setHasMore(true);
    setActiveQuery(nextQuery);
    setSearching(true);
    void fetchCatalog(selectedGenre, nextQuery, true, false, 1).finally(() => setSearching(false));
  };

  const currentGenreObj = genres.find((g) => g.id === selectedGenre);
  // Genre pages show that genre's artwork. "All" builds a small pool from the
  // ranked and newly-added rails so the billboard can cycle between genres.
  const fallbackPoster =
    (selectedGenre === 0
      ? trending[0]?.poster || catalog[0]?.poster
      : catalog[0]?.poster || newlyAdded[0]?.poster) ||
    recommendations[0]?.poster ||
    trending[0]?.poster ||
    catalog[0]?.poster;

  const posters: string[] = [];
  const seenPosters = new Set<string>();
  const addPoster = (poster?: string | null) => {
    if (!poster || seenPosters.has(poster)) return;
    seenPosters.add(poster);
    posters.push(poster);
  };
  if (selectedGenre === 0) {
    [...trending, ...newlyAdded].forEach((item) => addPoster(item.poster));
  }
  addPoster(fallbackPoster);
  const billboardPool = posters.slice(0, 5).map(heroProxySrc).filter(Boolean) as string[];
  const activeHero = Math.min(heroIndex, Math.max(0, billboardPool.length - 1));

  // Rotation belongs to "All" only — a genre choice pins its own artwork.
  useEffect(() => {
    setHeroIndex(0);
  }, [selectedGenre]);

  useEffect(() => {
    if (selectedGenre !== 0 || billboardPool.length < 2) return;
    if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) return;
    const timer = window.setInterval(() => {
      if (document.hidden) return;
      setHeroIndex((index) => (index + 1) % billboardPool.length);
    }, 6000);
    return () => window.clearInterval(timer);
  }, [selectedGenre, billboardPool.length]);

  return (
    <div className="space-y-8">
      {/* 0. Netflix-style full-bleed billboard — artwork carries the page,
          not a bordered dashboard panel. */}
      <section className="ml-billboard-surface relative -mx-4 -mt-4 isolate flex min-h-[270px] flex-col justify-end overflow-hidden sm:-mx-6 sm:-mt-6 sm:min-h-[340px] sm:rounded-[1.5rem] md:-mx-8 md:-mt-8">
        <div className="ml-billboard-art absolute inset-0 -z-10 overflow-hidden">
          {billboardPool.map((src, index) => (
            <img
              key={src}
              src={src}
              alt=""
              aria-hidden="true"
              data-active={index === activeHero}
              className="ml-billboard-layer absolute inset-0 h-full w-full object-cover object-center"
            />
          ))}
          <div className="absolute inset-0 bg-gradient-to-t from-black via-black/75 to-black/20" />
          <div className="absolute inset-0 bg-gradient-to-r from-black/80 via-black/25 to-transparent" />
        </div>
        <div className="px-5 pb-7 pt-24 sm:px-9 sm:pb-9">
          <h1 className="font-display text-[2.6rem] font-extrabold leading-none tracking-[-0.055em] text-white drop-shadow-xl sm:text-6xl">
            Explore
          </h1>
          <p className="mt-3 max-w-xl text-sm leading-relaxed text-white/80 sm:text-base">
            {activeQuery
              ? `Showing matches for “${activeQuery}” across every catalogue.`
              : `Browse ${currentGenreObj?.name || 'every'} title across ${genres.length} catalogues, then save straight to your own device.`}
          </p>
          <div className="mt-4 flex flex-wrap items-center gap-2">
            <span className="rounded-full border border-white/20 bg-black/35 px-3 py-1.5 text-[11px] font-bold text-white/85 backdrop-blur-md">
              {genres.length} genres
            </span>
            <span className="rounded-full border border-white/20 bg-black/35 px-3 py-1.5 text-[11px] font-bold text-white/85 backdrop-blur-md">
              Device-first downloads
            </span>
          </div>
          <button
            type="button"
            onClick={() =>
              document.getElementById('all-curated-titles')?.scrollIntoView({ behavior: 'smooth' })
            }
            className="ml-press ml-gold mt-5 inline-flex items-center gap-2 rounded-full px-5 py-2.5 text-xs font-bold sm:text-sm"
          >
            <Play className="h-3.5 w-3.5 fill-current" />
            Browse catalogue
          </button>
        </div>
      </section>

      {/* 1. Sleek Search Bar — floats below the mobile header while catalogues
          scroll underneath it. */}
      <div className="sticky top-[64px] z-20 -mx-4 px-4 pb-2 pt-2 bg-canvas-light/85 dark:bg-black/85 backdrop-blur-xl md:mx-0 md:px-0 md:top-0">
        <form onSubmit={handleSearchSubmit} className="relative premium-search">
          <input
            id="catalog-search-input"
            name="catalog-search"
            type="text"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder={`Search ${currentGenreObj?.name || 'movies'} by title...`}
            className="w-full ml-glass text-slate-900 dark:text-white placeholder-slate-400 dark:placeholder-slate-500 pl-5 pr-14 py-4 rounded-2xl focus:outline-none text-sm font-medium transition-all"
          />
          <button
            type="submit"
            aria-label="Search"
            title="Search"
            disabled={searching}
            className="ml-press ml-gold absolute right-1.5 top-1/2 -translate-y-1/2 p-2.5 rounded-xl disabled:opacity-60"
          >
            {searching ? <Loader2 className="w-4 h-4 animate-spin" /> : <Search className="w-4 h-4" />}
          </button>
        </form>
      </div>

      {/* 2. Unified Horizontal Category Filter Chips Strip */}
      <div className="flex items-center gap-2 overflow-x-auto pb-1.5 pt-0.5 no-scrollbar -mx-4 px-4 sm:mx-0 sm:px-0">
        {genres.map((genre) => {
          const isSelected = genre.id === selectedGenre;
          return (
            <button
              key={genre.id}
              onClick={() => onSelectGenre(genre.id)}
              className={`ml-chip ml-press flex items-center gap-1.5 px-3.5 py-2 rounded-xl font-bold text-xs whitespace-nowrap shrink-0 ${
                isSelected
                  ? 'ml-chip-active'
                  : 'text-slate-700 dark:text-slate-300'
              }`}
            >
              {GENRE_ICONS[genre.icon] || <Film className="w-3.5 h-3.5" />}
              <span>{genre.name}</span>
            </button>
          );
        })}
      </div>

      {/* SECTION 1: Trending Across Catalogues */}
      {selectedGenre === 0 && !activeQuery && trending.length > 0 && (
        <div className="space-y-3 pt-2">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2">
              <Flame className="ml-platinum h-4 w-4" />
              <h2 className="text-lg sm:text-xl font-semibold tracking-tight text-slate-900 dark:text-white font-display">
                Trending Now
              </h2>
            </div>
            <span className="ml-chip rounded-full px-3 py-1 text-[10px] font-bold uppercase tracking-[0.18em] text-slate-500 dark:text-slate-400">
              Ranked
            </span>
          </div>

          {/* Swipeable Trending Carousel */}
          <div className="-mx-4 flex snap-x gap-3.5 overflow-x-auto pb-3 pt-1 scrollbar-none px-4 pr-[22%] sm:mx-0 sm:px-0 sm:pr-[12%]">
            {trending.map((item, idx) => (
              <div
                key={`tr-${item.site || 0}-${item.url || idx}`}
                onClick={() => onSelectMovie(item)}
                className="ml-card ml-card-hover group relative shrink-0 w-52 sm:w-56 rounded-2xl p-2.5 sm:p-3 cursor-pointer snap-start select-none flex flex-col justify-between"
              >
                <div className="absolute top-2 right-2 z-20"><PinButton item={item} compact /></div>
                <div>
                  <div className="relative aspect-[2/3] rounded-xl overflow-hidden mb-2.5 shadow-subtle">
                    <MovieCardPoster
                      poster={item.poster}
                      title={cleanMovieTitle(item.title)}
                      genre={item.genre}
                      aspectRatioClass="aspect-[2/3]"
                      priority={idx < 2}
                    />
                    <div className="absolute inset-0 bg-gradient-to-t from-black/80 via-black/10 to-transparent pointer-events-none" />

                    {/* Trend Rank Badge */}
                    <div className="ml-gold absolute left-2 top-2 z-10 flex items-center gap-1 rounded-md px-2 py-0.5 text-[10px] font-extrabold shadow-xs">
                      <Flame className="w-3 h-3 fill-slate-950" />
                      <span>#{idx + 1}</span>
                    </div>

                    {/* Ongoing Series Badge */}
                    {(item.release_status === 'ONGOING' || item.release_status === 'PARTIALLY_AVAILABLE') && (
                      <span className="absolute bottom-2 left-2 px-2 py-0.5 rounded-md bg-emerald-600 text-white text-[9px] font-extrabold shadow-xs z-10 backdrop-blur-xs">
                        ONGOING
                      </span>
                    )}

                    {/* Hover Play Button */}
                    <div className="absolute inset-0 bg-black/40 opacity-0 group-hover:opacity-100 flex items-center justify-center transition-opacity">
                      <span className="ml-gold p-2.5 rounded-full transform group-hover:scale-110 transition-transform">
                        <Play className="w-4 h-4 fill-current" />
                      </span>
                    </div>
                  </div>

                  <h3 className="font-bold text-xs sm:text-sm text-slate-900 dark:text-white break-words group-hover:text-amber-500 transition-colors leading-snug">
                    {cleanMovieTitle(item.title)}
                  </h3>
                </div>

                <div className="pt-1.5">
                  <p className="text-[11px] text-slate-500 dark:text-slate-400 break-words">
                    {item.year ? `${item.year} • ` : ''}{item.genre || 'Trending'}
                  </p>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* SECTION 2: Recommended For You (Cross-genre balanced) */}
      {selectedGenre === 0 && !activeQuery && recommendations.length > 0 && (
        <div className="space-y-3 pt-2">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2">
              <h2 className="text-lg sm:text-xl font-semibold tracking-tight text-slate-900 dark:text-white font-display">
                Recommended for You
              </h2>
            </div>
            <span className="ml-chip rounded-full px-3 py-1 text-[10px] font-bold uppercase tracking-[0.18em] text-slate-500 dark:text-slate-400">
              For you
            </span>
          </div>

          {/* Swipeable Recommended Carousel */}
          <div className="-mx-4 flex snap-x gap-3.5 overflow-x-auto pb-3 pt-1 scrollbar-none px-4 pr-[22%] sm:mx-0 sm:px-0 sm:pr-[12%]">
            {recommendations.map((item, idx) => (
              <div
                key={`rec-${item.site || 0}-${item.url || idx}`}
                onClick={() => onSelectMovie(item)}
                className="ml-card ml-card-hover group relative shrink-0 w-52 sm:w-56 rounded-2xl p-2.5 sm:p-3 cursor-pointer snap-start select-none flex flex-col justify-between"
              >
                <div className="absolute top-2 right-2 z-20"><PinButton item={item} compact /></div>
                <div>
                  <div className="relative aspect-[2/3] rounded-xl overflow-hidden mb-2.5 shadow-subtle">
                    <MovieCardPoster
                      poster={item.poster}
                      title={cleanMovieTitle(item.title)}
                      genre={item.genre}
                      aspectRatioClass="aspect-[2/3]"
                      priority={idx < 2}
                    />
                    <div className="absolute inset-0 bg-gradient-to-t from-black/80 via-black/10 to-transparent pointer-events-none" />

                    {/* Recommendation Match Badge */}
                    <div className="absolute top-2 left-2 px-2 py-0.5 rounded-md bg-emerald-600 text-white text-[10px] font-extrabold shadow-xs flex items-center gap-1 z-10">
                      <Sparkles className="w-3 h-3" />
                      <span>{item.recommendation_score || 95}% Match</span>
                    </div>

                    {/* Ongoing Series Badge */}
                    {(item.release_status === 'ONGOING' || item.release_status === 'PARTIALLY_AVAILABLE') && (
                      <span className="absolute bottom-2 left-2 px-2 py-0.5 rounded-md bg-emerald-600 text-white text-[9px] font-extrabold shadow-xs z-10 backdrop-blur-xs">
                        ONGOING
                      </span>
                    )}

                    {/* Hover Play Button */}
                    <div className="absolute inset-0 bg-black/40 opacity-0 group-hover:opacity-100 flex items-center justify-center transition-opacity">
                      <span className="p-2.5 bg-emerald-500 text-white rounded-full shadow-orange-glow transform group-hover:scale-110 transition-transform">
                        <Play className="w-4 h-4 fill-current" />
                      </span>
                    </div>
                  </div>

                  <h3 className="font-bold text-xs sm:text-sm text-slate-900 dark:text-white break-words group-hover:text-emerald-500 transition-colors leading-snug">
                    {cleanMovieTitle(item.title)}
                  </h3>
                </div>

                <div className="pt-1.5">
                  <p className="text-[11px] text-slate-500 dark:text-slate-400 break-words">
                    {item.year ? `${item.year} • ` : ''}{item.genre || 'Top Pick'}
                  </p>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* SECTION 3: Newly Added to Catalogue (for All or specific genre) */}
      {!activeQuery && newlyAdded.length > 0 && (
        <div className="space-y-3 pt-1">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2">
              <Clock className="ml-platinum h-4 w-4" />
              <h2 className="text-lg sm:text-xl font-semibold tracking-tight text-slate-900 dark:text-white font-display">
                Newly Added
              </h2>
            </div>
            <span className="ml-chip rounded-full px-3 py-1 text-[10px] font-bold uppercase tracking-[0.18em] text-slate-500 dark:text-slate-400">
              Fresh
            </span>
          </div>

          {/* Swipeable Newly Added Carousel */}
          <div className="-mx-4 flex snap-x gap-3.5 overflow-x-auto pb-3 pt-1 scrollbar-none px-4 pr-[22%] sm:mx-0 sm:px-0 sm:pr-[12%]">
            {newlyAdded.map((item, idx) => (
              <div
                key={`new-${item.site || selectedGenre}-${item.url || idx}`}
                onClick={() => onSelectMovie(item)}
                className="ml-card ml-card-hover group relative shrink-0 w-48 sm:w-52 rounded-2xl p-2.5 cursor-pointer snap-start select-none flex flex-col justify-between"
              >
                <div className="absolute top-2 right-2 z-20"><PinButton item={item} compact /></div>
                <div>
                  <div className="relative aspect-[2/3] rounded-xl overflow-hidden mb-2 shadow-subtle">
                    <MovieCardPoster
                      poster={item.poster}
                      title={cleanMovieTitle(item.title)}
                      genre={item.genre || currentGenreObj?.name}
                      aspectRatioClass="aspect-[2/3]"
                    />
                    <div className="absolute inset-0 bg-gradient-to-t from-black/80 via-black/10 to-transparent pointer-events-none" />

                    {/* Fresh Arrival Badge */}
                    <span className="absolute top-2 left-2 px-1.5 py-0.5 rounded bg-brand-500 text-white text-[9px] font-bold shadow-xs z-10">
                      {item.newly_added_badge || 'Just Added'}
                    </span>

                    {/* Hover Play Button */}
                    <div className="absolute inset-0 bg-black/40 opacity-0 group-hover:opacity-100 flex items-center justify-center transition-opacity">
                      <span className="p-2 bg-brand-500 text-white rounded-full shadow-orange-glow transform group-hover:scale-110 transition-transform">
                        <Play className="w-3.5 h-3.5 fill-current" />
                      </span>
                    </div>
                  </div>

                  <h3 className="font-bold text-xs text-slate-900 dark:text-white break-words group-hover:text-brand-500 transition-colors leading-snug">
                    {cleanMovieTitle(item.title)}
                  </h3>
                </div>

                <p className="text-[11px] text-slate-500 dark:text-slate-400 mt-1 break-words">
                  {item.year ? `${item.year} • ` : ''}{item.genre || 'New'}
                  {item.release_status === 'ONGOING' ? ' • Ongoing' : ''}
                </p>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* SECTION 3: Main Catalog Grid Section */}
      <div id="all-curated-titles" className="space-y-4 pt-1 scroll-mt-28">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2">
            <h2 className="text-lg md:text-xl font-bold text-slate-900 dark:text-white font-display">
              {currentGenreObj?.name}
            </h2>
          </div>
          <span className="ml-chip rounded-full px-3 py-1 text-[10px] font-bold uppercase tracking-[0.18em] text-slate-500 dark:text-slate-400">
            Catalogue
          </span>
        </div>
        <div className="ml-rule" />

        {/* Error Alert */}
        {error && (
          <div className="p-4 rounded-2xl bg-rose-50 dark:bg-rose-950/40 border border-rose-200 dark:border-rose-900 text-rose-900 dark:text-rose-200 text-sm flex items-start gap-3 shadow-subtle mb-4">
            <AlertCircle className="w-5 h-5 text-rose-500 shrink-0 mt-0.5" />
            <div className="flex-1">
              <p className="font-semibold">Unable to load titles</p>
              <p className="text-xs opacity-90 mt-0.5">{error}</p>
            </div>
            <button
              onClick={() => fetchCatalog(selectedGenre, activeQuery, true)}
              className="px-3 py-1 rounded-lg bg-rose-200/60 dark:bg-rose-900/60 text-xs font-bold hover:bg-rose-200 dark:hover:bg-rose-900 transition-colors shrink-0"
            >
              Retry
            </button>
          </div>
        )}

        {/* Loading Skeletons - only shown when no cached items exist */}
        {loading && catalog.length === 0 ? (
          <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-3 sm:gap-4 md:grid-cols-4 md:gap-5 xl:grid-cols-5">
            {Array.from({ length: 10 }).map((_, i) => (
              <div
                key={i}
                className="ml-skeleton rounded-2xl border border-slate-200/70 dark:border-white/[0.06] p-3 h-64 flex flex-col justify-between"
              >
                <div className="w-full aspect-[2/3] bg-slate-200/70 dark:bg-white/[0.05] rounded-xl" />
                <div className="space-y-2 mt-3">
                  <div className="w-3/4 h-4 bg-slate-200/70 dark:bg-white/[0.05] rounded" />
                  <div className="w-1/2 h-3 bg-slate-100 dark:bg-white/[0.04] rounded" />
                </div>
              </div>
            ))}
          </div>
        ) : catalog.length === 0 ? (
          /* Empty State */
          <div className="ml-glass ml-spring-in text-center py-20 rounded-3xl border border-slate-200/70 dark:border-white/[0.07] p-6">
            <div className="ml-icon-tile w-16 h-16 rounded-2xl text-champagne-600 dark:text-champagne-300 mx-auto flex items-center justify-center mb-3">
              <Film className="w-8 h-8 opacity-80" />
            </div>
            <h3 className="text-base font-bold text-slate-800 dark:text-slate-200">
              No movies found
            </h3>
            <p className="text-xs text-slate-500 dark:text-slate-400 mt-1 max-w-sm mx-auto">
              Try searching for a different title, clear your query, or select another genre from the top bar.
            </p>
          </div>
        ) : (
          /* Movie Card Grid */
          <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-3 sm:gap-4 md:grid-cols-4 md:gap-5 xl:grid-cols-5">
            {catalog.map((item, idx) => (
              <div
                key={`${item.site || selectedGenre}-${item.url || idx}`}
                onClick={() => onSelectMovie(item)}
                className="ml-card ml-card-hover group relative flex flex-col justify-between rounded-xl p-2 sm:p-2.5 cursor-pointer select-none"
              >
                <div className="absolute top-2 right-2 z-20"><PinButton item={item} compact /></div>
                <div className="relative mb-2 flex aspect-[3/4] items-center justify-center overflow-hidden rounded-lg shadow-subtle sm:aspect-[2/3]">
                  {/* Robust 3-tier MovieCardPoster component */}
                  <MovieCardPoster
                    poster={item.poster}
                    title={cleanMovieTitle(item.title)}
                    genre={item.genre || currentGenreObj?.name}
                    aspectRatioClass="aspect-[3/4] sm:aspect-[2/3]"
                    priority={idx < 4 && selectedGenre !== 0}
                  />

                  {/* Gradient shadow for badges readability */}
                  <div className="absolute inset-0 bg-gradient-to-t from-black/80 via-black/10 to-black/30 pointer-events-none" />

                  {/* Hover / Tap Play Overlay in Brand Orange */}
                  <div className="absolute inset-0 bg-black/40 opacity-0 group-hover:opacity-100 flex items-center justify-center transition-opacity">
                    <span className="ml-gold p-2.5 rounded-full transform group-hover:scale-110 transition-transform">
                      <Play className="w-5 h-5 fill-current" />
                    </span>
                  </div>

                </div>

                <div className="space-y-1.5 min-w-0">
                  <h3 className="line-clamp-2 text-[11px] font-bold leading-snug text-slate-900 transition-colors group-hover:text-brand-500 dark:text-white dark:group-hover:text-brand-400 sm:text-xs">
                    {cleanMovieTitle(item.title)}
                  </h3>
                  <div className="flex items-center gap-1.5 overflow-hidden text-[10px] font-medium text-slate-500 dark:text-slate-400 sm:text-[11px]">
                    {item.year && <span className="whitespace-nowrap">{item.year}</span>}
                    {(item.genre || currentGenreObj?.name) && (
                      <span className="hidden whitespace-nowrap rounded-md bg-brand-50 px-1.5 py-0.5 text-brand-700 dark:bg-brand-950/40 dark:text-brand-300 sm:inline-block">
                        {item.genre || currentGenreObj?.name}
                      </span>
                    )}
                    {item.episodes && (
                      <span className="px-1.5 py-0.5 rounded-md bg-slate-100 dark:bg-slate-800 whitespace-nowrap">
                        {item.episodes}
                      </span>
                    )}
                    {(item.release_status === 'ONGOING' || item.release_status === 'PARTIALLY_AVAILABLE') && (
                      <span className="px-1.5 py-0.5 rounded-md bg-emerald-600 text-white whitespace-nowrap">
                        ONGOING
                      </span>
                    )}
                  </div>
                </div>
              </div>
            ))}
          </div>
        )}

        {/* Pagination / Endless Catalog Trigger */}
        {catalog.length > 0 && (
          <div className="pt-6 pb-6 flex flex-col items-center justify-center gap-3">
            <div className="ml-chip flex items-center gap-2 text-xs font-semibold text-slate-500 dark:text-slate-400 px-4 py-1.5 rounded-full">
              <Film className="ml-platinum h-3.5 w-3.5" />
              <span>Showing {catalog.length} Curated Titles in {currentGenreObj?.name}</span>
            </div>

            {hasMore ? (
              <button
                id="load-more-btn"
                onClick={handleLoadMore}
                disabled={loadingMore || loading}
                className="ml-press ml-gold group flex items-center gap-2 px-6 py-3 rounded-2xl font-bold text-xs sm:text-sm disabled:opacity-50 cursor-pointer"
              >
                <RefreshCw className={`w-4 h-4 ${loadingMore ? 'animate-spin' : 'group-hover:rotate-180 transition-transform duration-500'}`} />
                <span>{loadingMore ? 'Loading More Movies...' : 'Load More Movies'}</span>
              </button>
            ) : (
              <p className="text-xs text-slate-400 dark:text-slate-500 font-medium">
                You've reached the end of the curated {currentGenreObj?.name} collection
              </p>
            )}
          </div>
        )}
      </div>
    </div>
  );
};

