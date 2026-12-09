import React, { useState, useEffect } from 'react';
import { Film, Clapperboard, Sparkles, Tv, Flame, Video, Palette } from 'lucide-react';

interface MovieCardPosterProps {
  poster?: string | null;
  fallbackPoster?: string | null;
  title: string;
  genre?: string;
  className?: string;
  aspectRatioClass?: string;
  priority?: boolean;
}

const GENRE_GRADIENTS_LIGHT: Record<string, string> = {
  'KDRAMA': 'from-blue-50 via-slate-100 to-slate-200',
  'CDRAMA': 'from-emerald-50 via-slate-100 to-slate-200',
  'Hollywood': 'from-amber-50 via-slate-100 to-slate-200',
  'Nollywood': 'from-rose-50 via-slate-100 to-slate-200',
  'Anime': 'from-purple-50 via-slate-100 to-slate-200',
  'Bollywood': 'from-orange-50 via-slate-100 to-slate-200',
  'Cartoon': 'from-indigo-50 via-slate-100 to-slate-200',
};

const GENRE_ICONS: Record<string, React.ReactNode> = {
  'KDRAMA': <Film className="w-8 h-8 text-blue-500 dark:text-neutral-200" />,
  'CDRAMA': <Tv className="w-8 h-8 text-emerald-500" />,
  'Hollywood': <Clapperboard className="w-8 h-8 text-amber-500" />,
  'Nollywood': <Video className="w-8 h-8 text-rose-500" />,
  'Anime': <Sparkles className="w-8 h-8 text-purple-500 dark:text-neutral-200" />,
  'Bollywood': <Flame className="w-8 h-8 text-orange-500" />,
  'Cartoon': <Palette className="w-8 h-8 text-indigo-500 dark:text-neutral-200" />,
};

/** Catalogue origins block hotlinking and can stall for 50s+ in the browser.
 *  Route remote artwork through the cached, Referer-aware backend proxy from
 *  the first request instead of retrying a direct image after it fails. */
const displaySrc = (value?: string | null): string | null => {
  if (!value) return null;
  if (/^https?:\/\//i.test(value)) {
    return `/api/image-proxy?url=${encodeURIComponent(value)}`;
  }
  return value;
};

export const MovieCardPoster: React.FC<MovieCardPosterProps> = ({
  poster,
  fallbackPoster,
  title,
  genre,
  className = '',
  aspectRatioClass = 'aspect-[2/3]',
  priority = false,
}) => {
  const [remoteSrc, setRemoteSrc] = useState<string | null>(poster || fallbackPoster || null);
  const [src, setSrc] = useState<string | null>(() => displaySrc(poster || fallbackPoster || null));
  const [attempt, setAttempt] = useState<number>(0);
  const [isLoaded, setIsLoaded] = useState<boolean>(false);
  const [hasFailed, setHasFailed] = useState<boolean>(false);

  // Sync state when props change or dynamically resolve poster if missing
  useEffect(() => {
    let isCancelled = false;
    const initialSrc = poster || fallbackPoster || null;

    setRemoteSrc(initialSrc);
    setSrc(displaySrc(initialSrc));
    setAttempt(0);
    setIsLoaded(false);
    setHasFailed(false);

    if (!initialSrc) {
      // Missing poster: automatically query backend poster resolver
      fetch(`/api/poster?title=${encodeURIComponent(title)}&genre=${encodeURIComponent(genre || '')}`)
        .then((res) => (res.ok ? res.json() : null))
        .then((data) => {
          if (!isCancelled && data?.poster) {
            setRemoteSrc(data.poster);
            setSrc(displaySrc(data.poster));
          }
        })
        .catch(() => {
          if (!isCancelled) setHasFailed(true);
        });
    }

    return () => {
      isCancelled = true;
    };
  }, [poster, fallbackPoster, title, genre]);

  // No arbitrary deadline here: `loading="lazy"` images are deliberately not
  // fetched until they scroll into view. A timer started at mount would mark
  // every off-screen card as failed and replace its real poster with a sticker.
  // Real failures are handled by onError below.
  const handleError = () => {
    if (attempt > 0) {
      setHasFailed(true);
      return;
    }
    setAttempt(1);
    fetch(`/api/poster?title=${encodeURIComponent(title)}&genre=${encodeURIComponent(genre || '')}`)
      .then((res) => (res.ok ? res.json() : null))
      .then((data) => {
        const alternative =
          data?.poster && data.poster !== remoteSrc
            ? data.poster
            : fallbackPoster && fallbackPoster !== remoteSrc
            ? fallbackPoster
            : null;
        if (alternative) {
          setRemoteSrc(alternative);
          setSrc(displaySrc(alternative));
          setIsLoaded(false);
        } else {
          setHasFailed(true);
        }
      })
      .catch(() => setHasFailed(true));
  };

  const lightGrad = (genre && GENRE_GRADIENTS_LIGHT[genre]) || 'from-slate-100 via-slate-50 to-slate-200';
  const icon = (genre && GENRE_ICONS[genre]) || <Film className="w-8 h-8 text-brand-500" />;

  return (
    <div
      className={`relative w-full overflow-hidden rounded-xl bg-slate-100 dark:bg-slate-800/80 border border-slate-200/80 dark:border-slate-800 flex items-center justify-center select-none shadow-subtle ${aspectRatioClass} ${className}`}
    >
      {/* 1. Real Image Element */}
      {src && !hasFailed ? (
        <>
          <img
            ref={(el) => {
              // Immediately mark as loaded if browser has already cached/completed image
              if (el && el.complete && el.naturalWidth > 0 && !isLoaded) {
                setIsLoaded(true);
              }
            }}
            src={src}
            alt={title}
            loading={priority ? 'eager' : 'lazy'}
            fetchPriority={priority ? 'high' : 'auto'}
            decoding={priority ? 'sync' : 'async'}
            referrerPolicy="no-referrer"
            onLoad={() => {
              setIsLoaded(true);
              setHasFailed(false);
            }}
            onError={handleError}
            className={`w-full h-full object-cover transition-opacity duration-300 ${
              isLoaded ? 'opacity-100' : 'opacity-0'
            }`}
          />
          {/* Skeleton spinner while image loads */}
          {!isLoaded && (
            <div className="absolute inset-0 bg-slate-200 dark:bg-slate-800 animate-pulse flex items-center justify-center">
              <Film className="w-8 h-8 text-slate-400 dark:text-slate-600 animate-spin" />
            </div>
          )}
        </>
      ) : null}

      {/* 2. Branded Visual Placeholder (shown if no URL or if loading failed) */}
      {(hasFailed || !src) && (
        <div
          className={`absolute inset-0 bg-gradient-to-br ${lightGrad} dark:from-neutral-900 dark:via-neutral-800 dark:to-black p-4 flex flex-col justify-center items-center text-center overflow-hidden`}
        >
          {/* Ambient glow */}
          <div className="absolute -top-8 -right-8 w-24 h-24 bg-brand-500/15 rounded-full blur-2xl pointer-events-none" />
          <div className="absolute -bottom-8 -left-8 w-24 h-24 bg-amber-500/15 rounded-full blur-2xl pointer-events-none" />

          {/* Center Emblem */}
          <div className="relative z-10 flex flex-col items-center gap-2">
            <div className="p-3.5 rounded-2xl bg-white/80 dark:bg-white/10 border border-slate-200/80 dark:border-white/10 shadow-sm backdrop-blur-sm transition-transform duration-200 group-hover:scale-105">
              {icon}
            </div>
            <span className="text-[10px] font-bold text-slate-500 dark:text-slate-400 tracking-wider uppercase">
              {genre || 'MovieLoad'}
            </span>
          </div>
        </div>
      )}
    </div>
  );
};
