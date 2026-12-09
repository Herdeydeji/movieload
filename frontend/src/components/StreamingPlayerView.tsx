import React, { useState, useRef, useEffect, useCallback } from 'react';
import {
  ArrowLeft,
  Play,
  Pause,
  RotateCcw,
  RotateCw,
  Volume2,
  VolumeX,
  Maximize,
  Minimize,
  Smartphone,
  CheckCircle2,
  ListVideo,
  SkipForward,
  Download,
  Check,
  ChevronRight,
  TvMinimalPlay,
  Subtitles,
  UploadCloud,
} from 'lucide-react';
import { ActiveStreamTarget, PlaylistItem, SubtitleTrack } from '../types';
import { downloadSequentially } from '../utils/downloader';
import {
  saveWatchProgress,
  getWatchProgress,
  getAllWatchProgress,
} from '../utils/watchHistory';
import { cleanEpisodeTitle } from '../utils/cleanEpisodeTitle';

interface StreamingPlayerViewProps {
  target: ActiveStreamTarget;
  onBack: () => void;
  onSelectPlaylistItem?: (item: PlaylistItem, index: number) => void;
}

const PLAYBACK_SPEEDS = [0.5, 0.75, 1, 1.25, 1.5, 2];

export const StreamingPlayerView: React.FC<StreamingPlayerViewProps> = ({
  target,
  onBack,
  onSelectPlaylistItem,
}) => {
  const videoRef = useRef<HTMLVideoElement>(null);
  const containerRef = useRef<HTMLDivElement>(null);
  const controlsTimeoutRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);
  const lastSaveTimeRef = useRef<number>(0);
  const autoplayTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  // Playback state
  const [isPlaying, setIsPlaying] = useState<boolean>(true);
  const [currentTime, setCurrentTime] = useState<number>(0);
  const [duration, setDuration] = useState<number>(0);
  const [bufferedTime, setBufferedTime] = useState<number>(0);
  const [volume, setVolume] = useState<number>(1);
  const [isMuted, setIsMuted] = useState<boolean>(false);
  const [playbackSpeed, setPlaybackSpeed] = useState<number>(1);
  const [isFullscreen, setIsFullscreen] = useState<boolean>(false);
  const [showControls, setShowControls] = useState<boolean>(true);
  const [showSpeedMenu, setShowSpeedMenu] = useState<boolean>(false);
  const [showSubtitlesMenu, setShowSubtitlesMenu] = useState<boolean>(false);
  const [isScrubbing, setIsScrubbing] = useState<boolean>(false);
  const [isSavingAll, setIsSavingAll] = useState<boolean>(false);
  const [saveAllProgress, setSaveAllProgress] = useState<{ done: number; total: number } | null>(null);

  // Watch history & Resume state
  const [resumeNotice, setResumeNotice] = useState<string | null>(null);
  const [allHistory, setAllHistory] = useState(getAllWatchProgress());

  // Autoplay countdown state
  const [autoplayCountdown, setAutoplayCountdown] = useState<number | null>(null);

  // Subtitles state
  const [selectedSubUrl, setSelectedSubUrl] = useState<string | null>(null);
  const [customSubs, setCustomSubs] = useState<SubtitleTrack[]>([]);

  // Active playlist and episode resolution
  const playlist = target.playlist || [];
  const currentIdx = typeof target.currentIndex === 'number' ? target.currentIndex : 0;
  const currentItem = playlist[currentIdx];

  const streamUrl =
    target.directUrl ||
    (currentItem ? currentItem.stream_url : '') ||
    (target.folder && target.filename
      ? `/api/stream/${encodeURIComponent(target.folder)}/${encodeURIComponent(target.filename)}`
      : '');

  const downloadUrl =
    target.directUrl ||
    (currentItem ? currentItem.download_url : '') ||
    (target.folder && target.filename
      ? `/api/download-file/${encodeURIComponent(target.folder)}/${encodeURIComponent(target.filename)}`
      : '');

  const activeTitle =
    (currentItem && currentItem.title) ||
    target.title ||
    (currentItem && currentItem.name) ||
    target.filename ||
    'Media Stream';

  const seriesHeading = target.seriesTitle || target.title || 'Movie Series';

  // Subtitles combined: item subtitles, target subtitles, and custom user-loaded subtitles
  const availableSubtitles: SubtitleTrack[] = [
    ...(currentItem?.subtitles || []),
    ...(target.subtitles || []),
    ...customSubs,
  ];

  // Autohide controls during playback
  const resetControlsTimer = useCallback(() => {
    setShowControls(true);
    if (controlsTimeoutRef.current) {
      clearTimeout(controlsTimeoutRef.current);
    }
    if (isPlaying) {
      controlsTimeoutRef.current = setTimeout(() => {
        setShowControls(false);
        setShowSpeedMenu(false);
        setShowSubtitlesMenu(false);
      }, 3500);
    }
  }, [isPlaying]);

  useEffect(() => {
    resetControlsTimer();
    return () => {
      if (controlsTimeoutRef.current) clearTimeout(controlsTimeoutRef.current);
    };
  }, [resetControlsTimer]);

  // Video element events
  const handleTimeUpdate = () => {
    if (!videoRef.current || isScrubbing) return;
    const cur = videoRef.current.currentTime;
    setCurrentTime(cur);

    // Buffer percentage
    const b = videoRef.current.buffered;
    if (b.length > 0) {
      setBufferedTime(b.end(b.length - 1));
    }

    // Save watch progress throttled every 2.5s
    const now = Date.now();
    if (now - lastSaveTimeRef.current > 2500 && videoRef.current.duration > 0) {
      lastSaveTimeRef.current = now;
      saveWatchProgress(
        target.folder || '',
        currentItem?.name || target.filename || '',
        cur,
        videoRef.current.duration
      );
      setAllHistory(getAllWatchProgress());
    }
  };

  const handleLoadedMetadata = () => {
    if (!videoRef.current) return;
    const dur = videoRef.current.duration || 0;
    setDuration(dur);
    videoRef.current.playbackRate = playbackSpeed;

    // Check for saved watch position
    const saved = getWatchProgress(target.folder, currentItem?.name || target.filename);
    if (saved && saved.currentTime > 10 && dur > 0 && saved.currentTime / dur < 0.95) {
      videoRef.current.currentTime = saved.currentTime;
      setCurrentTime(saved.currentTime);
      setResumeNotice(`Resumed at ${formatTime(saved.currentTime)}`);
      setTimeout(() => setResumeNotice(null), 4000);
    }

    if (isPlaying) {
      videoRef.current.play().catch(() => setIsPlaying(false));
    }
  };

  // Play / Pause toggle
  const togglePlay = () => {
    if (!videoRef.current) return;
    if (autoplayCountdown !== null) {
      cancelAutoplay();
    }
    if (videoRef.current.paused) {
      videoRef.current.play();
      setIsPlaying(true);
    } else {
      videoRef.current.pause();
      setIsPlaying(false);
    }
    resetControlsTimer();
  };

  // 10s Skip
  const skip = (seconds: number) => {
    if (!videoRef.current) return;
    if (autoplayCountdown !== null) cancelAutoplay();
    videoRef.current.currentTime = Math.max(
      0,
      Math.min(videoRef.current.currentTime + seconds, duration)
    );
    resetControlsTimer();
  };

  // Scrubber / Seek
  const handleSeekChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    if (autoplayCountdown !== null) cancelAutoplay();
    const val = parseFloat(e.target.value);
    setCurrentTime(val);
    if (videoRef.current) {
      videoRef.current.currentTime = val;
    }
  };

  // Volume
  const handleVolumeChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    const val = parseFloat(e.target.value);
    setVolume(val);
    if (videoRef.current) {
      videoRef.current.volume = val;
      videoRef.current.muted = val === 0;
      setIsMuted(val === 0);
    }
  };

  const toggleMute = () => {
    if (!videoRef.current) return;
    if (isMuted) {
      videoRef.current.muted = false;
      setIsMuted(false);
      if (volume === 0) {
        setVolume(0.5);
        videoRef.current.volume = 0.5;
      }
    } else {
      videoRef.current.muted = true;
      setIsMuted(true);
    }
  };

  // Speed
  const handleSpeedSelect = (rate: number) => {
    setPlaybackSpeed(rate);
    if (videoRef.current) {
      videoRef.current.playbackRate = rate;
    }
    setShowSpeedMenu(false);
    resetControlsTimer();
  };

  // Fullscreen
  const toggleFullscreen = () => {
    if (!containerRef.current) return;
    if (!document.fullscreenElement) {
      containerRef.current.requestFullscreen?.().catch(() => {});
      setIsFullscreen(true);
    } else {
      document.exitFullscreen?.().catch(() => {});
      setIsFullscreen(false);
    }
  };

  // Picture in Picture (PiP)
  const togglePiP = async () => {
    if (!videoRef.current) return;
    try {
      if (document.pictureInPictureElement) {
        await document.exitPictureInPicture();
      } else {
        await videoRef.current.requestPictureInPicture();
      }
    } catch (err) {
      console.error('Picture-in-Picture failed:', err);
    }
  };

  useEffect(() => {
    const handleFsChange = () => {
      setIsFullscreen(!!document.fullscreenElement);
    };
    document.addEventListener('fullscreenchange', handleFsChange);
    return () => document.removeEventListener('fullscreenchange', handleFsChange);
  }, []);

  // Keyboard navigation shortcuts
  useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent) => {
      // Don't intercept if user is typing in an input
      if (['INPUT', 'TEXTAREA'].includes((e.target as HTMLElement).tagName)) return;

      if (e.key === ' ' || e.key === 'k') {
        e.preventDefault();
        togglePlay();
      } else if (e.key === 'ArrowRight' || e.key === 'l') {
        e.preventDefault();
        skip(10);
      } else if (e.key === 'ArrowLeft' || e.key === 'j') {
        e.preventDefault();
        skip(-10);
      } else if (e.key === 'f') {
        e.preventDefault();
        toggleFullscreen();
      } else if (e.key === 'p') {
        e.preventDefault();
        togglePiP();
      } else if (e.key === 'm') {
        e.preventDefault();
        toggleMute();
      }
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [isPlaying, duration, isMuted, volume, autoplayCountdown]);

  // Video Ended / Autoplay Next Episode Handler
  const handleVideoEnded = () => {
    if (playlist.length > 1 && currentIdx < playlist.length - 1) {
      // Start 5-second countdown
      setAutoplayCountdown(5);
    }
  };

  useEffect(() => {
    if (autoplayCountdown === null) return;
    if (autoplayCountdown <= 0) {
      handleNextEpisode();
      setAutoplayCountdown(null);
      return;
    }

    autoplayTimerRef.current = setTimeout(() => {
      setAutoplayCountdown((prev) => (prev !== null ? prev - 1 : null));
    }, 1000);

    return () => {
      if (autoplayTimerRef.current) clearTimeout(autoplayTimerRef.current);
    };
  }, [autoplayCountdown]);

  const cancelAutoplay = () => {
    if (autoplayTimerRef.current) clearTimeout(autoplayTimerRef.current);
    setAutoplayCountdown(null);
  };

  // Next Episode handler
  const handleNextEpisode = () => {
    cancelAutoplay();
    if (playlist.length > 0 && currentIdx < playlist.length - 1 && onSelectPlaylistItem) {
      onSelectPlaylistItem(playlist[currentIdx + 1], currentIdx + 1);
    }
  };

  // Custom subtitle file upload handler
  const handleCustomSubtitleUpload = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;

    const reader = new FileReader();
    reader.onload = (event) => {
      const content = event.target?.result as string;
      if (!content) return;

      let vttContent = content;
      if (file.name.toLowerCase().endsWith('.srt')) {
        const vttBody = content.replace(/(\d{2}:\d{2}:\d{2}),(\d{3})/g, '$1.$2');
        vttContent = `WEBVTT\n\n${vttBody}`;
      } else if (!content.trim().startsWith('WEBVTT')) {
        vttContent = `WEBVTT\n\n${content}`;
      }

      const blob = new Blob([vttContent], { type: 'text/vtt' });
      const blobUrl = URL.createObjectURL(blob);

      const newTrack: SubtitleTrack = {
        name: file.name,
        url: blobUrl,
        label: file.name.replace(/\.[^/.]+$/, ''),
      };

      setCustomSubs((prev) => [...prev, newTrack]);
      setSelectedSubUrl(blobUrl);
      setShowSubtitlesMenu(false);
    };

    reader.readAsText(file);
    e.target.value = '';
  };

  // Save All Episodes
  const handleSaveAll = async () => {
    if (isSavingAll || playlist.length === 0) return;
    setIsSavingAll(true);
    setSaveAllProgress({ done: 0, total: playlist.length });

    const filesToDownload = playlist.map((item, idx) => ({
      url: item.download_url,
      filename: item.name || `Episode_${idx + 1}.mp4`,
    }));

    await downloadSequentially(filesToDownload, (completed, total) => {
      setSaveAllProgress({ done: completed, total });
    });

    setTimeout(() => {
      setIsSavingAll(false);
      setSaveAllProgress(null);
    }, 2000);
  };

  // Format time (seconds -> mm:ss or hh:mm:ss)
  const formatTime = (secs: number) => {
    if (isNaN(secs) || secs < 0) return '0:00';
    const h = Math.floor(secs / 3600);
    const m = Math.floor((secs % 3600) / 60);
    const s = Math.floor(secs % 60);
    if (h > 0) {
      return `${h}:${m < 10 ? '0' : ''}${m}:${s < 10 ? '0' : ''}${s}`;
    }
    return `${m}:${s < 10 ? '0' : ''}${s}`;
  };

  const progressPercent = duration > 0 ? (currentTime / duration) * 100 : 0;
  const bufferPercent = duration > 0 ? (bufferedTime / duration) * 100 : 0;
  const nextItem = playlist[currentIdx + 1];

  return (
    <div className="relative isolate min-h-screen bg-slate-950 text-white flex flex-col font-sans select-none animate-fadeIn">
      {/* Ambient champagne wash behind the cinema chrome */}
      <div
        aria-hidden="true"
        className="pointer-events-none fixed inset-0 -z-10"
        style={{
          background:
            'radial-gradient(48% 38% at 18% 0%, rgba(214,174,99,.16), transparent 62%),' +
            'radial-gradient(42% 40% at 88% 4%, rgba(255,255,255,.05), transparent 64%)',
        }}
      />
      {/* Hidden File Input for Custom Subtitle Upload */}
      <input
        type="file"
        ref={fileInputRef}
        accept=".srt,.vtt"
        onChange={handleCustomSubtitleUpload}
        className="hidden"
      />

      {/* Top Header Bar */}
      <header className="sticky top-0 z-40 ml-glass-dark px-4 sm:px-6 py-3 flex items-center justify-between">
        <div className="flex items-center gap-3 min-w-0">
          <button
            onClick={onBack}
            className="ml-press p-2 -ml-1 rounded-xl bg-white/[0.06] border border-white/10 hover:bg-white/[0.10] text-slate-200 hover:text-white transition-colors flex items-center gap-1.5 text-xs font-bold"
            title="Back to previous view"
          >
            <ArrowLeft className="w-4 h-4" />
            <span className="hidden sm:inline">Back</span>
          </button>

          <div className="min-w-0">
            <h1 className="text-sm sm:text-base font-extrabold text-white truncate font-display leading-tight">
              {activeTitle}
            </h1>
            <p className="text-[11px] text-slate-400 truncate flex items-center gap-2">
              <span className="text-champagne-300 font-semibold">{seriesHeading}</span>
              {playlist.length > 1 && (
                <span>• Episode {currentIdx + 1} of {playlist.length}</span>
              )}
            </p>
          </div>
        </div>

        {/* Header Right Actions */}
        <div className="flex items-center gap-2 shrink-0">
          {downloadUrl && (
            <a
              href={downloadUrl}
              download
              className="ml-press flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-emerald-500/15 hover:bg-emerald-500/25 text-emerald-300 border border-emerald-500/35 text-xs font-bold backdrop-blur-md"
              title="Save this episode to device storage"
            >
              <Smartphone className="w-3.5 h-3.5" />
              <span className="hidden md:inline">Save Episode</span>
            </a>
          )}

          {playlist.length > 1 && (
            <button
              onClick={handleSaveAll}
              disabled={isSavingAll}
              className="ml-press ml-gold flex items-center gap-1.5 px-3 py-1.5 rounded-xl text-xs font-bold"
              title="Download all episodes to your device sequentially"
            >
              <Download className="w-3.5 h-3.5" />
              <span>
                {isSavingAll
                  ? `Saving (${saveAllProgress?.done}/${saveAllProgress?.total})`
                  : `Save All (${playlist.length})`}
              </span>
            </button>
          )}
        </div>
      </header>

      {/* Main Content Area */}
      <main className="flex-1 w-full max-w-[1700px] mx-auto p-0 sm:p-4 md:p-6 lg:flex lg:gap-6 min-h-0">
        {/* Left Column: Cinema Video Viewport + Controls + Details */}
        <div className="flex-1 flex flex-col min-w-0 space-y-4">
          {/* Cinema Video Container */}
          <div
            ref={containerRef}
            onMouseMove={resetControlsTimer}
            onMouseLeave={() => isPlaying && setShowControls(false)}
            onClick={resetControlsTimer}
            className="relative aspect-video w-full bg-black rounded-none sm:rounded-[22px] overflow-hidden shadow-2xl border border-white/[0.08] group"
          >
            <video
              ref={videoRef}
              src={streamUrl}
              onTimeUpdate={handleTimeUpdate}
              onLoadedMetadata={handleLoadedMetadata}
              onPlay={() => setIsPlaying(true)}
              onPause={() => setIsPlaying(false)}
              onEnded={handleVideoEnded}
              onClick={togglePlay}
              playsInline
              autoPlay
              className="w-full h-full object-contain cursor-pointer"
            >
              {selectedSubUrl && (
                <track
                  key={selectedSubUrl}
                  kind="subtitles"
                  src={selectedSubUrl}
                  srcLang="en"
                  label="Subtitles"
                  default
                />
              )}
              Your browser does not support HTML5 video playback.
            </video>

            {/* Resume Playback Banner Toast */}
            {resumeNotice && (
              <div className="ml-gold absolute top-4 left-4 z-30 px-3.5 py-1.5 rounded-xl font-bold text-xs animate-fadeIn flex items-center gap-1.5">
                <CheckCircle2 className="w-3.5 h-3.5" />
                <span>{resumeNotice}</span>
              </div>
            )}

            {/* Autoplay Next Episode Countdown Overlay */}
            {autoplayCountdown !== null && nextItem && (
              <div className="ml-overlay absolute inset-0 z-40 flex flex-col items-center justify-center p-6 text-center space-y-4 animate-fadeIn">
                <div className="space-y-1 max-w-md">
                  <p className="text-xs uppercase font-extrabold tracking-widest text-champagne-300">
                    Up Next
                  </p>
                  <h3 className="text-lg sm:text-2xl font-black font-display text-white">
                    {nextItem.title || nextItem.name}
                  </h3>
                  <p className="text-xs text-slate-400">
                    Starts in <span className="font-mono text-champagne-300 font-bold text-base">{autoplayCountdown}s</span>
                  </p>
                </div>

                <div className="flex items-center gap-3">
                  <button
                    onClick={cancelAutoplay}
                    className="ml-press px-4 py-2 rounded-xl bg-white/[0.06] border border-white/10 hover:bg-white/[0.10] text-slate-200 font-bold text-xs transition-colors"
                  >
                    Cancel
                  </button>
                  <button
                    onClick={handleNextEpisode}
                    className="ml-press ml-gold flex items-center gap-1.5 px-5 py-2 rounded-xl font-bold text-xs"
                  >
                    <Play className="w-3.5 h-3.5 fill-current" />
                    <span>Play Now</span>
                  </button>
                </div>
              </div>
            )}

            {/* Click-to-Play Center Overlay Indicator */}
            {!isPlaying && autoplayCountdown === null && (
              <div
                onClick={togglePlay}
                className="absolute inset-0 flex items-center justify-center bg-black/40 cursor-pointer transition-opacity"
              >
                <div className="ml-gold w-16 h-16 sm:w-20 sm:h-20 rounded-full flex items-center justify-center transform hover:scale-110 active:scale-95 transition-all">
                  <Play className="w-8 h-8 sm:w-10 sm:h-10 fill-current translate-x-0.5" />
                </div>
              </div>
            )}

            {/* YouTube-Style Controls Overlay */}
            <div
              onClick={(e) => e.stopPropagation()}
              className={`absolute inset-x-0 bottom-0 bg-gradient-to-t from-black/95 via-black/60 to-transparent p-3 sm:p-4 space-y-2 transition-opacity duration-300 ${
                showControls || !isPlaying ? 'opacity-100 pointer-events-auto' : 'opacity-0 pointer-events-none'
              }`}
            >
              {/* YouTube Scrub Bar */}
              <div className="relative group/scrub py-1 cursor-pointer">
                {/* Background Track */}
                <div className="relative h-1 sm:h-1.5 w-full bg-white/20 rounded-full overflow-hidden transition-all group-hover/scrub:h-2 sm:group-hover/scrub:h-2.5">
                  {/* Buffer Progress */}
                  <div
                    className="absolute top-0 left-0 bottom-0 bg-white/40 transition-all duration-150 rounded-full"
                    style={{ width: `${Math.min(bufferPercent, 100)}%` }}
                  />
                  {/* Played Progress */}
                  <div
                    className="absolute top-0 left-0 bottom-0 rounded-full transition-all"
                    style={{
                      width: `${Math.min(progressPercent, 100)}%`,
                      background: 'linear-gradient(90deg,#f3e4c3,#d6ae63,#bd914a)',
                    }}
                  />
                </div>

                {/* Range Input for Smooth Scrubbing */}
                <input
                  type="range"
                  min={0}
                  max={duration || 100}
                  step={0.1}
                  value={currentTime}
                  onChange={handleSeekChange}
                  onMouseDown={() => setIsScrubbing(true)}
                  onMouseUp={() => setIsScrubbing(false)}
                  onTouchStart={() => setIsScrubbing(true)}
                  onTouchEnd={() => setIsScrubbing(false)}
                  className="absolute inset-0 w-full h-full opacity-0 cursor-pointer"
                  aria-label="Seek Video"
                />
              </div>

              {/* Bottom Controls Row */}
              <div className="flex items-center justify-between gap-2 text-xs">
                {/* Left Controls: Play, Skip 10s, Volume, Time */}
                <div className="flex items-center gap-1.5 sm:gap-3">
                  <button
                    onClick={togglePlay}
                    className="p-1.5 rounded-lg hover:bg-white/10 text-white transition-colors"
                    title={isPlaying ? 'Pause (space/k)' : 'Play (space/k)'}
                  >
                    {isPlaying ? <Pause className="w-5 h-5 fill-current" /> : <Play className="w-5 h-5 fill-current" />}
                  </button>

                  <button
                    onClick={() => skip(-10)}
                    className="p-1.5 rounded-lg hover:bg-white/10 text-slate-300 hover:text-white transition-colors"
                    title="Rewind 10s (Left Arrow / j)"
                  >
                    <RotateCcw className="w-4 h-4" />
                  </button>

                  <button
                    onClick={() => skip(10)}
                    className="p-1.5 rounded-lg hover:bg-white/10 text-slate-300 hover:text-white transition-colors"
                    title="Skip 10s (Right Arrow / l)"
                  >
                    <RotateCw className="w-4 h-4" />
                  </button>

                  {/* Volume Control */}
                  <div className="flex items-center gap-1.5 group/vol">
                    <button
                      onClick={toggleMute}
                      className="p-1.5 rounded-lg hover:bg-white/10 text-slate-300 hover:text-white transition-colors"
                      title={isMuted ? 'Unmute (m)' : 'Mute (m)'}
                    >
                      {isMuted || volume === 0 ? (
                        <VolumeX className="w-4 h-4 text-rose-400" />
                      ) : (
                        <Volume2 className="w-4 h-4" />
                      )}
                    </button>
                    <input
                      type="range"
                      min={0}
                      max={1}
                      step={0.05}
                      value={isMuted ? 0 : volume}
                      onChange={handleVolumeChange}
                      className="hidden sm:block w-14 sm:w-16 accent-champagne-500 cursor-pointer h-1"
                      aria-label="Volume Slider"
                    />
                  </div>

                  {/* Current Time / Duration */}
                  <span className="text-[11px] sm:text-xs text-slate-300 font-mono pl-1">
                    {formatTime(currentTime)} / {formatTime(duration)}
                  </span>
                </div>

                {/* Right Controls: Next Episode, Subtitles, Speed, PiP, Fullscreen */}
                <div className="flex items-center gap-1 sm:gap-2 relative">
                  {playlist.length > 1 && currentIdx < playlist.length - 1 && (
                    <button
                      onClick={handleNextEpisode}
                      className="p-1.5 rounded-lg hover:bg-white/10 text-slate-300 hover:text-white transition-colors flex items-center gap-1 text-[11px] font-bold"
                      title="Next Episode"
                    >
                      <SkipForward className="w-4 h-4" />
                      <span className="hidden md:inline">Next Ep</span>
                    </button>
                  )}

                  {/* Subtitles (CC) Toggle & Menu */}
                  <div className="relative">
                    <button
                      onClick={() => {
                        setShowSubtitlesMenu(!showSubtitlesMenu);
                        setShowSpeedMenu(false);
                      }}
                      className={`p-1.5 rounded-lg hover:bg-white/10 transition-colors ${
                        selectedSubUrl ? 'text-champagne-300 bg-champagne-500/20' : 'text-slate-300 hover:text-white'
                      }`}
                      title="Subtitles / Closed Captions"
                    >
                      <Subtitles className="w-4 h-4" />
                    </button>

                    {showSubtitlesMenu && (
                      <div className="ml-menu absolute bottom-full right-0 mb-2 w-48 rounded-2xl overflow-hidden p-1.5 z-50 animate-scaleIn text-xs">
                        <div className="text-[10px] uppercase font-bold text-slate-400 px-2 py-1 border-b border-white/10 flex items-center justify-between">
                          <span>Subtitles</span>
                          <span className="text-slate-500">{availableSubtitles.length} available</span>
                        </div>

                        {/* Off Option */}
                        <button
                          onClick={() => {
                            setSelectedSubUrl(null);
                            setShowSubtitlesMenu(false);
                          }}
                          className={`w-full flex items-center justify-between px-2.5 py-1.5 rounded-xl transition-colors ${
                            !selectedSubUrl
                              ? 'ml-gold font-bold'
                              : 'text-slate-300 hover:bg-slate-800'
                          }`}
                        >
                          <span>Off</span>
                          {!selectedSubUrl && <Check className="w-3.5 h-3.5" />}
                        </button>

                        {/* Available Tracks */}
                        {availableSubtitles.map((track) => (
                          <button
                            key={track.url}
                            onClick={() => {
                              setSelectedSubUrl(track.url);
                              setShowSubtitlesMenu(false);
                            }}
                            className={`w-full flex items-center justify-between px-2.5 py-1.5 rounded-xl truncate transition-colors ${
                              selectedSubUrl === track.url
                                ? 'ml-gold font-bold'
                                : 'text-slate-300 hover:bg-slate-800'
                            }`}
                          >
                            <span className="truncate">{track.label || track.name}</span>
                            {selectedSubUrl === track.url && <Check className="w-3.5 h-3.5 shrink-0 ml-1" />}
                          </button>
                        ))}

                        {/* Upload custom subtitle */}
                        <button
                          onClick={() => fileInputRef.current?.click()}
                          className="w-full mt-1 pt-1 border-t border-white/10 flex items-center gap-1.5 px-2.5 py-1.5 rounded-xl text-champagne-300 hover:bg-white/10 transition-colors font-semibold"
                        >
                          <UploadCloud className="w-3.5 h-3.5" />
                          <span>Load .srt / .vtt file</span>
                        </button>
                      </div>
                    )}
                  </div>

                  {/* Playback Speed Menu */}
                  <div className="relative">
                    <button
                      onClick={() => {
                        setShowSpeedMenu(!showSpeedMenu);
                        setShowSubtitlesMenu(false);
                      }}
                      className="px-2 py-1 rounded-lg hover:bg-white/10 text-slate-300 hover:text-white transition-colors font-mono text-[11px] font-bold"
                      title="Playback Speed"
                    >
                      {playbackSpeed}x
                    </button>

                    {showSpeedMenu && (
                      <div className="ml-menu absolute bottom-full right-0 mb-2 w-28 rounded-2xl overflow-hidden p-1 z-50 animate-scaleIn">
                        <div className="text-[10px] uppercase font-bold text-slate-400 px-2 py-1 border-b border-white/10">
                          Speed
                        </div>
                        {PLAYBACK_SPEEDS.map((speed) => (
                          <button
                            key={speed}
                            onClick={() => handleSpeedSelect(speed)}
                            className={`w-full flex items-center justify-between px-2.5 py-1.5 rounded-xl text-xs font-semibold transition-colors ${
                              playbackSpeed === speed
                                ? 'ml-gold font-bold'
                                : 'text-slate-300 hover:bg-slate-800'
                            }`}
                          >
                            <span>{speed === 1 ? 'Normal' : `${speed}x`}</span>
                            {playbackSpeed === speed && <Check className="w-3.5 h-3.5" />}
                          </button>
                        ))}
                      </div>
                    )}
                  </div>

                  {/* Picture-in-Picture Button */}
                  <button
                    onClick={togglePiP}
                    className="p-1.5 rounded-lg hover:bg-white/10 text-slate-300 hover:text-white transition-colors"
                    title="Picture in Picture (p)"
                  >
                    <TvMinimalPlay className="w-4 h-4" />
                  </button>

                  {/* Native Fullscreen Toggle */}
                  <button
                    onClick={toggleFullscreen}
                    className="p-1.5 rounded-lg hover:bg-white/10 text-slate-300 hover:text-white transition-colors"
                    title={isFullscreen ? 'Exit Fullscreen (f)' : 'Fullscreen (f)'}
                  >
                    {isFullscreen ? <Minimize className="w-4 h-4" /> : <Maximize className="w-4 h-4" />}
                  </button>
                </div>
              </div>
            </div>
          </div>

          {/* Under Video Details & Direct Device Action Bar */}
          <div className="ml-glass-dark p-4 sm:p-5 rounded-2xl sm:rounded-3xl space-y-3.5">
            <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
              <div>
                <h2 className="text-base sm:text-xl font-bold font-display text-white tracking-tight">
                  {activeTitle}
                </h2>
                <div className="flex items-center gap-2 text-xs text-slate-400 mt-1 flex-wrap">
                  {target.genre && (
                    <span className="px-2 py-0.5 rounded-full bg-champagne-500/20 text-champagne-300 font-bold uppercase text-[10px] border border-champagne-500/30">
                      {target.genre}
                    </span>
                  )}
                  {currentItem?.size_mb && (
                    <span className="font-mono text-slate-300 font-semibold">
                      {currentItem.size_mb} MB
                    </span>
                  )}
                  <span className="text-emerald-400 font-semibold flex items-center gap-1">
                    <CheckCircle2 className="w-3 h-3" />
                    Offline Ready
                  </span>
                </div>
              </div>

              {/* Action Buttons */}
              <div className="flex items-center gap-2 flex-wrap">
                {downloadUrl && (
                  <a
                    href={downloadUrl}
                    download
                    className="ml-press flex items-center gap-1.5 px-4 py-2.5 rounded-xl bg-emerald-500/15 hover:bg-emerald-500/25 text-emerald-300 border border-emerald-500/35 text-xs font-bold backdrop-blur-md"
                    title="Save this episode file to device storage"
                  >
                    <Smartphone className="w-4 h-4" />
                    <span>Save to Device</span>
                  </a>
                )}

                {playlist.length > 1 && (
                  <button
                    onClick={handleSaveAll}
                    disabled={isSavingAll}
                    className="ml-press ml-gold flex items-center gap-1.5 px-4 py-2.5 rounded-xl text-xs font-bold"
                    title="Save all episodes in this series to device storage"
                  >
                    <Download className="w-4 h-4" />
                    <span>
                      {isSavingAll
                        ? `Saving (${saveAllProgress?.done}/${saveAllProgress?.total})...`
                        : `Save All Episodes (${playlist.length})`}
                    </span>
                  </button>
                )}
              </div>
            </div>
          </div>
        </div>

        {/* Right Column (Desktop) / Bottom Playlist (Mobile): YouTube 'Up Next' Episode Sidebar */}
        {playlist.length > 0 && (
          <aside className="w-full lg:w-96 shrink-0 mt-6 lg:mt-0 space-y-3 px-4 sm:px-0">
            <div className="flex items-center justify-between p-1">
              <div className="flex items-center gap-2">
                <ListVideo className="w-4 h-4 text-champagne-300" />
                <h3 className="font-extrabold text-sm sm:text-base font-display text-white">
                  Series Episodes
                </h3>
              </div>
              <span className="text-xs font-semibold px-2.5 py-1 rounded-full bg-white/[0.06] border border-white/10 text-slate-300">
                {playlist.length} {playlist.length === 1 ? 'Episode' : 'Episodes'}
              </span>
            </div>

            {/* Playlist Cards List */}
            <div className="ml-glass-dark space-y-2 max-h-[620px] overflow-y-auto p-2 rounded-3xl no-scrollbar">
              {playlist.map((item, index) => {
                const isSelected = index === currentIdx;
                const epNum = item.episode_num || index + 1;
                const epLabel = cleanEpisodeTitle(item.title || item.name, epNum, true);

                // Check watch progress for this episode
                const itemHistoryKey = `${target.folder || ''}::${item.name}`;
                const itemProgress = allHistory[itemHistoryKey];
                const itemProgressPct =
                  itemProgress && itemProgress.duration > 0
                    ? Math.min((itemProgress.currentTime / itemProgress.duration) * 100, 100)
                    : 0;

                return (
                  <div
                    key={item.name || index}
                    onClick={() => onSelectPlaylistItem && onSelectPlaylistItem(item, index)}
                    className={`p-3 rounded-2xl border transition-all cursor-pointer flex flex-col gap-2 ${
                      isSelected
                        ? 'bg-champagne-500/15 border-champagne-500/45 shadow-champagne'
                        : 'bg-white/[0.04] hover:bg-white/[0.07] border-white/[0.07] hover:border-white/[0.14]'
                    }`}
                  >
                    <div className="flex items-center justify-between gap-3 w-full">
                      <div className="flex items-center gap-3 min-w-0">
                        {/* Play State Indicator */}
                        <div
                          className={`w-9 h-9 rounded-xl flex items-center justify-center shrink-0 text-xs font-mono font-bold transition-all ${
                            isSelected
                              ? 'ml-gold'
                              : 'bg-white/[0.06] text-slate-400 group-hover:text-white'
                          }`}
                        >
                          {isSelected && isPlaying ? (
                            <span className="flex gap-0.5 items-end h-3">
                              <span className="w-1 bg-black/80 animate-pulse h-3" />
                              <span className="w-1 bg-black/80 animate-pulse h-2 delay-75" />
                              <span className="w-1 bg-black/80 animate-pulse h-3.5 delay-150" />
                            </span>
                          ) : (
                            <span>{epNum < 10 ? `0${epNum}` : epNum}</span>
                          )}
                        </div>

                        <div className="min-w-0">
                          <p
                            className={`text-xs font-bold truncate ${
                              isSelected ? 'text-champagne-300' : 'text-slate-200'
                            }`}
                            title={epLabel}
                          >
                            {epLabel}
                          </p>
                          <div className="flex items-center gap-2 text-[10px] text-slate-400 mt-0.5">
                            {item.size_mb && <span>{item.size_mb} MB</span>}
                            {isSelected && (
                              <span className="text-champagne-300 font-extrabold uppercase tracking-wider">
                                Now Playing
                              </span>
                            )}
                          </div>
                        </div>
                      </div>

                      <div className="flex items-center gap-1.5 shrink-0">
                        <a
                          href={item.download_url}
                          download
                          onClick={(e) => e.stopPropagation()}
                          className="ml-press p-2 rounded-xl bg-white/[0.06] hover:bg-emerald-500/20 hover:text-emerald-300 text-slate-400 transition-colors"
                          title="Save to Device"
                        >
                          <Smartphone className="w-3.5 h-3.5" />
                        </a>
                        <ChevronRight
                          className={`w-4 h-4 ${
                            isSelected ? 'text-champagne-300' : 'text-slate-600'
                          }`}
                        />
                      </div>
                    </div>

                    {/* Mini Watch Progress Bar */}
                    {itemProgressPct > 0 && !isSelected && (
                      <div className="w-full h-1 bg-white/10 rounded-full overflow-hidden">
                        <div
                          className="h-full rounded-full"
                          style={{
                            width: `${itemProgressPct}%`,
                            background: 'linear-gradient(90deg,#f3e4c3,#d6ae63,#bd914a)',
                          }}
                        />
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          </aside>
        )}
      </main>
    </div>
  );
};
