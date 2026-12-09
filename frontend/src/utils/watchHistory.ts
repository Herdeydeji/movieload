import { WatchProgress } from '../types';

const STORAGE_KEY = 'movieload_watch_history';

/**
 * Builds a unique storage key for a media item.
 */
function makeKey(folder?: string, filename?: string): string {
  if (folder && filename) return `${folder}::${filename}`;
  if (filename) return filename;
  if (folder) return folder;
  return 'unknown';
}

/**
 * Load all saved watch progress entries from localStorage.
 */
export function getAllWatchProgress(): Record<string, WatchProgress> {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    if (!raw) return {};
    return JSON.parse(raw);
  } catch (err) {
    console.error('Failed to parse watch history from localStorage:', err);
    return {};
  }
}

/**
 * Save watch progress for a given media file.
 */
export function saveWatchProgress(
  folder: string,
  filename: string,
  currentTime: number,
  duration: number
): void {
  if (!folder && !filename) return;
  if (isNaN(currentTime) || currentTime < 0) return;

  try {
    const history = getAllWatchProgress();
    const key = makeKey(folder, filename);

    // If watched > 95% of duration, mark as completed (reset position to 0)
    const isCompleted = duration > 0 && currentTime / duration >= 0.95;

    history[key] = {
      folder: folder || '',
      filename: filename || '',
      currentTime: isCompleted ? 0 : Math.floor(currentTime),
      duration: Math.floor(duration || 0),
      lastWatched: Date.now(),
    };

    localStorage.setItem(STORAGE_KEY, JSON.stringify(history));
  } catch (err) {
    console.error('Failed to save watch progress:', err);
  }
}

/**
 * Retrieve saved progress for a specific folder and filename.
 */
export function getWatchProgress(folder?: string, filename?: string): WatchProgress | null {
  if (!folder && !filename) return null;
  const history = getAllWatchProgress();
  const key = makeKey(folder, filename);
  return history[key] || null;
}

/**
 * Clear watch progress for a specific file.
 */
export function clearWatchProgress(folder?: string, filename?: string): void {
  if (!folder && !filename) return;
  try {
    const history = getAllWatchProgress();
    const key = makeKey(folder, filename);
    delete history[key];
    localStorage.setItem(STORAGE_KEY, JSON.stringify(history));
  } catch (err) {
    console.error('Failed to clear watch progress:', err);
  }
}
