import React, { useState } from 'react';
import { Shield, KeyRound, Lock, AlertCircle, ArrowRight } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';
import { api } from '@/services/api';
import { socketService } from '@/services/socket';
import { useApp } from '@/context/AppContext';

interface DeviceAuthGateModalProps {
  isOpen: boolean;
  onSuccess: () => void;
}

export const DeviceAuthGateModal: React.FC<DeviceAuthGateModalProps> = ({
  isOpen,
  onSuccess,
}) => {
  const { addToast, refreshV3User } = useApp();
  const [codeInput, setCodeInput] = useState('');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (loading) return;
    const code = codeInput.trim();
    if (!code) {
      setError('Please enter the 6-digit pairing code from your host device.');
      return;
    }

    setLoading(true);
    setError(null);

    try {
      const res = await api.pairLanDevice(code);
      if (res.success) {
        socketService.refreshConnection();
        addToast({
          type: 'success',
          title: 'Device Paired',
          message: 'Connected securely to your TPot.G host.',
        });
        await refreshV3User();
        onSuccess();
      } else {
        setError(res.message || 'Pairing failed');
      }
    } catch (err: any) {
      setError(err.message || 'Invalid or expired pairing code.');
    } finally {
      setLoading(false);
    }
  };

  return (
    <Dialog open={isOpen} onOpenChange={() => {}}>
      <DialogContent
        className="sm:max-w-[420px] bg-card/95 backdrop-blur-xl border-border shadow-2xl p-6"
        showCloseButton={false}
      >
        <DialogHeader className="space-y-2 text-center items-center">
          <div className="w-12 h-12 rounded-2xl bg-primary/10 border border-primary/20 flex items-center justify-center text-primary shadow-inner mb-1">
            <Shield className="w-6 h-6 animate-pulse" />
          </div>
          <DialogTitle className="text-lg font-bold tracking-tight">
            LAN Device Pairing
          </DialogTitle>
          <DialogDescription className="text-xs text-muted-foreground max-w-[320px] leading-relaxed">
            Enter the 6-digit pairing code generated in <span className="font-semibold text-foreground">Settings</span> on your host TPot.G computer to authorize this device.
          </DialogDescription>
        </DialogHeader>

        <form onSubmit={handleSubmit} className="space-y-4 pt-2">
          {error && (
            <div className="p-3 rounded-xl bg-destructive/10 border border-destructive/20 text-destructive text-xs flex items-start gap-2.5 animate-in fade-in duration-200">
              <AlertCircle className="w-4 h-4 shrink-0 mt-0.5" />
              <div className="flex-1 font-medium">{error}</div>
            </div>
          )}

          <div className="space-y-1.5">
            <label
              htmlFor="device-gate-token"
              className="text-[11px] font-semibold uppercase tracking-wider text-muted-foreground flex items-center gap-1.5"
            >
              <KeyRound className="w-3.5 h-3.5 text-primary" />
              <span>6-Digit Pairing Code</span>
            </label>
            <Input
              id="device-gate-token"
              type="text"
              inputMode="numeric"
              maxLength={6}
              placeholder="000000"
              value={codeInput}
              onChange={(e: React.ChangeEvent<HTMLInputElement>) => {
                setCodeInput(e.target.value.replace(/\D/g, '').slice(0, 6));
                setError(null);
              }}
              disabled={loading}
              autoFocus
              className="font-mono text-center text-lg tracking-[0.4em] bg-background/50 border-input h-11"
            />
          </div>

          <Button
            type="submit"
            className="w-full gap-2 cursor-pointer h-10 shadow-lg shadow-primary/20"
            disabled={loading || codeInput.trim().length < 6}
          >
            {loading ? (
              <>
                <div className="w-3.5 h-3.5 border-2 border-primary-foreground border-t-transparent rounded-full animate-spin" />
                <span>Pairing Device...</span>
              </>
            ) : (
              <>
                <Lock className="w-4 h-4" />
                <span>Pair This Device</span>
                <ArrowRight className="w-3.5 h-3.5 ml-auto opacity-70" />
              </>
            )}
          </Button>

          <p className="text-[10px] text-center text-muted-foreground/70 leading-relaxed pt-1">
            Pairing issues an HttpOnly local session cookie valid for this LAN device.
          </p>
        </form>
      </DialogContent>
    </Dialog>
  );
};
