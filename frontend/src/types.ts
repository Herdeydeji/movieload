export interface Genre {
  id: number;
  name: string;
  group?: 'main' | 'regional' | 'genre';
  domain: string;
  badge: string;
  icon: string;
}

export interface CatalogItem {
  title: string;
  url: string;
  episodes?: string | number;
  year?: string | number;
  poster?: string;
  genre?: string;
  site?: number;
  overview?: string;
  synopsis?: string;
  recommendation_score?: number;
  recommendation_signals?: string[];
  recommendation_reason?: string;
  trend_score?: number;
  trend_signals?: string[];
  release_status?: string;
  newly_added_badge?: string;
  catalogue_note?: string;
  match_score?: number;
  confidence?: number;
  match_reasons?: string[];
}

export interface FavoriteEntry {
  key: string;
  title: string;
  url: string;
  poster?: string | null;
  genre?: string;
  site?: number;
  year?: string | number;
  episodes?: string | number;
  pinnedAt: number;
  lastSeenEpisodes?: string | number;
  lastCheckedAt: number;
}

export interface FavoriteState {
  version: 1;
  items: FavoriteEntry[];
}

export interface PersistedJobSnapshot {
  id: string;
  title: string;
  genre: string;
  poster?: string | null;
  is_series: boolean;
  destination: 'folder' | 'downloads';
  status: DeviceJobStatus;
  archive?: string | null;
  archive_url?: string | null;
  episodes: Array<{
    id: string;
    episode_num: number;
    label: string;
    status: DeviceJobStatus;
    filename: string | null;
    href?: string;
    stream_url?: string;
    bytes: number;
    total_bytes: number | null;
  }>;
  createdAt: number;
}

export interface AISearchResponse {
  query: string;
  intent: string;
  did_you_mean?: string | null;
  explanation?: string | null;
  high_confidence_matches: CatalogItem[];
  suggestions: CatalogItem[];
  total_count: number;
}

export interface Episode {
  text: string;
  href: string;
  episode_num?: number;
  ep_num?: number;
  stream_url?: string;
  local_file?: string;
}

export interface SeriesDetail {
  title: string;
  url: string;
  synopsis: string;
  poster?: string;
  is_series?: boolean;
  content_type?: string;
  episodes: Episode[];
  error?: string;
}

/** Lifecycle of one device-side transfer. `saved` means the browser wrote it. */
export type DeviceJobStatus =
  | 'queued'
  | 'preparing'
  | 'downloading'
  | 'paused'
  | 'verifying'
  | 'prepared'
  | 'saved'
  | 'sent'
  | 'failed'
  | 'cancelled';

export interface DeviceEpisodeJob {
  id: string;
  episode_num: number;
  label: string;
  variant?: string;
  href?: string;
  stream_url?: string;
  status: DeviceJobStatus;
  bytes: number;
  total_bytes: number | null;
  filename: string | null;
  error: string | null;
}

export interface DeviceDownloadJob {
  id: string;
  title: string;
  year: string | null;
  genre: string;
  poster: string | null;
  is_series: boolean;
  /** `folder` = File System Access write, `downloads` = browser-managed save. */
  destination: 'folder' | 'downloads';
  location: string | null;
  archive: string | null;
  /** Ready-to-save ZIP link; triggered only by a real user click. */
  archive_url?: string | null;
  status: DeviceJobStatus;
  episodes: DeviceEpisodeJob[];
  createdAt: number;
  error: string | null;
}

export interface DeviceDownloadRequest {
  title: string;
  year?: string | null;
  genre: string;
  isSeries: boolean;
  poster?: string | null;
  episodes: Episode[];
}

export interface DeviceHistoryEntry {
  title: string;
  year: string | null;
  is_series: boolean;
  episode_num: number;
  variant: string;
  filename: string;
  destination: 'folder' | 'downloads';
  saved_at: number;
}

export interface SubtitleTrack {
  name: string;
  url: string;
  label?: string;
  lang?: string;
}

export interface VerificationSession {
  session_id: string;
  target_url: string;
  title: string;
  screenshot: string;
  current_url?: string;
}

export interface PlaylistItem {
  name: string;
  title?: string;
  episode_num?: number;
  stream_url: string;
  download_url: string;
  size_mb?: number;
  subtitles?: SubtitleTrack[];
}

export interface ActiveStreamTarget {
  folder?: string;
  filename?: string;
  directUrl?: string;
  title?: string;
  seriesTitle?: string;
  genre?: string;
  poster?: string;
  playlist?: PlaylistItem[];
  currentIndex?: number;
  subtitles?: SubtitleTrack[];
}

export interface WatchProgress {
  folder: string;
  filename: string;
  currentTime: number;
  duration: number;
  lastWatched: number;
}
