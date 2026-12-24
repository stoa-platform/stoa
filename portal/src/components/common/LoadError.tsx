import { AlertCircle } from 'lucide-react';

interface LoadErrorProps {
  message: string;
  onRetry?: () => void;
  testId?: string;
}

/** A failed request: never render it as an empty list or a zero. */
export function LoadError({ message, onRetry, testId = 'load-error' }: LoadErrorProps) {
  return (
    <div
      role="alert"
      data-testid={testId}
      className="flex items-center gap-3 p-4 rounded-lg border border-red-200 dark:border-red-800 bg-red-50 dark:bg-red-900/20 text-sm text-red-700 dark:text-red-300"
    >
      <AlertCircle className="h-5 w-5 shrink-0" aria-hidden="true" />
      <span>{message}</span>
      {onRetry && (
        <button type="button" onClick={onRetry} className="ml-auto px-3 py-1 font-medium underline">
          Retry
        </button>
      )}
    </div>
  );
}
