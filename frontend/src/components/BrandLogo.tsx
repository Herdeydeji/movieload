import React from 'react';

interface BrandLogoProps {
  size?: 'sm' | 'md' | 'lg';
  className?: string;
}

/**
 * MovieLoad wordmark.
 *
 * Set in Playfair Display — a high-contrast editorial serif — with "Movie"
 * in the surface ink and "Load" carrying a polished metallic-champagne
 * gradient. The serif gives the mark a premium, cinematic feel while the
 * gold finish ties it to the brand accent, and it stays legible at the
 * small mobile-header scale.
 */
export const BrandLogo: React.FC<BrandLogoProps> = ({ size = 'md', className = '' }) => {
  const sizeStyles = {
    sm: 'text-[19px]',
    md: 'text-[23px]',
    lg: 'text-[30px]',
  };

  return (
    <span
      className={`inline-flex items-baseline select-none font-brand ${sizeStyles[size]} font-bold leading-none tracking-[-0.012em] antialiased ${className}`}
    >
      <span className="text-slate-950 dark:text-white">Movie</span>
      <span className="brand-metal">Load</span>
    </span>
  );
};
