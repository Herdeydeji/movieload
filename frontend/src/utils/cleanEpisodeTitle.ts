/**
 * Strips scraping clutter, SEO tags, host labels, and file extensions from raw movie titles.
 */
export const cleanMovieTitle = (title: string): string => {
  if (!title) return '';
  let cleaned = title;
  cleaned = cleaned.replace(
    /\s*\|\s*(?:download|free|watch|720p|1080p|480p|hd|web-dl|full\s*movie|foreign\s*movie|korean\s*drama|chinese\s*drama|nollywood|hollywood|movie\s*download|complete|series).*$/i,
    ''
  );
  cleaned = cleaned.replace(
    /\s*-\s*(?:download|free|watch|720p|1080p|480p|hd|web-dl|full\s*movie|foreign\s*movie|korean\s*drama|chinese\s*drama|movie\s*download).*$/i,
    ''
  );
  cleaned = cleaned.replace(
    /\[\s*(?:download|free|720p|1080p|480p|hd|web-dl|bluray|hindi|english|telugu|tamil|yoruba).*?\]/gi,
    ''
  );
  cleaned = cleaned.replace(/[\s\-_|:]+$/, '').trim();
  return cleaned || title;
};

/**
 * Formats noisy scraper text, raw filenames, or generic labels into clean episode titles.
 * Guarantees that "Download Episode", raw torrent names, or generic boilerplate never appear as card titles.
 */
export const cleanEpisodeTitle = (
  rawTitle: string | undefined | null,
  epNum: number = 1,
  isSeries: boolean = true
): string => {
  const raw = (rawTitle || '').trim();

  // Strip brand markers like (DRAMAKEY.COM), [Nkiri.com], | Thenkiri, etc.
  let cleaned = raw.replace(
    /[\(\[]?\s*(?:dramakey(?:\.com)?|thenkiri(?:\.com)?|nkiri(?:\.com)?|toxicwap(?:\.com)?|netnaija(?:\.com)?|anizone(?:\.to)?|ratedwap(?:\.com)?)\s*[\)\]]?/gi,
    ''
  ).trim();

  // If raw is a video file name (e.g. Spring.of.The.Blade.S01E06.mkv or contains S01E06)
  if (/\.(?:mkv|mp4|webm|avi|html)$/i.test(cleaned) || /s\d+e\d+/i.test(cleaned)) {
    return isSeries ? `Episode ${epNum}` : 'Full Movie';
  }

  // Extract quality if present
  const qm = cleaned.match(/\b(2160p|4k|1080p|720p|480p|360p|hd)\b/i);
  const qualityStr = qm ? qm[1].toUpperCase() : '';

  // Check for multi-part feature e.g. "Part 1", "CD 1", "Disc 1"
  const partMatch = cleaned.match(/\b(part\s*\d+|cd\s*\d+|disc\s*\d+)\b/i);
  if (!isSeries && partMatch) {
    const partName = partMatch[1].replace(/\b\w/g, (c) => c.toUpperCase());
    return qualityStr ? `${partName} • ${qualityStr}` : partName;
  }

  // Strip leading download / watch / stream words
  let stripped = cleaned.replace(/^(?:download\s+|watch\s+|stream\s+)+/i, '').trim();

  // Strip leading episode / ep / part prefixes like "Episode 1 - ", "Ep 01: ", "Part 1 "
  stripped = stripped.replace(/^(?:episode|ep|part)\s*\d*[\s:\-_.]*/i, '').trim();

  // Strip trailing resolution tags from stripped text if we already extracted quality
  stripped = stripped.replace(/\s*[\(\[]?\s*(?:2160p|4k|1080p|720p|480p|360p|hd)\s*[\)\]]?/gi, '').trim();

  // If empty or matches generic words
  if (!stripped || /^(?:episode|movie|media|video|file|full\s*movie|option|link)$/i.test(stripped)) {
    if (isSeries) {
      return qualityStr ? `Episode ${epNum} (${qualityStr})` : `Episode ${epNum}`;
    }
    return qualityStr ? `Full Movie • ${qualityStr}` : 'Full Movie';
  }

  // If it's a series and there is a legitimate title remaining
  if (isSeries) {
    return `Episode ${epNum}: ${stripped}`;
  }

  return qualityStr && !stripped.toUpperCase().includes(qualityStr)
    ? `${stripped} • ${qualityStr}`
    : stripped;
};
