import React from 'react';
import { Bookmark } from 'lucide-react';
import type { CatalogItem } from '../types';
import { isFavorite, normalizeFavoriteKey, useFavorites, toggleFavorite } from '../utils/favorites';

interface PinButtonProps {
  item: CatalogItem;
  compact?: boolean;
  className?: string;
}

export const PinButton: React.FC<PinButtonProps> = ({ item, compact = false, className = '' }) => {
  useFavorites(); // subscribe to cross-tab changes
  const active = isFavorite(normalizeFavoriteKey(item.title, item.url));

  return (
    <button
      type="button"
      aria-label={active ? 'Unpin from favourites' : 'Pin to favourites'}
      title={active ? 'Pinned' : 'Pin to favourites'}
      onClick={(event) => {
        event.stopPropagation();
        toggleFavorite(item);
      }}
      className={`ml-press inline-flex items-center justify-center rounded-full border transition-colors ${
        compact ? 'w-8 h-8' : 'w-10 h-10'
      } ${
        active
          ? 'ml-gold'
          : 'bg-white/80 dark:bg-white/[0.08] text-slate-500 dark:text-slate-300 border-slate-200/80 dark:border-white/10 hover:text-brand-500'
      } ${className}`}
    >
      <Bookmark className={`${compact ? 'w-3.5 h-3.5' : 'w-4 h-4'} ${active ? 'ml-pop fill-current' : ''}`} />
    </button>
  );
};
