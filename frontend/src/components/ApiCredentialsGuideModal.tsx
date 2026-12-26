import React from 'react';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';
import { Button } from '@/components/ui/button';
import { ExternalLink, HelpCircle, Lock, ShieldCheck } from 'lucide-react';

interface ApiCredentialsGuideModalProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
}

const GUIDE_STEPS: Array<{ title: string; content: React.ReactNode }> = [
  {
    title: 'Open my.telegram.org',
    content: (
      <>
        Go to{' '}
        <a
          href="https://my.telegram.org"
          target="_blank"
          rel="noopener noreferrer"
          className="inline-flex items-center gap-1 font-medium text-primary underline underline-offset-2 hover:opacity-80"
        >
          https://my.telegram.org
          <ExternalLink className="w-3 h-3 shrink-0" />
        </a>{' '}
        in your browser.
      </>
    ),
  },
  {
    title: 'Sign in with your Telegram phone number',
    content: (
      <>
        Enter your phone number (with country code) and type the confirmation code sent to you{' '}
        <strong className="text-foreground font-medium">inside Telegram</strong>.
      </>
    ),
  },
  {
    title: 'Select API development tools',
    content: (
      <>
        On the main page, click <strong className="text-foreground font-medium">API development tools</strong>.
      </>
    ),
  },
  {
    title: 'Create a new app',
    content: (
      <>
        Fill in any <strong className="text-foreground font-medium">App title</strong> and{' '}
        <strong className="text-foreground font-medium">Short name</strong> (choose{' '}
        <strong className="text-foreground font-medium">Desktop</strong> or{' '}
        <strong className="text-foreground font-medium">Other</strong> for Platform) and submit the form.
      </>
    ),
  },
  {
    title: 'Copy your API ID and API Hash',
    content: (
      <>
        Copy the <strong className="text-foreground font-medium">App api_id</strong> (digits) and{' '}
        <strong className="text-foreground font-medium">App api_hash</strong> (32-char hex string) and paste
        them into the setup form.
      </>
    ),
  },
];

// standalone modal so users can read my.telegram.org steps without losing form input
export const ApiCredentialsGuideModal: React.FC<ApiCredentialsGuideModalProps> = ({
  open,
  onOpenChange,
}) => {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-md bg-card/95 backdrop-blur-xl border-border shadow-2xl">
        <DialogHeader>
          <div className="flex items-center gap-2 mb-1">
            <div className="p-2 rounded-lg bg-primary/10 text-primary">
              <HelpCircle className="w-5 h-5" />
            </div>
            <DialogTitle className="text-base font-semibold">
              How to get API ID &amp; API Hash
            </DialogTitle>
          </div>
          <DialogDescription className="text-xs text-muted-foreground leading-relaxed">
            Telegram requires personal developer credentials to connect your desktop app over MTProto.
          </DialogDescription>
        </DialogHeader>

        <ol className="space-y-3 py-1">
          {GUIDE_STEPS.map((step, index) => (
            <li key={step.title} className="flex items-start gap-3">
              <span className="shrink-0 w-5 h-5 rounded-full bg-primary/15 text-primary text-[11px] font-semibold flex items-center justify-center mt-0.5 tabular-nums">
                {index + 1}
              </span>
              <div className="space-y-0.5 text-xs leading-relaxed">
                <div className="font-medium text-foreground">{step.title}</div>
                <p className="text-muted-foreground text-[11px]">{step.content}</p>
              </div>
            </li>
          ))}
        </ol>

        <div className="p-3 rounded-xl bg-emerald-500/10 border border-emerald-500/20 flex items-start gap-2.5">
          <div className="p-1 rounded-md bg-emerald-500/15 text-emerald-500 shrink-0 mt-0.5">
            <ShieldCheck className="w-3.5 h-3.5" />
          </div>
          <div className="space-y-0.5 text-[11px] leading-relaxed">
            <div className="font-medium text-foreground flex items-center gap-1.5">
              <Lock className="w-3 h-3 text-emerald-500" />
              Stored locally only
            </div>
            <p className="text-muted-foreground">
              Your API ID and API Hash are saved locally in your app config and are never shared with anyone.
            </p>
          </div>
        </div>

        <DialogFooter className="sm:justify-end">
          <Button
            type="button"
            variant="default"
            size="sm"
            onClick={() => onOpenChange(false)}
            className="cursor-pointer"
          >
            Got it
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
};
