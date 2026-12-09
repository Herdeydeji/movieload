import React from 'react';
import { ArrowLeft } from 'lucide-react';

interface MobileBackHeaderProps {
  title: string;
  onBack: () => void;
  subtitle?: string;
  rightAction?: React.ReactNode;
}

export const MobileBackHeader: React.FC<MobileBackHeaderProps> = ({
  title,
  onBack,
  subtitle,
  rightAction,
}) => {
  return (
    <header
      className="md:hidden sticky top-0 z-30 ml-glass px-3 py-2 flex items-center justify-between min-h-[56px]"
      aria-label="Navigation Header"
    >
      <div className="flex items-center gap-2.5 min-w-0 flex-1">
        <button
          type="button"
          onClick={onBack}
          className="ml-press ml-chip min-w-[44px] min-h-[44px] flex items-center justify-center rounded-2xl text-champagne-600 dark:text-champagne-300 focus:outline-none focus-visible:ring-2 focus-visible:ring-champagne-500/40 shrink-0"
          aria-label="Go back"
        >
          <ArrowLeft className="w-5 h-5" />
        </button>

        <div className="min-w-0 flex-1">
          <h1 className="text-base font-extrabold text-slate-900 dark:text-white font-display truncate leading-tight">
            {title}
          </h1>
          {subtitle && (
            <p className="text-[11px] font-medium text-slate-500 dark:text-slate-400 truncate leading-none mt-0.5">
              {subtitle}
            </p>
          )}
        </div>
      </div>

      {rightAction && (
        <div className="flex items-center gap-1.5 shrink-0 ml-2">
          {rightAction}
        </div>
      )}
    </header>
  );
};
