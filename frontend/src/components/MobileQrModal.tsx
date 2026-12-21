import React, { useState, useEffect, useRef } from 'react';
import { Dialog, DialogContent, DialogHeader, DialogTitle, DialogDescription } from '@/components/ui/dialog';
import { Button } from '@/components/ui/button';
import { QrCode, Tv, Smartphone, Copy, Check, AlertCircle, RefreshCw } from 'lucide-react';
import { api } from '@/services/api';
import { safeCopyToClipboard } from '@/lib/clipboard';
import { useApp } from '@/context/AppContext';

interface MobileQrModalProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  video: {
    chat_id: string | number;
    message_id: number;
    filename: string;
  } | null;
}

export function MobileQrModal({ open, onOpenChange, video }: MobileQrModalProps) {
  const { addToast } = useApp();
  const [loading, setLoading] = useState(false);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [reloadKey, setReloadKey] = useState(0);
  const [copied, setCopied] = useState(false);
  const copyTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const [mobileInfo, setMobileInfo] = useState<{
    host?: string;
    lan_ip?: string;
    lan_stream_url?: string;
    lan_vlc_url?: string;
    lan_android_intent?: string;
    lan_playlist_url?: string;
    lan_qrcode_data_url?: string;
    filename?: string;
    playback_token_expires_in_seconds?: number;
  } | null>(null);

  useEffect(() => {
    return () => {
      if (copyTimerRef.current) clearTimeout(copyTimerRef.current);
    };
  }, []);

  useEffect(() => {
    if (!open || !video) {
      return;
    }

    let isMounted = true;
    const loadInfo = async () => {
      setLoading(true);
      setLoadError(null);
      try {
        const data = await api.getMobilePlaybackInfo(video.chat_id, video.message_id, video.filename);
        if (isMounted) {
          setMobileInfo(data);
        }
      } catch (err: any) {
        if (isMounted) {
          const msg = err?.message || 'Could not resolve local streaming QR endpoint.';
          setLoadError(msg);
          addToast({ type: 'error', title: 'Network Hub Error', message: msg });
        }
      } finally {
        if (isMounted) {
          setLoading(false);
        }
      }
    };
    void loadInfo();

    return () => {
      isMounted = false;
    };
  }, [open, video, reloadKey, addToast]);

  const handleCopy = async (text?: string, label: string = 'Link') => {
    if (!text) return;
    const ok = await safeCopyToClipboard(text);
    if (!ok) {
      addToast({ type: 'error', title: 'Copy Failed', message: 'Clipboard access unavailable in this browser context.' });
      return;
    }
    setCopied(true);
    if (copyTimerRef.current) clearTimeout(copyTimerRef.current);
    copyTimerRef.current = setTimeout(() => setCopied(false), 2000);
    addToast({
      type: 'success',
      title: 'Copied to Clipboard',
      message: `${label} copied! Paste into VLC or your browser on your phone/TV.`,
    });
  };

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-md bg-card/95 border-border text-card-foreground backdrop-blur-2xl p-6 shadow-2xl">
        <DialogHeader className="space-y-1 pr-6">
          <div className="flex items-center gap-2 text-amber-600 dark:text-amber-400">
            <Tv className="w-5 h-5" />
            <DialogTitle className="text-base font-semibold">Stream to Mobile / Smart TV</DialogTitle>
          </div>
          <DialogDescription className="text-xs text-muted-foreground">
            Stream directly over your local Wi-Fi with instant seeking and hardware acceleration.
          </DialogDescription>
        </DialogHeader>

        {loading ? (
          <div className="py-12 flex flex-col items-center justify-center space-y-3">
            <div className="w-8 h-8 rounded-full border-2 border-amber-500 border-t-transparent animate-spin" />
            <span className="text-xs text-muted-foreground">Resolving LAN network interface...</span>
          </div>
        ) : loadError ? (
          <div className="py-6 flex flex-col items-center justify-center text-center gap-3">
            <div className="p-3 rounded-xl bg-destructive/10 border border-destructive/25 text-xs text-destructive flex items-center gap-2 w-full text-left">
              <AlertCircle className="w-4 h-4 shrink-0" />
              <span>{loadError}</span>
            </div>
            <Button size="sm" variant="outline" onClick={() => setReloadKey((k) => k + 1)} className="gap-1.5 cursor-pointer text-xs">
              <RefreshCw className="w-3.5 h-3.5" />
              <span>Retry</span>
            </Button>
          </div>
        ) : mobileInfo ? (
          <div className="space-y-4 pt-2">
            {/* Scannable QR Code */}
            <div className="flex flex-col items-center justify-center p-4 rounded-xl bg-muted/40 border border-border space-y-2.5">
              <div className="p-2.5 rounded-xl bg-white shadow-md">
                {mobileInfo.lan_qrcode_data_url ? (
                  <img
                    src={mobileInfo.lan_qrcode_data_url}
                    alt="Stream QR Code"
                    className="w-48 h-48 object-contain"
                  />
                ) : (
                  <div className="w-48 h-48 flex items-center justify-center text-slate-400">
                    <QrCode className="w-12 h-12" />
                  </div>
                )}
              </div>
              <p className="text-[11px] text-muted-foreground text-center max-w-xs">
                Scan on the same Wi-Fi network, then open the stream in VLC or a compatible player. The link expires after{' '}
                {Math.max(1, Math.round((mobileInfo.playback_token_expires_in_seconds || 14400) / 3600))} hours.
              </p>
              {mobileInfo.lan_ip && (
                <span className="text-[10px] font-mono px-2 py-0.5 rounded bg-amber-500/10 text-amber-700 dark:text-amber-400 border border-amber-500/25">
                  Wi-Fi Host: {mobileInfo.lan_ip}:
                  {mobileInfo.host?.includes(':')
                    ? mobileInfo.host.split(':').pop()
                    : (typeof window !== 'undefined' && window.location.port) || '8088'}
                </span>
              )}
            </div>

            {/* Quick Action Buttons */}
            <div className="grid grid-cols-1 sm:grid-cols-3 gap-2 pt-1">
              <Button
                variant="outline"
                size="sm"
                onClick={() => handleCopy(mobileInfo.lan_stream_url, 'Stream URL')}
                className="h-9 text-xs gap-1.5 cursor-pointer"
              >
                {copied ? <Check className="w-3.5 h-3.5 text-emerald-500" /> : <Copy className="w-3.5 h-3.5" />}
                <span>{copied ? 'Copied!' : 'Copy URL'}</span>
              </Button>

              <Button
                asChild
                size="sm"
                variant="outline"
                className="h-9 text-xs gap-1.5 border-amber-500/35 bg-amber-500/10 text-amber-700 dark:text-amber-300 hover:bg-amber-500/20 cursor-pointer"
              >
                <a
                  href={mobileInfo.lan_stream_url?.replace(/^http:\/\//, 'intent://') + '#Intent;scheme=http;package=org.videolan.vlc;end'}
                  aria-label="Open stream in VLC for Android"
                >
                  <Tv className="w-4 h-4 shrink-0" />
                  <span>Open VLC</span>
                </a>
              </Button>

              <Button
                asChild
                size="sm"
                className="h-9 text-xs gap-1.5 bg-gradient-to-r from-amber-500 to-orange-500 text-slate-950 font-semibold hover:opacity-95 shadow-md shadow-amber-500/20 cursor-pointer"
              >
                <a
                  href={mobileInfo.lan_stream_url}
                  target="_blank"
                  rel="noreferrer"
                >
                  <Smartphone className="w-4 h-4 shrink-0" />
                  <span>Open Stream</span>
                </a>
              </Button>
            </div>
          </div>
        ) : null}
      </DialogContent>
    </Dialog>
  );
}
