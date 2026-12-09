/**
 * Device-owned downloads.
 *
 * The server resolves one episode at a time into a short-lived ticket and relays
 * bytes on demand; nothing is written to the server disk. This module owns the
 * browser side: folder permission, streamed writes, verification, pause/resume,
 * and the observable job list rendered by the Downloads tab.
 *
 * Desktop browsers with the File System Access API write ordered folders:
 *   MovieLoad/<Title>/Season 01/<Title> - S01E01.mp4
 * Everywhere else the file is handed to the browser's own Downloads manager.
 */

import { useSyncExternalStore } from 'react';
import type {
  PersistedJobSnapshot,
  DeviceDownloadJob,
  DeviceDownloadRequest,
  DeviceEpisodeJob,
  DeviceHistoryEntry,
  DeviceJobStatus,
} from '../types';

const PREPARE_ENDPOINT = '/api/device/prepare';
const RELEASE_ENDPOINT = '/api/device/release';
const ROOT_FOLDER = 'MovieLoad';
const SEASON_FOLDER = 'Season 01';
const HISTORY_KEY = 'movieload.device.history.v1';
const JOBS_KEY = 'movieload.device.jobs.v1';
const MAX_HISTORY = 500;
const DB_NAME = 'movieload-device';
const DB_STORE = 'handles';
const ROOT_KEY = 'root';
const FOLDER_MODE_KEY = 'movieload.device.folderMode.v1';
const PROGRESS_INTERVAL_MS = 250;
const MAX_TRANSFER_ATTEMPTS = 4;
/** Non-retryable conditions must never be retried; everything else may recover. */
const NON_RETRYABLE_CODES = new Set([
  'NOT_MEDIA',
  'HUMAN_VERIFICATION_REQUIRED',
  'BAD_SCHEME',
  'BAD_URL',
  'PRIVATE_HOST',
  'AD_URL',
  'NO_SOURCE_URL',
  'NO_FOLDER',
]);

// ---------------------------------------------------------------------------
// Public state
// ---------------------------------------------------------------------------

export interface DeviceFolderState {
  supported: boolean;
  name: string | null;
  ready: boolean;
  error: string | null;
  /** Optional opt-in: by default everything goes to the device Downloads folder. */
  optedIn: boolean;
}

export interface DeviceDownloadState {
  jobs: DeviceDownloadJob[];
  history: DeviceHistoryEntry[];
  folder: DeviceFolderState;
}

/** Mobile browsers cannot persist folder handles; never ask them to pick one. */
export function isMobileDevice(): boolean {
  if (typeof window === 'undefined') return false;
  const nav = navigator as Navigator & { userAgentData?: { mobile?: boolean } };
  if (nav.userAgentData?.mobile === true) return true;
  return /Android|iPhone|iPad|iPod|Mobile|Silk/i.test(nav.userAgent || '');
}

export function supportsFolderMode(): boolean {
  return (
    typeof window !== 'undefined' &&
    !isMobileDevice() &&
    typeof window.showDirectoryPicker === 'function'
  );
}

function loadFolderMode(): boolean {
  if (isMobileDevice()) return false;
  try {
    const value = localStorage.getItem(FOLDER_MODE_KEY);
    // Folder mode is the default on desktop: it is the only browser-supported
    // way to save several movies automatically without per-file taps.
    return value === null ? true : value === '1';
  } catch {
    return true;
  }
}

function loadJobs(): DeviceDownloadJob[] {
  try {
    const raw = localStorage.getItem(JOBS_KEY);
    if (!raw) return [];
    const parsed = JSON.parse(raw) as PersistedJobSnapshot[];
    if (!Array.isArray(parsed)) return [];
    return parsed.map((snapshot) => ({
      id: snapshot.id,
      title: snapshot.title,
      year: null,
      genre: snapshot.genre || '',
      poster: snapshot.poster ?? null,
      is_series: snapshot.is_series,
      destination: snapshot.destination,
      location: null,
      archive: snapshot.archive ?? null,
      archive_url: snapshot.archive_url ?? null,
      status: snapshot.status === 'downloading' || snapshot.status === 'verifying' || snapshot.status === 'preparing' ? 'paused' : snapshot.status,
      episodes: snapshot.episodes.map((episode) => ({
        ...episode,
        variant: '',
        error: null,
        status:
          episode.status === 'downloading' || episode.status === 'verifying' || episode.status === 'preparing'
            ? 'paused'
            : episode.status,
      })),
      createdAt: snapshot.createdAt,
      error: null,
    }));
  } catch {
    return [];
  }
}

function persistJobs(jobs: DeviceDownloadJob[]): void {
  try {
    const snapshots: PersistedJobSnapshot[] = jobs.map((job) => ({
      id: job.id,
      title: job.title,
      genre: job.genre,
      poster: job.poster,
      is_series: job.is_series,
      destination: job.destination,
      status: job.status,
      archive: job.archive ?? null,
      archive_url: job.archive_url ?? null,
      episodes: job.episodes.map((episode) => ({
        id: episode.id,
        episode_num: episode.episode_num,
        label: episode.label,
        status: episode.status,
        filename: episode.filename,
        href: episode.href,
        stream_url: episode.stream_url,
        bytes: episode.bytes,
        total_bytes: episode.total_bytes,
      })),
      createdAt: job.createdAt,
    }));
    localStorage.setItem(JOBS_KEY, JSON.stringify(snapshots));
  } catch {
    // Persistence is optional.
  }
}

let state: DeviceDownloadState = {
  jobs: loadJobs(),
  history: loadHistory(),
  folder: {
    supported: supportsFolderMode(),
    name: null,
    ready: false,
    error: null,
    optedIn: loadFolderMode(),
  },
};

const listeners = new Set<() => void>();

function emit(patch: Partial<DeviceDownloadState>): void {
  state = { ...state, ...patch };
  if (patch.jobs) persistJobs(patch.jobs);
  listeners.forEach((listener) => listener());
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

export function useDeviceDownloads(): DeviceDownloadState {
  return useSyncExternalStore(
    subscribe,
    () => state,
    () => state
  );
}

export function activeJobCount(jobs: DeviceDownloadJob[]): number {
  return jobs.filter((job) =>
    ['queued', 'preparing', 'downloading', 'verifying', 'prepared'].includes(job.status)
  ).length;
}

// ---------------------------------------------------------------------------
// Small utilities
// ---------------------------------------------------------------------------

export class DeviceDownloadError extends Error {
  code: string;

  constructor(code: string, message: string) {
    super(message);
    this.name = 'DeviceDownloadError';
    this.code = code;
  }
}

function makeId(prefix: string): string {
  const cryptoApi = typeof crypto !== 'undefined' ? crypto : undefined;
  if (cryptoApi && typeof cryptoApi.randomUUID === 'function') {
    return `${prefix}-${cryptoApi.randomUUID()}`;
  }
  return `${prefix}-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`;
}

function isAbortError(error: unknown): boolean {
  return (
    (error instanceof DOMException && error.name === 'AbortError') ||
    (error instanceof Error && error.name === 'AbortError')
  );
}

function delay(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

const GATEWAY_RETRY_STATUS = new Set([502, 503, 504]);

/** Retry transient gateway errors from the API proxy (backend cold starts). */
async function fetchWithRetry(
  url: string,
  init: RequestInit,
  signal: AbortSignal,
  onRetry?: () => void
): Promise<Response> {
  let last: Response | null = null;
  for (let attempt = 0; attempt < 3; attempt++) {
    if (attempt > 0) {
      onRetry?.();
      await delay(1000 * 2 ** (attempt - 1));
    }
    if (signal.aborted) throw new DOMException('Aborted', 'AbortError');
    try {
      const response = await fetch(url, { ...init, signal });
      if (!GATEWAY_RETRY_STATUS.has(response.status)) return response;
      last = response;
    } catch (error) {
      if (isAbortError(error) || signal.aborted) throw error;
      if (attempt === 2) throw error;
    }
  }
  return last as Response;
}

/** Host outages are usually transient. Only explicit dead-end codes stop a retry. */
function isRetryableTransferError(error: unknown): boolean {
  if (!(error instanceof DeviceDownloadError)) return true;
  return !NON_RETRYABLE_CODES.has(error.code);
}

export function formatBytes(bytes: number | null | undefined): string {
  if (!bytes || bytes <= 0) return '0 MB';
  const mb = bytes / (1024 * 1024);
  if (mb >= 1024) return `${(mb / 1024).toFixed(2)} GB`;
  if (mb >= 100) return `${Math.round(mb)} MB`;
  return `${mb.toFixed(1)} MB`;
}

function percentOf(episode: DeviceEpisodeJob): number {
  if (episode.status === 'saved' || episode.status === 'sent') return 100;
  if (!episode.total_bytes || episode.total_bytes <= 0) return 0;
  return Math.min(100, Math.round((episode.bytes / episode.total_bytes) * 100));
}

export function episodePercent(episode: DeviceEpisodeJob): number {
  return percentOf(episode);
}

export function jobPercent(job: DeviceDownloadJob): number {
  if (!job.episodes.length) return 0;
  const total = job.episodes.reduce((sum, ep) => sum + percentOf(ep), 0);
  return Math.round(total / job.episodes.length);
}

/** Strip site boilerplate so folder names stay tidy. */
function safeSegment(value: string, maxLength = 80): string {
  const cleaned = (value || '')
    .replace(/[<>:"/\\|?*\u0000-\u001f]/g, ' ')
    .replace(/\s+/g, ' ')
    .trim()
    .replace(/[. ]+$/, '');
  return (cleaned || 'MovieLoad').slice(0, maxLength).replace(/[. ]+$/, '') || 'MovieLoad';
}

export function qualityTag(label: string): string {
  const match = (label || '').match(/\b(2160p|1080p|720p|480p|360p|4k)\b/i);
  return match ? match[1].toUpperCase() : '';
}

function episodeLabel(text: string | undefined, number: number, isSeries: boolean): string {
  const raw = (text || '').replace(/\s+/g, ' ').trim();
  if (!raw) return isSeries ? `Episode ${number}` : 'Full Movie';
  return raw.length > 120 ? `${raw.slice(0, 117)}...` : raw;
}

export function normalizeTitleKey(title: string): string {
  return (title || '')
    .toLowerCase()
    .replace(/\([^)]*\)|\[[^\]]*\]/g, ' ')
    .replace(/\b(19|20)\d{2}\b/g, ' ')
    .replace(/[^a-z0-9]+/g, ' ')
    .trim();
}

// ---------------------------------------------------------------------------
// Job list helpers
// ---------------------------------------------------------------------------

const pausedJobs = new Set<string>();
const cancelledJobs = new Set<string>();
const running = new Map<string, Promise<void>>();

function getJob(jobId: string): DeviceDownloadJob | undefined {
  return state.jobs.find((job) => job.id === jobId);
}

function getEpisode(jobId: string, episodeId: string): DeviceEpisodeJob | undefined {
  return getJob(jobId)?.episodes.find((episode) => episode.id === episodeId);
}

function aggregateStatus(job: DeviceDownloadJob): DeviceJobStatus {
  if (pausedJobs.has(job.id) || job.episodes.some((ep) => ep.status === 'paused')) {
    return 'paused';
  }
  if (job.episodes.some((ep) => ep.status === 'downloading')) return 'downloading';
  if (job.episodes.some((ep) => ep.status === 'verifying')) return 'verifying';
  if (job.episodes.some((ep) => ep.status === 'preparing')) return 'preparing';
  if (job.episodes.some((ep) => ep.status === 'queued')) return 'queued';
  if (job.episodes.some((ep) => ep.status === 'prepared')) return 'prepared';
  if (job.episodes.every((ep) => ep.status === 'saved' || ep.status === 'sent')) {
    return job.destination === 'folder' ? 'saved' : 'sent';
  }
  if (job.episodes.some((ep) => ep.status === 'failed')) return 'failed';
  if (job.episodes.some((ep) => ep.status === 'cancelled')) return 'cancelled';
  return job.destination === 'folder' ? 'saved' : 'sent';
}

function updateJob(
  jobId: string,
  updater: (job: DeviceDownloadJob) => DeviceDownloadJob | null
): void {
  let changed = false;
  const next: DeviceDownloadJob[] = [];
  for (const job of state.jobs) {
    if (job.id !== jobId) {
      next.push(job);
      continue;
    }
    const updated = updater(job);
    if (updated !== job) changed = true;
    if (updated) next.push(updated);
  }
  if (changed) emit({ jobs: next });
}

function patchEpisode(
  jobId: string,
  episodeId: string,
  patch: Partial<DeviceEpisodeJob>
): void {
  updateJob(jobId, (job) => {
    let touched = false;
    const episodes = job.episodes.map((episode) => {
      if (episode.id !== episodeId) return episode;
      touched = true;
      return { ...episode, ...patch };
    });
    if (!touched) return job;
    const updated = { ...job, episodes };
    return { ...updated, status: aggregateStatus(updated) };
  });
}

// ---------------------------------------------------------------------------
// History (so the details page can say "already saved on this device")
// ---------------------------------------------------------------------------

function loadHistory(): DeviceHistoryEntry[] {
  try {
    const raw = localStorage.getItem(HISTORY_KEY);
    if (!raw) return [];
    const parsed = JSON.parse(raw);
    if (!Array.isArray(parsed)) return [];
    return parsed.filter(
      (entry): entry is DeviceHistoryEntry =>
        Boolean(entry) &&
        typeof entry.title === 'string' &&
        typeof entry.filename === 'string' &&
        typeof entry.episode_num === 'number'
    );
  } catch {
    return [];
  }
}

function persistHistory(entries: DeviceHistoryEntry[]): void {
  try {
    localStorage.setItem(HISTORY_KEY, JSON.stringify(entries));
  } catch {
    // Storage can be unavailable in private mode; history is a convenience only.
  }
}

function historyKey(entry: DeviceHistoryEntry): string {
  return `${normalizeTitleKey(entry.title)}|${
    entry.is_series ? `e${entry.episode_num}` : `v${(entry.variant || '').toUpperCase()}`
  }`;
}

function recordHistory(entry: DeviceHistoryEntry): void {
  const key = historyKey(entry);
  const next = [entry, ...state.history.filter((item) => historyKey(item) !== key)].slice(
    0,
    MAX_HISTORY
  );
  persistHistory(next);
  emit({ history: next });
}

export interface SavedEpisodeIndex {
  episodes: Set<number>;
  variants: Set<string>;
  any: boolean;
}

export function savedEpisodeIndex(title: string): SavedEpisodeIndex {
  const wanted = normalizeTitleKey(title);
  const episodes = new Set<number>();
  const variants = new Set<string>();
  let any = false;
  for (const entry of state.history) {
    if (normalizeTitleKey(entry.title) !== wanted) continue;
    any = true;
    episodes.add(entry.episode_num);
    variants.add((entry.variant || '').toUpperCase());
  }
  return { episodes, variants, any };
}

export function clearDeviceHistory(): void {
  persistHistory([]);
  emit({ history: [] });
}

// ---------------------------------------------------------------------------
// Folder permission (File System Access API)
// ---------------------------------------------------------------------------

let rootHandle: FileSystemDirectoryHandle | null = null;
/** Stored from IndexedDB; permission is re-requested inside the next click. */
let pendingHandle: FileSystemDirectoryHandle | null = null;

function openDb(): Promise<IDBDatabase> {
  return new Promise((resolve, reject) => {
    const request = indexedDB.open(DB_NAME, 1);
    request.onupgradeneeded = () => {
      const db = request.result;
      if (!db.objectStoreNames.contains(DB_STORE)) db.createObjectStore(DB_STORE);
    };
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error ?? new Error('IndexedDB unavailable'));
  });
}

async function idbGet<T>(key: string): Promise<T | null> {
  try {
    const db = await openDb();
    return await new Promise<T | null>((resolve, reject) => {
      const tx = db.transaction(DB_STORE, 'readonly');
      const request = tx.objectStore(DB_STORE).get(key);
      request.onsuccess = () => resolve((request.result as T) ?? null);
      request.onerror = () => reject(request.error);
    });
  } catch {
    return null;
  }
}

async function idbSet(key: string, value: unknown): Promise<void> {
  try {
    const db = await openDb();
    await new Promise<void>((resolve, reject) => {
      const tx = db.transaction(DB_STORE, 'readwrite');
      tx.objectStore(DB_STORE).put(value, key);
      tx.oncomplete = () => resolve();
      tx.onerror = () => reject(tx.error);
    });
  } catch {
    // Persisting the handle is optional.
  }
}

async function permissionState(handle: FileSystemDirectoryHandle): Promise<PermissionState> {
  try {
    if (typeof handle.queryPermission !== 'function') return 'granted';
    return await handle.queryPermission({ mode: 'readwrite' });
  } catch {
    return 'prompt';
  }
}

function emitFolder(name: string | null, ready: boolean, error: string | null = null): void {
  const current = state.folder;
  if (current.name === name && current.ready === ready && current.error === error) return;
  emit({ folder: { ...current, name, ready, error } });
}

/** Incremented every time the user picks a folder, so a late restore cannot undo it. */
let folderSelectionId = 0;

async function ensureRootHandle(forcePicker: boolean): Promise<FileSystemDirectoryHandle | null> {
  if (!supportsFolderMode()) return null;

  // Reuse a folder only when permission is already known to be granted. Anything
  // else must open the picker as the first await, while the click gesture is live.
  if (!forcePicker && rootHandle && state.folder.ready) {
    return rootHandle;
  }

  // A stored handle usually loses its permission after a browser restart. Ask
  // for it again inside this click gesture instead of forcing a new pick.
  if (!forcePicker && pendingHandle) {
    const handle = pendingHandle;
    pendingHandle = null;
    try {
      const request = handle.requestPermission;
      const granted =
        typeof request === 'function'
          ? await request.call(handle, { mode: 'readwrite' })
          : 'granted';
      if (granted === 'granted') {
        rootHandle = handle;
        emitFolder(handle.name, true, null);
        await idbSet(ROOT_KEY, handle);
        return handle;
      }
    } catch {
      // Permission denied or unavailable — fall back to browser Downloads.
    }
    emitFolder(null, false, 'Folder permission was not granted. Files go to browser Downloads.');
    return null;
  }

  try {
    const picked = await window.showDirectoryPicker!({
      id: 'movieload-root',
      mode: 'readwrite',
      startIn: 'downloads',
    });
    folderSelectionId += 1;
    rootHandle = picked;
    emitFolder(picked.name, true, null);
    // Persist before returning so a reload cannot restore an older handle.
    await idbSet(ROOT_KEY, picked);
    return picked;
  } catch (error) {
    const denied =
      error instanceof DOMException && error.name === 'AbortError';
    emitFolder(
      state.folder.name,
      state.folder.ready,
      denied ? null : 'The folder could not be opened. Try choosing it again.'
    );
    return null;
  }
}

/** Opt into a custom folder. Must run inside a click gesture. */
export async function chooseDownloadFolder(): Promise<boolean> {
  const handle = await ensureRootHandle(true);
  const optedIn = Boolean(handle);
  try {
    localStorage.setItem(FOLDER_MODE_KEY, optedIn ? '1' : '0');
  } catch {
    // Preference is optional; the session still works.
  }
  emit({ folder: { ...state.folder, optedIn, error: optedIn ? null : state.folder.error } });
  return optedIn;
}

/** Go back to the default device Downloads folder. */
export function useDownloadsFolder(): void {
  try {
    localStorage.setItem(FOLDER_MODE_KEY, '0');
  } catch {
    // Ignore storage failures.
  }
  emitFolder(state.folder.name, false, null);
  emit({ folder: { ...state.folder, optedIn: false, ready: false, error: null } });
}

async function resolveTargetDirectory(job: DeviceDownloadJob): Promise<FileSystemDirectoryHandle> {
  if (!rootHandle) {
    throw new DeviceDownloadError('NO_FOLDER', 'Choose a download folder before starting.');
  }
  const base =
    rootHandle.name === ROOT_FOLDER
      ? rootHandle
      : await rootHandle.getDirectoryHandle(ROOT_FOLDER, { create: true });
  const titleDir = await base.getDirectoryHandle(safeSegment(job.title), { create: true });
  if (!job.is_series) return titleDir;
  return titleDir.getDirectoryHandle(SEASON_FOLDER, { create: true });
}

// ---------------------------------------------------------------------------
// Transfer runtimes
// ---------------------------------------------------------------------------

interface EpisodeRuntime {
  controller: AbortController | null;
  offset: number;
  validated: boolean;
  total: number | null;
  filename: string | null;
  dirHandle: FileSystemDirectoryHandle | null;
  fileHandle: FileSystemFileHandle | null;
  ticketId: string | null;
}

const runtimes = new Map<string, EpisodeRuntime>();

function runtimeFor(episodeId: string): EpisodeRuntime {
  let runtime = runtimes.get(episodeId);
  if (!runtime) {
    runtime = {
      controller: null,
      offset: 0,
      validated: false,
      total: null,
      filename: null,
      dirHandle: null,
      fileHandle: null,
      ticketId: null,
    };
    runtimes.set(episodeId, runtime);
  }
  return runtime;
}

// ---------------------------------------------------------------------------
// Prepare / stream primitives
// ---------------------------------------------------------------------------

interface PreparedTicket {
  success: boolean;
  ticket_id: string;
  stream_url: string;
  filename: string;
  content_type: string;
  size: number | null;
  kind: 'media' | 'hls';
  episode_num: number;
}

async function prepareEpisode(
  job: DeviceDownloadJob,
  episode: DeviceEpisodeJob,
  signal: AbortSignal
): Promise<PreparedTicket> {
  const response = await fetchWithRetry(
    PREPARE_ENDPOINT,
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        title: job.title,
        year: job.year,
        genre: job.genre,
        is_series: job.is_series,
        episode: {
          href: episode.href || episode.stream_url || '',
          text: episode.label,
          stream_url: episode.stream_url || '',
        },
        episode_num: episode.episode_num,
        episode_title: episode.label,
        variant: episode.variant || '',
      }),
    },
    signal,
    () =>
      patchEpisode(job.id, episode.id, {
        status: 'preparing',
        error: 'Reconnecting to server…',
      })
  );

  const data = await response.json().catch(() => null);
  if (!response.ok || !data || data.success !== true) {
    const detail = data && typeof data === 'object' ? data.detail : null;
    throw new DeviceDownloadError(
      (detail && detail.code) || 'PREPARE_FAILED',
      (detail && detail.message) ||
        `The server could not prepare this episode (HTTP ${response.status}).`
    );
  }
  return data as PreparedTicket;
}

function releaseTicket(ticketId: string | null): void {
  if (!ticketId) return;
  void fetch(RELEASE_ENDPOINT, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ ticket_ids: [ticketId] }),
  }).catch(() => undefined);
}

function hasMediaMagic(bytes: Uint8Array): boolean {
  if (bytes.length >= 8) {
    const brand = String.fromCharCode(bytes[4], bytes[5], bytes[6], bytes[7]);
    if (['ftyp', 'styp', 'moov', 'moof', 'mdat', 'free', 'skip'].includes(brand)) return true;
  }
  // Matroska / WebM (EBML)
  if (bytes.length >= 4 && bytes[0] === 0x1a && bytes[1] === 0x45 && bytes[2] === 0xdf && bytes[3] === 0xa3) {
    return true;
  }
  if (bytes.length >= 12) {
    const riff = String.fromCharCode(bytes[0], bytes[1], bytes[2], bytes[3]);
    const kind = String.fromCharCode(bytes[8], bytes[9], bytes[10], bytes[11]);
    if (riff === 'RIFF' && (kind === 'AVI ' || kind === 'WEBP')) return true;
  }
  // MPEG-TS and ADTS audio frames, used by some HLS sources.
  if (bytes[0] === 0x47) return true;
  if (bytes[0] === 0xff && (bytes[1] & 0xe0) === 0xe0) return true;
  return false;
}

async function writeBytes(
  writable: FileSystemWritableFileStream,
  bytes: Uint8Array
): Promise<void> {
  await writable.write(bytes as unknown as FileSystemWriteChunkType);
}

async function responseError(response: Response): Promise<DeviceDownloadError> {
  let detail: { code?: string; message?: string } | null = null;
  try {
    const body = await response.json();
    detail = body && body.detail ? body.detail : null;
  } catch {
    detail = null;
  }
  return new DeviceDownloadError(
    (detail && detail.code) || 'STREAM_FAILED',
    (detail && detail.message) ||
      (response.status === 410
        ? 'This download link expired. Start the download again.'
        : `The download relay returned HTTP ${response.status}.`)
  );
}

async function streamToFile(
  job: DeviceDownloadJob,
  episode: DeviceEpisodeJob,
  ticket: PreparedTicket,
  runtime: EpisodeRuntime,
  signal: AbortSignal
): Promise<number> {
  const fileHandle = runtime.fileHandle;
  if (!fileHandle) throw new DeviceDownloadError('NO_FILE', 'The target file was not opened.');

  let offset = runtime.offset;
  const requestHeaders: Record<string, string> = {};
  if (offset > 0) requestHeaders.Range = `bytes=${offset}-`;

  let response = await fetchWithRetry(ticket.stream_url, { headers: requestHeaders }, signal);
  if (response.status === 416 && offset > 0) {
    runtime.offset = 0;
    runtime.validated = false;
    offset = 0;
    response = await fetchWithRetry(ticket.stream_url, {}, signal);
  }
  if (!response.ok) throw await responseError(response);

  const contentType = (response.headers.get('content-type') || '').toLowerCase();
  if (contentType.startsWith('application/json')) throw await responseError(response);
  if (!response.body) {
    throw new DeviceDownloadError('EMPTY_STREAM', 'The browser received an empty response.');
  }

  if (response.status !== 206) {
    offset = 0;
    runtime.validated = false;
  }
  const declared = Number(response.headers.get('content-length'));
  const total =
    ticket.size ?? (Number.isFinite(declared) && declared > 0 ? declared : null);

  const writable = await fileHandle.createWritable({ keepExistingData: offset > 0 });
  if (offset > 0) await writable.seek(offset);

  const reader = response.body.getReader();
  let written = offset;
  let head: Uint8Array | null = runtime.validated ? null : new Uint8Array(0);
  let lastReport = 0;

  try {
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      if (!value || value.length === 0) continue;

      if (head) {
        const merged = new Uint8Array(head.length + value.length);
        merged.set(head, 0);
        merged.set(value, head.length);
        head = merged;
        if (head.length < 16) continue;

        if (!hasMediaMagic(head)) {
          throw new DeviceDownloadError(
            'NOT_MEDIA',
            'The host sent a page instead of a video file. The download was discarded.'
          );
        }
        runtime.validated = true;
        await writeBytes(writable, head);
        written += head.length;
        head = null;
      } else {
        await writeBytes(writable, value);
        written += value.length;
      }

      runtime.offset = written;
      const now = Date.now();
      if (now - lastReport >= PROGRESS_INTERVAL_MS) {
        lastReport = now;
        patchEpisode(job.id, episode.id, {
          status: 'downloading',
          bytes: written,
          total_bytes: total,
        });
      }
    }
    // Cut any tail from a previous, longer attempt before finalising.
    await writable.truncate(written);
    await writable.close();
  } catch (error) {
    try {
      // Close (not abort) so bytes already delivered survive for a resume. A
      // rejected file is removed by the caller; a paused one resumes cleanly.
      await writable.close();
    } catch {
      // The stream may already be closed.
    }
    throw error;
  } finally {
    reader.releaseLock();
  }

  if (written === 0) {
    throw new DeviceDownloadError('EMPTY_FILE', 'The host returned no video data.');
  }
  if (total && written < total) {
    throw new DeviceDownloadError(
      'TRANSFER_INCOMPLETE',
      `Only ${formatBytes(written)} of ${formatBytes(total)} arrived. Resume to finish.`
    );
  }
  return written;
}

// ---------------------------------------------------------------------------
// Transfer strategies
// ---------------------------------------------------------------------------

async function transferToFolder(
  job: DeviceDownloadJob,
  episode: DeviceEpisodeJob
): Promise<void> {
  const runtime = runtimeFor(episode.id);
  const controller = new AbortController();
  runtime.controller = controller;

  patchEpisode(job.id, episode.id, { status: 'preparing', error: null });
  const ticket = await prepareEpisode(job, episode, controller.signal);
  runtime.ticketId = ticket.ticket_id;
  runtime.total = ticket.size;

  patchEpisode(job.id, episode.id, {
    status: 'downloading',
    filename: ticket.filename,
    total_bytes: ticket.size,
    bytes: runtime.offset,
  });

  const target = await resolveTargetDirectory(job);
  runtime.dirHandle = target;
  // Write into a clearly unfinished name, then rename once the bytes check out,
  // so a paused or failed transfer never looks like a complete movie.
  const partName = `${ticket.filename}.part`;
  runtime.filename = partName;
  runtime.fileHandle = await target.getFileHandle(partName, { create: true });

  try {
    const written = await streamToFile(job, episode, ticket, runtime, controller.signal);
    patchEpisode(job.id, episode.id, { status: 'verifying', bytes: written });
    const finalName = await commitPartFile(
      runtime.dirHandle,
      runtime.fileHandle,
      partName,
      ticket.filename
    );
    patchEpisode(job.id, episode.id, {
      status: 'saved',
      bytes: written,
      total_bytes: ticket.size ?? written,
      filename: finalName,
      error: null,
    });
    recordHistory({
      title: job.title,
      year: job.year,
      is_series: job.is_series,
      episode_num: episode.episode_num,
      variant: episode.variant || '',
      filename: finalName,
      destination: 'folder',
      saved_at: Date.now(),
    });
    releaseTicket(ticket.ticket_id);
    runtimes.delete(episode.id);
  } catch (error) {
    if (error instanceof DeviceDownloadError && error.code === 'NOT_MEDIA') {
      if (runtime.dirHandle && runtime.filename) {
        await runtime.dirHandle.removeEntry(runtime.filename).catch(() => undefined);
      }
      releaseTicket(ticket.ticket_id);
      runtimes.delete(episode.id);
    }
    throw error;
  } finally {
    runtime.controller = null;
  }
}

/**
 * Rename `X.mp4.part` to `X.mp4` when the browser supports in-folder moves.
 * Returns the name actually on disk, so the UI never claims a name that is not there.
 */
async function commitPartFile(
  dir: FileSystemDirectoryHandle | null,
  handle: FileSystemFileHandle | null,
  partName: string,
  finalName: string
): Promise<string> {
  if (!handle) return partName;
  const move = (handle as unknown as { move?: (name: string) => Promise<void> }).move;
  if (typeof move !== 'function') return partName;
  try {
    await move.call(handle, finalName);
    return finalName;
  } catch {
    // Usually an older file already holds the final name; replace it and retry.
    if (dir) {
      try {
        await dir.removeEntry(finalName);
        await move.call(handle, finalName);
        return finalName;
      } catch {
        return partName;
      }
    }
    return partName;
  }
}

function triggerAnchor(url: string, filename: string): void {
  const anchor = document.createElement('a');
  anchor.href = url;
  anchor.download = filename;
  anchor.rel = 'noopener';
  anchor.style.display = 'none';
  document.body.appendChild(anchor);
  anchor.click();
  window.setTimeout(() => anchor.remove(), 0);
}

/**
 * Prepare a ticket for the browser-managed path, but do NOT start the download.
 * Chrome blocks `anchor.click()` calls that happen after an async prepare (no
 * user activation), so the actual save must be triggered by a real tap in the
 * Downloads view. Marking this `sent` here would claim a save we cannot verify.
 */
async function prepareBrowserSave(
  job: DeviceDownloadJob,
  episode: DeviceEpisodeJob
): Promise<void> {
  const runtime = runtimeFor(episode.id);
  const controller = new AbortController();
  runtime.controller = controller;

  patchEpisode(job.id, episode.id, { status: 'preparing', error: null });
  const ticket = await prepareEpisode(job, episode, controller.signal);
  runtime.ticketId = ticket.ticket_id;

  patchEpisode(job.id, episode.id, {
    status: 'prepared',
    filename: ticket.filename,
    total_bytes: ticket.size,
    bytes: 0,
    stream_url: ticket.stream_url,
    error: null,
  });
  // Ticket stays alive until its TTL; the user's click fetches it directly.
  runtime.controller = null;
  // If auto-continue was enabled before this episode finished preparing, start
  // the chain now — the permission probe may have resolved earlier.
  scheduleChain(job.id);
}

// ---------------------------------------------------------------------------
// Job runner
// ---------------------------------------------------------------------------

function runJob(jobId: string): Promise<void> {
  const existing = running.get(jobId);
  if (existing) return existing;

  const task = (async () => {
    const snapshot = getJob(jobId);
    if (!snapshot) return;
    const episodeIds = snapshot.episodes.map((episode) => episode.id);

    let stop = false;
    for (const episodeId of episodeIds) {
      if (pausedJobs.has(jobId) || cancelledJobs.has(jobId)) break;
      const episode = getEpisode(jobId, episodeId);
      if (!episode || ['saved', 'sent', 'prepared'].includes(episode.status)) continue;

      // One episode at a time, with short retries for transient host failures.
      // A failed episode never blocks the rest of the series.
      let attempt = 0;
      for (;;) {
        if (pausedJobs.has(jobId) || cancelledJobs.has(jobId)) {
          stop = true;
          break;
        }
        try {
          if (snapshot.destination === 'folder') {
            await transferToFolder(snapshot, episode);
          } else {
            await prepareBrowserSave(snapshot, episode);
            // Browser saves need a tap: prepare one episode at a time instead
            // of opening host tickets for an entire series up front.
            stop = true;
          }
          break;
        } catch (error) {
          if (isAbortError(error)) {
            if (cancelledJobs.has(jobId)) {
              patchEpisode(jobId, episodeId, { status: 'cancelled' });
            } else if (pausedJobs.has(jobId)) {
              patchEpisode(jobId, episodeId, { status: 'paused' });
            }
            if (cancelledJobs.has(jobId) || pausedJobs.has(jobId)) stop = true;
            break;
          }

          const retryable = isRetryableTransferError(error);
          attempt += 1;
          if (
            retryable &&
            attempt < MAX_TRANSFER_ATTEMPTS &&
            !pausedJobs.has(jobId) &&
            !cancelledJobs.has(jobId)
          ) {
            runtimes.delete(episodeId);
            patchEpisode(jobId, episodeId, {
              status: 'queued',
              bytes: 0,
              error: `Host did not respond; retrying (${attempt}/${MAX_TRANSFER_ATTEMPTS - 1})...`,
            });
            // Exponential backoff: host timeouts often clear after a few seconds.
            await delay(1000 * 2 ** (attempt - 1));
            continue;
          }

          const message =
            error instanceof DeviceDownloadError
              ? error.message
              : 'The download stopped unexpectedly. Retry when your connection is stable.';
          patchEpisode(jobId, episodeId, { status: 'failed', error: message });
          break;
        }
      }
      if (stop) break;
      updateJob(jobId, (job) => ({ ...job, status: aggregateStatus(job) }));
      // Brief pause between episodes so a source host is not hammered.
      await delay(700);
    }

    updateJob(jobId, (job) => ({ ...job, status: aggregateStatus(job) }));
  })().finally(() => {
    running.delete(jobId);
  });

  running.set(jobId, task);
  return task;
}

// ---------------------------------------------------------------------------
// Public actions
// ---------------------------------------------------------------------------

export async function startDeviceDownload(
  request: DeviceDownloadRequest
): Promise<'folder' | 'downloads' | 'cancelled'> {
  const usable = (request.episodes || []).filter(
    (episode) => episode && (episode.href || episode.stream_url)
  );
  if (!usable.length) return 'cancelled';

  // Downloads always go to the device Downloads folder. A custom folder is a
  // deliberate opt-in from Settings; it must never block or redirect a download.
  let destination: 'folder' | 'downloads' = 'downloads';
  if (supportsFolderMode() && state.folder.optedIn) {
    const handle = await ensureRootHandle(false);
    if (handle) destination = 'folder';
  }

  const jobId = makeId('dev');
  const known = savedEpisodeIndex(request.title);
  const episodes: DeviceEpisodeJob[] = usable.map((episode, index) => {
    const number = request.isSeries
      ? episode.episode_num ?? episode.ep_num ?? index + 1
      : index + 1;
    const label = episodeLabel(episode.text, number, request.isSeries);
    const variant = request.isSeries ? '' : qualityTag(episode.text || '');
    const alreadySaved = request.isSeries
      ? known.episodes.has(number)
      : known.variants.has(variant.toUpperCase());
    return {
      id: `${jobId}-${index}`,
      episode_num: number,
      label,
      variant,
      href: episode.href,
      stream_url: episode.stream_url,
      status: alreadySaved ? 'saved' : 'queued',
      bytes: 0,
      total_bytes: null,
      filename: null,
      error: null,
    };
  });

  const job: DeviceDownloadJob = {
    id: jobId,
    title: request.title,
    year: request.year ?? null,
    genre: request.genre || '',
    poster: request.poster ?? null,
    is_series: Boolean(request.isSeries),
    destination,
    location:
      destination === 'folder'
        ? `${ROOT_FOLDER} / ${safeSegment(request.title)}${
            request.isSeries ? ` / ${SEASON_FOLDER}` : ''
          }`
        : 'Your browser Downloads',
    archive: null,
    archive_url: null,
    status: 'queued',
    episodes,
    createdAt: Date.now(),
    error: null,
  };

  emit({ jobs: [job, ...state.jobs] });
  updateJob(jobId, (current) => ({ ...current, status: aggregateStatus(current) }));
  // Both destinations send one file at a time. Folder mode writes automatically;
  // browser mode prepares the first episode and hands the rest to the queue.
  void runJob(jobId);
  return destination;
}

export function pauseJob(jobId: string): void {
  const job = getJob(jobId);
  if (!job) return;
  pausedJobs.add(jobId);
  clearChain(jobId);
  for (const episode of job.episodes) {
    if (episode.status === 'downloading' || episode.status === 'preparing') {
      runtimes.get(episode.id)?.controller?.abort();
      patchEpisode(jobId, episode.id, { status: 'paused' });
    }
  }
  updateJob(jobId, (current) => ({ ...current, status: 'paused' }));
}

export function resumeJob(jobId: string): void {
  const job = getJob(jobId);
  if (!job) return;
  pausedJobs.delete(jobId);
  cancelledJobs.delete(jobId);
  clearChain(jobId);
  updateJob(jobId, (current) => ({
    ...current,
    status: 'queued',
    episodes: current.episodes.map((episode) =>
      episode.status === 'paused' || episode.status === 'cancelled'
        ? { ...episode, status: 'queued', error: null }
        : episode
    ),
  }));
  void runJob(jobId);
  scheduleChain(jobId);
}

export function cancelJob(jobId: string): void {
  const job = getJob(jobId);
  if (!job) return;
  cancelledJobs.add(jobId);
  clearChain(jobId);
  for (const episode of job.episodes) {
    const runtime = runtimes.get(episode.id);
    runtime?.controller?.abort();
    if (runtime?.dirHandle && runtime.filename) {
      void runtime.dirHandle.removeEntry(runtime.filename).catch(() => undefined);
    }
    if (episode.status !== 'saved' && episode.status !== 'sent') {
      patchEpisode(jobId, episode.id, { status: 'cancelled' });
    }
  }
  updateJob(jobId, (current) => ({
    ...current,
    status: 'cancelled',
    episodes: current.episodes.map((episode) =>
      episode.status === 'saved' || episode.status === 'sent'
        ? episode
        : { ...episode, status: 'cancelled' }
    ),
  }));
}

export function retryJob(jobId: string): void {
  const job = getJob(jobId);
  if (!job) return;
  clearChain(jobId);
  pausedJobs.delete(jobId);
  cancelledJobs.delete(jobId);
  for (const episode of job.episodes) {
    if (['failed', 'cancelled', 'paused'].includes(episode.status)) {
      runtimes.delete(episode.id);
      const runtime = runtimeFor(episode.id);
      runtime.offset = 0;
      runtime.validated = false;
    }
  }
  updateJob(jobId, (current) => ({
    ...current,
    status: 'queued',
    episodes: current.episodes.map((episode) =>
      ['failed', 'cancelled', 'paused'].includes(episode.status)
        ? { ...episode, status: 'queued', bytes: 0, error: null }
        : episode
    ),
  }));
  void runJob(jobId);
}

export function dismissJob(jobId: string): void {
  const job = getJob(jobId);
  if (!job) return;
  if (['queued', 'preparing', 'downloading', 'verifying', 'prepared'].includes(job.status)) {
    cancelJob(jobId);
  }
  clearChain(jobId);
  autoChains.delete(jobId);
  pausedJobs.delete(jobId);
  cancelledJobs.delete(jobId);
  emit({ jobs: state.jobs.filter((item) => item.id !== jobId) });
}

export function clearFinishedJobs(): void {
  const next = state.jobs.filter((job) =>
    ['queued', 'preparing', 'downloading', 'verifying', 'paused', 'prepared'].includes(job.status)
  );
  if (next.length !== state.jobs.length) emit({ jobs: next });
}

// Browser-managed downloads deliver one file at a time. Chrome requires a user
// gesture for the first one; when "multiple automatic downloads" is granted,
// the remaining episodes can be chained without further taps. Otherwise each
// next episode waits for its own Save tap.
interface AutoChain {
  enabled: boolean;
  timer: number | null;
}

const autoChains = new Map<string, AutoChain>();

function clearChain(jobId: string): void {
  const chain = autoChains.get(jobId);
  if (!chain) return;
  if (chain.timer !== null) window.clearTimeout(chain.timer);
  chain.timer = null;
}

export function browserAutoChain(jobId: string): boolean {
  return autoChains.get(jobId)?.enabled === true;
}

export function setBrowserAutoChain(jobId: string, enabled: boolean): void {
  const chain = autoChains.get(jobId) ?? { enabled: false, timer: null };
  chain.enabled = enabled;
  autoChains.set(jobId, chain);
  if (!enabled) clearChain(jobId);
  // Force a store notification so the status chip re-renders.
  emit({ jobs: [...state.jobs] });
  if (enabled) scheduleChain(jobId);
}

/** Hand the next prepared episode to the browser without another tap. */
function scheduleChain(jobId: string): void {
  const chain = autoChains.get(jobId);
  if (!chain?.enabled || chain.timer !== null) return;
  if (pausedJobs.has(jobId) || cancelledJobs.has(jobId)) return;
  const job = getJob(jobId);
  const next = job?.episodes.find((episode) => episode.status === 'prepared' && episode.stream_url);
  if (!job || !next) return;

  // A size-aware pause avoids firing several downloads into one tap burst.
  const megabytes = (next.total_bytes || 0) / (1024 * 1024);
  const wait = Math.min(20000, Math.max(3000, megabytes * 350));
  chain.timer = window.setTimeout(() => {
    chain.timer = null;
    if (!chain.enabled || pausedJobs.has(jobId) || cancelledJobs.has(jobId)) return;
    const episode = getEpisode(jobId, next.id);
    if (!episode || episode.status !== 'prepared' || !episode.stream_url) return;
    triggerAnchor(episode.stream_url, episode.filename || 'MovieLoad download');
    patchEpisode(jobId, episode.id, { status: 'sent', error: null });
    updateJob(jobId, (current) => ({ ...current, status: aggregateStatus(current) }));
    void runJob(jobId);
    scheduleChain(jobId);
  }, wait);
}

/** Must be called from a real click handler: only then does Chrome save a file. */
export function saveBrowserFile(jobId: string, episodeId: string): void {
  const episode = getEpisode(jobId, episodeId);
  if (!episode || episode.status !== 'prepared' || !episode.stream_url) return;
  // The anchor click must happen synchronously, before any permission probe.
  triggerAnchor(episode.stream_url, episode.filename || 'MovieLoad download');
  patchEpisode(jobId, episodeId, { status: 'sent', error: null });
  updateJob(jobId, (job) => ({ ...job, status: aggregateStatus(job) }));
  void runJob(jobId);

  if (autoChains.has(jobId)) {
    scheduleChain(jobId);
    return;
  }
  autoChains.set(jobId, { enabled: false, timer: null });
  void (async () => {
    let allowed = false;
    try {
      const result = await navigator.permissions.query({
        name: 'multiple-downloads' as PermissionName,
      });
      allowed = result.state === 'granted';
    } catch {
      allowed = false;
    }
    const chain = autoChains.get(jobId);
    if (!chain) return;
    chain.enabled = allowed;
    emit({ jobs: [...state.jobs] });
    if (allowed) scheduleChain(jobId);
  })();
}

// Restore a previously granted folder so the picker is not shown every session.
if (supportsFolderMode()) {
  void (async () => {
    const restoreId = folderSelectionId;
    const stored = await idbGet<FileSystemDirectoryHandle>(ROOT_KEY);
    if (!stored || restoreId !== folderSelectionId) return;
    const permission = await permissionState(stored);
    if (restoreId !== folderSelectionId) return;
    // A fresh pick already won; never replace it with the stored handle.
    if (rootHandle) return;
    if (permission === 'granted') {
      rootHandle = stored;
      emitFolder(stored.name, true, null);
    } else {
      // Keep the chosen folder; permission is requested inside the next click.
      pendingHandle = stored;
      emitFolder(stored.name, false, null);
    }
  })();
}
