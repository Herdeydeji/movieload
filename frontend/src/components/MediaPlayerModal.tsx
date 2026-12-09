import React, { useRef } from 'react';
import { X, Film, Smartphone } from 'lucide-react';

interface MediaPlayerModalProps {
  folder?: string;
  filename?: string;
  directUrl?: string;
  title?: string;
  onClose: () => void;
}

export const MediaPlayerModal: React.FC<MediaPlayerModalProps> = ({
  folder,
  filename,
  directUrl,
  title,
  onClose,
}) => {
  const videoRef = useRef<HTMLVideoElement>(null);
  const streamUrl =
    directUrl ||
    (folder && filename
      ? `/api/stream/${encodeURIComponent(folder)}/${encodeURIComponent(filename)}`
      : '');
  const downloadUrl =
    directUrl ||
    (folder && filename
      ? `/api/download-file/${encodeURIComponent(folder)}/${encodeURIComponent(filename)}`
      : '');
  const displayTitle = title || filename || 'Media Stream';

  return (
    <div className="ml-overlay fixed inset-0 z-50 flex items-center justify-center p-3 sm:p-6 animate-fadeIn">
      <div className="ml-glass relative w-full max-w-4xl rounded-[28px] shadow-modal overflow-hidden flex flex-col">
        {/* Modal Topbar */}
        <div className="flex items-center justify-between gap-3 p-4">
          <div className="flex items-center gap-3 min-w-0 pr-2">
            <div className="ml-icon-tile p-2 rounded-xl text-champagne-600 dark:text-champagne-300 shrink-0">
              <Film className="w-4 h-4" />
            </div>
            <span className="font-extrabold text-sm sm:text-base text-slate-900 dark:text-white truncate font-display">
              {displayTitle}
            </span>
          </div>
          <div className="flex items-center gap-2 shrink-0">
            {downloadUrl && (
              <a
                href={downloadUrl}
                download
                target="_blank"
                rel="noreferrer"
                className="ml-press flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-emerald-500/15 border border-emerald-500/35 text-emerald-600 dark:text-emerald-300 text-xs font-bold backdrop-blur-md"
                title="Save this file to your device"
              >
                <Smartphone className="w-3.5 h-3.5" />
                <span>Save to Device</span>
              </a>
            )}
            <button
              onClick={onClose}
              className="ml-press ml-chip shrink-0 p-2 rounded-xl text-slate-500 dark:text-slate-300 hover:text-slate-900 dark:hover:text-white"
              aria-label="Close media player"
            >
              <X className="w-5 h-5" />
            </button>
          </div>
        </div>

        {/* Champagne hairline */}
        <div className="ml-rule mx-4" />

        {/* Video Player */}
        <div className="relative aspect-video bg-black flex items-center justify-center m-4 rounded-2xl overflow-hidden border border-white/10">
          <video
            ref={videoRef}
            src={streamUrl}
            controls
            autoPlay
            playsInline
            className="w-full h-full object-contain"
          >
            Your browser does not support HTML5 video playback.
          </video>
        </div>

        {/* Subtitle / Streaming Info Footer */}
        <div className="px-4 pb-4 pt-1 flex items-center justify-between gap-3 text-[11px] text-slate-500 dark:text-slate-400">
          <span>{directUrl ? 'Direct High-Speed Stream' : 'High-definition seeking stream via local media storage'}</span>
          <span className="font-mono text-champagne-600 dark:text-champagne-300 font-bold truncate max-w-xs">
            {folder || 'Live Stream'}
          </span>
        </div>
      </div>
    </div>
  );
};
