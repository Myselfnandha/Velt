import React, { useEffect, useRef, useState } from 'react';
import { useApp } from '@/context/AppContext';
import type { UploadTask } from '@/types';
import { api } from '@/services/api';
import { formatBytes, formatETA, formatSpeed, getFileCategory } from '@/lib/formatters';
import { ChatPickerModal } from '@/components/ChatPickerModal';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Progress } from '@/components/ui/progress';
import { Badge } from '@/components/ui/badge';
import { InlineSelect } from '@/components/ui/inline-select';
import { Switch } from '@/components/ui/switch';
import {
  AlertTriangle,
  BellOff,
  CheckCircle2,
  FileArchive,
  FileText,
  FileVideo,
  FolderUp,
  Gauge,
  Image as ImageIcon,
  Layers,
  MessageSquare,
  Music,
  Pause,
  Play,
  RotateCcw,
  Trash2,
  Upload,
  UploadCloud,
  X,
} from 'lucide-react';

const UPLOAD_OPTIONS_STORAGE_KEY = 'tg_upload_options';

interface PersistedUploadOptions {
  sendAsDefault?: 'auto' | 'document' | 'media';
  caption?: string;
  silentSend?: boolean;
  maxConcurrency?: number;
  speedLimit?: number;
}

const loadUploadOptions = (): PersistedUploadOptions => {
  try {
    const raw = localStorage.getItem(UPLOAD_OPTIONS_STORAGE_KEY);
    if (!raw) return {};
    const parsed = JSON.parse(raw);
    return parsed && typeof parsed === 'object' ? parsed : {};
  } catch {
    return {};
  }
};

export const UploaderView: React.FC<{ isDocked?: boolean }> = ({ isDocked = false }) => {
  const { selectedChat, setSelectedChat, uploadQueue, setUploadQueue, addToast, authStatus, v3User } = useApp();
  const [initialOptions] = useState<PersistedUploadOptions>(loadUploadOptions);
  const [isChatPickerOpen, setChatPickerOpen] = useState(false);
  const [silentSend, setSilentSend] = useState(Boolean(initialOptions.silentSend));
  const [caption, setCaption] = useState(initialOptions.caption || '');
  const [speedLimit, setSpeedLimit] = useState(Number(initialOptions.speedLimit) || 0);
  const [maxConcurrency, setMaxConcurrency] = useState<number>(() => {
    const n = Number(initialOptions.maxConcurrency);
    return Number.isFinite(n) && n >= 1 && n <= 3 ? n : 1;
  });
  const maxConcurrencyRef = useRef<number>(maxConcurrency);
  const [isDragging, setIsDragging] = useState(false);
  const [sendAsDefault, setSendAsDefault] = useState<'auto' | 'document' | 'media'>(
    initialOptions.sendAsDefault === 'document' || initialOptions.sendAsDefault === 'media'
      ? initialOptions.sendAsDefault
      : 'auto'
  );
  const [rejectedFiles, setRejectedFiles] = useState<Array<{ name: string; reason: string }>>([]);

  const fileInputRef = useRef<HTMLInputElement>(null);
  const folderInputRef = useRef<HTMLInputElement>(null);
  const activeXhrsRef = useRef<Map<string, XMLHttpRequest>>(new Map());
  const uploadQueueRef = useRef<UploadTask[]>(uploadQueue);
  const blobUrlsRef = useRef<Set<string>>(new Set());
  const retryTimersRef = useRef<Set<ReturnType<typeof setTimeout>>>(new Set());
  const mountedRef = useRef(true);
  const [busyTaskIds, setBusyTaskIds] = useState<Set<string>>(new Set());

  const revokePreviewUrl = (url?: string | null) => {
    if (!url) return;
    try {
      URL.revokeObjectURL(url);
    } catch (err) {
      console.debug('Preview URL revoke notice:', err);
    }
    blobUrlsRef.current.delete(url);
  };

  const setTaskBusy = (taskId: string, busy: boolean) => {
    if (!mountedRef.current) return;
    setBusyTaskIds((prev) => {
      const next = new Set(prev);
      if (busy) next.add(taskId);
      else next.delete(taskId);
      return next;
    });
  };

  const updateTaskQueue = (taskId: string, patch: Partial<UploadTask>) => {
    uploadQueueRef.current = uploadQueueRef.current.map((t) =>
      t.id === taskId ? { ...t, ...patch } : t
    );
    if (mountedRef.current) {
      setUploadQueue((prev) => prev.map((t) => (t.id === taskId ? { ...t, ...patch } : t)));
    }
  };

  const processNextUploadRef = useRef<(queue: UploadTask[]) => Promise<void>>(async () => { });

  const scheduleProcessNext = () => {
    const timer = setTimeout(() => {
      retryTimersRef.current.delete(timer);
      if (mountedRef.current) {
        void processNextUploadRef.current(uploadQueueRef.current);
      }
    }, 50);
    retryTimersRef.current.add(timer);
  };

  const isHaltedStatus = (status?: string) => status === 'paused' || status === 'cancelled';

  const isTaskHalted = (task: UploadTask) => {
    const latest = uploadQueueRef.current.find((u) => u.id === task.id);
    return isHaltedStatus(task.status) || isHaltedStatus(latest?.status);
  };

  useEffect(() => {
    uploadQueueRef.current = uploadQueue;
  }, [uploadQueue]);

  useEffect(() => {
    try {
      localStorage.setItem(
        UPLOAD_OPTIONS_STORAGE_KEY,
        JSON.stringify({
          sendAsDefault,
          caption,
          silentSend,
          maxConcurrency,
          speedLimit,
        })
      );
    } catch (err) {
      console.debug('Storage write unavailable for upload options:', err);
    }
  }, [sendAsDefault, caption, silentSend, maxConcurrency, speedLimit]);

  useEffect(() => {
    mountedRef.current = true;
    const xhrs = activeXhrsRef.current;
    const timers = retryTimersRef.current;
    const blobs = blobUrlsRef.current;
    return () => {
      mountedRef.current = false;
      const abortedIds = new Set(xhrs.keys());
      xhrs.forEach((xhr) => {
        try {
          xhr.abort();
        } catch (err) {
          console.debug('Upload XHR abort notice:', err);
        }
      });
      xhrs.clear();
      if (abortedIds.size > 0) {
        setUploadQueue((prev) =>
          prev.map((t) =>
            abortedIds.has(t.id) && !t.transferredToServer
              ? { ...t, status: 'queued', isTransferring: false, speed: 0, eta: 0 }
              : t
          )
        );
      }
      timers.forEach((timer) => clearTimeout(timer));
      timers.clear();
      blobs.forEach((url) => {
        try {
          URL.revokeObjectURL(url);
        } catch (err) {
          console.debug('Preview blob revoke notice:', err);
        }
      });
      blobs.clear();
    };
  }, [setUploadQueue]);

  const formatCaptionTemplate = (template: string, filename: string, index: number): string => {
    if (!template) return '';
    const dateStr = new Date().toISOString().slice(0, 10);
    return template
      .replace(/\{filename\}/gi, filename)
      .replace(/\{index\}/gi, String(index))
      .replace(/\{date\}/gi, dateStr);
  };

  const collectDroppedFiles = async (dataTransfer: DataTransfer): Promise<File[]> => {
    const items = dataTransfer.items ? Array.from(dataTransfer.items) : [];
    const entries = items
      .map((item) => {
        const withEntry = item as DataTransferItem & { webkitGetAsEntry?: () => FileSystemEntry | null };
        return typeof withEntry.webkitGetAsEntry === 'function' ? withEntry.webkitGetAsEntry() : null;
      })
      .filter((entry): entry is FileSystemEntry => entry !== null);

    if (entries.length === 0) {
      return dataTransfer.files ? Array.from(dataTransfer.files) : [];
    }

    const readEntryFiles = async (entry: FileSystemEntry): Promise<File[]> => {
      if (entry.isFile) {
        const fileEntry = entry as FileSystemFileEntry;
        return new Promise<File[]>((resolve) => {
          fileEntry.file(
            (file) => resolve([file]),
            () => resolve([])
          );
        });
      }
      if (entry.isDirectory) {
        const dirEntry = entry as FileSystemDirectoryEntry;
        const reader = dirEntry.createReader();
        const allChildEntries: FileSystemEntry[] = [];
        const readBatch = (): Promise<FileSystemEntry[]> =>
          new Promise((resolve) => {
            reader.readEntries(
              (batch) => resolve(batch),
              () => resolve([])
            );
          });

        while (true) {
          const batch = await readBatch();
          if (batch.length === 0) break;
          allChildEntries.push(...batch);
        }

        const nested = await Promise.all(allChildEntries.map((child) => readEntryFiles(child)));
        return nested.flat();
      }
      return [];
    };

    const collected = await Promise.all(entries.map((entry) => readEntryFiles(entry)));
    return collected.flat();
  };

  const isPremiumAccount = Boolean(authStatus?.user?.is_premium);
  const splitThresholdBytes = isPremiumAccount ? 4 * 1024 * 1024 * 1024 : 2 * 1024 * 1024 * 1024;
  const splitPartSizeBytes = isPremiumAccount ? 3.95 * 1024 * 1024 * 1024 : 1.95 * 1024 * 1024 * 1024;
  const splitPartLabel = isPremiumAccount ? '~3.95 GB' : '~1.95 GB';

  const accountDisplayName = (() => {
    const u = authStatus?.user;
    if (u) {
      const fullName = [u.first_name, u.last_name].filter(Boolean).join(' ').trim() || u.name;
      if (fullName && u.username) return `${fullName} (@${u.username})`;
      if (fullName) return fullName;
      if (u.username) return `@${u.username}`;
      if (u.phone) return u.phone;
    }
    if (v3User?.username) return v3User.username;
    return 'Default Session';
  })();

  const handleFilesAdded = async (files: FileList | File[]) => {
    const rawFiles = Array.from(files);
    if (rawFiles.length === 0) return;

    const rejected: Array<{ name: string; reason: string }> = [];
    const validFiles: File[] = [];
    const seenInBatch = new Set<string>();

    const existingActiveKeys = new Set(
      uploadQueueRef.current
        .filter((t) => t.status !== 'completed' && t.status !== 'cancelled' && t.status !== 'canceled')
        .map((t) => `${t.filename}::${t.fileSize}::${String(t.chatId)}`)
    );

    for (const file of rawFiles) {
      const displayName = (file as File & { webkitRelativePath?: string }).webkitRelativePath || file.name || 'Unnamed file';
      if (file.size <= 0) {
        rejected.push({ name: displayName, reason: 'Empty (0 B) or unreadable directory item' });
        continue;
      }

      const dupKey = `${file.name}::${file.size}::${String(selectedChat.id)}`;
      if (existingActiveKeys.has(dupKey) || seenInBatch.has(dupKey)) {
        rejected.push({ name: displayName, reason: 'Already queued for this destination' });
        continue;
      }

      try {
        await file.slice(0, 1).arrayBuffer();
      } catch {
        rejected.push({ name: displayName, reason: 'File is unreadable or permission denied' });
        continue;
      }

      seenInBatch.add(dupKey);
      validFiles.push(file);
    }

    if (rejected.length > 0) {
      setRejectedFiles((prev) => [...rejected, ...prev].slice(0, 12));
      addToast({
        type: 'warning',
        title: `${rejected.length} File(s) Skipped`,
        message: rejected
          .slice(0, 2)
          .map((r) => `${r.name}: ${r.reason}`)
          .join(' • '),
      });
    }

    if (validFiles.length === 0) return;

    const startIndex = uploadQueueRef.current.length;
    const newTasks: UploadTask[] = validFiles.map((file, idx) => {
      const id = 'task_' + Math.random().toString(36).substring(2, 9) + '_' + Date.now();
      const needsSplit = file.size > splitThresholdBytes;
      const cat = getFileCategory(file.name);
      const relPath = (file as File & { webkitRelativePath?: string }).webkitRelativePath || undefined;
      let previewUrl: string | null = null;

      if (cat === 'photo' || cat === 'video') {
        try {
          previewUrl = URL.createObjectURL(file);
          blobUrlsRef.current.add(previewUrl);
        } catch (err) {
          console.debug('Media preview generation skipped:', err);
        }
      }

      return {
        id,
        file,
        filename: file.name,
        customFilename: file.name,
        relativePath: relPath,
        fileSize: file.size,
        chatId: selectedChat.id,
        chatName: selectedChat.name,
        caption: formatCaptionTemplate(caption, file.name, startIndex + idx + 1),
        silent: silentSend,
        sendAs: sendAsDefault,
        category: cat,
        previewUrl,
        status: 'queued',
        progress: 0,
        partProgress: 0,
        uploadedBytes: 0,
        speed: 0,
        eta: 0,
        currentPart: 1,
        totalParts: needsSplit ? Math.ceil(file.size / splitPartSizeBytes) : 1,
        transferredToServer: false,
        isTransferring: false,
      };
    });

    uploadQueueRef.current = [...uploadQueueRef.current, ...newTasks];
    setUploadQueue((prev) => [...prev, ...newTasks]);
    addToast({
      type: 'info',
      title: 'Files Queued',
      message: `Added ${newTasks.length} file(s) to the upload queue.`,
    });

    scheduleProcessNext();
  };

  const handleFilesAddedRef = useRef(handleFilesAdded);
  useEffect(() => {
    handleFilesAddedRef.current = handleFilesAdded;
  });

  // Listen for clipboard file paste (Ctrl+V)
  useEffect(() => {
    const handlePaste = (e: ClipboardEvent) => {
      const items = e.clipboardData?.items;
      if (!items) return;
      const files: File[] = [];
      for (let i = 0; i < items.length; i++) {
        if (items[i].kind === 'file') {
          const file = items[i].getAsFile();
          if (file) files.push(file);
        }
      }
      if (files.length > 0) {
        void handleFilesAddedRef.current(files);
        addToast({
          type: 'info',
          title: 'Pasted from Clipboard',
          message: `Checking ${files.length} file(s) from clipboard...`,
        });
      }
    };
    window.addEventListener('paste', handlePaste);
    return () => window.removeEventListener('paste', handlePaste);
  }, [addToast]);

  const applyXhrAuthHeaders = (xhr: XMLHttpRequest) => {
    xhr.withCredentials = true;
    const token = api.getStoredToken();
    if (token) {
      xhr.setRequestHeader('Authorization', `Bearer ${token}`);
      xhr.setRequestHeader('X-API-Key', token);
    }
  };

  const runSingleUpload = async (task: UploadTask) => {
    const latestTask = uploadQueueRef.current.find((t) => t.id === task.id) || task;
    if (!latestTask.file) {
      updateTaskQueue(task.id, { isTransferring: false });
      return;
    }
    const totalSize = latestTask.file.size;
    const CHUNK_SIZE = 25 * 1024 * 1024;

    try {
      if (totalSize > CHUNK_SIZE) {
        await uploadInChunks(latestTask, CHUNK_SIZE);
      } else {
        await uploadDirect(latestTask);
      }
    } finally {
      updateTaskQueue(task.id, { isTransferring: false });
      scheduleProcessNext();
    }
  };

  const isActiveStatus = (status: UploadTask['status']) =>
    ['queued', 'scheduled', 'preparing', 'buffering', 'streaming', 'splitting', 'uploading', 'retrying'].includes(status);

  const isTerminalFinishedStatus = (status: UploadTask['status']) =>
    status === 'completed' || status === 'cancelled' || status === 'canceled';

  const processNextUpload = async (queue: UploadTask[]) => {
    const activeCount = queue.filter(
      (t) =>
        t.isTransferring ||
        (Boolean(t.transferredToServer) &&
          ['queued', 'preparing', 'buffering', 'streaming', 'splitting', 'uploading', 'retrying'].includes(t.status))
    ).length;
    const availableSlots = Math.max(0, maxConcurrencyRef.current - activeCount);
    if (availableSlots === 0) return;

    const candidates = queue
      .filter(
        (t) =>
          (t.status === 'queued' || t.status === 'preparing' || t.status === 'streaming') &&
          !t.transferredToServer &&
          !t.isTransferring &&
          Boolean(t.file)
      )
      .slice(0, availableSlots);

    if (candidates.length === 0) return;

    const candidateIds = new Set(candidates.map((c) => c.id));
    uploadQueueRef.current = uploadQueueRef.current.map((t) =>
      candidateIds.has(t.id) ? { ...t, isTransferring: true, status: 'preparing', statusReason: null } : t
    );
    if (mountedRef.current) {
      setUploadQueue((prev) =>
        prev.map((t) =>
          candidateIds.has(t.id) ? { ...t, isTransferring: true, status: 'preparing', statusReason: null } : t
        )
      );
    }

    candidates.forEach((candidate) => {
      void runSingleUpload(candidate);
    });
  };

  useEffect(() => {
    processNextUploadRef.current = processNextUpload;
  });

  const uploadDirect = async (task: UploadTask) => {
    const formData = new FormData();
    if (task.file) {
      formData.append('file', task.file);
    }
    formData.append('upload_id', task.id);
    formData.append('chat_id', String(task.chatId));
    if (task.chatName) formData.append('chat_name', task.chatName);
    if (task.customFilename) formData.append('filename', task.customFilename);
    if (task.caption) formData.append('caption', task.caption);
    formData.append('silent', (task.silent ?? silentSend) ? 'true' : 'false');
    if (task.sendAs && task.sendAs !== 'auto') formData.append('send_as', task.sendAs);

    try {
      await new Promise<void>((resolve, reject) => {
        const xhr = new XMLHttpRequest();
        activeXhrsRef.current.set(task.id, xhr);

        let lastTime = performance.now();
        let lastLoaded = 0;

        xhr.upload.onprogress = (e) => {
          if (e.lengthComputable && mountedRef.current) {
            const now = performance.now();
            const elapsed = (now - lastTime) / 1000;
            const pct = Math.round(Math.min(99.0, (e.loaded / e.total) * 100) * 10) / 10;

            const patch: Partial<UploadTask> = {
              progress: pct,
              uploadedBytes: e.loaded,
            };

            if (elapsed >= 0.25) {
              const delta = e.loaded - lastLoaded;
              const speed = delta / elapsed;
              patch.speed = speed;
              patch.eta = speed > 0 ? (e.total - e.loaded) / speed : 0;
              lastTime = now;
              lastLoaded = e.loaded;
            }
            updateTaskQueue(task.id, patch);
          }
        };

        xhr.onload = () => {
          activeXhrsRef.current.delete(task.id);
          if (xhr.status >= 200 && xhr.status < 300) {
            revokePreviewUrl(task.previewUrl);
            updateTaskQueue(task.id, {
              transferredToServer: true,
              status: 'uploading',
              progress: 0,
              uploadedBytes: 0,
              speed: 0,
              eta: 0,
              previewUrl: null,
            });
            resolve();
          } else {
            reject(new Error(`Server error ${xhr.status}`));
          }
        };

        xhr.onerror = () => {
          activeXhrsRef.current.delete(task.id);
          reject(new Error('Network error during upload'));
        };

        xhr.onabort = () => {
          activeXhrsRef.current.delete(task.id);
          reject(new Error('__ABORTED__'));
        };

        xhr.open('POST', '/api/upload', true);
        applyXhrAuthHeaders(xhr);
        xhr.send(formData);
      });
    } catch (err: any) {
      if (err?.message === '__ABORTED__' || isTaskHalted(task)) {
        updateTaskQueue(task.id, { isTransferring: false });
        return;
      }
      updateTaskQueue(task.id, { status: 'failed', error: err.message || 'Upload failed' });
    }
  };

  const uploadInChunks = async (task: UploadTask, chunkSize: number) => {
    const file = task.file;
    if (!file) return;

    const totalSize = file.size;
    const totalChunks = Math.ceil(totalSize / chunkSize);
    updateTaskQueue(task.id, { totalChunks });

    // Check server for existing chunks to resume chunk-based upload seamlessly
    let startChunk = task.uploadedChunkIndex || 0;
    try {
      const serverStatus = await api.getChunkUploadStatus(task.id, task.filename, chunkSize);
      if (serverStatus && serverStatus.exists && serverStatus.next_chunk_index > startChunk) {
        startChunk = serverStatus.next_chunk_index;
        updateTaskQueue(task.id, {
          uploadedChunkIndex: startChunk,
          uploadedBytes: serverStatus.received_bytes,
          progress: Math.min(99.0, Math.round(((startChunk * chunkSize) / totalSize) * 1000) / 10),
        });
      }
    } catch (statusErr) {
      console.debug('Could not query chunk status from server:', statusErr);
    }

    let lastTime = performance.now();
    let lastLoaded = startChunk * chunkSize;

    for (let chunkIdx = startChunk; chunkIdx < totalChunks; chunkIdx++) {
      if (!mountedRef.current || isTaskHalted(task)) {
        updateTaskQueue(task.id, { isTransferring: false });
        return;
      }

      const start = chunkIdx * chunkSize;
      const end = Math.min(totalSize, start + chunkSize);
      const chunkBlob = file.slice(start, end);

      const formData = new FormData();
      formData.append('file', chunkBlob, task.filename);
      formData.append('upload_id', task.id);
      formData.append('chunk_index', String(chunkIdx));
      formData.append('total_chunks', String(totalChunks));
      formData.append('offset', String(start));
      formData.append('total_size', String(totalSize));
      formData.append('filename', task.filename);

      try {
        await new Promise<void>((resolve, reject) => {
          const xhr = new XMLHttpRequest();
          activeXhrsRef.current.set(task.id, xhr);

          xhr.upload.onprogress = (e) => {
            if (e.lengthComputable && mountedRef.current) {
              const loaded = start + e.loaded;
              const now = performance.now();
              const elapsed = (now - lastTime) / 1000;
              const pct = Math.round(Math.min(99.0, (loaded / totalSize) * 100) * 10) / 10;

              const patch: Partial<UploadTask> = {
                progress: pct,
                uploadedBytes: loaded,
              };

              if (elapsed >= 0.25) {
                const delta = loaded - lastLoaded;
                const speed = delta / elapsed;
                patch.speed = speed;
                patch.eta = speed > 0 ? (totalSize - loaded) / speed : 0;
                lastTime = now;
                lastLoaded = loaded;
              }
              updateTaskQueue(task.id, patch);
            }
          };

          xhr.onload = () => {
            activeXhrsRef.current.delete(task.id);
            if (xhr.status >= 200 && xhr.status < 300) {
              updateTaskQueue(task.id, { uploadedChunkIndex: chunkIdx + 1 });
              resolve();
            } else {
              reject(new Error(`Chunk ${chunkIdx} failed with code ${xhr.status}`));
            }
          };

          xhr.onerror = () => {
            activeXhrsRef.current.delete(task.id);
            reject(new Error(`Network error on chunk ${chunkIdx}`));
          };

          xhr.onabort = () => {
            activeXhrsRef.current.delete(task.id);
            reject(new Error('__ABORTED__'));
          };

          xhr.open('POST', '/api/upload/chunk', true);
          applyXhrAuthHeaders(xhr);
          xhr.send(formData);
        });
      } catch (err: any) {
        if (err?.message === '__ABORTED__' || isTaskHalted(task)) {
          updateTaskQueue(task.id, { isTransferring: false });
          return;
        }
        updateTaskQueue(task.id, { status: 'failed', error: err.message });
        return;
      }
    }

    try {
      await api.completeChunkUpload({
        upload_id: task.id,
        filename: task.customFilename || task.filename,
        total_size: totalSize,
        chat_id: task.chatId,
        chat_name: task.chatName,
        caption: task.caption,
        silent: task.silent ?? silentSend,
        send_as: task.sendAs,
        auto_split: true,
      });

      revokePreviewUrl(task.previewUrl);
      updateTaskQueue(task.id, {
        transferredToServer: true,
        status: 'uploading',
        progress: 0,
        uploadedBytes: 0,
        speed: 0,
        eta: 0,
        previewUrl: null,
      });
    } catch (err: any) {
      updateTaskQueue(task.id, { status: 'failed', error: err.message });
    }
  };

  const handlePauseTask = async (taskId: string) => {
    if (busyTaskIds.has(taskId)) return;
    setTaskBusy(taskId, true);
    try {
      const xhr = activeXhrsRef.current.get(taskId);
      if (xhr) {
        xhr.abort();
        activeXhrsRef.current.delete(taskId);
      }
      try {
        await api.pauseTask(taskId);
      } catch (err: any) {
        if (err?.status !== 404) {
          addToast({
            type: 'warning',
            title: 'Pause Sync Warning',
            message: err?.message || 'Paused locally, but backend task pause synchronization failed.',
          });
        }
      }

      updateTaskQueue(taskId, { status: 'paused', isTransferring: false });
      addToast({
        type: 'info',
        title: 'Upload Paused',
        message: 'Upload transfer paused. You can resume from the last completed chunk anytime.',
      });
    } finally {
      setTaskBusy(taskId, false);
    }
  };

  const handleResumeTask = (task: UploadTask) => {
    if (!task.file && !task.transferredToServer) {
      addToast({
        type: 'warning',
        title: 'File Re-selection Required',
        message: 'Browser file handle was cleared on reload. Please re-add the file to resume.',
      });
      return;
    }
    if (task.transferredToServer) {
      updateTaskQueue(task.id, { status: 'queued', error: null, statusReason: null });
      void api.resumeTask(task.id).catch((err: any) => {
        if (err?.status !== 404) {
          addToast({
            type: 'warning',
            title: 'Resume Sync Warning',
            message: err?.message || 'Could not resume task on server.',
          });
        }
      });
      return;
    }
    updateTaskQueue(task.id, { status: 'queued', error: null, statusReason: null, isTransferring: false });
    addToast({
      type: 'info',
      title: 'Resuming Upload',
      message: `Resuming "${task.filename}" from chunk ${(task.uploadedChunkIndex || 0) + 1}...`,
    });
    scheduleProcessNext();
  };

  const handleCancelTask = async (taskId: string) => {
    if (busyTaskIds.has(taskId)) return;
    const existing = uploadQueueRef.current.find((t) => t.id === taskId);
    if (!existing) return;

    if (isTerminalFinishedStatus(existing.status) || existing.status === 'failed') {
      revokePreviewUrl(existing.previewUrl);
      if (existing.transferredToServer) {
        void api.deleteTask(taskId).catch(() => {});
      }
      const remaining = uploadQueueRef.current.filter((t) => t.id !== taskId);
      uploadQueueRef.current = remaining;
      setUploadQueue((prev) => prev.filter((t) => t.id !== taskId));
      return;
    }

    setTaskBusy(taskId, true);
    try {
      const xhr = activeXhrsRef.current.get(taskId);
      if (xhr) {
        xhr.abort();
        activeXhrsRef.current.delete(taskId);
      }
      revokePreviewUrl(existing.previewUrl);
      try {
        await api.cancelTask(taskId);
      } catch (err: any) {
        if (err?.status !== 404) {
          addToast({
            type: 'warning',
            title: 'Cancel Sync Warning',
            message: err?.message || 'Cancelled locally, but backend task cancellation failed.',
          });
        }
      }

      updateTaskQueue(taskId, { status: 'canceled', isTransferring: false, speed: 0, eta: 0, previewUrl: null });
    } finally {
      setTaskBusy(taskId, false);
    }
  };

  const handleRetryTask = (task: UploadTask) => {
    if (!task.file && !task.transferredToServer) {
      addToast({
        type: 'warning',
        title: 'File Re-selection Required',
        message: 'Original file handle is unavailable after reload. Please re-add the file to retry.',
      });
      return;
    }
    if (task.transferredToServer) {
      updateTaskQueue(task.id, { status: 'retrying', error: null, statusReason: 'Resuming from last confirmed offset...' });
      void api.retryTask(task.id).catch(() => {
        updateTaskQueue(task.id, { status: 'failed', error: 'Unable to retry server task.' });
      });
      return;
    }
    // Retain task.uploadedChunkIndex so chunk-based resume kicks in
    updateTaskQueue(task.id, { status: 'retrying', error: null, statusReason: 'Retrying from last confirmed chunk...' });
    setTimeout(() => {
      if (mountedRef.current) {
        updateTaskQueue(task.id, { status: 'queued' });
        scheduleProcessNext();
      }
    }, 150);
  };

  const isClearableStatus = (status: UploadTask['status']) =>
    isTerminalFinishedStatus(status) || status === 'failed';

  const handleClearCompleted = () => {
    const toClear = uploadQueueRef.current.filter((t) => isClearableStatus(t.status));
    if (toClear.length === 0) return;
    toClear.forEach((t) => {
      revokePreviewUrl(t.previewUrl);
      if (t.transferredToServer && t.status === 'failed') {
        void api.deleteTask(t.id).catch(() => {});
      }
    });
    void api.clearCompletedUploads().catch(() => {});
    const remaining = uploadQueueRef.current.filter((t) => !isClearableStatus(t.status));
    uploadQueueRef.current = remaining;
    setUploadQueue((prev) => prev.filter((t) => !isClearableStatus(t.status)));
  };

  const handleClearAll = async () => {
    const snapshot = uploadQueueRef.current;
    if (snapshot.length === 0) return;
    snapshot.forEach((t) => {
      const xhr = activeXhrsRef.current.get(t.id);
      if (xhr) {
        try {
          xhr.abort();
        } catch {}
        activeXhrsRef.current.delete(t.id);
      }
      revokePreviewUrl(t.previewUrl);
      if (t.transferredToServer && !isTerminalFinishedStatus(t.status)) {
        void api.cancelTask(t.id).catch(() => {});
      }
    });
    void api.cancelAllUploads().catch(() => {});
    void api.clearCompletedUploads().catch(() => {});
    uploadQueueRef.current = [];
    setUploadQueue([]);
  };

  const handlePauseAll = () => {
    const toPause = uploadQueueRef.current.filter((t) => isActiveStatus(t.status));
    if (toPause.length === 0) return;

    const pauseIds = new Set(toPause.map((t) => t.id));
    toPause.forEach((t) => {
      const xhr = activeXhrsRef.current.get(t.id);
      if (xhr) {
        xhr.abort();
        activeXhrsRef.current.delete(t.id);
      }
      if (t.isTransferring) {
        api.pauseTask(t.id).catch(() => { });
      }
    });

    uploadQueueRef.current = uploadQueueRef.current.map((t) =>
      pauseIds.has(t.id) ? { ...t, status: 'paused', isTransferring: false } : t
    );
    setUploadQueue((prev) =>
      prev.map((t) => (pauseIds.has(t.id) ? { ...t, status: 'paused', isTransferring: false } : t))
    );
    addToast({
      type: 'info',
      title: 'Paused All',
      message: `Paused ${toPause.length} active/queued upload(s).`,
    });
  };

  const handleResumeAll = () => {
    const pausedTasks = uploadQueueRef.current.filter((t) => t.status === 'paused');
    if (pausedTasks.length === 0) return;

    const pausedIds = new Set(pausedTasks.map((t) => t.id));
    uploadQueueRef.current = uploadQueueRef.current.map((t) =>
      pausedIds.has(t.id) ? { ...t, status: 'queued', error: null, isTransferring: false } : t
    );
    setUploadQueue((prev) =>
      prev.map((t) => (pausedIds.has(t.id) ? { ...t, status: 'queued', error: null, isTransferring: false } : t))
    );
    addToast({
      type: 'info',
      title: 'Resumed All',
      message: `Re-queued ${pausedTasks.length} paused upload(s).`,
    });
    scheduleProcessNext();
  };

  const handleRetryFailed = () => {
    const failedTasks = uploadQueueRef.current.filter(
      (t) => t.status === 'failed' && (Boolean(t.file) || Boolean(t.transferredToServer))
    );
    if (failedTasks.length === 0) return;

    const serverFailed = failedTasks.filter((t) => t.transferredToServer);
    if (serverFailed.length > 0) {
      void api.retryFailedUploads().catch(() => {});
    }

    const failedIds = new Set(failedTasks.map((t) => t.id));
    uploadQueueRef.current = uploadQueueRef.current.map((t) =>
      failedIds.has(t.id)
        ? { ...t, status: t.transferredToServer ? 'retrying' : 'queued', error: null, isTransferring: false }
        : t
    );
    setUploadQueue((prev) =>
      prev.map((t) =>
        failedIds.has(t.id)
          ? { ...t, status: t.transferredToServer ? 'retrying' : 'queued', error: null, isTransferring: false }
          : t
      )
    );
    addToast({
      type: 'info',
      title: 'Retrying Failed',
      message: `Re-queued ${failedTasks.length} failed upload(s).`,
    });
    scheduleProcessNext();
  };

  const handleConcurrencyChange = (value: number) => {
    const clamped = Math.max(1, Math.min(3, value));
    setMaxConcurrency(clamped);
    maxConcurrencyRef.current = clamped;
    void api.setConcurrency(clamped).catch(() => {});
    scheduleProcessNext();
  };

  const handleSpeedLimitChange = async (limit: number) => {
    setSpeedLimit(limit);
    try {
      await api.setSpeedLimit(limit);
      addToast({
        type: 'info',
        title: 'Speed Limit Set',
        message: limit === 0 ? 'Upload speed set to Unlimited.' : `Speed capped at ${limit} MB/s.`,
      });
    } catch (err: any) {
      addToast({ type: 'error', title: 'Error', message: err.message });
    }
  };

  const getCanonicalStatusInfo = (task: UploadTask) => {
    const isZeroBytes = task.fileSize === 0 && task.uploadedBytes === 0;
    if (isZeroBytes && !isTerminalFinishedStatus(task.status) && task.status !== 'failed' && task.status !== 'paused') {
      return {
        label: 'Preparing',
        badgeClass: 'bg-sky-500/15 text-sky-700 dark:text-sky-400 border-sky-500/30 animate-pulse',
        explanation: task.statusReason || 'Preparing file metadata and transfer...',
      };
    }

    switch (task.status) {
      case 'queued':
        return {
          label: 'Queued',
          badgeClass: 'bg-muted text-muted-foreground border-border',
          explanation: task.statusReason || 'Waiting for an available upload slot',
        };
      case 'scheduled':
        return {
          label: 'Scheduled',
          badgeClass: 'bg-indigo-500/15 text-indigo-700 dark:text-indigo-400 border-indigo-500/30',
          explanation: task.statusReason || null,
        };
      case 'preparing':
      case 'streaming':
      case 'splitting':
        return {
          label: 'Preparing',
          badgeClass: 'bg-sky-500/15 text-sky-700 dark:text-sky-400 border-sky-500/30 animate-pulse',
          explanation:
            task.status === 'splitting'
              ? `Splitting part ${task.currentPart}/${task.totalParts}`
              : task.uploadedChunkIndex
                ? `Transferring chunk ${task.uploadedChunkIndex}/${task.totalChunks || '?'}`
                : 'Transferring to upload engine',
        };
      case 'buffering':
        return {
          label: 'Buffering',
          badgeClass: 'bg-sky-500/15 text-sky-700 dark:text-sky-400 border-sky-500/30 animate-pulse',
          explanation: task.statusReason || 'Buffering stream in upload engine',
        };
      case 'uploading':
        return {
          label: 'Uploading',
          badgeClass: 'bg-sky-500/15 text-sky-700 dark:text-sky-400 border-sky-500/30 animate-pulse',
          explanation: task.totalParts > 1 ? `Part ${task.currentPart}/${task.totalParts}` : null,
        };
      case 'paused':
        return {
          label: 'Paused',
          badgeClass: 'bg-amber-500/15 text-amber-700 dark:text-amber-400 border-amber-500/30',
          explanation: task.statusReason || (task.uploadedChunkIndex ? `Chunk ${task.uploadedChunkIndex}` : null),
        };
      case 'retrying':
        return {
          label: 'Retrying',
          badgeClass: 'bg-amber-500/15 text-amber-700 dark:text-amber-400 border-amber-500/30 animate-pulse',
          explanation: task.statusReason || 'Retrying from last confirmed offset',
        };
      case 'completed':
        return {
          label: 'Completed',
          badgeClass: 'bg-emerald-500/15 text-emerald-700 dark:text-emerald-400 border-emerald-500/30',
          explanation: null,
        };
      case 'failed':
        return {
          label: 'Failed',
          badgeClass: 'bg-destructive/15 text-destructive border-destructive/30',
          explanation: null,
        };
      case 'cancelled':
      case 'canceled':
      default:
        return {
          label: 'Canceled',
          badgeClass: 'bg-muted text-muted-foreground border-border',
          explanation: null,
        };
    }
  };

  const queueSummaryText = (() => {
    if (uploadQueue.length === 0) return null;
    const counts: Record<string, number> = {};
    uploadQueue.forEach((t) => {
      const label = getCanonicalStatusInfo(t).label.toLowerCase();
      counts[label] = (counts[label] || 0) + 1;
    });
    const parts = Object.entries(counts).map(([k, v]) => `${v} ${k}`);
    return `${uploadQueue.length} ${uploadQueue.length === 1 ? 'upload' : 'uploads'} · ${parts.join(' · ')}`;
  })();

  const getCategoryIcon = (cat?: string) => {
    switch (cat) {
      case 'video':
        return <FileVideo className="w-4 h-4 text-sky-600 dark:text-sky-400" />;
      case 'audio':
        return <Music className="w-4 h-4 text-emerald-600 dark:text-emerald-400" />;
      case 'photo':
        return <ImageIcon className="w-4 h-4 text-violet-600 dark:text-violet-400" />;
      case 'archive':
        return <FileArchive className="w-4 h-4 text-amber-600 dark:text-amber-400" />;
      default:
        return <FileText className="w-4 h-4 text-muted-foreground" />;
    }
  };

  return (
    <div className={`w-full space-y-4 animate-in fade-in duration-300 ${isDocked ? 'p-1 sm:p-2' : 'px-4 sm:px-6 lg:px-8 xl:px-10 py-6'}`}>
      {/* Top Destination & Controls Bar */}
      <div className="flex flex-col sm:flex-row items-start sm:items-center justify-between gap-3 p-4 rounded-2xl border border-border/60 bg-card/85 shadow-sm">
        <div className="flex items-center gap-3 min-w-0">
          <div className="w-10 h-10 rounded-xl bg-primary/10 text-primary flex items-center justify-center shrink-0 shadow-inner">
            <UploadCloud className="w-5 h-5" />
          </div>
          <div className="min-w-0">
            <div className="text-xs text-muted-foreground flex items-center gap-1.5 flex-wrap">
              <span>Account: <strong className="text-foreground font-medium">{accountDisplayName}</strong></span>
              <span>•</span>
              <span>Destination (new uploads only)</span>
            </div>
            <div className="text-sm font-semibold text-foreground flex items-center gap-2 flex-wrap">
              <span className="truncate">{selectedChat.name}</span>
              {selectedChat.username && (
                <span className="text-xs font-normal text-muted-foreground truncate">(@{selectedChat.username})</span>
              )}
            </div>
          </div>
        </div>

        <div className="flex items-center gap-2 flex-wrap w-full sm:w-auto">
          <Button
            variant="outline"
            size="sm"
            onClick={() => setChatPickerOpen(true)}
            className="h-9 gap-1.5 cursor-pointer text-xs"
          >
            <MessageSquare className="w-4 h-4 text-primary" />
            <span>Change Target Chat</span>
          </Button>

          {/* Concurrency Selector */}
          <div className="flex items-center gap-1.5 px-3 h-9 rounded-lg border border-border bg-background text-xs">
            <Layers className="w-3.5 h-3.5 text-muted-foreground shrink-0" />
            <span className="text-muted-foreground">Concurrent:</span>
            <InlineSelect
              ariaLabel="Concurrent uploads"
              value={String(maxConcurrency)}
              onValueChange={(val) => handleConcurrencyChange(Number(val))}
              triggerClassName="font-semibold"
              options={[
                { value: '1', label: '1x' },
                { value: '2', label: '2x' },
                { value: '3', label: '3x' },
              ]}
            />
          </div>

          {/* Speed Limit Selector */}
          <div className="flex items-center gap-1.5 px-3 h-9 rounded-lg border border-border bg-background text-xs">
            <Gauge className="w-3.5 h-3.5 text-muted-foreground shrink-0" />
            <span className="text-muted-foreground">Limit:</span>
            <InlineSelect
              ariaLabel="Upload speed limit"
              value={String(speedLimit)}
              onValueChange={(val) => handleSpeedLimitChange(Number(val))}
              triggerClassName="font-semibold"
              options={[
                { value: '0', label: 'Unlimited' },
                { value: '2', label: '2 MB/s' },
                { value: '5', label: '5 MB/s' },
                { value: '10', label: '10 MB/s' },
                { value: '25', label: '25 MB/s' },
              ]}
            />
          </div>
        </div>
      </div>

      {/* Main 2-Column Responsive Workspace */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
        {/* Left Column: Dropzone & Metadata (5 Cols on lg, 4 on xl/2xl) */}
        <div className="lg:col-span-5 xl:col-span-4 2xl:col-span-4 space-y-4">
          <div
            onDragOver={(e) => {
              e.preventDefault();
              setIsDragging(true);
            }}
            onDragLeave={() => setIsDragging(false)}
            onDrop={(e) => {
              e.preventDefault();
              setIsDragging(false);
              void collectDroppedFiles(e.dataTransfer).then((droppedFiles) => {
                if (droppedFiles.length > 0) {
                  handleFilesAddedRef.current(droppedFiles);
                }
              });
            }}
            className={`relative p-8 rounded-2xl border-2 border-dashed transition-[border-color,background-color,transform] duration-200 text-center flex flex-col items-center justify-center gap-3 cursor-pointer ${isDragging
                ? 'border-primary bg-primary/5 scale-[1.01]'
                : 'border-border/80 hover:border-primary/50 bg-card/40 hover:bg-card/70'
              }`}
            onClick={() => fileInputRef.current?.click()}
          >
            <input
              type="file"
              ref={fileInputRef}
              multiple
              className="hidden"
              onChange={(e) => {
                if (e.target.files) void handleFilesAdded(e.target.files);
                e.target.value = '';
              }}
            />
            <input
              type="file"
              ref={folderInputRef}
              multiple
              // @ts-ignore
              webkitdirectory=""
              className="hidden"
              onChange={(e) => {
                if (e.target.files) void handleFilesAdded(e.target.files);
                e.target.value = '';
              }}
            />

            <div className="w-14 h-14 rounded-2xl bg-primary/10 text-primary flex items-center justify-center shadow-inner">
              <Upload className="w-7 h-7" />
            </div>

            <div>
              <p className="text-sm font-semibold text-foreground">Drag & drop files or folder</p>
              <p className="text-xs text-muted-foreground mt-0.5">
                or click to browse • Paste files with <kbd className="px-1 py-0.5 rounded bg-muted text-[10px] font-mono">Ctrl+V</kbd>
              </p>
            </div>

            <div className="flex items-center gap-2 mt-2">
              <Button
                type="button"
                variant="secondary"
                size="sm"
                onClick={(e) => {
                  e.stopPropagation();
                  fileInputRef.current?.click();
                }}
                className="h-8 text-xs cursor-pointer"
              >
                Select Files
              </Button>
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={(e) => {
                  e.stopPropagation();
                  folderInputRef.current?.click();
                }}
                className="h-8 text-xs gap-1.5 cursor-pointer"
              >
                <FolderUp className="w-3.5 h-3.5" />
                Upload Folder
              </Button>
            </div>

            <div className="text-[11px] text-muted-foreground/80 mt-2 flex items-center gap-1.5">
              <span className="w-1.5 h-1.5 rounded-full bg-emerald-500" />
              <span>Auto-splits files over {isPremiumAccount ? '4 GB' : '2 GB'} into {splitPartLabel} Telegram parts</span>
            </div>
          </div>

          {/* Upload Configuration Card */}
          <div className="p-4 rounded-2xl border border-border/60 bg-card/85 space-y-3.5">
            <div className="text-xs font-semibold text-foreground flex items-center gap-2">
              <BellOff className="w-4 h-4 text-muted-foreground" />
              <span>Transfer Options</span>
            </div>

            {/* Send As Selector */}
            <div className="space-y-1.5">
              <label className="text-[11px] text-muted-foreground">Send Format</label>
              <div className="flex flex-wrap gap-1.5">
                {(
                  [
                    { id: 'auto', label: 'Auto Detect' },
                    { id: 'document', label: 'As File' },
                    { id: 'media', label: 'Streaming' },
                  ] as const
                ).map((opt) => (
                  <button
                    key={opt.id}
                    type="button"
                    onClick={() => setSendAsDefault(opt.id)}
                    className={`flex-1 min-w-fit px-2 py-1.5 whitespace-nowrap rounded-lg text-[11px] sm:text-xs font-medium border text-center transition-colors cursor-pointer ${sendAsDefault === opt.id
                        ? 'border-primary bg-primary/10 text-primary font-semibold'
                        : 'border-border bg-accent/20 text-muted-foreground hover:text-foreground'
                      }`}
                  >
                    {opt.label}
                  </button>
                ))}
              </div>
            </div>

            {/* Default Caption Input */}
            <div className="space-y-1.5">
              <label className="text-[11px] text-muted-foreground">Optional Message / Caption</label>
              <Input
                placeholder="Optional upload caption (e.g. {filename} #{index})..."
                value={caption}
                onChange={(e) => setCaption(e.target.value)}
                className="h-8 text-xs"
              />
              <p className="text-[10px] text-muted-foreground">
                Tokens: <code className="px-1 py-0.5 rounded bg-muted font-mono">{'{filename}'}</code>,{' '}
                <code className="px-1 py-0.5 rounded bg-muted font-mono">{'{index}'}</code>,{' '}
                <code className="px-1 py-0.5 rounded bg-muted font-mono">{'{date}'}</code>
              </p>
            </div>

            {/* Silent Send Switch */}
            <div className="flex items-center justify-between pt-1">
              <div className="space-y-0.5">
                <div className="text-xs font-medium text-foreground">Silent Notification</div>
                <div className="text-[11px] text-muted-foreground">Upload without alert sound to chat members</div>
              </div>
              <Switch checked={silentSend} onCheckedChange={setSilentSend} />
            </div>
          </div>
        </div>

        {/* Right Column: Active Upload Queue (7 Cols on lg, 8 on xl/2xl) */}
        <div className="lg:col-span-7 xl:col-span-8 2xl:col-span-8 space-y-4">
          <div className="flex items-center justify-between gap-2 flex-wrap">
            <div className="flex flex-col gap-0.5">
              <div className="flex items-center gap-2">
                <h2 className="text-sm font-semibold text-foreground">Active Upload Queue</h2>
                <Badge variant="secondary" className="text-xs h-5 px-2">
                  {uploadQueue.length}
                </Badge>
              </div>
              {queueSummaryText && (
                <p className="text-[11px] text-muted-foreground">{queueSummaryText}</p>
              )}
            </div>

            {uploadQueue.length > 0 && (
              <div className="flex items-center gap-1.5 flex-wrap justify-end">
                <Button
                  variant="outline"
                  size="sm"
                  onClick={handlePauseAll}
                  disabled={!uploadQueue.some((t) => isActiveStatus(t.status))}
                  className="h-8 text-xs cursor-pointer gap-1"
                >
                  <Pause className="w-3 h-3" />
                  Pause All
                </Button>
                <Button
                  variant="outline"
                  size="sm"
                  onClick={handleResumeAll}
                  disabled={!uploadQueue.some((t) => t.status === 'paused')}
                  className="h-8 text-xs cursor-pointer gap-1"
                >
                  <Play className="w-3 h-3" />
                  Resume All
                </Button>
                <Button
                  variant="outline"
                  size="sm"
                  onClick={handleRetryFailed}
                  disabled={!uploadQueue.some((t) => t.status === 'failed')}
                  className="h-8 text-xs cursor-pointer gap-1"
                >
                  <RotateCcw className="w-3 h-3" />
                  Retry Failed
                </Button>
                <Button
                  variant="ghost"
                  size="sm"
                  onClick={handleClearCompleted}
                  disabled={!uploadQueue.some((t) => isClearableStatus(t.status))}
                  title="Removes completed, canceled, and failed rows from this list only (Telegram messages are kept)"
                  className="h-8 text-xs text-muted-foreground hover:text-foreground cursor-pointer"
                >
                  <Trash2 className="w-3.5 h-3.5 mr-1" />
                  Clear Finished
                </Button>
                <Button
                  variant="ghost"
                  size="sm"
                  onClick={() => void handleClearAll()}
                  disabled={uploadQueue.length === 0}
                  title="Cancel active uploads and clear the queue list"
                  className="h-8 text-xs text-muted-foreground hover:text-destructive cursor-pointer"
                >
                  <X className="w-3.5 h-3.5 mr-1" />
                  Clear All
                </Button>
              </div>
            )}
          </div>

          {rejectedFiles.length > 0 && (
            <div className="p-3 rounded-xl border border-amber-500/40 bg-amber-500/10 text-xs space-y-1.5">
              <div className="flex items-center justify-between gap-2">
                <div className="font-semibold text-amber-700 dark:text-amber-300 flex items-center gap-1.5">
                  <AlertTriangle className="w-3.5 h-3.5 shrink-0" />
                  <span>Skipped / Rejected Files ({rejectedFiles.length})</span>
                </div>
                <Button
                  variant="ghost"
                  size="sm"
                  onClick={() => setRejectedFiles([])}
                  className="h-6 px-2 text-[11px] cursor-pointer"
                >
                  Dismiss
                </Button>
              </div>
              <ul className="space-y-0.5 text-[11px] text-muted-foreground max-h-24 overflow-y-auto">
                {rejectedFiles.map((item, i) => (
                  <li key={`${item.name}-${i}`} className="truncate">
                    <span className="font-medium text-foreground">{item.name}</span> — {item.reason}
                  </li>
                ))}
              </ul>
            </div>
          )}

          {uploadQueue.length === 0 ? (
            <div className="p-16 text-center rounded-2xl border border-dashed border-border/80 bg-card/20 flex flex-col items-center justify-center gap-2">
              <div className="w-12 h-12 rounded-full bg-muted flex items-center justify-center text-muted-foreground mb-1">
                <Upload className="w-6 h-6 opacity-40" />
              </div>
              <p className="text-xs font-semibold text-muted-foreground">Queue is ready</p>
              <p className="text-[11px] text-muted-foreground/60 max-w-xs">
                Drag and drop files, select a folder, or paste from your clipboard (<kbd className="font-mono">Ctrl+V</kbd>).
              </p>
            </div>
          ) : (
            <div className="space-y-3">
              {uploadQueue.map((task) => {
                const isDone = task.status === 'completed';
                const isFailed = task.status === 'failed';
                const isPaused = task.status === 'paused';
                const isCanceled = task.status === 'cancelled' || task.status === 'canceled';
                const isActive = isActiveStatus(task.status);
                const statusInfo = getCanonicalStatusInfo(task);
                const canPause = isActive && !busyTaskIds.has(task.id);
                const canResume = isPaused && (Boolean(task.file) || Boolean(task.transferredToServer)) && !busyTaskIds.has(task.id);
                const canRetry = isFailed && (Boolean(task.file) || Boolean(task.transferredToServer)) && !busyTaskIds.has(task.id);
                const isZeroBytes = task.fileSize === 0 && task.uploadedBytes === 0;
                const hasMeasurableSpeed = isActive && task.speed > 0;
                const hasMeasurableEta = isActive && task.eta > 0;
                const computedPartProgress =
                  task.partProgress !== undefined
                    ? task.partProgress
                    : task.totalParts > 1 && task.fileSize > 0
                      ? Math.min(
                        100,
                        Math.max(
                          0,
                          ((task.uploadedBytes - (task.currentPart - 1) * splitPartSizeBytes) /
                            Math.min(splitPartSizeBytes, Math.max(1, task.fileSize - (task.currentPart - 1) * splitPartSizeBytes))) *
                          100
                        )
                      )
                      : undefined;

                return (
                  <div
                    key={task.id}
                    className="p-4 rounded-xl border border-border/70 bg-card/95 shadow-sm space-y-3 transition-colors hover:border-primary/40"
                  >
                    <div className="flex items-start justify-between gap-3">
                      {/* Thumbnail or File Type Icon */}
                      <div className="w-10 h-10 rounded-lg bg-accent/60 flex items-center justify-center shrink-0 overflow-hidden border border-border/40">
                        {task.previewUrl ? (
                          <img src={task.previewUrl} alt="" className="w-full h-full object-cover" />
                        ) : (
                          getCategoryIcon(task.category)
                        )}
                      </div>

                      <div className="min-w-0 flex-1">
                        <div
                          className="text-xs font-semibold text-foreground truncate"
                          title={task.relativePath || task.customFilename || task.filename}
                        >
                          {task.customFilename || task.filename}
                        </div>
                        <div className="text-[11px] text-muted-foreground mt-0.5 flex items-center gap-2 flex-wrap">
                          <span className="font-mono font-medium text-foreground/80">{formatBytes(task.fileSize)}</span>
                          <span>•</span>
                          <span className="truncate max-w-[180px]" title={`Destination: ${task.chatName}`}>
                            To: {task.chatName}
                          </span>
                          {task.sendAs && task.sendAs !== 'auto' && (
                            <Badge variant="outline" className="text-[10px] h-4 px-1.5">
                              {task.sendAs === 'document' ? 'As File' : 'Streaming'}
                            </Badge>
                          )}
                          {task.silent && (
                            <Badge variant="outline" className="text-[10px] h-4 px-1.5">
                              Silent
                            </Badge>
                          )}
                          {task.totalParts > 1 && (
                            <Badge variant="outline" className="text-[10px] h-4 px-1.5 bg-sky-500/15 text-sky-700 dark:text-sky-400 border-sky-500/30">
                              Part {task.currentPart}/{task.totalParts} ({splitPartLabel} split)
                            </Badge>
                          )}
                        </div>
                        {task.totalParts > 1 && !isDone && !isCanceled && (
                          <div className="text-[10px] text-muted-foreground mt-1">
                            Splits into {task.totalParts} sequential parts ({splitPartLabel} each) in Telegram.
                          </div>
                        )}
                      </div>

                      {/* Status Badges & Action Buttons */}
                      <div className="flex items-center gap-1.5 shrink-0 flex-wrap justify-end">
                        <Badge variant="outline" className={`text-[10px] gap-1 ${statusInfo.badgeClass}`}>
                          {isDone && <CheckCircle2 className="w-3 h-3" />}
                          {statusInfo.label}
                        </Badge>

                        {isFailed && (
                          <Button
                            variant="ghost"
                            size="icon"
                            onClick={() => handleRetryTask(task)}
                            disabled={!canRetry}
                            className="w-7 h-7 text-muted-foreground hover:text-foreground cursor-pointer disabled:opacity-40"
                            title={canRetry ? 'Retry from last confirmed offset' : 'Re-add file to retry'}
                            aria-label={`Retry ${task.filename}`}
                          >
                            <RotateCcw className="w-3 h-3" />
                          </Button>
                        )}

                        {isPaused && (
                          <Button
                            variant="ghost"
                            size="icon"
                            onClick={() => handleResumeTask(task)}
                            disabled={!canResume}
                            className="w-7 h-7 text-amber-600 dark:text-amber-400 hover:bg-amber-500/10 cursor-pointer disabled:opacity-40"
                            title={canResume ? 'Resume upload' : 'Re-add file to resume'}
                            aria-label={`Resume ${task.filename}`}
                          >
                            <Play className="w-3.5 h-3.5 fill-current" />
                          </Button>
                        )}

                        {isActive && (
                          <Button
                            variant="ghost"
                            size="icon"
                            onClick={() => handlePauseTask(task.id)}
                            disabled={!canPause}
                            className="w-7 h-7 text-muted-foreground hover:text-amber-600 dark:hover:text-amber-400 cursor-pointer disabled:opacity-40"
                            title="Pause Upload"
                            aria-label={`Pause ${task.filename}`}
                          >
                            <Pause className="w-3.5 h-3.5" />
                          </Button>
                        )}

                        <Button
                          variant="ghost"
                          size="icon"
                          onClick={() => handleCancelTask(task.id)}
                          disabled={busyTaskIds.has(task.id)}
                          className="w-7 h-7 text-muted-foreground hover:text-destructive cursor-pointer"
                          title={isDone || isCanceled || isFailed ? 'Remove from list' : 'Cancel upload'}
                          aria-label={`${isDone || isCanceled || isFailed ? 'Remove' : 'Cancel'} ${task.filename}`}
                        >
                          <X className="w-3.5 h-3.5" />
                        </Button>
                      </div>
                    </div>

                    {/* Multi-part Segmented Visual Bar & Current Part Progress (if file > limit) */}
                    {task.totalParts > 1 && (
                      <div className="space-y-1.5">
                        <div className="flex items-center justify-between text-[10px] text-muted-foreground">
                          <span>Part Progress</span>
                          <span>
                            Part {task.currentPart} of {task.totalParts}
                            {computedPartProgress !== undefined && isActive ? ` (${computedPartProgress.toFixed(1)}%)` : ''}
                          </span>
                        </div>
                        <div className="grid grid-cols-4 gap-1">
                          {Array.from({ length: task.totalParts }).map((_, idx) => {
                            const partNum = idx + 1;
                            const isCurrent = partNum === task.currentPart && isActive;
                            const isDonePart = partNum < task.currentPart || isDone;

                            return (
                              <div
                                key={idx}
                                className={`h-1.5 rounded-full transition-colors ${isDonePart
                                    ? 'bg-emerald-500'
                                    : isCurrent
                                      ? 'bg-sky-400 animate-pulse'
                                      : 'bg-muted/60'
                                  }`}
                              />
                            );
                          })}
                        </div>
                      </div>
                    )}

                    {/* Overall Progress Bar & Real-time Stats */}
                    <div className="space-y-1.5">
                      {task.totalParts > 1 && (
                        <div className="flex items-center justify-between text-[10px] text-muted-foreground">
                          <span>Overall Progress</span>
                          <span>{task.progress.toFixed(1)}%</span>
                        </div>
                      )}
                      <Progress value={task.progress} className="h-1.5 bg-muted/60" />
                      <div className="flex items-center justify-between text-[11px] text-muted-foreground font-mono gap-2 flex-wrap">
                        <div>
                          {isZeroBytes
                            ? '0 B of 0 B — Preparing transfer...'
                            : `${task.progress.toFixed(1)}% (${formatBytes(task.uploadedBytes)} of ${formatBytes(task.fileSize)})`}
                        </div>
                        {(hasMeasurableSpeed || hasMeasurableEta) && (
                          <div className="flex items-center gap-2">
                            {hasMeasurableSpeed && <span>{formatSpeed(task.speed)}</span>}
                            {hasMeasurableSpeed && hasMeasurableEta && <span>•</span>}
                            {hasMeasurableEta && <span>ETA: {formatETA(task.eta)}</span>}
                          </div>
                        )}
                      </div>
                    </div>

                    {statusInfo.explanation && !task.error && (
                      <div className="text-[11px] text-muted-foreground">{statusInfo.explanation}</div>
                    )}

                    {task.error && (
                      <div className="text-[11px] text-destructive bg-destructive/10 p-2 rounded-lg flex items-center gap-1.5">
                        <AlertTriangle className="w-3.5 h-3.5 shrink-0" />
                        <span>{task.error}</span>
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          )}
        </div>
      </div>

      <ChatPickerModal
        open={isChatPickerOpen}
        onOpenChange={setChatPickerOpen}
        onSelect={setSelectedChat}
        selectedChatId={selectedChat.id}
      />
    </div>
  );
};
