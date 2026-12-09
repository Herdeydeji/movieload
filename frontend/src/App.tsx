import React, { useState, useEffect, useRef } from 'react';
import {
  Compass,
  Download,
  Heart,
  Settings,
  Sun,
  Moon,
} from 'lucide-react';
import { Genre, CatalogItem, DeviceDownloadRequest, VerificationSession } from './types';
import { DiscoveryView } from './components/DiscoveryView';
import { MovieDetailsView } from './components/MovieDetailsView';
import { DownloadsView } from './components/DownloadsView';
import { FavoritesView } from './components/FavoritesView';
import { SettingsView } from './components/SettingsView';
import { StreamingPlayerView } from './components/StreamingPlayerView';
import { VerificationModal } from './components/VerificationModal';
import { BrandLogo } from './components/BrandLogo';
import { MobileBackHeader } from './components/MobileBackHeader';
import { ThemeProvider, useTheme } from './context/ThemeContext';
import { ToastProvider, useToast } from './context/ToastContext';
import { activeJobCount, startDeviceDownload, useDeviceDownloads } from './utils/deviceDownloads';
import { useFavorites } from './utils/favorites';
import { ActiveStreamTarget, PlaylistItem, SubtitleTrack } from './types';

const AppContent: React.FC = () => {
  const [activeTab, setActiveTab] = useState<
    'explore' | 'favorites' | 'details' | 'downloads' | 'settings' | 'watch'
  >('explore');
  const [previousTab, setPreviousTab] = useState<
    'explore' | 'favorites' | 'downloads' | 'settings' | 'details' | 'watch'
  >('explore');
  const [genres, setGenres] = useState<Genre[]>([]);
  const [selectedGenre, setSelectedGenre] = useState<number>(0);
  const [selectedMovie, setSelectedMovie] = useState<CatalogItem | null>(null);

  // Active streaming target state
  const [streamTarget, setStreamTarget] = useState<ActiveStreamTarget | null>(null);
  const [verificationSession, setVerificationSession] = useState<VerificationSession | null>(null);
  const deviceDownloads = useDeviceDownloads();
  const favorites = useFavorites();

  const wsRef = useRef<WebSocket | null>(null);
  const { theme, toggleTheme } = useTheme();
  const { addToast } = useToast();

  // 1. Browser Offline / Online Connection Monitoring
  useEffect(() => {
    const handleOffline = () => {
      addToast(
        "You're offline. Some online catalogue features may be limited until your connection is restored.",
        'offline',
        "You're offline",
        6000
      );
    };

    const handleOnline = () => {
      addToast(
        'Your internet connection has been restored.',
        'online',
        "You're back online",
        6000
      );
    };

    window.addEventListener('offline', handleOffline);
    window.addEventListener('online', handleOnline);

    return () => {
      window.removeEventListener('offline', handleOffline);
      window.removeEventListener('online', handleOnline);
    };
  }, [addToast]);

  // 2. Fetch initial genres
  useEffect(() => {
    fetch('/api/genres')
      .then((res) => res.json())
      .then((data) => {
        if (data.genres) setGenres(data.genres);
      })
      .catch((err) => {
        console.error('Failed to load genres', err);
      });
  }, []);

  // 3. Real-time WebSocket connection
  useEffect(() => {
    let reconnectTimeout: any = null;

    const connectWs = () => {
      const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
      const host = window.location.host;
      const wsUrl = `${protocol}//${host}/ws`;
      const ws = new WebSocket(wsUrl);

      ws.onmessage = (evt) => {
        try {
          const msg = JSON.parse(evt.data);
          if (msg.type === 'verification_required') {
            setVerificationSession({
              session_id: msg.session_id,
              target_url: msg.target_url,
              title: msg.title,
              screenshot: msg.screenshot,
            });
          } else if (msg.type === 'verification_frame') {
            setVerificationSession((prev) => {
              if (prev && prev.session_id === msg.session_id) {
                return {
                  ...prev,
                  screenshot: msg.screenshot,
                  current_url: msg.current_url,
                };
              }
              return prev;
            });
          } else if (msg.type === 'verification_completed') {
            setVerificationSession((prev) => {
              if (prev && prev.session_id === msg.session_id) return null;
              return prev;
            });
          }
        } catch (e) {
          console.error('WS Parse Error', e);
        }
      };

      ws.onclose = () => {
        reconnectTimeout = setTimeout(connectWs, 3000);
      };

      ws.onerror = () => {
        ws.close();
      };

      wsRef.current = ws;
    };

    connectWs();

    return () => {
      if (reconnectTimeout) clearTimeout(reconnectTimeout);
      if (wsRef.current) wsRef.current.close();
    };
  }, []);

  const handleStartDownload = async (request: DeviceDownloadRequest) => {
    // Must stay inside the click gesture: the folder permission prompt needs it.
    const destination = await startDeviceDownload(request);
    if (destination === 'cancelled') {
      addToast(
        'No download folder was chosen, so nothing was started.',
        'info',
        'Download cancelled'
      );
      return;
    }
    setSelectedMovie(null);
    setActiveTab('downloads');
    if (destination === 'folder') {
      addToast(
        `"${request.title}" is downloading straight to your device.`,
        'success',
        'Download Started'
      );
    } else {
      addToast(
        `"${request.title}" was sent to your browser's Downloads manager.`,
        'success',
        'Download Started'
      );
    }
  };

  // Surface completion honestly: only for jobs this session saw running, and only
  // once the browser confirms the write. Re-opening an already-saved title is silent.
  const liveJobsRef = useRef<Set<string>>(new Set());
  const notifiedJobsRef = useRef<Set<string>>(new Set());
  useEffect(() => {
    for (const job of deviceDownloads.jobs) {
      if (['queued', 'preparing', 'downloading', 'verifying', 'paused', 'prepared'].includes(job.status)) {
        liveJobsRef.current.add(job.id);
        continue;
      }
      const finished = job.status === 'saved' || job.status === 'sent';
      if (!finished) continue;
      if (!liveJobsRef.current.has(job.id)) continue;
      if (notifiedJobsRef.current.has(job.id)) continue;
      notifiedJobsRef.current.add(job.id);
      if (job.status === 'saved') {
        addToast(
          `"${job.title}" finished saving to your device.`,
          'success',
          'Saved'
        );
      } else {
        addToast(
          `"${job.title}" was handed to your browser's Downloads manager.`,
          'info',
          'Sent to Downloads'
        );
      }
    }
  }, [deviceDownloads.jobs, addToast]);

  const handleForwardClick = async (sessionId: string, xPct: number, yPct: number) => {
    try {
      await fetch('/api/verification/click', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          session_id: sessionId,
          x_pct: xPct,
          y_pct: yPct,
        }),
      });
    } catch (err) {
      console.error(err);
    }
  };

  // Navigation context preservation handlers
  const handleSelectMovie = (movie: CatalogItem) => {
    setSelectedMovie(movie);
    if (activeTab !== 'details') {
      setPreviousTab(activeTab);
    }
    setActiveTab('details');
  };

  const handleBackFromDetails = () => {
    setSelectedMovie(null);
    setActiveTab(previousTab === 'details' ? 'explore' : (previousTab || 'explore'));
  };

  const handleOpenPlayer = (
    folder?: string,
    filename?: string,
    options?: {
      title?: string;
      seriesTitle?: string;
      genre?: string;
      poster?: string;
      subtitles?: SubtitleTrack[];
      playlist?: PlaylistItem[];
      currentIndex?: number;
      directUrl?: string;
    }
  ) => {
    if (activeTab !== 'watch') {
      setPreviousTab(activeTab);
    }
    setStreamTarget({
      folder,
      filename,
      directUrl: options?.directUrl,
      title: options?.title || filename,
      seriesTitle: options?.seriesTitle,
      genre: options?.genre,
      poster: options?.poster,
      subtitles: options?.subtitles,
      playlist: options?.playlist || (filename ? [{
        name: filename,
        title: options?.title || filename,
        stream_url: folder ? `/api/stream/${encodeURIComponent(folder)}/${encodeURIComponent(filename)}` : (options?.directUrl || ''),
        download_url: folder ? `/api/download-file/${encodeURIComponent(folder)}/${encodeURIComponent(filename)}` : (options?.directUrl || ''),
      }] : []),
      currentIndex: options?.currentIndex ?? 0,
    });
    setActiveTab('watch');
  };

  const handleBackFromPlayer = () => {
    setStreamTarget(null);
    setActiveTab(previousTab === 'watch' || previousTab === 'details' ? 'explore' : previousTab || 'explore');
  };

  const handleSelectPlaylistItem = (item: PlaylistItem, index: number) => {
    setStreamTarget((prev) => {
      if (!prev) return null;
      return {
        ...prev,
        filename: item.name,
        title: item.title || item.name,
        currentIndex: index,
      };
    });
  };

  const activeTasksCount = activeJobCount(deviceDownloads.jobs);

  const currentGenreObj = genres.find((g) => g.id === selectedGenre);

  const isWatchWorkspace = activeTab === 'watch';

  return (
    <div className={`${isWatchWorkspace ? 'min-h-screen bg-ink-950' : 'min-h-screen'} bg-canvas-light dark:bg-canvas-dark flex flex-col ${isWatchWorkspace ? 'md:pl-0' : 'md:pl-64'} transition-colors duration-300`}>
      {/* Desktop Sidebar Navigation - hidden when watching */}
      {!isWatchWorkspace && (
        <aside className="hidden md:flex flex-col justify-between fixed top-0 left-0 bottom-0 w-64 bg-white/85 dark:bg-ink-950/95 border-r border-slate-200/70 dark:border-white/[0.07] p-6 z-40 shadow-subtle dark:shadow-2xl dark:shadow-black/20 backdrop-blur-2xl">
          <div className="space-y-8">
            {/* Brand Logo */}
            <div className="flex items-center justify-between">
              <BrandLogo size="md" />
            </div>

          {/* Nav Items */}
          <nav className="space-y-1.5" aria-label="Main Navigation">
            {/* 1. Explore */}
            <button
              onClick={() => {
                setSelectedMovie(null);
                setActiveTab('explore');
              }}
              className={`ml-press w-full flex items-center gap-3 px-4 py-3 rounded-2xl text-sm font-bold ${
                activeTab === 'explore'
                  ? 'ml-nav-active'
                  : 'text-slate-600 dark:text-slate-400 hover:text-slate-950 dark:hover:text-white hover:bg-white/70 dark:hover:bg-white/[0.06]'
              }`}
            >
              <Compass className="w-5 h-5 shrink-0" />
              <span>Explore</span>
            </button>

            {/* 2. Favourites */}
            <button
              onClick={() => {
                setSelectedMovie(null);
                setActiveTab('favorites');
              }}
              className={`ml-press w-full flex items-center justify-between gap-3 px-4 py-3 rounded-2xl text-sm font-bold ${
                activeTab === 'favorites'
                  ? 'ml-nav-active'
                  : 'text-slate-600 dark:text-slate-400 hover:text-slate-950 dark:hover:text-white hover:bg-white/70 dark:hover:bg-white/[0.06]'
              }`}
            >
              <div className="flex items-center gap-3">
                <Heart className="w-5 h-5 shrink-0" />
                <span>Favourites</span>
              </div>
              {favorites.items.length > 0 && (
                <span className={`px-2 py-0.5 rounded-full text-xs font-bold ${activeTab === 'favorites' ? 'bg-white/85 text-ink-950' : 'bg-champagne-500/15 text-champagne-700 dark:text-champagne-300'}`}>
                  {favorites.items.length}
                </span>
              )}
            </button>

            {/* 3. Downloads */}
            <button
              onClick={() => {
                setSelectedMovie(null);
                setActiveTab('downloads');
              }}
              className={`ml-press w-full flex items-center justify-between px-4 py-3 rounded-2xl text-sm font-bold ${
                activeTab === 'downloads'
                  ? 'ml-nav-active'
                  : 'text-slate-600 dark:text-slate-400 hover:text-slate-950 dark:hover:text-white hover:bg-white/70 dark:hover:bg-white/[0.06]'
              }`}
            >
              <div className="flex items-center gap-3">
                <Download className="w-5 h-5 shrink-0" />
                <span>Downloads</span>
              </div>
              {activeTasksCount > 0 && (
                <span
                  className={`px-2 py-0.5 rounded-full text-xs font-bold ${
                    activeTab === 'downloads'
                      ? 'bg-white/85 text-ink-950'
                      : 'bg-champagne-500/15 text-champagne-700 dark:text-champagne-300'
                  }`}
                >
                  {activeTasksCount}
                </span>
              )}
            </button>

            {/* 3. Settings */}
            <button
              onClick={() => {
                setSelectedMovie(null);
                setActiveTab('settings');
              }}
              className={`ml-press w-full flex items-center gap-3 px-4 py-3 rounded-2xl text-sm font-bold ${
                activeTab === 'settings'
                  ? 'ml-nav-active'
                  : 'text-slate-600 dark:text-slate-400 hover:text-slate-950 dark:hover:text-white hover:bg-white/70 dark:hover:bg-white/[0.06]'
              }`}
            >
              <Settings className="w-5 h-5 shrink-0" />
              <span>Settings</span>
            </button>
          </nav>
        </div>

        {/* Sidebar Footer with Theme Toggle */}
        <div className="pt-4 border-t border-slate-200 dark:border-slate-800 space-y-3">
          <button
            type="button"
            role="switch"
            aria-checked={theme === 'dark'}
            onClick={toggleTheme}
            className="ml-platinum-surface ml-press flex w-full items-center justify-between rounded-xl p-3 text-xs font-semibold text-slate-700 dark:text-slate-300"
            title={`Switch to ${theme === 'light' ? 'Dark' : 'Light'} Mode`}
          >
            <span className="flex items-center gap-2">
              {theme === 'light' ? (
                <Sun className="h-4 w-4 text-amber-500" />
              ) : (
                <Moon className="ml-platinum h-4 w-4" />
              )}
              <span>{theme === 'light' ? 'Light Theme' : 'Dark Theme'}</span>
            </span>
            <span className="ml-theme-track relative h-5 w-9 shrink-0 rounded-full transition-colors">
              <span className={`absolute top-0.5 h-4 w-4 rounded-full bg-white shadow transition-transform ${theme === 'dark' ? 'translate-x-[18px]' : 'translate-x-0.5'}`} />
            </span>
          </button>

        </div>
      </aside>
      )}

      {/* Mobile Top Header: Standalone Back Header vs Primary Branding Header */}
      {activeTab === 'watch' ? null : activeTab === 'details' ? (
        <MobileBackHeader
          title="Movie Details"
          subtitle={selectedMovie?.title}
          onBack={handleBackFromDetails}
        />
      ) : (
        <header className="md:hidden sticky top-0 z-30 ml-glass border-x-0 border-t-0 px-5 py-3 min-h-[64px] flex items-center justify-between">
          <BrandLogo size="sm" />
          <div className="flex items-center">
            <button
              type="button"
              role="switch"
              aria-checked={theme === 'dark'}
              onClick={toggleTheme}
              aria-label={`Switch to ${theme === 'light' ? 'Dark' : 'Light'} Mode`}
              className="ml-theme-track ml-press relative flex h-9 w-14 items-center rounded-full p-1"
            >
              <span className={`absolute left-1 h-7 w-7 rounded-full bg-white shadow transition-transform ${theme === 'dark' ? 'translate-x-5' : 'translate-x-0'}`} />
            </button>
          </div>
        </header>
      )}

      {/* Main Content Area */}
      <main
        className={`flex-1 w-full min-h-0 ${
          activeTab === 'watch'
            ? 'p-0 max-w-none min-h-0'
            : 'p-4 sm:p-6 md:p-8 max-w-6xl mx-auto pb-28 md:pb-8'
        }`}
      >
        {activeTab === 'watch' ? (
          streamTarget && (
            <StreamingPlayerView
              target={streamTarget}
              onBack={handleBackFromPlayer}
              onSelectPlaylistItem={handleSelectPlaylistItem}
            />
          )
        ) : (
          <div key={activeTab} className="ml-page-in">
            {activeTab === 'explore' && (
              <DiscoveryView
                genres={genres}
                selectedGenre={selectedGenre}
                onSelectGenre={setSelectedGenre}
                onSelectMovie={handleSelectMovie}
              />
            )}
            {activeTab === 'details' && selectedMovie && (
              <MovieDetailsView
                item={selectedMovie}
                genreName={selectedMovie.genre || currentGenreObj?.name || 'Movie'}
                onBack={handleBackFromDetails}
                onStartDownload={handleStartDownload}
                onPlayDirectStream={(streamUrl, title) => {
                  handleOpenPlayer(undefined, undefined, {
                    directUrl: streamUrl,
                    title,
                    seriesTitle: selectedMovie.title,
                    poster: selectedMovie.poster,
                  });
                }}
              />
            )}
            {activeTab === 'favorites' && <FavoritesView onSelectMovie={handleSelectMovie} />}
            {activeTab === 'downloads' && <DownloadsView />}
            {activeTab === 'settings' && <SettingsView />}
          </div>
        )}
      </main>

      {/* Mobile Bottom Navigation Bar - hidden while watching */}
      {activeTab !== 'watch' && (
        <nav
          className="md:hidden fixed bottom-0 left-0 right-0 z-40 ml-glass border-x-0 border-b-0 px-3 pt-2 ml-safe-bottom flex items-center justify-around gap-1"
          aria-label="Mobile Bottom Navigation"
        >
          {/* Explore */}
          <button
            onClick={() => {
              setSelectedMovie(null);
              setActiveTab('explore');
            }}
            className={`ml-press flex flex-1 flex-col items-center gap-1 py-2 rounded-2xl ${
              activeTab === 'explore'
                ? 'ml-nav-active'
                : 'text-slate-500 dark:text-slate-400'
            }`}
          >
            <Compass className="w-5 h-5" />
            <span className="text-[10px] font-semibold">Explore</span>
          </button>

          {/* Favourites */}
          <button
            onClick={() => {
              setSelectedMovie(null);
              setActiveTab('favorites');
            }}
            className={`ml-press relative flex flex-1 flex-col items-center gap-1 py-2 rounded-2xl ${
              activeTab === 'favorites'
                ? 'ml-nav-active'
                : 'text-slate-500 dark:text-slate-400'
            }`}
          >
            <div className="relative">
              <Heart className="w-5 h-5" />
              {favorites.items.length > 0 && (
                <span className="absolute -top-1 -right-2 min-w-4 h-4 rounded-full bg-ink-950 dark:bg-white text-white dark:text-ink-950 text-[9px] font-extrabold flex items-center justify-center px-1">
                  {favorites.items.length}
                </span>
              )}
            </div>
            <span className="text-[10px] font-semibold">Favourites</span>
          </button>

          {/* Downloads */}
          <button
            onClick={() => {
              setSelectedMovie(null);
              setActiveTab('downloads');
            }}
            className={`ml-press relative flex flex-1 flex-col items-center gap-1 py-2 rounded-2xl ${
              activeTab === 'downloads'
                ? 'ml-nav-active'
                : 'text-slate-500 dark:text-slate-400'
            }`}
          >
            <div className="relative">
              <Download className="w-5 h-5" />
              {activeTasksCount > 0 && (
                <span className="absolute -top-1 -right-2 w-4 h-4 rounded-full bg-ink-950 dark:bg-white text-white dark:text-ink-950 text-[9px] font-extrabold flex items-center justify-center shadow-xs">
                  {activeTasksCount}
                </span>
              )}
            </div>
            <span className="text-[10px] font-semibold">Downloads</span>
          </button>

          {/* Settings */}
          <button
            onClick={() => {
              setSelectedMovie(null);
              setActiveTab('settings');
            }}
            className={`ml-press flex flex-1 flex-col items-center gap-1 py-2 rounded-2xl ${
              activeTab === 'settings'
                ? 'ml-nav-active'
                : 'text-slate-500 dark:text-slate-400'
            }`}
          >
            <Settings className="w-5 h-5" />
            <span className="text-[10px] font-semibold">Settings</span>
          </button>
        </nav>
      )}

      {/* Runtime Verification Modal */}

      {verificationSession && (
        <VerificationModal
          session={verificationSession}
          onClose={() => setVerificationSession(null)}
          onForwardClick={handleForwardClick}
        />
      )}
    </div>
  );
};

export const App: React.FC = () => {
  return (
    <ThemeProvider>
      <ToastProvider>
        <AppContent />
      </ToastProvider>
    </ThemeProvider>
  );
};
