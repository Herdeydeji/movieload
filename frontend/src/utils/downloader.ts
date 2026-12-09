/**
 * Browser download helper utility.
 * Triggers sequential download of multiple files with staggered timing to avoid
 * browser pop-up blocking and allow smooth device storage saving on mobile and desktop.
 */
export async function downloadSequentially(
  files: Array<{ url: string; filename: string }>,
  onProgress?: (completed: number, total: number) => void
): Promise<void> {
  if (!files || files.length === 0) return;

  for (let i = 0; i < files.length; i++) {
    const file = files[i];
    try {
      const a = document.createElement('a');
      a.href = file.url;
      a.download = file.filename || '';
      a.target = '_blank';
      a.rel = 'noopener noreferrer';
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
    } catch (err) {
      console.error(`Failed to trigger download for ${file.filename}:`, err);
    }

    if (onProgress) {
      onProgress(i + 1, files.length);
    }

    // Wait 650ms between file downloads so mobile/desktop browsers don't block subsequent downloads
    if (i < files.length - 1) {
      await new Promise((resolve) => setTimeout(resolve, 650));
    }
  }
}
