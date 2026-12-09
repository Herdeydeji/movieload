import React, { useRef, useState } from 'react';
import { X, ShieldAlert, MousePointerClick, CheckCircle2 } from 'lucide-react';
import { VerificationSession } from '../types';

interface VerificationModalProps {
  session: VerificationSession;
  onClose: () => void;
  onForwardClick: (sessionId: string, xPct: number, yPct: number) => void;
}

export const VerificationModal: React.FC<VerificationModalProps> = ({
  session,
  onClose,
  onForwardClick,
}) => {
  const imgRef = useRef<HTMLImageElement>(null);
  const [lastClick, setLastClick] = useState<{ x: number; y: number } | null>(null);

  const handleImageClick = (e: React.MouseEvent<HTMLImageElement>) => {
    if (!imgRef.current) return;
    const rect = imgRef.current.getBoundingClientRect();
    const clickX = e.clientX - rect.left;
    const clickY = e.clientY - rect.top;

    const xPct = clickX / rect.width;
    const yPct = clickY / rect.height;

    setLastClick({ x: clickX, y: clickY });
    onForwardClick(session.session_id, xPct, yPct);
  };

  return (
    <div className="ml-overlay fixed inset-0 z-50 flex items-center justify-center p-3 sm:p-6 animate-fadeIn">
      <div className="ml-glass relative w-full max-w-3xl rounded-[28px] shadow-modal overflow-hidden flex flex-col">
        {/* Header */}
        <div className="p-4 flex items-center justify-between gap-3">
          <div className="flex items-center gap-3 min-w-0">
            <div className="ml-icon-tile p-2.5 rounded-2xl text-champagne-600 dark:text-champagne-300 shrink-0">
              <ShieldAlert className="w-5 h-5" />
            </div>
            <div className="min-w-0">
              <h3 className="font-extrabold text-slate-900 dark:text-white text-sm sm:text-base font-display">
                Verification Required
              </h3>
              <p className="text-xs text-slate-500 dark:text-slate-400">
                Tap or click the verification challenge box directly on the frame below.
              </p>
            </div>
          </div>
          <button
            onClick={onClose}
            className="ml-press ml-chip shrink-0 p-2 rounded-xl text-slate-500 dark:text-slate-300 hover:text-slate-900 dark:hover:text-white"
            aria-label="Close verification dialog"
          >
            <X className="w-5 h-5" />
          </button>
        </div>

        {/* Champagne hairline */}
        <div className="ml-rule mx-4" />

        {/* Remote Browser Interactive Frame */}
        <div className="relative flex-1 bg-black overflow-hidden flex items-center justify-center p-3 sm:p-4">
          {session.screenshot ? (
            <div className="relative inline-block cursor-crosshair">
              <img
                ref={imgRef}
                src={`data:image/png;base64,${session.screenshot}`}
                alt="Verification Stream"
                onClick={handleImageClick}
                className="max-h-[65vh] w-auto object-contain rounded-2xl border border-champagne-500/25 select-none shadow-lg"
              />
              {lastClick && (
                <span
                  className="absolute w-6 h-6 rounded-full bg-champagne-500/60 border-2 border-white -translate-x-1/2 -translate-y-1/2 pointer-events-none animate-ping"
                  style={{ left: lastClick.x, top: lastClick.y }}
                />
              )}
            </div>
          ) : (
            <div className="py-20 text-center text-slate-400 space-y-2">
              <MousePointerClick className="w-8 h-8 mx-auto animate-bounce text-champagne-500" />
              <p className="text-sm">Connecting to verification challenge...</p>
            </div>
          )}
        </div>

        {/* Footer Guidance */}
        <div className="p-3.5 flex items-center justify-between gap-3 text-xs text-slate-600 dark:text-slate-300">
          <div className="flex items-center gap-1.5 text-champagne-600 dark:text-champagne-300 font-semibold">
            <CheckCircle2 className="w-4 h-4" />
            <span>Interactive touch forwarder ready</span>
          </div>
          <button
            onClick={onClose}
            className="ml-press ml-gold px-4 py-2 rounded-xl font-bold"
          >
            Dismiss
          </button>
        </div>
      </div>
    </div>
  );
};
