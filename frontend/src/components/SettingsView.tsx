import React from 'react';
import { Sun, Moon, FolderOpen, Smartphone, ShieldCheck, Film, Check } from 'lucide-react';
import { useTheme } from '../context/ThemeContext';
import { useToast } from '../context/ToastContext';
import { InstallAppButton } from './InstallAppButton';
import { chooseDownloadFolder, useDeviceDownloads, useDownloadsFolder } from '../utils/deviceDownloads';

export const SettingsView: React.FC = () => {
  const { theme, setTheme } = useTheme();
  const { addToast } = useToast();
  const { folder } = useDeviceDownloads();

  const handleChooseFolder = async () => {
    const ok = await chooseDownloadFolder();
    addToast(
      ok ? 'Download folder updated.' : 'No folder was selected.',
      ok ? 'success' : 'info',
      ok ? 'Folder Ready' : 'Folder Selection'
    );
  };

  return (
    <div className="space-y-8 max-w-4xl mx-auto pb-12">
      {/* Header */}
      <div className="ml-aurora ml-glass ml-spring-in rounded-[1.75rem] px-5 sm:px-7 py-6 sm:py-8 shadow-card">
        <h1 className="ml-large-title text-slate-900 dark:text-white font-display">
          Settings
        </h1>
        <p className="text-sm text-slate-500 dark:text-slate-400 mt-2 max-w-2xl">
          Appearance, where downloads go, and app details — all stored on this device.
        </p>
      </div>

      {/* Champagne section divider */}
      <div className="ml-rule" />

      {/* 1. Appearance / Theme Selection */}
      <section className="ml-glass ml-spring-in rounded-[1.5rem] border border-slate-200/70 dark:border-white/[0.07] p-6 shadow-card space-y-6">
        <div className="flex items-center gap-3">
          <div className="ml-icon-tile ml-platinum p-2.5 rounded-xl">
            <Sun className="w-5 h-5 dark:hidden" />
            <Moon className="w-5 h-5 hidden dark:block" />
          </div>
          <div>
            <h2 className="text-base font-bold text-slate-900 dark:text-white">
              Appearance
            </h2>
            <p className="text-xs text-slate-500 dark:text-slate-400">
              Select your interface theme. Your choice is automatically saved on this device.
            </p>
          </div>
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-2 gap-4 pt-2">
          {/* Light Theme Card */}
          <button
            type="button"
            onClick={() => setTheme('light')}
            className={`ml-press relative flex items-center justify-between p-4 rounded-xl border transition-all text-left ${
              theme === 'light'
                ? 'ml-tile-active'
                : 'ml-platinum-surface text-slate-700 dark:text-slate-300'
            }`}
          >
            <div className="flex items-center gap-3.5">
              <div className="w-10 h-10 rounded-xl bg-white border border-slate-200 flex items-center justify-center text-amber-500 shadow-sm">
                <Sun className="w-5 h-5" />
              </div>
              <div>
                <p className={`font-bold text-sm ${theme === 'light' ? 'text-slate-900' : 'text-slate-900 dark:text-white'}`}>Light Mode</p>
                <p className={`text-xs ${theme === 'light' ? 'text-slate-700' : 'text-slate-500 dark:text-slate-400'}`}>Clean, crisp & high-contrast</p>
              </div>
            </div>
            {theme === 'light' && (
              <div className="ml-gold h-6 w-6 flex shrink-0 items-center justify-center rounded-full">
                <Check className="w-4 h-4 stroke-[3]" />
              </div>
            )}
          </button>

          {/* Dark Theme Card */}
          <button
            type="button"
            onClick={() => setTheme('dark')}
            className={`ml-press relative flex items-center justify-between p-4 rounded-xl border transition-all text-left ${
              theme === 'dark'
                ? 'ml-tile-active'
                : 'ml-platinum-surface text-slate-700 dark:text-slate-300'
            }`}
          >
            <div className="flex items-center gap-3.5">
              <div className="w-10 h-10 rounded-xl bg-black border border-neutral-700 flex items-center justify-center shadow-sm ml-platinum">
                <Moon className="w-5 h-5" />
              </div>
              <div>
                <p className="font-bold text-sm text-slate-900 dark:text-white">Dark Mode</p>
                <p className={`text-xs ${theme === 'dark' ? 'text-slate-800 dark:text-slate-300' : 'text-slate-500 dark:text-slate-400'}`}>Cinematic, immersive for low light</p>
              </div>
            </div>
            {theme === 'dark' && (
              <div className="ml-gold h-6 w-6 flex shrink-0 items-center justify-center rounded-full">
                <Check className="w-4 h-4 stroke-[3]" />
              </div>
            )}
          </button>
        </div>
      </section>

      {/* 2. Downloads on this device */}
      <section className="ml-glass ml-spring-in rounded-[1.5rem] border border-slate-200/70 dark:border-white/[0.07] p-6 shadow-card space-y-6">
        <div className="flex items-center gap-3">
          <div className="ml-icon-tile ml-platinum p-2.5 rounded-xl">
            {folder.supported ? <FolderOpen className="w-5 h-5" /> : <Smartphone className="w-5 h-5" />}
          </div>
          <div>
            <h2 className="text-base font-bold text-slate-900 dark:text-white">
              Downloads on this device
            </h2>
            <p className="text-xs text-slate-500 dark:text-slate-400">
              Movies are written straight to your device Downloads folder, one after the other — nothing is stored on the server.
            </p>
          </div>
        </div>

        <div className="space-y-4 text-sm divide-y divide-slate-100 dark:divide-slate-800">
          <div className="flex items-center justify-between gap-3 pt-3 first:pt-0">
            <div>
              <p className="font-semibold text-slate-800 dark:text-slate-200">Download destination</p>
              <p className="text-xs text-slate-500 dark:text-slate-400">
                {folder.optedIn
                  ? 'Automatic: MovieLoad creates MovieLoad / Title / Season 01 inside your chosen folder'
                  : 'Browser-managed downloads: each file needs a Save tap'}
              </p>
            </div>
            <code className="text-xs px-2.5 py-1 rounded-lg bg-slate-100 dark:bg-slate-800 text-slate-700 dark:text-slate-300 font-mono shrink-0">
              {folder.optedIn ? folder.name || 'Not chosen yet' : 'Downloads folder'}
            </code>
          </div>

          {folder.supported && (
            <div className="flex items-center justify-between gap-3 pt-3">
              <div>
                <p className="font-semibold text-slate-800 dark:text-slate-200">Automatic folder saving</p>
                <p className="text-xs text-slate-500 dark:text-slate-400">
                  Recommended. Choose your Downloads folder once; movies then save automatically in order.
                </p>
              </div>
              {folder.optedIn ? (
                <div className="flex items-center gap-2 shrink-0">
                  <button
                    type="button"
                    onClick={() => void handleChooseFolder()}
                    className="ml-platinum-surface rounded-lg px-2.5 py-1 text-xs font-bold text-slate-700 transition-colors hover:text-slate-950 dark:text-slate-200 dark:hover:text-white"
                  >
                    {folder.name ? 'Change' : 'Choose'}
                  </button>
                  <button
                    type="button"
                    onClick={useDownloadsFolder}
                    className="px-2.5 py-1 rounded-lg text-xs font-bold bg-slate-100 dark:bg-white/[0.06] text-slate-600 dark:text-slate-300 hover:bg-slate-200 dark:hover:bg-white/[0.1] transition-colors"
                  >
                    Use browser saves
                  </button>
                </div>
              ) : (
                <button
                  type="button"
                  onClick={() => void handleChooseFolder()}
                  className="ml-platinum-surface shrink-0 rounded-lg px-2.5 py-1 text-xs font-bold text-slate-700 transition-colors hover:text-slate-950 dark:text-slate-200 dark:hover:text-white"
                >
                  Choose folder
                </button>
              )}
            </div>
          )}

          {folder.error && (
            <p className="pt-3 text-xs font-medium text-rose-600 dark:text-rose-400">
              {folder.error}
            </p>
          )}

          <div className="flex items-center justify-between pt-3">
            <div>
              <p className="font-semibold text-slate-800 dark:text-slate-200">File formats</p>
              <p className="text-xs text-slate-500 dark:text-slate-400">
                Set by the source; folder downloads resume with byte ranges after a pause
              </p>
            </div>
            <span className="text-xs font-bold text-slate-600 dark:text-slate-400">
              MP4, MKV, WebM, AVI, MOV
            </span>
          </div>

          <div className="flex items-center justify-between pt-3">
            <div>
              <p className="font-semibold text-slate-800 dark:text-slate-200">Media validation</p>
              <p className="text-xs text-slate-500 dark:text-slate-400">
                Source probe and browser magic-byte check reject pages disguised as video
              </p>
            </div>
            <span className="inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-xs font-semibold bg-emerald-100 dark:bg-emerald-950/50 text-emerald-700 dark:text-emerald-400">
              <ShieldCheck className="w-3.5 h-3.5" />
              Active
            </span>
          </div>
        </div>
      </section>

      {/* 3. About & Platform */}
      <section className="ml-glass ml-spring-in rounded-[1.5rem] border border-slate-200/70 dark:border-white/[0.07] p-6 shadow-card space-y-4">
        <div className="flex items-center gap-3">
          <div className="ml-icon-tile ml-platinum p-2.5 rounded-xl">
            <Film className="w-5 h-5" />
          </div>
          <div>
            <h2 className="text-base font-bold text-slate-900 dark:text-white">
              About MovieLoad
            </h2>
            <p className="text-xs text-slate-500 dark:text-slate-400">
              Discover, verify, and download movies straight to your device.
            </p>
          </div>
        </div>

        <div className="ml-row p-4 rounded-xl space-y-2">
          <div className="flex items-center justify-between text-xs">
            <span className="text-slate-500 dark:text-slate-400">Platform Version</span>
            <span className="font-bold text-slate-800 dark:text-slate-200">MovieLoad 2.0</span>
          </div>
          <div className="flex items-center justify-between text-xs">
            <span className="text-slate-500 dark:text-slate-400">Catalog Coverage</span>
            <span className="ml-platinum font-bold">19 catalogues</span>
          </div>
          <div className="flex items-center justify-between text-xs">
            <span className="text-slate-500 dark:text-slate-400">Playback</span>
            <span className="font-bold text-slate-800 dark:text-slate-200">Online: HTTP 206 · Saved: device player</span>
          </div>
        </div>

        <div className="pt-1">
          <InstallAppButton />
        </div>
      </section>
    </div>
  );
};
