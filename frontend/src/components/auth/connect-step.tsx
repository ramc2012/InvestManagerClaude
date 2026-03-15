'use client';

import { useEffect, useRef, useState } from 'react';
import { ExternalLink, Loader2, CheckCircle, Edit3, ArrowRight, RefreshCw, Shield, AlertTriangle } from 'lucide-react';
import { useSearchParams } from 'next/navigation';
import { useLoginUrl, useSubmitAuthCode, useAutoRefresh, useRefreshToken } from '@/hooks/use-auth';
import type { TokenStatus } from '@/types/api';
import { cn } from '@/lib/utils';

interface ConnectStepProps {
  loginUrl: string | null;
  onComplete: () => void;
  onEditCredentials: () => void;
  tokenStatus?: TokenStatus | null;
}

function extractAuthCode(input: string): string {
  const trimmed = input.trim();

  // If it looks like a URL or contains auth_code param, extract the token
  if (trimmed.includes('auth_code=') || trimmed.includes('://')) {
    try {
      if (trimmed.includes('://')) {
        const url = new URL(trimmed);
        const code = url.searchParams.get('auth_code');
        if (code) return code;
      }
      const match = trimmed.match(/auth_code=([^&\s]+)/);
      if (match?.[1]) return match[1];
    } catch {
      // Fall through to return as-is
    }
  }

  return trimmed;
}

export function ConnectStep({ loginUrl, onComplete, onEditCredentials, tokenStatus }: ConnectStepProps) {
  const { refetch: fetchLoginUrl, isFetching: fetchingUrl } = useLoginUrl();
  const submitAuthCode = useSubmitAuthCode();
  const autoRefreshMutation = useAutoRefresh();
  const refreshTokenMutation = useRefreshToken();
  const searchParams = useSearchParams();
  const autoHandledRef = useRef(false);

  const [authCode, setAuthCode] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState(false);
  const [pinInput, setPinInput] = useState('');
  const [pinError, setPinError] = useState<string | null>(null);
  const isValidPin = (v: string) => /^\d{4,6}$/.test(v);

  const canAutoRestore = !!(tokenStatus?.refresh_token_valid && tokenStatus?.has_saved_pin);
  const canPinRefresh   = !!(tokenStatus?.refresh_token_valid && !tokenStatus?.has_saved_pin);

  const handleAutoRestore = async () => {
    setPinError(null);
    try {
      const result = await autoRefreshMutation.mutateAsync();
      if (result.success || result.refreshed) {
        setSuccess(true);
        setTimeout(() => onComplete(), 800);
      } else {
        setPinError(result.message || 'Auto-refresh failed — try PIN or re-login');
      }
    } catch {
      setPinError('Auto-refresh failed — try entering your PIN below');
    }
  };

  const handlePinRefresh = async () => {
    if (!isValidPin(pinInput)) { setPinError('Enter a 4–6 digit PIN'); return; }
    setPinError(null);
    try {
      const result = await refreshTokenMutation.mutateAsync(pinInput);
      if (result.success) {
        setSuccess(true);
        setTimeout(() => onComplete(), 800);
      } else {
        setPinError(result.message || 'PIN refresh failed');
      }
    } catch {
      setPinError('PIN refresh failed — please re-login via OAuth');
    }
  };

  const handleOpenLogin = async () => {
    if (loginUrl) {
      window.open(loginUrl, '_blank');
    } else {
      const result = await fetchLoginUrl();
      if (result.data?.url) {
        window.open(result.data.url, '_blank');
      }
    }
  };

  const handlePaste = (e: React.ClipboardEvent<HTMLInputElement>) => {
    const pastedText = e.clipboardData.getData('text');
    if (pastedText.includes('auth_code=')) {
      e.preventDefault();
      const extracted = extractAuthCode(pastedText);
      setAuthCode(extracted);
      setError(null);
    }
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);

    const code = extractAuthCode(authCode);
    if (!code) {
      setError('Please paste the authorization code');
      return;
    }

    try {
      const result = await submitAuthCode.mutateAsync(code);
      if (result.success) {
        setSuccess(true);
        setTimeout(() => onComplete(), 1000);
      } else {
        setError(result.message || 'Authentication failed');
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Authentication failed');
    }
  };

  useEffect(() => {
    const rawCode = searchParams.get('auth_code');
    if (!rawCode || autoHandledRef.current || submitAuthCode.isPending || success) {
      return;
    }

    autoHandledRef.current = true;
    const code = extractAuthCode(rawCode);
    if (!code) {
      return;
    }

    submitAuthCode.mutate(code, {
      onSuccess: (result) => {
        if (result.success) {
          setSuccess(true);
          setTimeout(() => onComplete(), 1000);
        } else {
          setError(result.message || 'Authentication failed');
        }
      },
      onError: (err) => {
        setError(err instanceof Error ? err.message : 'Authentication failed');
      },
    });
  }, [searchParams, submitAuthCode, success, onComplete]);

  if (success) {
    return (
      <div className="flex flex-col items-center gap-3 py-8">
        <CheckCircle className="h-10 w-10 text-emerald-400" />
        <p className="text-sm font-medium text-emerald-400">Connected successfully!</p>
      </div>
    );
  }

  return (
    <div className="space-y-5">

      {/* ── Priority path: refresh token still valid ─────────────────────── */}
      {(canAutoRestore || canPinRefresh) && (
        <div className="rounded-lg border border-emerald-500/30 bg-emerald-500/5 p-4 space-y-3">
          <div className="flex items-start gap-3">
            <Shield className="h-5 w-5 shrink-0 text-emerald-400 mt-0.5" />
            <div>
              <p className="text-sm font-semibold text-emerald-400">
                Restore previous session
              </p>
              <p className="mt-0.5 text-xs text-slate-400">
                Your refresh token is still valid
                {tokenStatus?.refresh_token_expires_in_days != null
                  ? ` (${Math.floor(tokenStatus.refresh_token_expires_in_days)}d left)`
                  : ''}
                . {canAutoRestore
                    ? 'Click to restore automatically using your saved PIN.'
                    : 'Enter your Fyers PIN to restore without re-logging in.'}
              </p>
            </div>
          </div>

          {canAutoRestore && (
            <button
              type="button"
              onClick={handleAutoRestore}
              disabled={autoRefreshMutation.isPending}
              className="w-full flex items-center justify-center gap-2 rounded-lg bg-emerald-600 px-4 py-2 text-sm font-medium text-white hover:bg-emerald-500 disabled:opacity-50"
            >
              {autoRefreshMutation.isPending
                ? <><Loader2 className="h-4 w-4 animate-spin" /> Restoring…</>
                : <><RefreshCw className="h-4 w-4" /> Restore Session with Saved PIN</>
              }
            </button>
          )}

          {canPinRefresh && (
            <div className="flex items-center gap-2">
              <input
                type="password"
                inputMode="numeric"
                maxLength={6}
                placeholder="Fyers PIN"
                value={pinInput}
                onChange={(e) => setPinInput(e.target.value.replace(/\D/g, ''))}
                className="flex-1 rounded-lg border border-slate-700 bg-slate-800 px-3 py-2 text-sm text-slate-200 placeholder-slate-500 focus:border-emerald-500 focus:outline-none focus:ring-1 focus:ring-emerald-500"
              />
              <button
                type="button"
                onClick={handlePinRefresh}
                disabled={refreshTokenMutation.isPending || !isValidPin(pinInput)}
                className="rounded-lg bg-emerald-600 px-4 py-2 text-sm font-medium text-white hover:bg-emerald-500 disabled:opacity-50"
              >
                {refreshTokenMutation.isPending ? <Loader2 className="h-4 w-4 animate-spin" /> : 'Restore'}
              </button>
            </div>
          )}

          {pinError && (
            <p className="flex items-center gap-1.5 text-xs text-red-400">
              <AlertTriangle className="h-3.5 w-3.5 shrink-0" />
              {pinError}
            </p>
          )}

          <p className="text-[10px] text-slate-600">
            If restore fails, use the OAuth flow below (takes ~30 seconds once every 15 days).
          </p>
        </div>
      )}

      <p className={cn('text-sm text-slate-400', (canAutoRestore || canPinRefresh) && 'opacity-60')}>
        {(canAutoRestore || canPinRefresh)
          ? 'Or log in fresh via OAuth:'
          : 'Log in to Fyers and paste the authorization code to connect your account.'}
      </p>

      {/* Step 1: Open Fyers Login */}
      <div>
        <label className="block text-sm font-medium text-slate-300 mb-2">
          Step 1: Open Fyers Login
        </label>
        <button
          type="button"
          onClick={handleOpenLogin}
          disabled={fetchingUrl}
          className="w-full flex items-center justify-center gap-2 rounded-lg bg-slate-700 px-4 py-2.5 text-sm font-medium text-slate-200 transition-colors hover:bg-slate-600 disabled:opacity-50"
        >
          {fetchingUrl ? (
            <Loader2 className="h-4 w-4 animate-spin" />
          ) : (
            <ExternalLink className="h-4 w-4" />
          )}
          Open Fyers Login
        </button>
      </div>

      {/* Step 2: Paste Auth Code */}
      <form onSubmit={handleSubmit} className="space-y-3">
        <div>
          <label className="block text-sm font-medium text-slate-300 mb-2">
            Step 2: Paste the code from the URL after login
          </label>
          <input
            type="text"
            value={authCode}
            onChange={(e) => { setAuthCode(e.target.value); setError(null); }}
            onPaste={handlePaste}
            placeholder="Paste the authorization code or full URL here"
            className="w-full rounded-lg border border-slate-700 bg-slate-800 px-3 py-2 text-sm text-slate-100 font-mono placeholder-slate-500 focus:border-emerald-500 focus:outline-none focus:ring-1 focus:ring-emerald-500"
          />
          <p className="mt-1 text-xs text-slate-500">
            You can paste the full redirect URL — the code will be extracted automatically
          </p>
        </div>

        {error && (
          <p className="text-sm text-red-400">{error}</p>
        )}

        <button
          type="submit"
          disabled={submitAuthCode.isPending || !authCode.trim()}
          className="w-full flex items-center justify-center gap-2 rounded-lg bg-emerald-600 px-4 py-2.5 text-sm font-medium text-white transition-colors hover:bg-emerald-500 disabled:opacity-50 disabled:cursor-not-allowed"
        >
          {submitAuthCode.isPending ? (
            <>
              <Loader2 className="h-4 w-4 animate-spin" />
              Connecting...
            </>
          ) : (
            <>
              Connect
              <ArrowRight className="h-4 w-4" />
            </>
          )}
        </button>
      </form>

      <button
        type="button"
        onClick={onEditCredentials}
        className="flex items-center gap-1 text-xs text-slate-500 hover:text-slate-400 transition-colors"
      >
        <Edit3 className="h-3 w-3" />
        Edit Credentials
      </button>
    </div>
  );
}
